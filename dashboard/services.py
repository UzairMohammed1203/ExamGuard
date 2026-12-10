"""
Read-only query and aggregation services for the dashboard app.
All dashboard card counts and paginated lists are computed in the database
with constant query counts (no N+1 loops).
"""

# Django imports for SQL conditional aggregation, pagination, and clock checks.
from django.core.paginator import Paginator
from django.db.models import Avg, Count, F, Max, Min, Q
from django.utils import timezone

# Allowed left-ward imports from accounts, exams, and attempts (dashboard owns no models).
from accounts.models import Branch, User
from attempts.models import Answer, Attempt
from attempts.services import finalize_expired_attempts_for_queryset
from exams.models import Exam, Question

# Standard page size across every list in ExamGuard (Section 4.8 rule 4).
PAGE_SIZE = 25


def paginate_queryset(queryset, page_number: int | str | None, per_page: int = PAGE_SIZE):
    """Return a Django Page object containing at most 25 rows."""
    paginator = Paginator(queryset, per_page)
    return paginator.get_page(page_number)


def get_student_exam_queryset(student: User, status_filter: str):
    """Return published, non-cancelled exams for the student's branch filtered by card status."""
    now = timezone.now()
    # Base scope: published, non-cancelled exams in this student's branch, annotated with total marks.
    base_qs = (
        Exam.objects.visible_to_student(student)
        .select_related("branch", "created_by")
        .with_total_marks()
    )
    # Attempt states that count as finished for this student.
    finished_statuses = [
        Attempt.Status.SUBMITTED,
        Attempt.Status.AUTO_SUBMITTED,
        Attempt.Status.TERMINATED,
    ]

    key = (status_filter or "available").lower()
    if key == "upcoming":
        return base_qs.filter(start_time__gt=now).order_by("start_time")

    if key == "completed":
        # Completed includes exams whose window ended or exams this student already finished.
        return (
            base_qs.filter(
                Q(end_time__lt=now)
                | Q(attempts__student=student, attempts__status__in=finished_statuses)
            )
            .distinct()
            .order_by("-end_time")
        )

    # Default 'available': currently active window and not yet finished by this student.
    return (
        base_qs.filter(start_time__lte=now, end_time__gte=now)
        .exclude(attempts__student=student, attempts__status__in=finished_statuses)
        .order_by("end_time")
    )


def get_student_dashboard_context(student: User) -> dict:
    """Compute real database counts for the student's Upcoming, Available, and Completed cards."""
    # Lazily finalize any expired in-progress attempts for this student before counting.
    finalize_expired_attempts_for_queryset(Attempt.objects.filter(student=student))

    now = timezone.now()
    finished_statuses = [
        Attempt.Status.SUBMITTED,
        Attempt.Status.AUTO_SUBMITTED,
        Attempt.Status.TERMINATED,
    ]
    base_qs = Exam.objects.visible_to_student(student)

    # Compute each card count via SQL COUNT queries rather than loading rows into Python.
    upcoming_count = base_qs.filter(start_time__gt=now).count()
    available_count = (
        base_qs.filter(start_time__lte=now, end_time__gte=now)
        .exclude(attempts__student=student, attempts__status__in=finished_statuses)
        .count()
    )
    completed_count = (
        base_qs.filter(
            Q(end_time__lt=now)
            | Q(attempts__student=student, attempts__status__in=finished_statuses)
        )
        .distinct()
        .count()
    )

    return {
        "upcoming_count": upcoming_count,
        "available_count": available_count,
        "completed_count": completed_count,
    }


def get_teacher_dashboard_context(teacher: User) -> dict:
    """Compute real database counts for a teacher's exams in one conditional aggregate query."""
    # Lazily finalize any expired attempts across this teacher's exams.
    finalize_expired_attempts_for_queryset(Attempt.objects.filter(exam__created_by=teacher))

    now = timezone.now()
    # Aggregate all four lifecycle counts in a single SQL query.
    counts = Exam.objects.filter(created_by=teacher).aggregate(
        upcoming_count=Count(
            "id",
            filter=Q(is_cancelled=False, is_published=True, start_time__gt=now),
        ),
        active_count=Count(
            "id",
            filter=Q(
                is_cancelled=False,
                is_published=True,
                start_time__lte=now,
                end_time__gte=now,
            ),
        ),
        completed_count=Count(
            "id",
            filter=Q(is_cancelled=False, is_published=True, end_time__lt=now),
        ),
        draft_count=Count(
            "id",
            filter=Q(is_cancelled=False, is_published=False),
        ),
    )

    return counts


def get_teacher_exam_queryset(teacher: User, status_filter: str, branch_id: str | None = None):
    """Return a teacher's own exams filtered by lifecycle status and optional branch."""
    queryset = (
        Exam.objects.filter(created_by=teacher)
        .select_related("branch")
        .with_total_marks()
        .by_lifecycle_status(status_filter)
    )
    # Apply optional branch filter from the dropdown if a valid integer branch ID is provided.
    if branch_id and str(branch_id).isdigit():
        queryset = queryset.filter(branch_id=int(branch_id))
    # Explicit ordering prevents UnorderedObjectListWarning after GROUP BY annotation.
    return queryset.order_by("-start_time", "-created_at")


def get_admin_dashboard_context() -> dict:
    """Compute real database summary counts for the Admin dashboard."""
    now = timezone.now()
    # Aggregate user counts in one SQL query.
    user_counts = User.objects.aggregate(
        pending_approvals_count=Count("id", filter=Q(is_approved=False)),
        total_users_count=Count("id"),
    )
    # Aggregate exam counts in one SQL query.
    exam_counts = Exam.objects.aggregate(
        active_exams_count=Count(
            "id",
            filter=Q(
                is_cancelled=False,
                is_published=True,
                start_time__lte=now,
                end_time__gte=now,
            ),
        ),
        total_exams_count=Count("id"),
    )
    total_branches_count = Branch.objects.count()

    return {
        **user_counts,
        **exam_counts,
        "total_branches_count": total_branches_count,
    }


def compute_score_bands(scores: list[int | None], total_marks: int) -> dict:
    """Group attempt scores into 5 equal bands from 0 to total_marks for Chart.js."""
    # Handle zero-mark exams gracefully without division by zero.
    if total_marks <= 0:
        return {
            "labels": ["0", "0", "0", "0", "0"],
            "counts": [0, 0, 0, 0, 0],
        }

    labels = []
    counts = [0, 0, 0, 0, 0]

    # Build clean band range labels across 5 equal slices from 0 to total_marks.
    for idx in range(5):
        low = round((idx * total_marks) / 5, 1)
        high = round(((idx + 1) * total_marks) / 5, 1)
        low_str = str(int(low)) if low == int(low) else str(low)
        high_str = str(int(high)) if high == int(high) else str(high)
        labels.append(f"{low_str}-{high_str}")

    # Assign each finished attempt score into its matching band index (0..4).
    for raw_score in scores:
        score_val = max(0, int(raw_score or 0))
        if score_val >= total_marks:
            band_idx = 4
        else:
            band_idx = min(4, int((score_val * 5) / total_marks))
        counts[band_idx] += 1

    return {"labels": labels, "counts": counts}


def get_exam_statistics_context(exam: Exam) -> dict:
    """Compute pass/fail, average/high/low, 5 score bands, and per-question stats in SQL."""
    # Lazily finalize any expired in-progress attempts before aggregating stats.
    finalize_expired_attempts_for_queryset(exam.attempts.all())

    finished_statuses = [Attempt.Status.SUBMITTED, Attempt.Status.AUTO_SUBMITTED]
    finished_qs = Attempt.objects.filter(exam=exam, status__in=finished_statuses)

    # Count eligible approved students in this exam's branch.
    branch_students = User.objects.filter(
        role=User.Role.STUDENT,
        is_approved=True,
        branch_id=exam.branch_id,
    ).count()

    # Compute attempt, pass, and score aggregates in one SQL query.
    summary = finished_qs.aggregate(
        attempted=Count("id"),
        passed=Count("id", filter=Q(score__gte=exam.passing_marks)),
        avg_score=Avg("score"),
        high_score=Max("score"),
        low_score=Min("score"),
    )

    attempted = int(summary["attempted"] or 0)
    passed = int(summary["passed"] or 0)
    failed = max(0, attempted - passed)
    absent = max(0, branch_students - attempted)
    pass_percentage = round((passed / attempted) * 100, 1) if attempted > 0 else 0.0

    # Show zeros gracefully when there are zero finished attempts yet (UC8).
    avg_score = round(float(summary["avg_score"]), 2) if attempted > 0 and summary["avg_score"] is not None else 0.0
    high_score = int(summary["high_score"]) if attempted > 0 and summary["high_score"] is not None else 0
    low_score = int(summary["low_score"]) if attempted > 0 and summary["low_score"] is not None else 0

    # Fetch finished attempt scores in a single column query to build the 5-band bar chart.
    scores = list(finished_qs.values_list("score", flat=True))
    total_marks = exam.total_marks
    score_bands = compute_score_bands(scores, total_marks)

    # Aggregate per-question answered & correct counts in one grouped SQL query (no N+1).
    question_stats_rows = (
        Answer.objects.filter(attempt__exam=exam, attempt__status__in=finished_statuses)
        .values("question_id")
        .annotate(
            answered_count=Count(
                "id",
                filter=Q(selected_option__isnull=False) | ~Q(text_answer=""),
            ),
            correct_count=Count(
                "id",
                filter=Q(marks_awarded=F("question__marks")),
            ),
        )
    )
    stats_by_qid = {row["question_id"]: row for row in question_stats_rows}

    per_question_rows = []
    for question in exam.questions.order_by("order", "id"):
        q_stat = stats_by_qid.get(question.id, {})
        answered_count = int(q_stat.get("answered_count") or 0)
        correct_count = int(q_stat.get("correct_count") or 0)
        # Section 14: wrong = answered wrong plus unanswered across finished attempts.
        wrong_count = max(0, attempted - correct_count)
        accuracy = round((correct_count / attempted) * 100, 1) if attempted > 0 else 0.0
        per_question_rows.append(
            {
                "question": question,
                "answered": answered_count,
                "correct": correct_count,
                "wrong": wrong_count,
                "accuracy": accuracy,
            }
        )

    return {
        "exam": exam,
        "total_marks": total_marks,
        "branch_students": branch_students,
        "attempted": attempted,
        "absent": absent,
        "passed": passed,
        "failed": failed,
        "pass_percentage": pass_percentage,
        "average_score": avg_score,
        "highest_score": high_score,
        "lowest_score": low_score,
        "score_bands": score_bands,
        "chart_payload": {
            "passed": passed,
            "failed": failed,
            "band_labels": score_bands["labels"],
            "band_counts": score_bands["counts"],
        },
        "per_question_rows": per_question_rows,
    }


def get_student_records_context(exam: Exam, page_number: int | str | None) -> dict:
    """Return paginated student records for finished attempts of one exam without N+1 queries."""
    # Lazily finalize any expired in-progress attempts before listing records.
    finalize_expired_attempts_for_queryset(exam.attempts.all())

    finished_statuses = [Attempt.Status.SUBMITTED, Attempt.Status.AUTO_SUBMITTED]
    total_questions = exam.questions.count()
    total_marks = exam.total_marks

    records_qs = (
        Attempt.objects.filter(exam=exam, status__in=finished_statuses)
        .select_related("student")
        .annotate(
            violation_count=Count("violations", distinct=True),
            correct_count=Count(
                "answers",
                filter=Q(answers__marks_awarded=F("answers__question__marks")),
                distinct=True,
            ),
        )
        .order_by("-score", "student__full_name")
    )

    page_obj = paginate_queryset(records_qs, page_number)

    # Attach computed display fields to the <=25 rows on the current page only.
    for attempt in page_obj.object_list:
        score_val = int(attempt.score or 0)
        attempt.display_score = score_val
        attempt.percentage = round((score_val / total_marks) * 100, 1) if total_marks > 0 else 0.0
        attempt.passed = score_val >= exam.passing_marks
        attempt.questions_wrong = max(0, total_questions - attempt.correct_count)

    return {
        "exam": exam,
        "total_marks": total_marks,
        "total_questions": total_questions,
        "page_obj": page_obj,
    }


def get_teacher_review_queryset(teacher: User):
    """Return finished attempts on teacher's exams that include written (short/code) questions."""
    finalize_expired_attempts_for_queryset(Attempt.objects.filter(exam__created_by=teacher))

    finished_statuses = [Attempt.Status.SUBMITTED, Attempt.Status.AUTO_SUBMITTED]
    return (
        Attempt.objects.filter(
            exam__created_by=teacher,
            status__in=finished_statuses,
            exam__questions__question_type__in=[Question.Type.SHORT, Question.Type.CODE],
        )
        .select_related("exam", "exam__branch", "student")
        .annotate(
            written_total=Count(
                "exam__questions",
                filter=Q(exam__questions__question_type__in=[Question.Type.SHORT, Question.Type.CODE]),
                distinct=True,
            ),
            written_graded=Count(
                "answers",
                filter=Q(
                    answers__question__question_type__in=[Question.Type.SHORT, Question.Type.CODE],
                    answers__marks_awarded__isnull=False,
                ),
                distinct=True,
            ),
        )
        .distinct()
        .order_by("-submitted_at")
    )


def get_admin_attempts_queryset():
    """Return all finished attempts across all exams and branches for read-only admin review."""
    return (
        Attempt.objects.filter(
            status__in=[
                Attempt.Status.SUBMITTED,
                Attempt.Status.AUTO_SUBMITTED,
                Attempt.Status.TERMINATED,
            ]
        )
        .select_related("exam", "exam__branch", "student")
        .annotate(violation_count=Count("violations", distinct=True))
        .order_by("-submitted_at", "-started_at")
    )
