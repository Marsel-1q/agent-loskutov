from __future__ import annotations

import logging
import sys
from fastapi import FastAPI
from assistant_loskutov.api.routes import router

logging.basicConfig(
    stream=sys.stdout,
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

app = FastAPI(title="assistent_loskutov")
app.include_router(router)

