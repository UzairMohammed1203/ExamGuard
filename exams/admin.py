"""
Django Admin registrations for Exam, Question, and Option.
"""

# Django admin import.
from django.contrib import admin

# Local model imports from exams.
from .models import Exam, Option, Question


class OptionInline(admin.TabularInline):
    """Inline editor for MCQ options inside a Question page."""

    model = Option
    extra = 4


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    """Admin configuration for individual questions and their MCQ options."""

    list_display = ("exam", "order", "question_type", "marks")
    list_filter = ("question_type", "exam")
    inlines = [OptionInline]


@admin.register(Exam)
class ExamAdmin(admin.ModelAdmin):
    """Admin configuration for exams."""

    list_display = ("title", "branch", "created_by", "start_time", "end_time", "is_published", "is_cancelled")
    list_filter = ("branch", "is_published", "is_cancelled")
    search_fields = ("title", "created_by__email")
