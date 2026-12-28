from django.db import models
from django.db.models import Q


class Member(models.Model):
    name = models.CharField(max_length=80)
    email = models.EmailField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "id"]

    def __str__(self):
        return self.name


class Course(models.Model):
    code = models.CharField(max_length=24, unique=True)
    title = models.CharField(max_length=120)
    start_at = models.DateTimeField(db_index=True)
    capacity = models.PositiveSmallIntegerField()
    price_cents = models.PositiveIntegerField()
    early_bird_price_cents = models.PositiveIntegerField(null=True, blank=True)
    early_bird_until = models.DateTimeField(null=True, blank=True)
    is_published = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["start_at", "id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(capacity__gt=0), name="course_capacity_gt_zero"),
            models.CheckConstraint(condition=models.Q(price_cents__gt=0), name="course_price_gt_zero"),
            models.CheckConstraint(
                condition=(
                    Q(early_bird_price_cents__isnull=True)
                    & Q(early_bird_until__isnull=True)
                )
                | (
                    Q(early_bird_price_cents__gt=0)
                    & Q(early_bird_price_cents__lt=models.F("price_cents"))
                    & Q(early_bird_until__isnull=False)
                ),
                name="alt_course_early_bird_valid",
            ),
        ]

    def __str__(self):
        return self.title


class Coupon(models.Model):
    code = models.CharField(max_length=32, unique=True)
    percent_off = models.PositiveSmallIntegerField()
    max_discount_cents = models.PositiveIntegerField()
    active = models.BooleanField(default=True)
    valid_from = models.DateTimeField(null=True, blank=True)
    valid_until = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(percent_off__gte=1) & Q(percent_off__lte=90),
                name="alt_coupon_percent_1_to_90",
            ),
            models.CheckConstraint(
                condition=Q(max_discount_cents__gte=1),
                name="alt_coupon_max_discount_gte_one",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.code:
            self.code = self.code.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.code


class Enrollment(models.Model):
    class Status(models.TextChoices):
        CONFIRMED = "confirmed", "已确认"
        WAITLISTED = "waitlisted", "候补中"
        OFFERED = "offered", "待确认"
        CANCELLED = "cancelled", "已取消"
        DECLINED = "declined", "已放弃"
        EXPIRED = "expired", "已过期"

    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name="enrollments")
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="enrollments")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.CONFIRMED)
    price_cents = models.PositiveIntegerField()
    quote_subtotal = models.PositiveIntegerField(null=True, blank=True)
    quote_discount = models.PositiveIntegerField(default=0)
    coupon_snapshot = models.CharField(max_length=32, null=True, blank=True)
    offer_deadline = models.DateTimeField(null=True, blank=True)
    refunded_cents = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["course", "status"], name="enroll_course_status_idx"),
        ]

    def __str__(self):
        return f"{self.member_id}:{self.course_id}:{self.status}"

    @property
    def waitlist_position(self):
        if self.status != self.Status.WAITLISTED or not self.pk or not self.created_at:
            return None
        return self.__class__.objects.filter(
            Q(created_at__lt=self.created_at)
            | Q(created_at=self.created_at, id__lte=self.pk),
            course_id=self.course_id,
            status=self.Status.WAITLISTED,
        ).count()


class CouponUse(models.Model):
    coupon = models.ForeignKey(Coupon, on_delete=models.PROTECT, related_name="uses")
    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name="coupon_uses")
    enrollment = models.OneToOneField(
        Enrollment, on_delete=models.CASCADE, related_name="coupon_use"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["coupon", "member"],
                name="uniq_coupon_member_use",
            ),
        ]

    def __str__(self):
        return f"{self.member_id}:{self.coupon_id}"


class LedgerEntry(models.Model):
    class Kind(models.TextChoices):
        CHARGE = "charge", "报名收费"
        REFUND = "refund", "退款"

    member = models.ForeignKey(Member, on_delete=models.PROTECT, related_name="ledger_entries")
    enrollment = models.ForeignKey(
        Enrollment, on_delete=models.PROTECT, related_name="ledger_entries", null=True, blank=True
    )
    kind = models.CharField(max_length=16, choices=Kind.choices)
    amount_cents = models.PositiveIntegerField()
    memo = models.CharField(max_length=160, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(amount_cents__gt=0), name="ledger_amount_gt_zero"),
        ]
        indexes = [
            models.Index(fields=["member", "created_at"], name="ledger_member_time_idx"),
        ]

    def __str__(self):
        return f"{self.kind}:{self.amount_cents}"
