# Deploying to Fly.io

Two Fly apps in the `galaxy-brain` org: `panels-staging` and
`panels-production`. Each app runs a web process, a Django Tasks (`db_worker`)
process, and a Managed Postgres cluster.

## Prerequisites

- `flyctl` installed and authenticated. For the shared org, use the
  `galaxy-brain` org token or `fly-org` wrapper.
- A Postmark server token and a verified Postmark sender address.
- A Bunny Storage zone and pull zone (staging and production should use
  separate zones).
- Docker for local image builds, or use Fly's remote builder.

Fly app names are globally unique. Check availability before the first deploy:

```bash
flyctl apps list --org galaxy-brain
```

If `panels-staging` or `panels-production` is taken, update `fly.*.toml`,
`.github/workflows/deploy.yml`, `tests/test_deploy_config.py`, and this document
together.

## Email: Postmark

Staging and production use Postmark SMTP. The server token is both the SMTP
username and password:

```bash
export DJANGO_EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
export EMAIL_HOST=smtp.postmarkapp.com
export EMAIL_PORT=587
export EMAIL_USE_TLS=True
export POSTMARK_SERVER_TOKEN=...
export DEFAULT_FROM_EMAIL=panels@your-verified-domain.example
```

`DEFAULT_FROM_EMAIL` must be a verified Postmark sender. Account verification is
mandatory, so an unverified sender blocks signup.

## Media: Bunny is required

Fly local disks are ephemeral. Production settings refuse to start without
remote media storage, so set all of these before bootstrapping:

```bash
export MEDIA_STORAGE_BUCKET=...
export MEDIA_STORAGE_ENDPOINT_URL=https://ny-s3.storage.bunnycdn.com
export MEDIA_STORAGE_ACCESS_KEY=...
export MEDIA_STORAGE_SECRET_KEY=...
export MEDIA_STORAGE_REGION=ny
export MEDIA_STORAGE_CUSTOM_DOMAIN=your-pull-zone.b-cdn.net
export MEDIA_CDN_BASE_URL=https://your-pull-zone.b-cdn.net
```

`MEDIA_STORAGE_CUSTOM_DOMAIN` is a hostname without a scheme; the storage
backend adds `https://`. `MEDIA_CDN_BASE_URL` includes the scheme and is used for
page and derivative URLs.

Set immutable `Cache-Control` headers on the Bunny pull zone. The Bunny S3 API
does not accept object-level cache headers.

## First-time bootstrap

Run once per environment from the deploy worktree. The script creates the app
and Managed Postgres cluster, attaches `DATABASE_URL`, and sets required
secrets. It generates `DJANGO_SECRET_KEY` and `FIELD_ENCRYPTION_KEY` when not
supplied.

```bash
FLY_ORG=galaxy-brain ./scripts/fly_bootstrap.sh staging
FLY_ORG=galaxy-brain ./scripts/fly_bootstrap.sh production
```

The script requires `POSTMARK_SERVER_TOKEN`, `DEFAULT_FROM_EMAIL`, and the four
required `MEDIA_STORAGE_*` values. Optionally export Stripe, Bunny CDN, WebSub,
and registration settings first; the script forwards them when present.

Secrets are stored in Fly; nothing sensitive is committed.

## Deploying

- Staging deploys automatically on pushes to `main`.
- Production deploys from a `v*` tag or a manual **Deploy** workflow run.
- Both workflows use a GitHub `FLY_API_TOKEN` secret scoped to the matching
  GitHub Environment (`staging` / `production`). Configure required reviewers
  on the `production` environment for approval gating.

Manual deploys:

```bash
flyctl deploy --config fly.staging.toml --remote-only
flyctl deploy --config fly.production.toml --remote-only
```

Each deploy runs `migrate` and `createcachetable` as a Fly release command
before switching traffic. `/healthz` checks the database and cache; failed
checks return 503 and keep the app unhealthy.

## Choose the production domain before federating

`INSTANCE_URL` is baked into ActivityPub actor IDs, object IDs, and key
documents. Moving from `panels-production.fly.dev` to a custom domain after real
accounts or follows exist breaks federation identity. Choose the canonical
production domain first, then set `INSTANCE_URL`, `DJANGO_ALLOWED_HOSTS`, and
`DJANGO_CSRF_TRUSTED_ORIGINS` before the first production federation.

```bash
flyctl certs add panels.example.com -a panels-production
```

Staging can stay on `panels-staging.fly.dev`; it is a disposable test instance.

## Operations

```bash
flyctl status -a panels-production
flyctl logs -a panels-production
flyctl mpg backup list <cluster-id>
flyctl ssh console -a panels-production     # run manage.py commands
flyctl scale show -a panels-production
```

Both apps run a worker process for Django Tasks. Scaling the web process does
not scale the worker; use `flyctl scale count worker=1`.

## Notes

- `primary_region = "iad"` in both configs; change it before first deploy if
  you need a different region.
- Production keeps one web machine warm; staging auto-stops idle web machines.
- Configure Postgres backups and perform a restore drill before inviting beta
  users.
