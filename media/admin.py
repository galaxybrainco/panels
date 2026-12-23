import logging

from django.contrib import admin
from django.core.files.storage import default_storage

from media.models import Media

logger = logging.getLogger(__name__)


class MediaInline(admin.TabularInline):
    model = Media
    extra = 0
    can_delete = False
    show_change_link = True
    fields = ("position", "alt_text", "content_type", "width", "height", "bytes")
    readonly_fields = fields
    ordering = ("position",)

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Media)
class MediaAdmin(admin.ModelAdmin):
    list_display = (
        "page",
        "position",
        "alt_preview",
        "content_type",
        "dimensions",
        "bytes",
        "created_at",
    )
    list_filter = ("content_type",)
    search_fields = (
        "page__title",
        "page__series__title",
        "page__series__comic__title",
        "alt_text",
    )
    list_select_related = ("page__series__comic",)
    fields = (
        "id",
        "page",
        "position",
        "alt_text",
        "original",
        "content_type",
        "width",
        "height",
        "bytes",
        "sha256",
        "created_at",
        "updated_at",
    )
    readonly_fields = (
        "id",
        "page",
        "original",
        "content_type",
        "width",
        "height",
        "bytes",
        "sha256",
        "created_at",
        "updated_at",
    )

    @admin.display(description="Alt text")
    def alt_preview(self, obj):
        if len(obj.alt_text) > 60:
            return f"{obj.alt_text[:60]}…"
        return obj.alt_text

    @admin.display(description="Dimensions")
    def dimensions(self, obj):
        return f"{obj.width}×{obj.height}"

    def has_add_permission(self, request):
        return False

    @staticmethod
    def _delete_file(name):
        if not name:
            return
        try:
            default_storage.delete(name)
        except Exception:
            logger.warning("Failed to delete media file %s", name)

    def delete_model(self, request, obj):
        name = obj.original.name
        super().delete_model(request, obj)
        self._delete_file(name)

    def delete_queryset(self, request, queryset):
        names = [name for name in queryset.values_list("original", flat=True) if name]
        super().delete_queryset(request, queryset)
        for name in names:
            self._delete_file(name)
