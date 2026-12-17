"""Fetch a public PDF from an allowlisted host ("Add a document by URL").

The server fetching a URL someone typed is a classic SSRF risk, so every hop is checked:
https only, default port, no credentials in the URL, the host on `config/fetch_allowlist.yaml`
(itself or a subdomain), and every address it resolves to public. Redirects are followed by hand
(at most MAX_REDIRECTS) and re-checked. The body is streamed under a size cap and must be a PDF.

Limitation: the address check happens at resolve time; httpx resolves again when it connects,
so a host that changes its DNS answer in between (DNS rebinding) is not fully defended against.
The allowlist of well-known public hosts is the main defence.
"""

from __future__ import annotations

import ipaddress
import socket
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
import yaml

MAX_REDIRECTS = 3
MAX_BYTES = 100 * 1024 * 1024
TIMEOUT_S = 30.0
USER_AGENT = "Saakshya/0.1 (public document fetch)"
_REDIRECTS = {301, 302, 303, 307, 308}


class FetchError(Exception):
    """The URL was refused or the fetch failed; the message is safe to show to the user."""


@dataclass(frozen=True)
class FetchedFile:
    path: Path
    requested_url: str
    final_url: str
    size: int
    fetched_at: datetime  # UTC-aware


def load_allowlist(config_dir: Path) -> list[str]:
    """The allowed hosts; a missing file allows nothing (every link is refused)."""
    path = config_dir / "fetch_allowlist.yaml"
    if not path.is_file():
        return []
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return [str(h).strip().lower().rstrip(".") for h in data.get("hosts", []) if str(h).strip()]


def host_allowed(host: str, allowlist: list[str]) -> bool:
    host = host.strip().lower().rstrip(".")
    return bool(host) and any(host == a or host.endswith("." + a) for a in allowlist)


def _resolve(host: str) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)]


def _is_public(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def _check_url(url: str, allowlist: list[str], resolver: Callable[[str], list[str]]) -> None:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise FetchError("the link must be an https address") from None
    if parts.scheme != "https" or not parts.hostname:
        raise FetchError("the link must be an https address")
    if parts.username is not None or parts.password is not None:
        raise FetchError("links with credentials in them are not fetched")
    if port not in (None, 443):
        raise FetchError(f"only the standard https port is fetched, not port {port}")
    host = parts.hostname
    if not host_allowed(host, allowlist):
        raise FetchError(f"{host} is not on the allowlist (config/fetch_allowlist.yaml)")
    try:
        addrs = resolver(host)
    except OSError:
        raise FetchError(f"{host} could not be resolved") from None
    if not addrs:
        raise FetchError(f"{host} could not be resolved")
    for a in addrs:
        if not _is_public(a):
            raise FetchError(f"{host} resolves to {a}, which is not a public address")


def fetch_pdf(
    url: str,
    dest_dir: Path,
    *,
    allowlist: list[str],
    resolver: Callable[[str], list[str]] = _resolve,
    transport: httpx.BaseTransport | None = None,
    max_bytes: int = MAX_BYTES,
    timeout: float = TIMEOUT_S,
) -> FetchedFile:
    """Download `url` (a PDF) into a new file in `dest_dir`. Raises FetchError; nothing is left
    behind on failure."""
    url = url.strip()
    current = url
    with httpx.Client(transport=transport, follow_redirects=False, timeout=timeout,
                      headers={"user-agent": USER_AGENT, "accept": "application/pdf"}) as client:  # fmt: skip
        for _hop in range(MAX_REDIRECTS + 1):
            _check_url(current, allowlist, resolver)
            try:
                with client.stream("GET", current) as resp:
                    if resp.status_code in _REDIRECTS:
                        location = resp.headers.get("location")
                        if not location:
                            raise FetchError(f"the server answered {resp.status_code} without a location")
                        current = urljoin(current, location)
                        continue
                    if resp.status_code != 200:
                        raise FetchError(f"the server answered {resp.status_code} for {current}")
                    return _save(resp, url, current, dest_dir, max_bytes)
            except httpx.HTTPError as exc:
                raise FetchError(f"the fetch failed: {type(exc).__name__}") from None
    raise FetchError(f"more than {MAX_REDIRECTS} redirects")


def _save(resp: httpx.Response, requested: str, final: str, dest_dir: Path, max_bytes: int) -> FetchedFile:
    dest_dir.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=dest_dir, prefix="fetched-", suffix=".pdf")
    path = Path(name)
    size, head = 0, b""
    try:
        with open(fd, "wb") as out:
            for chunk in resp.iter_bytes(1024 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise FetchError(f"the file is larger than {max_bytes // (1024 * 1024) or max_bytes} "
                                     f"{'MB' if max_bytes >= 1024 * 1024 else 'bytes'}")  # fmt: skip
                if len(head) < 5:
                    head += chunk[: 5 - len(head)]
                out.write(chunk)
        if not head.startswith(b"%PDF-"):
            raise FetchError("the link returned something that is not a PDF (save the page as PDF and upload it instead)")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return FetchedFile(path=path, requested_url=requested, final_url=final, size=size,
                       fetched_at=datetime.now(UTC))  # fmt: skip
