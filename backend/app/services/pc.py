"""Microsoft Planetary Computer: STAC search and anonymous SAS signing (no account needed)."""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime
from typing import Any

from app.services.http import get_json, post_json

STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
SAS = "https://planetarycomputer.microsoft.com/api/sas/v1/token"

_tokens: dict[str, tuple[str, float]] = {}
_lock = threading.Lock()


def search(collection: str, bbox: list[float], start: str | None = None, end: str | None = None,
           *, limit: int = 100, query: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Items intersecting bbox, newest first. `start`/`end` are ISO dates (inclusive)."""
    body: dict[str, Any] = {"collections": [collection], "bbox": bbox, "limit": min(limit, 250)}
    if start and end:
        body["datetime"] = f"{start}T00:00:00Z/{end}T23:59:59Z"
    if query:
        body["query"] = query
    items: list[dict[str, Any]] = []
    page = post_json(f"{STAC}/search", service="Planetary Computer", json_body=body, timeout=60)
    while True:
        items.extend(page.get("features", []))
        nxt = next((ln for ln in page.get("links", []) if ln.get("rel") == "next"), None)
        if not nxt or len(items) >= limit:
            return items[:limit]
        page = post_json(nxt["href"], service="Planetary Computer", json_body=nxt.get("body", body), timeout=60)


def _token(collection: str) -> str:
    with _lock:
        tok = _tokens.get(collection)
        if tok and tok[1] - time.time() > 300:
            return tok[0]
        data = get_json(f"{SAS}/{collection}", service="Planetary Computer", timeout=30)
        expiry = datetime.fromisoformat(data["msft:expiry"].replace("Z", "+00:00")).astimezone(UTC).timestamp()
        _tokens[collection] = (data["token"], expiry)
        return data["token"]


def signed_href(item: dict[str, Any], asset: str) -> str:
    href = item["assets"][asset]["href"]
    return f"{href}{'&' if '?' in href else '?'}{_token(item['collection'])}"
