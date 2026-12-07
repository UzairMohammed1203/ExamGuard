"""
Management command: python manage.py seed_demo_data
Creates initial academic branches, demo accounts for all three roles,
and one published active sample exam with MCQ, short-answer, and code questions.
"""

# Standard library import for setting a convenient active window around current time.
from datetime import timedelta

# Django imports for writing a custom management command and transaction safety.
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

# App model and service imports.
from accounts.models import Branch, User
from exams.models import Exam, Option, Question


class Command(BaseCommand):
    """Seed realistic demo data so ExamGuard can be explored immediately after setup."""

    help = "Create branches (CO, ME, EE, CE), demo users, and a sample active exam."

    @transaction.atomic
    def handle(self, *args, **options):
        """Idempotently populate branches, users, and one sample exam."""
        # Create the four standard engineering branches defined in FR-A8.
        branch_specs = [
            ("CO", "Computer Engineering"),
            ("ME", "Mechanical Engineering"),
            ("EE", "Electrical Engineering"),
            ("CE", "Civil Engineering"),
        ]
        branches = {}
        for code, name in branch_specs:
            branch, _ = Branch.objects.get_or_create(code=code, defaults={"name": name})
            branches[code] = branch

        co_branch = branches["CO"]

        # Create one approved admin account (password: Admin@123).
        admin_user, created = User.objects.get_or_create(
            email="admin@examguard.local",
            defaults={
                "full_name": "System Admin",
                "role": User.Role.ADMIN,
                "is_approved": True,
                "is_staff": True,
                "is_superuser": True,
            },
        )
        if created:
            admin_user.set_password("Admin@123")
            admin_user.save()

        # Create one approved teacher in Computer Engineering (password: Teacher@123).
        teacher_user, created = User.objects.get_or_create(
            email="teacher@examguard.local",
            defaults={
                "full_name": "Prof. Asha Sharma",
                "role": User.Role.TEACHER,
                "is_approved": True,
                "branch": co_branch,
            },
        )
        if created:
            teacher_user.set_password("Teacher@123")
            teacher_user.save()

        # Create two approved students in Computer Engineering (password: Student@123).
        student_specs = [
            ("student1@examguard.local", "Rohan Verma", "CO2026001", 6),
            ("student2@examguard.local", "Meera Nair", "CO2026002", 6),
        ]
        for email, full_name, enrollment_no, semester in student_specs:
            student_user, created = User.objects.get_or_create(
                email=email,
                defaults={
                    "full_name": full_name,
                    "role": User.Role.STUDENT,
                    "is_approved": True,
                    "branch": co_branch,
                    "enrollment_no": enrollment_no,
                    "semester": semester,
                },
            )
            if created:
                student_user.set_password("Student@123")
                student_user.save()

        # Create one published sample exam active right now so students can test immediately.
        now = timezone.now()
        exam, exam_created = Exam.objects.get_or_create(
            title="Python & Django Fundamentals Quiz",
            created_by=teacher_user,
            defaults={
                "description": "Sample active exam covering MCQ, short answer, and code questions.",
                "branch": co_branch,
                "start_time": now - timedelta(hours=1),
                "end_time": now + timedelta(days=2),
                "duration_minutes": 30,
                "passing_marks": 5,
                "is_published": True,
                "is_cancelled": False,
                "require_camera": False,
                "require_fullscreen": False,
            },
        )

        # Populate sample questions only when the sample exam is created for the first time.
        if exam_created:
            # Question 1: 4-option MCQ worth 2 marks.
            q1 = Question.objects.create(
                exam=exam,
                question_type=Question.Type.MCQ,
                text="Which Django setting specifies a custom user model?",
                marks=2,
                order=1,
            )
            Option.objects.bulk_create(
                [
                    Option(question=q1, text="AUTH_USER_MODEL", is_correct=True),
                    Option(question=q1, text="CUSTOM_USER_CLASS", is_correct=False),
                    Option(question=q1, text="USER_AUTH_TABLE", is_correct=False),
                    Option(question=q1, text="DJANGO_USER_MODEL", is_correct=False),
                ]
            )

            # Question 2: 4-option MCQ worth 2 marks.
            q2 = Question.objects.create(
                exam=exam,
                question_type=Question.Type.MCQ,
                text="Which HTTP method is used for state-changing autosave requests in ExamGuard?",
                marks=2,
                order=2,
            )
            Option.objects.bulk_create(
                [
                    Option(question=q2, text="GET", is_correct=False),
                    Option(question=q2, text="POST", is_correct=True),
                    Option(question=q2, text="HEAD", is_correct=False),
                    Option(question=q2, text="OPTIONS", is_correct=False),
                ]
            )

            # Question 3: Short-answer question worth 3 marks (graded by teacher in Phase 2).
            Question.objects.create(
                exam=exam,
                question_type=Question.Type.SHORT,
                text="Explain in 2-3 sentences why business logic belongs in services.py instead of views.py.",
                marks=3,
                order=3,
            )

            # Question 4: Code question worth 3 marks with sample input and expected output.
            Question.objects.create(
                exam=exam,
                question_type=Question.Type.CODE,
                text="Write a Python function sum_even(nums) that returns the sum of even integers in nums.",
                marks=3,
                order=4,
                sample_input="[1, 2, 3, 4]",
                expected_output="6",
            )

        self.stdout.write(self.style.SUCCESS("Demo branches, users, and sample exam seeded successfully."))
