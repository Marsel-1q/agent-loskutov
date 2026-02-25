from __future__ import annotations

import logging
import sys
from fastapi import FastAPI
from assistant_loskutov.api.routes import router
from assistant_loskutov.core.http_client import get_http_client

logging.basicConfig(
    stream=sys.stdout,
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

app = FastAPI(title="assistent_loskutov")
app.include_router(router)


@app.on_event("shutdown")
def _shutdown_http_client() -> None:
    # Close pooled connections on shutdown (important for dev reload and clean exit).
    get_http_client().close()
