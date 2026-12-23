"""API-key authentication, one key per source system.

Each upstream system (CRM, ERP, ...) gets its own key and sends it
in the ``X-API-Key`` header. Keys are configured through the
``API_KEYS`` environment variable as comma-separated
``source_system:key`` pairs, so a compromised key can be rotated or
revoked for one system without touching the others, and every
authenticated request is attributable to a source system.

When ``API_KEYS`` is empty, authentication is disabled. That keeps
local development and the existing test suite working without
ceremony, but it is never acceptable in production: settings refuse
to load there without keys, and startup logs a warning whenever
auth is off. See docs/security.md.
"""

import hmac
import logging
from functools import lru_cache

from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyHeader

from app.core.config import settings

logger = logging.getLogger("app.security")

API_KEY_HEADER = "X-API-Key"

# Short keys are guessable; refuse them at parse time rather than
# silently accepting a weak credential. Keys generated with
# secrets.token_urlsafe(32) are 43 characters.
MIN_API_KEY_LENGTH = 16

_api_key_header = APIKeyHeader(name=API_KEY_HEADER, auto_error=False)


@lru_cache(maxsize=8)
def parse_api_keys(raw: str) -> dict[str, str]:
    """Parse ``API_KEYS`` into a ``{source_system: key}`` mapping.

    Raises ``ValueError`` on anything malformed -- a typo in the
    configuration must fail loudly at startup, not quietly lock
    every client out (or worse, let everyone in). The raw value is
    never included in error messages, so keys cannot leak into logs
    through a bad entry.
    """
    keys: dict[str, str] = {}
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry:
            continue
        source_system, separator, key = entry.partition(":")
        source_system = source_system.strip()
        key = key.strip()
        if not separator or not source_system or not key:
            raise ValueError(
                "API_KEYS entries must look like 'source_system:key'"
            )
        if len(key) < MIN_API_KEY_LENGTH:
            raise ValueError(
                f"API key for source system '{source_system}' is too "
                f"short (minimum {MIN_API_KEY_LENGTH} characters)"
            )
        if source_system in keys:
            raise ValueError(
                f"duplicate API key for source system '{source_system}'"
            )
        keys[source_system] = key
    return keys


def authenticate(presented_key: str | None, raw_config: str) -> str | None:
    """Return the source system a key belongs to, or ``None``.

    Every configured key is compared with ``hmac.compare_digest``
    and the loop does not stop at the first match, so response
    timing does not reveal which source system a guessed key is
    closest to.
    """
    if not presented_key:
        return None
    matched: str | None = None
    for source_system, configured_key in parse_api_keys(raw_config).items():
        if hmac.compare_digest(presented_key, configured_key):
            matched = source_system
    return matched


def auth_enabled() -> bool:
    """True when at least one API key is configured."""
    return bool(parse_api_keys(settings.API_KEYS))


def require_api_key(
    presented_key: str | None = Depends(_api_key_header),
) -> str | None:
    """FastAPI dependency guarding the ingestion API.

    Returns the authenticated source system, or ``None`` when auth
    is disabled (no keys configured -- local development only).
    A missing or unknown key is a 401; the detail deliberately does
    not say which of the two it was.
    """
    if not auth_enabled():
        return None
    source_system = authenticate(presented_key, settings.API_KEYS)
    if source_system is None:
        logger.warning("rejected request with missing or invalid API key")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid API key",
            headers={"WWW-Authenticate": API_KEY_HEADER},
        )
    return source_system


def require_source_match(
    authenticated_source: str | None, payload_source: str
) -> None:
    """Bind an ingestion write to the key's source system.

    A CRM key must not be able to write records claiming to come
    from the ERP: the ``source_system`` in the payload has to be
    the system the key was issued to. No-op when auth is disabled.
    """
    if authenticated_source is None:
        return
    if authenticated_source != payload_source:
        logger.warning(
            "source system mismatch: key belongs to %s, payload "
            "claims %s",
            authenticated_source,
            payload_source,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "API key does not belong to source_system "
                f"'{payload_source}'"
            ),
        )
