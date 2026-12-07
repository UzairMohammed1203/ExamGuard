"""
URL routing for accounts: root redirect, auth pages, profile, and admin approvals.
"""

# Django path helper.
from django.urls import path

# Local view imports from accounts.
from . import views

urlpatterns = [
    path("", views.home_view, name="home"),
    path("login/", views.login_view, name="login"),
    path("register/", views.register_view, name="register"),
    path("pending/", views.pending_view, name="pending"),
    path("logout/", views.logout_view, name="logout"),
    path("profile/", views.profile_view, name="profile"),
    path("manage/approvals/", views.admin_approvals_view, name="admin_approvals"),
    path("manage/approvals/<int:user_id>/approve/", views.admin_approve_user_view, name="admin_approve_user"),
    path("manage/approvals/<int:user_id>/reject/", views.admin_reject_user_view, name="admin_reject_user"),
]
