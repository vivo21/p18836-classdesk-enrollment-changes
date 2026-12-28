import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from unittest.mock import patch

from django.db import connection, connections
from django.test import Client, TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from enrollments.models import Course, Enrollment, LedgerEntry, Member

from .support import (
    ACTIVE,
    assert_chinese_page,
    course_json,
    enroll,
    enrollment_for,
    get_json,
    install_slow_insert_trigger,
    ledger_entries,
    make_course,
    make_member,
    member_json,
    post_json,
    remove_slow_insert_trigger,
)


class WaitlistTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.course = make_course(
            title="候补测试课",
            capacity=2,
            price_cents=10000,
            start_at=timezone.now() + timedelta(days=8),
        )
        self.members = [make_member(f"学员{index}") for index in range(1, 7)]

    def _enroll(self, member, course=None):
        return enroll(self.client, member, course or self.course)

    def _api_enrollment(self, member, enrollment_id):
        _, body = member_json(self.client, member)
        return next(item for item in body["enrollments"] if item["id"] == enrollment_id)

    def _offer_scenario(self):
        first_id = self._enroll(self.members[0]).json()["enrollment"]["id"]
        self._enroll(self.members[1])
        offered_id = self._enroll(self.members[2]).json()["enrollment"]["id"]
        next_id = self._enroll(self.members[3]).json()["enrollment"]["id"]
        self.client.post(f"/api/enrollments/{first_id}/cancel/")
        offered = self._api_enrollment(self.members[2], offered_id)
        expires_at = datetime.fromisoformat(offered["offer_expires_at"])
        return offered_id, expires_at, next_id

    def test_cr1_full_course_waitlists_without_charging(self):
        first = self._enroll(self.members[0])
        second = self._enroll(self.members[1])
        third = self._enroll(self.members[2])
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(third.status_code, 201)
        body = third.json()
        self.assertEqual(body["charged_cents"], 0)
        item = body["enrollment"]
        self.assertEqual(item["status"], "waitlisted")
        self.assertEqual(item["waitlist_position"], 1)
        self.assertIsNone(item["offer_expires_at"])
        self.assertEqual(ledger_entries(Enrollment.objects.get(pk=item["id"])).count(), 0)

        response, course = course_json(self.client, self.course)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(course["confirmed_count"], 2)
        self.assertEqual(course["offered_count"], 0)
        self.assertEqual(course["waitlist_count"], 1)
        self.assertEqual(course["remaining"], 0)
        self.assertTrue(course["is_full"])

    def test_cr1_duplicate_open_enrollment_is_rejected(self):
        first = self._enroll(self.members[0])
        self.assertEqual(first.status_code, 201)
        second = self._enroll(self.members[0])
        self.assertEqual(second.status_code, 409)
        self.assertEqual(second.json()["error"], "already_enrolled")
        self.assertEqual(
            Enrollment.objects.filter(member=self.members[0], course=self.course, status__in=ACTIVE).count(),
            1,
        )
        self.assertEqual(
            LedgerEntry.objects.filter(member=self.members[0], enrollment__course=self.course).count(),
            1,
        )

    def test_cr1_cancel_confirm_offers_fifo_and_holds_seat(self):
        confirmed = [self._enroll(self.members[0]).json()["enrollment"]["id"]]
        confirmed.append(self._enroll(self.members[1]).json()["enrollment"]["id"])
        waitlisted = []
        for member in self.members[2:5]:
            waitlisted.append(self._enroll(member).json()["enrollment"]["id"])

        before = timezone.now()
        response = self.client.post(f"/api/enrollments/{confirmed[0]}/cancel/")
        after = timezone.now()
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["refund_cents"], 10000)
        self.assertEqual(body["promoted_enrollment_id"], waitlisted[0])

        offered = self._api_enrollment(self.members[2], waitlisted[0])
        self.assertEqual(offered["status"], "offered")
        self.assertIsNone(offered["waitlist_position"])
        expires_at = datetime.fromisoformat(offered["offer_expires_at"])
        self.assertGreaterEqual(expires_at, before + timedelta(hours=24) - timedelta(seconds=2))
        self.assertLessEqual(expires_at, after + timedelta(hours=24) + timedelta(seconds=2))
        self.assertEqual(ledger_entries(Enrollment.objects.get(pk=waitlisted[0])).count(), 0)

        second = self._api_enrollment(self.members[3], waitlisted[1])
        third = self._api_enrollment(self.members[4], waitlisted[2])
        self.assertEqual((second["status"], second["waitlist_position"]), ("waitlisted", 1))
        self.assertEqual((third["status"], third["waitlist_position"]), ("waitlisted", 2))

        newcomer = self._enroll(self.members[5])
        self.assertEqual(newcomer.status_code, 201)
        self.assertEqual(newcomer.json()["enrollment"]["status"], "waitlisted")
        self.assertEqual(newcomer.json()["enrollment"]["waitlist_position"], 3)
        self.assertEqual(newcomer.json()["charged_cents"], 0)

        _, course = course_json(self.client, self.course)
        self.assertEqual(course["confirmed_count"], 1)
        self.assertEqual(course["offered_count"], 1)
        self.assertEqual(course["waitlist_count"], 3)
        self.assertEqual(course["remaining"], 0)

    def test_cr1_accept_offer_confirms_and_charges_once(self):
        first_id = self._enroll(self.members[0]).json()["enrollment"]["id"]
        self._enroll(self.members[1])
        waitlist_id = self._enroll(self.members[2]).json()["enrollment"]["id"]
        self.client.post(f"/api/enrollments/{first_id}/cancel/")

        response = self.client.post(f"/api/enrollments/{waitlist_id}/offer/accept/")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["charged_cents"], 10000)
        item = body["enrollment"]
        self.assertEqual(item["status"], "confirmed")
        self.assertIsNone(item["offer_expires_at"])
        self.assertIsNone(item["waitlist_position"])
        enrollment = Enrollment.objects.get(pk=waitlist_id)
        charges = ledger_entries(enrollment, "charge")
        self.assertEqual(charges.count(), 1)
        self.assertEqual(charges.first().amount_cents, 10000)

        again = self.client.post(f"/api/enrollments/{waitlist_id}/offer/accept/")
        self.assertEqual(again.status_code, 409)
        self.assertEqual(again.json()["error"], "not_offered")
        self.assertEqual(ledger_entries(enrollment, "charge").count(), 1)

    def test_cr1_decline_offer_promotes_next_without_charge(self):
        first_id = self._enroll(self.members[0]).json()["enrollment"]["id"]
        self._enroll(self.members[1])
        offered_id = self._enroll(self.members[2]).json()["enrollment"]["id"]
        next_id = self._enroll(self.members[3]).json()["enrollment"]["id"]
        self.client.post(f"/api/enrollments/{first_id}/cancel/")

        response = self.client.post(f"/api/enrollments/{offered_id}/offer/decline/")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["enrollment"]["status"], "declined")
        self.assertEqual(body["promoted_enrollment_id"], next_id)
        self.assertEqual(ledger_entries(Enrollment.objects.get(pk=offered_id)).count(), 0)
        self.assertEqual(ledger_entries(Enrollment.objects.get(pk=next_id)).count(), 0)
        _, course = course_json(self.client, self.course)
        self.assertEqual(course["confirmed_count"], 1)
        self.assertEqual(course["offered_count"], 1)
        self.assertEqual(course["waitlist_count"], 0)

    def test_cr1_sweep_expires_overdue_offer_and_is_idempotent(self):
        first_id = self._enroll(self.members[0]).json()["enrollment"]["id"]
        self._enroll(self.members[1])
        offered_id = self._enroll(self.members[2]).json()["enrollment"]["id"]
        next_id = self._enroll(self.members[3]).json()["enrollment"]["id"]
        self.client.post(f"/api/enrollments/{first_id}/cancel/")
        offered = self._api_enrollment(self.members[2], offered_id)
        as_of = datetime.fromisoformat(offered["offer_expires_at"]) + timedelta(seconds=1)

        response = post_json(self.client, "/api/ops/sweep/", {"as_of": as_of.isoformat()})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["expired_count"], 1)
        self.assertEqual(body["promoted_ids"], [next_id])

        expired = Enrollment.objects.get(pk=offered_id)
        self.assertEqual(expired.status, "expired")
        self.assertIsNotNone(expired.cancelled_at)
        promoted = self._api_enrollment(self.members[3], next_id)
        self.assertEqual(promoted["status"], "offered")
        promoted_expiry = datetime.fromisoformat(promoted["offer_expires_at"])
        self.assertEqual(promoted_expiry, as_of + timedelta(hours=24))

        again = post_json(self.client, "/api/ops/sweep/", {"as_of": as_of.isoformat()})
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.json(), {"expired_count": 0, "promoted_ids": []})
        self.assertEqual(ledger_entries(expired).count(), 0)

    def test_cr1_accept_after_sweep_is_not_offered(self):
        first_id = self._enroll(self.members[0]).json()["enrollment"]["id"]
        self._enroll(self.members[1])
        offered_id = self._enroll(self.members[2]).json()["enrollment"]["id"]
        self._enroll(self.members[3])
        self.client.post(f"/api/enrollments/{first_id}/cancel/")
        offered = self._api_enrollment(self.members[2], offered_id)
        as_of = datetime.fromisoformat(offered["offer_expires_at"]) + timedelta(seconds=1)
        post_json(self.client, "/api/ops/sweep/", {"as_of": as_of.isoformat()})

        response = self.client.post(f"/api/enrollments/{offered_id}/offer/accept/")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "not_offered")
        enrollment = Enrollment.objects.get(pk=offered_id)
        self.assertEqual(enrollment.status, "expired")
        self.assertEqual(ledger_entries(enrollment).count(), 0)

    def test_cr1_offer_accept_exactly_at_expiry_is_offer_expired(self):
        offered_id, expires_at, _ = self._offer_scenario()
        with patch("django.utils.timezone.now", return_value=expires_at):
            response = self.client.post(f"/api/enrollments/{offered_id}/offer/accept/")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "offer_expired")
        enrollment = Enrollment.objects.get(pk=offered_id)
        self.assertEqual(enrollment.status, "offered")
        self.assertEqual(ledger_entries(enrollment).count(), 0)

    def test_cr1_offer_accept_one_second_before_expiry_succeeds(self):
        offered_id, expires_at, _ = self._offer_scenario()
        with patch(
            "django.utils.timezone.now",
            return_value=expires_at - timedelta(seconds=1),
        ):
            response = self.client.post(f"/api/enrollments/{offered_id}/offer/accept/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["charged_cents"], 10000)
        self.assertEqual(Enrollment.objects.get(pk=offered_id).status, "confirmed")
        self.assertEqual(
            ledger_entries(Enrollment.objects.get(pk=offered_id), "charge").count(), 1
        )

    def test_cr1_sweep_at_exact_expiry_expires_offer(self):
        offered_id, expires_at, next_id = self._offer_scenario()
        response = post_json(
            self.client, "/api/ops/sweep/", {"as_of": expires_at.isoformat()}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["expired_count"], 1)
        self.assertEqual(response.json()["promoted_ids"], [next_id])
        self.assertEqual(Enrollment.objects.get(pk=offered_id).status, "expired")

    def test_cr1_sweep_empty_body_and_invalid_as_of(self):
        empty = self.client.post(
            "/api/ops/sweep/", data=b"", content_type="application/json"
        )
        self.assertEqual(empty.status_code, 200)
        self.assertEqual(empty.json(), {"expired_count": 0, "promoted_ids": []})
        for value in ("not-an-iso-date", 123, [], {}):
            response = post_json(self.client, "/api/ops/sweep/", {"as_of": value})
            self.assertEqual(response.status_code, 400, msg=f"as_of={value!r}")
            self.assertEqual(response.json()["error"], "invalid_request")

    def test_cr1_declined_offer_cannot_be_cancelled(self):
        offered_id, _, _ = self._offer_scenario()
        declined = self.client.post(f"/api/enrollments/{offered_id}/offer/decline/")
        self.assertEqual(declined.status_code, 200)
        response = self.client.post(f"/api/enrollments/{offered_id}/cancel/")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "not_cancellable")
        self.assertEqual(Enrollment.objects.get(pk=offered_id).status, "declined")

    def test_cr1_expired_offer_cannot_be_cancelled(self):
        offered_id, expires_at, _ = self._offer_scenario()
        post_json(
            self.client, "/api/ops/sweep/", {"as_of": expires_at.isoformat()}
        )
        response = self.client.post(f"/api/enrollments/{offered_id}/cancel/")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "not_cancellable")
        self.assertEqual(Enrollment.objects.get(pk=offered_id).status, "expired")

    def test_cr1_accept_started_offer_returns_course_started(self):
        offered_id, _, _ = self._offer_scenario()
        Course.objects.filter(pk=self.course.pk).update(
            start_at=timezone.now() - timedelta(hours=1)
        )
        response = self.client.post(f"/api/enrollments/{offered_id}/offer/accept/")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "course_started")
        enrollment = Enrollment.objects.get(pk=offered_id)
        self.assertEqual(enrollment.status, "offered")
        self.assertEqual(ledger_entries(enrollment).count(), 0)

    def test_cr1_missing_enrollment_actions_return_not_found(self):
        for suffix in ("cancel", "offer/accept", "offer/decline"):
            response = self.client.post(f"/api/enrollments/999999/{suffix}/")
            self.assertEqual(response.status_code, 404, msg=suffix)
            self.assertEqual(response.json()["error"], "enrollment_not_found")

    def test_cr1_unpublished_course_is_excluded_from_lists(self):
        hidden = make_course(
            title="未发布隐藏课程",
            capacity=5,
            price_cents=10000,
            is_published=False,
        )
        response = self.client.get("/api/courses/")
        self.assertEqual(response.status_code, 200)
        ids = [item["id"] for item in response.json()["courses"]]
        self.assertNotIn(hidden.pk, ids)
        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertNotContains(home, "未发布隐藏课程")

    def test_cr1_offer_forms_accept_and_decline(self):
        accept_course = make_course(
            title="表单确认课",
            capacity=1,
            price_cents=10000,
            start_at=timezone.now() + timedelta(days=8),
        )
        first_id = self._enroll(self.members[0], accept_course).json()["enrollment"]["id"]
        accepted_id = self._enroll(self.members[1], accept_course).json()["enrollment"]["id"]
        self.client.post(f"/api/enrollments/{first_id}/cancel/")
        accepted = self.client.post(f"/enrollments/{accepted_id}/offer/accept/")
        self.assertEqual(accepted.status_code, 302)
        self.assertEqual(accepted.url, f"/courses/{accept_course.pk}/")
        self.assertEqual(Enrollment.objects.get(pk=accepted_id).status, "confirmed")
        self.assertEqual(
            ledger_entries(Enrollment.objects.get(pk=accepted_id), "charge").count(), 1
        )

        decline_course = make_course(
            title="表单放弃课",
            capacity=1,
            price_cents=10000,
            start_at=timezone.now() + timedelta(days=8),
        )
        confirmed_id = self._enroll(self.members[2], decline_course).json()["enrollment"]["id"]
        declined_id = self._enroll(self.members[3], decline_course).json()["enrollment"]["id"]
        self.client.post(f"/api/enrollments/{confirmed_id}/cancel/")
        declined = self.client.post(f"/enrollments/{declined_id}/offer/decline/")
        self.assertEqual(declined.status_code, 302)
        self.assertEqual(declined.url, f"/courses/{decline_course.pk}/")
        self.assertEqual(Enrollment.objects.get(pk=declined_id).status, "declined")
        self.assertEqual(ledger_entries(Enrollment.objects.get(pk=declined_id)).count(), 0)

    def test_cr1_waitlist_positions_recompute_after_middle_cancel(self):
        self._enroll(self.members[0])
        self._enroll(self.members[1])
        first_wait = self._enroll(self.members[2]).json()["enrollment"]["id"]
        middle_wait = self._enroll(self.members[3]).json()["enrollment"]["id"]
        last_wait = self._enroll(self.members[4]).json()["enrollment"]["id"]
        self.client.post(f"/api/enrollments/{middle_wait}/cancel/")
        self.assertEqual(
            self._api_enrollment(self.members[2], first_wait)["waitlist_position"], 1
        )
        self.assertEqual(
            self._api_enrollment(self.members[4], last_wait)["waitlist_position"], 2
        )
        first_confirmed = Enrollment.objects.filter(
            member=self.members[0], course=self.course, status="confirmed"
        ).get().pk
        self.client.post(f"/api/enrollments/{first_confirmed}/cancel/")
        self.assertEqual(Enrollment.objects.get(pk=first_wait).status, "offered")
        self.assertEqual(
            self._api_enrollment(self.members[4], last_wait)["waitlist_position"], 1
        )

    def test_cr1_offered_seat_blocks_new_enrollment_after_queue_empties(self):
        course = make_course(
            title="单个邀约保留名额课",
            capacity=1,
            price_cents=10000,
            start_at=timezone.now() + timedelta(days=8),
        )
        first_id = self._enroll(self.members[0], course).json()["enrollment"]["id"]
        waiting_id = self._enroll(self.members[1], course).json()["enrollment"]["id"]
        self.client.post(f"/api/enrollments/{first_id}/cancel/")
        self.assertEqual(Enrollment.objects.get(pk=waiting_id).status, "offered")

        newcomer = self._enroll(self.members[2], course)
        self.assertEqual(newcomer.status_code, 201)
        self.assertEqual(newcomer.json()["enrollment"]["status"], "waitlisted")
        self.assertEqual(newcomer.json()["charged_cents"], 0)
        _, course_body = course_json(self.client, course)
        self.assertEqual(course_body["confirmed_count"], 0)
        self.assertEqual(course_body["offered_count"], 1)
        self.assertEqual(course_body["waitlist_count"], 1)
        self.assertEqual(course_body["remaining"], 0)
        self.assertTrue(course_body["is_full"])

    def test_cr1_cancel_offered_promotes_next_and_refunds_zero(self):
        first_id = self._enroll(self.members[0]).json()["enrollment"]["id"]
        self._enroll(self.members[1])
        offered_id = self._enroll(self.members[2]).json()["enrollment"]["id"]
        next_id = self._enroll(self.members[3]).json()["enrollment"]["id"]
        self.client.post(f"/api/enrollments/{first_id}/cancel/")

        response = self.client.post(f"/api/enrollments/{offered_id}/cancel/")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["refund_cents"], 0)
        self.assertEqual(body["promoted_enrollment_id"], next_id)
        self.assertEqual(body["enrollment"]["status"], "cancelled")
        self.assertEqual(ledger_entries(Enrollment.objects.get(pk=offered_id)).count(), 0)
        self.assertEqual(Enrollment.objects.get(pk=next_id).status, "offered")

    def test_cr1_cancel_waitlisted_does_not_promote(self):
        self._enroll(self.members[0])
        self._enroll(self.members[1])
        wait_id = self._enroll(self.members[2]).json()["enrollment"]["id"]
        later_id = self._enroll(self.members[3]).json()["enrollment"]["id"]

        response = self.client.post(f"/api/enrollments/{wait_id}/cancel/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["refund_cents"], 0)
        self.assertIsNone(response.json()["promoted_enrollment_id"])
        self.assertEqual(Enrollment.objects.get(pk=wait_id).status, "cancelled")
        self.assertEqual(Enrollment.objects.get(pk=later_id).status, "waitlisted")
        later = self._api_enrollment(self.members[3], later_id)
        self.assertEqual(later["waitlist_position"], 1)

    def test_cr1_reenroll_after_cancel_creates_new_record(self):
        first_id = self._enroll(self.members[0]).json()["enrollment"]["id"]
        self.client.post(f"/api/enrollments/{first_id}/cancel/")
        again = self._enroll(self.members[0])
        self.assertEqual(again.status_code, 201)
        again_id = again.json()["enrollment"]["id"]
        self.assertNotEqual(again_id, first_id)
        self.assertEqual(Enrollment.objects.get(pk=first_id).status, "cancelled")
        self.assertEqual(Enrollment.objects.get(pk=again_id).status, "confirmed")

    def test_cr1_course_ui_labels_and_waitlist_actions(self):
        course = make_course(title="候补界面课", capacity=1, price_cents=10000)
        first_id = self._enroll(self.members[0], course).json()["enrollment"]["id"]
        self._enroll(self.members[1], course)
        self._enroll(self.members[2], course)
        self.client.post(f"/api/enrollments/{first_id}/cancel/")
        response = self.client.get(f"/courses/{course.pk}/")
        text = assert_chinese_page(self, response)
        for label in ("候补队列", "候补中", "待确认", "确认名额", "放弃名额", "加入候补", "取消候补"):
            self.assertIn(label, text)

    def test_cr1_dashboard_query_budget_is_bounded(self):
        for index in range(20):
            course = make_course(
                title=f"查询预算课程{index}",
                code=f"Q-{index:03d}",
                capacity=5,
                price_cents=10000,
            )
            Enrollment.objects.create(
                member=self.members[0],
                course=course,
                status=Enrollment.Status.CONFIRMED,
                price_cents=10000,
            )
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertLessEqual(
            len(queries), 6, msg=f"课程总览 SQL 条数 {len(queries)} 超过 6 条"
        )
        with CaptureQueriesContext(connection) as api_queries:
            response = self.client.get("/api/courses/")
        self.assertEqual(response.status_code, 200)
        self.assertLessEqual(
            len(api_queries), 3, msg=f"课程接口 SQL 条数 {len(api_queries)} 超过 3 条"
        )


class WaitlistConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.course = make_course(title="并发候补课", capacity=3, price_cents=10000)
        self.members = [make_member(f"并发学员{index}") for index in range(10)]

    def test_cr1_concurrency_last_seats_not_oversold(self):
        install_slow_insert_trigger(Enrollment, seconds=0.08)
        barrier = threading.Barrier(len(self.members))

        def worker(member):
            client = Client()
            try:
                barrier.wait(timeout=15)
                response = enroll(client, member, self.course)
                return response.status_code, response.json()
            finally:
                connections.close_all()

        try:
            with ThreadPoolExecutor(max_workers=len(self.members)) as pool:
                results = list(pool.map(worker, self.members))
        finally:
            remove_slow_insert_trigger(Enrollment)

        self.assertEqual([item[0] for item in results], [201] * len(self.members))
        statuses = sorted(item[1]["enrollment"]["status"] for item in results)
        self.assertEqual(statuses.count("confirmed"), 3)
        self.assertEqual(statuses.count("waitlisted"), 7)
        self.assertEqual(
            Enrollment.objects.filter(course=self.course, status="confirmed").count(), 3
        )
        self.assertEqual(
            Enrollment.objects.filter(course=self.course, status="waitlisted").count(), 7
        )
        self.assertEqual(
            LedgerEntry.objects.filter(enrollment__course=self.course, kind="charge").count(), 3
        )
        self.assertEqual(
            LedgerEntry.objects.filter(enrollment__course=self.course, kind="charge")
            .values_list("amount_cents", flat=True)
            .distinct()
            .get(),
            10000,
        )

    def test_cr1_concurrency_duplicate_member_single_open(self):
        course = make_course(title="并发重复课", capacity=5, price_cents=10000)
        member = self.members[0]
        install_slow_insert_trigger(Enrollment, seconds=0.08)
        barrier = threading.Barrier(8)

        def worker(_):
            client = Client()
            try:
                barrier.wait(timeout=15)
                response = enroll(client, member, course)
                return response.status_code, response.json()
            finally:
                connections.close_all()

        try:
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(worker, range(8)))
        finally:
            remove_slow_insert_trigger(Enrollment)

        statuses = [item[0] for item in results]
        self.assertEqual(statuses.count(201), 1, msg=f"并发结果={statuses}")
        self.assertEqual(statuses.count(409), 7, msg=f"并发结果={statuses}")
        for status, body in results:
            if status == 409:
                self.assertEqual(body["error"], "already_enrolled")
        self.assertEqual(
            Enrollment.objects.filter(member=member, course=course, status__in=ACTIVE).count(), 1
        )
        self.assertEqual(
            LedgerEntry.objects.filter(member=member, enrollment__course=course).count(), 1
        )
