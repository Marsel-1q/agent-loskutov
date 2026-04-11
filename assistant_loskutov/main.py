from __future__ import annotations

import logging
import sys
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from fastapi import FastAPI
from assistant_loskutov.api.routes import router
from assistant_loskutov.core.http_client import get_http_client
from assistant_loskutov.core.deps import init_langfuse, shutdown_langfuse

logging.basicConfig(
    stream=sys.stdout,
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

# Initialise Langfuse tracing (no-op when LANGFUSE_ENABLED=false)
init_langfuse()


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.method == "POST":
            body = await request.body()
            if body:
                try:
                    decoded = body.decode("utf-8", errors="replace")
                    logging.getLogger(__name__).info(
                        "[INCOMING_REQUEST] %s %s from %s\nBody: %s",
                        request.method,
                        request.url.path,
                        request.client.host if request.client else "unknown",
                        decoded[:4000],  # limit to 4000 chars
                    )
                except Exception:
                    pass
        response = await call_next(request)
        return response


app = FastAPI(title="assistent_loskutov")
app.add_middleware(RequestLoggingMiddleware)
app.include_router(router)


@app.on_event("shutdown")
def _shutdown() -> None:
    get_http_client().close()
    shutdown_langfuse()
