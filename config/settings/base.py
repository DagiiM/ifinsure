"""
Django base settings for ifinsure project.
Shared settings between development and production.
"""
from pathlib import Path

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',
    # Local apps
    'apps.core',
    'apps.accounts',
    'apps.crm',
    'apps.policies',
    'apps.claims',
    'apps.billing',
    'apps.wallets',
    'apps.payments',
    'apps.workflow',
    'apps.dashboard',
    'apps.integrations',
    # Global resource apps
    'apps.notifications',
    'apps.search',
    'apps.trash',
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
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                # Global resource apps context processors
                'apps.core.context_processors.notifications_context',
                'apps.core.context_processors.search_context',
                'apps.core.context_processors.trash_context',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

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

# Custom user model
AUTH_USER_MODEL = 'accounts.User'

# Authentication settings
LOGIN_URL = 'accounts:login'
LOGIN_REDIRECT_URL = 'dashboard:home'
LOGOUT_REDIRECT_URL = 'accounts:login'

# Internationalization
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Africa/Nairobi'
USE_I18N = True
USE_TZ = True

# Static files (CSS, JavaScript, Images)
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'

# Media files (User uploads)
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# Default primary key field type
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Email configuration (console backend for development)
EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'
DEFAULT_FROM_EMAIL = 'noreply@ifinsure.com'

# Messages framework
MESSAGE_STORAGE = 'django.contrib.messages.storage.session.SessionStorage'

# Session settings
SESSION_COOKIE_AGE = 86400  # 24 hours
SESSION_EXPIRE_AT_BROWSER_CLOSE = False

import os

# ifinpay integration remains sandbox-only. Enable only on a disposable database.
IFINPAY_SANDBOX_ENABLED = os.environ.get("IFINPAY_SANDBOX_ENABLED", "").lower() == "true"
IFINPAY_SANDBOX_ISOLATED_DATABASE = os.environ.get("IFINPAY_SANDBOX_ISOLATED_DATABASE", "").lower() == "true"
IFINPAY_BASE_URL = os.environ.get("IFINPAY_BASE_URL", "")
IFINPAY_API_KEY = os.environ.get("IFINPAY_API_KEY", "")
IFINPAY_ACCOUNT = os.environ.get("IFINPAY_ACCOUNT", "")
IFINPAY_PARTNER_DELEGATION = os.environ.get("IFINPAY_PARTNER_DELEGATION", "").lower() == "true"
IFINPAY_RETURN_ORIGIN = os.environ.get("IFINPAY_RETURN_ORIGIN", "")
IFINPAY_WEBHOOK_SECRETS = [s.strip() for s in os.environ.get("IFINPAY_WEBHOOK_SECRETS", "").split(",") if s.strip()]

# Notify (ifinsta/notify, contract notify/1) delivery for email and SMS. Off by default.
# Enabling needs all of NOTIFY_BASE_URL, NOTIFY_API_KEY and an explicit
# NOTIFY_EXPECT_SANDBOX ("true" for staging, "false" for production); a missing value
# fails closed (system check and client construction). See docs/notify-integration.md.
NOTIFY_ENABLED = os.environ.get("NOTIFY_ENABLED", "").lower() == "true"
NOTIFY_BASE_URL = os.environ.get("NOTIFY_BASE_URL", "")
NOTIFY_API_KEY = os.environ.get("NOTIFY_API_KEY", "")
NOTIFY_EXPECT_SANDBOX = os.environ.get("NOTIFY_EXPECT_SANDBOX", "").strip().lower()
NOTIFY_TIMEOUT_SECONDS = float(os.environ.get("NOTIFY_TIMEOUT_SECONDS", "10"))
NOTIFY_NAMESPACE = os.environ.get("NOTIFY_NAMESPACE", "ifinsure")
# Used only to turn a local number such as 0712 345 678 into E.164. Empty means never guess.
NOTIFY_DEFAULT_COUNTRY_CODE = os.environ.get("NOTIFY_DEFAULT_COUNTRY_CODE", "254")
NOTIFY_MAX_ATTEMPTS = int(os.environ.get("NOTIFY_MAX_ATTEMPTS", "12"))
