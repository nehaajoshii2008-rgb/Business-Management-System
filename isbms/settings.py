"""
Django settings for VyapaarSetu project.
Production-ready configuration optimized for Render.com free cloud tier / PythonAnywhere.
"""

import os
import sys
from pathlib import Path
import dj_database_url

# Build paths inside the project (supports both normal Python and frozen PyInstaller .exe)
if getattr(sys, 'frozen', False):
    BASE_DIR = Path(getattr(sys, '_MEIPASS', Path(sys.executable).resolve().parent))
    DATA_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
    DATA_DIR = BASE_DIR

# Load local .env file if present (keeps secrets out of code)
_env_file = BASE_DIR / '.env'
if _env_file.exists():
    for _raw_line in _env_file.read_text(encoding='utf-8').splitlines():
        _line = _raw_line.strip()
        if not _line or _line.startswith('#') or '=' not in _line:
            continue
        _k, _v = _line.split('=', 1)
        os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

# Quick-start development settings - unsuitable for production
# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.environ.get('SECRET_KEY') or 'django-insecure-vyapaarsetu-local-dev-only-change-in-prod'

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.environ.get('DEBUG', 'True').lower() == 'true'

# Allow configuring ALLOWED_HOSTS in production via comma-separated env var
_raw_hosts = os.environ.get('ALLOWED_HOSTS', '').strip()
ALLOWED_HOSTS = [h.strip() for h in _raw_hosts.split(',') if h.strip()] if _raw_hosts else ['*']

# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'inventory.apps.InventoryConfig',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'isbms.urls'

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

WSGI_APPLICATION = 'isbms.wsgi.application'

# Database
# Uses Supabase / PostgreSQL when SUPABASE_DB_URL or DATABASE_URL is configured, or SQLite locally.
_local_db = DATA_DIR / 'db.sqlite3'
if getattr(sys, 'frozen', False) and not _local_db.exists() and (BASE_DIR / 'db.sqlite3').exists():
    import shutil
    try:
        shutil.copy2(str(BASE_DIR / 'db.sqlite3'), str(_local_db))
    except Exception:
        pass
db_path = "/tmp/db.sqlite3" if (os.environ.get('VERCEL') or os.environ.get('NOW_REGION')) else str(_local_db)
_db_url = os.environ.get('SUPABASE_DB_URL', '').strip() or os.environ.get('DATABASE_URL', '').strip()
_is_postgres = _db_url.startswith(('postgres://', 'postgresql://'))
_is_supabase_pooler = _is_postgres and (
    ':6543' in _db_url
    or 'pooler.supabase.com' in _db_url
    or os.environ.get('DB_POOLER', 'False').lower() == 'true'
)
_ssl_req = _is_postgres and os.environ.get('DB_SSL_REQUIRE', 'True').lower() == 'true'

if _db_url:
    _default_db = dj_database_url.parse(
        _db_url,
        conn_max_age=0 if _is_supabase_pooler else 600,
        conn_health_checks=True,
        ssl_require=_ssl_req,
    )
else:
    _default_db = dj_database_url.config(
        default=f"sqlite:///{db_path}",
        conn_max_age=600,
        conn_health_checks=True,
    )

if _is_supabase_pooler:
    # Required by Supabase Transaction Pooler / PgBouncer (port 6543) to avoid cursor errors
    _default_db['DISABLE_SERVER_SIDE_CURSORS'] = True
    _default_db.setdefault('OPTIONS', {})
    if _ssl_req:
        _default_db['OPTIONS'].setdefault('sslmode', 'require')

DATABASES = {
    'default': _default_db,
}

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

# Internationalization
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Asia/Kolkata'  # Configured for Indian Retail Shops
USE_I18N = True
USE_TZ = True

# Static files (CSS, JavaScript, Images)
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_STORAGE = 'whitenoise.storage.CompressedStaticFilesStorage'
STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage',
    },
}
# Keep finders enabled even when DEBUG=False so static files always serve if build skipped collectstatic
WHITENOISE_USE_FINDERS = True
WHITENOISE_AUTOREFRESH = DEBUG

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Session and Auth redirects
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/accounts/login/'
LOGIN_URL = '/accounts/login/'

# Real Email SMTP configuration for OTP verification (uses console backend if SMTP creds are unset)
EMAIL_HOST = os.environ.get('EMAIL_HOST', 'smtp.gmail.com').strip()
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', 'True').lower() == 'true'
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '').strip()
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '').strip()
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', EMAIL_HOST_USER or 'noreply@vyapaarsetu.local').strip()
if EMAIL_HOST_USER and EMAIL_HOST_PASSWORD:
    EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
else:
    EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'

# Security, Cookie & Session Timeout Hardening (HTTPS-only cookies enabled in production)
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
CSRF_TRUSTED_ORIGINS = [
    'https://*.onrender.com',
    'https://business-management-system-931w.onrender.com',
]
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_AGE = int(os.environ.get('SESSION_COOKIE_AGE', '43200'))  # 12 hours idle timeout
SESSION_SAVE_EVERY_REQUEST = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'

ENABLE_SSL = os.environ.get('SECURE_SSL_REDIRECT', 'False').lower() == 'true'
if not DEBUG and ENABLE_SSL:
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
else:
    SECURE_SSL_REDIRECT = False
    SESSION_COOKIE_SECURE = False
    CSRF_COOKIE_SECURE = False
