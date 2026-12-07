"""
Views for authentication, registration, pending approval notice, profile editing,
and admin user approvals. Every view stays thin and delegates rules to accounts/services.py.
"""

# Django imports for rendering, redirects, auth session helpers, and messages.
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

# Local imports from accounts.
from .decorators import role_required
from .forms import LoginForm, ProfileForm, RegisterForm
from .models import User
from .services import (
    approve_user,
    get_dashboard_url_for_user,
    register_user,
    reject_user,
    update_profile,
)


def home_view(request):
    """Redirect root URL '/' to login for guests or role dashboard for logged-in users."""
    if request.user.is_authenticated:
        return redirect(get_dashboard_url_for_user(request.user))
    return redirect("login")


def login_view(request):
    """Authenticate user by email/password and route approved users to their dashboard."""
    # Already logged-in users skip the login form and go to their destination.
    if request.user.is_authenticated:
        return redirect(get_dashboard_url_for_user(request.user))

    form = LoginForm(request=request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.get_user()
        # Start the authenticated session, then route unapproved users to /pending/.
        login(request, user)
        if not user.is_approved:
            return redirect("pending")
        return redirect(get_dashboard_url_for_user(user))

    return render(request, "accounts/login.html", {"form": form})


def register_view(request):
    """Allow new teachers and students to register as unapproved accounts."""
    if request.user.is_authenticated:
        return redirect(get_dashboard_url_for_user(request.user))

    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            register_user(
                email=form.cleaned_data["email"],
                full_name=form.cleaned_data["full_name"],
                password=form.cleaned_data["password"],
                role=form.cleaned_data["role"],
                branch=form.cleaned_data["branch"],
                enrollment_no=form.cleaned_data.get("enrollment_no", ""),
                semester=form.cleaned_data.get("semester"),
            )
        except ValidationError as exc:
            form.add_error(None, exc.message)
        else:
            messages.info(
                request,
                "Registration submitted. Your account is pending admin approval.",
            )
            return redirect("pending")

    return render(request, "accounts/register.html", {"form": form})


def pending_view(request):
    """Show waiting message to unapproved users; redirect approved users to their dashboard."""
    if request.user.is_authenticated and request.user.is_approved:
        return redirect(get_dashboard_url_for_user(request.user))
    return render(request, "accounts/pending.html")


@login_required
@require_POST
def logout_view(request):
    """Log out the current user via POST and return them to the login page."""
    logout(request)
    messages.success(request, "You have been logged out.")
    return redirect("login")


@role_required(User.Role.ADMIN, User.Role.TEACHER, User.Role.STUDENT)
def profile_view(request):
    """Display read-only email/role/branch and allow editing name and student semester."""
    initial = {
        "full_name": request.user.full_name,
        "semester": request.user.semester,
    }
    form = ProfileForm(request.user, request.POST or None, initial=initial)

    if request.method == "POST" and form.is_valid():
        try:
            update_profile(
                request.user,
                full_name=form.cleaned_data["full_name"],
                semester=form.cleaned_data.get("semester"),
            )
        except ValidationError as exc:
            messages.error(request, exc.message)
        else:
            messages.success(request, "Profile updated.")
            return redirect("profile")

    return render(request, "accounts/profile.html", {"form": form})


@role_required(User.Role.ADMIN)
def admin_approvals_view(request):
    """Paginated list (25/page) of pending users awaiting admin approval or rejection."""
    pending_qs = User.objects.filter(is_approved=False).select_related("branch").order_by("created_at")
    paginator = Paginator(pending_qs, 25)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(request, "accounts/approvals.html", {"page_obj": page_obj})


@role_required(User.Role.ADMIN)
@require_POST
def admin_approve_user_view(request, user_id: int):
    """Approve a pending user so they can log into their role dashboard."""
    target_user = get_object_or_404(User, pk=user_id, is_approved=False)
    approve_user(target_user)
    messages.success(request, f"Approved {target_user.full_name} ({target_user.email}).")
    return redirect("admin_approvals")


@role_required(User.Role.ADMIN)
@require_POST
def admin_reject_user_view(request, user_id: int):
    """Reject a pending user by deleting their account."""
    target_user = get_object_or_404(User, pk=user_id, is_approved=False)
    email = target_user.email
    try:
        reject_user(target_user)
    except ValidationError as exc:
        messages.error(request, exc.message)
    else:
        messages.warning(request, f"Rejected and deleted account {email}.")
    return redirect("admin_approvals")
