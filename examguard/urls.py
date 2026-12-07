"""
Top-level URL configuration for ExamGuard.
Routes Django Admin and delegates app URLs to accounts, exams, attempts, and dashboard.
"""

# Django imports for URL routing, admin site, and DEBUG-only media serving.
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("accounts.urls")),
    # Include exams before dashboard so /teacher/exams/create/ and <int:exam_id> match first.
    path("", include("exams.urls")),
    path("", include("attempts.urls")),
    path("", include("dashboard.urls")),
]

# Serve uploaded snapshot files locally only when DEBUG is True (Section 14).
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
