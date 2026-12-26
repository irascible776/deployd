"""Pipe per-cluster local credentials to kubectl without logging values."""

import base64
import json
import os
import secrets
import sys
from pathlib import Path


def main() -> None:
    if sys.stdout.isatty():
        raise SystemExit("Pipe directly to kubectl.")
    os.umask(0o077)
    path = Path(sys.argv[1])
    if not path.exists():
        if sys.argv[3] != "new":
            raise SystemExit("Restore the original platform_keys.json before starting.")
        keys = {
            "SECRETS_MASTER_KEY": os.getenv("SECRETS_MASTER_KEY") or base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
            "SESSION_SIGNING_KEY": secrets.token_urlsafe(48),
            "INTERNAL_API_TOKEN": secrets.token_urlsafe(48),
            "POSTGRES_PASSWORD": secrets.token_urlsafe(32),
            "OPERATOR_EMAIL": os.getenv("OPERATOR_EMAIL") or "user",
            "OPERATOR_PASSWORD": os.getenv("OPERATOR_PASSWORD") or secrets.token_urlsafe(18),
        }
        with path.open("x") as output:
            json.dump(keys, output)
    keys = json.loads(path.read_text())
    if os.getenv("SECRETS_MASTER_KEY", keys["SECRETS_MASTER_KEY"]) != keys["SECRETS_MASTER_KEY"]:
        raise SystemExit("Configured key differs from stored key.")
    for name in ("GITHUB_WEBHOOK_SECRET", "GITHUB_CALLBACK_SECRET", "GITHUB_API_TOKEN"):
        if os.getenv(name):
            keys[name] = os.environ[name]
    keys["DATABASE_URL"] = (
        f"postgresql+psycopg://ghostship:{keys['POSTGRES_PASSWORD']}"
        "@platform-db.gs-platform.svc.cluster.local.:5432/ghostship"
    )
    keys["GHOSTSHIP_PUBLIC_PORT"] = sys.argv[2]
    print(json.dumps({
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": "ghostship-secrets", "namespace": "gs-platform"},
        "stringData": keys,
    }))


if __name__ == "__main__":
    main()
