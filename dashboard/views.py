"""
Thin dashboard and exam-list views for Student, Teacher, and Admin portals.
All counts and querysets come from dashboard/services.py.
"""

# Django imports for rendering, redirects, messages, and HTTP 403/404 responses.
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render

# Role decorator and models/services from left-ward apps.
from accounts.decorators import role_required
from accounts.models import Branch, User
from attempts.models import Attempt
from attempts.services import build_result_review, finalize_if_expired, grade_written_answers
from exams.models import Exam, Question
from .services import (
    get_admin_attempts_queryset,
    get_admin_dashboard_context,
    get_exam_statistics_context,
    get_student_dashboard_context,
    get_student_exam_queryset,
    get_student_records_context,
    get_teacher_dashboard_context,
    get_teacher_exam_queryset,
    get_teacher_review_queryset,
    paginate_queryset,
)


@role_required(User.Role.STUDENT)
def student_dashboard_view(request):
    """Render student home cards (Upcoming, Available, Completed) with real DB counts."""
    counts = get_student_dashboard_context(request.user)
    return render(request, "dashboard/student_dashboard.html", counts)


@role_required(User.Role.STUDENT)
def student_exam_list_view(request, status: str):
    """Paginated list (25/page) of branch exams matching the clicked student card."""
    allowed_statuses = {"upcoming", "available", "completed"}
    if status not in allowed_statuses:
        raise Http404("Unknown exam status filter.")

    exams_qs = get_student_exam_queryset(request.user, status)
    page_obj = paginate_queryset(exams_qs, request.GET.get("page"))

    # Fetch this student's attempts for the displayed exams in a single query.
    exam_ids = [exam.id for exam in page_obj.object_list]
    attempts_by_exam = {
        attempt.exam_id: attempt
        for attempt in Attempt.objects.filter(student=request.user, exam_id__in=exam_ids)
    }
    for exam in page_obj.object_list:
        exam.student_attempt = attempts_by_exam.get(exam.id)

    return render(
        request,
        "dashboard/student_exam_list.html",
        {"status": status, "page_obj": page_obj},
    )


@role_required(User.Role.TEACHER)
def teacher_dashboard_view(request):
    """Render teacher home cards (Upcoming, Active, Completed, Draft) with real DB counts."""
    counts = get_teacher_dashboard_context(request.user)
    return render(request, "dashboard/teacher_dashboard.html", counts)


@role_required(User.Role.TEACHER)
def teacher_exam_list_view(request, status: str):
    """Paginated list (25/page) of the teacher's exams with branch filter dropdown."""
    allowed_statuses = {"upcoming", "scheduled", "active", "completed", "draft", "cancelled"}
    if status not in allowed_statuses:
        raise Http404("Unknown exam status filter.")

    selected_branch = request.GET.get("branch", "")
    exams_qs = get_teacher_exam_queryset(request.user, status, selected_branch)
    page_obj = paginate_queryset(exams_qs, request.GET.get("page"))
    branches = Branch.objects.all()

    return render(
        request,
        "dashboard/teacher_exam_list.html",
        {
            "status": status,
            "page_obj": page_obj,
            "branches": branches,
            "selected_branch": selected_branch,
        },
    )


@role_required(User.Role.ADMIN)
def admin_dashboard_view(request):
    """Render admin summary cards with real user, branch, and exam counts."""
    counts = get_admin_dashboard_context()
    return render(request, "dashboard/admin_dashboard.html", counts)


def _get_teacher_exam_or_403(exam_id: int, teacher: User):
    """Fetch an Exam and verify it belongs to the requesting teacher."""
    exam = get_object_or_404(Exam.objects.select_related("branch", "created_by"), pk=exam_id)
    if exam.created_by_id != teacher.id:
        return None, HttpResponseForbidden("You can only view statistics and records for your own exams.")
    return exam, None


def _get_teacher_attempt_or_403(attempt_id: int, teacher: User):
    """Fetch an Attempt and verify its parent exam belongs to the requesting teacher."""
    attempt = get_object_or_404(
        Attempt.objects.select_related("exam", "exam__branch", "student"),
        pk=attempt_id,
    )
    if attempt.exam.created_by_id != teacher.id:
        return None, HttpResponseForbidden("You can only inspect attempts on your own exams.")
    return attempt, None


@role_required(User.Role.TEACHER)
def exam_statistics_view(request, exam_id: int):
    """Display Chart.js pass/fail & score distribution charts plus per-question accuracy."""
    exam, error_response = _get_teacher_exam_or_403(exam_id, request.user)
    if error_response:
        return error_response

    context = get_exam_statistics_context(exam)
    return render(request, "dashboard/exam_stats.html", context)


@role_required(User.Role.TEACHER)
def exam_student_records_view(request, exam_id: int):
    """Display paginated student records (25/page) for finished attempts of one exam."""
    exam, error_response = _get_teacher_exam_or_403(exam_id, request.user)
    if error_response:
        return error_response

    context = get_student_records_context(exam, request.GET.get("page"))
    return render(request, "dashboard/exam_students.html", context)


@role_required(User.Role.TEACHER)
def teacher_attempt_detail_view(request, attempt_id: int):
    """Display answers, correct answers, chronological violations, and snapshot gallery."""
    attempt, error_response = _get_teacher_attempt_or_403(attempt_id, request.user)
    if error_response:
        return error_response

    attempt = finalize_if_expired(attempt)
    review_context = build_result_review(attempt)
    violations = list(attempt.violations.order_by("timestamp"))
    snapshots = list(attempt.snapshots.order_by("taken_at"))

    return render(
        request,
        "dashboard/attempt_detail.html",
        {
            "attempt": attempt,
            "exam": attempt.exam,
            "violations": violations,
            "snapshots": snapshots,
            **review_context,
        },
    )


@role_required(User.Role.TEACHER)
def teacher_review_list_view(request):
    """Paginated list of finished attempts on teacher's exams that have written answers."""
    attempts_qs = get_teacher_review_queryset(request.user)
    page_obj = paginate_queryset(attempts_qs, request.GET.get("page"))

    for attempt in page_obj.object_list:
        attempt.pending_written = max(0, attempt.written_total - attempt.written_graded)

    return render(request, "dashboard/teacher_review_list.html", {"page_obj": page_obj})


@role_required(User.Role.TEACHER)
def teacher_review_detail_view(request, attempt_id: int):
    """Display short/code responses for one attempt and save teacher marks/comments."""
    attempt, error_response = _get_teacher_attempt_or_403(attempt_id, request.user)
    if error_response:
        return error_response

    attempt = finalize_if_expired(attempt)
    review_context = build_result_review(attempt)
    written_rows = [
        row
        for row in review_context["review_rows"]
        if row["question"].question_type in (Question.Type.SHORT, Question.Type.CODE)
    ]

    if request.method == "POST":
        grades_payload = []
        parse_error = None
        for row in written_rows:
            q = row["question"]
            raw_marks = request.POST.get(f"marks_{q.id}", "").strip()
            comment = request.POST.get(f"comment_{q.id}", "")
            if raw_marks == "":
                parse_error = f"Please enter marks for Q{row['display_number']} (0 to {q.marks})."
                break
            try:
                marks_int = int(raw_marks)
            except ValueError:
                parse_error = f"Marks for Q{row['display_number']} must be a whole number."
                break
            grades_payload.append(
                {
                    "question_id": q.id,
                    "marks_awarded": marks_int,
                    "teacher_comment": comment,
                }
            )

        if parse_error:
            messages.error(request, parse_error)
        else:
            try:
                grade_written_answers(attempt, grades_payload, actor=request.user)
            except PermissionDenied as exc:
                return HttpResponseForbidden(str(exc))
            except ValidationError as exc:
                messages.error(request, exc.message)
            else:
                messages.success(request, "Grades saved and attempt total score updated.")
                return redirect("teacher_review_detail", attempt_id=attempt.id)

    return render(
        request,
        "dashboard/teacher_review_detail.html",
        {
            "attempt": attempt,
            "exam": attempt.exam,
            "written_rows": written_rows,
            "is_provisional": review_context["is_provisional"],
            "total_marks": review_context["total_marks"],
        },
    )


@role_required(User.Role.ADMIN)
def admin_attempts_list_view(request):
    """Paginated read-only list of student attempts across all exams for any admin."""
    attempts_qs = get_admin_attempts_queryset()
    page_obj = paginate_queryset(attempts_qs, request.GET.get("page"))
    return render(request, "dashboard/admin_attempts.html", {"page_obj": page_obj})


@role_required(User.Role.ADMIN)
def admin_attempt_detail_view(request, attempt_id: int):
    """Read-only attempt inspection for admins; strictly blocks any mark modifications."""
    # Enforce in the view that admins can only inspect (GET), never submit changes.
    if request.method != "GET":
        return HttpResponseForbidden("Administrators may view answers and grades but cannot change marks.")

    attempt = get_object_or_404(
        Attempt.objects.select_related("exam", "exam__branch", "student"),
        pk=attempt_id,
    )
    attempt = finalize_if_expired(attempt)
    review_context = build_result_review(attempt)
    violations = list(attempt.violations.order_by("timestamp"))
    snapshots = list(attempt.snapshots.order_by("taken_at"))

    return render(
        request,
        "dashboard/attempt_detail.html",
        {
            "attempt": attempt,
            "exam": attempt.exam,
            "violations": violations,
            "snapshots": snapshots,
            "read_only": True,
            **review_context,
        },
    )
