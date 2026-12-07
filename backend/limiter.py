"""
Shared slowapi rate limiter instance.
Kept in its own module to avoid circular imports between main.py and routers.
"""
from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request


def client_ip(request: Request) -> str:
    """Best-effort real client IP for rate limiting.

    The backend sits behind Traefik and nginx, so request.client.host is always
    the nginx container. Keying on that made every limit global: ten failed
    logins anywhere blocked logins for everyone.

    Order of preference:
      1. CF-Connecting-IP, set by Cloudflare to the visitor's address.
      2. The first X-Forwarded-For entry.
      3. The socket address, as a last resort.

    Both headers can be forged by a client that reaches the origin without
    going through Cloudflare, so these limits slow down abuse but are not a
    hard guarantee.
    """
    cf_ip = request.headers.get("cf-connecting-ip")
    if cf_ip:
        return cf_ip.strip()
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return get_remote_address(request)


limiter = Limiter(key_func=client_ip)
