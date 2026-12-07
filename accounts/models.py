"""
Data models for the accounts app: Branch and custom User.
Users authenticate with email instead of username and stay inactive for app login
until an admin sets is_approved=True.
"""

# Django imports for custom user authentication and model definitions.
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models


class Branch(models.Model):
    """Academic department or branch (e.g., Computer Engineering) used to scope exams."""

    # Human-readable branch name shown in dropdowns and dashboards.
    name = models.CharField(max_length=120)
    # Short unique branch code such as CO, ME, EE, or CE.
    code = models.CharField(max_length=20, unique=True)

    class Meta:
        # Sort branches alphabetically by code across all forms and lists.
        ordering = ["code"]
        # Use proper plural spelling in Django Admin.
        verbose_name_plural = "branches"

    def __str__(self) -> str:
        """Return a compact 'CODE - Name' label for dropdowns and admin screens."""
        return f"{self.code} - {self.name}"


class UserManager(BaseUserManager):
    """Custom manager for email-based User creation without a username field."""

    def create_user(self, email: str, password: str | None = None, **extra_fields):
        """Create and save a regular User using normalized email and hashed password."""
        # Reject empty email values early because email is the login identifier.
        if not email:
            raise ValueError("Users must have an email address.")
        # Normalize domain casing so duplicate accounts differing only in case cannot bypass checks.
        normalized_email = self.normalize_email(email)
        # Instantiate the User model with any extra profile fields provided.
        user = self.model(email=normalized_email, **extra_fields)
        # Hash the raw password securely using Django's configured password hashers.
        user.set_password(password)
        # Persist the new user record in the database.
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str | None = None, **extra_fields):
        """Create an approved admin superuser for manage.py createsuperuser."""
        # Force required admin flags so superusers can always access both /admin/ and /manage/.
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("role", User.Role.ADMIN)
        extra_fields.setdefault("is_approved", True)

        # Validate that superuser permissions were not overridden to False.
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")

        # Delegate creation to create_user with the enforced admin defaults.
        return self.create_user(email=email, password=password, **extra_fields)


class User(AbstractUser):
    """Custom user model using email as USERNAME_FIELD and storing role/branch/approval."""

    class Role(models.TextChoices):
        """Allowed application roles enforced by role_required and dashboards."""

        ADMIN = "admin", "Admin"
        TEACHER = "teacher", "Teacher"
        STUDENT = "student", "Student"

    # Remove AbstractUser's username column so email is the sole login identifier.
    username = None
    # Unique email address used for authentication.
    email = models.EmailField(unique=True)
    # Full display name shown in top bar, approvals table, and student records.
    full_name = models.CharField(max_length=150)

    # Role column indexed because dashboards and admin filters query by role frequently.
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.STUDENT,
        db_index=True,
    )
    # Approval gate: newly registered teachers and students wait at /pending/ until approved.
    is_approved = models.BooleanField(default=False)

    # Branch link (required for students/teachers, null for admins); PROTECT blocks deleting used branches.
    branch = models.ForeignKey(
        Branch,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="users",
    )
    # Student-specific academic identifiers (left blank for teachers and admins).
    enrollment_no = models.CharField(max_length=50, blank=True)
    semester = models.PositiveSmallIntegerField(null=True, blank=True)
    # Timestamp recorded when the account was created.
    created_at = models.DateTimeField(auto_now_add=True)

    # Configure Django's authentication system to use email + full_name.
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    # Attach our custom manager that handles email-based create_user and create_superuser.
    objects = UserManager()

    class Meta:
        # Order newest accounts first in admin lists and pending approval queues.
        ordering = ["-created_at"]

    def __str__(self) -> str:
        """Return display name and email for readable logs and admin views."""
        return f"{self.full_name} ({self.email})"
