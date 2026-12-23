from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

from accounts import oidc
from accounts import views as account_views
from config.health import healthz

urlpatterns = [
    path("login/oidc", oidc.oidc_begin),
    path("", include("social_django.urls", namespace="social")),
    path("admin/login/", oidc.admin_login, name="admin_oidc_login"),
    path("admin/", admin.site.urls),
    path(
        "accounts/signup/",
        account_views.SignupView.as_view(),
        name="account_signup",
    ),
    path("accounts/", include("allauth.urls")),
    path("healthz", healthz, name="healthz"),
    path(
        "",
        RedirectView.as_view(pattern_name="discover", permanent=False),
        name="home",
    ),
    path("", include("federation.urls")),
    path("", include("actors.urls")),
    path("", include("feeds.urls")),
    path("", include("comics.urls")),
    path("", include("social.urls")),
    path("", include("memberships.urls")),
    path("", include("billing.urls")),
    path("", include("moderation.urls")),
]
