from __future__ import annotations

import os
import re
import uuid
from datetime import UTC, datetime
from typing import Iterable

from .errors import ConfigError

IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ENV_RE = re.compile(r"\$\{([A-Z0-9_]+)(?::([^}]*))?\}")

NODE_NAMESPACE = uuid.UUID("0f4d08ec-3f7a-49bf-bafc-09a7c5582f81")
REL_NAMESPACE = uuid.UUID("fbf4d3d7-f86b-4861-b1be-50d6658f3bd3")


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def normalize_url(value: str) -> str:
    return value.rstrip("/")


def validate_identifier(value: str, kind: str) -> str:
    if not isinstance(value, str) or not IDENTIFIER_RE.fullmatch(value):
        raise ConfigError(
            f"{kind} '{value}' is invalid. Use only letters, numbers and underscore, "
            "starting with a letter or underscore."
        )
    return value


def quote_identifier(value: str) -> str:
    validate_identifier(value, "Identifier")
    return f"`{value}`"


def stable_uuid(namespace: uuid.UUID, parts: Iterable[object]) -> str:
    token = "|".join(str(part) for part in parts)
    return str(uuid.uuid5(namespace, token))


def expand_env_variables(text: str) -> str:
    def replace(match: re.Match[str]) -> str:
        env_name = match.group(1)
        default_value = match.group(2)
        resolved = os.getenv(env_name, default_value)
        if resolved is None:
            raise ConfigError(
                f"Environment variable '{env_name}' is required by the configuration."
            )
        return resolved

    return ENV_RE.sub(replace, text)
