import json
import re
from datetime import timedelta
from html.parser import HTMLParser

from django.apps import apps
from django.db import connection
from django.test import Client
from django.utils import timezone

from enrollments.models import Course, Enrollment, LedgerEntry, Member


ACTIVE = ("confirmed", "waitlisted", "offered")


def make_member(name="测试学员", email=None):
    email = email or f"member-{Member.objects.count() + 1}@example.test"
    return Member.objects.create(name=name, email=email)


def make_course(
    title="测试课程",
    code=None,
    start_at=None,
    capacity=5,
    price_cents=10000,
    **extra,
):
    code = code or f"T-{Course.objects.count() + 1:03d}"
    start_at = start_at or (timezone.now() + timedelta(days=7))
    return Course.objects.create(
        code=code,
        title=title,
        start_at=start_at,
        capacity=capacity,
        price_cents=price_cents,
        **extra,
    )


def make_coupon(
    code,
    percent_off=10,
    max_discount_cents=99999,
    active=True,
    valid_from=None,
    valid_until=None,
):
    Coupon = apps.get_model("enrollments", "Coupon")
    return Coupon.objects.create(
        code=code.upper(),
        percent_off=percent_off,
        max_discount_cents=max_discount_cents,
        active=active,
        valid_from=valid_from,
        valid_until=valid_until,
    )


def post_json(client, path, payload):
    return client.post(
        path,
        data=json.dumps(payload),
        content_type="application/json",
    )


def enroll(client, member, course, coupon_code=None):
    payload = {"member_id": member.pk, "course_id": course.pk}
    if coupon_code is not None:
        payload["coupon_code"] = coupon_code
    return post_json(client, "/api/enrollments/", payload)


def get_json(client, path):
    response = client.get(path)
    return response, response.json()


def course_json(client, course):
    response = client.get(f"/api/courses/{course.pk}/")
    return response, response.json()


def member_json(client, member):
    response = client.get(f"/api/members/{member.pk}/")
    return response, response.json()


def enrollment_for(member, course, statuses=None):
    queryset = Enrollment.objects.filter(member=member, course=course)
    if statuses is not None:
        queryset = queryset.filter(status__in=statuses)
    return queryset.order_by("-created_at", "-id").first()


def ledger_entries(enrollment, kind=None):
    queryset = LedgerEntry.objects.filter(enrollment=enrollment)
    if kind is not None:
        queryset = queryset.filter(kind=kind)
    return queryset.order_by("created_at", "id")


class _BodyTextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_body = False
        self.skip_depth = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "body":
            self.in_body = True
        if tag in ("script", "style", "noscript"):
            self.skip_depth += 1

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "body":
            self.in_body = False
        if tag in ("script", "style", "noscript") and self.skip_depth:
            self.skip_depth -= 1

    def handle_data(self, data):
        if self.in_body and self.skip_depth == 0:
            text = data.strip()
            if text:
                self.parts.append(text)


def visible_text(html):
    parser = _BodyTextParser()
    parser.feed(html)
    parser.close()
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def assert_chinese_page(testcase, response):
    testcase.assertEqual(response.status_code, 200)
    text = visible_text(response.content.decode("utf-8"))
    latin = re.findall(r"[A-Za-z]+", text)
    testcase.assertFalse(
        latin,
        msg=f"可见页面文案含拉丁字母 {latin[:10]}; text={text[:500]}",
    )
    return text


def install_slow_insert_trigger(model, seconds=0.08):
    table = model._meta.db_table
    function_name = "verifier_slow_insert"
    trigger_name = "verifier_slow_insert_trigger"
    with connection.cursor() as cursor:
        cursor.execute(
            f"CREATE OR REPLACE FUNCTION {function_name}() RETURNS trigger "
            f"LANGUAGE plpgsql AS $$ BEGIN PERFORM pg_sleep({float(seconds)}); RETURN NEW; END; $$"
        )
        cursor.execute(f'DROP TRIGGER IF EXISTS {trigger_name} ON "{table}"')
        cursor.execute(
            f'CREATE TRIGGER {trigger_name} BEFORE INSERT ON "{table}" '
            f"FOR EACH ROW EXECUTE FUNCTION {function_name}()"
        )


def remove_slow_insert_trigger(model):
    table = model._meta.db_table
    function_name = "verifier_slow_insert"
    trigger_name = "verifier_slow_insert_trigger"
    with connection.cursor() as cursor:
        cursor.execute(f'DROP TRIGGER IF EXISTS {trigger_name} ON "{table}"')
        cursor.execute(f"DROP FUNCTION IF EXISTS {function_name}()")


def new_client():
    return Client()
