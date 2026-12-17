#!/bin/sh
# Seed both demo cases from the recorded replay fixtures on first start, then serve.
# No LLM and no API key are used: provider is `replay` throughout.
set -eu

STORAGE=/app/storage
MARKER="$STORAGE/.demo-seeded"
mkdir -p "$STORAGE"

# JWT secret: use the one given; otherwise generate a random 64-hex-char secret once and keep
# it in the (private) storage volume so tokens survive a restart. Nothing is committed.
if [ -z "${SAAKSHYA_JWT_SECRET:-}" ]; then
    if [ ! -s "$STORAGE/.jwt-secret" ]; then
        (umask 077; head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' > "$STORAGE/.jwt-secret")
    fi
    SAAKSHYA_JWT_SECRET="$(cat "$STORAGE/.jwt-secret")"
    export SAAKSHYA_JWT_SECRET
fi

if [ ! -f "$MARKER" ]; then
    echo "[entrypoint] first start: seeding the demo cases (replay fixtures, no LLM)"
    # Anything left by an interrupted start (DB, WAL files, output folders) is discarded, so
    # the demo always starts at v1; only the JWT secret is kept. The marker is written last.
    find "$STORAGE" -mindepth 1 -maxdepth 1 ! -name .jwt-secret -exec rm -rf {} +
    saakshya users sync
    for entry in tonbo:10 govindah:1; do
        slug="${entry%%:*}"
        bid="${entry##*:}"
        echo "[entrypoint] case $slug (bid $bid crore)"
        saakshya seed "$slug" --allow-missing
        saakshya extract "$slug" --provider replay
        saakshya analyse "$slug" --bid "$bid"
        saakshya render "$slug" --provider replay
    done
    # The scorecard may report failed items (exit 1); that must not stop the demo.
    set +e
    saakshya eval all --no-determinism
    rc=$?
    set -e
    echo "[entrypoint] eval all exited $rc"
    date -u +%Y-%m-%dT%H:%M:%SZ > "$MARKER"
else
    echo "[entrypoint] storage already seeded; skipping"
fi

exec uvicorn "saakshya.api.app:create_app" --factory --host 0.0.0.0 --port 8000
