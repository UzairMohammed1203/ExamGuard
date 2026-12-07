"""
Data models for the attempts app: Attempt, Answer, Violation, and Snapshot.
Enforces one attempt per student per exam, one answer per question per attempt,
and includes nullable JSON extension fields reserved for future AI proctoring.
"""

# Standard library import for computing server-authoritative attempt deadlines.
from datetime import timedelta

# Django imports for ORM models, database constraints, and timezone helpers.
from django.conf import settings
from django.db import models

# Import Exam, Question, and Option from exams (allowed left-ward dependency: attempts -> exams).
from exams.models import Exam, Option, Question


def snapshot_upload_path(instance, filename: str) -> str:
    """Build storage-agnostic relative path media/snapshots/<attempt_id>/<filename>."""
    return f"snapshots/{instance.attempt_id}/{filename}"


class Attempt(models.Model):
    """Represents one student's session taking one exam."""

    class Status(models.TextChoices):
        """Possible lifecycle states of an exam attempt."""

        IN_PROGRESS = "in_progress", "In Progress"
        SUBMITTED = "submitted", "Submitted"
        AUTO_SUBMITTED = "auto_submitted", "Auto Submitted"
        TERMINATED = "terminated", "Terminated"

    # Exam and student foreign keys; both are indexed automatically by Django.
    exam = models.ForeignKey(
        Exam,
        on_delete=models.CASCADE,
        related_name="attempts",
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="attempts",
    )

    # Server-recorded timestamps; started_at determines the student's personal deadline.
    started_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    # Current state of the attempt; only in_progress accepts new answers or violations.
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.IN_PROGRESS,
    )
    # Sum of graded marks_awarded; stays NULL until finalized.
    score = models.IntegerField(null=True, blank=True)
    # Ordered list of Question IDs frozen at attempt start so reloads keep the same order.
    question_order = models.JSONField(default=list)

    class Meta:
        # Enforce at the database level that a student can only start an exam once.
        constraints = [
            models.UniqueConstraint(
                fields=["exam", "student"],
                name="unique_attempt_per_exam_student",
            )
        ]
        # Order newest attempts first.
        ordering = ["-started_at"]

    def __str__(self) -> str:
        """Return student email, exam title, and attempt status."""
        return f"{self.student.email} - {self.exam.title} ({self.status})"

    @property
    def deadline(self):
        """Return the earlier of (started_at + duration_minutes) and exam.end_time."""
        personal_end = self.started_at + timedelta(minutes=self.exam.duration_minutes)
        return min(personal_end, self.exam.end_time)

    @property
    def is_finished(self) -> bool:
        """Return True if the attempt has left the in_progress state."""
        return self.status != self.Status.IN_PROGRESS


class Answer(models.Model):
    """Student's saved answer and marks for one Question inside one Attempt."""

    # Parent attempt and question foreign keys.
    attempt = models.ForeignKey(
        Attempt,
        on_delete=models.CASCADE,
        related_name="answers",
    )
    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name="answers",
    )
    # Selected Option for MCQ questions; null for short/code or unanswered items.
    selected_option = models.ForeignKey(
        Option,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="selected_in_answers",
    )
    # Free-text or source code response for short and code questions.
    text_answer = models.TextField(blank=True)
    # Awarded marks; auto-filled on finalize for MCQs, NULL until teacher grades written answers.
    marks_awarded = models.IntegerField(null=True, blank=True)
    # Optional teacher feedback entered during manual grading.
    teacher_comment = models.TextField(blank=True)

    class Meta:
        # Ensure each question can have at most one answer row per attempt (safe upsert).
        constraints = [
            models.UniqueConstraint(
                fields=["attempt", "question"],
                name="unique_answer_per_attempt_question",
            )
        ]
        ordering = ["question__order", "id"]

    def __str__(self) -> str:
        """Return compact summary of the answer row."""
        return f"Attempt {self.attempt_id} - Q{self.question_id}"


class Violation(models.Model):
    """Proctoring violation event recorded by the server during an active attempt."""

    class Type(models.TextChoices):
        """Violation types supported in core proctoring plus future AI detector extension."""

        TAB_SWITCH = "tab_switch", "Tab or Window Switch"
        FULLSCREEN_EXIT = "fullscreen_exit", "Exited Fullscreen"
        COPY_PASTE = "copy_paste", "Copy / Paste / Right-Click"
        CAMERA_OFF = "camera_off", "Camera Blocked or Off"

    # Parent attempt whose violation counter this event increments.
    attempt = models.ForeignKey(
        Attempt,
        on_delete=models.CASCADE,
        related_name="violations",
    )
    # Category of the detected rule breach.
    type = models.CharField(max_length=30, choices=Type.choices)
    # Indexed timestamp used for server-side debounce checks and chronological timelines.
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)
    # Nullable JSON payload reserved for future AI detector metadata (left null in core build).
    details = models.JSONField(null=True, blank=True)

    class Meta:
        # Order newest violations first for quick debounce lookup and evidence review.
        ordering = ["-timestamp"]

    def __str__(self) -> str:
        """Return attempt ID, violation type, and timestamp."""
        return f"Attempt {self.attempt_id} - {self.type} @ {self.timestamp:%H:%M:%S}"


class Snapshot(models.Model):
    """Periodic webcam image captured during an attempt and stored via Django storage API."""

    # Parent attempt owning this snapshot.
    attempt = models.ForeignKey(
        Attempt,
        on_delete=models.CASCADE,
        related_name="snapshots",
    )
    # Image stored via Django's configurable storage backend under snapshots/<attempt_id>/.
    image = models.ImageField(upload_to=snapshot_upload_path)
    # Capture timestamp recorded by the server on upload.
    taken_at = models.DateTimeField(auto_now_add=True)
    # Nullable JSON payload reserved for future AI face-detection output (left null for now).
    analysis = models.JSONField(null=True, blank=True)

    class Meta:
        # Show snapshots in chronological capture order.
        ordering = ["taken_at"]

    def __str__(self) -> str:
        """Return attempt ID and capture timestamp."""
        return f"Snapshot Attempt {self.attempt_id} @ {self.taken_at:%H:%M:%S}"
