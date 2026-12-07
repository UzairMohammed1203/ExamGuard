"""
Teacher exam-builder views: create, inspect/add questions, edit, publish, and delete.
Every view checks teacher role AND verifies the exam belongs to request.user.
"""

# Django imports for rendering, redirects, 404/403 helpers, and messages.
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

# Role decorator from accounts and local forms/models/services.
from accounts.decorators import role_required
from accounts.models import User
from .forms import ExamForm, QuestionForm
from .models import Exam, Question
from .services import (
    add_question_to_exam,
    can_edit_exam,
    create_exam,
    delete_exam,
    delete_question,
    publish_exam,
    update_exam,
)


def _get_owned_exam_or_403(exam_id: int, teacher: User):
    """Fetch an Exam by ID and ensure it belongs to the requesting teacher."""
    exam = get_object_or_404(Exam.objects.select_related("branch", "created_by"), pk=exam_id)
    if exam.created_by_id != teacher.id:
        return None, HttpResponseForbidden("You can only manage your own exams.")
    return exam, None


@role_required(User.Role.TEACHER)
def exam_create_view(request):
    """Allow a teacher to create a new draft exam with schedule and cheating rules."""
    form = ExamForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            exam = create_exam(request.user, form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, f"Draft exam '{exam.title}' created. Now add questions below.")
            return redirect("exam_detail", exam_id=exam.id)

    return render(request, "exams/exam_form.html", {"form": form, "is_edit": False})


@role_required(User.Role.TEACHER)
def exam_detail_view(request, exam_id: int):
    """Show the teacher's exam builder: metadata, questions list, add-question form, and publish."""
    exam, error_response = _get_owned_exam_or_403(exam_id, request.user)
    if error_response:
        return error_response

    questions = list(exam.questions.prefetch_related("options").all())
    next_order = (questions[-1].order + 1) if questions else 1
    editable = can_edit_exam(exam)

    question_form = QuestionForm(request.POST or None, initial={"order": next_order})

    # Handle adding a new question directly from the exam builder page.
    if request.method == "POST":
        if not editable:
            messages.error(request, "This exam is locked because attempts already exist or it was cancelled.")
            return redirect("exam_detail", exam_id=exam.id)

        if question_form.is_valid():
            try:
                add_question_to_exam(
                    exam,
                    question_type=question_form.cleaned_data["question_type"],
                    text=question_form.cleaned_data["text"],
                    marks=question_form.cleaned_data["marks"],
                    order=question_form.cleaned_data["order"],
                    sample_input=question_form.cleaned_data.get("sample_input", ""),
                    expected_output=question_form.cleaned_data.get("expected_output", ""),
                    option_texts=question_form.cleaned_data.get("option_texts"),
                    correct_index=question_form.cleaned_data.get("correct_index"),
                )
            except ValidationError as exc:
                question_form.add_error(None, exc.message)
            else:
                messages.success(request, "Question added.")
                return redirect("exam_detail", exam_id=exam.id)

    return render(
        request,
        "exams/exam_detail.html",
        {
            "exam": exam,
            "questions": questions,
            "question_form": question_form,
            "editable": editable,
        },
    )


@role_required(User.Role.TEACHER)
def exam_edit_view(request, exam_id: int):
    """Edit an existing exam's details and rules while it has no student attempts."""
    exam, error_response = _get_owned_exam_or_403(exam_id, request.user)
    if error_response:
        return error_response

    if not can_edit_exam(exam):
        messages.error(request, "This exam cannot be edited once student attempts exist.")
        return redirect("exam_detail", exam_id=exam.id)

    form = ExamForm(request.POST or None, instance=exam)
    if request.method == "POST" and form.is_valid():
        try:
            update_exam(exam, form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, "Exam details updated.")
            return redirect("exam_detail", exam_id=exam.id)

    return render(request, "exams/exam_form.html", {"form": form, "exam": exam, "is_edit": True})


@role_required(User.Role.TEACHER)
@require_POST
def exam_publish_view(request, exam_id: int):
    """Validate FR-E4 rules and publish the teacher's exam."""
    exam, error_response = _get_owned_exam_or_403(exam_id, request.user)
    if error_response:
        return error_response

    try:
        publish_exam(exam)
    except ValidationError as exc:
        messages.error(request, exc.message)
    else:
        messages.success(request, f"Exam '{exam.title}' is now published.")

    return redirect("exam_detail", exam_id=exam.id)


@role_required(User.Role.TEACHER)
@require_POST
def exam_delete_view(request, exam_id: int):
    """Delete an exam if it has no student attempts yet."""
    exam, error_response = _get_owned_exam_or_403(exam_id, request.user)
    if error_response:
        return error_response

    title = exam.title
    try:
        delete_exam(exam)
    except ValidationError as exc:
        messages.error(request, exc.message)
        return redirect("exam_detail", exam_id=exam.id)

    messages.success(request, f"Exam '{title}' deleted.")
    return redirect("teacher_dashboard")


@role_required(User.Role.TEACHER)
@require_POST
def question_delete_view(request, exam_id: int, question_id: int):
    """Remove a question from an editable exam."""
    exam, error_response = _get_owned_exam_or_403(exam_id, request.user)
    if error_response:
        return error_response

    question = get_object_or_404(Question, pk=question_id, exam=exam)
    try:
        delete_question(question)
    except ValidationError as exc:
        messages.error(request, exc.message)
    else:
        messages.success(request, "Question removed.")

    return redirect("exam_detail", exam_id=exam.id)
