"""
Business rules for the exams app: creating, editing, deleting, adding questions,
and validating exams before publishing.
"""

# Django imports for validation errors and atomic DB writes.
from django.core.exceptions import ValidationError
from django.db import transaction

# Local model imports from exams and accounts.
from accounts.models import User
from .models import Exam, Option, Question


def can_edit_exam(exam: Exam) -> bool:
    """Return True only when an exam is uncancelled and has zero student attempts."""
    # FR-E5: once any student attempt exists (or exam is cancelled), editing is locked.
    return not exam.is_cancelled and not exam.attempts.exists()


def create_exam(teacher: User, data: dict) -> Exam:
    """Create a new unpublished draft exam owned by the given teacher."""
    # Validate timing and duration constraints upfront for immediate feedback.
    if data["end_time"] <= data["start_time"]:
        raise ValidationError("End time must be after start time.")
    if data["duration_minutes"] <= 0:
        raise ValidationError("Duration must be greater than 0 minutes.")

    # Persist the exam as an unpublished draft owned by the teacher.
    return Exam.objects.create(
        created_by=teacher,
        is_published=False,
        is_cancelled=False,
        **data,
    )


def update_exam(exam: Exam, data: dict) -> Exam:
    """Update exam details and cheating rules when no student attempts exist yet."""
    # Enforce edit lock if attempts already exist or exam was cancelled.
    if not can_edit_exam(exam):
        raise ValidationError("This exam cannot be edited because attempts already exist or it is cancelled.")

    # Validate timing fields before applying updates.
    if data["end_time"] <= data["start_time"]:
        raise ValidationError("End time must be after start time.")
    if data["duration_minutes"] <= 0:
        raise ValidationError("Duration must be greater than 0 minutes.")

    # Apply each validated form field onto the Exam instance and save.
    for field, value in data.items():
        setattr(exam, field, value)
    exam.save()
    return exam


def delete_exam(exam: Exam) -> None:
    """Delete an exam only if no student has attempted it yet."""
    # Preserve audit integrity by blocking deletion once attempts exist.
    if exam.attempts.exists():
        raise ValidationError("Cannot delete an exam that already has student attempts.")
    exam.delete()


@transaction.atomic
def add_question_to_exam(
    exam: Exam,
    *,
    question_type: str,
    text: str,
    marks: int,
    order: int,
    sample_input: str = "",
    expected_output: str = "",
    option_texts: list[str] | None = None,
    correct_index: int | None = None,
) -> Question:
    """Add an MCQ, short-answer, or code question to an editable exam."""
    # Enforce edit lock before adding questions.
    if not can_edit_exam(exam):
        raise ValidationError("Cannot add questions after students have started attempting this exam.")

    # Require positive marks for every question.
    if marks <= 0:
        raise ValidationError("Question marks must be greater than 0.")

    # Require non-empty question prompt text.
    cleaned_text = text.strip()
    if not cleaned_text:
        raise ValidationError("Question text is required.")

    # Create the base Question row first.
    question = Question.objects.create(
        exam=exam,
        question_type=question_type,
        text=cleaned_text,
        marks=marks,
        order=order,
        sample_input=sample_input.strip() if question_type == Question.Type.CODE else "",
        expected_output=expected_output.strip() if question_type == Question.Type.CODE else "",
    )

    # For MCQs, enforce FR-E2: exactly 4 non-empty options and exactly 1 correct choice.
    if question_type == Question.Type.MCQ:
        cleaned_options = [opt.strip() for opt in (option_texts or [])]
        if len(cleaned_options) != 4 or any(not opt for opt in cleaned_options):
            raise ValidationError("MCQ questions must have exactly 4 non-empty options.")
        if correct_index not in (0, 1, 2, 3):
            raise ValidationError("Please mark exactly one option as correct.")

        # Bulk-insert all 4 Option records in one query.
        Option.objects.bulk_create(
            [
                Option(
                    question=question,
                    text=opt_text,
                    is_correct=(idx == correct_index),
                )
                for idx, opt_text in enumerate(cleaned_options)
            ]
        )

    return question


def delete_question(question: Question) -> None:
    """Delete a question from an exam if no attempts exist on the exam."""
    if not can_edit_exam(question.exam):
        raise ValidationError("Cannot delete questions once attempts exist on this exam.")
    question.delete()


@transaction.atomic
def publish_exam(exam: Exam) -> Exam:
    """Validate FR-E4 publishing rules and mark the exam as published."""
    # Cancelled exams can never be published.
    if exam.is_cancelled:
        raise ValidationError("Cancelled exams cannot be published.")

    # Require at least one question before publishing.
    questions = list(exam.questions.prefetch_related("options"))
    if not questions:
        raise ValidationError("Add at least one question before publishing the exam.")

    # Validate schedule window and duration.
    if exam.end_time <= exam.start_time:
        raise ValidationError("End time must be after start time.")
    if exam.duration_minutes <= 0:
        raise ValidationError("Duration must be greater than 0 minutes.")

    # Verify computed total marks and passing_marks consistency.
    total_marks = sum(q.marks for q in questions)
    if exam.passing_marks > total_marks:
        raise ValidationError(
            f"Passing marks ({exam.passing_marks}) cannot exceed total marks ({total_marks})."
        )

    # Verify every MCQ question still has exactly 4 options and 1 correct option.
    for question in questions:
        if question.question_type == Question.Type.MCQ:
            opts = list(question.options.all())
            correct_count = sum(1 for o in opts if o.is_correct)
            if len(opts) != 4 or correct_count != 1:
                raise ValidationError(
                    f"Question {question.order} must have 4 options and 1 correct answer."
                )

    # Flip the publish flag and save.
    exam.is_published = True
    exam.save(update_fields=["is_published"])
    return exam
