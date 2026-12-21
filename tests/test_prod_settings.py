import importlib

import pytest
from django.core import mail
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings


def _reload_prod(
    monkeypatch,
    *,
    secret_key,
    allowed_hosts="example.com",
    instance_url="https://panels.test",
    field_encryption_key="MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=",
    email_backend="django.core.mail.backends.smtp.EmailBackend",
    media_bucket="panels-media",
    media_endpoint="https://ny-s3.storage.bunnycdn.com",
    media_access_key="media-access",
    media_credential="media-secret",
    **extra,
):
    monkeypatch.setenv("DJANGO_SECRET_KEY", secret_key)
    monkeypatch.setenv("DJANGO_ALLOWED_HOSTS", allowed_hosts)
    monkeypatch.setenv("INSTANCE_URL", instance_url)
    monkeypatch.setenv("FIELD_ENCRYPTION_KEY", field_encryption_key)
    monkeypatch.setenv("DJANGO_EMAIL_BACKEND", email_backend)
    monkeypatch.setenv("MEDIA_STORAGE_BUCKET", media_bucket)
    monkeypatch.setenv("MEDIA_STORAGE_ENDPOINT_URL", media_endpoint)
    monkeypatch.setenv("MEDIA_STORAGE_ACCESS_KEY", media_access_key)
    monkeypatch.setenv("MEDIA_STORAGE_SECRET_KEY", media_credential)
    for key, value in extra.items():
        monkeypatch.setenv(key, value)
    import config.settings.base as base

    importlib.reload(base)
    return importlib.reload(importlib.import_module("config.settings.prod"))


def test_prod_settings_require_secret_key(monkeypatch):
    with pytest.raises(ImproperlyConfigured, match="DJANGO_SECRET_KEY"):
        _reload_prod(monkeypatch, secret_key="")


def test_prod_settings_reject_dev_placeholder_secret(monkeypatch):
    with pytest.raises(ImproperlyConfigured, match="DJANGO_SECRET_KEY"):
        _reload_prod(monkeypatch, secret_key="dev-only-change-me")


def test_prod_settings_reject_short_secret(monkeypatch):
    with pytest.raises(ImproperlyConfigured, match="DJANGO_SECRET_KEY"):
        _reload_prod(monkeypatch, secret_key="short")


def test_prod_settings_accept_strong_secret(monkeypatch):
    strong = "s" * 50
    settings = _reload_prod(monkeypatch, secret_key=strong)
    assert settings.SECRET_KEY == strong


def test_prod_settings_require_https_instance_url(monkeypatch):
    with pytest.raises(ImproperlyConfigured, match="INSTANCE_URL"):
        _reload_prod(
            monkeypatch, secret_key="s" * 50, instance_url="http://panels.test"
        )


def test_prod_settings_require_field_encryption_key(monkeypatch):
    with pytest.raises(ImproperlyConfigured, match="FIELD_ENCRYPTION_KEY"):
        _reload_prod(monkeypatch, secret_key="s" * 50, field_encryption_key="")


def test_prod_settings_harden_transport_and_cookies(monkeypatch):
    settings = _reload_prod(monkeypatch, secret_key="s" * 50)
    assert settings.SECURE_SSL_REDIRECT is True
    assert settings.SESSION_COOKIE_SECURE is True
    assert settings.CSRF_COOKIE_SECURE is True
    assert settings.SECURE_HSTS_SECONDS >= 31536000
    assert settings.SECURE_HSTS_INCLUDE_SUBDOMAINS is True
    assert settings.SECURE_PROXY_SSL_HEADER == ("HTTP_X_FORWARDED_PROTO", "https")


def test_prod_settings_reject_dev_email_backend(monkeypatch):
    with pytest.raises(ImproperlyConfigured, match="DJANGO_EMAIL_BACKEND"):
        _reload_prod(
            monkeypatch,
            secret_key="s" * 50,
            email_backend="django.core.mail.backends.console.EmailBackend",
        )


def test_prod_settings_use_a_shared_cache(monkeypatch):
    settings = _reload_prod(monkeypatch, secret_key="s" * 50)
    assert settings.CACHES["default"]["BACKEND"] == (
        "django.core.cache.backends.db.DatabaseCache"
    )


def test_prod_settings_require_remote_media_storage(monkeypatch):
    with pytest.raises(ImproperlyConfigured, match="MEDIA_STORAGE_BUCKET"):
        _reload_prod(monkeypatch, secret_key="s" * 50, media_bucket="")


def test_prod_settings_read_postmark_smtp_settings(monkeypatch):
    settings = _reload_prod(
        monkeypatch,
        secret_key="s" * 50,
        EMAIL_HOST="smtp.postmarkapp.com",
        EMAIL_PORT="587",
        EMAIL_HOST_USER="server-token",
        EMAIL_HOST_PASSWORD="server-token",
        EMAIL_USE_TLS="True",
    )

    assert settings.MAILERS["default"]["OPTIONS"] == {
        "host": "smtp.postmarkapp.com",
        "port": 587,
        "username": "server-token",
        "password": "server-token",
        "use_tls": True,
        "use_ssl": False,
        "timeout": 10,
    }


def test_postmark_mailer_accepts_options(monkeypatch):
    settings = _reload_prod(
        monkeypatch,
        secret_key="s" * 50,
        EMAIL_HOST="smtp.postmarkapp.com",
        EMAIL_PORT="587",
        EMAIL_HOST_USER="server-token",
        EMAIL_HOST_PASSWORD="server-token",
        EMAIL_USE_TLS="True",
    )

    with override_settings(MAILERS=settings.MAILERS):
        connection = mail.mailers.default

    assert connection.host == "smtp.postmarkapp.com"
    assert connection.port == 587
    assert connection.username == "server-token"
    assert connection.password == "server-token"
    assert connection.use_tls is True
