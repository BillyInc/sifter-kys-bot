"""
Loader for TwitterAPI.io credentials.

Credentials come from the TWITTERAPI_IO_KEYS environment variable and must never
be written into source. The value is a JSON list on one line:

    TWITTERAPI_IO_KEYS='[{"user_id": "...", "api_key": "...", "name": "..."}]'

``name`` is optional and only used to label a key in logs.
"""
import json
import os
from typing import Dict, List

ENV_VAR = "TWITTERAPI_IO_KEYS"

NOT_CONFIGURED_MESSAGE = (
    f"No Twitter API keys configured: set {ENV_VAR} to a JSON list of "
    '{"user_id", "api_key", "name" (optional)} objects (see Backend/.env.example).'
)


class TwitterKeysConfigError(ValueError):
    """TWITTERAPI_IO_KEYS is set but malformed. Messages never include values."""


def load_api_keys() -> List[Dict[str, str]]:
    """
    Return the configured keys, or an empty list when the variable is unset.

    Raises:
        TwitterKeysConfigError: if the variable is set but cannot be used.
    """
    raw = os.environ.get(ENV_VAR, "").strip()
    if not raw:
        return []

    try:
        entries = json.loads(raw)
    except json.JSONDecodeError as exc:
        # "from None": the chained exception would carry the raw value.
        raise TwitterKeysConfigError(
            f"{ENV_VAR} is not valid JSON (error at character {exc.pos})."
        ) from None

    if not isinstance(entries, list):
        raise TwitterKeysConfigError(f"{ENV_VAR} must be a JSON list.")

    keys = []
    for index, entry in enumerate(entries, 1):
        if not isinstance(entry, dict):
            raise TwitterKeysConfigError(f"{ENV_VAR} entry {index} must be an object.")
        for field in ("user_id", "api_key"):
            value = entry.get(field)
            if not isinstance(value, str) or not value.strip():
                raise TwitterKeysConfigError(
                    f"{ENV_VAR} entry {index}: '{field}' must be a non-empty string."
                )
        name = entry.get("name")
        if name is not None and not isinstance(name, str):
            raise TwitterKeysConfigError(
                f"{ENV_VAR} entry {index}: 'name' must be a string."
            )
        keys.append({
            "user_id": entry["user_id"].strip(),
            "api_key": entry["api_key"].strip(),
            "name": name or f"key-{index}",
        })
    return keys
