"""
Django Admin registrations for Attempt, Answer, Violation, and Snapshot.
"""

# Django admin import.
from django.contrib import admin

# Local model imports from attempts.
from .models import Answer, Attempt, Snapshot, Violation


@admin.register(Attempt)
class AttemptAdmin(admin.ModelAdmin):
    """Admin configuration for student exam attempts."""

    list_display = ("exam", "student", "status", "score", "started_at", "submitted_at")
    list_filter = ("status", "exam")
    search_fields = ("student__email", "exam__title")


@admin.register(Answer)
class AnswerAdmin(admin.ModelAdmin):
    """Admin configuration for saved student answers."""

    list_display = ("attempt", "question", "selected_option", "marks_awarded")
    list_filter = ("question__question_type",)


@admin.register(Violation)
class ViolationAdmin(admin.ModelAdmin):
    """Admin configuration for recorded proctoring violations."""

    list_display = ("attempt", "type", "timestamp")
    list_filter = ("type",)


@admin.register(Snapshot)
class SnapshotAdmin(admin.ModelAdmin):
    """Admin configuration for captured webcam snapshots."""

    list_display = ("attempt", "taken_at")
