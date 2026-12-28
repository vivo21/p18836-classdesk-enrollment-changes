import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

from django.db import connections
from django.test import Client, TestCase, TransactionTestCase
from django.utils import timezone

from enrollments.models import Course, Enrollment, LedgerEntry

from .support import (
    assert_chinese_page,
    enroll,
    install_slow_insert_trigger,
    ledger_entries,
    make_course,
    make_member,
    member_json,
    remove_slow_insert_trigger,
)


class RefundTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.member = make_member("退款学员")

    def _enroll(self, price_cents=10000, start_delta=timedelta(days=8), member=None):
        course = make_course(
            title="结课规则课",
            capacity=5,
            price_cents=price_cents,
            start_at=timezone.now() + start_delta,
        )
        response = enroll(self.client, member or self.member, course)
        self.assertEqual(response.status_code, 201)
        return course, response.json()["enrollment"]["id"]

    def _cancel(self, enrollment_id):
        return self.client.post(f"/api/enrollments/{enrollment_id}/cancel/")

    def test_cr3_full_refund_at_least_seven_days(self):
        _, enrollment_id = self._enroll(price_cents=10000, start_delta=timedelta(days=8))
        response = self._cancel(enrollment_id)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["refund_cents"], 10000)
        self.assertEqual(body["enrollment"]["status"], "cancelled")
        enrollment = Enrollment.objects.get(pk=enrollment_id)
        self.assertEqual(ledger_entries(enrollment, "charge").count(), 1)
        refunds = ledger_entries(enrollment, "refund")
        self.assertEqual(refunds.count(), 1)
        self.assertEqual(refunds.first().amount_cents, 10000)

    def test_cr3_eighty_percent_between_48h_and_7d(self):
        _, enrollment_id = self._enroll(price_cents=12345, start_delta=timedelta(days=6))
        response = self._cancel(enrollment_id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["refund_cents"], 9876)

    def test_cr3_fifty_percent_under_48h_half_up(self):
        _, enrollment_id = self._enroll(price_cents=7885, start_delta=timedelta(hours=47))
        response = self._cancel(enrollment_id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["refund_cents"], 3943)
        self.assertEqual(
            ledger_entries(Enrollment.objects.get(pk=enrollment_id), "refund").first().amount_cents,
            3943,
        )

    def test_cr3_boundary_48h_is_eighty_percent(self):
        _, enrollment_id = self._enroll(
            price_cents=10000, start_delta=timedelta(hours=48, minutes=2)
        )
        response = self._cancel(enrollment_id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["refund_cents"], 8000)

    def test_cr3_boundary_seven_days_is_full_refund(self):
        _, enrollment_id = self._enroll(
            price_cents=10000, start_delta=timedelta(days=7, minutes=2)
        )
        response = self._cancel(enrollment_id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["refund_cents"], 10000)

        other_member = make_member("临界前学员")
        _, other_id = self._enroll(
            price_cents=10000,
            start_delta=timedelta(days=6, hours=23, minutes=58),
            member=other_member,
        )
        response = self._cancel(other_id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["refund_cents"], 8000)

    def test_cr3_exact_seven_days_48_hours_and_one_second_less(self):
        fixed = timezone.now().replace(microsecond=0)
        scenarios = (
            (timedelta(days=7), 10000),
            (timedelta(hours=48), 8000),
            (timedelta(hours=48) - timedelta(seconds=1), 5000),
            (timedelta(days=7) - timedelta(seconds=1), 8000),
        )
        for index, (delta, expected) in enumerate(scenarios):
            with self.subTest(delta=delta):
                member = make_member(f"精确边界学员{index}")
                course = make_course(
                    title=f"精确边界课程{index}",
                    code=f"EXACT-{index}",
                    capacity=5,
                    price_cents=10000,
                    start_at=fixed + delta,
                )
                with patch("django.utils.timezone.now", return_value=fixed):
                    enrolled = enroll(self.client, member, course)
                    self.assertEqual(enrolled.status_code, 201)
                    enrollment_id = enrolled.json()["enrollment"]["id"]
                    response = self.client.post(
                        f"/api/enrollments/{enrollment_id}/cancel/"
                    )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["refund_cents"], expected)

    def test_cr3_started_course_cancel_rejected(self):
        course, enrollment_id = self._enroll(price_cents=10000, start_delta=timedelta(days=1))
        Course.objects.filter(pk=course.pk).update(start_at=timezone.now() - timedelta(hours=1))
        response = self._cancel(enrollment_id)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "course_started")
        enrollment = Enrollment.objects.get(pk=enrollment_id)
        self.assertEqual(enrollment.status, "confirmed")
        self.assertEqual(ledger_entries(enrollment, "charge").count(), 1)
        self.assertEqual(ledger_entries(enrollment, "refund").count(), 0)

    def test_cr3_waitlisted_cancel_refunds_zero_and_no_promotion(self):
        course = make_course(title="候补退款课", capacity=1, price_cents=10000)
        first_member = make_member("候补退款先确认")
        self.assertEqual(enroll(self.client, first_member, course).status_code, 201)
        waiting_member = make_member("候补退款排队甲")
        later_member = make_member("候补退款排队乙")
        waiting = enroll(self.client, waiting_member, course)
        later = enroll(self.client, later_member, course)
        self.assertEqual(waiting.json()["enrollment"]["status"], "waitlisted")
        waiting_id = waiting.json()["enrollment"]["id"]
        later_id = later.json()["enrollment"]["id"]

        response = self._cancel(waiting_id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["refund_cents"], 0)
        self.assertIsNone(response.json()["promoted_enrollment_id"])
        self.assertEqual(Enrollment.objects.get(pk=waiting_id).status, "cancelled")
        self.assertEqual(Enrollment.objects.get(pk=later_id).status, "waitlisted")
        self.assertEqual(ledger_entries(Enrollment.objects.get(pk=waiting_id)).count(), 0)

    def test_cr3_offered_cancel_releases_and_promotes_next(self):
        course = make_course(title="邀约退款课", capacity=1, price_cents=10000)
        first_member = make_member("邀约退款先确认")
        offered_member = make_member("邀约退款待确认")
        next_member = make_member("邀约退款下一位")
        first_id = enroll(self.client, first_member, course).json()["enrollment"]["id"]
        offered_id = enroll(self.client, offered_member, course).json()["enrollment"]["id"]
        next_id = enroll(self.client, next_member, course).json()["enrollment"]["id"]
        self.assertEqual(self._cancel(first_id).status_code, 200)
        self.assertEqual(Enrollment.objects.get(pk=offered_id).status, "offered")

        response = self._cancel(offered_id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["refund_cents"], 0)
        self.assertEqual(response.json()["promoted_enrollment_id"], next_id)
        self.assertEqual(Enrollment.objects.get(pk=offered_id).status, "cancelled")
        self.assertEqual(Enrollment.objects.get(pk=next_id).status, "offered")
        self.assertEqual(ledger_entries(Enrollment.objects.get(pk=offered_id)).count(), 0)

    def test_cr3_repeated_cancel_is_idempotent_single_refund(self):
        _, enrollment_id = self._enroll(price_cents=10000, start_delta=timedelta(days=6))
        first = self._cancel(enrollment_id)
        second = self._cancel(enrollment_id)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json()["refund_cents"], 8000)
        self.assertEqual(second.json()["refund_cents"], 8000)
        enrollment = Enrollment.objects.get(pk=enrollment_id)
        self.assertEqual(enrollment.status, "cancelled")
        refunds = ledger_entries(enrollment, "refund")
        self.assertEqual(refunds.count(), 1)
        self.assertEqual(refunds.first().amount_cents, 8000)
        self.assertEqual(ledger_entries(enrollment, "charge").count(), 1)

    def test_cr3_refund_uses_locked_price_not_current_course_price(self):
        course, enrollment_id = self._enroll(price_cents=10000, start_delta=timedelta(days=8))
        Course.objects.filter(pk=course.pk).update(price_cents=30000)
        response = self._cancel(enrollment_id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["refund_cents"], 10000)

    def test_cr3_reenroll_uses_new_price_and_keeps_refund_history(self):
        course, first_id = self._enroll(
            price_cents=10000, start_delta=timedelta(days=8)
        )
        self.assertEqual(self._cancel(first_id).status_code, 200)
        Course.objects.filter(pk=course.pk).update(price_cents=12000)
        again = enroll(self.client, self.member, course)
        self.assertEqual(again.status_code, 201)
        second_id = again.json()["enrollment"]["id"]
        self.assertNotEqual(second_id, first_id)
        self.assertEqual(again.json()["enrollment"]["price_cents"], 12000)
        self.assertEqual(again.json()["charged_cents"], 12000)
        self.assertEqual(Enrollment.objects.get(pk=first_id).status, "cancelled")
        self.assertEqual(
            ledger_entries(Enrollment.objects.get(pk=first_id), "refund").count(), 1
        )
        self.assertEqual(
            ledger_entries(Enrollment.objects.get(pk=second_id), "charge").count(), 1
        )
        self.assertEqual(
            ledger_entries(Enrollment.objects.get(pk=second_id), "charge")
            .first()
            .amount_cents,
            12000,
        )

    def test_cr3_member_page_shows_chinese_refund_ledger(self):
        _, enrollment_id = self._enroll(price_cents=10000, start_delta=timedelta(days=8))
        self.assertEqual(self._cancel(enrollment_id).status_code, 200)
        _, body = member_json(self.client, self.member)
        refunds = [entry for entry in body["ledger"] if entry["kind"] == "refund"]
        self.assertEqual(len(refunds), 1)
        self.assertEqual(refunds[0]["amount_cents"], 10000)
        response = self.client.get(f"/members/{self.member.pk}/")
        text = assert_chinese_page(self, response)
        for label in ("已取消", "报名收费", "退款"):
            self.assertIn(label, text)


class RefundConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def test_cr3_concurrent_cancel_creates_one_refund(self):
        member = make_member("并发退款学员")
        course = make_course(
            title="并发退款课",
            capacity=5,
            price_cents=10000,
            start_at=timezone.now() + timedelta(days=8),
        )
        enrollment_id = enroll(Client(), member, course).json()["enrollment"]["id"]
        install_slow_insert_trigger(LedgerEntry, seconds=0.08)
        barrier = threading.Barrier(8)

        def worker(_):
            client = Client()
            try:
                barrier.wait(timeout=15)
                response = client.post(f"/api/enrollments/{enrollment_id}/cancel/")
                return response.status_code, response.json()
            finally:
                connections.close_all()

        try:
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(worker, range(8)))
        finally:
            remove_slow_insert_trigger(LedgerEntry)

        self.assertEqual([item[0] for item in results], [200] * 8, msg=f"并发结果={results}")
        self.assertTrue(all(item[1]["refund_cents"] == 10000 for item in results), msg=f"并发结果={results}")
        enrollment = Enrollment.objects.get(pk=enrollment_id)
        self.assertEqual(enrollment.status, "cancelled")
        refunds = ledger_entries(enrollment, "refund")
        self.assertEqual(refunds.count(), 1)
        self.assertEqual(refunds.first().amount_cents, 10000)
        self.assertEqual(ledger_entries(enrollment, "charge").count(), 1)
