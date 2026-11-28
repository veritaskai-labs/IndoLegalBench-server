"""Unit test reports/history.py, riwayat laporan (PBI-15 SCRUM-320, diagram D3 langkah 10 dan 11).

Repository di-mock (create_autospec), jadi yang diuji hanya logika service: filter
D9 yang dikirim ke repository, penolakan laporan yang tidak boleh dibaca, dan cara hasil
beku dirakit menjadi ReportDetail tanpa menghitung ulang (keputusan SA di D1).

Label: Positif = jalur normal, Negatif = harus ditolak, Edge = data batas atau tidak rapi.
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import create_autospec

import pytest
from pydantic import ValidationError

from app.modules.cases.models import SplitTag
from app.modules.cases.service import MASKED_CASE_CODE
from app.modules.reports import history, repository
from app.modules.reports.access import ReportVisibility
from app.modules.reports.models import (
    MeasurementFilter,
    MeasurementKind,
    ProductLabelMode,
    Report,
    ReportLanguage,
    ReportMarkerCode,
    ReportResult,
    ReportSession,
    ReportStatus,
    ScoreScope,
    ScoreSplit,
)
from app.modules.reports.repository import CaseBasisRow, ReportContents
from app.modules.reports.schemas import ReportSummary
from app.shared.exceptions import NotFoundError
from app.shared.pagination import PageParams
from app.shared.security import CurrentUser, Role

PEMBUAT = uuid.UUID("00000000-0000-0000-0000-0000000000b1")
ORANG_LAIN = uuid.UUID("00000000-0000-0000-0000-0000000000b2")
SESI_A = uuid.UUID("00000000-0000-0000-0000-00000000005a")
SESI_B = uuid.UUID("00000000-0000-0000-0000-00000000005b")
PRODUK_A = uuid.UUID("00000000-0000-0000-0000-0000000000a1")
PRODUK_B = uuid.UUID("00000000-0000-0000-0000-0000000000a2")
DB = object()  # Sesi database palsu: service hanya meneruskannya ke repository.


@pytest.fixture
def repo(monkeypatch):
    """Repository tiruan dengan tanda tangan fungsi asli, jadi salah argumen langsung gagal."""
    tiruan = create_autospec(repository, instance=True)
    monkeypatch.setattr(history, "repository", tiruan)
    return tiruan


def _pengguna(role=Role.VIEWER, user_id=PEMBUAT) -> CurrentUser:
    return CurrentUser(user_id=user_id, name="Uji", email="uji@veritask.test", role=role)


def _laporan(**ubah) -> Report:
    """Baris ORM yang belum disimpan; status dan created_at diisi karena default DB tidak jalan."""
    isi = {
        "id": uuid.uuid4(),
        "title": "Laporan Desember",
        "score_scope": ScoreScope.TEST,
        "has_dev_scores": False,
        "measurement_filter": MeasurementFilter.ALL,
        "product_label_mode": ProductLabelMode.REAL_NAME,
        "language": "id",
        "status": ReportStatus.SAVED,
        "rubric_version_id": uuid.uuid4(),
        "judge_model_name": "judge-2026-12",
        "case_basis_count": 2,
        "created_by": PEMBUAT,
        "created_at": datetime(2026, 12, 1, tzinfo=UTC),
    } | ubah
    return Report(**isi)


def _sesi(report: Report, session_id: uuid.UUID, label: str, **ubah) -> ReportSession:
    isi = {
        "report_id": report.id,
        "session_id": session_id,
        "product_id": uuid.uuid4(),
        "product_label": label,
        "measurement_kind": MeasurementKind.AUTOMATIC,
        "is_trial": False,
        "markers": [],
    } | ubah
    return ReportSession(**isi)


def _hasil(report: Report, session_id: uuid.UUID, rank: int, **ubah) -> ReportResult:
    isi = {
        "id": uuid.uuid4(),
        "report_id": report.id,
        "session_id": session_id,
        "score_split": ScoreSplit.TEST,
        "cases_graded_count": 3,
        "cases_basis_count": 2,
        "det_score": Decimal("0.75"),
        "llm_score": Decimal("0.50"),
        "total_score": Decimal("0.63"),  # Ada di tabel, tetapi tidak boleh ikut dikirim.
        "failure_rate": Decimal("1.50"),
        "rank": rank,
        "repetitions": 3,
        "product_model_version": "model-2026-12",
        "judge_model_version": "judge-2026-12",
    } | ubah
    return ReportResult(**isi)


def _isi(report: Report, **ubah) -> ReportContents:
    isi = {
        "rubric_version_no": 4,
        "sessions": [_sesi(report, SESI_A, "Gemini"), _sesi(report, SESI_B, "Justisio")],
        "results": [_hasil(report, SESI_A, 1), _hasil(report, SESI_B, 2)],
        "case_basis": [CaseBasisRow("UAT-PHK-001", 2, SplitTag.TEST, uuid.uuid4())],
    } | ubah
    return ReportContents(**isi)


# --- Daftar laporan tersimpan (GET /reports) ----------------------------------


def test_list_reports_mengirim_filter_d9_dan_halaman_ke_repository(repo):
    """Positif: Viewer hanya meminta laporan miliknya atau yang terbit, tanpa skor dev."""
    # Arrange
    laporan = _laporan()
    repo.list_reports.return_value = ([laporan], 41)
    repo.frozen_product_labels.return_value = {}

    # Act
    halaman = history.list_reports(DB, _pengguna(), PageParams(page=3, size=20))

    # Assert
    repo.list_reports.assert_called_once_with(
        DB,
        ReportVisibility(viewer_id=PEMBUAT, all_saved=False, include_dev=False),
        offset=40,
        limit=20,
    )
    assert (halaman.total, halaman.page, halaman.size) == (41, 3, 20)
    assert [item.id for item in halaman.items] == [laporan.id]
    assert halaman.items[0].title == "Laporan Desember"


def test_list_reports_kosong_tetap_halaman_valid(repo):
    """Edge: pengguna baru belum punya laporan, daftar kosong bukan galat."""
    # Arrange
    repo.list_reports.return_value = ([], 0)
    repo.frozen_product_labels.return_value = {}

    # Act
    halaman = history.list_reports(DB, _pengguna(Role.ADMIN), PageParams())

    # Assert
    assert (halaman.items, halaman.total) == ([], 0)


def test_list_reports_memuat_produk_dari_label_beku(repo):
    """Positif: tiap baris daftar membawa produk yang dibandingkan, sesuai label beku (AC9)."""
    # Arrange
    pertama, kedua = _laporan(), _laporan(title="Laporan Januari")
    repo.list_reports.return_value = ([pertama, kedua], 2)
    repo.frozen_product_labels.return_value = {
        pertama.id: ["Gemini", "Justisio"],
        kedua.id: ["Product A", "Product B", "Product C"],
    }

    # Act
    halaman = history.list_reports(DB, _pengguna(Role.ADMIN), PageParams())

    # Assert
    assert [item.products for item in halaman.items] == [
        ["Gemini", "Justisio"],
        ["Product A", "Product B", "Product C"],
    ]


def test_list_reports_mengambil_label_satu_kali_untuk_seluruh_halaman(repo):
    """Positif: satu query label per halaman, bukan satu per laporan (tanpa N+1)."""
    # Arrange
    pertama, kedua = _laporan(), _laporan()
    repo.list_reports.return_value = ([pertama, kedua], 2)
    repo.frozen_product_labels.return_value = {}

    # Act
    history.list_reports(DB, _pengguna(Role.ADMIN), PageParams())

    # Assert
    repo.frozen_product_labels.assert_called_once_with(DB, [pertama.id, kedua.id])


def test_list_reports_laporan_tanpa_sesi_punya_daftar_produk_kosong(repo):
    """Edge: laporan yang tidak punya baris sesi tetap valid dengan produk kosong, bukan galat."""
    # Arrange
    laporan = _laporan()
    repo.list_reports.return_value = ([laporan], 1)
    repo.frozen_product_labels.return_value = {}

    # Act
    halaman = history.list_reports(DB, _pengguna(), PageParams())

    # Assert
    assert halaman.items[0].products == []


# --- Buka ulang satu laporan (GET /reports/{id}) -----------------------------


def test_get_report_merakit_hasil_beku_tanpa_menghitung_ulang(repo):
    """Positif: angka yang dikembalikan persis angka tersimpan, diurutkan per sesi (D1, D3)."""
    # Arrange
    laporan = _laporan()
    repo.get_report.return_value = laporan
    repo.contents.return_value = _isi(laporan)

    # Act
    detail = history.get_report(DB, laporan.id, _pengguna())

    # Assert
    repo.contents.assert_called_once_with(DB, laporan)
    assert detail.rubric_version_no == 4
    assert [s.product_label for s in detail.sessions] == ["Gemini", "Justisio"]
    gemini = detail.sessions[0].results[0]
    assert (gemini.rank, gemini.det_score, gemini.llm_score) == (
        1,
        Decimal("0.75"),
        Decimal("0.50"),
    )
    assert detail.case_basis[0].model_dump() == {
        "case_code": "UAT-PHK-001",
        "case_version_no": 2,
        "split_tag": SplitTag.TEST,
    }


def test_get_report_memuat_produk_sesuai_label_sesi(repo):
    """Positif: detail laporan membawa daftar produk yang sama dengan sesinya (AC9)."""
    # Arrange
    laporan = _laporan()
    repo.get_report.return_value = laporan
    repo.contents.return_value = _isi(laporan)

    # Act
    detail = history.get_report(DB, laporan.id, _pengguna())

    # Assert
    assert detail.products == ["Gemini", "Justisio"]


def test_respons_laporan_mewajibkan_produk():
    """Negatif: products wajib di daftar dan detail, supaya tipe klien tidak opsional (AC9)."""
    # Arrange
    ringkasan = {
        "id": uuid.uuid4(),
        "title": "Laporan",
        "score_scope": ScoreScope.TEST,
        "has_dev_scores": False,
        "status": ReportStatus.SAVED,
        "created_by": PEMBUAT,
        "created_at": datetime(2026, 12, 1, tzinfo=UTC),
    }

    # Act / Assert
    with pytest.raises(ValidationError, match="products"):
        ReportSummary(**ringkasan)
    assert "products" in ReportSummary.model_json_schema(mode="serialization")["required"]


def test_get_report_hasil_hanya_masuk_ke_sesinya_sendiri(repo):
    """Positif: hasil Dev + Test (tiga baris per sesi) tidak tertukar antar produk."""
    # Arrange
    laporan = _laporan(score_scope=ScoreScope.DEV_TEST, has_dev_scores=True)
    hasil = [_hasil(laporan, SESI_A, 1, score_split=split) for split in ScoreSplit]
    repo.get_report.return_value = laporan
    repo.contents.return_value = _isi(laporan, results=[*hasil, _hasil(laporan, SESI_B, 2)])

    # Act
    detail = history.get_report(DB, laporan.id, _pengguna(Role.ADMIN))

    # Assert
    assert [r.score_split for r in detail.sessions[0].results] == list(ScoreSplit)
    assert len(detail.sessions[1].results) == 1


def test_get_report_membaca_penanda_dan_uji_coba(repo):
    """Positif: penanda D2 dari JSONB dan kolom is_trial ikut terbaca (AC label dan penanda)."""
    # Arrange
    laporan = _laporan()
    sesi = _sesi(
        laporan,
        SESI_A,
        "Justisio",
        measurement_kind=MeasurementKind.MANUAL,
        is_trial=True,
        markers=[{"code": "refusals", "detail": "2"}, {"code": "repetitions_differ"}],
    )
    repo.get_report.return_value = laporan
    repo.contents.return_value = _isi(laporan, sessions=[sesi], results=[])

    # Act
    detail = history.get_report(DB, laporan.id, _pengguna())

    # Assert
    hasil = detail.sessions[0]
    assert (hasil.measurement_kind, hasil.is_trial) == (MeasurementKind.MANUAL, True)
    # Edge: detail boleh tidak ada.
    assert [(m.code, m.detail) for m in hasil.markers] == [
        (ReportMarkerCode.REFUSALS, "2"),
        (ReportMarkerCode.REPETITIONS_DIFFER, None),
    ]


@pytest.mark.parametrize("role", [Role.ADMIN, Role.VIEWER])
def test_get_report_mode_kode_tidak_membuka_identitas_produk(repo, role):
    """Negatif: laporan mode kode (AC9) tidak mengirim apa pun yang menunjuk produk aslinya.

    product_id dan session_id tidak ada di respons, dan versi model produk (yang biasanya
    menyebut nama produk) dikosongkan. Berlaku juga untuk Admin, karena PDF yang ia unduh
    dibagikan ke luar. Versi model juri tetap terkirim (AC3).
    """
    # Arrange
    laporan = _laporan(product_label_mode=ProductLabelMode.CODE)
    repo.get_report.return_value = laporan
    repo.product_names.return_value = {}
    repo.contents.return_value = _isi(
        laporan,
        sessions=[_sesi(laporan, SESI_A, "Produk A")],
        results=[_hasil(laporan, SESI_A, 1, product_model_version="Justisio-v3")],
    )

    # Act
    detail = history.get_report(DB, laporan.id, _pengguna(role))

    # Assert
    sesi = detail.sessions[0].model_dump()
    assert sesi["product_label"] == "Produk A"
    assert "product_id" not in sesi and "session_id" not in sesi
    assert sesi["results"][0]["product_model_version"] is None
    assert sesi["results"][0]["judge_model_version"] == "judge-2026-12"


def _laporan_kode(repo, **ubah_isi):
    """Laporan mode kode dengan dua sesi yang product_id-nya diketahui, siap dibaca."""
    laporan = _laporan(product_label_mode=ProductLabelMode.CODE)
    sesi = [
        _sesi(laporan, SESI_A, "Product A", product_id=PRODUK_A),
        _sesi(laporan, SESI_B, "Product B", product_id=PRODUK_B),
    ]
    repo.get_report.return_value = laporan
    repo.contents.return_value = _isi(laporan, sessions=sesi, **ubah_isi)
    return laporan


def test_get_report_admin_mode_kode_menerima_pemetaan_kode_ke_nama_asli(repo):
    """Positif: Admin membaca laporan kode beserta nama asli di balik tiap kode (AC9)."""
    # Arrange
    laporan = _laporan_kode(repo)
    repo.product_names.return_value = {PRODUK_A: "Justisio", PRODUK_B: "Gemini"}

    # Act
    detail = history.get_report(DB, laporan.id, _pengguna(Role.ADMIN))

    # Assert
    repo.product_names.assert_called_once_with(DB, [PRODUK_A, PRODUK_B])
    assert [m.model_dump() for m in detail.product_mapping] == [
        {"label": "Product A", "real_name": "Justisio"},
        {"label": "Product B", "real_name": "Gemini"},
    ]


@pytest.mark.parametrize("role", [Role.DEVELOPER_AI, Role.CONTRIBUTOR, Role.VIEWER])
def test_get_report_peran_lain_tidak_menerima_pemetaan(repo, role):
    """Negatif: selain Admin, pemetaan tidak dikirim dan nama asli tidak pernah dibaca (AC9)."""
    # Arrange
    laporan = _laporan_kode(repo)
    laporan.created_by = PEMBUAT  # Pemilik sendiri pun tidak berhak (Developer AI butuh skor dev).
    laporan.status = ReportStatus.PUBLISHED

    # Act
    detail = history.get_report(DB, laporan.id, _pengguna(role))

    # Assert
    assert detail.product_mapping is None
    repo.product_names.assert_not_called()


def test_get_report_admin_mode_nama_asli_tanpa_pemetaan(repo):
    """Edge: label sudah nama asli, jadi tidak ada yang dipetakan dan tidak ada query tambahan."""
    # Arrange
    laporan = _laporan()
    repo.get_report.return_value = laporan
    repo.contents.return_value = _isi(laporan)

    # Act
    detail = history.get_report(DB, laporan.id, _pengguna(Role.ADMIN))

    # Assert
    assert detail.product_mapping is None
    repo.product_names.assert_not_called()


def test_get_report_produk_yang_tidak_ditemukan_dipetakan_ke_kosong(repo):
    """Edge: product_id tanpa baris produk tidak membuat galat 500, nama aslinya kosong."""
    # Arrange
    laporan = _laporan_kode(repo)
    repo.product_names.return_value = {PRODUK_A: "Justisio"}

    # Act
    detail = history.get_report(DB, laporan.id, _pengguna(Role.ADMIN))

    # Assert
    assert [(m.label, m.real_name) for m in detail.product_mapping] == [
        ("Product A", "Justisio"),
        ("Product B", None),
    ]


def test_get_report_nama_asli_tetap_mengirim_versi_model_tanpa_total_score(repo):
    """Positif dan negatif: mode nama asli memuat versi model (AC3); total_score tidak pernah
    dikirim karena D1 memakainya hanya untuk menghitung rank."""
    # Arrange
    laporan = _laporan(product_label_mode=ProductLabelMode.REAL_NAME)
    repo.get_report.return_value = laporan
    repo.contents.return_value = _isi(laporan)

    # Act
    detail = history.get_report(DB, laporan.id, _pengguna())

    # Assert
    hasil = detail.sessions[0].results[0].model_dump()
    assert hasil["product_model_version"] == "model-2026-12"
    assert "total_score" not in hasil


def test_get_report_kode_kasus_test_disamarkan_untuk_developer_ai(repo):
    """Negatif: Developer AI membuka laporan Dev + Test tanpa melihat kode kasus test (D9 aturan 2)."""
    # Arrange
    laporan = _laporan(score_scope=ScoreScope.DEV_TEST, has_dev_scores=True)
    repo.get_report.return_value = laporan
    repo.contents.return_value = _isi(
        laporan,
        case_basis=[
            CaseBasisRow("UAT-PHK-001", 2, SplitTag.TEST, uuid.uuid4()),
            CaseBasisRow("DEV-PHK-009", 1, SplitTag.DEV, uuid.uuid4()),
        ],
    )

    # Act
    detail = history.get_report(DB, laporan.id, _pengguna(Role.DEVELOPER_AI, user_id=PEMBUAT))

    # Assert
    assert [k.case_code for k in detail.case_basis] == [MASKED_CASE_CODE, "DEV-PHK-009"]


def test_get_report_tidak_ada_ditolak_404(repo):
    """Negatif: id laporan yang tidak ada."""
    # Arrange
    repo.get_report.return_value = None

    # Act / Assert
    with pytest.raises(NotFoundError) as galat:
        history.get_report(DB, uuid.uuid4(), _pengguna())
    assert galat.value.code == history.REPORT_NOT_FOUND
    repo.contents.assert_not_called()


@pytest.mark.parametrize(
    ("role", "ubah"),
    [
        # Negatif: laporan tersimpan milik orang lain (D9, hanya Admin).
        (Role.CONTRIBUTOR, {"created_by": ORANG_LAIN}),
        # Negatif: laporan skor dev untuk Viewer (D9 aturan umum 3).
        (Role.VIEWER, {"score_scope": ScoreScope.DEV, "has_dev_scores": True}),
    ],
)
def test_get_report_yang_tidak_boleh_dibaca_disamarkan_sebagai_404(repo, role, ubah):
    """Negatif: laporan yang tidak boleh dibaca dijawab 404, bukan 403.

    Dengan begitu pengguna tidak bisa menebak laporan tersimpan orang lain ada atau tidak,
    dan isi hasil beku tidak pernah dibaca dari database.
    """
    # Arrange
    laporan = _laporan(**ubah)
    repo.get_report.return_value = laporan

    # Act / Assert
    with pytest.raises(NotFoundError):
        history.get_report(DB, laporan.id, _pengguna(role))
    repo.contents.assert_not_called()


# --- Unduh PDF (GET /reports/{id}/pdf) ----------------------------------------


def test_report_pdf_mencetak_hasil_beku_yang_sama_dengan_detail(repo, monkeypatch):
    """Positif: PDF dibuat dari ReportDetail yang sama dengan halaman web (D3 langkah 14 dan 15)."""
    # Arrange
    laporan = _laporan()
    repo.get_report.return_value = laporan
    repo.contents.return_value = _isi(laporan)
    renderer = create_autospec(history.ReportPdfRenderer, instance=True)
    renderer.render.return_value = b"%PDF-palsu"
    monkeypatch.setattr(history, "_PDF", renderer)

    # Act
    isi, nama = history.report_pdf(DB, laporan.id, _pengguna())

    # Assert
    detail = renderer.render.call_args.args[0]
    assert (detail.id, detail.rubric_version_no) == (laporan.id, 4)
    assert isi == b"%PDF-palsu"
    assert nama == f"laporan-{laporan.id}-id.pdf"


def test_report_pdf_memakai_aturan_baca_yang_sama(repo, monkeypatch):
    """Negatif: laporan yang tidak boleh dibuka juga tidak boleh diunduh, dan PDF tidak dibuat."""
    # Arrange
    repo.get_report.return_value = _laporan(created_by=ORANG_LAIN)
    renderer = create_autospec(history.ReportPdfRenderer, instance=True)
    monkeypatch.setattr(history, "_PDF", renderer)

    # Act / Assert
    with pytest.raises(NotFoundError):
        history.report_pdf(DB, uuid.uuid4(), _pengguna(Role.VIEWER))
    renderer.render.assert_not_called()


def test_report_pdf_admin_mode_kode_tidak_membawa_pemetaan(repo, monkeypatch):
    """Negatif: PDF dibagikan ke luar, jadi pemetaan tidak ikut walau pembacanya Admin (AC9)."""
    # Arrange
    laporan = _laporan_kode(repo)
    renderer = create_autospec(history.ReportPdfRenderer, instance=True)
    renderer.render.return_value = b"%PDF-palsu"
    monkeypatch.setattr(history, "_PDF", renderer)

    # Act
    history.report_pdf(DB, laporan.id, _pengguna(Role.ADMIN))

    # Assert
    assert renderer.render.call_args.args[0].product_mapping is None
    repo.product_names.assert_not_called()


@pytest.mark.parametrize(
    ("diminta", "dicetak"),
    [(None, "id"), (ReportLanguage.EN, "en"), (ReportLanguage.ID, "id")],
)
def test_report_pdf_memakai_bahasa_diminta_atau_bahasa_laporan(repo, monkeypatch, diminta, dicetak):
    """PBI-26 SCRUM-355: urutan permintaan > bahasa laporan; detail web tetap tanpa language."""
    laporan = _laporan()
    repo.get_report.return_value = laporan
    repo.contents.return_value = _isi(laporan)
    renderer = create_autospec(history.ReportPdfRenderer, instance=True)
    renderer.render.return_value = b"%PDF-palsu"
    monkeypatch.setattr(history, "_PDF", renderer)

    _, nama = history.report_pdf(DB, laporan.id, _pengguna(), language=diminta)

    assert renderer.render.call_args.args[0].language == dicetak
    assert nama == f"laporan-{laporan.id}-{dicetak}.pdf"
