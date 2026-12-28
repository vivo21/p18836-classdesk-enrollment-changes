from datetime import timedelta

from django.core.management import call_command
from django.test import Client, TestCase
from django.utils import timezone

from enrollments.models import Course, Enrollment, LedgerEntry, Member

from .support import (
    assert_chinese_page,
    enroll,
    ledger_entries,
    make_course,
    make_member,
    member_json,
    post_json,
)


class RegressionTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.member = make_member("回归学员")
        self.course = make_course(title="回归测试课", capacity=5, price_cents=10000)

    def test_regression_home_and_detail_are_rendered(self):
        response = enroll(self.client, self.member, self.course)
        self.assertEqual(response.status_code, 201)
        home = self.client.get("/")
        text = assert_chinese_page(self, home)
        self.assertIn("课程总览", text)
        self.assertIn("回归测试课", text)
        detail = self.client.get(f"/courses/{self.course.pk}/")
        detail_text = assert_chinese_page(self, detail)
        self.assertIn("回归测试课", detail_text)
        self.assertIn("选择学员", detail_text)
        self.assertIn("已确认", detail_text)

    def test_regression_form_enroll_confirm_and_redirect(self):
        response = self.client.post(
            f"/courses/{self.course.pk}/enroll/",
            data={"member_id": self.member.pk},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        enrollment = Enrollment.objects.get(member=self.member, course=self.course)
        self.assertEqual(enrollment.status, "confirmed")
        self.assertEqual(ledger_entries(enrollment, "charge").count(), 1)
        self.assertEqual(ledger_entries(enrollment, "charge").first().amount_cents, 10000)
        text = assert_chinese_page(self, response)
        self.assertIn("已确认", text)
        self.assertIn("回归学员", text)

    def test_regression_form_cancel_redirects_to_member(self):
        enrollment_id = enroll(self.client, self.member, self.course).json()["enrollment"]["id"]
        response = self.client.post(
            f"/enrollments/{enrollment_id}/cancel/",
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Enrollment.objects.get(pk=enrollment_id).status, "cancelled")
        text = assert_chinese_page(self, response)
        self.assertIn("已取消", text)
        self.assertIn("退款", text)
        self.assertEqual(ledger_entries(Enrollment.objects.get(pk=enrollment_id), "refund").count(), 1)

    def test_regression_api_errors(self):
        malformed = self.client.post(
            "/api/enrollments/", data="{", content_type="application/json"
        )
        self.assertEqual(malformed.status_code, 400)
        self.assertEqual(malformed.json()["error"], "invalid_request")
        wrong_type = self.client.post(
            "/api/enrollments/",
            data='{"member_id": "1", "course_id": 1}',
            content_type="application/json",
        )
        self.assertEqual(wrong_type.status_code, 400)
        self.assertEqual(wrong_type.json()["error"], "invalid_request")
        missing_member = post_json(
            self.client,
            "/api/enrollments/",
            {"member_id": 999999, "course_id": self.course.pk},
        )
        self.assertEqual(missing_member.status_code, 404)
        self.assertEqual(missing_member.json()["error"], "member_not_found")
        missing_course = self.client.post(
            "/api/enrollments/",
            data=f'{{"member_id": {self.member.pk}, "course_id": 999999}}',
            content_type="application/json",
        )
        self.assertEqual(missing_course.status_code, 404)
        self.assertEqual(missing_course.json()["error"], "course_not_found")
        unknown = self.client.get("/api/courses/999999/")
        self.assertEqual(unknown.status_code, 404)
        self.assertEqual(unknown.json()["error"], "course_not_found")

    def test_regression_course_started_enrollment_rejected(self):
        course = Course.objects.create(
            code="STARTED-1",
            title="已开课课程",
            start_at=timezone.now() - timedelta(hours=1),
            capacity=5,
            price_cents=10000,
        )
        response = enroll(self.client, self.member, course)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "course_started")
        self.assertEqual(Enrollment.objects.filter(course=course).count(), 0)
        self.assertEqual(LedgerEntry.objects.filter(enrollment__course=course).count(), 0)

    def test_regression_member_ledger_matches_api(self):
        second_course = make_course(title="回归第二课", capacity=5, price_cents=6300)
        enroll(self.client, self.member, self.course)
        enroll(self.client, self.member, second_course)
        response, body = member_json(self.client, self.member)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(body["enrollments"]), 2)
        charges = [entry for entry in body["ledger"] if entry["kind"] == "charge"]
        self.assertEqual(len(charges), 2)
        self.assertEqual(sum(entry["amount_cents"] for entry in charges), 16300)
        self.assertEqual(
            LedgerEntry.objects.filter(member=self.member, kind="charge").count(), 2
        )

    def test_regression_seed_demo_counts(self):
        call_command(
            "seed_demo",
            reset=True,
            anchor="2026-12-28T22:00:00+08:00",
            verbosity=0,
        )
        self.assertEqual(Member.objects.count(), 8)
        self.assertEqual(Course.objects.count(), 6)
        self.assertEqual(Enrollment.objects.count(), 18)
        self.assertEqual(LedgerEntry.objects.count(), 18)
