import json

from django.contrib import messages
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import services
from .models import Course, Enrollment, Member


def _money_text(cents):
    amount = int(cents or 0)
    return f"¥{amount // 100}.{amount % 100:02d}"


def _error(code, status, message):
    return JsonResponse({"error": code, "message": message}, status=status)


def _bad_request(message="请求格式不正确。"):
    return _error("invalid_request", 400, message)


def _as_int(value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("expected integer")
    return value


def _json_body(request, allow_empty=False):
    raw = request.body.decode("utf-8")
    if not raw:
        if allow_empty:
            return {}
        raise ValueError("empty body")
    body = json.loads(raw)
    if not isinstance(body, dict):
        raise ValueError("expected object")
    return body


def _decorate_course(course):
    course.remaining = max(
        course.capacity - course.confirmed_count - course.offered_count, 0
    )
    course.is_full = course.remaining == 0
    course.early_bird_active = bool(
        course.early_bird_price_cents is not None
        and course.early_bird_until is not None
        and timezone.now() < course.early_bird_until
    )
    return course


def home(request):
    courses = [
        _decorate_course(course)
        for course in services.annotated_courses()
        .filter(is_published=True)
        .order_by("start_at", "id")
    ]
    return render(
        request,
        "home.html",
        {"courses": courses, "member_count": Member.objects.count()},
    )


def course_detail(request, pk):
    course = get_object_or_404(services.annotated_courses(), pk=pk)
    _decorate_course(course)
    course.can_enroll = timezone.now() < course.start_at
    confirmed = (
        course.enrollments.filter(status=Enrollment.Status.CONFIRMED)
        .select_related("member")
        .order_by("created_at", "id")
    )
    queue = (
        course.enrollments.filter(
            status__in=(Enrollment.Status.WAITLISTED, Enrollment.Status.OFFERED)
        )
        .select_related("member")
        .order_by("created_at", "id")
    )
    return render(
        request,
        "course_detail.html",
        {
            "course": course,
            "confirmed": confirmed,
            "queue": queue,
            "members": Member.objects.order_by("name", "id"),
        },
    )


def member_detail(request, pk):
    member = get_object_or_404(Member, pk=pk)
    enrollments = member.enrollments.select_related("course").order_by("created_at", "id")
    entries = member.ledger_entries.select_related("enrollment").order_by("created_at", "id")
    return render(
        request,
        "member_detail.html",
        {"member": member, "enrollments": enrollments, "entries": entries},
    )


@require_POST
def course_enroll_form(request, pk):
    course = get_object_or_404(Course, pk=pk)
    try:
        member_id = int(request.POST.get("member_id", ""))
    except (TypeError, ValueError):
        member_id = None
    coupon_code = request.POST.get("coupon_code", "")
    try:
        enrollment, charged = services.create_enrollment(member_id, course.pk, coupon_code)
    except services.DomainError as exc:
        messages.error(request, f"报名未完成：{exc.message}")
    else:
        if enrollment.status == Enrollment.Status.CONFIRMED:
            messages.success(request, f"报名成功，已收取 {_money_text(charged)}。")
        else:
            messages.success(request, "课程已满或已有候补，已加入候补队列。")
    return redirect("course_detail", pk=course.pk)


@require_POST
def enrollment_cancel_form(request, pk):
    probe = Enrollment.objects.filter(pk=pk).only("member_id", "course_id").first()
    if probe is None:
        raise Http404("enrollment not found")
    try:
        services.cancel_enrollment(pk)
    except services.DomainError as exc:
        messages.error(request, f"取消未完成：{exc.message}")
    else:
        messages.success(request, "报名已取消，账单已同步。")
    return redirect("member_detail", pk=probe.member_id)


@require_POST
def offer_accept_form(request, pk):
    probe = Enrollment.objects.filter(pk=pk).only("course_id").first()
    if probe is None:
        raise Http404("enrollment not found")
    try:
        services.accept_offer(pk)
    except services.DomainError as exc:
        messages.error(request, f"确认未完成：{exc.message}")
    else:
        messages.success(request, "名额已确认。")
    return redirect("course_detail", pk=probe.course_id)


@require_POST
def offer_decline_form(request, pk):
    probe = Enrollment.objects.filter(pk=pk).only("course_id").first()
    if probe is None:
        raise Http404("enrollment not found")
    try:
        services.decline_offer(pk)
    except services.DomainError as exc:
        messages.error(request, f"操作未完成：{exc.message}")
    else:
        messages.success(request, "已放弃待确认名额，名额已传给下一位。")
    return redirect("course_detail", pk=probe.course_id)


@csrf_exempt
@require_POST
def api_create_enrollment(request):
    try:
        body = _json_body(request)
        member_id = _as_int(body.get("member_id"))
        course_id = _as_int(body.get("course_id"))
        coupon_code = body.get("coupon_code")
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return _bad_request()
    try:
        enrollment, charged = services.create_enrollment(member_id, course_id, coupon_code)
    except services.DomainError as exc:
        return _error(exc.code, exc.status, exc.message)
    return JsonResponse(
        {
            "enrollment": services.serialize_enrollment(enrollment),
            "charged_cents": charged,
        },
        status=201,
    )


@csrf_exempt
@require_POST
def api_cancel_enrollment(request, pk):
    try:
        enrollment, refund_cents, promoted_id = services.cancel_enrollment(pk)
    except services.DomainError as exc:
        return _error(exc.code, exc.status, exc.message)
    return JsonResponse(
        {
            "enrollment": services.serialize_enrollment(enrollment),
            "refund_cents": refund_cents,
            "promoted_enrollment_id": promoted_id,
        },
        status=200,
    )


@csrf_exempt
@require_POST
def api_accept_offer(request, pk):
    try:
        enrollment, charged = services.accept_offer(pk)
    except services.DomainError as exc:
        return _error(exc.code, exc.status, exc.message)
    return JsonResponse(
        {
            "enrollment": services.serialize_enrollment(enrollment),
            "charged_cents": charged,
        },
        status=200,
    )


@csrf_exempt
@require_POST
def api_decline_offer(request, pk):
    try:
        enrollment, promoted_id = services.decline_offer(pk)
    except services.DomainError as exc:
        return _error(exc.code, exc.status, exc.message)
    return JsonResponse(
        {
            "enrollment": services.serialize_enrollment(enrollment),
            "promoted_enrollment_id": promoted_id,
        },
        status=200,
    )


@csrf_exempt
@require_POST
def api_sweep(request):
    try:
        body = _json_body(request, allow_empty=True)
        as_of = body.get("as_of")
        if as_of is not None and not isinstance(as_of, str):
            raise ValueError("expected date string")
        expired_count, promoted_ids = services.sweep_expired_offers(as_of)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return _bad_request()
    except services.DomainError as exc:
        return _error(exc.code, exc.status, exc.message)
    return JsonResponse(
        {"expired_count": expired_count, "promoted_ids": promoted_ids},
        status=200,
    )


def api_course_list(request):
    courses = services.annotated_courses().filter(is_published=True).order_by("start_at", "id")
    return JsonResponse({"courses": [services.serialize_course(course) for course in courses]})


def api_course_detail(request, pk):
    course = services.get_course_or_none(pk)
    if course is None:
        return _error("course_not_found", 404, "未找到该课程。")
    return JsonResponse(services.serialize_course(course))


def api_member_detail(request, pk):
    member = Member.objects.filter(pk=pk).first()
    if member is None:
        return _error("member_not_found", 404, "未找到该学员。")
    enrollments = member.enrollments.select_related("course").order_by("created_at", "id")
    entries = member.ledger_entries.order_by("created_at", "id")
    return JsonResponse(
        {
            "id": member.id,
            "name": member.name,
            "enrollments": [
                services.serialize_enrollment(enrollment) for enrollment in enrollments
            ],
            "ledger": [services.serialize_ledger(entry) for entry in entries],
        }
    )
