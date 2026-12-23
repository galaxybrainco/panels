from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count

from comics.models import (
    Comic,
    ComicRole,
    Page,
    QuoteRequest,
    Series,
    Tag,
)
from comics.publishing import publish_page, unpublish_page
from media.admin import MediaInline


class ComicRoleInline(admin.TabularInline):
    model = ComicRole
    extra = 0
    fields = ("user", "role", "created_at")
    readonly_fields = ("created_at",)
    raw_id_fields = ("user",)


class SeriesInline(admin.TabularInline):
    model = Series
    extra = 0
    fields = ("title", "slug", "position")
    show_change_link = True


@admin.register(Comic)
class ComicAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "slug",
        "actor_handle",
        "content_rating",
        "default_audience",
        "default_federation",
        "featured",
        "series_count",
        "page_count",
    )
    list_filter = (
        "content_rating",
        "default_audience",
        "default_federation",
        "featured",
    )
    search_fields = ("title", "slug", "actor__handle", "description")
    list_select_related = ("actor",)
    readonly_fields = ("id", "actor", "slug", "created_at", "updated_at")
    filter_horizontal = ("tags",)
    fieldsets = (
        (None, {"fields": ("title", "slug", "actor", "description")}),
        (
            "Publishing defaults",
            {
                "fields": (
                    "content_rating",
                    "default_audience",
                    "default_federation",
                    "require_reply_approval",
                    "update_schedule",
                )
            },
        ),
        (
            "Operations",
            {
                "fields": ("featured", "payment_links", "tags"),
                "description": (
                    "Featured comics appear first in discovery. Payment links are "
                    "managed by the owner through the JSON API."
                ),
            },
        ),
        ("Audit", {"fields": ("id", "created_at", "updated_at")}),
    )
    inlines = (ComicRoleInline, SeriesInline)

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("actor")
            .annotate(
                _series_count=Count("series", distinct=True),
                _page_count=Count("series__pages", distinct=True),
            )
        )

    @admin.display(description="Handle", ordering="actor__handle")
    def actor_handle(self, obj):
        return obj.actor.handle

    @admin.display(description="Series", ordering="_series_count")
    def series_count(self, obj):
        return obj._series_count

    @admin.display(description="Pages", ordering="_page_count")
    def page_count(self, obj):
        return obj._page_count

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class PageInline(admin.TabularInline):
    model = Page
    extra = 0
    can_delete = False
    show_change_link = True
    fields = (
        "position",
        "title",
        "status",
        "audience",
        "federation",
        "published_at",
        "scheduled_for",
    )
    readonly_fields = fields
    ordering = ("position",)

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Series)
class SeriesAdmin(admin.ModelAdmin):
    list_display = ("comic", "title", "slug", "position", "page_count")
    list_filter = ("comic",)
    search_fields = ("title", "slug", "comic__title")
    list_select_related = ("comic",)
    readonly_fields = ("id", "created_at", "updated_at")
    inlines = (PageInline,)

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("comic")
            .annotate(_page_count=Count("pages", distinct=True))
        )

    @admin.display(description="Pages", ordering="_page_count")
    def page_count(self, obj):
        return obj._page_count


@admin.register(Page)
class PageAdmin(admin.ModelAdmin):
    list_display = (
        "series",
        "position",
        "title",
        "status",
        "audience",
        "federation",
        "sensitive",
        "published_at",
        "scheduled_for",
    )
    list_filter = (
        "status",
        "audience",
        "federation",
        "sensitive",
        "series__comic",
    )
    search_fields = (
        "title",
        "transcript",
        "series__title",
        "series__comic__title",
    )
    list_select_related = ("series", "series__comic")
    raw_id_fields = ("series", "chapter", "required_tier")
    readonly_fields = (
        "id",
        "author",
        "status",
        "ap_id",
        "published_at",
        "published_by",
        "scheduled_for",
        "scheduled_by",
        "created_at",
        "updated_at",
    )
    fieldsets = (
        ("Page", {"fields": ("id", "series", "chapter", "position", "title")}),
        (
            "Content",
            {
                "fields": (
                    "transcript",
                    "author_commentary",
                    "content_warning",
                    "sensitive",
                    "audience",
                    "federation",
                )
            },
        ),
        (
            "Access",
            {"fields": ("required_tier", "indexable", "quote_policy", "reply_policy")},
        ),
        (
            "Publishing state",
            {
                "fields": (
                    "status",
                    "ap_id",
                    "published_at",
                    "published_by",
                    "scheduled_for",
                    "scheduled_by",
                ),
                "description": (
                    "Publishing and scheduling transitions use the service-backed "
                    "actions on the page list. Add yourself as an editor on the comic "
                    "to publish as staff."
                ),
            },
        ),
        ("Audit", {"fields": ("author", "created_at", "updated_at")}),
    )
    inlines = (MediaInline,)
    actions = ("publish_selected", "unpublish_selected")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def _run_action(self, request, queryset, func, verb):
        successes = 0
        failures = []
        for page in queryset.select_related("series__comic"):
            try:
                func(request.user, page)
            except ValidationError as exc:
                reasons = []
                if hasattr(exc, "message_dict"):
                    for field, field_messages in exc.message_dict.items():
                        if field in {"used_bytes", "quota_bytes", "needed_bytes"}:
                            continue
                        reasons.extend(str(message) for message in field_messages)
                else:
                    reasons.extend(str(message) for message in exc.messages)
                failures.append(f"{page}: {'; '.join(reasons) or 'invalid page'}")
            except PermissionDenied as exc:
                failures.append(f"{page}: {exc}")
            else:
                successes += 1
        if successes:
            self.message_user(
                request,
                f"{verb} {successes} page{'s' if successes != 1 else ''}.",
                messages.SUCCESS,
            )
        if failures:
            self.message_user(
                request,
                f"Could not {verb.lower()} some pages: " + " | ".join(failures),
                messages.ERROR,
            )

    @admin.action(description="Publish selected pages")
    def publish_selected(self, request, queryset):
        self._run_action(request, queryset, publish_page, "Published")

    @admin.action(description="Unpublish selected pages")
    def unpublish_selected(self, request, queryset):
        self._run_action(request, queryset, unpublish_page, "Unpublished")


@admin.register(ComicRole)
class ComicRoleAdmin(admin.ModelAdmin):
    list_display = ("comic", "user", "role", "created_at")
    list_filter = ("role",)
    search_fields = ("comic__title", "user__email")
    list_select_related = ("comic", "user")
    raw_id_fields = ("comic", "user")
    readonly_fields = ("created_at",)
    fieldsets = (
        (
            None,
            {
                "fields": ("comic", "user", "role", "created_at"),
                "description": (
                    "Operator-only escape hatch: changing the owner role here does "
                    "not reassign a Stripe subscription or billing customer."
                ),
            },
        ),
    )


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    search_fields = ("name", "slug")
    readonly_fields = ("id",)
    prepopulated_fields = {"slug": ("name",)}
    ordering = ("name",)


@admin.register(QuoteRequest)
class QuoteRequestAdmin(admin.ModelAdmin):
    list_display = ("page", "series", "actor", "status", "created_at")
    list_filter = ("status",)
    search_fields = (
        "page__series__comic__title",
        "page__series__title",
        "actor__ap_id",
        "quote_id",
    )
    list_select_related = ("page__series", "actor")
    fields = (
        "id",
        "page",
        "actor",
        "quote_id",
        "activity_id",
        "authorization_id",
        "status",
        "created_at",
    )
    readonly_fields = fields

    @admin.display(description="Series", ordering="page__series__title")
    def series(self, obj):
        return obj.page.series

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
