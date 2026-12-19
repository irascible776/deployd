# auth

Handles single-operator authentication (scrypt password hashing + signed HTTP-only session cookies), ownership checks, and encrypted-at-rest secret storage (ADR 004).

- **Start reading:** [auth_service.py](auth_service.py), then [secrets_cipher.py](secrets_cipher.py).
- **Depends on:** Python stdlib (`hashlib.scrypt`, `hmac`), `cryptography.fernet`, and `app/config.py`.

