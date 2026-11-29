"""GET /reports/eligible-sessions. PBI-15 SCRUM-79 SCRUM-313.

Pembaca sesi diganti pembaca palsu; peran dipalsukan lewat as_role. Yang diuji: bentuk
response, kode status, dan filter.
"""

from dataclasses import replace

import pytest

from app.main import app
from app.modules.cases.models import SplitTag
from app.modules.reports.dependencies import get_session_record_reader
from app.modules.runs.models import SessionType
from app.shared.security import Role
from tests.modules.reports.test_report_generation import PembacaPalsu, _nilai, _ref, _rekaman

URL = "/reports/eligible-sessions"


@pytest.fixture
def pasang_pembaca():
    def pasang(*rekaman):
        app.dependency_overrides[get_session_record_reader] = lambda: PembacaPalsu(*rekaman)

    yield pasang
    app.dependency_overrides.pop(get_session_record_reader, None)


@pytest.fixture
def campuran(pasang_pembaca):
    layak = _rekaman("Produk A", [_nilai(1, "0.5", "0.5")])
    batal = _rekaman("Produk B", [_nilai(1, "0.5", "0.5")], status="cancelled")
    manual = _rekaman(
        "Produk C",
        [_nilai(1, "0.5", "0.5")],
        session_type=SessionType.MANUAL,
        status="finalized",
    )
    pasang_pembaca(layak, batal, manual)
    return layak, batal, manual


class TestList:
    def test_returns_every_session_with_its_eligibility_and_reasons(self, as_role, campuran):
        # Arrange
        layak, batal, _ = campuran
        client = as_role(Role.ADMIN)

        # Act
        respons = client.get(URL)

        # Assert
        assert respons.status_code == 200
        isi = respons.json()
        assert [item["product_name"] for item in isi] == ["Produk A", "Produk B", "Produk C"]
        assert isi[0] == {
            "session_id": str(layak.facts.session_id),
            "label": "Sesi Produk A",
            "product_id": str(layak.facts.product_id),
            "product_name": "Produk A",
            "judge_model_version": "judge-1",
            "rubric_label": None,
            "suite_labels": [],
            "case_kinds": ["test"],
            "test_case_count": 1,
            "dev_case_count": 0,
            "total_case_count": 1,
            "created_at": "2026-11-01T00:00:00Z",
            "session_type": "automatic",
            "purpose": "official",
            "status": "finished",
            "eligible": True,
            "reasons": [],
        }
        assert isi[1]["session_id"] == str(batal.facts.session_id)
        assert isi[1]["eligible"] is False
        assert [alasan["code"] for alasan in isi[1]["reasons"]] == ["SESSION_CANCELLED"]
        assert isi[1]["reasons"][0]["message"]

    @pytest.mark.parametrize("role", list(Role))
    def test_every_role_may_read_the_list(self, as_role, campuran, role):
        # Act
        respons = as_role(role).get(URL)

        # Assert
        assert respons.status_code == 200
        assert len(respons.json()) == 3

    @pytest.mark.parametrize("role", [Role.ADMIN, Role.DEVELOPER_AI])
    def test_counts_every_snapshot_item_once(self, as_role, pasang_pembaca, role):
        empty = _rekaman("Empty", [], rubrik=None)
        mixed = _rekaman(
            "Mixed",
            [_nilai(1, "0.5", "0.5")],
            repetisi=3,
            snapshot_tambahan=(_ref(2, split=SplitTag.DEV), _ref(3)),
        )
        pasang_pembaca(empty, mixed)
        response = as_role(role).get(URL)
        assert response.status_code == 200
        assert [
            (row["dev_case_count"], row["test_case_count"], row["total_case_count"])
            for row in response.json()
        ] == [(0, 0, 0), (1, 2, 3)]
        assert response.json()[1]["case_kinds"] == ["dev", "test"]

    @pytest.mark.parametrize("role", [Role.CONTRIBUTOR, Role.VIEWER])
    @pytest.mark.parametrize("with_test", [False, True], ids=["empty-to-dev", "test-to-mixed"])
    def test_adding_dev_cases_keeps_the_entire_visible_row_identical(
        self, as_role, pasang_pembaca, role, with_test
    ):
        record = _rekaman("Session", [_nilai(1, "0.5", "0.5")] if with_test else [])
        pasang_pembaca(record)
        client = as_role(role)
        before = client.get(URL)
        facts = record.facts
        with_dev = (*facts.snapshot_cases, _ref(2, split=SplitTag.DEV))
        pasang_pembaca(replace(record, facts=replace(facts, snapshot_cases=with_dev)))
        after = client.get(URL)

        assert before.status_code == after.status_code == 200
        assert before.json() == after.json()
        (row,) = after.json()
        assert row["case_kinds"] == (["test"] if with_test else [])
        assert row["test_case_count"] == int(with_test)
        assert {"dev_case_count", "total_case_count"}.isdisjoint(row)

    def test_the_manual_filter_leaves_automatic_sessions_out(self, as_role, campuran):
        # Act
        respons = as_role(Role.ADMIN).get(URL, params={"measurement_filter": "manual"})

        # Assert
        assert respons.status_code == 200
        assert [item["product_name"] for item in respons.json()] == ["Produk C"]

    def test_q_searches_the_label_product_name_and_session_id(self, as_role, campuran):
        # Arrange
        layak, _, _ = campuran
        client = as_role(Role.ADMIN)

        # Act
        per_produk = client.get(URL, params={"q": "produk b"})
        per_id = client.get(URL, params={"q": str(layak.facts.session_id)})

        # Assert
        assert [item["product_name"] for item in per_produk.json()] == ["Produk B"]
        assert [item["session_id"] for item in per_id.json()] == [str(layak.facts.session_id)]

    @pytest.mark.parametrize(
        ("validity", "diharapkan"),
        [("valid", ["Produk A", "Produk C"]), ("invalid", ["Produk B"]), ("all", None)],
    )
    def test_validity_keeps_valid_or_invalid_sessions(
        self, as_role, campuran, validity, diharapkan
    ):
        # Act
        respons = as_role(Role.VIEWER).get(URL, params={"validity": validity})

        # Assert
        assert respons.status_code == 200
        nama = [item["product_name"] for item in respons.json()]
        assert nama == (diharapkan or ["Produk A", "Produk B", "Produk C"])

    def test_product_keeps_only_that_product(self, as_role, campuran):
        # Arrange
        _, batal, _ = campuran

        # Act
        respons = as_role(Role.ADMIN).get(URL, params={"product": str(batal.facts.product_id)})

        # Assert
        assert [item["product_name"] for item in respons.json()] == ["Produk B"]

    def test_filters_combine_with_the_measurement_filter(self, as_role, campuran):
        # Act
        respons = as_role(Role.ADMIN).get(
            URL, params={"measurement_filter": "manual", "validity": "invalid", "q": "produk"}
        )

        # Assert
        assert respons.status_code == 200
        assert respons.json() == []

    def test_each_session_reports_its_case_kinds(self, as_role, campuran):
        # Act
        respons = as_role(Role.ADMIN).get(URL, params={"validity": "invalid"})

        # Assert
        assert respons.json()[0]["case_kinds"] == ["test"]

    @pytest.mark.parametrize(
        "params",
        [
            {"validity": "layak"},
            {"product": "bukan-uuid"},
            {"q": "x" * 201},
        ],
    )
    def test_an_invalid_filter_value_is_422(self, as_role, campuran, params):
        # Act
        respons = as_role(Role.ADMIN).get(URL, params=params)

        # Assert
        assert respons.status_code == 422

    def test_an_unknown_filter_is_422(self, as_role, campuran):
        # Act
        respons = as_role(Role.ADMIN).get(URL, params={"measurement_filter": "semua"})

        # Assert
        assert respons.status_code == 422

    def test_no_sessions_is_an_empty_list(self, as_role, pasang_pembaca):
        # Arrange
        pasang_pembaca()

        # Act
        respons = as_role(Role.ADMIN).get(URL)

        # Assert
        assert respons.status_code == 200
        assert respons.json() == []

    def test_without_a_session_the_answer_is_401(self, client, campuran):
        # Act
        respons = client.get(URL)

        # Assert
        assert respons.status_code == 401
