from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db import IntegrityError, connection, transaction
from django.db.models.expressions import RawSQL
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import Coupon, CouponUse, Course, Enrollment, LedgerEntry, Member


ACTIVE = (
    Enrollment.Status.CONFIRMED,
    Enrollment.Status.WAITLISTED,
    Enrollment.Status.OFFERED,
)
LOCK_SPACE = 910823


class FlowError(Exception):
    def __init__(self, code, message, status):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def parse_as_of(value):
    if value is None or value == "":
        return timezone.now()
    if not isinstance(value, str):
        raise FlowError("invalid_request", "请求格式不正确。", 400)
    parsed = parse_datetime(value)
    if parsed is None:
        raise FlowError("invalid_request", "时间格式不正确。", 400)
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def _coupon_code(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise FlowError("invalid_request", "优惠码格式不正确。", 400)
    code = value.strip().upper()
    return code or None


def course_cards():
    return Course.objects.annotate(
        confirmed_count=RawSQL(
            "(SELECT COUNT(*) FROM enrollments_enrollment e "
            "WHERE e.course_id = enrollments_course.id AND e.status = %s)",
            ["confirmed"],
        ),
        offered_count=RawSQL(
            "(SELECT COUNT(*) FROM enrollments_enrollment e "
            "WHERE e.course_id = enrollments_course.id AND e.status = %s)",
            ["offered"],
        ),
        waitlist_count=RawSQL(
            "(SELECT COUNT(*) FROM enrollments_enrollment e "
            "WHERE e.course_id = enrollments_course.id AND e.status = %s)",
            ["waitlisted"],
        ),
    )


def get_course(pk):
    return course_cards().filter(pk=pk).first()


def serialize_course(course):
    confirmed = getattr(course, "confirmed_count", 0)
    offered = getattr(course, "offered_count", 0)
    waitlisted = getattr(course, "waitlist_count", 0)
    remaining = max(course.capacity - confirmed - offered, 0)
    return {
        "id": course.pk,
        "code": course.code,
        "title": course.title,
        "start_at": course.start_at.isoformat(),
        "capacity": course.capacity,
        "price_cents": course.price_cents,
        "early_bird_price_cents": course.early_bird_price_cents,
        "early_bird_until": course.early_bird_until.isoformat()
        if course.early_bird_until
        else None,
        "confirmed_count": confirmed,
        "offered_count": offered,
        "waitlist_count": waitlisted,
        "remaining": remaining,
        "is_full": remaining == 0,
    }


def serialize_enrollment(enrollment):
    return {
        "id": enrollment.pk,
        "member_id": enrollment.member_id,
        "course_id": enrollment.course_id,
        "status": enrollment.status,
        "price_cents": enrollment.price_cents,
        "subtotal_cents": enrollment.quote_subtotal
        if enrollment.quote_subtotal is not None
        else enrollment.price_cents,
        "discount_cents": enrollment.quote_discount,
        "coupon_code": enrollment.coupon_snapshot,
        "created_at": enrollment.created_at.isoformat(),
        "cancelled_at": enrollment.cancelled_at.isoformat()
        if enrollment.cancelled_at
        else None,
        "offer_expires_at": enrollment.offer_deadline.isoformat()
        if enrollment.offer_deadline
        else None,
        "waitlist_position": enrollment.waitlist_position,
        "refund_cents": enrollment.refunded_cents,
    }


def serialize_ledger(entry):
    return {
        "id": entry.pk,
        "enrollment_id": entry.enrollment_id,
        "kind": entry.kind,
        "amount_cents": entry.amount_cents,
        "memo": entry.memo,
        "created_at": entry.created_at.isoformat(),
    }


def _lock_course(course_id):
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [LOCK_SPACE, int(course_id)])
    course = Course.objects.filter(pk=course_id).first()
    if course is None:
        raise FlowError("course_not_found", "未找到该课程。", 404)
    return course


def _occupied(course):
    return course.enrollments.filter(
        status__in=(Enrollment.Status.CONFIRMED, Enrollment.Status.OFFERED)
    ).count()


def _quote(course, raw_coupon, now):
    subtotal = course.price_cents
    if (
        course.early_bird_price_cents is not None
        and course.early_bird_until is not None
        and now < course.early_bird_until
    ):
        subtotal = course.early_bird_price_cents
    code = _coupon_code(raw_coupon)
    if code is None:
        return subtotal, 0, None, None
    coupon = Coupon.objects.filter(code=code).first()
    if coupon is None or not coupon.active:
        raise FlowError("invalid_coupon", "优惠码不可用。", 400)
    if coupon.valid_from is not None and now < coupon.valid_from:
        raise FlowError("invalid_coupon", "优惠码不可用。", 400)
    if coupon.valid_until is not None and now >= coupon.valid_until:
        raise FlowError("invalid_coupon", "优惠码不可用。", 400)
    exact = (
        Decimal(subtotal) * Decimal(coupon.percent_off) / Decimal(100)
    ).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    discount = min(int(exact), coupon.max_discount_cents)
    return subtotal, discount, coupon, coupon.code


def _offer_next(course, now):
    if course.enrollments.filter(status=Enrollment.Status.OFFERED).exists():
        return None
    if _occupied(course) >= course.capacity:
        return None
    candidate = (
        course.enrollments.filter(status=Enrollment.Status.WAITLISTED)
        .order_by("created_at", "id")
        .first()
    )
    if candidate is None:
        return None
    candidate.status = Enrollment.Status.OFFERED
    candidate.offer_deadline = now + timedelta(hours=24)
    candidate.save(update_fields=["status", "offer_deadline"])
    return candidate.pk


def create_enrollment(member_id, course_id, raw_coupon=None, now=None):
    now = now or timezone.now()
    with transaction.atomic():
        member = Member.objects.filter(pk=member_id).first()
        if member is None:
            raise FlowError("member_not_found", "未找到该学员。", 404)
        course = _lock_course(course_id)
        if now >= course.start_at:
            raise FlowError("course_started", "课程已开始，无法报名。", 409)
        if course.enrollments.filter(member=member, status__in=ACTIVE).exists():
            raise FlowError("already_enrolled", "该学员已在本课程报名。", 409)
        subtotal, discount, coupon, code = _quote(course, raw_coupon, now)
        if coupon is not None and CouponUse.objects.filter(
            coupon=coupon, member=member
        ).exists():
            raise FlowError("coupon_already_used", "该学员已占用这个优惠码。", 409)

        has_waiting = course.enrollments.filter(status=Enrollment.Status.WAITLISTED).exists()
        status = (
            Enrollment.Status.CONFIRMED
            if _occupied(course) < course.capacity and not has_waiting
            else Enrollment.Status.WAITLISTED
        )
        try:
            with transaction.atomic():
                enrollment = Enrollment.objects.create(
                    member=member,
                    course=course,
                    status=status,
                    price_cents=subtotal - discount,
                    quote_subtotal=subtotal,
                    quote_discount=discount,
                    coupon_snapshot=code,
                )
                if coupon is not None:
                    CouponUse.objects.create(
                        coupon=coupon, member=member, enrollment=enrollment
                    )
        except IntegrityError as exc:
            if "uniq_coupon_member_use" in str(exc):
                raise FlowError("coupon_already_used", "该学员已占用这个优惠码。", 409)
            raise

        charged = 0
        if status == Enrollment.Status.CONFIRMED:
            LedgerEntry.objects.create(
                member=member,
                enrollment=enrollment,
                kind=LedgerEntry.Kind.CHARGE,
                amount_cents=enrollment.price_cents,
                memo="课程报名收费",
            )
            charged = enrollment.price_cents
        return enrollment, charged


def cancel_enrollment(enrollment_id, now=None):
    now = now or timezone.now()
    with transaction.atomic():
        probe = Enrollment.objects.filter(pk=enrollment_id).only("course_id").first()
        if probe is None:
            raise FlowError("enrollment_not_found", "未找到该报名。", 404)
        course = _lock_course(probe.course_id)
        enrollment = Enrollment.objects.filter(pk=enrollment_id).first()
        if enrollment is None:
            raise FlowError("enrollment_not_found", "未找到该报名。", 404)
        if enrollment.status == Enrollment.Status.CANCELLED:
            return enrollment, enrollment.refunded_cents, None
        if enrollment.status in (Enrollment.Status.DECLINED, Enrollment.Status.EXPIRED):
            raise FlowError("not_cancellable", "该报名当前不可取消。", 409)

        old_status = enrollment.status
        refund = 0
        if old_status == Enrollment.Status.CONFIRMED:
            if now >= course.start_at:
                raise FlowError("course_started", "课程已开始，无法取消。", 409)
            lead = course.start_at - now
            if lead >= timedelta(days=7):
                percent = Decimal(100)
            elif lead >= timedelta(hours=48):
                percent = Decimal(80)
            else:
                percent = Decimal(50)
            refund = int(
                (Decimal(enrollment.price_cents) * percent / Decimal(100)).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP
                )
            )
            enrollment.refunded_cents = refund

        enrollment.status = Enrollment.Status.CANCELLED
        enrollment.cancelled_at = now
        enrollment.offer_deadline = None
        enrollment.save(
            update_fields=[
                "status",
                "cancelled_at",
                "offer_deadline",
                "refunded_cents",
            ]
        )
        CouponUse.objects.filter(enrollment=enrollment).delete()
        if old_status == Enrollment.Status.CONFIRMED:
            LedgerEntry.objects.create(
                member=enrollment.member,
                enrollment=enrollment,
                kind=LedgerEntry.Kind.REFUND,
                amount_cents=refund,
                memo="取消报名退款",
            )
        promoted = None
        if old_status in (Enrollment.Status.CONFIRMED, Enrollment.Status.OFFERED):
            promoted = _offer_next(course, now)
        return enrollment, refund, promoted


def accept_offer(enrollment_id, now=None):
    now = now or timezone.now()
    with transaction.atomic():
        probe = Enrollment.objects.filter(pk=enrollment_id).only("course_id").first()
        if probe is None:
            raise FlowError("enrollment_not_found", "未找到该报名。", 404)
        course = _lock_course(probe.course_id)
        enrollment = Enrollment.objects.filter(pk=enrollment_id).first()
        if enrollment is None:
            raise FlowError("enrollment_not_found", "未找到该报名。", 404)
        if enrollment.status != Enrollment.Status.OFFERED:
            raise FlowError("not_offered", "该报名当前不是待确认邀约。", 409)
        if enrollment.offer_deadline is not None and now >= enrollment.offer_deadline:
            raise FlowError("offer_expired", "候补邀约已过期。", 409)
        if now >= course.start_at:
            raise FlowError("course_started", "课程已开始，无法确认名额。", 409)
        enrollment.status = Enrollment.Status.CONFIRMED
        enrollment.offer_deadline = None
        enrollment.save(update_fields=["status", "offer_deadline"])
        LedgerEntry.objects.create(
            member=enrollment.member,
            enrollment=enrollment,
            kind=LedgerEntry.Kind.CHARGE,
            amount_cents=enrollment.price_cents,
            memo="课程报名收费",
        )
        return enrollment, enrollment.price_cents


def decline_offer(enrollment_id, now=None):
    now = now or timezone.now()
    with transaction.atomic():
        probe = Enrollment.objects.filter(pk=enrollment_id).only("course_id").first()
        if probe is None:
            raise FlowError("enrollment_not_found", "未找到该报名。", 404)
        course = _lock_course(probe.course_id)
        enrollment = Enrollment.objects.filter(pk=enrollment_id).first()
        if enrollment is None:
            raise FlowError("enrollment_not_found", "未找到该报名。", 404)
        if enrollment.status != Enrollment.Status.OFFERED:
            raise FlowError("not_offered", "该报名当前不是待确认邀约。", 409)
        enrollment.status = Enrollment.Status.DECLINED
        enrollment.cancelled_at = now
        enrollment.offer_deadline = None
        enrollment.save(update_fields=["status", "cancelled_at", "offer_deadline"])
        CouponUse.objects.filter(enrollment=enrollment).delete()
        promoted = _offer_next(course, now)
        return enrollment, promoted


def sweep_expired_offers(as_of=None):
    now = parse_as_of(as_of)
    with transaction.atomic():
        course_ids = list(
            Enrollment.objects.filter(
                status=Enrollment.Status.OFFERED,
                offer_deadline__lte=now,
            )
            .values_list("course_id", flat=True)
            .distinct()
            .order_by("course_id")
        )
        expired_count = 0
        promoted_ids = []
        for course_id in course_ids:
            course = _lock_course(course_id)
            while True:
                enrollment = (
                    Enrollment.objects.filter(
                        course=course,
                        status=Enrollment.Status.OFFERED,
                        offer_deadline__lte=now,
                    )
                    .order_by("offer_deadline", "id")
                    .first()
                )
                if enrollment is None:
                    break
                enrollment.status = Enrollment.Status.EXPIRED
                enrollment.cancelled_at = now
                enrollment.offer_deadline = None
                enrollment.save(update_fields=["status", "cancelled_at", "offer_deadline"])
                CouponUse.objects.filter(enrollment=enrollment).delete()
                expired_count += 1
            promoted = _offer_next(course, now)
            if promoted is not None:
                promoted_ids.append(promoted)
        return expired_count, promoted_ids
