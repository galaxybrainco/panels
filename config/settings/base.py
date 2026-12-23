from pathlib import Path
from urllib.parse import urlparse

import environ

from media.storage import build_media_storage

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("DJANGO_SECRET_KEY", default="")
DEBUG = False
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[])
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])

AUTH_USER_MODEL = "accounts.User"

INSTANCE_URL = env("INSTANCE_URL", default="http://localhost:8000").rstrip("/")
INSTANCE_DOMAIN = urlparse(INSTANCE_URL).netloc
INSTANCE_NAME = env("INSTANCE_NAME", default="Panels")
INSTANCE_DESCRIPTION = env("INSTANCE_DESCRIPTION", default="")
INSTANCE_OPEN_REGISTRATIONS = env.bool("INSTANCE_OPEN_REGISTRATIONS", default=False)
PAGE_VIEW_ANALYTICS_ENABLED = env.bool("PAGE_VIEW_ANALYTICS_ENABLED", default=False)
WEBSUB_HUB_URL = env("WEBSUB_HUB_URL", default="")
FEDERATION_ALLOWLIST_ENABLED = env.bool("FEDERATION_ALLOWLIST_ENABLED", default=False)
INSTANCE_ACTOR_HANDLE = env("INSTANCE_ACTOR_HANDLE", default="instance")

FIELD_ENCRYPTION_KEY = env("FIELD_ENCRYPTION_KEY", default="")

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
    "social_core.backends.open_id_connect.OpenIdConnectAuth",
]

LOGIN_REDIRECT_URL = "/"
ACCOUNT_LOGOUT_REDIRECT_URL = "/"
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_USER_MODEL_EMAIL_FIELD = "email"
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION = True
ACCOUNT_UNIQUE_EMAIL = True
ACCOUNT_ADAPTER = "accounts.adapter.AccountAdapter"
ACCOUNT_FORMS = {"signup": "accounts.forms.SignupForm"}

# --- Staff OIDC login (social-app-django / Pocket ID) ---
SOCIAL_AUTH_OIDC_OIDC_ENDPOINT = env(
    "OIDC_ENDPOINT", default="https://auth.galaxybrain.co"
)
SOCIAL_AUTH_OIDC_KEY = env("OIDC_CLIENT_ID", default="")
SOCIAL_AUTH_OIDC_SECRET = env("OIDC_CLIENT_SECRET", default="")
SOCIAL_AUTH_OIDC_AUTHORIZATION_URL = env("OIDC_AUTHORIZATION_URL", default="")
SOCIAL_AUTH_OIDC_ACCESS_TOKEN_URL = env("OIDC_TOKEN_URL", default="")
SOCIAL_AUTH_OIDC_USERINFO_URL = env("OIDC_USERINFO_URL", default="")
SOCIAL_AUTH_OIDC_JWKS_URI = env("OIDC_JWKS_URL", default="")
SOCIAL_AUTH_OIDC_SCOPE = ["openid", "email", "profile", "groups"]
SOCIAL_AUTH_OIDC_IGNORE_DEFAULT_SCOPE = True
SOCIAL_AUTH_OIDC_GROUPS_KEY = "groups"
SOCIAL_AUTH_OIDC_GROUPS_MISSING_AS_EMPTY = True
SOCIAL_AUTH_OIDC_USE_PKCE = True
SOCIAL_AUTH_TRAILING_SLASH = False
SOCIAL_AUTH_REDIRECT_IS_HTTPS = not DEBUG
SOCIAL_AUTH_SANITIZE_REDIRECTS = True
SOCIAL_AUTH_LOGIN_REDIRECT_URL = "/admin/"
SOCIAL_AUTH_NEW_USER_REDIRECT_URL = "/admin/"
SOCIAL_AUTH_NEW_ASSOCIATION_REDIRECT_URL = "/admin/"
SOCIAL_AUTH_LOGIN_ERROR_URL = "/"
OIDC_ADMIN_GROUPS = [
    group.strip()
    for group in env.list("OIDC_ADMIN_GROUPS", default=["admins"])
    if group.strip()
]
SOCIAL_AUTH_PIPELINE = (
    "social_core.pipeline.social_auth.social_details",
    "social_core.pipeline.social_auth.social_names",
    "social_core.pipeline.social_auth.social_uid",
    "social_core.pipeline.social_auth.auth_allowed",
    "social_core.pipeline.social_auth.social_user",
    "social_core.pipeline.social_auth.associate_by_email",
    "social_core.pipeline.user.get_username",
    "social_core.pipeline.user.create_user",
    "social_core.pipeline.social_auth.associate_user",
    "social_core.pipeline.social_auth.load_extra_data",
    "social_core.pipeline.user.user_details",
    "accounts.oidc.grant_admin",
)

MFA_SUPPORTED_TYPES = ["totp", "webauthn", "recovery_codes"]
MFA_PASSKEY_LOGIN_ENABLED = True
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default=f"noreply@{INSTANCE_DOMAIN}")
_email_backend = env(
    "DJANGO_EMAIL_BACKEND",
    default="django.core.mail.backends.console.EmailBackend",
)
MAILERS = {"default": {"BACKEND": _email_backend}}
if _email_backend == "django.core.mail.backends.smtp.EmailBackend":
    MAILERS["default"]["OPTIONS"] = {
        "host": env("EMAIL_HOST", default="localhost"),
        "port": env.int("EMAIL_PORT", default=25),
        "username": env("EMAIL_HOST_USER", default=""),
        "password": env("EMAIL_HOST_PASSWORD", default=""),
        "use_tls": env.bool("EMAIL_USE_TLS", default=False),
        "use_ssl": env.bool("EMAIL_USE_SSL", default=False),
        "timeout": env.int("EMAIL_TIMEOUT", default=10),
    }

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sitemaps",
    "django.contrib.humanize",
    "allauth",
    "allauth.account",
    "allauth.mfa",
    "social_django",
    "django_tasks_db",
    "core",
    "accounts",
    "actors",
    "comics",
    "media",
    "federation",
    "social",
    "billing",
    "memberships",
    "moderation",
    "feeds",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "social_django.middleware.SocialAuthExceptionMiddleware",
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
                "social.context.notifications",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": env.db(
        "DATABASE_URL",
        default="postgres://panels:panels@localhost:5432/panels",
    )
}

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"
    },
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "uploads"
MEDIA_MAX_UPLOAD_BYTES = env.int("MEDIA_MAX_UPLOAD_BYTES", default=25_000_000)
MEDIA_ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
MEDIA_STORAGE_QUOTA_BYTES = env.int("MEDIA_STORAGE_QUOTA_BYTES", default=10 * 1024**3)
MEDIA_DERIVATIVE_BACKEND = env(
    "MEDIA_DERIVATIVE_BACKEND",
    default="media.derivative_urls.LocalDerivativeBackend",
)
MEDIA_CDN_BASE_URL = env("MEDIA_CDN_BASE_URL", default="")

BILLING_ENABLED = env.bool("BILLING_ENABLED", default=False)
STRIPE_SECRET_KEY = env("STRIPE_SECRET_KEY", default="")
STRIPE_WEBHOOK_SECRET = env("STRIPE_WEBHOOK_SECRET", default="")
BILLING_PRICE_MONTHLY = env("BILLING_PRICE_MONTHLY", default="")
BILLING_PRICE_ANNUAL = env("BILLING_PRICE_ANNUAL", default="")
BILLING_SUCCESS_URL = env("BILLING_SUCCESS_URL", default=f"{INSTANCE_URL}/")
BILLING_CANCEL_URL = env("BILLING_CANCEL_URL", default=f"{INSTANCE_URL}/")
BILLING_PORTAL_RETURN_URL = env("BILLING_PORTAL_RETURN_URL", default=f"{INSTANCE_URL}/")
BILLING_GRACE_DAYS = env.int("BILLING_GRACE_DAYS", default=7)
BILLING_ARCHIVE_AFTER_DAYS = env.int("BILLING_ARCHIVE_AFTER_DAYS", default=90)
BILLING_STORAGE_ADDON_PRICE = env("BILLING_STORAGE_ADDON_PRICE", default="")
BILLING_STORAGE_ADDON_BYTES = env.int(
    "BILLING_STORAGE_ADDON_BYTES", default=10 * 1024**3
)
BILLING_STORAGE_ADDON_MAX_UNITS = env.int(
    "BILLING_STORAGE_ADDON_MAX_UNITS", default=100
)

STORAGES = {
    "default": build_media_storage(
        bucket=env("MEDIA_STORAGE_BUCKET", default=""),
        endpoint_url=env("MEDIA_STORAGE_ENDPOINT_URL", default=""),
        access_key=env("MEDIA_STORAGE_ACCESS_KEY", default=""),
        secret_key=env("MEDIA_STORAGE_SECRET_KEY", default=""),
        region=env("MEDIA_STORAGE_REGION", default="de"),
        custom_domain=env("MEDIA_STORAGE_CUSTOM_DOMAIN", default=""),
    ),
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

TASKS = {
    "default": {
        "BACKEND": "django_tasks_db.DatabaseBackend",
        "QUEUES": ["default"],
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
