"""
Django settings for ExamGuard.
Reads environment variables via python-dotenv with safe local SQLite defaults
and sets up custom user authentication, Asia/Kolkata display time, and media storage.
"""

# Standard library imports for paths, environment reading, and URL parsing.
import os
from pathlib import Path
from urllib.parse import urlparse

# Third-party imports for loading .env files and mapping Django message tags to Bootstrap alerts.
from django.contrib.messages import constants as message_constants
from dotenv import load_dotenv

# Resolve the project root directory (contains manage.py).
BASE_DIR = Path(__file__).resolve().parent.parent

# Load local environment variables from .env if present; shell env vars still take precedence.
load_dotenv(BASE_DIR / ".env")

# Secret key used by Django for cryptographic signing (CSRF, sessions, cookies).
SECRET_KEY = os.getenv("SECRET_KEY", "django-insecure-examguard-dev-fallback-key")

# Toggle debug error pages and local media serving; disable in any shared deployment.
DEBUG = os.getenv("DEBUG", "True").lower() in ("true", "1", "yes")

# Comma-separated list of hostnames allowed to serve this Django application.
ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("ALLOWED_HOSTS", "127.0.0.1,localhost").split(",")
    if host.strip()
]

# Registered Django built-in apps plus the four ExamGuard domain apps.
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # ExamGuard apps ordered left-to-right by dependency direction.
    "accounts",
    "exams",
    "attempts",
    "dashboard",
]

# Request/response middleware stack handling sessions, CSRF protection, auth, and messages.
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# Top-level URL configuration module.
ROOT_URLCONF = "examguard.urls"

# Template engine configuration pointing to the project-wide templates/ folder.
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# WSGI entry point for standard synchronous Django servers.
WSGI_APPLICATION = "examguard.wsgi.application"


def _parse_database_url(database_url: str) -> dict:
    """Parse DATABASE_URL into a Django DATABASES['default'] configuration dict."""
    # Default to local SQLite file when no Postgres URL is provided.
    if not database_url or database_url.startswith("sqlite:///"):
        relative_path = database_url.replace("sqlite:///", "", 1) if database_url else "db.sqlite3"
        return {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / relative_path,
        }

    # Support postgres:// or postgresql:// URLs so switching to PostgreSQL needs only .env changes.
    parsed = urlparse(database_url)
    if parsed.scheme in ("postgres", "postgresql"):
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": parsed.path.lstrip("/"),
            "USER": parsed.username or "",
            "PASSWORD": parsed.password or "",
            "HOST": parsed.hostname or "localhost",
            "PORT": str(parsed.port or 5432),
        }

    # Fall back safely to SQLite if an unrecognized scheme is supplied.
    return {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }


# Database connection settings driven by DATABASE_URL with SQLite default.
DATABASES = {
    "default": _parse_database_url(os.getenv("DATABASE_URL", "sqlite:///db.sqlite3"))
}

# Standard Django password validators enforcing length and complexity.
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Use ExamGuard's custom email-based User model across auth, admin, and foreign keys.
AUTH_USER_MODEL = "accounts.User"

# Redirect unauthenticated users to our custom login page.
LOGIN_URL = "/login/"
# Fallback redirect after login when no role-specific redirect is triggered.
LOGIN_REDIRECT_URL = "/"
# Redirect back to the login page after logout.
LOGOUT_REDIRECT_URL = "/login/"

# Language and timezone settings: store UTC in DB, render dates/times in Asia/Kolkata.
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

# URL prefix and local directories for CSS, JS, and static assets.
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]

# URL prefix and local filesystem root for uploaded webcam snapshots (Django storage API).
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# Map Django's ERROR message tag to Bootstrap's 'danger' alert class for red banners.
MESSAGE_TAGS = {
    message_constants.ERROR: "danger",
}

# Use 64-bit auto-incrementing primary keys across all models.
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
