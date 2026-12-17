"""
FILE: app/safety.py
WHAT: Refuses URLs that point inside our own server or private network.
WHY:  Users tell us which URL to open. Without this, someone could enter
      http://localhost or a cloud provider's secret address and make OUR server
      read it for them. That attack is called SSRF.
HOW:  Turn the host name into IP addresses (DNS lookup) and allow the URL only
      if every one of them is a public address.
"""
import asyncio
import ipaddress
from urllib.parse import urlsplit

ALLOWED_PORTS = {80, 443, 8080, 8443}


class UnsafeURL(ValueError):
    """Raised when we refuse to visit a URL."""


async def ensure_public_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise UnsafeURL("Use a full http:// or https:// address")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        raise UnsafeURL("That port number is not valid") from None
    if port not in ALLOWED_PORTS:
        raise UnsafeURL("Only ports 80, 443, 8080 and 8443 are allowed")

    try:
        found = await asyncio.get_running_loop().getaddrinfo(parts.hostname, port)
    except (OSError, UnicodeError):
        raise UnsafeURL("That address does not exist") from None

    for *_, address in found:
        if not ipaddress.ip_address(address[0]).is_global:
            raise UnsafeURL("Private and local addresses are not allowed")
