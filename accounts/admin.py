"""
Django Admin registrations for Branch and the custom email-based User model.
Serves as the backup admin interface (for example, resetting user passwords).
"""

# Django imports for admin registration and UserAdmin customization.
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

# Local model imports from accounts.
from .models import Branch, User


@admin.register(Branch)
class BranchAdmin(admin.ModelAdmin):
    """Admin configuration for academic branches."""

    list_display = ("code", "name")
    search_fields = ("code", "name")


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    """Custom UserAdmin adapted for email-only login without a username field."""

    # Columns displayed in the Django Admin user list.
    list_display = ("email", "full_name", "role", "branch", "is_approved", "is_staff")
    list_filter = ("role", "is_approved", "branch", "is_staff")
    search_fields = ("email", "full_name", "enrollment_no")
    ordering = ("-created_at",)

    # Field sections shown on the edit-user form in Django Admin.
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Profile", {"fields": ("full_name", "role", "branch", "enrollment_no", "semester")}),
        ("Approval & Permissions", {"fields": ("is_approved", "is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Important dates", {"fields": ("last_login", "date_joined")}),
    )

    # Field sections shown when creating a user directly inside Django Admin.
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "full_name", "role", "branch", "is_approved", "password1", "password2"),
            },
        ),
    )
