from django import forms
from django.core.exceptions import ValidationError
from django.utils.text import slugify

from actors.handles import validate_handle
from actors.models import Actor
from comics.collaboration import ASSIGNABLE_ROLES
from comics.models import Comic, ComicRole, Page, Series

MAX_TAGS = 20
MAX_TAG_LENGTH = 100
ASSIGNABLE_ROLE_CHOICES = [
    choice for choice in ComicRole.Role.choices if choice[0] in ASSIGNABLE_ROLES
]


class ComicForm(forms.ModelForm):
    tag_names = forms.CharField(
        required=False,
        label="Tags",
        help_text="Comma-separated, up to 20. For example: fantasy, comedy, sci-fi.",
        widget=forms.TextInput(
            attrs={"placeholder": "fantasy, comedy, science fiction"}
        ),
    )
    field_order = [
        "title",
        "description",
        "content_rating",
        "default_audience",
        "default_federation",
        "tag_names",
    ]

    class Meta:
        model = Comic
        fields = [
            "title",
            "description",
            "content_rating",
            "default_audience",
            "default_federation",
        ]
        widgets = {"description": forms.Textarea(attrs={"rows": 4})}
        help_texts = {
            "description": "Shown on your comic page and in discovery.",
            "default_audience": "New pages start with this audience.",
            "default_federation": "New pages start with this federation mode.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance is not None and not self.instance._state.adding:
            names = self.instance.tags.order_by("name").values_list("name", flat=True)
            self.fields["tag_names"].initial = ", ".join(names)

    def clean_tag_names(self):
        raw = self.cleaned_data.get("tag_names") or ""
        names = []
        seen = set()
        for part in raw.split(","):
            name = part.strip()
            if not name:
                continue
            if len(name) > MAX_TAG_LENGTH:
                raise ValidationError(
                    f"Each tag must be {MAX_TAG_LENGTH} characters or fewer."
                )
            key = slugify(name)
            if not key or key in seen:
                continue
            seen.add(key)
            names.append(name)
        if len(names) > MAX_TAGS:
            raise ValidationError(f"Use at most {MAX_TAGS} tags.")
        return names


class ComicCreateForm(ComicForm):
    handle = forms.CharField(
        max_length=32,
        label="Comic handle",
        help_text=(
            "Your comic's address and fediverse handle: lowercase letters, digits, "
            "and underscores, 3-32 characters. Cannot be changed later."
        ),
        widget=forms.TextInput(
            attrs={
                "autocomplete": "off",
                "spellcheck": "false",
                "placeholder": "mycomic",
            }
        ),
    )
    field_order = [
        "handle",
        "title",
        "description",
        "content_rating",
        "default_audience",
        "default_federation",
        "tag_names",
    ]

    def clean_handle(self):
        handle = validate_handle(self.cleaned_data.get("handle", ""))
        if Comic.objects.filter(slug=handle).exists():
            raise ValidationError("That comic handle is already taken.")
        if Actor.objects.filter(handle=handle, domain="").exists():
            raise ValidationError("That handle is already taken.")
        return handle


class SeriesForm(forms.ModelForm):
    class Meta:
        model = Series
        fields = ["title", "slug", "description"]
        widgets = {"description": forms.Textarea(attrs={"rows": 4})}
        help_texts = {
            "title": "The public name of this series.",
            "description": "Optional summary shown in your studio.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.is_edit = self.instance is not None and not self.instance._state.adding
        if self.is_edit:
            self.fields["slug"].disabled = True
            self.fields["slug"].help_text = "Series URLs do not change after creation."
        else:
            self.fields["slug"].required = False
            self.fields[
                "slug"
            ].help_text = "Optional. Leave blank to generate it from the title."

    def clean_slug(self):
        if self.is_edit:
            return self.instance.slug
        slug = (self.cleaned_data.get("slug") or "").strip()
        if not slug:
            slug = slugify(self.cleaned_data.get("title") or "")
        return slug

    def clean(self):
        cleaned = super().clean()
        if not self.is_edit and not cleaned.get("slug"):
            self.add_error("slug", "A series slug is required.")
        return cleaned


class PageForm(forms.ModelForm):
    class Meta:
        model = Page
        fields = [
            "title",
            "chapter",
            "transcript",
            "author_commentary",
            "content_warning",
            "sensitive",
            "audience",
            "federation",
        ]
        widgets = {
            "transcript": forms.Textarea(attrs={"rows": 6}),
            "author_commentary": forms.Textarea(attrs={"rows": 4}),
        }
        labels = {
            "transcript": "Transcript",
            "author_commentary": "Author commentary",
            "content_warning": "Content warning",
            "sensitive": "Sensitive content",
            "audience": "Audience",
            "federation": "Federation",
        }
        help_texts = {
            "transcript": "Optional text alternative for the page.",
            "author_commentary": "Optional notes shown below the page.",
            "content_warning": "Required when Sensitive content is checked.",
            "sensitive": "Mark this page as sensitive content.",
            "audience": "Who can read this page on the site.",
            "federation": "Whether this page is shared to the fediverse when published.",
        }

    def __init__(self, *args, series=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.is_edit = self.instance is not None and not self.instance._state.adding
        series = series or getattr(self.instance, "series", None)
        if series is not None:
            self.fields["chapter"].queryset = series.chapters.all()
        if self.is_edit:
            self.fields["chapter"].disabled = True
            self.fields[
                "chapter"
            ].help_text = "Chapter cannot be changed after the page is created."
        else:
            self.fields["chapter"].required = False


class ScheduleForm(forms.Form):
    scheduled_for = forms.DateTimeField(
        label="Schedule for",
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local"},
            format="%Y-%m-%dT%H:%M",
        ),
        input_formats=[
            "%Y-%m-%dT%H:%M",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%Y-%m-%d %H:%M:%S",
        ],
        help_text="Uses the site timezone (UTC unless configured otherwise).",
    )


class MediaUploadForm(forms.Form):
    file = forms.FileField(
        label="Image",
        widget=forms.ClearableFileInput(
            attrs={"accept": "image/jpeg,image/png,image/webp,image/gif"}
        ),
        help_text="JPEG, PNG, WebP, or GIF, within the upload and storage limits.",
    )
    alt_text = forms.CharField(
        label="Alt text",
        max_length=500,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text=(
            "Describe what happens in this image for readers using screen readers. "
            "Required before publishing."
        ),
    )


class MediaAltForm(forms.Form):
    alt_text = forms.CharField(
        label="Alt text",
        max_length=500,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text="Describe what happens in this image for screen readers.",
    )


class CollaboratorInviteForm(forms.Form):
    email = forms.EmailField(
        label="Email",
        help_text="The email address of an existing local account.",
    )
    role = forms.ChoiceField(label="Role", choices=ASSIGNABLE_ROLE_CHOICES)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].widget.attrs.update(
            {"placeholder": "artist@example.com", "autocomplete": "off"}
        )


class CollaboratorRoleForm(forms.Form):
    role = forms.ChoiceField(label="Role", choices=ASSIGNABLE_ROLE_CHOICES)
