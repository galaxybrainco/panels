from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse

from actors.services import create_local_actor
from billing.models import ComicPlan, PlanStatus
from comics.models import Comic, ComicRole, ContentRating, FederationMode, Tag
from comics.services import (
    create_page,
    create_series,
    update_comic,
    update_series,
)
from federation.activitypub import Audience
from media.services import add_media
from moderation import accounts
from tests.media_support import upload
from tests.studio_support import (
    add_role,
    comic_form_data,
    make_comic,
    make_user,
    message_texts,
)


@pytest.mark.django_db
def test_studio_requires_login(client):
    owner, comic, _ = make_comic()
    urls = [
        reverse("studio-home"),
        reverse("studio-comic", args=[comic.slug]),
        reverse("studio-comic-create"),
        reverse("studio-comic-settings", args=[comic.slug]),
        reverse("studio-series-create", args=[comic.slug]),
        reverse("studio-collaborators", args=[comic.slug]),
    ]
    for url in urls:
        response = client.get(url)
        assert response.status_code == 302
        assert "/accounts/login/" in response["Location"]


@pytest.mark.django_db
def test_studio_home_lists_only_users_comics_with_role_counts(client):
    owner, comic, series = make_comic()
    page = create_page(owner, series, title="One")
    from django.utils import timezone

    from comics.models import PageStatus

    page.status = PageStatus.PUBLISHED
    page.published_at = timezone.now()
    page.save(update_fields=["status", "published_at"])

    editor = make_user("editor@example.com")
    add_role(comic, editor, ComicRole.Role.EDITOR)
    _, other_comic, _ = make_comic(
        make_user("other@example.com"), slug="othercomic", title="Other Comic"
    )

    client.force_login(editor)
    response = client.get(reverse("studio-home"))
    assert response.status_code == 200
    content = response.content.decode()
    assert comic.title in content
    assert "Editor" in content
    assert "1 series · 1 pages · 1 published" in content
    assert other_comic.title not in content

    outsider = make_user("outsider@example.com")
    client.force_login(outsider)
    response = client.get(reverse("studio-home"))
    assert response.status_code == 200
    assert b"No comics yet" in response.content
    assert b"New comic" in response.content


@pytest.mark.django_db
def test_non_members_get_403_on_comic_studio_routes(client):
    owner, comic, series = make_comic()
    page = create_page(owner, series)
    outsider = make_user("outsider@example.com")
    client.force_login(outsider)
    urls = [
        reverse("studio-comic", args=[comic.slug]),
        reverse("studio-comic-settings", args=[comic.slug]),
        reverse("studio-series-create", args=[comic.slug]),
        reverse("studio-series-edit", args=[comic.slug, series.slug]),
        reverse("studio-series-pages", args=[comic.slug, series.slug]),
        reverse("studio-page-create", args=[comic.slug, series.slug]),
        reverse("studio-page-edit", args=[comic.slug, page.id]),
        reverse("studio-collaborators", args=[comic.slug]),
    ]
    for url in urls:
        assert client.get(url).status_code == 403


@pytest.mark.django_db
def test_comic_create_creates_owner_actor_and_tags(client):
    user = make_user("creator@example.com")
    client.force_login(user)
    get_response = client.get(reverse("studio-comic-create"))
    assert get_response.status_code == 200
    assert b"Comic handle" in get_response.content

    response = client.post(
        reverse("studio-comic-create"),
        comic_form_data(
            handle="mycomic",
            title="My Comic",
            description="About it",
            content_rating="teen",
            default_audience="unlisted",
            default_federation="local_only",
            tag_names="fantasy, comedy, Sci Fi, sci-fi",
        ),
        follow=True,
    )
    assert response.redirect_chain[-1][0] == reverse("studio-comic", args=["mycomic"])
    comic = Comic.objects.get(slug="mycomic")
    assert comic.actor.handle == "mycomic"
    assert comic.actor.name == "My Comic"
    assert comic.actor.summary == "About it"
    assert comic.content_rating == ContentRating.TEEN
    assert comic.default_audience == Audience.UNLISTED
    assert comic.default_federation == FederationMode.LOCAL_ONLY
    assert ComicRole.objects.get(comic=comic, user=user).role == ComicRole.Role.OWNER
    assert sorted(comic.tags.values_list("name", flat=True)) == [
        "Sci Fi",
        "comedy",
        "fantasy",
    ]
    assert any("Comic created." in text for text in message_texts(response))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "handle,error_fragment",
    [
        ("bad-handle", "lowercase letters"),
        ("ab", "lowercase letters"),
        ("instance", "reserved"),
        ("takencomic", "already taken"),
    ],
)
def test_comic_create_rejects_invalid_or_taken_handles(client, handle, error_fragment):
    if handle == "takencomic":
        make_comic(make_user("existing@example.com"), slug="takencomic")
    user = make_user("creator@example.com")
    client.force_login(user)
    response = client.post(
        reverse("studio-comic-create"),
        comic_form_data(handle=handle, title="New"),
    )
    assert response.status_code == 200
    errors = response.context["form"].errors
    assert "handle" in errors
    assert error_fragment in " ".join(errors["handle"]).lower()
    assert Comic.objects.filter(slug=handle).count() == (
        1 if handle == "takencomic" else 0
    )


@pytest.mark.django_db
def test_comic_create_rejects_handle_used_by_users_personal_actor(client):
    user = make_user("creator@example.com")
    create_local_actor("creator", user=user)
    client.force_login(user)
    response = client.post(
        reverse("studio-comic-create"),
        comic_form_data(handle="creator", title="New"),
    )
    assert response.status_code == 200
    assert "handle" in response.context["form"].errors
    assert "already taken" in " ".join(response.context["form"].errors["handle"])
    assert not Comic.objects.filter(slug="creator").exists()


@pytest.mark.django_db
def test_comic_create_rejects_too_many_tags(client):
    user = make_user("creator@example.com")
    client.force_login(user)
    response = client.post(
        reverse("studio-comic-create"),
        comic_form_data(
            handle="tagtastic",
            title="Tags",
            tag_names=", ".join(f"tag{index}" for index in range(21)),
        ),
    )
    assert response.status_code == 200
    assert "tag_names" in response.context["form"].errors
    assert not Comic.objects.filter(slug="tagtastic").exists()


def _blocked_user():
    user = make_user("blocked@example.com")
    actor = create_local_actor(f"blocked{uuid4().hex[:6]}", user=user)
    staff = make_user("staff@example.com", is_staff=True)
    accounts.apply_account_action(actor, staff, "suspend", reason="test")
    return user


@pytest.mark.django_db
def test_blocked_account_cannot_create_comics(client):
    user = _blocked_user()
    client.force_login(user)
    home = client.get(reverse("studio-home"))
    assert home.status_code == 200
    assert b"cannot create new comics right now" in home.content
    assert b"studio/comics/new/" not in home.content
    assert client.get(reverse("studio-comic-create")).status_code == 403
    assert (
        client.post(
            reverse("studio-comic-create"),
            comic_form_data(handle="blockedcomic", title="Blocked"),
        ).status_code
        == 403
    )


@pytest.mark.django_db
def test_owner_updates_comic_settings_and_actor_profile(client):
    owner, comic, _ = make_comic()
    tag = Tag.objects.create(name="Sci Fi", slug="sci-fi")
    client.force_login(owner)
    get_response = client.get(reverse("studio-comic-settings", args=[comic.slug]))
    assert get_response.status_code == 200
    assert b"Comic settings" in get_response.content

    response = client.post(
        reverse("studio-comic-settings", args=[comic.slug]),
        comic_form_data(
            title="Renamed Comic",
            description="A new description",
            content_rating="teen",
            default_audience="followers_only",
            default_federation="local_only",
            tag_names="sci-fi, New Tag",
            slug="hacked",
            featured="on",
            payment_links="[]",
        ),
        follow=True,
    )
    assert response.status_code == 200
    comic.refresh_from_db()
    comic.actor.refresh_from_db()
    assert comic.title == "Renamed Comic"
    assert comic.description == "A new description"
    assert comic.actor.name == "Renamed Comic"
    assert comic.actor.summary == "A new description"
    assert comic.content_rating == ContentRating.TEEN
    assert comic.default_audience == Audience.FOLLOWERS_ONLY
    assert comic.default_federation == FederationMode.LOCAL_ONLY
    assert comic.slug == "lunarbaboon"
    assert comic.featured is False
    assert list(comic.tags.order_by("name").values_list("name", flat=True)) == [
        "New Tag",
        "Sci Fi",
    ]
    assert comic.tags.get(slug="sci-fi") == tag
    assert any("Comic settings saved." in text for text in message_texts(response))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "role",
    [ComicRole.Role.EDITOR, ComicRole.Role.CONTRIBUTOR, ComicRole.Role.MODERATOR],
)
def test_only_owner_can_access_comic_settings(client, role):
    owner, comic, _ = make_comic()
    member = make_user("member@example.com")
    add_role(comic, member, role)
    client.force_login(member)
    url = reverse("studio-comic-settings", args=[comic.slug])
    assert client.get(url).status_code == 403
    assert (
        client.post(url, comic_form_data(title="Hijacked", slug="hijack")).status_code
        == 403
    )
    comic.refresh_from_db()
    assert comic.title == "Lunar Baboon"
    assert comic.slug == "lunarbaboon"


@pytest.mark.django_db
def test_editor_can_create_and_edit_series_contributor_cannot(client):
    owner, comic, _ = make_comic()
    editor = make_user("editor@example.com")
    contributor = make_user("contributor@example.com")
    add_role(comic, editor, ComicRole.Role.EDITOR)
    add_role(comic, contributor, ComicRole.Role.CONTRIBUTOR)

    client.force_login(editor)
    create_url = reverse("studio-series-create", args=[comic.slug])
    assert client.get(create_url).status_code == 200
    response = client.post(
        create_url,
        {"title": "Side Story", "slug": "", "description": "A side tale"},
        follow=True,
    )
    assert response.status_code == 200
    series = comic.series.get(slug="side-story")
    assert series.title == "Side Story"
    assert series.description == "A side tale"
    assert series.position == 2

    edit_url = reverse("studio-series-edit", args=[comic.slug, series.slug])
    get_response = client.get(edit_url)
    assert get_response.status_code == 200
    assert get_response.context["form"].fields["slug"].disabled is True

    response = client.post(
        edit_url,
        {"title": "Side Story Renamed", "slug": "other-slug", "description": "New"},
        follow=True,
    )
    assert response.status_code == 200
    series.refresh_from_db()
    assert series.title == "Side Story Renamed"
    assert series.description == "New"
    assert series.slug == "side-story"

    client.force_login(contributor)
    assert client.get(create_url).status_code == 403
    assert (
        client.post(
            create_url, {"title": "Nope", "slug": "", "description": ""}
        ).status_code
        == 403
    )
    assert client.get(edit_url).status_code == 403
    assert (
        client.post(
            edit_url, {"title": "Hijack", "slug": "", "description": ""}
        ).status_code
        == 403
    )
    series.refresh_from_db()
    assert series.title == "Side Story Renamed"


@pytest.mark.django_db
def test_series_create_duplicate_slug_shows_form_error(client):
    owner, comic, _ = make_comic()
    client.force_login(owner)
    response = client.post(
        reverse("studio-series-create", args=[comic.slug]),
        {"title": "Main Story", "slug": "main-story", "description": ""},
    )
    assert response.status_code == 200
    assert "slug" in response.context["form"].errors
    assert comic.series.count() == 1


@pytest.mark.django_db
def test_contributor_can_browse_series_pages_but_gets_read_only(client):
    owner, comic, series = make_comic()
    page = create_page(owner, series, title="Draft One")
    contributor = make_user("contributor@example.com")
    add_role(comic, contributor, ComicRole.Role.CONTRIBUTOR)
    client.force_login(contributor)
    url = reverse("studio-series-pages", args=[comic.slug, series.slug])
    response = client.get(url)
    assert response.status_code == 200
    assert b"Draft One" in response.content
    assert b"Add page" in response.content
    assert reverse("studio-page-edit", args=[comic.slug, page.id]).encode() in (
        response.content
    )
    assert (
        browser_link_count(response.content, "studio-page-edit", comic.slug, page.id)
        == 1
    )


def browser_link_count(content, name, *args):
    from django.urls import reverse

    return content.count(reverse(name, args=args).encode())


@pytest.mark.django_db
def test_series_pages_paginates_fifty_per_page(client):
    owner, comic, series = make_comic()
    for index in range(51):
        create_page(owner, series, title=f"Page {index}")
    client.force_login(owner)
    url = reverse("studio-series-pages", args=[comic.slug, series.slug])
    first = client.get(url)
    assert first.status_code == 200
    assert b"Page 1 of 2" in first.content
    assert b"Page 0" in first.content
    assert b"Page 50" not in first.content
    second = client.get(url + "?page=2")
    assert b"Page 50" in second.content


@pytest.mark.django_db
def test_hub_actions_reflect_role(client):
    owner, comic, series = make_comic()
    editor = make_user("editor@example.com")
    add_role(comic, editor, ComicRole.Role.EDITOR)
    contributor = make_user("contributor@example.com")
    add_role(comic, contributor, ComicRole.Role.CONTRIBUTOR)
    moderator = make_user("moderator@example.com")
    add_role(comic, moderator, ComicRole.Role.MODERATOR)
    url = reverse("studio-comic", args=[comic.slug])

    client.force_login(owner)
    owner_content = client.get(url).content
    assert b"Edit series" in owner_content
    assert b"Add page" in owner_content
    assert b"New series" in owner_content
    assert b"Settings" in owner_content
    assert b"Collaborators" in owner_content

    client.force_login(editor)
    editor_content = client.get(url).content
    assert b"Edit series" in editor_content
    assert b"Add page" in editor_content
    assert b"New series" in editor_content
    assert b"Settings" not in editor_content
    assert b"Collaborators" not in editor_content

    client.force_login(contributor)
    contributor_content = client.get(url).content
    assert b"Add page" in contributor_content
    assert b"Edit series" not in contributor_content
    assert b"New series" not in contributor_content
    assert b"Settings" not in contributor_content

    client.force_login(moderator)
    moderator_content = client.get(url).content
    assert b"Add page" not in moderator_content
    assert b"New series" not in moderator_content
    assert b"Dashboard" in moderator_content


@pytest.mark.django_db
@pytest.mark.parametrize("status", [PlanStatus.FROZEN, PlanStatus.ARCHIVED])
def test_frozen_or_archived_plan_blocks_only_new_uploads(
    client, settings, tmp_path, status
):
    settings.MEDIA_ROOT = tmp_path
    owner, comic, series = make_comic()
    page_with_media = create_page(owner, series, title="Has Media")
    add_media(owner, page_with_media, upload(), alt_text="A panel")
    page_to_publish = create_page(owner, series, title="To Publish")
    add_media(owner, page_to_publish, upload(), alt_text="Another panel")
    page_to_schedule = create_page(owner, series, title="To Schedule")
    add_media(owner, page_to_schedule, upload(), alt_text="Third panel")
    ComicPlan.objects.create(comic=comic, status=status, quota_bytes=1000)

    client.force_login(owner)
    hub = client.get(reverse("studio-comic", args=[comic.slug]))
    assert hub.status_code == 200
    assert b"uploads are paused" in hub.content.lower()

    settings_url = reverse("studio-comic-settings", args=[comic.slug])
    assert client.get(settings_url).status_code == 200
    response = client.post(
        settings_url, comic_form_data(title="Still Editable"), follow=True
    )
    assert response.status_code == 200
    comic.refresh_from_db()
    assert comic.title == "Still Editable"

    response = client.post(
        reverse("studio-series-create", args=[comic.slug]),
        {"title": "Frozen Series", "slug": "", "description": ""},
        follow=True,
    )
    assert response.status_code == 200
    assert comic.series.filter(slug="frozen-series").exists()

    response = client.post(
        reverse("studio-page-create", args=[comic.slug, series.slug]),
        {"title": "Frozen Draft", "audience": "public", "federation": "federated"},
        follow=True,
    )
    assert response.status_code == 200
    new_page = series.pages.get(title="Frozen Draft")
    assert new_page.status == "draft"

    editor_url = reverse("studio-page-edit", args=[comic.slug, page_with_media.id])
    get_editor = client.get(editor_url)
    assert get_editor.status_code == 200
    assert b"Add an image" not in get_editor.content
    assert b"uploads are paused" in get_editor.content.lower()

    upload_response = client.post(
        reverse("studio-media-upload", args=[comic.slug, page_with_media.id]),
        {"file": upload(), "alt_text": "New"},
        follow=True,
    )
    assert upload_response.status_code == 200
    assert any(
        "read-only while its plan is frozen" in text
        for text in message_texts(upload_response)
    )
    assert page_with_media.media.count() == 1

    alt_response = client.post(
        reverse(
            "studio-media-alt",
            args=[comic.slug, page_with_media.id, page_with_media.media.first().id],
        ),
        {"alt_text": "Updated alt"},
        follow=True,
    )
    assert alt_response.status_code == 200
    assert page_with_media.media.first().alt_text == "Updated alt"

    publish_response = client.post(
        reverse("studio-page-publish", args=[comic.slug, page_to_publish.id]),
        follow=True,
    )
    assert publish_response.status_code == 200
    page_to_publish.refresh_from_db()
    assert page_to_publish.status == "published"

    from datetime import timedelta

    from django.utils import timezone

    when = (timezone.now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
    schedule_response = client.post(
        reverse("studio-page-schedule", args=[comic.slug, page_to_schedule.id]),
        {"scheduled_for": when},
        follow=True,
    )
    assert schedule_response.status_code == 200
    page_to_schedule.refresh_from_db()
    assert page_to_schedule.status == "scheduled"

    media = page_with_media.media.first()
    remove_response = client.post(
        reverse("studio-media-remove", args=[comic.slug, page_with_media.id, media.id]),
        follow=True,
    )
    assert remove_response.status_code == 200
    assert page_with_media.media.count() == 0


# --- Service-level tests ---


@pytest.mark.django_db
def test_update_comic_requires_owner_and_syncs_actor():
    owner, comic, _ = make_comic()
    editor = make_user("editor@example.com")
    add_role(comic, editor, ComicRole.Role.EDITOR)
    with pytest.raises(PermissionDenied):
        update_comic(editor, comic, title="Nope")
    updated = update_comic(
        owner,
        comic,
        title="  New Title  ",
        description="Desc",
        content_rating=ContentRating.TEEN,
        default_audience=Audience.UNLISTED,
        default_federation=FederationMode.LOCAL_ONLY,
    )
    updated.actor.refresh_from_db()
    assert updated.title == "New Title"
    assert updated.actor.name == "New Title"
    assert updated.actor.summary == "Desc"
    with pytest.raises(TypeError):
        update_comic(owner, comic, slug="hijack")
    with pytest.raises(ValidationError):
        update_comic(owner, comic, title="   ")
    with pytest.raises(ValidationError):
        update_comic(owner, comic, content_rating="bogus")


@pytest.mark.django_db
def test_update_comic_sets_and_clears_tags_without_slug_collision():
    owner, comic, _ = make_comic()
    existing = Tag.objects.create(name="Sci Fi", slug="sci-fi")
    update_comic(owner, comic, tags=["Sci Fi", "sci-fi", "Comedy"])
    assert list(comic.tags.order_by("name").values_list("name", flat=True)) == [
        "Comedy",
        "Sci Fi",
    ]
    assert comic.tags.get(slug="sci-fi") == existing
    update_comic(owner, comic, tags=[])
    assert comic.tags.count() == 0


@pytest.mark.django_db
def test_update_series_permissions_and_validation():
    owner, comic, series = make_comic()
    editor = make_user("editor@example.com")
    contributor = make_user("contributor@example.com")
    add_role(comic, editor, ComicRole.Role.EDITOR)
    add_role(comic, contributor, ComicRole.Role.CONTRIBUTOR)
    updated = update_series(editor, series, title="Renamed", description="Notes")
    assert updated.title == "Renamed"
    assert updated.slug == series.slug
    with pytest.raises(PermissionDenied):
        update_series(contributor, series, title="Nope")
    with pytest.raises(ValidationError):
        update_series(owner, series, title="  ")
    with pytest.raises(ValidationError):
        create_series(owner, comic, "   ")
