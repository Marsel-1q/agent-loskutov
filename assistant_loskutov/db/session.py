from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from assistant_loskutov.core.settings import get_settings


def _make_engine():
    """Create SQLAlchemy engine.
    
    SSL params (sslmode, sslrootcert) are parsed from DATABASE_URL query string.
    Example: postgresql+psycopg://user:pass@host/db?sslmode=verify-full&sslrootcert=/app/postgres_ssl.crt
    """
    settings = get_settings()
    return create_engine(settings.database_url, pool_pre_ping=True)


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


def get_db_session() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

