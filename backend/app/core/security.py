from urllib.parse import urlsplit

from fastapi import Request

from app.core.config import get_settings
from app.core.errors import Problem


def request_origin(request: Request) -> str:
    configured = get_settings().app_origin
    return str(configured) if configured else str(request.base_url)


def _parse_origin(value: str, *, referer: bool = False):
    try:
        url = urlsplit(value)
        allowed_path = (
            referer or url.path in ("", "/") and not url.query and not url.fragment
        )
        if (
            url.scheme not in ("http", "https")
            or not url.hostname
            or url.username is not None
            or not allowed_path
        ):
            return None
        default_port = 443 if url.scheme == "https" else 80
        return (
            url.scheme,
            url.hostname,
            url.port if url.port is not None else default_port,
        )
    except ValueError:
        return None


def require_same_origin(request: Request) -> None:
    origins = request.headers.getlist("origin")
    use_referer = not origins
    candidates = request.headers.getlist("referer") if use_referer else origins
    if not candidates:
        return
    source = (
        _parse_origin(candidates[0], referer=use_referer)
        if len(candidates) == 1
        else None
    )
    if source is None or source != _parse_origin(request_origin(request)):
        raise Problem(403, "UNTRUSTED_ORIGIN", "请求来源未获授权")
