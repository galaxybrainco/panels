import pytest
from django.contrib.auth import get_user_model
from django.core.files.storage import default_storage
from django.urls import reverse

from comics.models import PageStatus, QuoteRequest
from comics.services import create_comic, create_page, create_series
from media.services import add_media
from tests.media_support import upload
from tests.studio_support import make_comic


def _admin(email="admin@example.com"):
    return get_user_model().objects.create_superuser(email=email, password="x")


def _action(client, url, action, pages):
    return client.post(
        url,
        {"action": action, "_selected_action": [str(page.id) for page in pages]},
        follow=True,
    )


@pytest.mark.django_db
def test_admin_changelists_and_change_pages_render(client):
    owner, comic, series = make_comic()
    second_series = create_series(owner, comic, "Second Series")
    page_one = create_page(owner, series, title="Page One")
    create_page(owner, second_series, title="Page Two")
    media = add_media(owner, page_one, upload(), alt_text="A panel")
    comic.set_tags(["Fantasy", "Sci Fi"])
    QuoteRequest.objects.create(
        page=page_one,
        actor=comic.actor,
        quote_id="https://remote.example/quote/1",
    )
    admin_user = _admin()
    client.force_login(admin_user)

    changelists = [
        "admin:comics_comic_changelist",
        "admin:comics_series_changelist",
        "admin:comics_page_changelist",
        "admin:media_media_changelist",
        "admin:comics_comicrole_changelist",
        "admin:comics_tag_changelist",
        "admin:comics_quoterequest_changelist",
    ]
    for url_name in changelists:
        response = client.get(reverse(url_name))
        assert response.status_code == 200, url_name

    changes = [
        ("admin:comics_comic_change", [comic.id]),
        ("admin:comics_series_change", [series.id]),
        ("admin:comics_page_change", [page_one.id]),
        ("admin:media_media_change", [media.id]),
    ]
    for url_name, args in changes:
        response = client.get(reverse(url_name, args=args))
        assert response.status_code == 200, url_name

    comic_change = client.get(reverse("admin:comics_comic_change", args=[comic.id]))
    assert comic_change.content.count(b"Second Series") >= 1
    assert (
        b"A panel"
        in client.get(reverse("admin:media_media_change", args=[media.id])).content
    )

    client.logout()
    assert client.get(reverse("admin:comics_comic_changelist")).status_code == 302


@pytest.mark.django_db
def test_admin_add_and_delete_permissions(client):
    owner, comic, series = make_comic()
    page = create_page(owner, series)
    client.force_login(_admin())

    assert client.get(reverse("admin:comics_comic_add")).status_code == 403
    assert client.get(reverse("admin:comics_page_add")).status_code == 403
    assert client.get(reverse("admin:media_media_add")).status_code == 403
    assert (
        client.get(reverse("admin:comics_comic_delete", args=[comic.id])).status_code
        == 403
    )
    assert (
        client.get(reverse("admin:comics_page_delete", args=[page.id])).status_code
        == 403
    )
    assert client.get(reverse("admin:comics_quoterequest_add")).status_code == 403


@pytest.mark.django_db
def test_page_admin_publish_and_unpublish_actions_use_services(client):
    staff_owner = _admin("owner-admin@example.com")
    comic = create_comic(staff_owner, "staffcomic", "Staff Comic")
    series = create_series(staff_owner, comic, "Main Story")
    page = create_page(staff_owner, series, title="Ready Page")
    add_media(staff_owner, page, upload(), alt_text="A panel")
    other_admin = _admin("other-admin@example.com")
    changelist = reverse("admin:comics_page_changelist")

    client.force_login(other_admin)
    response = _action(client, changelist, "publish_selected", [page])
    assert response.status_code == 200
    assert b"Could not publish" in response.content
    assert b"cannot publish" in response.content
    page.refresh_from_db()
    assert page.status == PageStatus.DRAFT

    client.force_login(staff_owner)
    response = _action(client, changelist, "publish_selected", [page])
    assert response.status_code == 200
    assert b"Published 1 page." in response.content
    page.refresh_from_db()
    assert page.status == PageStatus.PUBLISHED
    assert page.ap_id == f"http://testserver/pages/{page.id}"

    client.force_login(other_admin)
    response = _action(client, changelist, "unpublish_selected", [page])
    assert response.status_code == 200
    assert b"Could not unpublish" in response.content
    page.refresh_from_db()
    assert page.status == PageStatus.PUBLISHED

    client.force_login(staff_owner)
    response = _action(client, changelist, "unpublish_selected", [page])
    assert response.status_code == 200
    assert b"Unpublished 1 page." in response.content
    page.refresh_from_db()
    assert page.status == PageStatus.DRAFT
    assert page.published_at is None
    assert page.ap_id == f"http://testserver/pages/{page.id}"


@pytest.mark.django_db
def test_page_admin_publish_action_reports_gate_failures(client):
    staff_owner = _admin("owner-admin@example.com")
    comic = create_comic(staff_owner, "staffcomic", "Staff Comic")
    series = create_series(staff_owner, comic, "Main Story")
    page = create_page(staff_owner, series, title="Empty Page")
    client.force_login(staff_owner)
    response = _action(
        client, reverse("admin:comics_page_changelist"), "publish_selected", [page]
    )
    assert b"Could not publish" in response.content
    assert b"Add at least one image" in response.content
    page.refresh_from_db()
    assert page.status == PageStatus.DRAFT


@pytest.mark.django_db
def test_media_admin_edit_alt_text_and_delete_removes_file(client, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    owner, comic, series = make_comic()
    page = create_page(owner, series, title="Page")
    media = add_media(owner, page, upload(), alt_text="Old alt")
    name = media.original.name
    assert default_storage.exists(name)
    client.force_login(_admin())

    change_url = reverse("admin:media_media_change", args=[media.id])
    response = client.post(
        change_url,
        {"position": media.position, "alt_text": "New alt"},
        follow=True,
    )
    assert response.status_code == 200
    media.refresh_from_db()
    assert media.alt_text == "New alt"

    delete_url = reverse("admin:media_media_delete", args=[media.id])
    assert client.get(delete_url).status_code == 200
    response = client.post(delete_url, {"post": "yes"}, follow=True)
    assert response.status_code == 200
    from media.models import Media

    assert not Media.objects.filter(pk=media.id).exists()
    assert not default_storage.exists(name)


@pytest.mark.django_db
def test_media_admin_delete_queryset_removes_files(client, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    owner, comic, series = make_comic()
    page = create_page(owner, series, title="Page")
    first = add_media(owner, page, upload(), alt_text="One")
    second = add_media(owner, page, upload(), alt_text="Two")
    names = [first.original.name, second.original.name]
    client.force_login(_admin())

    response = client.post(
        reverse("admin:media_media_changelist"),
        {
            "action": "delete_selected",
            "_selected_action": [str(first.id), str(second.id)],
            "post": "yes",
        },
        follow=True,
    )
    assert response.status_code == 200
    from media.models import Media

    assert not Media.objects.filter(pk__in=[first.id, second.id]).exists()
    for name in names:
        assert not default_storage.exists(name)
