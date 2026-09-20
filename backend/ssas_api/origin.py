"""Same-origin checks that remain correct behind a local TLS terminator."""

from __future__ import annotations

from urllib.parse import urlparse


def _http_origin(value: str | None) -> tuple[str, str] | None:
    parsed = urlparse((value or "").strip())
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    return parsed.scheme.lower(), parsed.netloc.lower()


def mutation_origin_is_allowed(
    origin: str,
    *,
    request_host: str,
    forwarded_proto: str,
    public_origin: str,
) -> bool:
    """Accept exact origins and HTTPS-to-HTTP termination on the same host.

    A tunnel and the backend can see different schemes when TLS ends before the
    local Nginx hop. The browser's Origin and Host still identify the same
    authority, so matching authorities remain same-origin. A different
    authority is accepted only when it is the configured public origin.
    """
    parsed_origin = _http_origin(origin)
    if parsed_origin is None:
        return False
    origin_scheme, origin_host = parsed_origin
    host = request_host.split(",", 1)[0].strip().lower()
    proto = forwarded_proto.split(",", 1)[0].strip().lower()
    configured_origin = _http_origin(public_origin)

    if origin_host == host:
        return True
    if proto in {"http", "https"} and (origin_scheme, origin_host) == (proto, host):
        return True
    return configured_origin == (origin_scheme, origin_host)
