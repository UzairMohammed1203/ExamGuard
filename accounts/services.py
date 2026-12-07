"""
Business rules for the accounts app: registration, approval/rejection,
profile updates, and role-based dashboard routing.
"""

# Django imports for validation errors and atomic persistence.
from django.core.exceptions import ValidationError
from django.db import transaction

# Local model imports from accounts.
from .models import Branch, User


def get_dashboard_url_for_user(user: User) -> str:
    """Return the home route for an authenticated user based on approval and role."""
    # Unapproved users always land on /pending/ regardless of chosen role.
    if not user.is_approved:
        return "/pending/"
    # Map each approved role to its dedicated portal URL.
    role_routes = {
        User.Role.ADMIN: "/manage/",
        User.Role.TEACHER: "/teacher/",
        User.Role.STUDENT: "/student/",
    }
    return role_routes.get(user.role, "/login/")


def register_user(
    *,
    email: str,
    full_name: str,
    password: str,
    role: str,
    branch: Branch,
    enrollment_no: str = "",
    semester: int | None = None,
) -> User:
    """Register a new teacher or student with is_approved=False awaiting admin approval."""
    # Never allow self-registration as an admin; only teacher or student may register publicly.
    if role not in (User.Role.TEACHER, User.Role.STUDENT):
        raise ValidationError("Registration is allowed only for Teacher or Student roles.")

    # Require a branch for both teachers and students.
    if branch is None:
        raise ValidationError("Please select your branch.")

    # Require student-specific details when registering as a student.
    if role == User.Role.STUDENT and (not enrollment_no.strip() or semester is None):
        raise ValidationError("Students must provide both enrollment number and semester.")

    # Create the User record with is_approved=False so login is blocked until approved.
    return User.objects.create_user(
        email=email,
        password=password,
        full_name=full_name.strip(),
        role=role,
        is_approved=False,
        branch=branch,
        enrollment_no=enrollment_no.strip() if role == User.Role.STUDENT else "",
        semester=semester if role == User.Role.STUDENT else None,
    )


@transaction.atomic
def approve_user(user: User) -> User:
    """Mark a pending user account as approved so they can log in to their dashboard."""
    # Set approval flag and persist only the changed column.
    user.is_approved = True
    user.save(update_fields=["is_approved"])
    return user


@transaction.atomic
def reject_user(user: User) -> None:
    """Reject a pending user request by permanently deleting the unapproved account."""
    # Guard against accidentally deleting an already approved or admin account here.
    if user.is_approved or user.role == User.Role.ADMIN:
        raise ValidationError("Only pending non-admin accounts can be rejected.")
    user.delete()


def update_profile(user: User, *, full_name: str, semester: int | None = None) -> User:
    """Update editable profile fields (name, and semester for students only)."""
    # Strip whitespace and require a non-empty full name.
    cleaned_name = full_name.strip()
    if not cleaned_name:
        raise ValidationError("Full name cannot be empty.")

    user.full_name = cleaned_name
    changed_fields = ["full_name"]

    # Allow students to update their semester while leaving email and role read-only.
    if user.role == User.Role.STUDENT and semester is not None:
        user.semester = semester
        changed_fields.append("semester")

    user.save(update_fields=changed_fields)
    return user
