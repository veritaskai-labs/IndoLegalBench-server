"""Local SQLite bootstrap (create_all + seed users) for a run without PostgreSQL."""

from app.modules.auth.models import User
from app.modules.auth.seeds import AUTHOR_ID, AUTHOR_SUB
from app.shared.config import get_settings
from app.shared.database import get_engine, get_session_factory
from app.shared.dev_db import bootstrap_local_sqlite


def test_bootstrap_skips_non_sqlite(monkeypatch):
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://x:x@localhost/x")
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_session_factory.cache_clear()
    bootstrap_local_sqlite()
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_session_factory.cache_clear()


def test_bootstrap_sqlite_seeds_users_and_is_idempotent(tmp_path, monkeypatch):
    db_file = tmp_path / "local.db"
    url = f"sqlite:///{db_file.resolve().as_posix()}"
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_session_factory.cache_clear()
    try:
        bootstrap_local_sqlite()
        db = get_session_factory()()
        try:
            user = db.get(User, AUTHOR_ID)
            assert user is not None
            assert user.zitadel_sub == AUTHOR_SUB
        finally:
            db.close()
        bootstrap_local_sqlite()
        db = get_session_factory()()
        try:
            user = db.get(User, AUTHOR_ID)
            assert user is not None
            assert user.zitadel_sub == AUTHOR_SUB
        finally:
            db.close()
    finally:
        get_settings.cache_clear()
        get_engine.cache_clear()
        get_session_factory.cache_clear()
