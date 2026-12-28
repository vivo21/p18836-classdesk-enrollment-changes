import json

from django.contrib import messages
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import Course, Enrollment, LedgerEntry, Member


def _money_text(cents):
    amount = int(cents or 0)
    return f"¥{amount // 100}.{amount % 100:02d}"


def _course_counts(course):
    confirmed = course.enrollments.filter(status=Enrollment.Status.CONFIRMED).count()
    remaining = max(course.capacity - confirmed, 0)
    return {"confirmed_count": confirmed, "remaining": remaining, "is_full": remaining == 0}


def _serialize_course(course):
    counts = _course_counts(course)
    return {
        "id": course.id,
        "code": course.code,
        "title": course.title,
        "start_at": course.start_at.isoformat(),
        "capacity": course.capacity,
        "price_cents": course.price_cents,
        "confirmed_count": counts["confirmed_count"],
        "remaining": counts["remaining"],
        "is_full": counts["is_full"],
    }


def _serialize_enrollment(enrollment):
    return {
        "id": enrollment.id,
        "member_id": enrollment.member_id,
        "course_id": enrollment.course_id,
        "status": enrollment.status,
        "price_cents": enrollment.price_cents,
        "created_at": enrollment.created_at.isoformat(),
        "cancelled_at": enrollment.cancelled_at.isoformat() if enrollment.cancelled_at else None,
    }


def _error(code, status, message):
    return JsonResponse({"error": code, "message": message}, status=status)


def _bad_request(message="请求格式不正确。"):
    return _error("invalid_request", 400, message)


def _integer(value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("expected integer")
    return value


def _enroll(member_id, course_id):
    """Old v1 behavior: count confirmed seats, insert, then charge."""
    try:
        member_id = _integer(member_id)
        course_id = _integer(course_id)
    except (TypeError, ValueError):
        return None, _bad_request()

    member = Member.objects.filter(pk=member_id).first()
    if member is None:
        return None, _error("member_not_found", 404, "未找到该学员。")
    course = Course.objects.filter(pk=course_id).first()
    if course is None:
        return None, _error("course_not_found", 404, "未找到该课程。")
    if timezone.now() >= course.start_at:
        return None, _error("course_started", 409, "课程已开始，无法报名。")

    with transaction.atomic():
        confirmed = course.enrollments.filter(status=Enrollment.Status.CONFIRMED).count()
        if confirmed >= course.capacity:
            return None, _error("course_full", 409, "课程名额已满。")
        enrollment = Enrollment.objects.create(
            member=member,
            course=course,
            status=Enrollment.Status.CONFIRMED,
            price_cents=course.price_cents,
        )
        LedgerEntry.objects.create(
            member=member,
            enrollment=enrollment,
            kind=LedgerEntry.Kind.CHARGE,
            amount_cents=course.price_cents,
            memo="课程报名收费",
        )
    return {"enrollment": enrollment, "charged_cents": course.price_cents}, None


def home(request):
    courses = list(Course.objects.filter(is_published=True).order_by("start_at", "id"))
    for course in courses:
        counts = _course_counts(course)
        course.confirmed_count = counts["confirmed_count"]
        course.remaining = counts["remaining"]
        course.is_full = counts["is_full"]
    return render(
        request,
        "home.html",
        {"courses": courses, "member_count": Member.objects.count()},
    )


def course_detail(request, pk):
    course = get_object_or_404(Course, pk=pk)
    counts = _course_counts(course)
    course.confirmed_count = counts["confirmed_count"]
    course.remaining = counts["remaining"]
    course.is_full = counts["is_full"]
    confirmed = (
        course.enrollments.filter(status=Enrollment.Status.CONFIRMED)
        .select_related("member")
        .order_by("created_at", "id")
    )
    return render(
        request,
        "course_detail.html",
        {
            "course": course,
            "confirmed": confirmed,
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
    result, error = _enroll(member_id, course.pk)
    if error is not None:
        messages.error(request, "报名未完成：请检查学员与名额。")
    else:
        messages.success(request, f"报名成功，已收取 {_money_text(result['charged_cents'])}。")
    return redirect("course_detail", pk=course.pk)


@require_POST
def enrollment_cancel_form(request, pk):
    enrollment = get_object_or_404(Enrollment.objects.select_related("member", "course"), pk=pk)
    if enrollment.status == Enrollment.Status.CONFIRMED:
        enrollment.status = Enrollment.Status.CANCELLED
        enrollment.cancelled_at = timezone.now()
        enrollment.save(update_fields=["status", "cancelled_at"])
    messages.success(request, "报名已取消。")
    return redirect("member_detail", pk=enrollment.member_id)


@csrf_exempt
@require_POST
def api_create_enrollment(request):
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _bad_request()
    if not isinstance(body, dict):
        return _bad_request()
    result, error = _enroll(body.get("member_id"), body.get("course_id"))
    if error is not None:
        return error
    return JsonResponse(
        {
            "enrollment": _serialize_enrollment(result["enrollment"]),
            "charged_cents": result["charged_cents"],
        },
        status=201,
    )


@csrf_exempt
@require_POST
def api_cancel_enrollment(request, pk):
    enrollment = Enrollment.objects.filter(pk=pk).first()
    if enrollment is None:
        return _error("enrollment_not_found", 404, "未找到该报名。")
    if enrollment.status == Enrollment.Status.CONFIRMED:
        enrollment.status = Enrollment.Status.CANCELLED
        enrollment.cancelled_at = timezone.now()
        enrollment.save(update_fields=["status", "cancelled_at"])
    return JsonResponse(
        {"enrollment": _serialize_enrollment(enrollment), "refund_cents": 0},
        status=200,
    )


def api_course_list(request):
    courses = list(Course.objects.filter(is_published=True).order_by("start_at", "id"))
    return JsonResponse({"courses": [_serialize_course(course) for course in courses]})


def api_course_detail(request, pk):
    course = Course.objects.filter(pk=pk).first()
    if course is None:
        return _error("course_not_found", 404, "未找到该课程。")
    return JsonResponse(_serialize_course(course))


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
            "enrollments": [_serialize_enrollment(item) for item in enrollments],
            "ledger": [
                {
                    "id": entry.id,
                    "enrollment_id": entry.enrollment_id,
                    "kind": entry.kind,
                    "amount_cents": entry.amount_cents,
                    "memo": entry.memo,
                    "created_at": entry.created_at.isoformat(),
                }
                for entry in entries
            ],
        }
    )
