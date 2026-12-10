"""
Data models for the exams app: Exam, Question, and Option.
Exam status is computed dynamically from flags and timestamps (no background scheduler),
and total_marks is derived from the exam's questions.
"""

# Django imports for ORM models, database aggregation, and timezone-aware clock checks.
from django.conf import settings
from django.db import models
from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

# Import Branch from accounts (allowed left-ward dependency: exams -> accounts).
from accounts.models import Branch


class ExamQuerySet(models.QuerySet):
    """Reusable database-level filters and annotations for Exam queries."""

    def with_total_marks(self):
        """Annotate each Exam with _annotated_total_marks in one SQL aggregate query."""
        # Coalesce prevents None when an exam has no questions yet.
        return self.annotate(
            _annotated_total_marks=Coalesce(Sum("questions__marks"), 0)
        )

    def by_lifecycle_status(self, status: str, now=None):
        """Filter exams by computed lifecycle status directly in SQL."""
        # Use current server time if caller did not supply a fixed reference timestamp.
        current_time = now or timezone.now()
        # Normalize requested status string.
        key = (status or "").lower()

        if key == Exam.Status.CANCELLED:
            return self.filter(is_cancelled=True)
        if key == Exam.Status.DRAFT:
            return self.filter(is_cancelled=False, is_published=False)
        if key in (Exam.Status.SCHEDULED, "upcoming"):
            return self.filter(
                is_cancelled=False,
                is_published=True,
                start_time__gt=current_time,
            )
        if key == Exam.Status.ACTIVE:
            return self.filter(
                is_cancelled=False,
                is_published=True,
                start_time__lte=current_time,
                end_time__gte=current_time,
            )
        if key == Exam.Status.COMPLETED:
            return self.filter(
                is_cancelled=False,
                is_published=True,
                end_time__lt=current_time,
            )
        # Return unmodified queryset if an unknown status filter is passed.
        return self

    def visible_to_student(self, student):
        """Return only published, non-cancelled exams belonging to the student's branch."""
        # Return empty queryset safely if a user has no assigned branch.
        if not student.branch_id:
            return self.none()
        return self.filter(
            branch_id=student.branch_id,
            is_published=True,
            is_cancelled=False,
        )


class Exam(models.Model):
    """Assessment created by a teacher for one branch, with timing and proctoring rules."""

    class Status(models.TextChoices):
        """Computed lifecycle states derived from flags and start/end clock values."""

        DRAFT = "draft", "Draft"
        SCHEDULED = "scheduled", "Scheduled"
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    class SnapshotMode(models.TextChoices):
        """Controls when webcam snapshots are captured during an attempt."""

        OFF = "off", "Off"
        ON_VIOLATION = "on_violation", "On Violation"
        PERIODIC = "periodic", "Periodic"

    # Core exam details and ownership links.
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    # PROTECT prevents deleting a branch while any exam still belongs to it.
    branch = models.ForeignKey(
        Branch,
        on_delete=models.PROTECT,
        related_name="exams",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_exams",
    )

    # Scheduling window indexed for fast status filtering on dashboards and reports.
    start_time = models.DateTimeField(db_index=True)
    end_time = models.DateTimeField(db_index=True)
    duration_minutes = models.PositiveIntegerField(default=30)
    passing_marks = models.PositiveIntegerField(default=0)

    # Publication and admin cancellation flags (the only persisted lifecycle state).
    is_published = models.BooleanField(default=False)
    is_cancelled = models.BooleanField(default=False)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cancelled_exams",
    )

    # Anti-cheating and result-visibility rules read when a student starts or views results.
    require_camera = models.BooleanField(default=True)
    require_fullscreen = models.BooleanField(default=True)
    max_violations = models.PositiveSmallIntegerField(default=3)
    block_copy_paste = models.BooleanField(default=True)
    shuffle_questions = models.BooleanField(default=True)
    shuffle_options = models.BooleanField(default=True)
    show_correct_answers = models.BooleanField(default=False)
    snapshot_mode = models.CharField(
        max_length=20,
        choices=SnapshotMode.choices,
        default=SnapshotMode.ON_VIOLATION,
    )
    max_snapshots_per_attempt = models.PositiveSmallIntegerField(default=20)
    snapshot_interval_seconds = models.PositiveIntegerField(default=180)

    # Creation timestamp for sorting exams newest-first.
    created_at = models.DateTimeField(auto_now_add=True)

    # Attach our custom QuerySet so services can compose DB-level filters cleanly.
    objects = ExamQuerySet.as_manager()

    class Meta:
        # Show most recent exams first by default.
        ordering = ["-start_time", "-created_at"]

    def __str__(self) -> str:
        """Return exam title and branch code for admin and log clarity."""
        return f"{self.title} ({self.branch.code})"

    @property
    def status(self) -> str:
        """Compute current lifecycle state from cancellation, publish flag, and clock."""
        # Cancelled takes precedence over every other state.
        if self.is_cancelled:
            return self.Status.CANCELLED
        # Unpublished exams are drafts regardless of their configured dates.
        if not self.is_published:
            return self.Status.DRAFT
        # Compare current UTC server time against the exam window.
        now = timezone.now()
        if now < self.start_time:
            return self.Status.SCHEDULED
        if now <= self.end_time:
            return self.Status.ACTIVE
        return self.Status.COMPLETED

    @property
    def total_marks(self) -> int:
        """Return the sum of marks across all questions belonging to this exam."""
        # Reuse annotated aggregate if the queryset already fetched it to avoid extra SQL.
        if hasattr(self, "_annotated_total_marks"):
            return int(self._annotated_total_marks or 0)
        # Fall back to a single SUM aggregate query when accessed on a single Exam instance.
        result = self.questions.aggregate(total=Coalesce(Sum("marks"), 0))
        return int(result["total"] or 0)


class Question(models.Model):
    """Single question (MCQ, short answer, or code) belonging to one Exam."""

    class Type(models.TextChoices):
        """Supported question formats in ExamGuard."""

        MCQ = "mcq", "Multiple Choice (MCQ)"
        SHORT = "short", "Short Answer"
        CODE = "code", "Code"

    # Parent exam; deleting an unpublished exam removes its questions cleanly.
    exam = models.ForeignKey(
        Exam,
        on_delete=models.CASCADE,
        related_name="questions",
    )
    # Question format determines rendering and auto- vs manual-grading behavior.
    question_type = models.CharField(
        max_length=10,
        choices=Type.choices,
        default=Type.MCQ,
    )
    # Prompt text displayed to the student.
    text = models.TextField()
    # Maximum points awarded for a fully correct answer.
    marks = models.PositiveIntegerField(default=1)
    # Display order when shuffling is turned off.
    order = models.PositiveIntegerField(default=1)
    # Optional sample I/O fields used mainly for code questions.
    sample_input = models.TextField(blank=True)
    expected_output = models.TextField(blank=True)

    class Meta:
        # Keep questions ordered deterministically by order then primary key.
        ordering = ["order", "id"]

    def __str__(self) -> str:
        """Return a short preview of the question for admin readability."""
        return f"Q{self.order} ({self.get_question_type_display()}): {self.text[:40]}"


class Option(models.Model):
    """One selectable answer choice for an MCQ Question."""

    # Parent MCQ question; deleting the question deletes its options.
    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name="options",
    )
    # Choice text shown next to the radio button.
    text = models.CharField(max_length=500)
    # Flag marking the single correct option used for MCQ auto-grading.
    is_correct = models.BooleanField(default=False)

    class Meta:
        # Deterministic base ordering before any per-attempt shuffling.
        ordering = ["id"]

    def __str__(self) -> str:
        """Return option text and correctness marker."""
        marker = " [correct]" if self.is_correct else ""
        return f"{self.text[:50]}{marker}"
