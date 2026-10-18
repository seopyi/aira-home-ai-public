"""Keep operational controls behind a direct connection from this Mac."""
from fastapi import Request


def is_direct_local_request(request: Request) -> bool:
    return bool(
        request.client
        and request.client.host in {"127.0.0.1", "::1"}
        and request.url.hostname in {"localhost", "127.0.0.1", "::1"}
        and not any(name in request.headers for name in (
            "forwarded", "x-forwarded-for", "x-forwarded-host",
            "cf-connecting-ip", "cf-access-jwt-assertion",
        ))
    )


def is_local_management_path(path: str) -> bool:
    path = path.rstrip("/")
    return (
        path in {"/docs", "/redoc", "/openapi.json"}
        or path.startswith("/docs/")
        or path == "/server/maintenance"
        or path.startswith("/server/maintenance/")
        or path == "/server/admin"
        or path.startswith("/server/admin/")
    )
