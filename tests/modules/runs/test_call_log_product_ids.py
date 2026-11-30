"""Unit test pencarian produk dari id call log, untuk label Objek audit log (SCRUM-140)."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import MagicMock, patch

from app.modules.runs import repository, service
from app.modules.runs.models import CallLog

PRODUK_A = uuid.UUID("00000000-0000-0000-0000-0000000000f1")
PRODUK_B = uuid.UUID("00000000-0000-0000-0000-0000000000f2")
NOW = datetime(2026, 11, 6, 3, 0, tzinfo=UTC)


def _call_log(product_id: uuid.UUID) -> CallLog:
    return CallLog(
        id=uuid.uuid4(),
        attempt_id=uuid.uuid4(),
        product_id=product_id,
        started_at=NOW,
        ended_at=NOW,
        duration_ms=10,
        usd_idr_rate=Decimal("16000"),
        model_version="gemini-2.5-flash",
        result="success",
        raw={},
    )


# --- repository ---------------------------------------------------------------


def test_repository_maps_each_call_log_to_its_product(db_session):
    # Arrange
    satu, dua = _call_log(PRODUK_A), _call_log(PRODUK_B)
    db_session.add_all([satu, dua])
    db_session.flush()

    # Act
    hasil = repository.call_log_product_ids(db_session, {satu.id, dua.id})

    # Assert
    assert hasil == {satu.id: PRODUK_A, dua.id: PRODUK_B}


def test_repository_skips_ids_without_a_call_log_row(db_session):
    # Arrange
    ada = _call_log(PRODUK_A)
    db_session.add(ada)
    db_session.flush()
    hilang = uuid.uuid4()

    # Act
    hasil = repository.call_log_product_ids(db_session, {ada.id, hilang})

    # Assert
    assert hasil == {ada.id: PRODUK_A}


def test_repository_ignores_call_logs_that_were_not_asked_for(db_session):
    # Arrange
    diminta, lain = _call_log(PRODUK_A), _call_log(PRODUK_B)
    db_session.add_all([diminta, lain])
    db_session.flush()

    # Act
    hasil = repository.call_log_product_ids(db_session, {diminta.id})

    # Assert
    assert hasil == {diminta.id: PRODUK_A}


# --- service ------------------------------------------------------------------


def test_service_returns_empty_without_querying_when_no_ids():
    # Arrange
    db = MagicMock()

    # Act
    with patch.object(service, "repository") as repo:
        hasil = service.call_log_product_ids(db, set())

    # Assert
    assert hasil == {}
    repo.call_log_product_ids.assert_not_called()


def test_service_delegates_to_the_repository():
    # Arrange
    db, id_ = MagicMock(), uuid.uuid4()

    # Act
    with patch.object(service, "repository") as repo:
        repo.call_log_product_ids.return_value = {id_: PRODUK_A}
        hasil = service.call_log_product_ids(db, {id_})

    # Assert
    assert hasil == {id_: PRODUK_A}
    repo.call_log_product_ids.assert_called_once_with(db, {id_})
