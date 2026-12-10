"""
Tests for dashboard counts, branch filtering, and query-count scalability.
Verifies real database counts and checks that query counts remain constant as records grow.
"""

# Standard library import for exam scheduling offsets.
from datetime import timedelta

# Django imports for tests, permissions, query capture, and URL helpers.
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

# App models and services under test.
from accounts.models import Branch, User
from attempts.models import Answer, Attempt, Violation
from attempts.services import finalize_attempt, grade_written_answers, save_answer, start_attempt
from exams.models import Question
from exams.services import add_question_to_exam, create_exam, publish_exam


class DashboardCountsAndScalabilityTests(TestCase):
    """Verify dashboard cards match DB state and query counts stay bounded."""

    def setUp(self):
        """Create two branches, admin, teacher, and students plus active/upcoming/draft exams."""
        self.co = Branch.objects.create(code="CO", name="Computer Engineering")
        self.me = Branch.objects.create(code="ME", name="Mechanical Engineering")
        self.admin = User.objects.create_superuser(
            email="admin@test.local",
            password="Password123!",
            full_name="Admin",
        )
        self.teacher = User.objects.create_user(
            email="teacher@test.local",
            password="Password123!",
            full_name="Teacher",
            role=User.Role.TEACHER,
            is_approved=True,
            branch=self.co,
        )
        self.student = User.objects.create_user(
            email="student@test.local",
            password="Password123!",
            full_name="Student",
            role=User.Role.STUDENT,
            is_approved=True,
            branch=self.co,
        )

        now = timezone.now()
        # Active CO exam.
        self.active_exam = create_exam(
            self.teacher,
            {
                "title": "Active CO",
                "description": "",
                "branch": self.co,
                "start_time": now - timedelta(minutes=10),
                "end_time": now + timedelta(minutes=50),
                "duration_minutes": 30,
                "passing_marks": 1,
            },
        )
        add_question_to_exam(self.active_exam, question_type=Question.Type.SHORT, text="Q1", marks=2, order=1)
        publish_exam(self.active_exam)

        # Upcoming CO exam.
        self.upcoming_exam = create_exam(
            self.teacher,
            {
                "title": "Upcoming CO",
                "description": "",
                "branch": self.co,
                "start_time": now + timedelta(hours=2),
                "end_time": now + timedelta(hours=4),
                "duration_minutes": 30,
                "passing_marks": 1,
            },
        )
        add_question_to_exam(self.upcoming_exam, question_type=Question.Type.SHORT, text="Q1", marks=2, order=1)
        publish_exam(self.upcoming_exam)

        # Draft ME exam (visible to teacher, not to CO student).
        self.draft_me = create_exam(
            self.teacher,
            {
                "title": "Draft ME",
                "description": "",
                "branch": self.me,
                "start_time": now + timedelta(hours=1),
                "end_time": now + timedelta(hours=2),
                "duration_minutes": 20,
                "passing_marks": 1,
            },
        )

    def test_dashboard_card_counts_match_database(self):
        """Student, teacher, and admin dashboard contexts reflect real DB counts."""
        self.client.force_login(self.student)
        s_resp = self.client.get(reverse("student_dashboard"))
        self.assertEqual(s_resp.context["available_count"], 1)
        self.assertEqual(s_resp.context["upcoming_count"], 1)
        self.assertEqual(s_resp.context["completed_count"], 0)

        self.client.force_login(self.teacher)
        t_resp = self.client.get(reverse("teacher_dashboard"))
        self.assertEqual(t_resp.context["active_count"], 1)
        self.assertEqual(t_resp.context["upcoming_count"], 1)
        self.assertEqual(t_resp.context["draft_count"], 1)
        self.assertEqual(t_resp.context["completed_count"], 0)

        # Teacher branch filter returns only ME draft when ?branch=<me.id>.
        filtered = self.client.get(reverse("teacher_exam_list", args=["draft"]), {"branch": self.me.id})
        self.assertEqual(len(filtered.context["page_obj"].object_list), 1)
        self.assertEqual(filtered.context["page_obj"].object_list[0].id, self.draft_me.id)

        self.client.force_login(self.admin)
        a_resp = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(a_resp.context["active_exams_count"], 1)
        self.assertEqual(a_resp.context["total_exams_count"], 3)
        self.assertEqual(a_resp.context["total_branches_count"], 2)

    def test_dashboard_query_counts_do_not_grow_with_more_students(self):
        """Adding 25 more students and attempts does not increase dashboard query count."""
        self.client.force_login(self.teacher)
        with CaptureQueriesContext(connection) as before_ctx:
            self.client.get(reverse("teacher_dashboard"))
        before_queries = len(before_ctx)

        # Bulk-insert 25 students and completed attempts on active_exam.
        extra_students = User.objects.bulk_create(
            [
                User(
                    email=f"bulk{i}@test.local",
                    full_name=f"Bulk {i}",
                    role=User.Role.STUDENT,
                    is_approved=True,
                    branch=self.co,
                    password="!",
                )
                for i in range(25)
            ]
        )
        Attempt.objects.bulk_create(
            [
                Attempt(
                    exam=self.active_exam,
                    student=stu,
                    status=Attempt.Status.SUBMITTED,
                    score=2,
                    question_order=[],
                )
                for stu in extra_students
            ]
        )

        with CaptureQueriesContext(connection) as after_ctx:
            self.client.get(reverse("teacher_dashboard"))
        after_queries = len(after_ctx)

        self.assertEqual(before_queries, after_queries)

    def test_three_student_statistics_accuracy_and_zero_attempts(self):
        """Statistics compute accurate pass/fail, avg/high/low, and per-question metrics for 3 students."""
        now = timezone.now()
        stats_exam = create_exam(
            self.teacher,
            {
                "title": "3-Student Stats Exam",
                "description": "",
                "branch": self.co,
                "start_time": now - timedelta(minutes=20),
                "end_time": now + timedelta(minutes=40),
                "duration_minutes": 30,
                "passing_marks": 2,
                "shuffle_questions": False,
                "shuffle_options": False,
            },
        )
        q1 = add_question_to_exam(
            stats_exam,
            question_type=Question.Type.MCQ,
            text="Q1",
            marks=2,
            order=1,
            option_texts=["A", "B", "C", "D"],
            correct_index=0,
        )
        q2 = add_question_to_exam(
            stats_exam,
            question_type=Question.Type.MCQ,
            text="Q2",
            marks=2,
            order=2,
            option_texts=["W", "X", "Y", "Z"],
            correct_index=1,
        )
        publish_exam(stats_exam)

        self.client.force_login(self.teacher)
        # Zero attempts returns 200 with clean zeros.
        empty_resp = self.client.get(reverse("exam_stats", args=[stats_exam.id]))
        self.assertEqual(empty_resp.status_code, 200)
        self.assertEqual(empty_resp.context["attempted"], 0)
        self.assertEqual(empty_resp.context["average_score"], 0.0)

        # Create 3 additional CO students (total 4 CO students: 3 attempt, 1 absent).
        s2 = User.objects.create_user(
            email="s2@test.local", password="Password123!", full_name="S2",
            role=User.Role.STUDENT, is_approved=True, branch=self.co, enrollment_no="CO2",
        )
        s3 = User.objects.create_user(
            email="s3@test.local", password="Password123!", full_name="S3",
            role=User.Role.STUDENT, is_approved=True, branch=self.co, enrollment_no="CO3",
        )
        s4_absent = User.objects.create_user(
            email="s4@test.local", password="Password123!", full_name="S4 Absent",
            role=User.Role.STUDENT, is_approved=True, branch=self.co, enrollment_no="CO4",
        )

        q1_right = q1.options.get(is_correct=True)
        q1_wrong = q1.options.filter(is_correct=False).first()
        q2_right = q2.options.get(is_correct=True)

        # Student 1 scores 4/4 (both correct).
        a1 = start_attempt(stats_exam, self.student)
        save_answer(a1, q1.id, selected_option_id=q1_right.id)
        save_answer(a1, q2.id, selected_option_id=q2_right.id)
        finalize_attempt(a1)

        # Student 2 scores 2/4 (Q1 right, Q2 unanswered).
        a2 = start_attempt(stats_exam, s2)
        save_answer(a2, q1.id, selected_option_id=q1_right.id)
        finalize_attempt(a2)

        # Student 3 scores 0/4 (Q1 wrong, Q2 unanswered) and has 1 violation.
        a3 = start_attempt(stats_exam, s3)
        save_answer(a3, q1.id, selected_option_id=q1_wrong.id)
        Violation.objects.create(attempt=a3, type=Violation.Type.TAB_SWITCH)
        finalize_attempt(a3)

        resp = self.client.get(reverse("exam_stats", args=[stats_exam.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["branch_students"], 4)
        self.assertEqual(resp.context["attempted"], 3)
        self.assertEqual(resp.context["absent"], 1)
        self.assertEqual(resp.context["passed"], 2)
        self.assertEqual(resp.context["failed"], 1)
        self.assertEqual(resp.context["pass_percentage"], 66.7)
        self.assertEqual(resp.context["average_score"], 2.0)
        self.assertEqual(resp.context["highest_score"], 4)
        self.assertEqual(resp.context["lowest_score"], 0)
        self.assertEqual(sum(resp.context["score_bands"]["counts"]), 3)

        # Q1: 3 answered, 2 correct, 1 wrong, 66.7%; Q2: 1 answered, 1 correct, 2 wrong, 33.3%.
        q_rows = resp.context["per_question_rows"]
        self.assertEqual(q_rows[0]["answered"], 3)
        self.assertEqual(q_rows[0]["correct"], 2)
        self.assertEqual(q_rows[0]["wrong"], 1)
        self.assertEqual(q_rows[0]["accuracy"], 66.7)
        self.assertEqual(q_rows[1]["answered"], 1)
        self.assertEqual(q_rows[1]["correct"], 1)
        self.assertEqual(q_rows[1]["wrong"], 2)
        self.assertEqual(q_rows[1]["accuracy"], 33.3)

        # Student records page lists all 3 finished attempts with violation count and View link.
        records_resp = self.client.get(reverse("exam_students", args=[stats_exam.id]))
        self.assertEqual(records_resp.status_code, 200)
        self.assertEqual(records_resp.context["page_obj"].paginator.count, 3)

    def test_manual_grading_updates_score_and_clears_provisional_and_blocks_other_teacher(self):
        """Teacher grading validates max marks, recomputes score, and blocks non-owner teachers."""
        other_teacher = User.objects.create_user(
            email="other_t@test.local", password="Password123!", full_name="Other",
            role=User.Role.TEACHER, is_approved=True, branch=self.co,
        )
        attempt = start_attempt(self.active_exam, self.student)
        short_q = self.active_exam.questions.first()
        save_answer(attempt, short_q.id, text_answer="My written answer")
        finalize_attempt(attempt)

        # Other teacher cannot inspect or grade this attempt.
        self.client.force_login(other_teacher)
        self.assertEqual(self.client.get(reverse("exam_stats", args=[self.active_exam.id])).status_code, 403)
        self.assertEqual(self.client.get(reverse("teacher_attempt_detail", args=[attempt.id])).status_code, 403)
        self.assertEqual(self.client.get(reverse("teacher_review_detail", args=[attempt.id])).status_code, 403)

        # Owner teacher can inspect attempt detail even when zero snapshots exist.
        self.client.force_login(self.teacher)
        detail_resp = self.client.get(reverse("teacher_attempt_detail", args=[attempt.id]))
        self.assertEqual(detail_resp.status_code, 200)
        self.assertContains(detail_resp, "No webcam snapshots captured for this attempt.")

        # Owner teacher: marks above max (3 > 2) are rejected.
        self.client.force_login(self.teacher)
        review_url = reverse("teacher_review_detail", args=[attempt.id])
        self.client.post(review_url, {f"marks_{short_q.id}": "3", f"comment_{short_q.id}": "Too high"})
        attempt.refresh_from_db()
        self.assertEqual(attempt.score, 0)

        # Owner teacher saves valid marks (2 <= 2) -> score becomes 2 and Provisional clears.
        self.client.post(review_url, {f"marks_{short_q.id}": "2", f"comment_{short_q.id}": "Well explained"})
        attempt.refresh_from_db()
        self.assertEqual(attempt.score, 2)
        ans = Answer.objects.get(attempt=attempt, question=short_q)
        self.assertEqual(ans.teacher_comment, "Well explained")

        self.client.force_login(self.student)
        result_resp = self.client.get(reverse("attempt_result", args=[attempt.id]))
        self.assertFalse(result_resp.context["is_provisional"])

    def test_stats_and_records_query_counts_stay_constant_as_attempts_grow(self):
        """Adding 25 finished attempts does not increase SQL query count on stats or student records."""
        # Seed 1 baseline finished attempt so pagination renders rows in both measurements.
        baseline_attempt = start_attempt(self.active_exam, self.student)
        finalize_attempt(baseline_attempt)

        self.client.force_login(self.teacher)
        with CaptureQueriesContext(connection) as stats_before:
            self.client.get(reverse("exam_stats", args=[self.active_exam.id]))
        with CaptureQueriesContext(connection) as records_before:
            self.client.get(reverse("exam_students", args=[self.active_exam.id]))

        extra_students = User.objects.bulk_create(
            [
                User(
                    email=f"statstu{i}@test.local",
                    full_name=f"Stat Stu {i}",
                    role=User.Role.STUDENT,
                    is_approved=True,
                    branch=self.co,
                    password="!",
                )
                for i in range(25)
            ]
        )
        Attempt.objects.bulk_create(
            [
                Attempt(
                    exam=self.active_exam,
                    student=stu,
                    status=Attempt.Status.SUBMITTED,
                    score=2,
                    question_order=[],
                )
                for stu in extra_students
            ]
        )

        with CaptureQueriesContext(connection) as stats_after:
            self.client.get(reverse("exam_stats", args=[self.active_exam.id]))
        with CaptureQueriesContext(connection) as records_after:
            self.client.get(reverse("exam_students", args=[self.active_exam.id]))

        self.assertEqual(len(stats_before), len(stats_after))
        self.assertEqual(len(records_before), len(records_after))

    def test_multiple_admins_can_view_answers_but_cannot_change_marks(self):
        """Admins share global read-only access to answers/grades and are blocked from grading."""
        second_admin = User.objects.create_superuser(
            email="admin2@test.local",
            password="Password123!",
            full_name="Second Admin",
        )
        attempt = start_attempt(self.active_exam, self.student)
        short_q = self.active_exam.questions.first()
        save_answer(attempt, short_q.id, text_answer="Student written explanation")
        finalize_attempt(attempt)

        # Service layer explicitly forbids an admin from modifying marks.
        with self.assertRaises(PermissionDenied):
            grade_written_answers(
                attempt,
                [{"question_id": short_q.id, "marks_awarded": 2, "teacher_comment": "Admin edit"}],
                actor=self.admin,
            )

        # Both admins can view the attempt detail (even with zero snapshots) and answers.
        for adm in (self.admin, second_admin):
            self.client.force_login(adm)
            list_resp = self.client.get(reverse("admin_attempts_list"))
            self.assertEqual(list_resp.status_code, 200)

            detail_url = reverse("admin_attempt_detail", args=[attempt.id])
            detail_resp = self.client.get(detail_url)
            self.assertEqual(detail_resp.status_code, 200)
            self.assertContains(detail_resp, "Student written explanation")
            self.assertContains(detail_resp, "No webcam snapshots captured for this attempt.")
            self.assertNotContains(detail_resp, "Grade Written Answers")

            # POSTing to admin detail or teacher review view is blocked with 403 Forbidden.
            self.assertEqual(self.client.post(detail_url, {}).status_code, 403)
            self.assertEqual(
                self.client.post(
                    reverse("teacher_review_detail", args=[attempt.id]),
                    {f"marks_{short_q.id}": "2"},
                ).status_code,
                403,
            )

        # Confirm score remained 0 and written answer stayed ungraded.
        attempt.refresh_from_db()
        self.assertEqual(attempt.score, 0)
        self.assertIsNone(Answer.objects.get(attempt=attempt, question=short_q).marks_awarded)
