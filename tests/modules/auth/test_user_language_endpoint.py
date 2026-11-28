"""Integration tests for the language preference endpoints (PBI-26 AC1, AC7, SCRUM-354).

Real fake-OIDC login, real routes, in-memory SQLite. Validates:
- GET /me returns the stored language (English by default)
- PATCH /me/language saves it, and it is still there on the next read and next login
- invalid, null and missing values are 422, no session is 401
- every role can change its own language, and nobody else's is touched
"""

import pytest

from app.modules.auth.models import User
from app.modules.auth.seeds import (
    ADMIN_ID,
    ADMIN_SUB,
    AUTHOR_ID,
    AUTHOR_SUB,
    DEVELOPER_AI_SUB,
    REVIEWER_SUB,
    VIEWER_SUB,
)
from tests.login import complete_login


def _stored_language(db_session, user_id) -> str:
    db_session.expire_all()
    return db_session.get(User, user_id).language.value


def test_me_returns_english_by_default(client, db_session):
    # Arrange
    complete_login(client, db_session, AUTHOR_SUB)

    # Act
    response = client.get("/me")

    # Assert
    assert response.status_code == 200
    assert response.json()["language"] == "en"


def test_patch_saves_the_language_and_returns_the_profile(client, db_session):
    # Arrange
    complete_login(client, db_session, AUTHOR_SUB)

    # Act
    response = client.patch("/me/language", json={"language": "id"})

    # Assert
    assert response.status_code == 200
    body = response.json()
    assert body["language"] == "id"
    assert body["id"] == str(AUTHOR_ID)
    assert body["email"] == "author@veritask.test"
    assert _stored_language(db_session, AUTHOR_ID) == "id"


def test_choice_survives_a_new_login(client, db_session):
    # Arrange
    complete_login(client, db_session, AUTHOR_SUB)
    client.patch("/me/language", json={"language": "id"})
    client.post("/auth/logout")
    client.cookies.clear()

    # Act
    complete_login(client, db_session, AUTHOR_SUB)
    response = client.get("/me")

    # Assert
    assert response.json()["language"] == "id"


def test_same_language_twice_is_accepted(client, db_session):
    # Arrange
    complete_login(client, db_session, AUTHOR_SUB)
    client.patch("/me/language", json={"language": "id"})

    # Act
    response = client.patch("/me/language", json={"language": "id"})

    # Assert
    assert response.status_code == 200
    assert response.json()["language"] == "id"


def test_user_can_switch_back_to_english(client, db_session):
    # Arrange
    complete_login(client, db_session, AUTHOR_SUB)
    client.patch("/me/language", json={"language": "id"})

    # Act
    response = client.patch("/me/language", json={"language": "en"})

    # Assert
    assert response.status_code == 200
    assert _stored_language(db_session, AUTHOR_ID) == "en"


@pytest.mark.parametrize(
    "payload",
    [
        {"language": "fr"},
        {"language": "EN"},
        {"language": ""},
        {"language": None},
        {"language": 1},
        {},
    ],
)
def test_invalid_payload_is_422_and_changes_nothing(client, db_session, payload):
    # Arrange
    complete_login(client, db_session, AUTHOR_SUB)

    # Act
    response = client.patch("/me/language", json=payload)

    # Assert
    assert response.status_code == 422
    assert _stored_language(db_session, AUTHOR_ID) == "en"


def test_without_a_session_is_401(client):
    # Act
    response = client.patch("/me/language", json={"language": "id"})

    # Assert
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"


@pytest.mark.parametrize("sub", [AUTHOR_SUB, REVIEWER_SUB, ADMIN_SUB, VIEWER_SUB, DEVELOPER_AI_SUB])
def test_every_role_can_change_its_own_language(client, db_session, sub):
    # Arrange
    complete_login(client, db_session, sub)

    # Act
    response = client.patch("/me/language", json={"language": "id"})

    # Assert
    assert response.status_code == 200
    assert response.json()["language"] == "id"


def test_changing_one_user_does_not_touch_another(client, db_session):
    # Arrange
    complete_login(client, db_session, AUTHOR_SUB)

    # Act
    client.patch("/me/language", json={"language": "id"})

    # Assert
    assert _stored_language(db_session, AUTHOR_ID) == "id"
    assert _stored_language(db_session, ADMIN_ID) == "en"
