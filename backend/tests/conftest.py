import os
import tempfile
import time

# must be set before the application is imported
os.environ.update({
    "ENVIRONMENT": "testing", "TASKS_EAGER": "true", "COOKIE_SECURE": "false",
    "SECRET_KEY": "test-only-secret-key-0123456789-abcdefgh",
    "DATABASE_URL": os.environ.get("TEST_DATABASE_URL",
                                   "postgresql+psycopg://tradesure@127.0.0.1:55432/tradesure_test"),
    "STORAGE_BACKEND": "local", "STORAGE_PATH": tempfile.mkdtemp(prefix="tradesure-test-"),
    "LOGIN_RATE_LIMIT_PER_MINUTE": "1000", "OPENAI_API_KEY": "", "OPENAI_MODEL": "",
    "AI_PROVIDER": "openai", "GEMINI_API_KEY": "", "GEMINI_MODEL": "",
    "SMTP_HOST": "", "SMTP_FROM": "",
})

from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

PASSWORD = "Sample-Passw0rd!"
FIXTURES = Path(__file__).parent / "fixtures"
BACKEND = Path(__file__).parents[1]


class TestDatabaseLock:
    """Serialize processes that share the explicitly designated disposable test DB."""
    def __init__(self, database_name: str):
        self.path = Path(tempfile.gettempdir()) / f"tradesure-{database_name}.pytest.lock"
        self.handle = None

    def __enter__(self):
        self.handle = self.path.open("a+b")
        if self.path.stat().st_size == 0:
            self.handle.write(b"0")
            self.handle.flush()
        while True:
            try:
                self.handle.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except (OSError, BlockingIOError):
                time.sleep(0.25)

    def __exit__(self, *_exc):
        self.handle.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
        self.handle.close()


@pytest.fixture(scope="session")
def database():
    from alembic.config import Config

    from alembic import command
    from app.core.db import engine

    expected = os.environ.get("TEST_DATABASE_NAME", "phase10_1_test")
    actual = engine.url.database
    assert actual == expected and actual.endswith("_test"), (
        f"refusing cleanup: configured DB {actual!r} does not match explicit test DB {expected!r}")
    with TestDatabaseLock(expected):
        with engine.begin() as connection:
            connection.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
        config = Config(str(BACKEND / "alembic.ini"))
        config.set_main_option("script_location", str(BACKEND / "alembic"))
        command.upgrade(config, "head")
        yield engine


@pytest.fixture
def db(database):
    from app.core.db import Base, SessionLocal
    from app.services import auth, reconciliation

    with database.begin() as connection:
        tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
        connection.execute(text(f"TRUNCATE {tables} CASCADE"))
    with SessionLocal() as session:
        auth.seed_roles(session)
        reconciliation.active_rules(session)
        for role in ("ADMIN", "OPERATIONS", "APPROVER", "AUDITOR"):
            auth.create_user(session, f"{role.lower()}@example.com", f"{role.title()} User",
                             PASSWORD, role)
        session.commit()
        yield session


class Client:
    def __init__(self, http, token):
        self.http, self.headers = http, {"Authorization": f"Bearer {token}"}

    def __getattr__(self, method):
        def call(url, **kw):
            kw["headers"] = {**self.headers, **kw.get("headers", {})}
            return getattr(self.http, method)(f"/api/v1{url}", **kw)

        return call


@pytest.fixture
def http(db):
    from app.main import app

    with TestClient(app) as client:
        yield client


@pytest.fixture
def sign_in(http):
    def make(role: str) -> Client:
        response = http.post("/api/v1/auth/login", json={"email": f"{role}@example.com",
                                                         "password": PASSWORD})
        assert response.status_code == 200, response.text
        return Client(http, response.json()["access_token"])

    return make


def upload(client, name: str, doc_type: str | None = None, content: bytes | None = None):
    data = content if content is not None else (FIXTURES / name).read_bytes()
    return client.post("/documents/upload", files={"file": (name, data)},
                       data={"doc_type": doc_type} if doc_type else {})
