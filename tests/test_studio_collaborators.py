import pytest
from django.urls import NoReverseMatch, reverse

from comics.collaboration import invite_user, transfer_ownership
from comics.models import ComicRole
from tests.studio_support import add_role, make_comic, make_user, message_texts


@pytest.fixture
def scene():
    owner, comic, series = make_comic()
    return owner, comic, series


@pytest.mark.django_db
def test_owner_can_view_collaborators_and_invite(client, scene):
    owner, comic, _ = scene
    artist = make_user("artist@example.com")
    client.force_login(owner)

    response = client.get(reverse("studio-collaborators", args=[comic.slug]))
    assert response.status_code == 200
    assert b"owner@example.com" in response.content
    assert b"Invite a collaborator" in response.content
    roles = [row["membership"] for row in response.context["role_rows"]]
    assert [row.user for row in roles] == [owner]
    assert response.context["role_rows"][0]["is_owner"] is True

    response = client.post(
        reverse("studio-collaborator-invite", args=[comic.slug]),
        {"email": "ARTIST@example.com", "role": ComicRole.Role.EDITOR},
        follow=True,
    )
    assert response.status_code == 200
    membership = ComicRole.objects.get(comic=comic, user=artist)
    assert membership.role == ComicRole.Role.EDITOR
    assert any(
        "artist@example.com added as Editor." in text
        for text in message_texts(response)
    )


@pytest.mark.django_db
def test_invite_errors_are_surfaced(client, scene):
    owner, comic, _ = scene
    make_user("existing@example.com")
    invite_user(owner, comic, "existing@example.com", ComicRole.Role.EDITOR)
    client.force_login(owner)
    url = reverse("studio-collaborator-invite", args=[comic.slug])

    response = client.post(
        url, {"email": "nobody@example.com", "role": "editor"}, follow=True
    )
    assert any(
        "No local account uses that email address." in text
        for text in message_texts(response)
    )

    response = client.post(
        url, {"email": "existing@example.com", "role": "moderator"}, follow=True
    )
    assert any(
        "already has a role on this comic" in text for text in message_texts(response)
    )

    response = client.post(
        url, {"email": "existing2@example.com", "role": "owner"}, follow=True
    )
    assert any("Select a valid choice" in text for text in message_texts(response))

    response = client.post(
        url, {"email": "not-an-email", "role": "editor"}, follow=True
    )
    assert any(
        "Enter a valid email address" in text for text in message_texts(response)
    )

    assert ComicRole.objects.filter(comic=comic).count() == 2


@pytest.mark.django_db
def test_non_owner_cannot_access_or_mutate_collaborators(client, scene):
    owner, comic, _ = scene
    editor = make_user("editor@example.com")
    contributor = make_user("contributor@example.com")
    moderator = make_user("moderator@example.com")
    outsider = make_user("outsider@example.com")
    add_role(comic, editor, ComicRole.Role.EDITOR)
    add_role(comic, contributor, ComicRole.Role.CONTRIBUTOR)
    add_role(comic, moderator, ComicRole.Role.MODERATOR)

    page_url = reverse("studio-collaborators", args=[comic.slug])
    invite_url = reverse("studio-collaborator-invite", args=[comic.slug])
    role_url = reverse("studio-collaborator-role", args=[comic.slug, contributor.id])
    remove_url = reverse(
        "studio-collaborator-remove", args=[comic.slug, contributor.id]
    )

    for user in (editor, contributor, moderator, outsider):
        client.force_login(user)
        assert client.get(page_url).status_code == 403
        assert (
            client.post(
                invite_url, {"email": "outsider@example.com", "role": "editor"}
            ).status_code
            == 403
        )
        assert client.post(role_url, {"role": "moderator"}).status_code == 403
        assert client.post(remove_url).status_code == 403

    assert not ComicRole.objects.filter(comic=comic, user=outsider).exists()
    assert (
        ComicRole.objects.get(comic=comic, user=contributor).role
        == ComicRole.Role.CONTRIBUTOR
    )


@pytest.mark.django_db
def test_owner_can_change_role_and_remove_collaborator(client, scene):
    owner, comic, _ = scene
    editor = make_user("editor@example.com")
    invite_user(owner, comic, "editor@example.com", ComicRole.Role.EDITOR)
    client.force_login(owner)

    response = client.post(
        reverse("studio-collaborator-role", args=[comic.slug, editor.id]),
        {"role": ComicRole.Role.CONTRIBUTOR},
        follow=True,
    )
    assert response.status_code == 200
    assert (
        ComicRole.objects.get(comic=comic, user=editor).role
        == ComicRole.Role.CONTRIBUTOR
    )
    assert any(
        "editor@example.com is now Contributor." in text
        for text in message_texts(response)
    )

    response = client.post(
        reverse("studio-collaborator-remove", args=[comic.slug, editor.id]),
        follow=True,
    )
    assert response.status_code == 200
    assert not ComicRole.objects.filter(comic=comic, user=editor).exists()
    assert any(
        "editor@example.com removed from collaborators." in text
        for text in message_texts(response)
    )


@pytest.mark.django_db
def test_owner_role_cannot_be_changed_or_removed(client, scene):
    owner, comic, _ = scene
    client.force_login(owner)

    response = client.post(
        reverse("studio-collaborator-role", args=[comic.slug, owner.id]),
        {"role": ComicRole.Role.EDITOR},
        follow=True,
    )
    assert any(
        "Transfer ownership to change the owner's role." in text
        for text in message_texts(response)
    )
    assert ComicRole.objects.get(comic=comic, user=owner).role == ComicRole.Role.OWNER

    response = client.post(
        reverse("studio-collaborator-remove", args=[comic.slug, owner.id]),
        follow=True,
    )
    assert any(
        "Transfer ownership before removing the owner." in text
        for text in message_texts(response)
    )
    assert ComicRole.objects.get(comic=comic, user=owner).role == ComicRole.Role.OWNER


@pytest.mark.django_db
def test_collaborator_endpoints_are_post_only_scoped_and_404_for_unknown_users(
    client, scene
):
    owner, comic, _ = scene
    other_owner, other_comic, _ = make_comic(
        make_user("other@example.com"), slug="othercomic", title="Other Comic"
    )
    target = make_user("target@example.com")
    add_role(comic, target, ComicRole.Role.CONTRIBUTOR)
    client.force_login(owner)

    assert (
        client.get(reverse("studio-collaborator-invite", args=[comic.slug])).status_code
        == 405
    )
    assert (
        client.get(
            reverse("studio-collaborator-role", args=[comic.slug, target.id])
        ).status_code
        == 405
    )
    assert (
        client.get(
            reverse("studio-collaborator-remove", args=[comic.slug, target.id])
        ).status_code
        == 405
    )

    missing = "00000000-0000-0000-0000-000000000000"
    assert (
        client.post(
            reverse("studio-collaborator-role", args=[comic.slug, missing]),
            {"role": "editor"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            reverse("studio-collaborator-remove", args=[comic.slug, missing])
        ).status_code
        == 404
    )

    client.force_login(other_owner)
    assert (
        client.post(
            reverse("studio-collaborator-invite", args=[comic.slug]),
            {"email": "target@example.com", "role": "editor"},
        ).status_code
        == 403
    )
    response = client.post(
        reverse("studio-collaborator-remove", args=[other_comic.slug, target.id]),
        follow=True,
    )
    assert response.status_code == 200
    assert any(
        "not a collaborator on this comic" in text for text in message_texts(response)
    )
    assert ComicRole.objects.get(comic=comic, user=target).role == (
        ComicRole.Role.CONTRIBUTOR
    )


@pytest.mark.django_db
def test_ownership_transfer_route_and_ui_are_absent(client, scene):
    owner, comic, _ = scene
    client.force_login(owner)
    with pytest.raises(NoReverseMatch):
        reverse("studio-collaborator-transfer", args=[comic.slug])
    response = client.get(reverse("studio-collaborators", args=[comic.slug]))
    assert b"transfer" not in response.content.lower()
    # The service-level helper remains available for a future payer-reassignment pass.
    assert callable(transfer_ownership)
