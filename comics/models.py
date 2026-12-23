from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction
from django.db.models import Q
from django.utils.text import slugify

from core.models import UUIDModel
from federation.activitypub import Audience


class ContentRating(models.TextChoices):
    ALL_AGES = "all_ages", "All ages"
    TEEN = "teen", "Teen"


class FederationMode(models.TextChoices):
    FEDERATED = "federated", "Federated"
    LOCAL_ONLY = "local_only", "Local only"


class Tag(UUIDModel):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=100, unique=True)

    def __str__(self):
        return self.name


class Comic(UUIDModel):
    actor = models.OneToOneField(
        "actors.Actor", on_delete=models.PROTECT, related_name="comic"
    )
    title = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255, unique=True)
    description = models.TextField(blank=True, default="")
    content_rating = models.CharField(
        max_length=16, choices=ContentRating.choices, default=ContentRating.ALL_AGES
    )
    update_schedule = models.JSONField(default=dict, blank=True)
    default_audience = models.CharField(
        max_length=16, choices=Audience.choices, default=Audience.PUBLIC
    )
    default_federation = models.CharField(
        max_length=16,
        choices=FederationMode.choices,
        default=FederationMode.FEDERATED,
    )
    require_reply_approval = models.BooleanField(default=False)
    featured = models.BooleanField(default=False)
    tags = models.ManyToManyField(Tag, blank=True, related_name="comics")
    payment_links = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["title", "id"]

    def __str__(self):
        return self.title

    def set_tags(self, names):
        tags = []
        seen_slugs = set()
        for raw in names or ():
            name = str(raw or "").strip()[:100]
            if not name:
                continue
            slug = slugify(name)[:100]
            if not slug or slug in seen_slugs:
                continue
            seen_slugs.add(slug)
            tag = Tag.objects.filter(slug=slug).first()
            if tag is None:
                try:
                    with transaction.atomic():
                        tag = Tag.objects.create(name=name, slug=slug)
                except IntegrityError:
                    tag = Tag.objects.filter(slug=slug).first()
                    if tag is None:
                        raise
            tags.append(tag)
        self.tags.set(tags)


class ComicRole(models.Model):
    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        EDITOR = "editor", "Editor"
        CONTRIBUTOR = "contributor", "Contributor"
        MODERATOR = "moderator", "Moderator"

    comic = models.ForeignKey(Comic, on_delete=models.CASCADE, related_name="roles")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="comic_roles"
    )
    role = models.CharField(max_length=16, choices=Role.choices)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["comic", "user"], name="unique_user_role_per_comic"
            ),
            models.UniqueConstraint(
                fields=["comic"],
                condition=Q(role="owner"),
                name="one_owner_per_comic",
            ),
        ]

    def __str__(self):
        return f"{self.user} is {self.role} of {self.comic}"


class Series(UUIDModel):
    comic = models.ForeignKey(Comic, on_delete=models.CASCADE, related_name="series")
    title = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255)
    description = models.TextField(blank=True, default="")
    position = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["comic", "slug"], name="unique_series_slug_per_comic"
            ),
            models.UniqueConstraint(
                fields=["comic", "position"], name="unique_series_position"
            ),
        ]
        ordering = ["comic", "position", "id"]
        verbose_name_plural = "series"

    def __str__(self):
        return self.title


class Chapter(UUIDModel):
    series = models.ForeignKey(
        Series, on_delete=models.CASCADE, related_name="chapters"
    )
    title = models.CharField(max_length=255)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["series", "position"], name="unique_chapter_position"
            )
        ]
        ordering = ["series", "position"]

    def __str__(self):
        return self.title


class ReplyPolicy(models.TextChoices):
    EVERYONE = "everyone", "Everyone"
    FOLLOWERS = "followers", "Followers"
    NOBODY = "nobody", "Nobody"


class QuotePolicy(models.TextChoices):
    ALLOW = "allow", "Allow"
    MANUAL = "manual", "Manual approval"
    DENY = "deny", "Deny"


class PageStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    SCHEDULED = "scheduled", "Scheduled"
    PUBLISHED = "published", "Published"


class Page(UUIDModel):
    series = models.ForeignKey(Series, on_delete=models.CASCADE, related_name="pages")
    chapter = models.ForeignKey(
        Chapter,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pages",
    )
    position = models.PositiveIntegerField(default=0)
    title = models.CharField(max_length=255, blank=True, default="")
    transcript = models.TextField(blank=True, default="")
    author_commentary = models.TextField(blank=True, default="")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="authored_pages",
    )
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="published_pages",
    )
    scheduled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="scheduled_pages",
    )
    status = models.CharField(
        max_length=16, choices=PageStatus.choices, default=PageStatus.DRAFT
    )
    audience = models.CharField(
        max_length=16, choices=Audience.choices, default=Audience.PUBLIC
    )
    indexable = models.BooleanField(default=True)
    quote_policy = models.CharField(
        max_length=16, choices=QuotePolicy.choices, default=QuotePolicy.MANUAL
    )
    reply_policy = models.CharField(
        max_length=16, choices=ReplyPolicy.choices, default=ReplyPolicy.EVERYONE
    )
    required_tier = models.ForeignKey(
        "memberships.Tier",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pages",
    )
    federation = models.CharField(
        max_length=16,
        choices=FederationMode.choices,
        default=FederationMode.FEDERATED,
    )
    content_warning = models.CharField(max_length=255, blank=True, default="")
    sensitive = models.BooleanField(default=False)
    ap_id = models.URLField(blank=True, default="")
    scheduled_for = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["series", "position"], name="unique_page_position"
            )
        ]
        indexes = [
            models.Index(fields=["status", "scheduled_for"], name="page_due_idx")
        ]
        ordering = ["series", "position", "id"]

    def clean(self):
        super().clean()
        if (
            self.required_tier_id
            and self.required_tier.comic_id != self.series.comic_id
        ):
            raise ValidationError(
                {"required_tier": "The tier must belong to the page's comic."}
            )

    def __str__(self):
        return f"{self.series} #{self.position}"


class QuoteStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"


class QuoteRequest(UUIDModel):
    page = models.ForeignKey(
        Page, on_delete=models.CASCADE, related_name="quote_requests"
    )
    actor = models.ForeignKey(
        "actors.Actor", on_delete=models.CASCADE, related_name="quote_requests"
    )
    quote_id = models.URLField(unique=True)
    activity_id = models.CharField(max_length=255, blank=True, default="")
    authorization_id = models.CharField(max_length=255, blank=True, default="")
    status = models.CharField(
        max_length=16, choices=QuoteStatus.choices, default=QuoteStatus.PENDING
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class PageView(UUIDModel):
    page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name="views")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="page_views",
    )
    session_hash = models.CharField(max_length=64, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["page", "created_at"])]
        ordering = ["-created_at"]
