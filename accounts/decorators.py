"""
Access-control decorators for ExamGuard views.
Every protected view uses role_required(*roles) to enforce login, admin approval,
and strict role separation.
"""

# Standard library wrapper helper so decorated view names and docstrings stay intact.
from functools import wraps

# Django imports for redirects, settings lookup, and 403 responses.
from django.conf import settings
from django.http import HttpResponseForbidden
from django.shortcuts import redirect


def role_required(*allowed_roles: str):
    """Restrict a view to authenticated, approved users whose role is in allowed_roles."""

    def decorator(view_func):
        """Wrap the target view with authentication, approval, and role checks."""

        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            # Redirect anonymous visitors to the login page, preserving the requested path.
            if not request.user.is_authenticated:
                return redirect(f"{settings.LOGIN_URL}?next={request.path}")

            # Send authenticated but unapproved users to the waiting page instead of app views.
            if not request.user.is_approved:
                return redirect("pending")

            # Block users whose role is not permitted on this URL (e.g., student opening /teacher/).
            if allowed_roles and request.user.role not in allowed_roles:
                return HttpResponseForbidden("You do not have permission to access this page.")

            # All checks passed; execute the underlying view.
            return view_func(request, *args, **kwargs)

        return _wrapped_view

    return decorator
