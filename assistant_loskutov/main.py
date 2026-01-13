from __future__ import annotations

from fastapi import FastAPI

from assistant_loskutov.api.routes import router

app = FastAPI(title="assistent_loskutov")
app.include_router(router)

