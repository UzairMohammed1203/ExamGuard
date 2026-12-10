"""
Views for the student exam-taking loop and result page:
instructions, start, take screen, JSON autosave/submit/time endpoints, and result review.
"""

# Standard library JSON parsing for fetch() request bodies.
import json

# Django imports for rendering, redirects, JSON responses, and access checks.
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

# Role decorator and models/services from left-ward apps.
from accounts.decorators import role_required
from accounts.models import User
from exams.models import Exam
from .models import Attempt
from .services import (
    build_result_review,
    finalize_attempt,
    finalize_if_expired,
    get_class_comparison_for_attempt,
    get_ordered_questions_for_attempt,
    get_remaining_seconds,
    record_violation,
    save_answer,
    save_snapshot,
    start_attempt,
)


def _get_student_exam_or_403(exam_id: int, student: User):
    """Fetch a published, non-cancelled Exam and verify it belongs to the student's branch."""
    exam = get_object_or_404(
        Exam.objects.select_related("branch", "created_by"),
        pk=exam_id,
        is_published=True,
        is_cancelled=False,
    )
    if exam.branch_id != student.branch_id:
        return None, HttpResponseForbidden("This exam is not assigned to your branch.")
    return exam, None


def _get_owned_attempt_or_403(attempt_id: int, student: User):
    """Fetch an Attempt by ID and verify it belongs to the requesting student."""
    attempt = get_object_or_404(
        Attempt.objects.select_related("exam", "exam__branch", "student"),
        pk=attempt_id,
    )
    if attempt.student_id != student.id:
        return None, HttpResponseForbidden("You can only access your own exam attempt.")
    return attempt, None


@role_required(User.Role.STUDENT)
def exam_instructions_view(request, exam_id: int):
    """Display exam rules, duration, active cheating rules, and Start button."""
    exam, error_response = _get_student_exam_or_403(exam_id, request.user)
    if error_response:
        return error_response

    existing_attempt = Attempt.objects.filter(exam=exam, student=request.user).first()
    if existing_attempt:
        existing_attempt = finalize_if_expired(existing_attempt)

    return render(
        request,
        "attempts/instructions.html",
        {
            "exam": exam,
            "existing_attempt": existing_attempt,
            "is_active": exam.status == Exam.Status.ACTIVE,
        },
    )


@role_required(User.Role.STUDENT)
@require_POST
def exam_start_view(request, exam_id: int):
    """Create the student's single Attempt and redirect to the exam-taking screen."""
    exam, error_response = _get_student_exam_or_403(exam_id, request.user)
    if error_response:
        return error_response

    try:
        start_attempt(exam, request.user)
    except ValidationError as exc:
        messages.error(request, exc.message)
        return redirect("exam_instructions", exam_id=exam.id)

    return redirect("exam_take", exam_id=exam.id)


@role_required(User.Role.STUDENT)
def exam_take_view(request, exam_id: int):
    """Render the distraction-free exam screen for an existing in-progress attempt."""
    exam, error_response = _get_student_exam_or_403(exam_id, request.user)
    if error_response:
        return error_response

    attempt = Attempt.objects.filter(exam=exam, student=request.user).first()
    if not attempt:
        messages.warning(request, "Please read the instructions and click Start Exam first.")
        return redirect("exam_instructions", exam_id=exam.id)

    # Lazily finalize if the deadline passed while the browser was closed or idle.
    attempt = finalize_if_expired(attempt)
    if attempt.is_finished:
        return redirect("attempt_result", attempt_id=attempt.id)

    ordered_questions = get_ordered_questions_for_attempt(attempt)
    seconds_left = get_remaining_seconds(attempt)

    return render(
        request,
        "attempts/take_exam.html",
        {
            "exam": exam,
            "attempt": attempt,
            "ordered_questions": ordered_questions,
            "seconds_left": seconds_left,
        },
    )


@role_required(User.Role.STUDENT)
@require_POST
def autosave_answer_view(request, attempt_id: int):
    """JSON endpoint to autosave one answer while within server deadline + grace period."""
    attempt, error_response = _get_owned_attempt_or_403(attempt_id, request.user)
    if error_response:
        return JsonResponse({"ok": False, "reason": "forbidden"}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "reason": "invalid_json"}, status=400)

    question_id = payload.get("question_id")
    if not question_id:
        return JsonResponse({"ok": False, "reason": "missing_question"}, status=400)

    ok, reason = save_answer(
        attempt,
        int(question_id),
        selected_option_id=payload.get("selected_option_id"),
        text_answer=payload.get("text_answer", ""),
    )

    result_url = reverse("attempt_result", args=[attempt.id])
    if not ok:
        status_code = 400 if reason in ("invalid_question", "invalid_option") else 200
        return JsonResponse({"ok": False, "reason": reason, "redirect": result_url}, status=status_code)

    return JsonResponse({"ok": True})


@role_required(User.Role.STUDENT)
@require_POST
def attempt_time_view(request, attempt_id: int):
    """JSON endpoint returning server-authoritative remaining seconds for timer re-sync."""
    attempt, error_response = _get_owned_attempt_or_403(attempt_id, request.user)
    if error_response:
        return JsonResponse({"ok": False, "reason": "forbidden"}, status=403)

    attempt = finalize_if_expired(attempt)
    return JsonResponse({"seconds_left": get_remaining_seconds(attempt)})


@role_required(User.Role.STUDENT)
@require_POST
def submit_attempt_view(request, attempt_id: int):
    """JSON endpoint to finalize an attempt on manual submit or timer expiry."""
    attempt, error_response = _get_owned_attempt_or_403(attempt_id, request.user)
    if error_response:
        return JsonResponse({"ok": False, "reason": "forbidden"}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        payload = {}

    reason = payload.get("reason", "manual")
    target_status = (
        Attempt.Status.AUTO_SUBMITTED
        if reason == "timeout"
        else Attempt.Status.SUBMITTED
    )

    finalize_attempt(attempt, status=target_status)
    return JsonResponse({"redirect": reverse("attempt_result", args=[attempt.id])})


@role_required(User.Role.STUDENT)
def attempt_result_view(request, attempt_id: int):
    """Display the student's score, Provisional badge if written answers exist, and review."""
    attempt, error_response = _get_owned_attempt_or_403(attempt_id, request.user)
    if error_response:
        return error_response

    # Lazily finalize if the student opened the result URL right after their deadline expired.
    attempt = finalize_if_expired(attempt)
    if not attempt.is_finished:
        messages.info(request, "This attempt is still in progress.")
        return redirect("exam_take", exam_id=attempt.exam_id)

    review_context = build_result_review(attempt, for_student=True)
    class_comparison = get_class_comparison_for_attempt(attempt)
    return render(
        request,
        "attempts/result.html",
        {
            "attempt": attempt,
            "exam": attempt.exam,
            "class_comparison": class_comparison,
            **review_context,
        },
    )


@role_required(User.Role.STUDENT)
@require_POST
def record_violation_view(request, attempt_id: int):
    """JSON endpoint recording a browser violation and returning warn or terminate status."""
    attempt, error_response = _get_owned_attempt_or_403(attempt_id, request.user)
    if error_response:
        return JsonResponse({"ok": False, "reason": "forbidden"}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "reason": "invalid_json"}, status=400)

    violation_type = payload.get("type", "")
    outcome = record_violation(attempt, violation_type)
    if outcome.get("reason") == "invalid_type":
        return JsonResponse(outcome, status=400)

    # Attach the student result URL whenever reaching max_violations triggers auto-submit.
    if outcome.get("terminate"):
        outcome["redirect"] = reverse("attempt_result", args=[attempt.id])

    return JsonResponse(outcome)


@role_required(User.Role.STUDENT)
@require_POST
def upload_snapshot_view(request, attempt_id: int):
    """Multipart JSON endpoint validating and storing a webcam snapshot."""
    attempt, error_response = _get_owned_attempt_or_403(attempt_id, request.user)
    if error_response:
        return JsonResponse({"ok": False, "reason": "forbidden"}, status=403)

    uploaded_image = request.FILES.get("image")
    ok, reason = save_snapshot(attempt, uploaded_image)
    if not ok:
        status_code = 429 if reason == "snapshot_limit_reached" else 400
        return JsonResponse({"ok": False, "reason": reason}, status=status_code)

    return JsonResponse({"ok": True})
