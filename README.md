# Panels

Community-first, multi-tenant Django platform for hosting webcomics that are
first-class citizens of the fediverse.

Panels gives every comic its own ActivityPub actor, serves a clean paged reader,
and federates pages as Mastodon-legible `Note` objects. It supports local
accounts, follows, likes, boosts, threaded replies, moderation, memberships
through Ko-fi and Buy Me a Coffee, per-comic Stripe plans, and a Mastodon-parity
moderation suite.

## Status

v1 is feature-complete and staging deployment is in progress. OAuth 2.1/OIDC is
intentionally deferred until there is a client API. See the development plan for
the full scope and phasing.

## Stack

- Django 6.1 on PostgreSQL
- Django Tasks with the database-backed worker
- Bunny Storage/CDN for media
- ActivityPub, WebFinger, NodeInfo, HTTP Signatures, and the FEPs listed in
  [FEDERATION.md](FEDERATION.md)

## Local development

Requirements: Python 3.14+, [uv](https://docs.astral.sh/uv/), Docker, and
PostgreSQL 18 (or the bundled Compose service).

```bash
cp .env.example .env
docker compose up -d db
uv sync
uv run python manage.py migrate
uv run python manage.py runserver
```

Run the background worker in a second shell:

```bash
uv run python manage.py db_worker
```

The default `.env.example` uses the console email backend and local media
storage, so no external services are required for local development.

## Staff OIDC login

Staff can sign in through an OpenID Connect provider (Pocket ID by default) at
`/login/oidc`; `/admin/login/` redirects there when OIDC is configured. Register
the redirect URI `<instance-url>/complete/oidc` with the provider. OIDC accounts
whose `groups` claim intersects `OIDC_ADMIN_GROUPS` are promoted to staff and
superusers.

Configure with these environment variables (see `.env.example`):

| Variable | Default | Purpose |
| --- | --- | --- |
| `OIDC_ENDPOINT` | `https://auth.galaxybrain.co` | Issuer/base URL for discovery |
| `OIDC_CLIENT_ID` | empty | OIDC client ID |
| `OIDC_CLIENT_SECRET` | empty | OIDC client secret |
| `OIDC_AUTHORIZATION_URL` | empty | Override discovery authorization endpoint |
| `OIDC_TOKEN_URL` | empty | Override discovery token endpoint |
| `OIDC_USERINFO_URL` | empty | Override discovery userinfo endpoint |
| `OIDC_JWKS_URL` | empty | Override discovery JWKS endpoint |
| `OIDC_ADMIN_GROUPS` | `admins` | Comma-separated groups granted staff access |

## Tests and lint

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
```

## Documentation

- [Development plan](webcomic-fediverse-plan.md)
- [Federation capabilities](FEDERATION.md)
- [Deployment](docs/deployment.md)
- [Implementation plans](docs/superpowers/plans/)
- [Design specs](docs/superpowers/specs/)

## License

BSD 3-Clause. See [LICENSE](LICENSE).
