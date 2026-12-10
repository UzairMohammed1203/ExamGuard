"""
Unit and integration tests for the attempts app:
branch/window access, one-attempt constraint, server-side deadline & grace period,
reload timer preservation, autosave, MCQ auto-grading, idempotent finalization,
and the empty AI proctoring hook.
"""

# Standard library imports for JSON payloads, temporary media dirs, and mocking.
from datetime import timedelta
import io
import json
import tempfile
from unittest.mock import patch

# Third-party Pillow import for creating real in-memory JPEG test images.
from PIL import Image

# Django imports for tests, validation errors, timezone, uploaded files, and URL helpers.
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

# App models, services, and AI hook under test.
from accounts.models import Branch, User
from attempts.models import Answer, Attempt, Snapshot, Violation
from attempts.proctoring import analyze_snapshot
from attempts.services import (
    finalize_attempt,
    finalize_if_expired,
    get_ordered_questions_for_attempt,
    get_remaining_seconds,
    save_answer,
    start_attempt,
)
from exams.models import Exam, Question
from exams.services import add_question_to_exam, create_exam, publish_exam


class AttemptLoopTests(TestCase):
    """Verify the full Phase 1 student exam-taking loop and server-authoritative rules."""

    def setUp(self):
        """Create two branches, teacher, two students in CO, one student in ME, and an active exam."""
        self.co_branch = Branch.objects.create(code="CO", name="Computer Engineering")
        self.me_branch = Branch.objects.create(code="ME", name="Mechanical Engineering")
        self.teacher = User.objects.create_user(
            email="teacher@test.local",
            password="Password123!",
            full_name="Teacher",
            role=User.Role.TEACHER,
            is_approved=True,
            branch=self.co_branch,
        )
        self.student1 = User.objects.create_user(
            email="s1@test.local",
            password="Password123!",
            full_name="Student One",
            role=User.Role.STUDENT,
            is_approved=True,
            branch=self.co_branch,
            enrollment_no="CO1",
            semester=5,
        )
        self.student2 = User.objects.create_user(
            email="s2@test.local",
            password="Password123!",
            full_name="Student Two",
            role=User.Role.STUDENT,
            is_approved=True,
            branch=self.co_branch,
            enrollment_no="CO2",
            semester=5,
        )
        self.me_student = User.objects.create_user(
            email="me@test.local",
            password="Password123!",
            full_name="ME Student",
            role=User.Role.STUDENT,
            is_approved=True,
            branch=self.me_branch,
            enrollment_no="ME1",
            semester=5,
        )

        now = timezone.now()
        self.exam = create_exam(
            self.teacher,
            {
                "title": "CO Python Exam",
                "description": "Rules test",
                "branch": self.co_branch,
                "start_time": now - timedelta(minutes=15),
                "end_time": now + timedelta(minutes=45),
                "duration_minutes": 30,
                "passing_marks": 2,
                "shuffle_questions": True,
                "shuffle_options": True,
            },
        )
        self.q_mcq = add_question_to_exam(
            self.exam,
            question_type=Question.Type.MCQ,
            text="What is len('abc')?",
            marks=2,
            order=1,
            option_texts=["2", "3", "4", "1"],
            correct_index=1,
        )
        self.q_short = add_question_to_exam(
            self.exam,
            question_type=Question.Type.SHORT,
            text="Explain ACID.",
            marks=4,
            order=2,
        )
        publish_exam(self.exam)

    def test_branch_isolation_and_second_attempt_blocked(self):
        """Other-branch student gets 403; CO student cannot start a second attempt."""
        self.client.force_login(self.me_student)
        self.assertEqual(
            self.client.get(reverse("exam_instructions", args=[self.exam.id])).status_code,
            403,
        )

        attempt = start_attempt(self.exam, self.student1)
        self.assertIsNotNone(attempt.id)

        with self.assertRaises(ValidationError):
            start_attempt(self.exam, self.student1)

    def test_reload_preserves_timer_and_seeded_option_order(self):
        """Reloading /take/ keeps the original started_at deadline and deterministic option order."""
        attempt = start_attempt(self.exam, self.student1)
        first_seconds = get_remaining_seconds(attempt)
        first_order = [opt.id for opt in get_ordered_questions_for_attempt(attempt)[0]["options"]]

        # Simulate reloading the exam screen 10 seconds later.
        Attempt.objects.filter(pk=attempt.pk).update(
            started_at=attempt.started_at - timedelta(seconds=10)
        )
        attempt.refresh_from_db()
        second_seconds = get_remaining_seconds(attempt)
        second_order = [opt.id for opt in get_ordered_questions_for_attempt(attempt)[0]["options"]]

        self.assertLessEqual(second_seconds, first_seconds - 9)
        self.assertEqual(first_order, second_order)

    def test_autosave_grace_period_and_deadline_rejection(self):
        """Autosave succeeds within 5s grace period and rejects after deadline + 5s."""
        attempt = start_attempt(self.exam, self.student1)
        correct_opt = self.q_mcq.options.get(is_correct=True)

        # Shift started_at so deadline was 2 seconds ago (still inside 5-second grace period).
        Attempt.objects.filter(pk=attempt.pk).update(
            started_at=timezone.now() - timedelta(minutes=30, seconds=2)
        )
        attempt.refresh_from_db()
        ok, reason = save_answer(attempt, self.q_mcq.id, selected_option_id=correct_opt.id)
        self.assertTrue(ok)
        self.assertIsNone(reason)

        # Shift started_at so deadline was 10 seconds ago (past 5-second grace period).
        Attempt.objects.filter(pk=attempt.pk).update(
            started_at=timezone.now() - timedelta(minutes=30, seconds=10)
        )
        attempt.refresh_from_db()

        self.client.force_login(self.student1)
        response = self.client.post(
            reverse("attempt_autosave", args=[attempt.id]),
            data=json.dumps({"question_id": self.q_short.id, "text_answer": "Late answer"}),
            content_type="application/json",
        )
        payload = response.json()
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["reason"], "deadline")

        # Late rejection also lazily finalizes the expired attempt.
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, Attempt.Status.AUTO_SUBMITTED)

    def test_finalize_is_idempotent_grades_mcq_and_marks_result_provisional(self):
        """Finalization auto-grades MCQ, leaves short answer NULL (Provisional), and ignores repeat calls."""
        attempt = start_attempt(self.exam, self.student1)
        correct_opt = self.q_mcq.options.get(is_correct=True)
        save_answer(attempt, self.q_mcq.id, selected_option_id=correct_opt.id)
        save_answer(attempt, self.q_short.id, text_answer="Atomicity, Consistency, Isolation, Durability")

        first = finalize_attempt(attempt, status=Attempt.Status.SUBMITTED)
        self.assertEqual(first.status, Attempt.Status.SUBMITTED)
        self.assertEqual(first.score, 2)

        mcq_answer = Answer.objects.get(attempt=attempt, question=self.q_mcq)
        short_answer = Answer.objects.get(attempt=attempt, question=self.q_short)
        self.assertEqual(mcq_answer.marks_awarded, 2)
        self.assertIsNone(short_answer.marks_awarded)

        # Second call with a different status must not alter score or status.
        second = finalize_attempt(attempt, status=Attempt.Status.AUTO_SUBMITTED)
        self.assertEqual(second.status, Attempt.Status.SUBMITTED)
        self.assertEqual(second.score, 2)

        # Result page shows Provisional badge because short_answer is ungraded.
        self.client.force_login(self.student1)
        result_resp = self.client.get(reverse("attempt_result", args=[attempt.id]))
        self.assertEqual(result_resp.status_code, 200)
        self.assertContains(result_resp, "Provisional")

    def test_other_student_cannot_access_attempt_endpoints(self):
        """Student 2 receives 403 Forbidden when calling Student 1's attempt URLs."""
        attempt = start_attempt(self.exam, self.student1)
        self.client.force_login(self.student2)
        self.assertEqual(
            self.client.post(
                reverse("attempt_autosave", args=[attempt.id]),
                data=json.dumps({"question_id": self.q_mcq.id}),
                content_type="application/json",
            ).status_code,
            403,
        )
        self.assertEqual(self.client.post(reverse("attempt_submit", args=[attempt.id])).status_code, 403)
        self.assertEqual(self.client.get(reverse("attempt_result", args=[attempt.id])).status_code, 403)

    def test_ai_extension_hook_and_lazy_expiration(self):
        """analyze_snapshot is callable as a no-op and finalize_if_expired closes overdue attempts."""
        self.assertIsNone(analyze_snapshot(None))
        attempt = start_attempt(self.exam, self.student1)
        Attempt.objects.filter(pk=attempt.pk).update(
            started_at=timezone.now() - timedelta(minutes=35)
        )
        attempt.refresh_from_db()
        finalized = finalize_if_expired(attempt)
        self.assertEqual(finalized.status, Attempt.Status.AUTO_SUBMITTED)

    def test_violation_debounce_warnings_and_termination_at_max(self):
        """Violations warn below max_violations, debounce within 2s, and auto-submit at limit."""
        attempt = start_attempt(self.exam, self.student1)
        correct_opt = self.q_mcq.options.get(is_correct=True)
        save_answer(attempt, self.q_mcq.id, selected_option_id=correct_opt.id)

        self.client.force_login(self.student1)
        url = reverse("attempt_violation", args=[attempt.id])

        # Violation 1 (tab_switch) -> warn with 2 remaining.
        r1 = self.client.post(url, data=json.dumps({"type": "tab_switch"}), content_type="application/json").json()
        self.assertTrue(r1["warn"])
        self.assertEqual(r1["remaining"], 2)

        # Duplicate tab_switch within 2 seconds -> debounced/ignored.
        r_dup = self.client.post(url, data=json.dumps({"type": "tab_switch"}), content_type="application/json").json()
        self.assertTrue(r_dup.get("ignored"))
        self.assertEqual(Violation.objects.filter(attempt=attempt).count(), 1)

        # Violation 2 (fullscreen_exit) -> warn with 1 remaining.
        r2 = self.client.post(url, data=json.dumps({"type": "fullscreen_exit"}), content_type="application/json").json()
        self.assertTrue(r2["warn"])
        self.assertEqual(r2["remaining"], 1)

        # Violation 3 (copy_paste) hits default max_violations=3 -> auto-submit & redirect.
        r3 = self.client.post(url, data=json.dumps({"type": "copy_paste"}), content_type="application/json").json()
        self.assertTrue(r3["terminate"])
        self.assertEqual(r3["redirect"], reverse("attempt_result", args=[attempt.id]))

        attempt.refresh_from_db()
        self.assertEqual(attempt.status, Attempt.Status.AUTO_SUBMITTED)
        self.assertEqual(attempt.score, 2)

        # Further violations on finished attempts are ignored.
        r4 = self.client.post(url, data=json.dumps({"type": "camera_off"}), content_type="application/json").json()
        self.assertTrue(r4.get("ignored"))

    def test_snapshot_modes_cap_validation_and_hook(self):
        """Snapshot endpoint enforces off/on_violation/periodic modes, per-attempt cap, size, and Pillow."""
        attempt = start_attempt(self.exam, self.student1)
        self.client.force_login(self.student1)
        url = reverse("attempt_snapshot", args=[attempt.id])

        # Build a valid small JPEG image in memory.
        buf = io.BytesIO()
        Image.new("RGB", (64, 48), color=(120, 150, 200)).save(buf, format="JPEG")

        def make_jpeg(name: str):
            return SimpleUploadedFile(name, buf.getvalue(), content_type="image/jpeg")

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                # Mode 'off' refuses snapshots even when require_camera is True.
                Exam.objects.filter(pk=self.exam.id).update(
                    require_camera=True,
                    snapshot_mode=Exam.SnapshotMode.OFF,
                )
                off_resp = self.client.post(url, {"image": make_jpeg("off.jpg")})
                self.assertEqual(off_resp.status_code, 400)
                self.assertEqual(off_resp.json()["reason"], "snapshots_off")

                # Mode 'on_violation' accepts snapshots immediately up to max_snapshots_per_attempt=2.
                Exam.objects.filter(pk=self.exam.id).update(
                    snapshot_mode=Exam.SnapshotMode.ON_VIOLATION,
                    max_snapshots_per_attempt=2,
                )
                with patch("attempts.services.analyze_snapshot") as mock_hook:
                    ok1 = self.client.post(url, {"image": make_jpeg("v1.jpg")})
                    self.assertEqual(ok1.status_code, 200)
                    mock_hook.assert_called_once()

                # Invalid and oversized images are rejected before counting against the cap.
                bad_file = SimpleUploadedFile("fake.jpg", b"not-an-image", content_type="image/jpeg")
                self.assertEqual(self.client.post(url, {"image": bad_file}).status_code, 400)
                oversized = SimpleUploadedFile("big.jpg", b"x" * (301 * 1024), content_type="image/jpeg")
                self.assertEqual(self.client.post(url, {"image": oversized}).status_code, 400)

                # Mode 'periodic' accepts the 2nd snapshot and rejects the 3rd at cap=2.
                Exam.objects.filter(pk=self.exam.id).update(
                    snapshot_mode=Exam.SnapshotMode.PERIODIC,
                    snapshot_interval_seconds=180,
                )
                ok2 = self.client.post(url, {"image": make_jpeg("p2.jpg")})
                self.assertEqual(ok2.status_code, 200)

                over_cap = self.client.post(url, {"image": make_jpeg("p3.jpg")})
                self.assertEqual(over_cap.status_code, 429)
                self.assertEqual(over_cap.json()["reason"], "snapshot_limit_reached")
                self.assertEqual(Snapshot.objects.filter(attempt=attempt).count(), 2)

    def test_correct_answer_visibility_and_result_markers(self):
        """Result page always shows percentage & markers, and reveals correct text only if enabled + COMPLETED."""
        attempt = start_attempt(self.exam, self.student1)
        wrong_opt = self.q_mcq.options.filter(is_correct=False).first()
        correct_opt = self.q_mcq.options.get(is_correct=True)
        save_answer(attempt, self.q_mcq.id, selected_option_id=wrong_opt.id)
        finalize_attempt(attempt)

        self.client.force_login(self.student1)
        result_url = reverse("attempt_result", args=[attempt.id])

        # Active exam + show_correct_answers=False: percentage & Wrong marker shown, correct text hidden.
        r_hidden = self.client.get(result_url)
        self.assertContains(r_hidden, "0.0%")
        self.assertContains(r_hidden, "Wrong")
        self.assertNotContains(r_hidden, "Correct answer:")

        # Active exam + show_correct_answers=True: still hidden until COMPLETED.
        Exam.objects.filter(pk=self.exam.id).update(show_correct_answers=True)
        r_active = self.client.get(result_url)
        self.assertNotContains(r_active, "Correct answer:")

        # Completed exam + show_correct_answers=False: still hidden.
        Exam.objects.filter(pk=self.exam.id).update(
            show_correct_answers=False,
            end_time=timezone.now() - timedelta(minutes=1),
        )
        r_comp_off = self.client.get(result_url)
        self.assertNotContains(r_comp_off, "Correct answer:")

        # Completed exam + show_correct_answers=True: reveals the correct answer text.
        Exam.objects.filter(pk=self.exam.id).update(show_correct_answers=True)
        r_comp_on = self.client.get(result_url)
        self.assertContains(r_comp_on, "Correct answer:")
        self.assertContains(r_comp_on, correct_opt.text)

    def test_instructions_snapshot_notice_and_fullscreen_blocking_overlay(self):
        """Instructions show snapshot mode; take page includes blocking overlay only when require_fullscreen is on."""
        self.client.force_login(self.student1)
        inst_url = reverse("exam_instructions", args=[self.exam.id])

        Exam.objects.filter(pk=self.exam.id).update(snapshot_mode=Exam.SnapshotMode.OFF)
        self.assertContains(self.client.get(inst_url), "Not taken during this exam.")

        Exam.objects.filter(pk=self.exam.id).update(snapshot_mode=Exam.SnapshotMode.ON_VIOLATION)
        self.assertContains(self.client.get(inst_url), "Taken at exam start and whenever a violation is recorded")

        Exam.objects.filter(pk=self.exam.id).update(
            snapshot_mode=Exam.SnapshotMode.PERIODIC,
            snapshot_interval_seconds=180,
            require_fullscreen=True,
            block_copy_paste=False,
        )
        self.assertContains(self.client.get(inst_url), "Taken periodically every 180 seconds")

        start_attempt(self.exam, self.student1)
        take_resp = self.client.get(reverse("exam_take", args=[self.exam.id]))
        self.assertContains(take_resp, 'id="fullscreen-blocking-overlay"')
        self.assertContains(take_resp, 'data-require-fullscreen="true"')
        self.assertContains(take_resp, 'data-block-copy-paste="false"')

        # Turning require_fullscreen off removes the blocking overlay.
        Exam.objects.filter(pk=self.exam.id).update(require_fullscreen=False)
        take_no_fs = self.client.get(reverse("exam_take", args=[self.exam.id]))
        self.assertNotContains(take_no_fs, 'id="fullscreen-blocking-overlay"')

    def test_class_comparison_shown_only_after_exam_completed(self):
        """Result page hides class average while ACTIVE and displays it once COMPLETED."""
        a1 = start_attempt(self.exam, self.student1)
        correct_opt = self.q_mcq.options.get(is_correct=True)
        save_answer(a1, self.q_mcq.id, selected_option_id=correct_opt.id)
        finalize_attempt(a1)

        a2 = start_attempt(self.exam, self.student2)
        finalize_attempt(a2)

        self.client.force_login(self.student1)
        active_resp = self.client.get(reverse("attempt_result", args=[a1.id]))
        self.assertIsNone(active_resp.context["class_comparison"])

        # Move exam end_time into the past so exam.status becomes COMPLETED.
        Exam.objects.filter(pk=self.exam.id).update(end_time=timezone.now() - timedelta(minutes=1))
        completed_resp = self.client.get(reverse("attempt_result", args=[a1.id]))
        comparison = completed_resp.context["class_comparison"]
        self.assertIsNotNone(comparison)
        self.assertEqual(comparison["class_average"], 1.0)
        self.assertEqual(comparison["class_highest"], 2)
