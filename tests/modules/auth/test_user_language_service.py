"""Unit tests for the stored language preference (PBI-26 AC1, AC7, SCRUM-354).

Validates:
- users.language defaults to English
- repository.update_user_language persists the change
- AuthService.set_language (success, same value is a no-op, user not found 404)
"""

import uuid
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.modules.auth import repository
from app.modules.auth.models import User
from app.modules.auth.service import AuthService
from app.shared.database import Base
from app.shared.exceptions import NotFoundError
from app.shared.locale import Language
from app.shared.security import Role


@pytest.fixture
def real_db():
    """Isolated in-memory SQLite session, so the repository runs real queries."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def auth_service():
    return AuthService(MagicMock(spec=Session))


def _member(language: Language = Language.EN) -> User:
    return User(
        id=uuid.uuid4(),
        email="member@veritask.ai",
        name="Member",
        role=Role.CONTRIBUTOR,
        is_active=True,
        language=language,
    )


class TestRepositoryLanguage:
    def test_new_user_defaults_to_english(self, real_db):
        # Act
        user = repository.create_user(
            real_db, name="New", email="new@veritask.ai", role=Role.CONTRIBUTOR
        )

        # Assert
        assert user.language is Language.EN

    def test_update_persists_and_is_read_back(self, real_db):
        # Arrange
        user = repository.create_user(
            real_db, name="New", email="new@veritask.ai", role=Role.CONTRIBUTOR
        )

        # Act
        repository.update_user_language(real_db, user, Language.ID)
        real_db.expire_all()
        reloaded = repository.get_user_by_id(real_db, user.id)

        # Assert
        assert reloaded.language is Language.ID

    def test_update_can_switch_back_to_english(self, real_db):
        # Arrange
        user = repository.create_user(
            real_db, name="New", email="new@veritask.ai", role=Role.CONTRIBUTOR
        )
        repository.update_user_language(real_db, user, Language.ID)

        # Act
        updated = repository.update_user_language(real_db, user, Language.EN)

        # Assert
        assert updated.language is Language.EN


class TestSetLanguage:
    def test_changes_the_language_through_the_repository(self, auth_service, monkeypatch):
        # Arrange
        user = _member(Language.EN)
        update = MagicMock(return_value=user)
        monkeypatch.setattr("app.modules.auth.repository.get_user_by_id", lambda db, uid: user)
        monkeypatch.setattr("app.modules.auth.repository.update_user_language", update)

        # Act
        result = auth_service.set_language(user.id, Language.ID)

        # Assert
        update.assert_called_once_with(auth_service.db, user, Language.ID)
        assert result is user

    def test_same_language_is_a_no_op(self, auth_service, monkeypatch):
        # Arrange
        user = _member(Language.ID)
        update = MagicMock()
        monkeypatch.setattr("app.modules.auth.repository.get_user_by_id", lambda db, uid: user)
        monkeypatch.setattr("app.modules.auth.repository.update_user_language", update)

        # Act
        result = auth_service.set_language(user.id, Language.ID)

        # Assert
        update.assert_not_called()
        assert result is user
        assert result.language is Language.ID

    def test_unknown_user_raises_not_found(self, auth_service, monkeypatch):
        # Arrange
        update = MagicMock()
        monkeypatch.setattr("app.modules.auth.repository.get_user_by_id", lambda db, uid: None)
        monkeypatch.setattr("app.modules.auth.repository.update_user_language", update)

        # Act / Assert
        with pytest.raises(NotFoundError, match="User not found"):
            auth_service.set_language(uuid.uuid4(), Language.ID)
        update.assert_not_called()
