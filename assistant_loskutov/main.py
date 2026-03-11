from __future__ import annotations

import logging
import sys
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

app = FastAPI(title="assistent_loskutov")
app.include_router(router)


@app.on_event("shutdown")
def _shutdown() -> None:
    get_http_client().close()
    shutdown_langfuse()
