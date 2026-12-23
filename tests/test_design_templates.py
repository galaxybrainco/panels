from pathlib import Path

import pytest
from django.urls import reverse

from federation.activitypub import Audience
from media.services import add_media
from tests.media_support import upload
from tests.studio_support import comic_form_data
from tests.test_reader import _publish, _reader, _scene, _user

STATIC_CSS = Path(__file__).resolve().parent.parent / "static" / "css" / "reader.css"


@pytest.fixture(autouse=True)
def media_root(tmp_path, settings):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def scene():
    owner, comic, first, _, p1, p2, _ = _scene()
    _publish(p1, p2)
    add_media(owner, p1, upload(), alt_text="Panel one")
    add_media(owner, p2, upload(), alt_text="Panel two")
    return owner, comic, first, p1


@pytest.fixture
def css_text():
    return STATIC_CSS.read_text(encoding="utf-8")


def test_stylesheet_is_local_and_editorial_ink(css_text):
    assert "http://" not in css_text
    assert "https://" not in css_text
    assert "@import" not in css_text
    assert "url(" not in css_text
    for token in (
        "--paper",
        "--surface",
        "--ink",
        "--muted",
        "--accent",
        "--font-display",
        "--font-ui",
        "prefers-color-scheme: dark",
        "prefers-reduced-motion",
    ):
        assert token in css_text
    for selector in (
        ".site-header",
        ".site-brand",
        ".nav-link",
        ".btn",
        ".btn-primary",
        ".card",
        ".comic-card",
        ".comic-card-cover-fallback",
        ".form-field",
        ".form-help",
        ".messages",
        ".notice-warning",
        ".studio-shell",
        ".quota-meter",
        ".data-table",
        ".reader-images",
        ".reader-nav",
        ".pagination",
        ".empty-state",
    ):
        assert selector in css_text


@pytest.mark.django_db
def test_public_pages_include_stylesheet_and_shared_header(client, scene):
    owner, comic, first, p1 = scene
    discover = client.get(reverse("discover"))
    home = client.get(reverse("comic-home", args=[comic.slug]))
    archive = client.get(reverse("series-archive", args=[comic.slug, first.slug]))
    reader = client.get(_reader(p1))
    login = client.get(reverse("account_login"))

    _, gated_comic, _, _, gated_page, _, _ = _scene(audience=Audience.MEMBERS)
    _publish(gated_page)
    client.force_login(_user())
    gated = client.get(_reader(gated_page))
    assert gated.status_code == 403
    client.logout()

    for name, response in [
        ("discover", discover),
        ("comic-home", home),
        ("series-archive", archive),
        ("reader", reader),
        ("gated", gated),
        ("login", login),
    ]:
        assert response.status_code in (200, 403), name
        content = response.content
        assert b"css/reader.css" in content, name
        assert b'class="site-brand"' in content, name
        assert b"Panels" in content, name
        assert b"Skip to content" in content, name
        assert b'id="main"' in content, name
        assert b'class="site-header"' in content, name

    anonymous = discover.content
    assert reverse("account_login").encode() in anonymous
    assert reverse("account_signup").encode() in anonymous
    assert reverse("studio-home").encode() not in anonymous
    assert b"Sign out" not in anonymous

    assert b'href="/discover"' in home.content
    assert b"Read latest" in home.content
    assert b'id="reader"' in reader.content
    assert b'class="reader-images"' in reader.content
    assert b"data-nav=" in reader.content
    assert b"Members only" in gated.content
    assert b'id="reader"' not in gated.content


@pytest.mark.django_db
def test_authenticated_header_includes_studio_and_signout_form(client, scene):
    owner, comic, _, _ = scene
    client.force_login(owner)
    response = client.get(reverse("comic-home", args=[comic.slug]))
    content = response.content
    assert response.status_code == 200
    assert reverse("studio-home").encode() in content
    assert reverse("feed").encode() in content
    assert reverse("notifications").encode() in content
    assert reverse("account_logout").encode() in content
    assert b"Sign out" in content
    assert b"Creator dashboard" in content
    assert reverse("studio-comic", args=[comic.slug]).encode() in content
    assert b"Creator studio" in content
    assert reverse("account_login").encode() not in content


@pytest.mark.django_db
def test_non_collaborators_do_not_see_studio_link_on_comic_home(client, scene):
    _, comic, _, _ = scene
    client.force_login(_user())
    content = client.get(reverse("comic-home", args=[comic.slug])).content
    assert reverse("studio-home").encode() in content
    assert reverse("studio-comic", args=[comic.slug]).encode() not in content
    assert b"Creator studio" not in content


@pytest.mark.django_db
def test_studio_flash_messages_render_in_base_layout(client, scene):
    owner, comic, _, _ = scene
    client.force_login(owner)
    response = client.post(
        reverse("studio-comic-settings", args=[comic.slug]),
        comic_form_data(title="Renamed Comic"),
        follow=True,
    )
    assert response.status_code == 200
    content = response.content
    assert b'class="messages"' in content
    assert b"Comic settings saved." in content
    assert b"message-success" in content
    assert b'class="site-brand"' in content
    assert b"css/reader.css" in content


@pytest.mark.django_db
def test_auth_pages_keep_allauth_account_navigation_and_styles(client):
    page = client.get(reverse("account_login"))
    assert page.status_code == 200
    assert b"css/reader.css" in page.content
    assert reverse("account_signup").encode() in page.content
    assert b"Sign in" in page.content
    assert b'class="site-main auth-main"' in page.content

    owner, *_ = _scene()
    client.force_login(owner)
    response = client.get(reverse("account_email"))
    assert response.status_code == 200
    assert b"css/reader.css" in response.content
    assert b"Two-factor" in response.content
    assert b"Sign out" in response.content
