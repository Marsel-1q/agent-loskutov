from __future__ import annotations

from functools import lru_cache

import httpx


@lru_cache
def get_http_client() -> httpx.Client:
    """Shared sync HTTP client (connection pooling/keep-alive).

    Using a singleton client avoids re-creating TCP/TLS connections for each request
    to Bitrix/Google and significantly reduces latency.
    """
    limits = httpx.Limits(
        max_connections=50,
        max_keepalive_connections=20,
        keepalive_expiry=30.0,
    )
    return httpx.Client(limits=limits)

