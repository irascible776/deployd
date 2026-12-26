"""Parse dotenv as data. Never expand references against the platform environment."""

from io import StringIO

from dotenv.parser import parse_stream

from app.errors import PermanentDeploymentError
from app.orchestrator.manifest_builder import ENV_KEY_PATTERN


def parse_env_file(content: bytes, max_keys: int) -> dict[str, str]:
    try:
        source = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise PermanentDeploymentError("INVALID_ENV_FILE", "Choose a UTF-8 file.") from None

    values: dict[str, str] = {}
    for binding in parse_stream(StringIO(source)):
        line = binding.original.line
        if binding.error:
            raise PermanentDeploymentError("INVALID_ENV_FILE", f"Invalid entry near line {line}.")
        key = binding.key
        if key is None:
            continue
        if not ENV_KEY_PATTERN.fullmatch(key) or binding.value is None or "\0" in binding.value:
            raise PermanentDeploymentError(
                "INVALID_ENV_FILE", f"Expected KEY=value on line {line}."
            )
        if key in values:
            raise PermanentDeploymentError("DUPLICATE_ENV_KEY", f"Duplicate key at line {line}.")
        values[key] = binding.value
        if len(values) > max_keys:
            raise PermanentDeploymentError("ENV_LIMIT", f"Import up to {max_keys} keys at once.")
    if not values:
        raise PermanentDeploymentError("EMPTY_ENV_FILE", "No variables found.")
    return values
