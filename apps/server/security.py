"""Keep operational controls behind a direct connection from this Mac."""
import ipaddress
import os
from urllib.parse import urlsplit

from fastapi import Request


def is_allowed_host(request: Request) -> bool:
    """Refuse names this server was never given.

    Every loopback caller is trusted, so a web page whose DNS name is
    re-pointed at 127.0.0.1 would otherwise read and write as the owner.
    Such a page can only reach us under its own name, never an IP literal.
    """
    host = (request.url.hostname or "").lower().rstrip(".")
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    configured = os.getenv("ARIA_ALLOWED_HOSTS", "")
    return host in {name.strip().lower().rstrip(".") for name in configured.split(",") if name.strip()}


def is_cross_site_write(request: Request) -> bool:
    """Browsers send bodyless POSTs across sites without a CORS preflight."""
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return False
    if request.headers.get("sec-fetch-site", "").lower() == "cross-site":
        return True
    origin = request.headers.get("origin")
    if origin is None:
        return False
    try:
        source = urlsplit(origin)
        if source.scheme not in {"http", "https"}:
            return True
        # The tunnel terminates TLS, so compare ports under the page's scheme.
        default_port = 443 if source.scheme == "https" else 80
        return not (
            source.hostname == request.url.hostname
            and (source.port or default_port) == (request.url.port or default_port)
        )
    except ValueError:
        return True


def _has_local_browser_origin(request: Request) -> bool:
    if request.headers.get("sec-fetch-site", "").lower() == "cross-site":
        return False
    origin = request.headers.get("origin")
    if origin is None:
        return True
    try:
        source = urlsplit(origin)
        target = request.url
        return bool(
            source.scheme == target.scheme
            and source.hostname == target.hostname
            and (source.port or (443 if source.scheme == "https" else 80))
            == (target.port or (443 if target.scheme == "https" else 80))
            and source.username is None and source.password is None
            and source.path in {"", "/"} and not source.query and not source.fragment
        )
    except ValueError:
        return False


def is_direct_local_request(request: Request) -> bool:
    return bool(
        request.client
        and request.client.host in {"127.0.0.1", "::1"}
        and request.url.hostname in {"localhost", "127.0.0.1", "::1"}
        and _has_local_browser_origin(request)
        and not any(name in request.headers for name in (
            "forwarded", "x-forwarded-for", "x-forwarded-host",
            "x-forwarded-proto", "x-real-ip",
            "cf-connecting-ip", "cf-access-jwt-assertion",
        ))
    )


def is_local_management_path(path: str) -> bool:
    path = path.rstrip("/")
    return (
        path in {"/docs", "/redoc", "/openapi.json", "/api/device/test-push"}
        or path.startswith("/docs/")
        or path == "/server/maintenance"
        or path.startswith("/server/maintenance/")
        or path == "/server/admin"
        or path.startswith("/server/admin/")
    )
