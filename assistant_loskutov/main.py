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


# ===== TEMPORARY: catch Bitrix app install event on POST / =====
from fastapi import Request as _Req  # noqa: E402
from urllib.parse import parse_qs as _parse_qs  # noqa: E402

@app.post("/")
async def _bitrix_install_catch(_req: _Req):
    body = await _req.body()
    body_str = body.decode("utf-8", errors="replace")
    _logger = logging.getLogger("bitrix_install_debug")
    _logger.warning("POST / body=%s", body_str)
    parsed = _parse_qs(body_str)
    token = parsed.get("auth[access_token]", [None])[0]
    domain = parsed.get("auth[domain]", [None])[0]
    _logger.warning("BITRIX_INSTALL domain=%s access_token=%s", domain, token)
    return {"status": "ok"}
# ===== END TEMPORARY =====


@app.on_event("shutdown")
def _shutdown_http_client() -> None:
    # Close pooled connections on shutdown (important for dev reload and clean exit).
    get_http_client().close()
