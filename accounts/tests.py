"""
Unit and integration tests for the accounts app:
approval gate, registration validation, role-based redirects, role isolation,
profile editing, superuser defaults, and seed_demo_data command.
"""

# Django imports for test cases, management command execution, and URL reversal.
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

# Local models and services under test.
from accounts.models import Branch, User
from accounts.services import approve_user, register_user, reject_user


class AccountsWorkflowTests(TestCase):
    """Verify registration, approval gate, role redirects, and profile rules."""

    def setUp(self):
        """Create a branch and an approved admin for approval tests."""
        self.branch = Branch.objects.create(code="CO", name="Computer Engineering")
        self.admin = User.objects.create_superuser(
            email="admin@test.local",
            password="Password123!",
            full_name="Admin User",
        )

    def test_superuser_gets_admin_role_and_is_approved(self):
        """Superusers created with create_superuser must have role='admin' and is_approved=True."""
        self.assertEqual(self.admin.role, User.Role.ADMIN)
        self.assertTrue(self.admin.is_approved)

    def test_register_defaults_to_unapproved_and_blocks_admin_role(self):
        """Self-registered accounts start with is_approved=False and cannot choose admin."""
        student = register_user(
            email="stu@test.local",
            full_name="Student One",
            password="Password123!",
            role=User.Role.STUDENT,
            branch=self.branch,
            enrollment_no="CO101",
            semester=4,
        )
        self.assertFalse(student.is_approved)

        with self.assertRaises(ValidationError):
            register_user(
                email="bad@test.local",
                full_name="Fake Admin",
                password="Password123!",
                role=User.Role.ADMIN,
                branch=self.branch,
            )

    def test_unapproved_user_login_redirects_to_pending_and_blocks_dashboards(self):
        """Unapproved users can authenticate into /pending/ but are blocked from role dashboards."""
        student = register_user(
            email="pending@test.local",
            full_name="Pending Student",
            password="Password123!",
            role=User.Role.STUDENT,
            branch=self.branch,
            enrollment_no="CO102",
            semester=3,
        )
        # Login form succeeds and routes unapproved user to /pending/.
        response = self.client.post(
            reverse("login"),
            {"email": "pending@test.local", "password": "Password123!"},
        )
        self.assertRedirects(response, reverse("pending"))

        # Trying to visit /student/ while unapproved sends them back to /pending/.
        dash_resp = self.client.get(reverse("student_dashboard"))
        self.assertRedirects(dash_resp, reverse("pending"))

        # Admin approval unlocks the student dashboard.
        approve_user(student)
        dash_after = self.client.get(reverse("student_dashboard"))
        self.assertEqual(dash_after.status_code, 200)

    def test_reject_user_deletes_pending_account(self):
        """Rejecting an unapproved user permanently deletes their User row."""
        pending_teacher = register_user(
            email="teach@test.local",
            full_name="Pending Teacher",
            password="Password123!",
            role=User.Role.TEACHER,
            branch=self.branch,
        )
        self.client.force_login(self.admin)
        response = self.client.post(reverse("admin_reject_user", args=[pending_teacher.id]))
        self.assertRedirects(response, reverse("admin_approvals"))
        self.assertFalse(User.objects.filter(email="teach@test.local").exists())

    def test_role_isolation_blocks_other_role_urls(self):
        """Each role receives 403 Forbidden when opening another role's URLs."""
        student = User.objects.create_user(
            email="s@test.local",
            password="Password123!",
            full_name="Student",
            role=User.Role.STUDENT,
            is_approved=True,
            branch=self.branch,
        )
        teacher = User.objects.create_user(
            email="t@test.local",
            password="Password123!",
            full_name="Teacher",
            role=User.Role.TEACHER,
            is_approved=True,
            branch=self.branch,
        )

        self.client.force_login(student)
        self.assertEqual(self.client.get(reverse("teacher_dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin_dashboard")).status_code, 403)

        self.client.force_login(teacher)
        self.assertEqual(self.client.get(reverse("student_dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin_dashboard")).status_code, 403)

        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("student_dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("teacher_dashboard")).status_code, 403)

    def test_profile_updates_name_and_semester_only(self):
        """Profile POST updates full_name and semester while keeping email/role intact."""
        student = User.objects.create_user(
            email="profile@test.local",
            password="Password123!",
            full_name="Old Name",
            role=User.Role.STUDENT,
            is_approved=True,
            branch=self.branch,
            enrollment_no="CO200",
            semester=2,
        )
        self.client.force_login(student)
        self.client.post(
            reverse("profile"),
            {"full_name": "New Name", "semester": 5, "email": "hack@evil.com", "role": "admin"},
        )
        student.refresh_from_db()
        self.assertEqual(student.full_name, "New Name")
        self.assertEqual(student.semester, 5)
        self.assertEqual(student.email, "profile@test.local")
        self.assertEqual(student.role, User.Role.STUDENT)

    def test_seed_demo_data_is_idempotent(self):
        """Running seed_demo_data twice succeeds without duplicating branches or users."""
        call_command("seed_demo_data")
        call_command("seed_demo_data")
        self.assertEqual(Branch.objects.count(), 4)
        self.assertTrue(User.objects.filter(email="teacher@examguard.local", is_approved=True).exists())
        self.assertTrue(User.objects.filter(email="student1@examguard.local", is_approved=True).exists())
