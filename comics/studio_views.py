from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from comics import permissions
from comics.collaboration import (
    change_role,
    invite_user,
    remove_collaborator,
)
from comics.forms import (
    ASSIGNABLE_ROLE_CHOICES,
    CollaboratorInviteForm,
    CollaboratorRoleForm,
    ComicCreateForm,
    ComicForm,
    MediaAltForm,
    MediaUploadForm,
    PageForm,
    ScheduleForm,
    SeriesForm,
)
from comics.models import Comic, ComicRole, Page, PageStatus, Series
from comics.publishing import (
    publish_page,
    schedule_page,
    unpublish_page,
    unschedule_page,
)
from comics.services import (
    UPDATE_FIELDS,
    create_comic,
    create_page,
    create_series,
    update_comic,
    update_page,
    update_series,
)
from media.derivative_urls import DerivativeKind, derivative_url
from media.models import Media
from media.quota import (
    comic_storage_bytes,
    comic_storage_quota,
    plan_blocks_uploads,
)
from media.services import add_media, remove_media, update_media_alt_text
from moderation import accounts

STATUS_BADGES = {
    PageStatus.DRAFT: "draft",
    PageStatus.SCHEDULED: "scheduled",
    PageStatus.PUBLISHED: "published",
}


def _comic_or_404(slug):
    return get_object_or_404(Comic.objects.select_related("actor"), slug=slug)


def _page_or_404(slug, page_id):
    return get_object_or_404(
        Page.objects.select_related("series__comic").prefetch_related("media"),
        pk=page_id,
        series__comic__slug=slug,
    )


def _series_or_404(comic, series_slug):
    return get_object_or_404(Series, comic=comic, slug=series_slug)


def _require_member(user, comic):
    if not permissions.can_contribute(user, comic):
        raise PermissionDenied("You do not have access to this comic's studio.")


def _require_editor(user, comic):
    if not permissions.can_edit(user, comic):
        raise PermissionDenied("You cannot manage this comic's series.")


def _require_owner(user, comic):
    if not permissions.can_manage_comic(user, comic):
        raise PermissionDenied("Only the comic owner can do that.")


def _require_collaborator_manager(user, comic):
    if not permissions.can_manage_collaborators(user, comic):
        raise PermissionDenied("Only the comic owner can manage collaborators.")


def _require_page_editor(user, page):
    comic = page.series.comic
    if not permissions.can_author(user, comic):
        raise PermissionDenied("You cannot edit this page.")
    if page.status == PageStatus.PUBLISHED and not permissions.can_publish(user, comic):
        raise PermissionDenied("You cannot edit a published page.")


def _require_publisher(user, page):
    if not permissions.can_publish(user, page.series.comic):
        raise PermissionDenied("You cannot publish or schedule this page.")


def _form_error_messages(form):
    return [str(message) for errors in form.errors.values() for message in errors]


def _add_form_errors(form, exc):
    if hasattr(exc, "message_dict"):
        for field, error_messages in exc.message_dict.items():
            target = field if field in form.fields else None
            for message in error_messages:
                form.add_error(target, message)
        return
    for message in exc.messages:
        form.add_error(None, message)


def _message_validation_errors(request, exc):
    if hasattr(exc, "message_dict"):
        for field, error_messages in exc.message_dict.items():
            if field in {"used_bytes", "quota_bytes", "needed_bytes"}:
                continue
            for message in error_messages:
                messages.error(request, message)
        return
    for message in exc.messages:
        messages.error(request, message)


def _message_form_errors(request, form):
    for message in _form_error_messages(form):
        messages.error(request, message)


def _page_edit_url(page):
    return reverse(
        "studio-page-edit",
        args=[page.series.comic.slug, page.id],
    )


def _storage_context(comic):
    used = comic_storage_bytes(comic)
    quota = comic_storage_quota(comic)
    percent = min(100, int(used * 100 / quota)) if quota else 0
    return {
        "uploads_blocked": plan_blocks_uploads(comic),
        "used_bytes": used,
        "quota_bytes": quota,
        "quota_percent": percent,
    }


@login_required
def studio_home(request):
    comics = (
        Comic.objects.filter(roles__user=request.user)
        .select_related("actor")
        .annotate(
            user_role=F("roles__role"),
            series_count=Count("series", distinct=True),
            page_count=Count("series__pages", distinct=True),
            published_count=Count(
                "series__pages",
                filter=Q(series__pages__status=PageStatus.PUBLISHED),
                distinct=True,
            ),
        )
        .order_by("title", "id")
    )
    rows = [
        {
            "comic": comic,
            "role": comic.user_role,
            "role_label": ComicRole.Role(comic.user_role).label,
            "series_count": comic.series_count,
            "page_count": comic.page_count,
            "published_count": comic.published_count,
            "can_edit": permissions.can_edit(request.user, comic),
            "can_moderate": permissions.can_moderate(request.user, comic),
        }
        for comic in comics
    ]
    return render(
        request,
        "studio/home.html",
        {
            "rows": rows,
            "can_create": accounts.can_post(request.user),
        },
    )


@login_required
def comic_create(request):
    if not accounts.can_post(request.user):
        raise PermissionDenied("This account cannot create comics.")
    form = ComicCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            comic = create_comic(
                request.user,
                form.cleaned_data["handle"],
                form.cleaned_data["title"],
                description=form.cleaned_data["description"],
                content_rating=form.cleaned_data["content_rating"],
                default_audience=form.cleaned_data["default_audience"],
                default_federation=form.cleaned_data["default_federation"],
                tags=form.cleaned_data["tag_names"],
            )
        except ValidationError as exc:
            _add_form_errors(form, exc)
        else:
            messages.success(request, "Comic created.")
            return redirect("studio-comic", slug=comic.slug)
    return render(
        request,
        "studio/comic_create.html",
        {"form": form},
    )


@login_required
def comic_hub(request, slug):
    comic = _comic_or_404(slug)
    _require_member(request.user, comic)
    series_list = comic.series.annotate(
        page_count=Count("pages", distinct=True),
        published_count=Count(
            "pages",
            filter=Q(pages__status=PageStatus.PUBLISHED),
            distinct=True,
        ),
    ).order_by("position", "id")
    return render(
        request,
        "studio/comic.html",
        {
            "comic": comic,
            "role_label": ComicRole.Role(
                permissions.role_for(request.user, comic)
            ).label,
            "show_owner": permissions.can_manage_comic(request.user, comic),
            "show_editor": permissions.can_edit(request.user, comic),
            "can_author": permissions.can_author(request.user, comic),
            "show_moderation": permissions.can_moderate(request.user, comic),
            "series_list": series_list,
            **_storage_context(comic),
        },
    )


@login_required
def comic_settings(request, slug):
    comic = _comic_or_404(slug)
    _require_owner(request.user, comic)
    form = ComicForm(request.POST or None, instance=comic)
    if request.method == "POST" and form.is_valid():
        try:
            update_comic(
                request.user,
                comic,
                title=form.cleaned_data["title"],
                description=form.cleaned_data["description"],
                content_rating=form.cleaned_data["content_rating"],
                default_audience=form.cleaned_data["default_audience"],
                default_federation=form.cleaned_data["default_federation"],
                tags=form.cleaned_data["tag_names"],
            )
        except ValidationError as exc:
            _add_form_errors(form, exc)
        else:
            messages.success(request, "Comic settings saved.")
            return redirect("studio-comic-settings", slug=comic.slug)
    return render(
        request,
        "studio/comic_settings.html",
        {"comic": comic, "form": form},
    )


@login_required
def series_create(request, slug):
    comic = _comic_or_404(slug)
    _require_editor(request.user, comic)
    form = SeriesForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            create_series(
                request.user,
                comic,
                form.cleaned_data["title"],
                slug=form.cleaned_data["slug"] or None,
                description=form.cleaned_data["description"],
            )
        except ValidationError as exc:
            for message in exc.messages:
                if "slug" in message.lower():
                    form.add_error("slug", message)
                else:
                    form.add_error(None, message)
        else:
            messages.success(request, "Series created.")
            return redirect("studio-comic", slug=comic.slug)
    return render(
        request,
        "studio/series_form.html",
        {"comic": comic, "form": form, "is_edit": False},
    )


@login_required
def series_edit(request, slug, series_slug):
    comic = _comic_or_404(slug)
    _require_editor(request.user, comic)
    series = _series_or_404(comic, series_slug)
    form = SeriesForm(request.POST or None, instance=series)
    if request.method == "POST" and form.is_valid():
        try:
            update_series(
                request.user,
                series,
                title=form.cleaned_data["title"],
                description=form.cleaned_data["description"],
            )
        except ValidationError as exc:
            _add_form_errors(form, exc)
        else:
            messages.success(request, "Series saved.")
            return redirect("studio-comic", slug=comic.slug)
    return render(
        request,
        "studio/series_form.html",
        {"comic": comic, "series": series, "form": form, "is_edit": True},
    )


@login_required
def series_pages(request, slug, series_slug):
    comic = _comic_or_404(slug)
    _require_member(request.user, comic)
    series = _series_or_404(comic, series_slug)
    can_author = permissions.can_author(request.user, comic)
    can_publish = permissions.can_publish(request.user, comic)
    pages = series.pages.annotate(media_count=Count("media", distinct=True)).order_by(
        "position", "id"
    )
    page_obj = Paginator(pages, 50).get_page(request.GET.get("page"))
    for page in page_obj.object_list:
        page.can_edit_page = can_author and (
            page.status != PageStatus.PUBLISHED or can_publish
        )
        page.status_badge = STATUS_BADGES.get(page.status, "draft")
    return render(
        request,
        "studio/series_pages.html",
        {
            "comic": comic,
            "series": series,
            "page_obj": page_obj,
            "can_author": can_author,
            "can_publish": can_publish,
        },
    )


@login_required
def page_create(request, slug, series_slug):
    comic = _comic_or_404(slug)
    if not permissions.can_author(request.user, comic):
        raise PermissionDenied("You cannot add pages to this comic.")
    series = _series_or_404(comic, series_slug)
    initial = {
        "audience": comic.default_audience,
        "federation": comic.default_federation,
    }
    form = PageForm(request.POST or None, series=series, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            page = create_page(
                request.user,
                series,
                title=form.cleaned_data["title"],
                chapter=form.cleaned_data.get("chapter") or None,
                audience=form.cleaned_data["audience"],
                federation=form.cleaned_data["federation"],
                transcript=form.cleaned_data["transcript"],
                author_commentary=form.cleaned_data["author_commentary"],
                content_warning=form.cleaned_data["content_warning"],
                sensitive=form.cleaned_data["sensitive"],
            )
        except ValidationError as exc:
            _add_form_errors(form, exc)
        else:
            messages.success(
                request, "Draft page created. Add images before publishing."
            )
            return redirect("studio-page-edit", slug=comic.slug, page_id=page.id)
    return render(
        request,
        "studio/page_form.html",
        {"comic": comic, "series": series, "form": form, "is_edit": False},
    )


@login_required
def page_edit(request, slug, page_id):
    page = _page_or_404(slug, page_id)
    _require_page_editor(request.user, page)
    comic = page.series.comic
    can_publish = permissions.can_publish(request.user, comic)

    if request.method == "POST":
        form = PageForm(request.POST, instance=page, series=page.series)
    else:
        form = PageForm(instance=page, series=page.series)

    if request.method == "POST" and form.is_valid():
        updates = {
            name: form.cleaned_data[name]
            for name in UPDATE_FIELDS
            if name in form.cleaned_data
        }
        try:
            update_page(request.user, page, **updates)
        except ValidationError as exc:
            _add_form_errors(form, exc)
        else:
            messages.success(request, "Page saved.")
            return redirect("studio-page-edit", slug=comic.slug, page_id=page.id)

    media_rows = [
        {
            "media": media,
            "thumb": derivative_url(media, DerivativeKind.THUMBNAIL),
            "alt_text": media.alt_text,
        }
        for media in page.media.all()
    ]
    schedule_initial = {}
    if page.scheduled_for is not None:
        schedule_initial["scheduled_for"] = page.scheduled_for
    preview_url = None
    if page.status == PageStatus.PUBLISHED:
        preview_url = reverse(
            "reader-page",
            args=[comic.slug, page.series.slug, page.position],
        )
    return render(
        request,
        "studio/page_edit.html",
        {
            "comic": comic,
            "series": page.series,
            "page": page,
            "form": form,
            "media_rows": media_rows,
            "upload_form": MediaUploadForm(),
            "schedule_form": ScheduleForm(initial=schedule_initial),
            "can_publish": can_publish,
            "preview_url": preview_url,
            "status_badge": STATUS_BADGES.get(page.status, "draft"),
            **_storage_context(comic),
        },
    )


@login_required
@require_POST
def media_upload(request, slug, page_id):
    page = _page_or_404(slug, page_id)
    _require_page_editor(request.user, page)
    form = MediaUploadForm(request.POST, request.FILES)
    if not form.is_valid():
        _message_form_errors(request, form)
        return redirect(_page_edit_url(page))
    try:
        add_media(
            request.user,
            page,
            form.cleaned_data["file"],
            alt_text=form.cleaned_data["alt_text"],
        )
    except ValidationError as exc:
        _message_validation_errors(request, exc)
    except PermissionDenied as exc:
        messages.error(request, str(exc) or "You cannot add media to this page.")
    else:
        messages.success(request, "Image added.")
    return redirect(_page_edit_url(page))


@login_required
@require_POST
def media_alt(request, slug, page_id, media_id):
    page = _page_or_404(slug, page_id)
    _require_page_editor(request.user, page)
    media = get_object_or_404(Media, pk=media_id, page=page)
    form = MediaAltForm(request.POST)
    if not form.is_valid():
        _message_form_errors(request, form)
        return redirect(_page_edit_url(page))
    try:
        update_media_alt_text(request.user, media, form.cleaned_data["alt_text"])
    except ValidationError as exc:
        _message_validation_errors(request, exc)
    except PermissionDenied as exc:
        messages.error(request, str(exc) or "You cannot edit media on this page.")
    else:
        messages.success(request, "Alt text updated.")
    return redirect(_page_edit_url(page))


@login_required
@require_POST
def media_remove(request, slug, page_id, media_id):
    page = _page_or_404(slug, page_id)
    _require_page_editor(request.user, page)
    media = get_object_or_404(Media, pk=media_id, page=page)
    try:
        remove_media(request.user, media)
    except PermissionDenied as exc:
        messages.error(request, str(exc) or "You cannot remove media from this page.")
    else:
        messages.success(request, "Image removed.")
    return redirect(_page_edit_url(page))


@login_required
@require_POST
def page_publish(request, slug, page_id):
    page = _page_or_404(slug, page_id)
    _require_publisher(request.user, page)
    try:
        publish_page(request.user, page)
    except ValidationError as exc:
        _message_validation_errors(request, exc)
    except PermissionDenied as exc:
        messages.error(request, str(exc) or "You cannot publish this page.")
    else:
        messages.success(request, "Page published.")
    return redirect(_page_edit_url(page))


@login_required
@require_POST
def page_unpublish(request, slug, page_id):
    page = _page_or_404(slug, page_id)
    _require_publisher(request.user, page)
    try:
        unpublish_page(request.user, page)
    except ValidationError as exc:
        _message_validation_errors(request, exc)
    except PermissionDenied as exc:
        messages.error(request, str(exc) or "You cannot unpublish this page.")
    else:
        messages.success(request, "Page unpublished and moved to drafts.")
    return redirect(_page_edit_url(page))


@login_required
@require_POST
def page_schedule(request, slug, page_id):
    page = _page_or_404(slug, page_id)
    _require_publisher(request.user, page)
    form = ScheduleForm(request.POST)
    if not form.is_valid():
        _message_form_errors(request, form)
        return redirect(_page_edit_url(page))
    when = form.cleaned_data["scheduled_for"]
    try:
        schedule_page(request.user, page, when)
    except ValidationError as exc:
        _message_validation_errors(request, exc)
    except PermissionDenied as exc:
        messages.error(request, str(exc) or "You cannot schedule this page.")
    else:
        messages.success(request, f"Page scheduled for {when:%Y-%m-%d %H:%M %Z}.")
    return redirect(_page_edit_url(page))


@login_required
@require_POST
def page_unschedule(request, slug, page_id):
    page = _page_or_404(slug, page_id)
    _require_publisher(request.user, page)
    try:
        unschedule_page(request.user, page)
    except ValidationError as exc:
        _message_validation_errors(request, exc)
    except PermissionDenied as exc:
        messages.error(request, str(exc) or "You cannot unschedule this page.")
    else:
        messages.success(request, "Schedule removed.")
    return redirect(_page_edit_url(page))


@login_required
def collaborators(request, slug):
    comic = _comic_or_404(slug)
    _require_collaborator_manager(request.user, comic)
    memberships = list(comic.roles.select_related("user").order_by("id"))
    memberships.sort(
        key=lambda row: (
            0 if row.role == ComicRole.Role.OWNER else 1,
            row.user.email.lower(),
        )
    )
    role_rows = [
        {
            "membership": row,
            "role_label": ComicRole.Role(row.role).label,
            "is_owner": row.role == ComicRole.Role.OWNER,
        }
        for row in memberships
    ]
    return render(
        request,
        "studio/collaborators.html",
        {
            "comic": comic,
            "role_rows": role_rows,
            "invite_form": CollaboratorInviteForm(),
            "assignable_roles": ASSIGNABLE_ROLE_CHOICES,
        },
    )


@login_required
@require_POST
def collaborator_invite(request, slug):
    comic = _comic_or_404(slug)
    _require_collaborator_manager(request.user, comic)
    form = CollaboratorInviteForm(request.POST)
    if not form.is_valid():
        _message_form_errors(request, form)
        return redirect("studio-collaborators", slug=comic.slug)
    try:
        membership = invite_user(
            request.user,
            comic,
            form.cleaned_data["email"],
            form.cleaned_data["role"],
        )
    except ValidationError as exc:
        _message_validation_errors(request, exc)
    else:
        role_label = ComicRole.Role(membership.role).label
        messages.success(request, f"{membership.user.email} added as {role_label}.")
    return redirect("studio-collaborators", slug=comic.slug)


@login_required
@require_POST
def collaborator_role(request, slug, user_id):
    comic = _comic_or_404(slug)
    _require_collaborator_manager(request.user, comic)
    target = get_object_or_404(get_user_model(), pk=user_id)
    form = CollaboratorRoleForm(request.POST)
    if not form.is_valid():
        _message_form_errors(request, form)
        return redirect("studio-collaborators", slug=comic.slug)
    try:
        membership = change_role(request.user, comic, target, form.cleaned_data["role"])
    except ValidationError as exc:
        _message_validation_errors(request, exc)
    else:
        role_label = ComicRole.Role(membership.role).label
        messages.success(request, f"{target.email} is now {role_label}.")
    return redirect("studio-collaborators", slug=comic.slug)


@login_required
@require_POST
def collaborator_remove(request, slug, user_id):
    comic = _comic_or_404(slug)
    _require_collaborator_manager(request.user, comic)
    target = get_object_or_404(get_user_model(), pk=user_id)
    try:
        remove_collaborator(request.user, comic, target)
    except ValidationError as exc:
        _message_validation_errors(request, exc)
    else:
        messages.success(request, f"{target.email} removed from collaborators.")
    return redirect("studio-collaborators", slug=comic.slug)
