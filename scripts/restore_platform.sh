#!/usr/bin/env bash
source "$(dirname "$0")/local_context.sh"
[[ ( $# == 2 || $# == 3 ) && -s "$1" && -s "$2" ]] || {
  echo "Usage: restore_platform.sh platform.dump[.gpg] platform_keys.json [backup.key]" >&2
  exit 1
}
docker info >/dev/null
if [[ -e "$state" ]] || docker inspect "k3d-$cluster-server-0" >/dev/null 2>&1; then
  echo "Restore requires an unused deployd-* name and free ports." >&2
  exit 1
fi
mkdir -p "$ROOT/.local"
stage="$(mktemp -d "$ROOT/.local/restore.XXXXXXXX")"
trap 'rm -rf "$stage"; unlink "$KUBECONFIG"' EXIT
if [[ "$1" == *.gpg ]]; then
  [[ -s "${3:-}" ]] || { echo "Supply the backup key as argument three." >&2; exit 1; }
  gpg --batch --pinentry-mode loopback --passphrase-file "$3" --decrypt "$1" > "$stage/restore.dump"
else
  cp "$1" "$stage/restore.dump"
fi
docker run --rm -i --network none postgres:16-alpine pg_restore --list < "$stage/restore.dump" >/dev/null
python3 - "$2" "$stage/platform_keys.json" <<'PY'
import json
import os
import secrets
import sys
from pathlib import Path

keys = json.loads(Path(sys.argv[1]).read_text())
if not keys.get("SECRETS_MASTER_KEY"):
    raise SystemExit("Missing original encryption key.")
keys.setdefault("OPERATOR_EMAIL", os.getenv("OPERATOR_EMAIL") or "user")
if "OPERATOR_PASSWORD" not in keys:
    keys["OPERATOR_PASSWORD"] = secrets.token_urlsafe(24)
keys["POSTGRES_PASSWORD"] = secrets.token_urlsafe(32)
keys["SESSION_SIGNING_KEY"] = secrets.token_urlsafe(48)
keys["INTERNAL_API_TOKEN"] = secrets.token_urlsafe(48)
Path(sys.argv[2]).write_text(json.dumps(keys))
PY
mv -T "$stage" "$state"
"$ROOT/scripts/start_local.sh"
