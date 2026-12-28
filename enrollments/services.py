from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import Coupon, Course, Enrollment, LedgerEntry, Member


ACTIVE_STATUSES = (
    Enrollment.Status.CONFIRMED,
    Enrollment.Status.WAITLISTED,
    Enrollment.Status.OFFERED,
)
OPEN_STATUSES = (
    Enrollment.Status.CONFIRMED,
    Enrollment.Status.WAITLISTED,
    Enrollment.Status.OFFERED,
)


class DomainError(Exception):
    def __init__(self, code, message, status):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def parse_as_of(value):
    if value is None or value == "":
        return timezone.now()
    if not isinstance(value, str):
        raise DomainError("invalid_request", "请求格式不正确。", 400)
    parsed = parse_datetime(value)
    if parsed is None:
        raise DomainError("invalid_request", "时间格式不正确。", 400)
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def normalize_coupon_code(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise DomainError("invalid_request", "优惠码格式不正确。", 400)
    code = value.strip().upper()
    return code or None


def annotated_courses():
    return Course.objects.annotate(
        confirmed_count=Count(
            "enrollments",
            filter=Q(enrollments__status=Enrollment.Status.CONFIRMED),
        ),
        offered_count=Count(
            "enrollments",
            filter=Q(enrollments__status=Enrollment.Status.OFFERED),
        ),
        waitlist_count=Count(
            "enrollments",
            filter=Q(enrollments__status=Enrollment.Status.WAITLISTED),
        ),
    )


def get_course_or_none(pk):
    return annotated_courses().filter(pk=pk).first()


def serialize_course(course):
    confirmed = getattr(course, "confirmed_count", 0)
    offered = getattr(course, "offered_count", 0)
    waitlisted = getattr(course, "waitlist_count", 0)
    remaining = max(course.capacity - confirmed - offered, 0)
    return {
        "id": course.id,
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
        "id": enrollment.id,
        "member_id": enrollment.member_id,
        "course_id": enrollment.course_id,
        "status": enrollment.status,
        "price_cents": enrollment.price_cents,
        "subtotal_cents": enrollment.quote_subtotal_cents,
        "discount_cents": enrollment.discount_cents,
        "coupon_code": enrollment.coupon_code,
        "created_at": enrollment.created_at.isoformat(),
        "cancelled_at": enrollment.cancelled_at.isoformat()
        if enrollment.cancelled_at
        else None,
        "offer_expires_at": enrollment.offer_expires_at.isoformat()
        if enrollment.offer_expires_at
        else None,
        "waitlist_position": enrollment.waitlist_position,
        "refund_cents": enrollment.refund_total_cents,
    }


def serialize_ledger(entry):
    return {
        "id": entry.id,
        "enrollment_id": entry.enrollment_id,
        "kind": entry.kind,
        "amount_cents": entry.amount_cents,
        "memo": entry.memo,
        "created_at": entry.created_at.isoformat(),
    }


def _lock_course(course_id):
    course = Course.objects.select_for_update().filter(pk=course_id).first()
    if course is None:
        raise DomainError("course_not_found", "未找到该课程。", 404)
    return course


def _occupied(course):
    return course.enrollments.filter(
        status__in=(Enrollment.Status.CONFIRMED, Enrollment.Status.OFFERED)
    ).count()


def _quote(course, raw_coupon_code, now):
    subtotal = course.price_cents
    if (
        course.early_bird_price_cents is not None
        and course.early_bird_until is not None
        and now < course.early_bird_until
    ):
        subtotal = course.early_bird_price_cents

    code = normalize_coupon_code(raw_coupon_code)
    if code is None:
        return subtotal, 0, None, None

    coupon = Coupon.objects.filter(code=code).first()
    if coupon is None:
        raise DomainError("invalid_coupon", "优惠码不可用。", 400)
    if not coupon.active:
        raise DomainError("invalid_coupon", "优惠码不可用。", 400)
    if coupon.valid_from is not None and now < coupon.valid_from:
        raise DomainError("invalid_coupon", "优惠码不可用。", 400)
    if coupon.valid_until is not None and now >= coupon.valid_until:
        raise DomainError("invalid_coupon", "优惠码不可用。", 400)
    discount = min(
        (subtotal * coupon.percent_off + 50) // 100,
        coupon.max_discount_cents,
    )
    return subtotal, discount, coupon, coupon.code


def _promote_next(course, now):
    if course.enrollments.filter(status=Enrollment.Status.OFFERED).exists():
        return None
    if _occupied(course) >= course.capacity:
        return None
    next_entry = (
        course.enrollments.filter(status=Enrollment.Status.WAITLISTED)
        .order_by("created_at", "id")
        .first()
    )
    if next_entry is None:
        return None
    next_entry.status = Enrollment.Status.OFFERED
    next_entry.offer_expires_at = now + timedelta(hours=24)
    next_entry.save(update_fields=["status", "offer_expires_at"])
    return next_entry.pk


def create_enrollment(member_id, course_id, raw_coupon_code=None, now=None):
    now = now or timezone.now()
    with transaction.atomic():
        member = Member.objects.filter(pk=member_id).first()
        if member is None:
            raise DomainError("member_not_found", "未找到该学员。", 404)
        course = _lock_course(course_id)
        if now >= course.start_at:
            raise DomainError("course_started", "课程已开始，无法报名。", 409)
        if course.enrollments.filter(member=member, status__in=OPEN_STATUSES).exists():
            raise DomainError("already_enrolled", "该学员已在本课程报名。", 409)

        subtotal, discount, coupon, code = _quote(course, raw_coupon_code, now)
        if coupon is not None and Enrollment.objects.filter(
            member=member,
            coupon=coupon,
            status__in=OPEN_STATUSES,
        ).exists():
            raise DomainError("coupon_already_used", "该学员已占用这个优惠码。", 409)

        occupied = _occupied(course)
        has_waitlist = course.enrollments.filter(
            status=Enrollment.Status.WAITLISTED
        ).exists()
        status = (
            Enrollment.Status.CONFIRMED
            if occupied < course.capacity and not has_waitlist
            else Enrollment.Status.WAITLISTED
        )
        try:
            with transaction.atomic():
                enrollment = Enrollment.objects.create(
                    member=member,
                    course=course,
                    status=status,
                    price_cents=subtotal - discount,
                    subtotal_cents=subtotal,
                    discount_cents=discount,
                    coupon=coupon,
                    coupon_code=code,
                )
        except IntegrityError as exc:
            detail = str(exc)
            if "uniq_active_coupon_member" in detail:
                raise DomainError("coupon_already_used", "该学员已占用这个优惠码。", 409)
            if "uniq_open_enrollment_member_course" in detail:
                raise DomainError("already_enrolled", "该学员已在本课程报名。", 409)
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
            raise DomainError("enrollment_not_found", "未找到该报名。", 404)
        course = _lock_course(probe.course_id)
        enrollment = Enrollment.objects.select_for_update().filter(pk=enrollment_id).first()
        if enrollment is None:
            raise DomainError("enrollment_not_found", "未找到该报名。", 404)

        if enrollment.status == Enrollment.Status.CANCELLED:
            return enrollment, enrollment.refund_total_cents, None
        if enrollment.status in (Enrollment.Status.DECLINED, Enrollment.Status.EXPIRED):
            raise DomainError("not_cancellable", "该报名当前不可取消。", 409)

        previous_status = enrollment.status
        promoted_id = None
        refund_cents = 0

        if previous_status == Enrollment.Status.CONFIRMED:
            if now >= course.start_at:
                raise DomainError("course_started", "课程已开始，无法取消。", 409)
            lead = course.start_at - now
            if lead >= timedelta(days=7):
                percent = 100
            elif lead >= timedelta(hours=48):
                percent = 80
            else:
                percent = 50
            refund_cents = (enrollment.price_cents * percent + 50) // 100

        enrollment.status = Enrollment.Status.CANCELLED
        enrollment.cancelled_at = now
        enrollment.offer_expires_at = None
        enrollment.save(update_fields=["status", "cancelled_at", "offer_expires_at"])

        if previous_status == Enrollment.Status.CONFIRMED:
            LedgerEntry.objects.create(
                member=enrollment.member,
                enrollment=enrollment,
                kind=LedgerEntry.Kind.REFUND,
                amount_cents=refund_cents,
                memo="取消报名退款",
            )

        if previous_status in (Enrollment.Status.CONFIRMED, Enrollment.Status.OFFERED):
            promoted_id = _promote_next(course, now)
        return enrollment, refund_cents, promoted_id


def accept_offer(enrollment_id, now=None):
    now = now or timezone.now()
    with transaction.atomic():
        probe = Enrollment.objects.filter(pk=enrollment_id).only("course_id").first()
        if probe is None:
            raise DomainError("enrollment_not_found", "未找到该报名。", 404)
        course = _lock_course(probe.course_id)
        enrollment = Enrollment.objects.select_for_update().filter(pk=enrollment_id).first()
        if enrollment is None:
            raise DomainError("enrollment_not_found", "未找到该报名。", 404)
        if enrollment.status != Enrollment.Status.OFFERED:
            raise DomainError("not_offered", "该报名当前不是待确认邀约。", 409)
        if enrollment.offer_expires_at is not None and now >= enrollment.offer_expires_at:
            raise DomainError("offer_expired", "候补邀约已过期。", 409)
        if now >= course.start_at:
            raise DomainError("course_started", "课程已开始，无法确认名额。", 409)

        enrollment.status = Enrollment.Status.CONFIRMED
        enrollment.offer_expires_at = None
        enrollment.save(update_fields=["status", "offer_expires_at"])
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
            raise DomainError("enrollment_not_found", "未找到该报名。", 404)
        course = _lock_course(probe.course_id)
        enrollment = Enrollment.objects.select_for_update().filter(pk=enrollment_id).first()
        if enrollment is None:
            raise DomainError("enrollment_not_found", "未找到该报名。", 404)
        if enrollment.status != Enrollment.Status.OFFERED:
            raise DomainError("not_offered", "该报名当前不是待确认邀约。", 409)

        enrollment.status = Enrollment.Status.DECLINED
        enrollment.cancelled_at = now
        enrollment.offer_expires_at = None
        enrollment.save(update_fields=["status", "cancelled_at", "offer_expires_at"])
        promoted_id = _promote_next(course, now)
        return enrollment, promoted_id


def sweep_expired_offers(as_of=None):
    now = parse_as_of(as_of)
    with transaction.atomic():
        course_ids = list(
            Enrollment.objects.filter(
                status=Enrollment.Status.OFFERED,
                offer_expires_at__lte=now,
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
                    Enrollment.objects.select_for_update()
                    .filter(
                        course=course,
                        status=Enrollment.Status.OFFERED,
                        offer_expires_at__lte=now,
                    )
                    .order_by("offer_expires_at", "id")
                    .first()
                )
                if enrollment is None:
                    break
                enrollment.status = Enrollment.Status.EXPIRED
                enrollment.cancelled_at = now
                enrollment.offer_expires_at = None
                enrollment.save(
                    update_fields=["status", "cancelled_at", "offer_expires_at"]
                )
                expired_count += 1
            promoted_id = _promote_next(course, now)
            if promoted_id is not None:
                promoted_ids.append(promoted_id)
        return expired_count, promoted_ids
