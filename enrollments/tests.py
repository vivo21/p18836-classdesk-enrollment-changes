import json
from datetime import timedelta

from django.test import Client, TestCase
from django.utils import timezone

from .models import Course, Enrollment, LedgerEntry, Member


class BaselineFlowTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.member = Member.objects.create(name="测试学员", email="test@example.test")
        self.course = Course.objects.create(
            code="T-001",
            title="测试课程",
            start_at=timezone.now() + timedelta(days=7),
            capacity=2,
            price_cents=12300,
        )

    def test_enroll_confirms_and_charges_once(self):
        response = self.client.post(
            "/api/enrollments/",
            data=json.dumps({"member_id": self.member.pk, "course_id": self.course.pk}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(data["enrollment"]["status"], "confirmed")
        self.assertEqual(data["charged_cents"], 12300)
        self.assertEqual(
            LedgerEntry.objects.filter(enrollment_id=data["enrollment"]["id"]).count(), 1
        )

    def test_cancel_sets_cancelled_status(self):
        enrollment = Enrollment.objects.create(
            member=self.member, course=self.course, price_cents=12300
        )
        response = self.client.post(f"/api/enrollments/{enrollment.pk}/cancel/")
        self.assertEqual(response.status_code, 200)
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.status, Enrollment.Status.CANCELLED)

    def test_missing_course_returns_404(self):
        response = self.client.post(
            "/api/enrollments/",
            data=json.dumps({"member_id": self.member.pk, "course_id": 999999}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"], "course_not_found")

    def test_homepage_renders(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "测试课程")
