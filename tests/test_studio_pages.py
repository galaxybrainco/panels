from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from django_tasks_db.models import DBTaskResult

from comics.models import Chapter, ComicRole, PageStatus
from comics.publishing import publish_page
from comics.services import create_comic, create_page, create_series
from federation.activitypub import Audience
from media.models import Media
from media.services import add_media, update_media_alt_text
from tests.media_support import image_bytes, spoofed_upload, upload
from tests.studio_support import (
    add_role,
    make_comic,
    make_user,
    message_texts,
    page_form_data,
)


@pytest.fixture
def scene(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    owner, comic, series = make_comic()
    return owner, comic, series


def _login(client, user):
    client.force_login(user)
    return client


@pytest.mark.django_db
def test_contributor_can_create_and_edit_draft_page(client, scene):
    owner, comic, series = scene
    contributor = make_user("contributor@example.com")
    add_role(comic, contributor, ComicRole.Role.CONTRIBUTOR)
    _login(client, contributor)

    create_url = reverse("studio-page-create", args=[comic.slug, series.slug])
    get_response = client.get(create_url)
    assert get_response.status_code == 200
    assert b"New page" in get_response.content

    response = client.post(
        create_url,
        page_form_data(
            title="Contributor Draft",
            transcript="Words in the panel",
            author_commentary="Behind the scenes",
        ),
        follow=True,
    )
    page = series.pages.get(title="Contributor Draft")
    assert response.redirect_chain[-1][0] == reverse(
        "studio-page-edit", args=[comic.slug, page.id]
    )
    assert page.status == PageStatus.DRAFT
    assert page.author == contributor
    assert page.position == 1
    assert page.transcript == "Words in the panel"
    assert page.author_commentary == "Behind the scenes"
    assert any("Draft page created" in text for text in message_texts(response))

    edit_url = reverse("studio-page-edit", args=[comic.slug, page.id])
    edit_get = client.get(edit_url)
    assert edit_get.status_code == 200
    assert b"Only the comic owner and editors can publish" in edit_get.content
    assert (
        reverse("studio-page-publish", args=[comic.slug, page.id]).encode()
        not in edit_get.content
    )

    response = client.post(
        edit_url,
        page_form_data(
            title="Contributor Draft Edited",
            transcript="More words",
            author_commentary="More notes",
            audience="unlisted",
            federation="local_only",
        ),
        follow=True,
    )
    assert response.status_code == 200
    page.refresh_from_db()
    assert page.title == "Contributor Draft Edited"
    assert page.transcript == "More words"
    assert page.audience == Audience.UNLISTED
    assert page.federation == "local_only"
    assert any("Page saved." in text for text in message_texts(response))


@pytest.mark.django_db
def test_page_create_defaults_and_chapter_validation(client, scene):
    owner, comic, series = scene
    comic.default_audience = Audience.UNLISTED
    comic.default_federation = "local_only"
    comic.save(update_fields=["default_audience", "default_federation"])
    own_chapter = Chapter.objects.create(series=series, title="Chapter 1", position=1)
    other_series = create_series(owner, comic, "Other Series")
    other_chapter = Chapter.objects.create(
        series=other_series, title="Chapter X", position=1
    )
    _login(client, owner)

    create_url = reverse("studio-page-create", args=[comic.slug, series.slug])
    form = client.get(create_url).context["form"]
    assert form.initial["audience"] == Audience.UNLISTED
    assert form.initial["federation"] == "local_only"
    assert list(form.fields["chapter"].queryset) == [own_chapter]
    assert form.fields["chapter"].disabled is False

    response = client.post(
        create_url, page_form_data(title="Bad Audience", audience="bogus")
    )
    assert response.status_code == 200
    assert "audience" in response.context["form"].errors

    response = client.post(
        create_url,
        page_form_data(
            title="Wrong Chapter", chapter=other_chapter.id, audience="public"
        ),
    )
    assert response.status_code == 200
    assert "chapter" in response.context["form"].errors

    response = client.post(
        create_url,
        page_form_data(
            title="Good Page",
            chapter=own_chapter.id,
            audience="unlisted",
            federation="local_only",
        ),
        follow=True,
    )
    assert response.status_code == 200
    page = series.pages.get(title="Good Page")
    assert page.chapter == own_chapter
    assert page.audience == Audience.UNLISTED
    assert page.federation == "local_only"


@pytest.mark.django_db
def test_contributor_cannot_edit_published_page_but_owner_and_editor_can(client, scene):
    owner, comic, series = scene
    contributor = make_user("contributor@example.com")
    editor = make_user("editor@example.com")
    add_role(comic, contributor, ComicRole.Role.CONTRIBUTOR)
    add_role(comic, editor, ComicRole.Role.EDITOR)
    page = create_page(owner, series, title="Published Page")
    add_media(owner, page, upload(), alt_text="A panel")
    publish_page(owner, page)
    edit_url = reverse("studio-page-edit", args=[comic.slug, page.id])

    _login(client, contributor)
    assert client.get(edit_url).status_code == 403
    assert (
        client.post(edit_url, page_form_data(title="Contributor Hijack")).status_code
        == 403
    )
    page.refresh_from_db()
    assert page.title == "Published Page"

    _login(client, editor)
    assert client.get(edit_url).status_code == 200
    response = client.post(
        edit_url, page_form_data(title="Editor Renamed"), follow=True
    )
    assert response.status_code == 200
    page.refresh_from_db()
    assert page.title == "Editor Renamed"

    _login(client, owner)
    assert client.get(edit_url).status_code == 200


@pytest.mark.django_db
def test_owner_can_upload_image_with_alt_text(client, scene):
    owner, comic, series = scene
    page = create_page(owner, series, title="Page One")
    _login(client, owner)

    edit_url = reverse("studio-page-edit", args=[comic.slug, page.id])
    edit_get = client.get(edit_url)
    assert edit_get.status_code == 200
    assert b"Add an image" in edit_get.content
    assert b'name="alt_text"' in edit_get.content

    response = client.post(
        reverse("studio-media-upload", args=[comic.slug, page.id]),
        {"file": upload(), "alt_text": "A dramatic reveal"},
        follow=True,
    )
    assert response.status_code == 200
    media = page.media.get()
    assert media.alt_text == "A dramatic reveal"
    assert media.width == 40
    assert media.height == 60
    assert media.content_type == "image/png"
    assert any("Image added." in text for text in message_texts(response))
    assert b"A dramatic reveal" in response.content
    assert media.original.name in response.content.decode()


@pytest.mark.django_db
def test_upload_validation_errors_leave_no_media(client, scene, settings):
    owner, comic, series = scene
    page = create_page(owner, series, title="Page One")
    _login(client, owner)
    upload_url = reverse("studio-media-upload", args=[comic.slug, page.id])

    response = client.post(upload_url, {"file": upload()}, follow=True)
    assert any("This field is required." in text for text in message_texts(response))
    assert page.media.count() == 0

    response = client.post(
        upload_url,
        {
            "file": SimpleUploadedFile(
                "bad.png", b"not an image", content_type="image/png"
            ),
            "alt_text": "Nope",
        },
        follow=True,
    )
    assert any("not a valid image" in text for text in message_texts(response))
    assert page.media.count() == 0

    response = client.post(
        upload_url,
        {"file": spoofed_upload(), "alt_text": "Spoofed"},
        follow=True,
    )
    assert any("Unsupported image type" in text for text in message_texts(response))
    assert page.media.count() == 0

    settings.MEDIA_MAX_UPLOAD_BYTES = 10
    response = client.post(
        upload_url, {"file": upload(), "alt_text": "Too big"}, follow=True
    )
    assert any("too large" in text for text in message_texts(response))
    assert page.media.count() == 0

    settings.MEDIA_MAX_UPLOAD_BYTES = 25_000_000
    settings.MEDIA_STORAGE_QUOTA_BYTES = 10
    response = client.post(
        upload_url, {"file": upload(), "alt_text": "Over quota"}, follow=True
    )
    messages = message_texts(response)
    assert any("out of storage" in text for text in messages)
    assert not any(text.isdigit() for text in messages)
    assert page.media.count() == 0


@pytest.mark.django_db
def test_contributor_cannot_upload_to_published_page(client, scene, settings):
    owner, comic, series = scene
    contributor = make_user("contributor@example.com")
    add_role(comic, contributor, ComicRole.Role.CONTRIBUTOR)
    page = create_page(owner, series, title="Published")
    add_media(owner, page, upload(), alt_text="A panel")
    publish_page(owner, page)
    _login(client, contributor)
    response = client.post(
        reverse("studio-media-upload", args=[comic.slug, page.id]),
        {"file": upload(), "alt_text": "Sneaky"},
    )
    assert response.status_code == 403
    assert page.media.count() == 1


@pytest.mark.django_db
def test_alt_text_update_and_media_removal(client, scene):
    owner, comic, series = scene
    contributor = make_user("contributor@example.com")
    add_role(comic, contributor, ComicRole.Role.CONTRIBUTOR)
    page = create_page(owner, series, title="Page One")
    first = add_media(owner, page, upload(), alt_text="Old alt")
    second = add_media(owner, page, upload(), alt_text="Second alt")
    first_name = first.original.name
    _login(client, owner)

    alt_url = reverse("studio-media-alt", args=[comic.slug, page.id, first.id])
    blank = client.post(alt_url, {"alt_text": "   "}, follow=True)
    assert any("This field is required." in text for text in message_texts(blank))
    first.refresh_from_db()
    assert first.alt_text == "Old alt"

    response = client.post(alt_url, {"alt_text": "New alt"}, follow=True)
    first.refresh_from_db()
    assert first.alt_text == "New alt"
    assert any("Alt text updated." in text for text in message_texts(response))

    response = client.post(
        reverse("studio-media-remove", args=[comic.slug, page.id, first.id]),
        follow=True,
    )
    assert not Media.objects.filter(pk=first.id).exists()
    assert page.media.count() == 1
    assert not default_storage.exists(first_name)
    assert any("Image removed." in text for text in message_texts(response))

    # Contributor cannot touch media on a published page.
    publish_page(owner, page)
    _login(client, contributor)
    assert (
        client.post(
            reverse("studio-media-alt", args=[comic.slug, page.id, second.id]),
            {"alt_text": "Contributor edit"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            reverse("studio-media-remove", args=[comic.slug, page.id, second.id])
        ).status_code
        == 403
    )
    second.refresh_from_db()
    assert second.alt_text == "Second alt"


@pytest.mark.django_db
def test_media_from_another_page_is_404(client, scene):
    owner, comic, series = scene
    page_one = create_page(owner, series, title="One")
    page_two = create_page(owner, series, title="Two")
    media = add_media(owner, page_two, upload(), alt_text="Other")
    _login(client, owner)
    assert (
        client.post(
            reverse("studio-media-remove", args=[comic.slug, page_one.id, media.id])
        ).status_code
        == 404
    )
    assert Media.objects.filter(pk=media.id).exists()


@pytest.mark.django_db
def test_publish_gates_and_unpublish_flow(client, scene):
    owner, comic, series = scene
    page = create_page(owner, series, title="Draft Page")
    _login(client, owner)
    publish_url = reverse("studio-page-publish", args=[comic.slug, page.id])

    response = client.post(publish_url, follow=True)
    assert any("Add at least one image" in text for text in message_texts(response))
    page.refresh_from_db()
    assert page.status == PageStatus.DRAFT

    media = add_media(owner, page, upload(), alt_text="")
    response = client.post(publish_url, follow=True)
    assert any("Every image needs alt text" in text for text in message_texts(response))
    page.refresh_from_db()
    assert page.status == PageStatus.DRAFT

    update_media_alt_text(owner, media, "A panel")
    page.sensitive = True
    page.save(update_fields=["sensitive"])
    response = client.post(publish_url, follow=True)
    assert any(
        "content warning is required" in text for text in message_texts(response)
    )
    page.refresh_from_db()
    assert page.status == PageStatus.DRAFT

    page.content_warning = "Flashing lights"
    page.save(update_fields=["content_warning"])
    response = client.post(publish_url, follow=True)
    assert any("Page published." in text for text in message_texts(response))
    page.refresh_from_db()
    assert page.status == PageStatus.PUBLISHED
    assert page.published_by == owner
    assert page.published_at is not None
    assert page.ap_id == f"http://testserver/pages/{page.id}"

    edit_get = client.get(reverse("studio-page-edit", args=[comic.slug, page.id]))
    assert reverse(
        "reader-page", args=[comic.slug, series.slug, page.position]
    ).encode() in (edit_get.content)
    assert b"Unpublish" in edit_get.content

    object_id = page.ap_id
    response = client.post(
        reverse("studio-page-unpublish", args=[comic.slug, page.id]), follow=True
    )
    assert any(
        "Page unpublished and moved to drafts." in text
        for text in message_texts(response)
    )
    page.refresh_from_db()
    assert page.status == PageStatus.DRAFT
    assert page.published_at is None
    assert page.ap_id == object_id


@pytest.mark.django_db
def test_contributor_and_outsider_cannot_publish_or_schedule(client, scene):
    owner, comic, series = scene
    contributor = make_user("contributor@example.com")
    outsider = make_user("outsider@example.com")
    add_role(comic, contributor, ComicRole.Role.CONTRIBUTOR)
    page = create_page(owner, series, title="Draft")
    add_media(owner, page, upload(), alt_text="A panel")
    when = (timezone.now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")

    for user in (contributor, outsider):
        _login(client, user)
        for url, data in [
            (reverse("studio-page-publish", args=[comic.slug, page.id]), {}),
            (reverse("studio-page-unpublish", args=[comic.slug, page.id]), {}),
            (
                reverse("studio-page-schedule", args=[comic.slug, page.id]),
                {"scheduled_for": when},
            ),
            (reverse("studio-page-unschedule", args=[comic.slug, page.id]), {}),
        ]:
            response = client.post(url, data)
            assert response.status_code == 403
    page.refresh_from_db()
    assert page.status == PageStatus.DRAFT
    assert not DBTaskResult.objects.exists()


@pytest.mark.django_db
def test_schedule_and_unschedule_flow(client, scene):
    owner, comic, series = scene
    page = create_page(owner, series, title="To Schedule")
    add_media(owner, page, upload(), alt_text="A panel")
    _login(client, owner)
    schedule_url = reverse("studio-page-schedule", args=[comic.slug, page.id])
    edit_url = reverse("studio-page-edit", args=[comic.slug, page.id])

    when = (timezone.now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
    response = client.post(schedule_url, {"scheduled_for": when}, follow=True)
    assert response.status_code == 200
    page.refresh_from_db()
    assert page.status == PageStatus.SCHEDULED
    assert page.scheduled_for is not None
    assert timezone.is_aware(page.scheduled_for)
    assert page.scheduled_by == owner
    assert DBTaskResult.objects.filter(run_after=page.scheduled_for).exists()
    assert any("Page scheduled for" in text for text in message_texts(response))

    edit_get = client.get(edit_url)
    assert b"Unschedule" in edit_get.content
    assert b"Publish now" in edit_get.content
    assert b"Scheduled for" in edit_get.content

    response = client.post(
        reverse("studio-page-unschedule", args=[comic.slug, page.id]), follow=True
    )
    assert any("Schedule removed." in text for text in message_texts(response))
    page.refresh_from_db()
    assert page.status == PageStatus.DRAFT
    assert page.scheduled_for is None
    assert page.scheduled_by is None

    response = client.post(
        schedule_url, {"scheduled_for": "2000-01-01T00:00"}, follow=True
    )
    assert any("must be in the future" in text for text in message_texts(response))
    page.refresh_from_db()
    assert page.status == PageStatus.DRAFT

    response = client.post(schedule_url, {"scheduled_for": "not-a-date"}, follow=True)
    assert any("valid date/time" in text for text in message_texts(response))
    page.refresh_from_db()
    assert page.status == PageStatus.DRAFT


@pytest.mark.django_db
def test_schedule_still_requires_publish_gates(client, scene):
    owner, comic, series = scene
    page = create_page(owner, series, title="Empty")
    _login(client, owner)
    when = (timezone.now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
    response = client.post(
        reverse("studio-page-schedule", args=[comic.slug, page.id]),
        {"scheduled_for": when},
        follow=True,
    )
    assert any("Add at least one image" in text for text in message_texts(response))
    page.refresh_from_db()
    assert page.status == PageStatus.DRAFT


@pytest.mark.django_db
def test_page_edit_is_scoped_to_comic(client, scene):
    owner, comic, series = scene
    other_owner = make_user("other@example.com")
    other_comic = create_comic(other_owner, "othercomic", "Other Comic")
    other_series = create_series(other_owner, other_comic, "Other Series")
    other_page = create_page(other_owner, other_series, title="Other Page")
    _login(client, owner)
    url = reverse("studio-page-edit", args=[comic.slug, other_page.id])
    assert client.get(url).status_code == 404
    assert client.post(url, page_form_data(title="Nope")).status_code == 404


@pytest.mark.django_db
def test_update_media_alt_text_service_permissions(scene):
    owner, comic, series = scene
    contributor = make_user("contributor@example.com")
    add_role(comic, contributor, ComicRole.Role.CONTRIBUTOR)
    image = SimpleUploadedFile("panel.png", image_bytes(), content_type="image/png")
    page = create_page(owner, series, title="Published")
    add_media(owner, page, image, alt_text="Old")
    publish_page(owner, page)
    media = page.media.get()
    with pytest.raises(PermissionDenied):
        update_media_alt_text(contributor, media, "Nope")
    media.refresh_from_db()
    assert media.alt_text == "Old"
    updated = update_media_alt_text(owner, media, "New")
    assert updated.alt_text == "New"
