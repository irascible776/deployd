# auth

Handles single-operator authentication (scrypt password hashing + signed HTTP-only session cookies), ownership checks, and encrypted-at-rest secret storage (ADR 004).

- **Start reading:** [auth_service.py](auth_service.py), then [secrets_cipher.py](secrets_cipher.py).
- **Depends on:** Python stdlib (`hashlib.scrypt`, `hmac`), `cryptography.fernet`, and `app/config.py`.


[env_import.py](env_import.py) parses UTF-8 dotenv files with python-dotenv,
without interpolation. The variables/import endpoint checks ownership, previews
key names and versions, and requires the preview token to commit encrypted
versions together. Defaults are 64 KiB and 256 keys per file.
