"""
Forms for the accounts app: registration, email/password login, and profile editing.
Validation mirrors the business rules in accounts/services.py and gives clear field errors.
"""

# Django imports for forms, authentication, and password validation.
from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password

# Local model imports from accounts.
from .models import Branch, User


class RegisterForm(forms.Form):
    """Public registration form allowing Teacher or Student sign-up (never Admin)."""

    # Restrict self-registration choices to Teacher and Student only.
    ROLE_CHOICES = [
        (User.Role.STUDENT, "Student"),
        (User.Role.TEACHER, "Teacher"),
    ]

    email = forms.EmailField(
        widget=forms.EmailInput(attrs={"class": "form-control", "placeholder": "you@college.edu"})
    )
    full_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Full name"}),
    )
    role = forms.ChoiceField(
        choices=ROLE_CHOICES,
        widget=forms.Select(attrs={"class": "form-select", "id": "id_role"}),
    )
    branch = forms.ModelChoiceField(
        queryset=Branch.objects.all(),
        empty_label="Select branch",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    enrollment_no = forms.CharField(
        max_length=50,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., CO2026001"}),
    )
    semester = forms.IntegerField(
        required=False,
        min_value=1,
        max_value=12,
        widget=forms.NumberInput(attrs={"class": "form-control", "placeholder": "e.g., 6"}),
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "Password"}),
    )
    confirm_password = forms.CharField(
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "Confirm password"}),
    )

    def clean_email(self) -> str:
        """Reject duplicate email addresses case-insensitively."""
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def clean(self):
        """Validate matching passwords, password strength, and student-only fields."""
        cleaned_data = super().clean()
        password = cleaned_data.get("password")
        confirm_password = cleaned_data.get("confirm_password")
        role = cleaned_data.get("role")
        enrollment_no = (cleaned_data.get("enrollment_no") or "").strip()
        semester = cleaned_data.get("semester")

        # Verify password confirmation matches before checking Django's validators.
        if password and confirm_password and password != confirm_password:
            self.add_error("confirm_password", "Passwords do not match.")
        elif password:
            validate_password(password)

        # Require enrollment number and semester when registering as a student (FR-A1).
        if role == User.Role.STUDENT:
            if not enrollment_no:
                self.add_error("enrollment_no", "Enrollment number is required for students.")
            if semester is None:
                self.add_error("semester", "Semester is required for students.")

        return cleaned_data


class LoginForm(forms.Form):
    """Email and password login form."""

    email = forms.EmailField(
        widget=forms.EmailInput(attrs={"class": "form-control", "placeholder": "you@college.edu"})
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "Password"})
    )

    def __init__(self, request=None, *args, **kwargs):
        """Store request reference so Django's authenticate() can inspect it."""
        self.request = request
        self.user_cache = None
        super().__init__(*args, **kwargs)

    def clean(self):
        """Authenticate email and password against Django's auth backend."""
        cleaned_data = super().clean()
        email = (cleaned_data.get("email") or "").strip().lower()
        password = cleaned_data.get("password")

        if email and password:
            self.user_cache = authenticate(self.request, username=email, password=password)
            if self.user_cache is None:
                raise forms.ValidationError("Invalid email or password.")
        return cleaned_data

    def get_user(self):
        """Return the authenticated User instance after validation succeeds."""
        return self.user_cache


class ProfileForm(forms.Form):
    """Profile update form allowing name changes and (for students) semester edits."""

    full_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    semester = forms.IntegerField(
        required=False,
        min_value=1,
        max_value=12,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )

    def __init__(self, user: User, *args, **kwargs):
        """Hide semester field for non-student accounts so only students edit semester."""
        self.user = user
        super().__init__(*args, **kwargs)
        if user.role != User.Role.STUDENT:
            self.fields.pop("semester", None)
