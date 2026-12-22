"""Stdlib-only cached HTTP client with SHA-256 provenance for open scientific APIs."""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._version import LIBRARY_VERSION

USER_AGENT = f"exergy-imperative/{LIBRARY_VERSION} (https://github.com/cdimurro/the-exergy-imperative)"
DEFAULT_TIMEOUT_S = 15.0
DEFAULT_CACHE_TTL_S = 86_400.0  # 24 hours
MAX_RESPONSE_BYTES = 10 * 1024 * 1024


class OpenSourceError(RuntimeError):
    """Raised when an open scientific API lookup fails or returns invalid data."""


def default_cache_dir() -> Path:
    """Return the per-user disk cache directory for open-source API responses."""
    override = os.environ.get("EXERGY_LIVE_CACHE_DIR", "").strip()
    if override:
        return Path(override)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "exergy-imperative" / "open_sources_cache"
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    base_dir = Path(xdg) if xdg else Path.home() / ".cache"
    return base_dir / "exergy-imperative" / "open_sources_cache"


def _cache_key(url: str, header_salt: str = "") -> str:
    h = hashlib.sha256(f"{url}|{header_salt}".encode("utf-8")).hexdigest()
    return h


def fetch_json_cached(
    url: str,
    *,
    provider: str,
    headers: dict[str, str] | None = None,
    timeout: float = DEFAULT_TIMEOUT_S,
    use_cache: bool = True,
    ttl_seconds: float = DEFAULT_CACHE_TTL_S,
) -> tuple[Any, dict[str, Any]]:
    """Fetch JSON over HTTPS with optional local disk caching and SHA-256 provenance.

    Returns ``(parsed_json, provenance_dict)``.
    """
    extra_headers = dict(headers or {})
    # Never write secrets (like X-API-KEY) into cache files or provenance.
    salt = (
        "auth"
        if any(k.lower() in {"x-api-key", "authorization"} for k in extra_headers)
        else "public"
    )
    cache_path = default_cache_dir() / provider / f"{_cache_key(url, salt)}.json"

    if use_cache and cache_path.is_file():
        try:
            age = time.time() - cache_path.stat().st_mtime
            if age <= ttl_seconds:
                envelope = json.loads(cache_path.read_text(encoding="utf-8"))
                prov = dict(envelope["provenance"])
                prov["cached"] = True
                return envelope["payload"], prov
        except Exception:
            pass

    req_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        **extra_headers,
    }
    req = urllib.request.Request(url, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_bytes = resp.read(MAX_RESPONSE_BYTES + 1)
        if len(raw_bytes) > MAX_RESPONSE_BYTES:
            raise OpenSourceError(
                f"{provider} response for {url} exceeded {MAX_RESPONSE_BYTES} bytes."
            )
    except urllib.error.HTTPError as exc:
        raise OpenSourceError(
            f"{provider} HTTP {exc.code} for {url}: {exc.reason}"
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise OpenSourceError(f"{provider} network error for {url}: {exc}") from exc

    try:
        payload = json.loads(raw_bytes.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise OpenSourceError(
            f"{provider} returned non-JSON response for {url}"
        ) from exc

    provenance = {
        "provider": provider,
        "source_url": url,
        "retrieved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "cached": False,
    }
    if use_cache:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(
                json.dumps({"provenance": provenance, "payload": payload}),
                encoding="utf-8",
            )
        except OSError:
            pass

    return payload, provenance
