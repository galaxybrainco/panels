from urllib.parse import urlencode

from django.conf import settings
from django.contrib import admin
from django.contrib.auth import REDIRECT_FIELD_NAME
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from social_core.actions import do_auth
from social_django.utils import psa
from social_django.views import auth as social_auth_view


@psa("social:complete")
def _oidc_begin(request, backend):
    if request.method == "POST":
        return social_auth_view(request, backend)
    return do_auth(
        request.backend, redirect_name=REDIRECT_FIELD_NAME, user=request.user
    )


@never_cache
@require_http_methods(["GET", "POST"])
def oidc_begin(request):
    return _oidc_begin(request, "oidc")


def admin_login(request):
    if not (settings.SOCIAL_AUTH_OIDC_KEY and settings.SOCIAL_AUTH_OIDC_SECRET):
        return admin.site.login(request)
    next_url = request.GET.get("next") or "/admin/"
    if not url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        next_url = "/admin/"
    begin_url = reverse("social:begin", args=["oidc"])
    return redirect(f"{begin_url}?{urlencode({'next': next_url})}")


def grant_admin(backend, response=None, user=None, *args, **kwargs):
    if user is None:
        return None
    groups = set(backend.get_user_groups(response or {}) or [])
    if not groups.intersection(settings.OIDC_ADMIN_GROUPS):
        return None
    fields = []
    if not user.is_staff:
        user.is_staff = True
        fields.append("is_staff")
    if not user.is_superuser:
        user.is_superuser = True
        fields.append("is_superuser")
    if fields:
        user.save(update_fields=fields)
    return None
