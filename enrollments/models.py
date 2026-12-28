from django.db import models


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
    is_published = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["start_at", "id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(capacity__gt=0), name="course_capacity_gt_zero"),
            models.CheckConstraint(condition=models.Q(price_cents__gt=0), name="course_price_gt_zero"),
        ]

    def __str__(self):
        return self.title


class Enrollment(models.Model):
    class Status(models.TextChoices):
        CONFIRMED = "confirmed", "已确认"
        CANCELLED = "cancelled", "已取消"

    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name="enrollments")
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="enrollments")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.CONFIRMED)
    price_cents = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["course", "status"], name="enroll_course_status_idx"),
        ]

    def __str__(self):
        return f"{self.member_id}:{self.course_id}:{self.status}"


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
