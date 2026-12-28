import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connections, transaction
from django.test import Client, TestCase, TransactionTestCase
from django.utils import timezone

from enrollments.models import Enrollment, LedgerEntry

from .support import (
    assert_chinese_page,
    enroll,
    install_slow_insert_trigger,
    ledger_entries,
    make_coupon,
    make_course,
    make_member,
    member_json,
    post_json,
    remove_slow_insert_trigger,
)


class PricingTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.member = make_member("计价学员")
        self.course = make_course(title="计价测试课", capacity=5, price_cents=10000)

    def _member_enrollment(self, member, enrollment_id):
        _, body = member_json(self.client, member)
        return next(item for item in body["enrollments"] if item["id"] == enrollment_id)

    def test_cr2_early_bird_used_strictly_before_cutoff_and_locked(self):
        course = make_course(
            title="早鸟课程",
            capacity=5,
            price_cents=10000,
            early_bird_price_cents=8000,
            early_bird_until=timezone.now() + timedelta(days=1),
        )
        response = enroll(self.client, self.member, course)
        self.assertEqual(response.status_code, 201)
        body = response.json()
        item = body["enrollment"]
        self.assertEqual(item["subtotal_cents"], 8000)
        self.assertEqual(item["discount_cents"], 0)
        self.assertEqual(item["price_cents"], 8000)
        self.assertIsNone(item["coupon_code"])
        self.assertEqual(body["charged_cents"], 8000)

        type(course).objects.filter(pk=course.pk).update(
            price_cents=12000,
            early_bird_price_cents=9000,
            early_bird_until=timezone.now() - timedelta(hours=1),
        )
        stored = self._member_enrollment(self.member, item["id"])
        self.assertEqual(stored["subtotal_cents"], 8000)
        self.assertEqual(stored["price_cents"], 8000)
        charges = ledger_entries(Enrollment.objects.get(pk=item["id"]), "charge")
        self.assertEqual(charges.count(), 1)
        self.assertEqual(charges.first().amount_cents, 8000)

    def test_cr2_regular_price_at_or_after_early_bird_cutoff(self):
        course = make_course(
            title="早鸟截止课程",
            capacity=5,
            price_cents=10000,
            early_bird_price_cents=8000,
            early_bird_until=timezone.now() - timedelta(seconds=1),
        )
        response = enroll(self.client, self.member, course)
        self.assertEqual(response.status_code, 201)
        item = response.json()["enrollment"]
        self.assertEqual(item["subtotal_cents"], 10000)
        self.assertEqual(item["discount_cents"], 0)
        self.assertEqual(item["price_cents"], 10000)
        self.assertEqual(response.json()["charged_cents"], 10000)

    def test_cr2_early_bird_cutoff_exact_is_regular_price(self):
        fixed = timezone.now().replace(microsecond=0)
        course = make_course(
            title="早鸟精确截止课程",
            capacity=5,
            price_cents=10000,
            early_bird_price_cents=8000,
            early_bird_until=fixed,
        )
        with patch("django.utils.timezone.now", return_value=fixed):
            response = enroll(self.client, self.member, course)
        self.assertEqual(response.status_code, 201)
        item = response.json()["enrollment"]
        self.assertEqual(item["subtotal_cents"], 10000)
        self.assertEqual(item["price_cents"], 10000)
        self.assertEqual(item["discount_cents"], 0)

    def test_cr2_early_bird_configuration_must_be_valid(self):
        until = timezone.now() + timedelta(days=1)
        for index, invalid_price in enumerate((0, 10000, 12000)):
            with self.subTest(invalid_price=invalid_price):
                with self.assertRaises((IntegrityError, ValidationError)):
                    with transaction.atomic():
                        make_course(
                            title="非法早鸟课程",
                            code=f"BAD-EARLY-{index}",
                            capacity=5,
                            price_cents=10000,
                            early_bird_price_cents=invalid_price,
                            early_bird_until=until,
                        )
        with self.assertRaises((IntegrityError, ValidationError)):
            with transaction.atomic():
                make_course(
                    title="缺截止时间早鸟课程",
                    code="BAD-EARLY-NO-UNTIL",
                    capacity=5,
                    price_cents=10000,
                    early_bird_price_cents=8000,
                )
        valid = make_course(
            title="合法早鸟课程",
            code="GOOD-EARLY",
            capacity=5,
            price_cents=10000,
            early_bird_price_cents=8000,
            early_bird_until=until,
        )
        self.assertEqual(valid.early_bird_price_cents, 8000)

    def test_cr2_coupon_percent_applies_to_early_bird_subtotal(self):
        course = make_course(
            title="早鸟叠加卷课程",
            capacity=5,
            price_cents=10000,
            early_bird_price_cents=8000,
            early_bird_until=timezone.now() + timedelta(days=1),
        )
        make_coupon("SAVE15", percent_off=15, max_discount_cents=5000)
        response = enroll(self.client, self.member, course, coupon_code="  save15  ")
        self.assertEqual(response.status_code, 201)
        body = response.json()
        item = body["enrollment"]
        self.assertEqual(item["subtotal_cents"], 8000)
        self.assertEqual(item["discount_cents"], 1200)
        self.assertEqual(item["price_cents"], 6800)
        self.assertEqual(item["coupon_code"], "SAVE15")
        self.assertEqual(body["charged_cents"], 6800)

    def test_cr2_coupon_discount_rounds_half_up_exactly(self):
        course = make_course(title="舍入课程", capacity=5, price_cents=51505)
        make_coupon("ROUND10", percent_off=10, max_discount_cents=99999)
        response = enroll(self.client, self.member, course, coupon_code="ROUND10")
        self.assertEqual(response.status_code, 201)
        item = response.json()["enrollment"]
        self.assertEqual(item["subtotal_cents"], 51505)
        self.assertEqual(item["discount_cents"], 5151)
        self.assertEqual(item["price_cents"], 46354)
        self.assertEqual(response.json()["charged_cents"], 46354)

    def test_cr2_coupon_cap_limits_discount(self):
        course = make_course(title="封顶课程", capacity=5, price_cents=20000)
        make_coupon("CAP50", percent_off=50, max_discount_cents=5000)
        response = enroll(self.client, self.member, course, coupon_code="CAP50")
        self.assertEqual(response.status_code, 201)
        item = response.json()["enrollment"]
        self.assertEqual(item["discount_cents"], 5000)
        self.assertEqual(item["price_cents"], 15000)
        self.assertEqual(response.json()["charged_cents"], 15000)

    def test_cr2_invalid_coupon_statuses_do_not_create_enrollment(self):
        now = timezone.now()
        make_coupon("OFF", active=False)
        make_coupon("OLD", valid_until=now - timedelta(seconds=1))
        make_coupon("NEW", valid_from=now + timedelta(days=1))
        for code in ("OFF", "OLD", "NEW", "UNKNOWN"):
            response = enroll(self.client, self.member, self.course, coupon_code=code)
            self.assertEqual(response.status_code, 400, msg=f"code={code}")
            self.assertEqual(response.json()["error"], "invalid_coupon")
        self.assertEqual(Enrollment.objects.count(), 0)
        self.assertEqual(LedgerEntry.objects.count(), 0)

    def test_cr2_coupon_valid_window_exact_boundaries(self):
        fixed = timezone.now().replace(microsecond=0)
        make_coupon(
            "STARTNOW",
            percent_off=10,
            max_discount_cents=5000,
            valid_from=fixed,
            valid_until=fixed + timedelta(hours=1),
        )
        make_coupon(
            "ENDNOW",
            percent_off=10,
            max_discount_cents=5000,
            valid_from=fixed - timedelta(hours=1),
            valid_until=fixed,
        )
        valid_course = make_course(title="生效边界课程", capacity=5, price_cents=10000)
        expired_course = make_course(title="失效边界课程", capacity=5, price_cents=10000)
        with patch("django.utils.timezone.now", return_value=fixed):
            valid = enroll(self.client, self.member, valid_course, coupon_code="STARTNOW")
            expired = enroll(self.client, self.member, expired_course, coupon_code="ENDNOW")
        self.assertEqual(valid.status_code, 201)
        self.assertEqual(valid.json()["enrollment"]["discount_cents"], 1000)
        self.assertEqual(expired.status_code, 400)
        self.assertEqual(expired.json()["error"], "invalid_coupon")

    def test_cr2_coupon_blank_none_and_wrong_type(self):
        for index, value in enumerate((None, "", "   ")):
            member = make_member(f"空优惠码学员{index}")
            course = make_course(
                title=f"空优惠码课程{index}",
                code=f"BLANK-{index}",
                capacity=5,
                price_cents=10000,
            )
            payload = {"member_id": member.pk, "course_id": course.pk, "coupon_code": value}
            response = post_json(self.client, "/api/enrollments/", payload)
            self.assertEqual(response.status_code, 201, msg=f"value={value!r}")
            item = response.json()["enrollment"]
            self.assertEqual(item["discount_cents"], 0)
            self.assertEqual(item["price_cents"], 10000)
            self.assertIsNone(item["coupon_code"])
        wrong_course = make_course(title="错误优惠码类型课程", capacity=5, price_cents=10000)
        for value in (123, ["X"], {"code": "X"}):
            response = enroll(self.client, self.member, wrong_course, coupon_code=value)
            self.assertEqual(response.status_code, 400, msg=f"value={value!r}")
            self.assertEqual(response.json()["error"], "invalid_request")

    def test_cr2_coupon_is_single_open_use_per_member_across_courses(self):
        first = make_course(title="优惠码课程甲", capacity=5, price_cents=10000)
        second = make_course(title="优惠码课程乙", capacity=5, price_cents=10000)
        make_coupon("ONCE", percent_off=20, max_discount_cents=3000)
        first_response = enroll(self.client, self.member, first, coupon_code="ONCE")
        self.assertEqual(first_response.status_code, 201)
        first_id = first_response.json()["enrollment"]["id"]

        duplicate = enroll(self.client, self.member, second, coupon_code="ONCE")
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(duplicate.json()["error"], "coupon_already_used")
        self.assertEqual(
            Enrollment.objects.filter(member=self.member, course=second, status__in=("confirmed", "waitlisted", "offered")).count(),
            0,
        )

        cancelled = self.client.post(f"/api/enrollments/{first_id}/cancel/")
        self.assertEqual(cancelled.status_code, 200)
        reused = enroll(self.client, self.member, second, coupon_code="ONCE")
        self.assertEqual(reused.status_code, 201)
        item = reused.json()["enrollment"]
        self.assertEqual(item["discount_cents"], 2000)
        self.assertEqual(item["price_cents"], 8000)

    def test_cr2_coupon_reserved_while_waitlisted_and_released_on_cancel(self):
        full = make_course(title="候补优惠课程", capacity=1, price_cents=10000)
        other = make_course(title="另一门优惠课程", capacity=5, price_cents=10000)
        make_coupon("HOLD", percent_off=10, max_discount_cents=5000)
        first_member = make_member("先报名学员")
        self.assertEqual(enroll(self.client, first_member, full).status_code, 201)
        waiting = enroll(self.client, self.member, full, coupon_code="HOLD")
        self.assertEqual(waiting.status_code, 201)
        waiting_id = waiting.json()["enrollment"]["id"]
        self.assertEqual(waiting.json()["enrollment"]["status"], "waitlisted")
        self.assertEqual(waiting.json()["enrollment"]["coupon_code"], "HOLD")

        blocked = enroll(self.client, self.member, other, coupon_code="HOLD")
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()["error"], "coupon_already_used")
        self.assertEqual(self.client.post(f"/api/enrollments/{waiting_id}/cancel/").status_code, 200)
        released = enroll(self.client, self.member, other, coupon_code="HOLD")
        self.assertEqual(released.status_code, 201)
        self.assertEqual(released.json()["enrollment"]["discount_cents"], 1000)

    def test_cr2_waitlisted_quote_stays_locked_through_accept(self):
        course = make_course(
            title="锁价课程",
            capacity=1,
            price_cents=12000,
            early_bird_price_cents=9000,
            early_bird_until=timezone.now() + timedelta(days=1),
        )
        coupon = make_coupon("LOCK20", percent_off=20, max_discount_cents=5000)
        first_member = make_member("先确认学员")
        first_id = enroll(self.client, first_member, course).json()["enrollment"]["id"]
        waiting = enroll(self.client, self.member, course, coupon_code="LOCK20")
        self.assertEqual(waiting.status_code, 201)
        waiting_id = waiting.json()["enrollment"]["id"]
        quote = waiting.json()["enrollment"]
        self.assertEqual(
            (quote["subtotal_cents"], quote["discount_cents"], quote["price_cents"]),
            (9000, 1800, 7200),
        )

        apps.get_model("enrollments", "Coupon").objects.filter(pk=coupon.pk).update(
            active=False, valid_until=timezone.now() - timedelta(hours=1)
        )
        type(course).objects.filter(pk=course.pk).update(
            price_cents=15000,
            early_bird_price_cents=11000,
            early_bird_until=timezone.now() - timedelta(hours=1),
        )
        self.assertEqual(self.client.post(f"/api/enrollments/{first_id}/cancel/").status_code, 200)
        accepted = self.client.post(f"/api/enrollments/{waiting_id}/offer/accept/")
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(accepted.json()["charged_cents"], 7200)
        item = accepted.json()["enrollment"]
        self.assertEqual(item["price_cents"], 7200)
        self.assertEqual((item["subtotal_cents"], item["discount_cents"]), (9000, 1800))
        self.assertEqual(item["coupon_code"], "LOCK20")
        charges = ledger_entries(Enrollment.objects.get(pk=waiting_id), "charge")
        self.assertEqual(charges.count(), 1)
        self.assertEqual(charges.first().amount_cents, 7200)

    def test_cr2_course_page_shows_early_bird_and_coupon_field(self):
        course = make_course(
            title="优惠展示课程",
            capacity=5,
            price_cents=10000,
            early_bird_price_cents=8000,
            early_bird_until=timezone.now() + timedelta(days=1),
        )
        response = self.client.get(f"/courses/{course.pk}/")
        text = assert_chinese_page(self, response)
        for label in ("早鸟价", "优惠码", "选择学员"):
            self.assertIn(label, text)

    def test_cr2_course_form_applies_coupon(self):
        make_coupon("FORM10", percent_off=10, max_discount_cents=5000)
        response = self.client.post(
            f"/courses/{self.course.pk}/enroll/",
            data={"member_id": self.member.pk, "coupon_code": "  form10  "},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        enrollment = Enrollment.objects.get(member=self.member, course=self.course)
        _, body = member_json(self.client, self.member)
        item = next(
            entry for entry in body["enrollments"] if entry["course_id"] == self.course.pk
        )
        self.assertEqual(item["discount_cents"], 1000)
        self.assertEqual(item["price_cents"], 9000)
        self.assertEqual(ledger_entries(enrollment, "charge").count(), 1)
        self.assertEqual(ledger_entries(enrollment, "charge").first().amount_cents, 9000)
        text = assert_chinese_page(self, response)
        self.assertIn("报名成功", text)


class CouponConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def test_cr2_concurrent_same_coupon_same_member_two_courses(self):
        member = make_member("并发优惠学员")
        first = make_course(title="并发优惠甲", capacity=5, price_cents=10000)
        second = make_course(title="并发优惠乙", capacity=5, price_cents=10000)
        make_coupon("RACE", percent_off=10, max_discount_cents=5000)
        install_slow_insert_trigger(Enrollment, seconds=0.08)
        barrier = threading.Barrier(2)

        def worker(course):
            client = Client()
            try:
                barrier.wait(timeout=15)
                response = enroll(client, member, course, coupon_code="RACE")
                return response.status_code, response.json()
            finally:
                connections.close_all()

        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(worker, [first, second]))
        finally:
            remove_slow_insert_trigger(Enrollment)

        statuses = sorted(item[0] for item in results)
        self.assertEqual(statuses, [201, 409], msg=f"并发结果={results}")
        blocked = next(item[1] for item in results if item[0] == 409)
        self.assertEqual(blocked["error"], "coupon_already_used")
        _, member_body = member_json(Client(), member)
        active_coupon_uses = [
            item
            for item in member_body["enrollments"]
            if item["coupon_code"] == "RACE"
            and item["status"] in ("confirmed", "waitlisted", "offered")
        ]
        self.assertEqual(len(active_coupon_uses), 1)
