"""
Settings for the WaterMonitor project.

Anything secret, or different between your computer and a real server, is read
from the ".env" file. See ".env.example" for the full list.
"""

import os
import sys
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

# The folder that contains manage.py.
BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

# True only while "python manage.py test" is running.
TESTING = "test" in sys.argv[1:2]


def env_bool(name, default=False):
    """Read a True/False value from the environment."""
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name, default=""):
    """Read a comma-separated value from the environment as a list."""
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


# --- Core security -----------------------------------------------------------

SECRET_KEY = os.getenv("SECRET_KEY", "")
if not SECRET_KEY:
    raise ImproperlyConfigured(
        "SECRET_KEY is missing. Copy .env.example to .env and set SECRET_KEY "
        "(the README explains how to generate one)."
    )

# Off unless switched on, so a forgotten setting can never expose debug pages.
DEBUG = env_bool("DEBUG", default=False)
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")


# --- Applications ------------------------------------------------------------

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Installed libraries
    "django_filters",
    "rest_framework",
    "rest_framework.authtoken",
    "drf_spectacular",
    # WaterMonitor apps
    "core",
    "accounts",
    "stations",
    "readings",
    "alerts",
    "analytics",
    "trust",
    "tickets",
    "dashboard",
    "reports",
    "api",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Every page needs a login unless its view explicitly opts out.
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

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


# --- Database ----------------------------------------------------------------

DB_ENGINE = os.getenv("DB_ENGINE", "sqlite").strip().lower()

if DB_ENGINE == "sqlite":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / os.getenv("DB_NAME", "db.sqlite3"),
        }
    }
elif DB_ENGINE == "postgresql":
    # Also needs the PostgreSQL driver: pip install "psycopg[binary]"
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.getenv("DB_NAME", "watermonitor"),
            "USER": os.getenv("DB_USER", ""),
            "PASSWORD": os.getenv("DB_PASSWORD", ""),
            "HOST": os.getenv("DB_HOST", "localhost"),
            "PORT": os.getenv("DB_PORT", "5432"),
        }
    }
else:
    raise ImproperlyConfigured('DB_ENGINE must be "sqlite" or "postgresql".')

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# --- Login and passwords -----------------------------------------------------

# Our own user model. This must be set before the first migration is run.
AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

if TESTING:
    # Real password hashing is slow on purpose. Tests use throwaway passwords,
    # so a quick method keeps the test run short.
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "dashboard:home"
LOGOUT_REDIRECT_URL = "accounts:login"

# Users are logged out 8 hours after logging in.
SESSION_COOKIE_AGE = 8 * 60 * 60


# --- Language and time -------------------------------------------------------

LANGUAGE_CODE = "en-gb"  # English with day-first dates
# Times are stored in UTC and shown in Indian Standard Time.
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True


# --- REST API ----------------------------------------------------------------

REST_FRAMEWORK = {
    # Programs send a token. People who are logged in to the website can also
    # try the API from the documentation page.
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_FILTER_BACKENDS": ["django_filters.rest_framework.DjangoFilterBackend"],
    "DEFAULT_PAGINATION_CLASS": "api.pagination.PagePagination",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_RATES": {"token": "10/min"},
    # Count attempts by the real connection, because the header that names a
    # visitor's address can be faked.
    "NUM_PROXIES": 0,
    "COERCE_DECIMAL_TO_STRING": False,  # Send 7.2 instead of "7.20"
}

SPECTACULAR_SETTINGS = {
    "TITLE": "WaterMonitor API",
    "DESCRIPTION": (
        "Read STPs, sites, readings, alerts and results as JSON. Times are in "
        "Indian Standard Time. Operators and customers only receive data of their "
        "assigned STPs."
    ),
    "VERSION": "1.0.0",
    "SERVE_PERMISSIONS": ["rest_framework.permissions.IsAuthenticated"],
    "SERVE_INCLUDE_SCHEMA": False,
    "SCHEMA_PATH_PREFIX": "/api/v1/",
    "SWAGGER_UI_DIST": "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.17.14",
    "SWAGGER_UI_FAVICON_HREF": (
        "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.17.14/favicon-32x32.png"
    ),
    "ENUM_NAME_OVERRIDES": {
        "STPStatusEnum": "stations.models.STP.Status",
        "AlertStatusEnum": "alerts.models.Alert.Status",
    },
}


# --- Static files (CSS and JavaScript) ---------------------------------------

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"


# --- Extra protection on a real server ---------------------------------------

if not DEBUG and not TESTING:
    # The development server delivers CSS and JavaScript by itself. On a real
    # server WhiteNoise does it, from the folder made by "collectstatic".
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {
            "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
        },
    }

    # A proxy such as Nginx often handles HTTPS and passes requests on without
    # it. This header then says the visitor did use HTTPS. Switch it on only if
    # your proxy always sets the header itself, because visitors can fake it.
    if env_bool("BEHIND_HTTPS_PROXY"):
        SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

    # Switched off only by docker-compose.yml, to try the site on one computer.
    if env_bool("HTTPS_ONLY", default=True):
        SECURE_SSL_REDIRECT = True
        SESSION_COOKIE_SECURE = True
        CSRF_COOKIE_SECURE = True
        # Tell browsers to use HTTPS only. Starts at one hour; raise it once
        # HTTPS is confirmed to work on your server.
        SECURE_HSTS_SECONDS = 60 * 60
