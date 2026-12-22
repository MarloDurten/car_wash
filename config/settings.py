"""
Django settings for car wash CRM (config package).

CRM-таблицы создаются SQL (docker/init), не через миграции приложений.
Остаются только системные миграции Django (auth, admin, sessions, contenttypes).
"""

import os
import socket
from pathlib import Path

from dotenv import load_dotenv
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# Номер версии программы: обновление с GitHub сравнивает его с последней выпущенной версией.
try:
    APP_VERSION = (BASE_DIR / "VERSION").read_text(encoding="utf-8").strip() or "0.0.0"
except OSError:
    APP_VERSION = "0.0.0"

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "").strip()

DEBUG = os.environ.get("DJANGO_DEBUG", "false").lower() in ("1", "true", "yes")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "django-insecure-dev-only-change-in-production"
    else:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY is required when DJANGO_DEBUG is false.")

ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if h.strip()
]


def _local_addresses() -> list[str]:
    """Имя и IPv4-адреса этого компьютера, чтобы телефоны точки открывали CRM по IP."""
    host = socket.gethostname()
    found = {host, host.lower()}
    try:
        found.update(socket.gethostbyname_ex(host)[2])
    except OSError:
        pass
    try:
        # Адрес основного сетевого адаптера. Пакеты не отправляются, интернет не нужен.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("10.255.255.255", 1))
            found.add(probe.getsockname()[0])
    except OSError:
        pass
    return sorted(found)


# true — разрешить вход с других устройств локальной сети по адресу этого компьютера.
# Адреса читаются при запуске: если роутер выдал новый IP, CRM нужно перезапустить.
if os.environ.get("CRM_ALLOW_LAN", "false").lower() in ("1", "true", "yes"):
    ALLOWED_HOSTS += [h for h in _local_addresses() if h not in ALLOWED_HOSTS]

CSRF_TRUSTED_ORIGINS = [
    h.strip()
    for h in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",")
    if h.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.accounts.apps.AccountsConfig",
    "apps.orders.apps.OrdersConfig",
    "apps.payments.apps.PaymentsConfig",
    "apps.audit.apps.AuditConfig",
    "apps.catalog.apps.CatalogConfig",
    "apps.clients.apps.ClientsConfig",
    "apps.payroll.apps.PayrollConfig",
    "apps.shifts.apps.ShiftsConfig",
]

# Не подключаем миграции CRM-приложений — схема задаётся SQL при инициализации PostgreSQL.
MIGRATION_MODULES = {
    "accounts": None,
    "clients": None,
    "catalog": None,
    "orders": None,
    "payments": None,
    "audit": None,
    "payroll": None,
    "shifts": None,
}

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.audit.middleware.PostgreSQLAuditUserMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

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
                "apps.shifts.context_processors.open_shift",
                "apps.accounts.context_processors.interface",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("PGDATABASE", "carwash_crm"),
        "USER": os.environ.get("PGUSER", "postgres"),
        "PASSWORD": os.environ.get("PGPASSWORD", "postgres"),
        "HOST": os.environ.get("PGHOST", "localhost"),
        "PORT": os.environ.get("PGPORT", "5432"),
        "OPTIONS": {
            "connect_timeout": 10,
        },
    }
}

PHOTO_META_DB_ENABLED = os.environ.get("PHOTO_META_DB_ENABLED", "false").lower() in (
    "1",
    "true",
    "yes",
)
if PHOTO_META_DB_ENABLED:
    DATABASES["photo_meta"] = {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("PHOTO_DB_NAME", "carwash_photos"),
        "USER": os.environ.get("PHOTO_DB_USER", os.environ.get("PGUSER", "postgres")),
        "PASSWORD": os.environ.get("PHOTO_DB_PASSWORD", os.environ.get("PGPASSWORD", "postgres")),
        "HOST": os.environ.get("PHOTO_DB_HOST", os.environ.get("PGHOST", "localhost")),
        "PORT": os.environ.get("PHOTO_DB_PORT", os.environ.get("PGPORT", "5432")),
        "OPTIONS": {
            "connect_timeout": 10,
        },
    }

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

# Название в шапке, на входе и в письмах. Меняется в .env.
SITE_NAME = os.environ.get("CRM_SITE_NAME", "").strip() or "Автомойка"

LANGUAGE_CODE = "ru-ru"
TIME_ZONE = "Europe/Moscow"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"] if (BASE_DIR / "static").exists() else []
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
    },
}

MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.environ.get("CRM_MEDIA_ROOT") or BASE_DIR / "media")

ANPR_ENABLED = os.environ.get("ANPR_ENABLED", "false").lower() in ("1", "true", "yes")
ANPR_API_URL = os.environ.get("ANPR_API_URL", "")
ANPR_API_TOKEN = os.environ.get("ANPR_API_TOKEN", "")
ANPR_TIMEOUT_SEC = int(os.environ.get("ANPR_TIMEOUT_SEC", "8"))
ANPR_MIN_CONFIDENCE = float(os.environ.get("ANPR_MIN_CONFIDENCE", "0.0"))

ORDER_PHOTO_STORAGE_BACKEND = os.environ.get("ORDER_PHOTO_STORAGE_BACKEND", "local")
ORDER_PHOTO_MAX_SIZE_MB = int(os.environ.get("ORDER_PHOTO_MAX_SIZE_MB", "8"))
ORDER_PHOTO_S3_BUCKET = os.environ.get("ORDER_PHOTO_S3_BUCKET", "")
ORDER_PHOTO_S3_REGION = os.environ.get("ORDER_PHOTO_S3_REGION", "")
ORDER_PHOTO_S3_ENDPOINT_URL = os.environ.get("ORDER_PHOTO_S3_ENDPOINT_URL", "")
ORDER_PHOTO_S3_ACCESS_KEY_ID = os.environ.get("ORDER_PHOTO_S3_ACCESS_KEY_ID", "")
ORDER_PHOTO_S3_SECRET_ACCESS_KEY = os.environ.get("ORDER_PHOTO_S3_SECRET_ACCESS_KEY", "")
ORDER_PHOTO_PUBLIC_BASE_URL = os.environ.get("ORDER_PHOTO_PUBLIC_BASE_URL", "")

# Почта: по умолчанию выключена, CRM полностью работает без неё.
# Единственное письмо — Z-отчёт владельцу после закрытия смены.
EMAIL_ENABLED = os.environ.get("EMAIL_ENABLED", "false").lower() in ("1", "true", "yes")
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "465") or 465)
EMAIL_USE_SSL = os.environ.get("EMAIL_USE_SSL", "true").lower() in ("1", "true", "yes")
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "false").lower() in ("1", "true", "yes")
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = os.environ.get("EMAIL_FROM", "") or EMAIL_HOST_USER
SHIFT_REPORT_RECIPIENTS = [
    a.strip() for a in os.environ.get("SHIFT_REPORT_RECIPIENTS", "").split(",") if a.strip()
]

# Без этого ошибки 500 при DEBUG=false нигде не видны.
# CRM_LOG_FILE задаёт установщик (installer/crm_tools.py serve).
_LOG_FILE = os.environ.get("CRM_LOG_FILE", "")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {
        "main": (
            {
                "class": "logging.handlers.RotatingFileHandler",
                "filename": _LOG_FILE,
                "maxBytes": 5 * 1024 * 1024,
                "backupCount": 5,
                "encoding": "utf-8",
                "formatter": "plain",
            }
            if _LOG_FILE
            else {"class": "logging.StreamHandler", "formatter": "plain"}
        )
    },
    "root": {"handlers": ["main"], "level": "INFO"},
    "loggers": {"django": {"handlers": ["main"], "level": "INFO", "propagate": False}},
}

TEST_RUNNER = "config.test_runner.CrmTestRunner"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "accounts.User"

LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/orders/"
LOGOUT_REDIRECT_URL = "/"

# Кассовая смена: off | warn (баннер + редирект) | strict (блокировка операций)
SHIFT_GATE_MODE = os.environ.get("SHIFT_GATE_MODE", "strict")
SHIFT_CASH_VARIANCE_COMMENT_THRESHOLD = os.environ.get(
    "SHIFT_CASH_VARIANCE_COMMENT_THRESHOLD", "1.00"
)

SESSION_COOKIE_SECURE = os.environ.get("DJANGO_SESSION_COOKIE_SECURE", str(not DEBUG)).lower() in (
    "1",
    "true",
    "yes",
)
CSRF_COOKIE_SECURE = os.environ.get("DJANGO_CSRF_COOKIE_SECURE", str(not DEBUG)).lower() in (
    "1",
    "true",
    "yes",
)
SECURE_SSL_REDIRECT = os.environ.get("DJANGO_SECURE_SSL_REDIRECT", "false").lower() in (
    "1",
    "true",
    "yes",
)
SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_SECURE_HSTS_SECONDS", "0"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = (
    os.environ.get("DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS", "false").lower() in ("1", "true", "yes")
)
SECURE_HSTS_PRELOAD = os.environ.get("DJANGO_SECURE_HSTS_PRELOAD", "false").lower() in (
    "1",
    "true",
    "yes",
)
