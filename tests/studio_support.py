from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages

from comics.models import ComicRole
from comics.services import create_comic, create_series


def make_user(email="owner@example.com", **extra):
    return get_user_model().objects.create_user(email=email, password="x", **extra)


def make_comic(owner=None, slug="lunarbaboon", *, series=True, **fields):
    owner = owner or make_user("owner@example.com")
    title = fields.pop("title", "Lunar Baboon")
    comic = create_comic(owner, slug, title, **fields)
    series_obj = create_series(owner, comic, "Main Story") if series else None
    return owner, comic, series_obj


def add_role(comic, user, role):
    return ComicRole.objects.create(comic=comic, user=user, role=role)


def comic_form_data(**overrides):
    data = {
        "title": "Lunar Baboon",
        "description": "A comic about the moon.",
        "content_rating": "all_ages",
        "default_audience": "public",
        "default_federation": "federated",
        "tag_names": "",
    }
    data.update(overrides)
    return data


def page_form_data(**overrides):
    data = {
        "title": "Page One",
        "chapter": "",
        "transcript": "",
        "author_commentary": "",
        "content_warning": "",
        "sensitive": "",
        "audience": "public",
        "federation": "federated",
    }
    data.update(overrides)
    return data


def form_errors(response):
    errors = response.context["form"].errors if response.context else {}
    return {key: list(values) for key, values in errors.items()}


def message_texts(response):
    return [str(message) for message in get_messages(response.wsgi_request)]
