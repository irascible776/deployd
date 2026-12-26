#!/usr/bin/env bash
source "$(dirname "$0")/local_context.sh"
destination="${DEPLOYD_BACKUP_DIR:-$ROOT/.local/backups}"
retention="${DEPLOYD_BACKUP_DAYS:-14}"
[[ "$retention" =~ ^[1-9][0-9]*$ ]] || exit 2
if [[ -n "${DEPLOYD_BACKUP_DIR:-}" ]]; then
  mountpoint -q "$destination" || { echo "Backup mount unavailable" >&2; exit 1; }
fi
if [[ "${1:-}" == --legacy ]]; then
  keys="$ROOT/.local/platform_keys.json"
  cluster=legacy
  dump=(docker exec ghostship-postgres pg_dump -U ghostship -d ghostship -Fc)
else
  require_managed_cluster
  use_cluster
  keys="$state/platform_keys.json"
  dump=(kubectl exec -n "$namespace" platform-db-0 -- pg_dump -U ghostship -d ghostship -Fc)
fi
[[ -s "$keys" ]] || { echo "Missing encryption keys." >&2; exit 1; }
key_dir="${DEPLOYD_KEY_DIR:-$ROOT/.local/backup_keys}"
mkdir -p "$destination" "$key_dir"
key="$key_dir/$cluster.key"
if [[ ! -s "$key" ]]; then
  if compgen -G "$destination/$cluster.*.dump.gpg" >/dev/null; then
    echo "Restore the existing backup key first" >&2
    exit 1
  fi
  (set -o noclobber; python3 -c 'import secrets; print(secrets.token_urlsafe(48))' >"$key")
fi
temporary="$(mktemp "$destination/.$cluster.XXXXXXXX")"
trap 'rm -f "$temporary" "$KUBECONFIG"' EXIT
"${dump[@]}" | gpg --batch --yes --pinentry-mode loopback --passphrase-file "$key" \
  --symmetric --cipher-algo AES256 --output "$temporary"
gpg --batch --pinentry-mode loopback --passphrase-file "$key" --decrypt "$temporary" |
  docker run --rm -i --network none postgres:16-alpine pg_restore --list >/dev/null
archive="$destination/$cluster.$(date -u +%Y%m%dT%H%M%S%NZ).dump.gpg"
mv "$temporary" "$archive"
find "$destination" -maxdepth 1 -type f -name "$cluster.*.dump.gpg" -mtime "+$retention" -delete
echo "$archive"
