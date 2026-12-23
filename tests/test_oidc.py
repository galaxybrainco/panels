from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import override_settings
from social_core.backends.open_id_connect import OpenIdConnectAuth
from social_core.pipeline.social_auth import associate_by_email
from social_core.pipeline.user import create_user, get_username
from social_django.utils import load_strategy

from accounts.oidc import grant_admin

OIDC_CONFIG = {
    "authorization_endpoint": "https://auth.example/authorize",
    "token_endpoint": "https://auth.example/token",
    "userinfo_endpoint": "https://auth.example/userinfo",
    "jwks_uri": "https://auth.example/jwks",
    "issuer": "https://auth.example",
}


def _begin(client, method="get", url="/login/oidc"):
    with (
        override_settings(
            SOCIAL_AUTH_OIDC_KEY="client-id",
            SOCIAL_AUTH_OIDC_SECRET="client-secret",
        ),
        patch.object(OpenIdConnectAuth, "oidc_config", return_value=OIDC_CONFIG),
    ):
        return getattr(client, method)(url)


def _authorize_params(response):
    assert response.status_code == 302
    location = urlparse(response["Location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == (
        "https://auth.example/authorize"
    )
    return {key: values[0] for key, values in parse_qs(location.query).items()}


@pytest.mark.django_db
def test_get_login_oidc_redirects_to_provider(client):
    params = _authorize_params(_begin(client))

    assert params["client_id"] == "client-id"
    assert params["response_type"] == "code"
    assert set(params["scope"].split()) == {
        "openid",
        "email",
        "profile",
        "groups",
    }
    assert params["code_challenge_method"] == "S256"
    assert params["code_challenge"]
    assert params["redirect_uri"].endswith("/complete/oidc")
    assert params["state"]
    assert params["nonce"]


@pytest.mark.django_db
def test_post_login_oidc_redirects_to_provider(client):
    params = _authorize_params(_begin(client, method="post"))

    assert params["client_id"] == "client-id"
    assert params["response_type"] == "code"
    assert params["code_challenge_method"] == "S256"


@pytest.mark.django_db
def test_admin_login_redirects_to_oidc_when_configured(client):
    with override_settings(
        SOCIAL_AUTH_OIDC_KEY="client-id",
        SOCIAL_AUTH_OIDC_SECRET="client-secret",
    ):
        response = client.get("/admin/login/?next=/admin/comics/")

    assert response.status_code == 302
    assert response["Location"] == "/login/oidc?next=%2Fadmin%2Fcomics%2F"


@pytest.mark.django_db
def test_admin_login_renders_form_when_oidc_unconfigured(client):
    response = client.get("/admin/login/")

    assert response.status_code == 200


def test_pipeline_has_email_association_before_admin_grant():
    pipeline = settings.SOCIAL_AUTH_PIPELINE

    assert "social_core.pipeline.social_auth.associate_by_email" in pipeline
    assert "accounts.oidc.grant_admin" in pipeline
    assert pipeline.index("social_core.pipeline.social_auth.associate_by_email") < (
        pipeline.index("social_core.pipeline.user.create_user")
    )
    assert pipeline.index("social_core.pipeline.user.create_user") < pipeline.index(
        "accounts.oidc.grant_admin"
    )


def _backend(groups):
    return SimpleNamespace(get_user_groups=lambda response: groups)


@pytest.mark.django_db
def test_grant_admin_promotes_existing_admin_group_user():
    user = get_user_model().objects.create_user(
        email="staff@example.com", password="pw"
    )
    assert user.is_staff is False
    assert user.is_superuser is False

    grant_admin(_backend(["admins"]), response={"groups": ["admins"]}, user=user)

    user.refresh_from_db()
    assert user.is_staff is True
    assert user.is_superuser is True


@pytest.mark.django_db
def test_grant_admin_leaves_non_admin_user_unchanged():
    user = get_user_model().objects.create_user(
        email="reader@example.com", password="pw"
    )

    grant_admin(_backend(["readers"]), response={"groups": ["readers"]}, user=user)

    user.refresh_from_db()
    assert user.is_staff is False
    assert user.is_superuser is False


@pytest.mark.django_db
def test_grant_admin_promotes_fresh_admin_group_user():
    user = get_user_model().objects.create_user(
        email="fresh@example.com", password="pw"
    )

    grant_admin(_backend(["admins", "readers"]), response={}, user=user)

    user.refresh_from_db()
    assert user.is_staff is True
    assert user.is_superuser is True


@pytest.mark.django_db
def test_grant_admin_respects_configured_group_names():
    user = get_user_model().objects.create_user(email="ops@example.com", password="pw")

    with override_settings(OIDC_ADMIN_GROUPS=["ops"]):
        grant_admin(_backend(["ops"]), response={"groups": ["ops"]}, user=user)

    user.refresh_from_db()
    assert user.is_staff is True
    assert user.is_superuser is True


@pytest.mark.django_db
def test_associate_by_email_adopts_existing_user():
    existing = get_user_model().objects.create_user(
        email="existing@example.com", password="pw"
    )
    strategy = load_strategy()
    backend = OpenIdConnectAuth(
        strategy, redirect_uri="https://testserver/complete/oidc"
    )

    result = associate_by_email(
        backend=backend, details={"email": "existing@example.com"}
    )

    assert result is not None
    assert result["user"].pk == existing.pk
    assert result["is_new"] is False


@pytest.mark.django_db
def test_create_user_works_with_email_only_user_model():
    strategy = load_strategy()
    backend = OpenIdConnectAuth(
        strategy, redirect_uri="https://testserver/complete/oidc"
    )
    details = {
        "email": "new-oidc@example.com",
        "username": "new-oidc@example.com",
        "first_name": "New",
        "last_name": "User",
    }

    username_result = get_username(strategy=strategy, details=details, backend=backend)
    result = create_user(
        strategy=strategy,
        details=details,
        backend=backend,
        **username_result,
    )

    assert result is not None
    assert result["is_new"] is True
    user = result["user"]
    assert user.email == "new-oidc@example.com"
    assert user.is_staff is False
    assert user.is_superuser is False
    assert get_user_model().objects.filter(email="new-oidc@example.com").exists()
