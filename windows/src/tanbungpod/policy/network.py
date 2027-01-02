"""SSRF and domain pinning checks for web.open and redirect targets."""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable, Sequence
from urllib.parse import urlparse

from pydantic import BaseModel

HostResolver = Callable[[str], list[str]]

_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata",
    }
)
_BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa")
_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_METADATA_IPS = frozenset(
    {
        ipaddress.ip_address("169.254.169.254"),
        ipaddress.ip_address("100.100.100.200"),
        ipaddress.ip_address("fd00:ec2::254"),
    }
)


class UrlCheckResult(BaseModel):
    allowed: bool
    code: str | None = None
    reason: str | None = None
    hostname: str | None = None


def _is_blocked_ip(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    if addr in _METADATA_IPS:
        return True
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return _is_blocked_ip(str(addr.ipv4_mapped))
    if isinstance(addr, ipaddress.IPv4Address) and addr in _CGNAT_NETWORK:
        return True
    return bool(
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def _domain_matches(hostname: str, pattern: str) -> bool:
    host = hostname.rstrip(".").lower()
    pat = pattern.strip().lstrip("*.").rstrip(".").lower()
    if not pat:
        return False
    return host == pat or host.endswith(f".{pat}")


def _default_resolver(hostname: str) -> list[str]:
    infos = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    ips: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and isinstance(sockaddr[0], str):
            ips.append(sockaddr[0])
    return ips


def check_url_allowed(
    url: str,
    *,
    allow_domains: Sequence[str] | None,
    deny_domains: Sequence[str] | None = None,
    resolver: HostResolver | None = None,
) -> UrlCheckResult:
    """Validate URL against SSRF IP blocks and allow/deny domain pinning."""
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        return UrlCheckResult(
            allowed=False,
            code="DESTINATION_BLOCKED",
            reason=f"scheme '{scheme or 'empty'}' is not allowed",
        )

    if parsed.username is not None or parsed.password is not None:
        return UrlCheckResult(
            allowed=False,
            code="DESTINATION_BLOCKED",
            reason="embedded URL credentials are not allowed",
        )

    hostname = (parsed.hostname or "").rstrip(".").lower()
    if not hostname:
        return UrlCheckResult(
            allowed=False,
            code="DESTINATION_BLOCKED",
            reason="URL missing hostname",
        )

    if hostname in _BLOCKED_HOSTNAMES or any(
        hostname.endswith(sfx) for sfx in _BLOCKED_SUFFIXES
    ):
        return UrlCheckResult(
            allowed=False,
            code="SSRF_BLOCKED",
            reason="loopback or internal metadata hostname blocked",
            hostname=hostname,
        )

    # Literal IP address check
    try:
        ipaddress.ip_address(hostname)
        is_literal_ip = True
    except ValueError:
        is_literal_ip = False

    if is_literal_ip:
        if _is_blocked_ip(hostname):
            return UrlCheckResult(
                allowed=False,
                code="SSRF_BLOCKED",
                reason="internal/loopback/metadata IP blocked",
                hostname=hostname,
            )
        return UrlCheckResult(
            allowed=False,
            code="DOMAIN_NOT_ALLOWED",
            reason="raw IP destinations are not permitted; use pinned domains",
            hostname=hostname,
        )

    # Domain deny takes precedence over allow
    if deny_domains and any(_domain_matches(hostname, d) for d in deny_domains):
        return UrlCheckResult(
            allowed=False,
            code="DOMAIN_NOT_ALLOWED",
            reason="domain explicitly denied by policy",
            hostname=hostname,
        )

    if not allow_domains or not any(_domain_matches(hostname, d) for d in allow_domains):
        return UrlCheckResult(
            allowed=False,
            code="DOMAIN_NOT_ALLOWED",
            reason="domain not in policy allowlist",
            hostname=hostname,
        )

    # DNS resolution check (catches DNS rebinding / internal A/AAAA records)
    resolve_fn = resolver or _default_resolver
    try:
        resolved_ips = resolve_fn(hostname)
    except OSError:
        return UrlCheckResult(
            allowed=False,
            code="DESTINATION_BLOCKED",
            reason="hostname DNS resolution failed (fail-closed)",
            hostname=hostname,
        )

    if not resolved_ips:
        return UrlCheckResult(
            allowed=False,
            code="DESTINATION_BLOCKED",
            reason="hostname resolved to zero addresses",
            hostname=hostname,
        )

    for ip_str in resolved_ips:
        if _is_blocked_ip(ip_str):
            return UrlCheckResult(
                allowed=False,
                code="SSRF_BLOCKED",
                reason="hostname resolved to internal/loopback/metadata IP",
                hostname=hostname,
            )

    return UrlCheckResult(allowed=True, code=None, reason="ok", hostname=hostname)
