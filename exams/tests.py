"""
Unit and integration tests for the exams app:
builder validation, total_marks computation, publish checks, teacher ownership,
and edit/delete lock once attempts exist.
"""

# Standard library import for exam schedule timestamps.
from datetime import timedelta

# Django imports for tests, exceptions, timezone, and URL helpers.
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

# App models and services under test.
from accounts.models import Branch, User
from attempts.models import Attempt
from exams.forms import ExamForm
from exams.models import Exam, Question
from exams.services import (
    add_question_to_exam,
    create_exam,
    delete_exam,
    publish_exam,
    update_exam,
)


class ExamBuilderTests(TestCase):
    """Verify exam creation, question building, publish validation, and edit locks."""

    def setUp(self):
        """Create branch, two teachers, one student, and baseline timestamps."""
        self.branch = Branch.objects.create(code="CO", name="Computer Engineering")
        self.teacher = User.objects.create_user(
            email="t1@test.local",
            password="Password123!",
            full_name="Teacher One",
            role=User.Role.TEACHER,
            is_approved=True,
            branch=self.branch,
        )
        self.other_teacher = User.objects.create_user(
            email="t2@test.local",
            password="Password123!",
            full_name="Teacher Two",
            role=User.Role.TEACHER,
            is_approved=True,
            branch=self.branch,
        )
        self.student = User.objects.create_user(
            email="s1@test.local",
            password="Password123!",
            full_name="Student One",
            role=User.Role.STUDENT,
            is_approved=True,
            branch=self.branch,
        )
        self.now = timezone.now()

    def _create_sample_exam(self, passing_marks: int = 2) -> Exam:
        """Helper creating a draft exam owned by self.teacher."""
        return create_exam(
            self.teacher,
            {
                "title": "Midterm Test",
                "description": "Unit test exam",
                "branch": self.branch,
                "start_time": self.now - timedelta(minutes=10),
                "end_time": self.now + timedelta(hours=2),
                "duration_minutes": 30,
                "passing_marks": passing_marks,
            },
        )

    def test_total_marks_computed_and_publish_validation_enforced(self):
        """Publishing fails with 0 questions or passing_marks > total_marks, then succeeds."""
        exam = self._create_sample_exam(passing_marks=10)
        self.assertEqual(exam.status, Exam.Status.DRAFT)
        self.assertEqual(exam.total_marks, 0)

        # Cannot publish with zero questions.
        with self.assertRaises(ValidationError):
            publish_exam(exam)

        # Add MCQ (2 marks) and Short (3 marks) -> total_marks = 5.
        add_question_to_exam(
            exam,
            question_type=Question.Type.MCQ,
            text="2 + 2 = ?",
            marks=2,
            order=1,
            option_texts=["3", "4", "5", "6"],
            correct_index=1,
        )
        add_question_to_exam(
            exam,
            question_type=Question.Type.SHORT,
            text="Define ORM.",
            marks=3,
            order=2,
        )
        self.assertEqual(exam.total_marks, 5)

        # Cannot publish while passing_marks (10) > total_marks (5).
        with self.assertRaises(ValidationError):
            publish_exam(exam)

        # Lower passing_marks to 3 and publish successfully.
        update_exam(
            exam,
            {
                "title": "Midterm Test",
                "description": "Unit test exam",
                "branch": self.branch,
                "start_time": self.now - timedelta(minutes=10),
                "end_time": self.now + timedelta(hours=2),
                "duration_minutes": 30,
                "passing_marks": 3,
            },
        )
        publish_exam(exam)
        self.assertTrue(exam.is_published)
        self.assertEqual(exam.status, Exam.Status.ACTIVE)

    def test_teacher_cannot_manage_another_teachers_exam(self):
        """Object-level permission blocks a teacher from opening or editing another's exam."""
        exam = self._create_sample_exam()
        self.client.force_login(self.other_teacher)
        self.assertEqual(self.client.get(reverse("exam_detail", args=[exam.id])).status_code, 403)
        self.assertEqual(self.client.post(reverse("exam_publish", args=[exam.id])).status_code, 403)
        self.assertEqual(self.client.post(reverse("exam_delete", args=[exam.id])).status_code, 403)

    def test_published_exam_cannot_be_edited_or_deleted_once_attempt_exists(self):
        """Once a student starts an attempt, editing, adding questions, and deleting are blocked."""
        exam = self._create_sample_exam(passing_marks=1)
        add_question_to_exam(
            exam,
            question_type=Question.Type.CODE,
            text="Print hello",
            marks=5,
            order=1,
            sample_input="",
            expected_output="hello",
        )
        publish_exam(exam)
        Attempt.objects.create(exam=exam, student=self.student, question_order=[])

        with self.assertRaises(ValidationError):
            update_exam(
                exam,
                {
                    "title": "Changed",
                    "description": "",
                    "branch": self.branch,
                    "start_time": self.now - timedelta(minutes=10),
                    "end_time": self.now + timedelta(hours=2),
                    "duration_minutes": 30,
                    "passing_marks": 1,
                },
            )
        with self.assertRaises(ValidationError):
            add_question_to_exam(exam, question_type=Question.Type.SHORT, text="Extra", marks=1, order=2)
        with self.assertRaises(ValidationError):
            delete_exam(exam)

    def test_exam_form_snapshot_mode_interval_and_show_correct_answers(self):
        """ExamForm enforces >= 60s interval in periodic mode and saves show_correct_answers."""
        base_data = {
            "title": "Rules Form Test",
            "description": "",
            "branch": self.branch.id,
            "start_time": (self.now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"),
            "end_time": (self.now + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M"),
            "duration_minutes": 30,
            "passing_marks": 1,
            "max_violations": 3,
            "snapshot_mode": Exam.SnapshotMode.PERIODIC,
            "max_snapshots_per_attempt": 15,
            "snapshot_interval_seconds": 30,
            "show_correct_answers": True,
        }
        bad_form = ExamForm(data=base_data)
        self.assertFalse(bad_form.is_valid())
        self.assertIn("snapshot_interval_seconds", bad_form.errors)

        base_data["snapshot_interval_seconds"] = 180
        good_form = ExamForm(data=base_data)
        self.assertTrue(good_form.is_valid())
        self.assertTrue(good_form.cleaned_data["show_correct_answers"])
        self.assertEqual(good_form.cleaned_data["snapshot_mode"], Exam.SnapshotMode.PERIODIC)
        self.assertEqual(good_form.cleaned_data["max_snapshots_per_attempt"], 15)
