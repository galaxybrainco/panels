#!/usr/bin/env bash
set -euo pipefail

if [ $# -ne 1 ]; then
  echo "usage: $0 <staging|production>" >&2
  exit 2
fi

target="$1"
case "$target" in
  staging)
    app="panels-staging"
    db="panels-staging-db"
    ;;
  production)
    app="panels-production"
    db="panels-production-db"
    ;;
  *)
    echo "unknown environment: $target" >&2
    exit 2
    ;;
esac

region="${FLY_REGION:-iad}"
org="${FLY_ORG:-galaxy-brain}"

if ! command -v flyctl >/dev/null 2>&1; then
  echo "flyctl is required: https://fly.io/docs/flyctl/install/" >&2
  exit 1
fi

DJANGO_SECRET_KEY="${DJANGO_SECRET_KEY:-$(python3 -c 'import secrets; print(secrets.token_urlsafe(64))')}"
FIELD_ENCRYPTION_KEY="${FIELD_ENCRYPTION_KEY:-$(python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')}"
DJANGO_EMAIL_BACKEND="${DJANGO_EMAIL_BACKEND:-django.core.mail.backends.smtp.EmailBackend}"
POSTMARK_SERVER_TOKEN="${POSTMARK_SERVER_TOKEN:?set POSTMARK_SERVER_TOKEN to the Postmark server token}"
DEFAULT_FROM_EMAIL="${DEFAULT_FROM_EMAIL:?set DEFAULT_FROM_EMAIL to a verified Postmark sender}"
EMAIL_HOST="${EMAIL_HOST:-smtp.postmarkapp.com}"
EMAIL_PORT="${EMAIL_PORT:-587}"
EMAIL_USE_TLS="${EMAIL_USE_TLS:-True}"
EMAIL_HOST_USER="${EMAIL_HOST_USER:-$POSTMARK_SERVER_TOKEN}"
EMAIL_HOST_PASSWORD="${EMAIL_HOST_PASSWORD:-$POSTMARK_SERVER_TOKEN}"

MEDIA_STORAGE_BUCKET="${MEDIA_STORAGE_BUCKET:?set MEDIA_STORAGE_BUCKET (Bunny storage zone)}"
MEDIA_STORAGE_ENDPOINT_URL="${MEDIA_STORAGE_ENDPOINT_URL:?set MEDIA_STORAGE_ENDPOINT_URL (Bunny S3 endpoint)}"
MEDIA_STORAGE_ACCESS_KEY="${MEDIA_STORAGE_ACCESS_KEY:?set MEDIA_STORAGE_ACCESS_KEY}"
MEDIA_STORAGE_SECRET_KEY="${MEDIA_STORAGE_SECRET_KEY:?set MEDIA_STORAGE_SECRET_KEY}"
MEDIA_STORAGE_REGION="${MEDIA_STORAGE_REGION:-de}"

echo "==> Creating app $app"
flyctl apps create "$app" --org "$org" 2>/dev/null || true

echo "==> Ensuring Managed Postgres $db"
mpg_id=$(flyctl mpg list --org "$org" --json | python3 -c 'import json, sys; name = sys.argv[1]; print(next((c["id"] for c in json.load(sys.stdin) if c["name"] == name), ""))' "$db")
if [ -z "$mpg_id" ]; then
  mpg_args=(
    mpg create
    --name "$db"
    --org "$org"
    --region "$region"
    --pg-major-version "${MPG_MAJOR_VERSION:-17}"
    --plan "${MPG_PLAN:-Dev-256}"
  )
  if [ -n "${MPG_VOLUME_SIZE:-}" ]; then
    mpg_args+=(--volume-size "$MPG_VOLUME_SIZE")
  fi
  flyctl "${mpg_args[@]}" >/dev/null
  mpg_id=$(flyctl mpg list --org "$org" --json | python3 -c 'import json, sys; name = sys.argv[1]; print(next((c["id"] for c in json.load(sys.stdin) if c["name"] == name), ""))' "$db")
fi

echo "==> Attaching $db to $app (sets DATABASE_URL)"
if [ -z "$mpg_id" ]; then
  echo "could not resolve Managed Postgres cluster $db" >&2
  exit 1
fi
flyctl mpg attach "$mpg_id" --app "$app" --hide-connection-string 2>/dev/null || true

secrets=(
  "DJANGO_SECRET_KEY=$DJANGO_SECRET_KEY"
  "FIELD_ENCRYPTION_KEY=$FIELD_ENCRYPTION_KEY"
  "DJANGO_EMAIL_BACKEND=$DJANGO_EMAIL_BACKEND"
  "DEFAULT_FROM_EMAIL=$DEFAULT_FROM_EMAIL"
  "EMAIL_HOST=$EMAIL_HOST"
  "EMAIL_PORT=$EMAIL_PORT"
  "EMAIL_USE_TLS=$EMAIL_USE_TLS"
  "EMAIL_HOST_USER=$EMAIL_HOST_USER"
  "EMAIL_HOST_PASSWORD=$EMAIL_HOST_PASSWORD"
  "MEDIA_STORAGE_BUCKET=$MEDIA_STORAGE_BUCKET"
  "MEDIA_STORAGE_ENDPOINT_URL=$MEDIA_STORAGE_ENDPOINT_URL"
  "MEDIA_STORAGE_ACCESS_KEY=$MEDIA_STORAGE_ACCESS_KEY"
  "MEDIA_STORAGE_SECRET_KEY=$MEDIA_STORAGE_SECRET_KEY"
  "MEDIA_STORAGE_REGION=$MEDIA_STORAGE_REGION"
)
for name in \
  MEDIA_STORAGE_CUSTOM_DOMAIN MEDIA_CDN_BASE_URL \
  BILLING_ENABLED BILLING_PRICE_MONTHLY BILLING_PRICE_ANNUAL \
  BILLING_STORAGE_ADDON_PRICE STRIPE_SECRET_KEY STRIPE_WEBHOOK_SECRET \
  WEBSUB_HUB_URL INSTANCE_OPEN_REGISTRATIONS; do
  if [ -n "${!name:-}" ]; then
    secrets+=("$name=${!name}")
  fi
done

echo "==> Setting secrets on $app"
flyctl secrets set --app "$app" "${secrets[@]}"

echo "Next steps:"
echo "  1. Configure the GitHub '$target' environment with FLY_API_TOKEN."
echo "  2. Deploy: flyctl deploy --config fly.${target}.toml --remote-only"
echo "  3. Set up Postgres backups: flyctl mpg backup list $mpg_id"
echo "  4. Confirm the Postmark sender is verified and Bunny pull-zone cache headers are set."
