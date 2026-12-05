import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-change-me")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "*").split(",")

INSTALLED_APPS = ["corsheaders", "routing"]
MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# No database is needed: every request is computed from third-party APIs.
DATABASES = {}

# Comma separated list of frontend origins, e.g. https://routewise.vercel.app
_origins = [o for o in os.environ.get("CORS_ORIGINS", "").split(",") if o]
CORS_ALLOWED_ORIGINS = _origins
CORS_ALLOW_ALL_ORIGINS = DEBUG and not _origins

USE_TZ = True
TIME_ZONE = "UTC"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
