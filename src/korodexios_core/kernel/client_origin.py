"""Who is asking: is a request local, is it secure, and which address is the client's.

Pure functions over the peer address and the request headers. A reverse proxy on the same
host connects from loopback, so loopback alone never means "local": the ``Host`` must be a
loopback name too and no forwarding header may be present. Forwarding headers are believed
only from a peer listed in ``core.ipc.trusted_proxies``.
"""

from __future__ import annotations

import ipaddress
import urllib.parse
from collections.abc import Mapping, Sequence
from typing import Any

from korodexios_core.kernel.ipc_hosts import host_name

FORWARD_HEADERS = (
    "Forwarded",
    "X-Forwarded-For",
    "X-Forwarded-Proto",
    "X-Forwarded-Host",
    "X-Real-IP",
)


def _headers(headers: Mapping[str, str] | Any) -> dict[str, str]:
    """Return *headers* (a dict or an email Message) with lower-case names."""
    return {str(k).lower(): str(v) for k, v in (headers or {}).items()}


def _address(text: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        addr = ipaddress.ip_address(str(text).strip().strip("[]").split("%", 1)[0])
    except ValueError:
        return None
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        return addr.ipv4_mapped
    return addr


def _is_trusted(peer: str, trusted: Sequence[str]) -> bool:
    addr = _address(peer)
    if addr is None:
        return False
    for entry in trusted:
        try:
            if addr in ipaddress.ip_network(str(entry).strip(), strict=False):
                return True
        except ValueError:
            continue
    return False


def _is_loopback_name(name: str) -> bool:
    if name == "localhost":
        return True
    addr = _address(name)
    return addr is not None and addr.is_loopback


def is_local(peer: str, headers: Mapping[str, str] | Any) -> bool:
    """Return True only for a direct loopback request: loopback peer and Host, no forwarding."""
    found = _headers(headers)
    if any(name.lower() in found for name in FORWARD_HEADERS):
        return False
    addr = _address(peer)
    if addr is None or not addr.is_loopback:
        return False
    host = found.get("host", "").strip()
    return bool(host) and _is_loopback_name(host_name(host))


def client_address(peer: str, headers: Mapping[str, str] | Any, trusted: Sequence[str]) -> str:
    """Return the right-most untrusted X-Forwarded-For hop if *peer* is trusted, else *peer*."""
    if not _is_trusted(peer, trusted):
        return peer
    value = _headers(headers).get("x-forwarded-for", "")
    for hop in reversed([part.strip() for part in value.split(",")]):
        if _address(hop) is None:
            return peer
        if not _is_trusted(hop, trusted):
            return hop
    return peer


def _origin_of(host: str, scheme: str) -> tuple[str, int]:
    """Return (name, port) of a Host header value, the scheme's default port when absent."""
    default = 443 if scheme == "https" else 80
    text = host.strip().lower()
    name = host_name(text)
    tail = (
        text.rsplit("]", 1)[-1] if text.startswith("[") else (text if text.count(":") == 1 else "")
    )
    port = tail.rsplit(":", 1)[-1] if ":" in tail else ""
    return name, int(port) if port.isdigit() else default


def is_secure(
    peer: str,
    headers: Mapping[str, str] | Any,
    *,
    tls: bool,
    trusted: Sequence[str],
    public_url: str,
) -> bool:
    """Return True for TLS, https via a trusted proxy, or a Host matching an https public_url."""
    if tls:
        return True
    found = _headers(headers)
    if (
        _is_trusted(peer, trusted)
        and found.get("x-forwarded-proto", "").split(",")[0].strip().lower() == "https"
    ):
        return True
    url = urllib.parse.urlsplit(str(public_url).strip())
    host = found.get("host", "").strip()
    if url.scheme != "https" or not url.hostname or not host:
        return False
    try:
        port = url.port or 443
    except ValueError:
        return False
    return _origin_of(host, "https") == (url.hostname.lower(), port)


def clean_trusted_proxies(entries: Sequence[str]) -> tuple[str, ...]:
    """Return core.ipc.trusted_proxies; ValueError for an entry that is no IP or CIDR."""
    cleaned = []
    for entry in entries:
        text = str(entry).strip()
        if not text:
            continue
        try:
            ipaddress.ip_network(text, strict=False)
        except ValueError:
            raise ValueError(
                f"core.ipc.trusted_proxies: {text!r} is not an IP address or CIDR"
            ) from None
        cleaned.append(text)
    return tuple(cleaned)


def clean_public_url(value: str) -> str:
    """Return core.ui.public_url: empty or an http(s) URL with a host, else ValueError."""
    text = str(value or "").strip()
    if not text:
        return ""
    parts = urllib.parse.urlsplit(text)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"core.ui.public_url: {text!r} is not an http(s) URL")
    return text.rstrip("/")
