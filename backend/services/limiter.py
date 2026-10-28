"""Rate limiting configuration for DayPlan API.

Limitation of In-Memory Rate Limiting:
This limiter uses slowapi's default in-memory storage (MemoryStorage).
In multi-worker environments (e.g. Uvicorn with multiple worker processes)
or distributed containerized deployments (e.g. Kubernetes, multiple ECS tasks),
rate-limit counters are NOT shared across processes or server instances.
Each process tracks request counts in its own local memory space.

For production-grade distributed rate limiting across multiple workers or nodes,
either:
1. Configure shared backing storage by supplying a Redis or Memcached URI
   to Limiter (e.g., storage_uri="redis://...").
2. Enforce rate limiting at the reverse-proxy / API gateway / edge layer
   (e.g., Nginx, Cloudflare, AWS WAF, Traefik).
"""

from fastapi import Request, status
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[],
    headers_enabled=False,
)


def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    """Return a generic HTTP 429 response without disclosing account information."""
    response = JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        content={"detail": "Too many requests. Please try again later."},
    )
    try:
        if hasattr(request.app.state, "limiter"):
            response = request.app.state.limiter._inject_headers(
                response, getattr(request.state, "view_rate_limit", None)
            )
    except Exception:
        pass
    return response
