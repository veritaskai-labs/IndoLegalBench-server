"""Isi berkas CSV skor satu sesi. PBI-16 SCRUM-83 SCRUM-327, PBI-26 SCRUM-355.

AC5 (isi dan catatan versi) dan usulan teknis netralisasi sel formula. Murni, tanpa DB.
Review PR #152: kasus yang tidak dinilai tetap tertulis dengan status, versi yang tidak
diketahui tertulis "tidak tercatat", dan formula di balik spasi atau baris baru dinetralkan.
PBI-26 (SCRUM-355): berkas tersedia dalam bahasa Indonesia dan Inggris (AC6); angka versi
Indonesia memakai koma desimal dalam sel berkutip (AC5, keputusan PO 28 Nov, opsi B).
"""

import csv
import io
from decimal import Decimal

import pytest

from app.modules.reports.models import MeasurementKind, ReportLanguage
from app.modules.reports.score_csv import (
    CSV_LABELS,
    ScoreCsvRow,
    ScoreCsvSession,
    neutralize_cell,
    render_score_csv,
)


def _sesi(**ubah) -> ScoreCsvSession:
    bawaan = {
        "product_name": "DeepSeek",
        "measurement_kind": MeasurementKind.AUTOMATIC,
        "rubric_version": "3",
        "product_model_version": "deepseek-v3",
        "judge_model_version": "judge-1",
        "trial": False,
    }
    return ScoreCsvSession(**{**bawaan, **ubah})


def _baris(**ubah) -> ScoreCsvRow:
    bawaan = {
        "case_code": "PDT-001",
        "case_version": "2",
        "det_score": Decimal("0.8"),
        "llm_score": Decimal("0.75"),
        "graded": True,
    }
    return ScoreCsvRow(**{**bawaan, **ubah})


def _baca(isi: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(isi.decode("utf-8-sig"))))


ID = ReportLanguage.ID
EN = ReportLanguage.EN
TIDAK_TERCATAT = "tidak tercatat"


def _csv(sesi, baris, language=ID) -> bytes:
    return render_score_csv(sesi, baris, language)


# AC5: susunan kolom.


def test_kolom_berisi_kasus_produk_skor_jenis_dan_catatan_versi():
    assert list(CSV_LABELS[ID].header) == [
        "Kasus",
        "Versi Kasus",
        "Produk",
        "Jenis Pengukuran",
        "Status Penilaian",
        "Skor Deterministik",
        "Skor LLM",
        "Versi Rubrik",
        "Versi Model Produk",
        "Model Penilai",
        "Uji Coba",
    ]


@pytest.mark.parametrize("bahasa", list(ReportLanguage))
def test_tanpa_kolom_jawaban_asli_atau_alasan_penilaian(bahasa):
    terlarang = {"jawaban", "alasan", "answer", "reason", "rationale"}

    assert not {kolom.lower() for kolom in CSV_LABELS[bahasa].header} & terlarang


def test_satu_baris_per_kasus_dengan_catatan_sesi_di_setiap_baris():
    isi = _csv(_sesi(), (_baris(), _baris(case_code="PDT-002", case_version="1")))

    baris = _baca(isi)
    assert [b["Kasus"] for b in baris] == ["PDT-001", "PDT-002"]
    assert [b["Versi Kasus"] for b in baris] == ["2", "1"]
    assert {b["Produk"] for b in baris} == {"DeepSeek"}
    assert {b["Jenis Pengukuran"] for b in baris} == {"Otomatis"}
    assert {b["Versi Rubrik"] for b in baris} == {"3"}
    assert {b["Versi Model Produk"] for b in baris} == {"deepseek-v3"}
    assert {b["Model Penilai"] for b in baris} == {"judge-1"}


def test_jenis_pengukuran_manual_tertulis_manual():
    isi = _csv(_sesi(measurement_kind=MeasurementKind.MANUAL), (_baris(),))

    assert _baca(isi)[0]["Jenis Pengukuran"] == "Manual"


def test_sesi_tanpa_kasus_dinilai_tetap_berkas_berisi_header():
    isi = _csv(_sesi(), ())

    assert _baca(isi) == []
    assert isi.decode("utf-8-sig").splitlines()[0].split(",") == list(CSV_LABELS[ID].header)


# AC5: skor dua desimal, kosong bukan nol.


@pytest.mark.parametrize(
    ("skor", "tertulis"),
    [("0.8", "0,80"), ("0.805", "0,81"), ("0.004", "0,00"), ("1", "1,00"), ("0.6666", "0,67")],
)
def test_skor_ditulis_dua_desimal_dibulatkan_setengah_ke_atas(skor, tertulis):
    """Versi Indonesia memakai koma desimal (AC5, opsi B)."""
    isi = _csv(_sesi(), (_baris(det_score=Decimal(skor), llm_score=Decimal(skor)),))

    baris = _baca(isi)[0]
    assert baris["Skor Deterministik"] == tertulis
    assert baris["Skor LLM"] == tertulis


def test_skor_yang_belum_ada_ditulis_kosong_bukan_nol():
    isi = _csv(_sesi(), (_baris(det_score=None, llm_score=Decimal("0.5")),))

    baris = _baca(isi)[0]
    assert baris["Skor Deterministik"] == ""
    assert baris["Skor LLM"] == "0,50"


# D2: sesi Uji Coba wajib bertanda di CSV.


def test_sesi_uji_coba_bertanda_di_setiap_baris():
    isi = _csv(_sesi(trial=True), (_baris(), _baris(case_code="PDT-002")))

    assert {b["Uji Coba"] for b in _baca(isi)} == {"ya"}


def test_sesi_resmi_bukan_uji_coba():
    isi = _csv(_sesi(trial=False), (_baris(),))

    assert _baca(isi)[0]["Uji Coba"] == "tidak"


def test_versi_yang_tidak_diketahui_ditulis_tidak_tercatat_bukan_kosong():
    isi = _csv(
        _sesi(rubric_version="", product_model_version="", judge_model_version=""),
        (_baris(case_version=""),),
    )

    baris = _baca(isi)[0]
    assert CSV_LABELS[ID].not_recorded == TIDAK_TERCATAT
    assert baris["Versi Kasus"] == TIDAK_TERCATAT
    assert baris["Versi Rubrik"] == TIDAK_TERCATAT
    assert baris["Versi Model Produk"] == TIDAK_TERCATAT
    assert baris["Model Penilai"] == TIDAK_TERCATAT


# Review PR #152 B1: kasus tanpa skor tetap muncul, dengan status yang jelas.


def test_kasus_yang_dinilai_berstatus_dinilai():
    isi = _csv(_sesi(), (_baris(),))

    assert _baca(isi)[0]["Status Penilaian"] == "dinilai"


def test_kasus_yang_tidak_dinilai_tetap_tertulis_dengan_skor_kosong():
    isi = _csv(_sesi(), (_baris(graded=False, det_score=None, llm_score=None),))

    baris = _baca(isi)[0]
    assert baris["Status Penilaian"] == "tidak dinilai"
    assert baris["Skor Deterministik"] == ""
    assert baris["Skor LLM"] == ""
    assert baris["Versi Rubrik"] == "3"


# Usulan teknis: netralkan sel yang dibaca spreadsheet sebagai formula.


@pytest.mark.parametrize("awal", ["=", "+", "-", "@", "\t", "\r"])
def test_sel_diawali_karakter_formula_diberi_tanda_kutip(awal):
    assert neutralize_cell(f"{awal}SUM(A1)") == f"'{awal}SUM(A1)"


@pytest.mark.parametrize(
    "nilai", ["\n=SUM(A1)", " =SUM(A1)", "   +1+1", "\t =1", "\r\n@SUM(1)", "\n"]
)
def test_formula_di_balik_spasi_atau_baris_baru_juga_dinetralkan(nilai):
    assert neutralize_cell(nilai) == "'" + nilai


def test_sel_biasa_tidak_diubah():
    assert neutralize_cell("DeepSeek") == "DeepSeek"
    assert neutralize_cell("") == ""
    assert neutralize_cell(" PDT 001") == " PDT 001"
    assert neutralize_cell("a=b") == "a=b"


def test_nama_produk_dan_kode_kasus_berformula_dinetralkan_di_berkas():
    isi = _csv(
        _sesi(product_name='=HYPERLINK("http://jahat.test")'),
        (_baris(case_code="@SUM(1+1)"),),
    )

    baris = _baca(isi)[0]
    assert baris["Produk"] == '\'=HYPERLINK("http://jahat.test")'
    assert baris["Kasus"] == "'@SUM(1+1)"


def test_versi_model_berformula_juga_dinetralkan():
    isi = _csv(_sesi(product_model_version="+cmd|' /C calc'!A0"), (_baris(),))

    assert _baca(isi)[0]["Versi Model Produk"].startswith("'+")


# Berkas siap dibuka Excel.


def test_berkas_utf8_dengan_bom_supaya_excel_membaca_huruf_non_ascii():
    isi = _csv(_sesi(product_name="Justisio Ä"), (_baris(),))

    assert isi.startswith("﻿".encode())
    assert _baca(isi)[0]["Produk"] == "Justisio Ä"


# PBI-26 SCRUM-355: berkas dua bahasa (AC6), angka mengikuti bahasa (AC5).


def test_kolom_versi_inggris_berurutan_sama_dengan_versi_indonesia():
    assert list(CSV_LABELS[EN].header) == [
        "Case",
        "Case Version",
        "Product",
        "Measurement Type",
        "Grading Status",
        "Deterministic Score",
        "LLM Score",
        "Rubric Version",
        "Product Model Version",
        "Judge Model",
        "Trial",
    ]


def test_setiap_bahasa_punya_label_csv_lengkap():
    """Paritas (AC1, AC2): tiap bahasa yang didukung punya label, termasuk tiap jenis pengukuran."""
    assert set(CSV_LABELS) == set(ReportLanguage)
    for label in CSV_LABELS.values():
        assert len(label.header) == len(CSV_LABELS[ID].header)
        assert set(label.kinds) == set(MeasurementKind)


def test_berkas_inggris_memakai_label_dan_nilai_inggris():
    isi = _csv(
        _sesi(trial=True, rubric_version=""),
        (_baris(), _baris(case_code="PDT-002", graded=False, det_score=None, llm_score=None)),
        EN,
    )

    dinilai, tidak = _baca(isi)
    assert dinilai["Grading Status"] == "graded"
    assert tidak["Grading Status"] == "not graded"
    assert dinilai["Measurement Type"] == "Automatic"
    assert dinilai["Trial"] == "yes"
    assert dinilai["Rubric Version"] == "not recorded"
    assert dinilai["Deterministic Score"] == "0.80"
    assert dinilai["LLM Score"] == "0.75"
    assert tidak["LLM Score"] == ""


def test_berkas_inggris_sesi_resmi_dan_manual():
    isi = _csv(_sesi(trial=False, measurement_kind=MeasurementKind.MANUAL), (_baris(),), EN)

    baris = _baca(isi)[0]
    assert baris["Trial"] == "no"
    assert baris["Measurement Type"] == "Manual"


@pytest.mark.parametrize(
    ("skor", "bahasa", "tertulis"),
    [
        # Edge: pembulatan setengah ke atas sama di kedua bahasa, hanya pemisahnya beda.
        ("0.125", EN, "0.13"),
        ("0.125", ID, "0,13"),
        # Edge: nol tetap ditulis, tidak dikosongkan.
        ("0", EN, "0.00"),
        ("0", ID, "0,00"),
    ],
)
def test_pembulatan_dan_nol_sama_di_kedua_bahasa(skor, bahasa, tertulis):
    isi = _csv(_sesi(), (_baris(det_score=Decimal(skor)),), bahasa)

    assert list(_baca(isi)[0].values())[5] == tertulis


def test_skor_berkoma_dikutip_supaya_kolom_tidak_bergeser():
    """Edge (opsi B): "0,80" berisi pemisah CSV, jadi wajib dikutip; jumlah kolom tetap 11."""
    teks = _csv(_sesi(), (_baris(),)).decode("utf-8-sig").splitlines()[1]

    assert '"0,80","0,75"' in teks
    assert len(next(csv.reader([teks]))) == 11


def test_berkas_inggris_tidak_memakai_kutip_untuk_skor():
    teks = _csv(_sesi(), (_baris(),), EN).decode("utf-8-sig").splitlines()[1]

    assert ",0.80,0.75," in teks


@pytest.mark.parametrize("bahasa", list(ReportLanguage))
def test_formula_tetap_dinetralkan_di_kedua_bahasa(bahasa):
    """OWASP A03: netralisasi sel tidak bergantung pada bahasa berkas."""
    isi = _csv(
        _sesi(product_name="=1+1", judge_model_version="@cmd"), (_baris(case_code="-2+3"),), bahasa
    )

    sel = list(_baca(isi)[0].values())
    assert sel[0] == "'-2+3"
    assert sel[2] == "'=1+1"
    assert sel[9] == "'@cmd"


@pytest.mark.parametrize("bahasa", list(ReportLanguage))
def test_tidak_ada_label_sistem_yang_terbaca_sebagai_formula(bahasa):
    """OWASP A03: label header dan nilai sistem tidak dinetralkan saat ditulis, jadi dijaga di sini."""
    label = CSV_LABELS[bahasa]
    teks = [
        *label.header,
        label.graded,
        label.not_graded,
        label.yes,
        label.no,
        label.not_recorded,
        *label.kinds.values(),
    ]
    assert [t for t in teks if neutralize_cell(t) != t] == []
