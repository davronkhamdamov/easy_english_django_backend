import os
import ssl
import sys
from pathlib import Path

from dotenv import dotenv_values
from django.utils.dateparse import parse_datetime

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get('SECRET_KEY', 'django-insecure-easy-ielts-refactored-key-2026')

DEBUG = os.environ.get('DEBUG', 'True').lower() in ('true', '1', 'yes')

ALLOWED_HOSTS = [
    host.strip() for host in os.environ.get('DJANGO_ALLOWED_HOSTS', '*').split(',')
    if host.strip()
]
if os.environ.get('DJANGO_HTTPS_PROXY', '').lower() in ('true', '1'):
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
PLACEMENT_V1_AUDIO_URL = os.environ.get('PLACEMENT_V1_AUDIO_URL', '').strip()
CHATGPT_OAUTH_ISSUER = os.environ.get('EASY_ENGLISH_OAUTH_ISSUER', '')
CSRF_TRUSTED_ORIGINS = [CHATGPT_OAUTH_ISSUER.rstrip('/')] if CHATGPT_OAUTH_ISSUER else []

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',
    'drf_yasg',
    'django_app',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

if 'test' in sys.argv or os.environ.get('USE_SQLITE', 'False').lower() in ('true', '1'):
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            # VPS deployments keep Django's own framework tables (admin,
            # sessions, content types) outside the replaceable release tree.
            'NAME': os.environ.get('SQLITE_DB_PATH', str(BASE_DIR / 'db.sqlite3')),
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.environ.get('DB_NAME', 'easy_db'),
            'USER': os.environ.get('DB_USER', 'postgres'),
            'PASSWORD': os.environ.get('DB_PASSWORD', 'postgres'),
            'HOST': os.environ.get('DB_HOST', 'localhost'),
            'PORT': os.environ.get('DB_PORT', '5432'),
        }
    }

AUTH_USER_MODEL = 'django_app.User'

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

CORS_ALLOW_ALL_ORIGINS = os.environ.get('CORS_ALLOW_ALL', 'True').lower() in ('true', '1', 'yes')

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'django_app.shared.authentication.gateway.GatewayHeaderAuthentication',
        'rest_framework.authentication.SessionAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 20,
}

SWAGGER_SETTINGS = {
    'SECURITY_DEFINITIONS': {
        'Bearer': {
            'type': 'apiKey',
            'name': 'Authorization',
            'in': 'header',
            'description': 'Bearer token authorization (Format: Bearer <token>)'
        },
        'GatewayUser': {
            'type': 'apiKey',
            'name': 'X-User-ID',
            'in': 'header',
            'description': 'Gateway User UUID Header'
        }
    },
    'USE_SESSION_AUTH': True,
    'JSON_EDITOR': True,
    'DISPLAY_OPERATION_ID': False,
    'DOC_EXPANSION': 'none',
}


# Celery & Redis Configuration
CELERY_BROKER_URL = os.environ.get('CELERY_BROKER_URL', os.environ.get('REDIS_URL', 'redis://redis:6379/0'))
CELERY_RESULT_BACKEND = os.environ.get('CELERY_RESULT_BACKEND', os.environ.get('REDIS_URL', 'redis://redis:6379/0'))
# rediss:// URLs (Redis Cloud with TLS) need explicit SSL options for both the
# broker and the result backend; verify the server certificate against the
# system CA bundle.
if CELERY_BROKER_URL.startswith('rediss://'):
    CELERY_BROKER_USE_SSL = {'ssl_cert_reqs': ssl.CERT_REQUIRED}
if CELERY_RESULT_BACKEND.startswith('rediss://'):
    CELERY_REDIS_BACKEND_USE_SSL = {'ssl_cert_reqs': ssl.CERT_REQUIRED}
# Keep Redis connection pools bounded for managed instances with a client cap
# (for example Redis Cloud's 30-client limit).
if os.environ.get('CELERY_BROKER_POOL_LIMIT'):
    CELERY_BROKER_POOL_LIMIT = int(os.environ['CELERY_BROKER_POOL_LIMIT'])
if os.environ.get('CELERY_REDIS_MAX_CONNECTIONS'):
    CELERY_REDIS_MAX_CONNECTIONS = int(os.environ['CELERY_REDIS_MAX_CONNECTIONS'])
CELERY_TIMEZONE = TIME_ZONE
CELERY_ENABLE_UTC = True
CELERY_TASK_TRACK_STARTED = True
CELERY_TASK_TIME_LIMIT = 120
CELERY_TASK_SOFT_TIME_LIMIT = 100
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_RESULT_EXPIRES = 3600

# Celery Queue Isolation (Prevents collision with Go notification worker)
CELERY_TASK_DEFAULT_QUEUE = 'easy_english_default'
CELERY_TASK_QUEUES = {
    'easy_english_default': {'exchange': 'easy_english_default', 'routing_key': 'easy_english_default'},
    'easy_english_ai': {'exchange': 'easy_english_ai', 'routing_key': 'easy_english_ai'},
    'easy_english_analytics': {'exchange': 'easy_english_analytics', 'routing_key': 'easy_english_analytics'},
    'easy_english_srs': {'exchange': 'easy_english_srs', 'routing_key': 'easy_english_srs'},
}
CELERY_TASK_ROUTES = {
    'django_app.tasks.ai_tasks.*': {'queue': 'easy_english_ai'},
    'django_app.tasks.analytics_tasks.*': {'queue': 'easy_english_analytics'},
    'django_app.tasks.srs_tasks.*': {'queue': 'easy_english_srs'},
}

# Celery Beat Schedule
CELERY_BEAT_SCHEDULE = {
    'nightly-analytics-aggregation': {
        'task': 'django_app.tasks.analytics_tasks.aggregate_all_daily_summaries',
        'schedule': 3600.0 * 24.0,  # Every 24 hours
    },
    'hourly-srs-maintenance': {
        'task': 'django_app.tasks.srs_tasks.maintain_srs_due_queues',
        'schedule': 3600.0,  # Every 1 hour
    },
}

if 'test' in sys.argv or os.environ.get('CELERY_TASK_ALWAYS_EAGER', 'False').lower() in ('true', '1'):
    CELERY_TASK_ALWAYS_EAGER = True
    CELERY_TASK_EAGER_PROPAGATES = True



# Process environment takes precedence over local Telegram configuration.
_telegram_env = dotenv_values(BASE_DIR / '.env')
TELEGRAM_MEMBERSHIP_REQUIRED = os.environ.get(
    'TELEGRAM_MEMBERSHIP_REQUIRED', _telegram_env.get('TELEGRAM_MEMBERSHIP_REQUIRED') or '',
).lower() in ('true', '1')
TELEGRAM_BOT_TOKEN = os.environ.get('TELEGRAM_BOT_TOKEN', _telegram_env.get('TELEGRAM_BOT_TOKEN') or '')
TELEGRAM_BOT_USERNAME = os.environ.get(
    'TELEGRAM_BOT_USERNAME', _telegram_env.get('TELEGRAM_BOT_USERNAME') or '',
).lstrip('@')
TELEGRAM_WEBHOOK_SECRET = os.environ.get(
    'TELEGRAM_WEBHOOK_SECRET', _telegram_env.get('TELEGRAM_WEBHOOK_SECRET') or '',
)
TELEGRAM_UPDATE_MODE = os.environ.get(
    'TELEGRAM_UPDATE_MODE', _telegram_env.get('TELEGRAM_UPDATE_MODE') or 'webhook',
)
APP_REVIEW_USER_ID = os.environ.get(
    'APP_REVIEW_USER_ID', _telegram_env.get('APP_REVIEW_USER_ID') or '',
).strip()
try:
    APP_REVIEW_ACCESS_UNTIL = parse_datetime(os.environ.get(
        'APP_REVIEW_ACCESS_UNTIL', _telegram_env.get('APP_REVIEW_ACCESS_UNTIL') or '',
    ))
except ValueError:
    APP_REVIEW_ACCESS_UNTIL = None

GATEWAY_SECRET = os.environ.get("GATEWAY_SECRET", "")
