from datetime import timedelta

from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from enrollments.models import Coupon, Course, Enrollment, LedgerEntry, Member


MEMBERS = [
    ("林澈", "m01@example.test"),
    ("沈予安", "m02@example.test"),
    ("周知夏", "m03@example.test"),
    ("许望舒", "m04@example.test"),
    ("陆星遥", "m05@example.test"),
    ("温以宁", "m06@example.test"),
    ("顾清和", "m07@example.test"),
    ("宋南乔", "m08@example.test"),
]

# code, title, day offset, capacity, price in cents
COURSES = [
    ("QM-101", "手冲咖啡入门", 10, 6, 16800),
    ("QM-102", "陶艺拉坯两周班", 20, 8, 26800),
    ("QM-103", "基础摄影构图", 5, 4, 19800),
    ("QM-104", "手工皮具小包", 14, 5, 32800),
    ("QM-105", "花艺季节桌花", 2, 3, 15800),
    ("QM-106", "水彩风景周末班", 30, 10, 22800),
]

# course code, member index (1-based)
SEATS = [
    ("QM-101", 1),
    ("QM-101", 2),
    ("QM-101", 3),
    ("QM-102", 4),
    ("QM-102", 5),
    ("QM-103", 1),
    ("QM-103", 6),
    ("QM-103", 7),
    ("QM-103", 8),
    ("QM-104", 2),
    ("QM-104", 4),
    ("QM-104", 5),
    ("QM-105", 3),
    ("QM-105", 6),
    ("QM-105", 8),
    ("QM-106", 1),
    ("QM-106", 3),
    ("QM-106", 7),
]


class Command(BaseCommand):
    help = "Create deterministic synthetic demo data for the course desk."

    def add_arguments(self, parser):
        parser.add_argument(
            "--anchor",
            default="",
            help="ISO-8601 anchor time; defaults to the current time.",
        )
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Remove existing synthetic rows before inserting the demo data.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        anchor = parse_datetime(options["anchor"]) if options["anchor"] else timezone.now()
        if anchor is None:
            raise ValueError("--anchor must be ISO-8601")
        if timezone.is_naive(anchor):
            anchor = timezone.make_aware(anchor, timezone.get_current_timezone())

        if options["reset"]:
            LedgerEntry.objects.all().delete()
            Enrollment.objects.all().delete()
            Course.objects.all().delete()
            Member.objects.all().delete()
            Coupon.objects.all().delete()
            for model in apps.get_app_config("enrollments").get_models():
                table = model._meta.db_table
                with connection.cursor() as cursor:
                    cursor.execute(f'ALTER SEQUENCE IF EXISTS "{table}_id_seq" RESTART WITH 1')
        elif Member.objects.exists() or Course.objects.exists():
            self.stdout.write("demo data already exists; pass --reset to rebuild")
            return

        member_base = anchor - timedelta(days=30)
        members = []
        for index, (name, email) in enumerate(MEMBERS):
            member = Member.objects.create(name=name, email=email)
            Member.objects.filter(pk=member.pk).update(
                created_at=member_base + timedelta(seconds=index)
            )
            member.refresh_from_db(fields=["created_at"])
            members.append(member)

        courses = {}
        course_base = anchor - timedelta(days=30, seconds=100)
        for index, (code, title, offset, capacity, price) in enumerate(COURSES):
            course = Course.objects.create(
                code=code,
                title=title,
                start_at=anchor + timedelta(days=offset),
                capacity=capacity,
                price_cents=price,
                is_published=True,
            )
            Course.objects.filter(pk=course.pk).update(
                created_at=course_base + timedelta(seconds=index)
            )
            course.refresh_from_db(fields=["created_at"])
            courses[code] = course

        courses["QM-102"].early_bird_price_cents = 23800
        courses["QM-102"].early_bird_until = anchor + timedelta(days=7)
        courses["QM-102"].save(update_fields=["early_bird_price_cents", "early_bird_until"])
        courses["QM-106"].early_bird_price_cents = 19800
        courses["QM-106"].early_bird_until = anchor + timedelta(days=10)
        courses["QM-106"].save(update_fields=["early_bird_price_cents", "early_bird_until"])

        coupon_base = anchor - timedelta(days=2)
        welcome = Coupon.objects.create(
            code="WELCOME15",
            percent_off=15,
            max_discount_cents=3000,
            active=True,
            valid_from=anchor - timedelta(days=1),
            valid_until=anchor + timedelta(days=60),
        )
        Coupon.objects.filter(pk=welcome.pk).update(created_at=coupon_base)
        early = Coupon.objects.create(
            code="EARLY20",
            percent_off=20,
            max_discount_cents=5000,
            active=True,
            valid_from=anchor - timedelta(days=1),
            valid_until=anchor + timedelta(days=45),
        )
        Coupon.objects.filter(pk=early.pk).update(
            created_at=coupon_base + timedelta(seconds=1)
        )

        enrollment_base = anchor - timedelta(days=5)
        for index, (code, member_index) in enumerate(SEATS):
            course = courses[code]
            member = members[member_index - 1]
            enrollment = Enrollment.objects.create(
                member=member,
                course=course,
                status=Enrollment.Status.CONFIRMED,
                price_cents=course.price_cents,
                subtotal_cents=course.price_cents,
                discount_cents=0,
            )
            enrollment_time = enrollment_base + timedelta(minutes=index)
            Enrollment.objects.filter(pk=enrollment.pk).update(created_at=enrollment_time)
            enrollment.created_at = enrollment_time
            entry = LedgerEntry.objects.create(
                member=member,
                enrollment=enrollment,
                kind=LedgerEntry.Kind.CHARGE,
                amount_cents=course.price_cents,
                memo="课程报名收费",
            )
            LedgerEntry.objects.filter(pk=entry.pk).update(
                created_at=enrollment_time + timedelta(seconds=1)
            )

        self.stdout.write(
            f"seeded members={len(members)} courses={len(courses)} enrollments={len(SEATS)} "
            f"charges={len(SEATS)} anchor={anchor.isoformat()}"
        )
