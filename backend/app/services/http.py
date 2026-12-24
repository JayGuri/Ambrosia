"""Shared outbound HTTP: timeouts, retries, a polite User-Agent and an optional disk cache.

External calls go through `request_json`, or `download` for files too big to hold in memory, so the retry and
error-mapping policy lives in one module.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx

from app.errors import AnalysisError

log = logging.getLogger(__name__)

USER_AGENT = "AMBROSIA-flood-intelligence/2.0 (+https://github.com/JayGuri/Ambrosia)"
_client = httpx.Client(timeout=httpx.Timeout(30.0, connect=10.0), headers={"User-Agent": USER_AGENT},
                       follow_redirects=True)


class UpstreamError(AnalysisError):
    def __init__(self, service: str, detail: str):
        super().__init__("upstream_unavailable", f"{service} is unavailable right now ({detail}). Try again shortly.")
        self.service = service


class QuotaExhausted(UpstreamError):
    """Upstream refused for quota reasons that retrying soon will not fix."""


def _cache_path(cache_dir: Path, key: str) -> Path:
    return cache_dir / f"{hashlib.sha1(key.encode(), usedforsecurity=False).hexdigest()}.json"


def is_cached(method: str, url: str, cache_dir: Path, params: dict[str, Any] | None = None) -> bool:
    key = json.dumps([method, url, params, None, None], sort_keys=True, default=str)
    return _cache_path(cache_dir, key).exists()


MAX_WAIT_S = 60.0


def request_json(
    method: str,
    url: str,
    *,
    service: str,
    params: dict[str, Any] | None = None,
    json_body: Any = None,
    data: Any = None,
    headers: dict[str, str] | None = None,
    cache_dir: Path | None = None,
    retries: int = 3,
    timeout: float | None = None,
) -> Any:
    """Return decoded JSON, retrying 429/5xx/network errors with exponential backoff.

    Raises UpstreamError (code `upstream_unavailable`) when the service cannot answer.
    `headers` carry credentials: they never enter the cache key, and URLs (which httpx logs) never should.
    """
    key = json.dumps([method, url, params, json_body, data], sort_keys=True, default=str)
    if cache_dir is not None:
        path = _cache_path(cache_dir, key)
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))

    last = "no response"
    for attempt in range(retries + 1):
        try:
            resp = _client.request(method, url, params=params, json=json_body, data=data, headers=headers,
                                   timeout=timeout if timeout is not None else httpx.USE_CLIENT_DEFAULT)
        except httpx.HTTPError as exc:
            last = type(exc).__name__
        else:
            if resp.status_code == 429 or resp.status_code >= 500:
                last = f"HTTP {resp.status_code}"
                if resp.status_code == 429 and "daily" in resp.text[:400].lower():
                    raise QuotaExhausted(service, "daily quota exhausted")
                if attempt < retries:
                    try:
                        wait = float(resp.headers.get("Retry-After") or 0)
                    except ValueError:  # the header may also be a date
                        wait = 0.0
                    if wait > MAX_WAIT_S:
                        break  # told to stay away for longer than anyone here can wait
                    time.sleep(max(wait, 1.5 * 2 ** attempt))
                    continue
                break
            if resp.status_code >= 400:
                raise UpstreamError(service, f"HTTP {resp.status_code}: {resp.text[:160]}")
            payload = resp.json()
            if cache_dir is not None:
                cache_dir.mkdir(parents=True, exist_ok=True)
                _cache_path(cache_dir, key).write_text(json.dumps(payload), encoding="utf-8")
            return payload
        if attempt < retries:
            time.sleep(1.5 * 2 ** attempt)
    log.warning("upstream %s failed after %d attempts: %s", service, retries + 1, last)
    raise UpstreamError(service, last)


def iter_items(path: Path, key: str = "features", chunk: int = 1 << 20,
               max_item: int | None = None) -> Iterator[dict[str, Any]]:
    """The objects of the list `key` in a JSON file, decoded one at a time: GeoJSON "features", Overpass "elements".

    A country's boundaries are ~38 MB of text but ~300 MB as Python lists, enough to kill a 512 MB server.
    `max_item` refuses a single object longer than that many characters, for files that can't be trusted."""
    decoder, start = json.JSONDecoder(), re.compile(rf'"{re.escape(key)}"\s*:\s*\[')
    with path.open(encoding="utf-8") as fh:
        buf = ""
        while (m := start.search(buf)) is None:
            more = fh.read(chunk)
            if not more or (max_item and len(buf) > max_item):
                raise ValueError(f"no list of {key} in the file")
            buf += more
        pos = m.end()
        while True:
            while pos < len(buf) and buf[pos] in " \t\r\n,":
                pos += 1
            if pos < len(buf) and buf[pos] == "]":
                return
            try:
                item, pos = decoder.raw_decode(buf, pos)
            except ValueError:  # the buffer ends inside this object: read on, doubling so big ones stay linear
                if max_item and len(buf) - pos > max_item:
                    raise
                more = fh.read(max(chunk, len(buf) - pos))
                if not more:
                    raise
                buf, pos = buf[pos:] + more, 0
                continue
            yield item


def download(url: str, *, service: str, cache_dir: Path, retries: int = 1, timeout: float = 180) -> Path:
    """Stream a public file into the disk cache and return its path, without holding it in memory."""
    path = _cache_path(cache_dir, f"file {url}")
    if path.exists():
        return path
    cache_dir.mkdir(parents=True, exist_ok=True)
    last = "no response"
    for attempt in range(retries + 1):
        if attempt:
            time.sleep(1.5 * 2 ** attempt)
        with tempfile.NamedTemporaryFile(dir=cache_dir, suffix=".part", delete=False) as tmp:
            part = Path(tmp.name)
            try:
                with _client.stream("GET", url, timeout=timeout) as resp:
                    status = resp.status_code
                    if status < 400:
                        for block in resp.iter_bytes(1 << 16):
                            tmp.write(block)
            except httpx.HTTPError as exc:
                status, last = 0, type(exc).__name__
        if 0 < status < 400:
            part.replace(path)  # atomic: a half-written download is never mistaken for a cached one
            return path
        part.unlink(missing_ok=True)
        if status:
            last = f"HTTP {status}"
        if 400 <= status < 500 and status != 429:
            break
    raise UpstreamError(service, last)


def get_json(url: str, *, service: str, params: dict[str, Any] | None = None, **kw: Any) -> Any:
    return request_json("GET", url, service=service, params=params, **kw)


def post_json(url: str, *, service: str, json_body: Any = None, **kw: Any) -> Any:
    return request_json("POST", url, service=service, json_body=json_body, **kw)
