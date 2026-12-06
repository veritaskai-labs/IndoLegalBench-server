"""Local SQLite bootstrap for a quick run without PostgreSQL.

Only for APP_ENV=local with a sqlite DATABASE_URL: creates the tables and the seed
users. PostgreSQL databases use Alembic migrations instead.
"""

from app.modules.auth.seeds import seed_users
from app.shared.config import get_settings
from app.shared.database import Base, get_engine, get_session_factory


def bootstrap_local_sqlite() -> None:
    settings = get_settings()
    if settings.app_env != "local":
        return
    if not settings.database_url.startswith("sqlite"):
        return

    # Register tables on Base.metadata (same imports Alembic uses).
    from app.modules.audit import models as audit_models  # noqa: F401
    from app.modules.auth import models as auth_models  # noqa: F401
    from app.modules.cases import models as cases_models  # noqa: F401
    from app.modules.suites import models as suites_models  # noqa: F401

    engine = get_engine()
    Base.metadata.create_all(bind=engine)
    db = get_session_factory()()
    try:
        seed_users(db)
    finally:
        db.close()
