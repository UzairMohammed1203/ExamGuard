"""
Business rules for the attempts app: starting an attempt, ordering questions/options,
autosaving answers within server deadlines, lazy expiration, and idempotent finalization.
"""

# Standard library imports for grace-period math, deterministic shuffling, and image checks.
from datetime import timedelta
import random

# Third-party import for validating uploaded webcam snapshots are real JPEG/PNG images.
from PIL import Image, UnidentifiedImageError

# Django imports for validation, permissions, atomic locking, aggregation, and server clock access.
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Avg, Count, Max, Min, Q
from django.utils import timezone

# App model and hook imports (attempts may import from accounts and exams).
from accounts.models import User
from exams.models import Exam, Option, Question
from .models import Answer, Attempt, Snapshot, Violation
from .proctoring import analyze_snapshot

# Allow 5 seconds past the deadline for network transit delay (Section 12.3).
GRACE_PERIOD_SECONDS = 5
# Enforce 2-second debounce window between repeated violations of the same type.
VIOLATION_DEBOUNCE_SECONDS = 2
# Reject snapshot uploads larger than 300 KB (Section 12.3).
MAX_SNAPSHOT_BYTES = 300 * 1024


def get_remaining_seconds(attempt: Attempt, now=None) -> int:
    """Compute remaining seconds from the server-authoritative attempt deadline."""
    # Finished attempts always have zero seconds remaining.
    if attempt.is_finished:
        return 0
    # Use current UTC time unless a test passes a reference timestamp.
    current_time = now or timezone.now()
    # Clamp negative differences at zero so the timer never shows negative time.
    remaining = int((attempt.deadline - current_time).total_seconds())
    return max(0, remaining)


def start_attempt(exam: Exam, student: User) -> Attempt:
    """Validate eligibility and create the student's single Attempt for this exam."""
    # Enforce branch isolation: a student can only start exams of their own branch.
    if exam.branch_id != student.branch_id:
        raise ValidationError("This exam is not assigned to your branch.")

    # Block cancelled or unpublished exams.
    if exam.is_cancelled:
        raise ValidationError("This exam has been cancelled by an administrator.")
    if not exam.is_published:
        raise ValidationError("This exam is not published yet.")

    # Enforce active window check (FR-T1 & Section 14: start allowed only while ACTIVE).
    if exam.status != Exam.Status.ACTIVE:
        raise ValidationError("This exam is not currently open for starting.")

    # Block a second start attempt with a clear message before hitting the DB constraint (FR-T7).
    if Attempt.objects.filter(exam=exam, student=student).exists():
        raise ValidationError("You have already started or submitted this exam. Only one attempt is allowed.")

    # Build the frozen list of question IDs in base order, optionally shuffled per student.
    question_ids = list(exam.questions.order_by("order", "id").values_list("id", flat=True))
    if not question_ids:
        raise ValidationError("This exam has no questions configured.")
    if exam.shuffle_questions:
        random.shuffle(question_ids)

    # Create the Attempt inside a transaction, catching race conditions on the unique constraint.
    try:
        with transaction.atomic():
            attempt = Attempt.objects.create(
                exam=exam,
                student=student,
                status=Attempt.Status.IN_PROGRESS,
                question_order=question_ids,
            )
    except IntegrityError as exc:
        raise ValidationError("You have already started this exam.") from exc

    return attempt


def get_ordered_questions_for_attempt(attempt: Attempt) -> list[dict]:
    """Return ordered questions with deterministically shuffled options and saved answers."""
    # Fetch all questions and options for the exam in two queries via prefetch_related.
    questions_by_id = {
        q.id: q
        for q in attempt.exam.questions.prefetch_related("options").all()
    }
    # Fetch existing saved answers for this attempt in one query keyed by question_id.
    answers_by_qid = {
        ans.question_id: ans
        for ans in attempt.answers.select_related("selected_option").all()
    }

    # Follow the frozen attempt.question_order list, falling back to base order if needed.
    ordered_ids = attempt.question_order or list(questions_by_id.keys())
    items = []

    for index, q_id in enumerate(ordered_ids, start=1):
        question = questions_by_id.get(q_id)
        if not question:
            continue

        # Convert prefetched options to a list so we can shuffle without hitting the DB again.
        options = list(question.options.all())
        if question.question_type == Question.Type.MCQ and attempt.exam.shuffle_options:
            # Seed RNG with attempt.id and question.id so reloads preserve the exact same order.
            rng = random.Random(f"{attempt.id}-{question.id}")
            rng.shuffle(options)

        items.append(
            {
                "display_number": index,
                "question": question,
                "options": options,
                "answer": answers_by_qid.get(question.id),
            }
        )

    return items


@transaction.atomic
def save_answer(
    attempt: Attempt,
    question_id: int,
    *,
    selected_option_id: int | None = None,
    text_answer: str = "",
) -> tuple[bool, str | None]:
    """Save or update one answer if the attempt is active and within deadline + grace period."""
    # Reject saves on any attempt that is already submitted, auto-submitted, or terminated.
    if attempt.is_finished:
        return False, "finished"

    # Enforce server deadline plus 5-second network transit grace period (Section 12.3).
    now = timezone.now()
    if now > attempt.deadline + timedelta(seconds=GRACE_PERIOD_SECONDS):
        finalize_if_expired(attempt)
        return False, "deadline"

    # Confirm the referenced question actually belongs to this attempt's exam.
    try:
        question = Question.objects.get(id=question_id, exam_id=attempt.exam_id)
    except Question.DoesNotExist:
        return False, "invalid_question"

    # Handle MCQ vs written answers separately so mismatched payloads cannot corrupt data.
    if question.question_type == Question.Type.MCQ:
        selected_option = None
        if selected_option_id is not None:
            try:
                selected_option = Option.objects.get(id=selected_option_id, question=question)
            except Option.DoesNotExist:
                return False, "invalid_option"
        Answer.objects.update_or_create(
            attempt=attempt,
            question=question,
            defaults={"selected_option": selected_option, "text_answer": ""},
        )
    else:
        Answer.objects.update_or_create(
            attempt=attempt,
            question=question,
            defaults={"selected_option": None, "text_answer": text_answer or ""},
        )

    return True, None


@transaction.atomic
def finalize_attempt(attempt: Attempt, status: str = Attempt.Status.SUBMITTED) -> Attempt:
    """Idempotently finalize an attempt, auto-grade MCQs, and compute total score."""
    # Lock the attempt row when supported by the DB backend so double calls cannot race.
    locked_attempt = (
        Attempt.objects.select_for_update()
        .select_related("exam")
        .get(pk=attempt.pk)
    )

    # Idempotency guard (Section 4.8 rule 7): only the first finalization changes state.
    if locked_attempt.status != Attempt.Status.IN_PROGRESS:
        return locked_attempt

    # Load all exam questions and existing answers in bulk (no N+1 queries).
    questions = list(locked_attempt.exam.questions.prefetch_related("options"))
    existing_answers = {
        ans.question_id: ans
        for ans in locked_attempt.answers.select_related("selected_option")
    }

    total_score = 0
    answers_to_update = []
    answers_to_create = []

    for question in questions:
        answer = existing_answers.get(question.id)

        if question.question_type == Question.Type.MCQ:
            # Grade MCQ automatically: full marks for correct option, 0 for wrong or unanswered.
            is_correct = bool(
                answer and answer.selected_option and answer.selected_option.is_correct
            )
            awarded = question.marks if is_correct else 0
            total_score += awarded

            if answer is None:
                # Create an Answer row with 0 marks for unanswered MCQs so stats and review match.
                answers_to_create.append(
                    Answer(
                        attempt=locked_attempt,
                        question=question,
                        marks_awarded=0,
                    )
                )
            else:
                answer.marks_awarded = awarded
                answers_to_update.append(answer)
        else:
            # Short and code answers stay ungraded (marks_awarded=None) until teacher review.
            if answer is not None and answer.marks_awarded is not None:
                total_score += answer.marks_awarded

    # Persist all created and updated Answer rows in bulk.
    if answers_to_create:
        Answer.objects.bulk_create(answers_to_create)
    if answers_to_update:
        Answer.objects.bulk_update(answers_to_update, ["marks_awarded"])

    # Mark the attempt finished and store the computed score and submission time.
    locked_attempt.status = status
    locked_attempt.submitted_at = timezone.now()
    locked_attempt.score = total_score
    locked_attempt.save(update_fields=["status", "submitted_at", "score"])
    return locked_attempt


def finalize_if_expired(attempt: Attempt) -> Attempt:
    """Lazily auto-submit an in-progress attempt if its server deadline has passed."""
    # Only in-progress attempts past their deadline need lazy finalization (Section 9.3).
    if attempt.status == Attempt.Status.IN_PROGRESS and timezone.now() > attempt.deadline:
        return finalize_attempt(attempt, status=Attempt.Status.AUTO_SUBMITTED)
    return attempt


def finalize_expired_attempts_for_queryset(attempts_qs) -> None:
    """Check a queryset of in-progress attempts and lazily finalize any past deadline."""
    now = timezone.now()
    # Select exam alongside attempt so attempt.deadline needs zero extra queries.
    for attempt in attempts_qs.filter(status=Attempt.Status.IN_PROGRESS).select_related("exam"):
        if now > attempt.deadline:
            finalize_attempt(attempt, status=Attempt.Status.AUTO_SUBMITTED)


def build_result_review(attempt: Attempt, *, for_student: bool = False) -> dict:
    """Prepare per-question review data, percentage, markers, and conditional correct answers."""
    # Reuse the ordered question helper so review order matches what the student saw.
    ordered_items = get_ordered_questions_for_attempt(attempt)
    has_ungraded_written = False
    # Correct answer text is revealed to students only when enabled AND the exam has completed.
    reveal_correct_answers = bool(
        attempt.exam.show_correct_answers and attempt.exam.status == Exam.Status.COMPLETED
    )

    review_rows = []
    for item in ordered_items:
        question = item["question"]
        answer = item["answer"]
        options = item["options"]

        # Identify the correct option for MCQ questions.
        correct_option = next((opt for opt in options if opt.is_correct), None)

        # Compute per-question correctness marker shown on the result page.
        if question.question_type == Question.Type.MCQ:
            is_correct = bool(answer and answer.selected_option and answer.selected_option.is_correct)
            result_marker = "correct" if is_correct else "wrong"
        else:
            if answer is None or answer.marks_awarded is None:
                has_ungraded_written = True
                result_marker = "pending"
            elif answer.marks_awarded >= question.marks:
                result_marker = "correct"
            elif answer.marks_awarded > 0:
                result_marker = "partial"
            else:
                result_marker = "wrong"

        # Never leak correct option text to students before reveal conditions are met.
        visible_correct_option = (
            correct_option if (not for_student or reveal_correct_answers) else None
        )

        review_rows.append(
            {
                "display_number": item["display_number"],
                "question": question,
                "answer": answer,
                "correct_option": visible_correct_option,
                "result_marker": result_marker,
            }
        )

    total_marks = attempt.exam.total_marks
    current_score = attempt.score if attempt.score is not None else 0
    percentage = round((current_score / total_marks) * 100, 1) if total_marks > 0 else 0.0
    passed = current_score >= attempt.exam.passing_marks

    return {
        "review_rows": review_rows,
        "total_marks": total_marks,
        "current_score": current_score,
        "percentage": percentage,
        "passed": passed,
        "is_provisional": has_ungraded_written,
        "reveal_correct_answers": reveal_correct_answers,
    }


@transaction.atomic
def record_violation(attempt: Attempt, violation_type: str) -> dict:
    """Record a browser-detected proctoring violation with 2s debounce and auto-submit at limit."""
    # Reject unknown violation types so clients cannot inject arbitrary labels.
    if violation_type not in Violation.Type.values:
        return {"ok": False, "reason": "invalid_type"}

    # Lock the attempt row so concurrent violation requests count accurately.
    locked_attempt = (
        Attempt.objects.select_for_update()
        .select_related("exam")
        .get(pk=attempt.pk)
    )

    # Ignore violations once an attempt has left the in_progress state (Section 12.3).
    if locked_attempt.status != Attempt.Status.IN_PROGRESS:
        return {"ignored": True, "reason": "not_in_progress"}

    now = timezone.now()
    # Server-side 2-second debounce for identical violation types (e.g., blur + visibilitychange).
    debounce_cutoff = now - timedelta(seconds=VIOLATION_DEBOUNCE_SECONDS)
    if Violation.objects.filter(
        attempt=locked_attempt,
        type=violation_type,
        timestamp__gte=debounce_cutoff,
    ).exists():
        return {"ignored": True, "debounced": True}

    # Persist the violation event with details=None (reserved for future AI detectors).
    Violation.objects.create(
        attempt=locked_attempt,
        type=violation_type,
        details=None,
    )

    # Count total recorded violations on this attempt and compare against the exam limit.
    total_count = locked_attempt.violations.count()
    max_allowed = locked_attempt.exam.max_violations

    if total_count < max_allowed:
        return {
            "warn": True,
            "remaining": max_allowed - total_count,
            "count": total_count,
        }

    # Reaching max_violations auto-submits the attempt and grades all saved answers (Section 9.5).
    finalize_attempt(locked_attempt, status=Attempt.Status.AUTO_SUBMITTED)
    return {
        "terminate": True,
        "count": total_count,
    }


def save_snapshot(attempt: Attempt, uploaded_file) -> tuple[bool, str | None]:
    """Validate and save a webcam snapshot when snapshot_mode allows and cap is not reached."""
    # Ignore snapshots if the attempt is no longer active.
    if attempt.status != Attempt.Status.IN_PROGRESS:
        return False, "not_in_progress"

    # Refuse snapshots when the exam's snapshot_mode is set to off.
    if attempt.exam.snapshot_mode == Exam.SnapshotMode.OFF:
        return False, "snapshots_off"

    # Enforce per-attempt snapshot cap configured on the Exam.
    if attempt.snapshots.count() >= attempt.exam.max_snapshots_per_attempt:
        return False, "snapshot_limit_reached"

    # Reject missing or oversized files (> 300 KB).
    if uploaded_file is None:
        return False, "missing_file"
    if uploaded_file.size > MAX_SNAPSHOT_BYTES:
        return False, "file_too_large"

    # Validate the binary content with Pillow to guarantee it is a real JPEG or PNG image.
    try:
        img = Image.open(uploaded_file)
        img.verify()
        image_format = img.format
    except (UnidentifiedImageError, OSError, ValueError):
        return False, "invalid_image"
    finally:
        # Reset stream position so Django's ImageField storage writes the full file bytes.
        uploaded_file.seek(0)

    if image_format not in ("JPEG", "PNG"):
        return False, "unsupported_format"

    # Save via Django's ImageField storage API with analysis=None (reserved for future AI).
    snapshot = Snapshot.objects.create(
        attempt=attempt,
        image=uploaded_file,
        analysis=None,
    )
    # Invoke the future AI proctoring extension hook.
    analyze_snapshot(snapshot)
    return True, None


@transaction.atomic
def grade_written_answers(attempt: Attempt, grades: list[dict], *, actor: User | None = None) -> Attempt:
    """Save teacher marks and comments for short/code answers and recompute Attempt.score."""
    # Enforce in the service layer that only the owning teacher (never an admin) can alter marks.
    if actor is not None:
        if actor.role != User.Role.TEACHER or attempt.exam.created_by_id != actor.id:
            raise PermissionDenied("Administrators and other users cannot modify marks.")

    # Lock the attempt and load all its answers with their parent questions in one query.
    locked_attempt = Attempt.objects.select_for_update().select_related("exam").get(pk=attempt.pk)
    if not locked_attempt.is_finished:
        raise ValidationError("Only finished attempts can be graded.")

    answers_by_id = {
        ans.id: ans
        for ans in locked_attempt.answers.select_related("question").all()
    }
    questions_by_id = {
        q.id: q
        for q in locked_attempt.exam.questions.all()
    }

    answers_to_update = []
    answers_to_create = []

    for entry in grades:
        question_id = int(entry["question_id"])
        question = questions_by_id.get(question_id)
        if not question or question.question_type not in (Question.Type.SHORT, Question.Type.CODE):
            raise ValidationError("Invalid written question selected for grading.")

        marks_value = entry["marks_awarded"]
        if marks_value < 0 or marks_value > question.marks:
            raise ValidationError(
                f"Marks for Q{question.order} must be between 0 and {question.marks}."
            )

        comment = (entry.get("teacher_comment") or "").strip()
        existing = next(
            (ans for ans in answers_by_id.values() if ans.question_id == question_id),
            None,
        )
        if existing is None:
            # Create an Answer row if the student left the written question blank and teacher grades 0.
            new_ans = Answer(
                attempt=locked_attempt,
                question=question,
                text_answer="",
                marks_awarded=marks_value,
                teacher_comment=comment,
            )
            answers_to_create.append(new_ans)
        else:
            existing.marks_awarded = marks_value
            existing.teacher_comment = comment
            answers_to_update.append(existing)

    if answers_to_create:
        Answer.objects.bulk_create(answers_to_create)
    if answers_to_update:
        Answer.objects.bulk_update(answers_to_update, ["marks_awarded", "teacher_comment"])

    # Recompute Attempt.score as the sum of all non-null marks_awarded across every answer.
    all_answers = locked_attempt.answers.all()
    locked_attempt.score = sum(
        ans.marks_awarded for ans in all_answers if ans.marks_awarded is not None
    )
    locked_attempt.save(update_fields=["score"])
    return locked_attempt


def get_class_comparison_for_attempt(attempt: Attempt) -> dict | None:
    """Return class average, highest, and finished count once the exam is COMPLETED (Section 14)."""
    if attempt.exam.status != Exam.Status.COMPLETED:
        return None

    stats = Attempt.objects.filter(
        exam=attempt.exam,
        status__in=[Attempt.Status.SUBMITTED, Attempt.Status.AUTO_SUBMITTED],
    ).aggregate(
        class_avg=Avg("score"),
        class_high=Max("score"),
        class_count=Count("id"),
    )
    return {
        "class_average": round(float(stats["class_avg"] or 0), 2),
        "class_highest": int(stats["class_high"] or 0),
        "class_count": int(stats["class_count"] or 0),
    }
