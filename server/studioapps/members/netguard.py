"""Keep webhooks off the server's own network.

A webhook is an address someone types in, and Members then calls it from the server.
Without a check, an account owner could point one at the server itself or the local network
(a database admin page, a cloud metadata address) and read the answers through "Test".
Webhooks may only go to public internet addresses unless MEMBERS_ALLOW_PRIVATE_WEBHOOKS=1
(for trying things out on your own machine). The Campaign connection isn't checked: on a
shared install it is usually on the same server, and only owners can set it.
"""

from __future__ import annotations

import ipaddress
import os
import socket
from urllib.parse import urlsplit


class BlockedAddress(Exception):
    pass


def _allowed() -> bool:
    return os.environ.get("MEMBERS_ALLOW_PRIVATE_WEBHOOKS", "0") == "1"


def _private(ip: str) -> bool:
    addr = ipaddress.ip_address(ip.split("%")[0])
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return not addr.is_global or addr.is_multicast


def check_literal(url: str) -> None:
    """When a webhook is added: refuse localhost and private IP addresses written out."""
    if _allowed():
        return
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    if host in ("localhost",) or host.endswith((".localhost", ".local", ".internal")):
        raise BlockedAddress(host)
    try:
        if _private(host):
            raise BlockedAddress(host)
    except ValueError:
        pass  # a name, not an address


def check_resolved(url: str) -> None:
    """Just before calling: every address the name points at must be public. A name that
    won't resolve is left to fail on its own."""
    if _allowed():
        return
    check_literal(url)
    parts = urlsplit(url)
    try:
        infos = socket.getaddrinfo(parts.hostname or "", parts.port or 443, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError):
        return
    for info in infos:
        if _private(str(info[4][0])):
            raise BlockedAddress(parts.hostname or "")
