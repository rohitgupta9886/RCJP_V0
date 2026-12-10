from __future__ import annotations

import os
import secrets
from pathlib import Path
from typing import Dict

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("APP_DEBUG", "True")

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.core.security import UserRole, hash_password, rate_limiter
from app.main import create_app
from app.models import User
from app.services.seed import seed_initial_data


@pytest.fixture(scope="function")
def test_env(tmp_path: Path):
    db_path = tmp_path / "test_rcjp.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    settings = get_settings()
    orig_upload_dir = settings.UPLOAD_DIR
    orig_gemini_key = settings.GEMINI_API_KEY
    orig_google_key = settings.GOOGLE_API_KEY
    orig_openai_key = settings.OPENAI_API_KEY
    settings.UPLOAD_DIR = upload_dir
    settings.GEMINI_API_KEY = ""
    settings.GOOGLE_API_KEY = ""
    settings.OPENAI_API_KEY = ""

    test_engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(test_engine, "connect")
    def _set_pragma(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    db = TestingSessionLocal()
    seed_initial_data(db)
    db.close()

    app = create_app()

    def override_get_db():
        session = TestingSessionLocal()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    rate_limiter.reset()

    with TestClient(app) as client:
        yield client, TestingSessionLocal, upload_dir

    settings.UPLOAD_DIR = orig_upload_dir
    settings.GEMINI_API_KEY = orig_gemini_key
    settings.GOOGLE_API_KEY = orig_google_key
    settings.OPENAI_API_KEY = orig_openai_key
    test_engine.dispose()


@pytest.fixture
def client(test_env):
    c, _session_cls, _upload_dir = test_env
    return c


@pytest.fixture
def db_session(test_env):
    _c, session_cls, _upload_dir = test_env
    db = session_cls()
    try:
        yield db
    finally:
        db.close()


def get_csrf_token(client: TestClient, path: str = "/") -> str:
    resp = client.get(path)
    assert resp.status_code == 200
    token = client.cookies.get("rcjp_csrf")
    assert token
    return token


def create_user_and_login(
    client: TestClient,
    db,
    *,
    email: str,
    role: str = UserRole.ASPIRANT.value,
    password: str = "StrongPass!2026",
    full_name: str = "Test Candidate",
) -> User:
    user = User(
        email=email,
        full_name=full_name,
        password_hash=hash_password(password),
        role=role,
        district="Prayagraj",
        session_nonce=secrets.token_hex(16),
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    csrf = get_csrf_token(client, "/accounts/login/")
    resp = client.post(
        "/accounts/login/",
        data={"csrf_token": csrf, "email": email, "password": password},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    return user
