"""Shared fixtures.

The environment is configured before `app` is imported so tests never touch
the real database, never schedule a scout, and never reach for Ollama.
"""

import os

os.environ.setdefault("OFFERTRAIL_DATABASE_URL", "sqlite://")
os.environ.setdefault("OFFERTRAIL_SCOUT_ENABLED", "false")
os.environ.setdefault("OFFERTRAIL_SCOUT_CATCH_UP", "false")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(db_session):
    app.dependency_overrides[get_db] = lambda: (yield db_session)
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
