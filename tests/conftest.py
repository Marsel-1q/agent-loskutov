from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from assistant_loskutov.db.models import Base
from assistant_loskutov.db.session import get_db_session
from assistant_loskutov.main import app
from assistant_loskutov.core.deps import get_bitrix_service, get_kb_service, get_llm_service
from assistant_loskutov.core.settings import get_settings


@pytest.fixture(autouse=True)
def _default_test_env(monkeypatch):
    monkeypatch.setenv("REPLY_DEBOUNCE_ENABLED", "false")
    monkeypatch.setenv("BITRIX_LEAD_STAGE_UPDATES_ENABLED", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture()
def db_sessionmaker():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autocommit=False, autoflush=False)


@pytest.fixture()
def client(db_sessionmaker):
    def _override_get_db_session():
        db: Session = db_sessionmaker()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db_session] = _override_get_db_session
    app.dependency_overrides[get_kb_service] = lambda: None
    app.dependency_overrides[get_llm_service] = lambda: None
    app.dependency_overrides[get_bitrix_service] = lambda: None
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
