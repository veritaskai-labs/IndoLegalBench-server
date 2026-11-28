"""Isi berkas CSV skor satu sesi pengukuran. PBI-16 SCRUM-83 SCRUM-327.

Satu sesi menghasilkan satu berkas: tiap baris satu kasus dengan produk, skor jalur
deterministik dan skor penilai LLM (terpisah, dua desimal), jenis pengukuran, dan catatan
versi kasus, rubrik, serta model (AC5). Jawaban asli dan alasan penilaian tidak pernah
masuk berkas ini. Catatan sesi diulang di setiap baris supaya tetap ikut saat berkasnya
disaring atau diurutkan di spreadsheet. Sesi Uji Coba bertanda di setiap baris (D2).
Kasus yang tidak punya skor (misalnya gagal teknis) tetap tertulis dengan status
"tidak dinilai" dan skor kosong; versi yang tidak diketahui tertulis "tidak tercatat",
supaya sel kosong tidak disalahartikan di laporan luar (review PR #152).

Berkas tersedia dalam bahasa Indonesia dan Inggris (PBI-26 AC6, SCRUM-355). Label header dan
nilai sistem disimpan per bahasa di CSV_LABELS; isi tulisan pengguna (kode kasus, nama
produk, versi) ditulis apa adanya (AC3). Angka versi Indonesia memakai koma desimal (AC5,
keputusan PO 28 Nov): modul csv mengutip sel itu sendiri karena berisi pemisah.

Modul ini murni: hanya menyusun byte CSV dari data yang sudah disaring pemanggil.
Kelayakan sesi, isi per peran, dan penyimpanan berkas ada di score_files.
"""

import csv
import io
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.modules.reports.models import MeasurementKind, ReportLanguage

_CENT = Decimal("0.01")

# Karakter yang membuat spreadsheet membaca sel sebagai formula (CSV injection). Usulan
# teknis menyebut = + - @. Spreadsheet juga mengabaikan spasi dan baris baru di depan,
# jadi formula di baliknya ikut dinetralkan; sel yang diawali tab, CR, atau LF selalu
# dinetralkan (sama dengan audit/export.py untuk tab dan CR).
_AWAL_FORMULA = ("=", "+", "-", "@")
_AWAL_KONTROL = ("\t", "\r", "\n")
_SPASI_DEPAN = " \t\r\n"


@dataclass(frozen=True)
class CsvLabels:
    """Teks sistem satu bahasa. header urutannya sama dengan sel tiap baris."""

    header: tuple[str, ...]
    graded: str
    not_graded: str
    yes: str
    no: str
    not_recorded: str
    kinds: dict[MeasurementKind, str]
    decimal_separator: str


CSV_LABELS: dict[ReportLanguage, CsvLabels] = {
    ReportLanguage.ID: CsvLabels(
        header=(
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
        ),
        graded="dinilai",
        not_graded="tidak dinilai",
        yes="ya",
        no="tidak",
        not_recorded="tidak tercatat",
        kinds={MeasurementKind.AUTOMATIC: "Otomatis", MeasurementKind.MANUAL: "Manual"},
        decimal_separator=",",
    ),
    ReportLanguage.EN: CsvLabels(
        header=(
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
        ),
        graded="graded",
        not_graded="not graded",
        yes="yes",
        no="no",
        not_recorded="not recorded",
        kinds={MeasurementKind.AUTOMATIC: "Automatic", MeasurementKind.MANUAL: "Manual"},
        decimal_separator=".",
    ),
}


@dataclass(frozen=True)
class ScoreCsvSession:
    """Catatan satu sesi yang sama untuk semua barisnya. String kosong = tidak tercatat."""

    product_name: str
    measurement_kind: MeasurementKind
    rubric_version: str
    product_model_version: str
    judge_model_version: str
    trial: bool


@dataclass(frozen=True)
class ScoreCsvRow:
    """Satu kasus sesi. Skor None berarti jalur itu belum punya skor, bukan nol.

    graded False berarti kasus ini tidak punya skor sama sekali (misalnya gagal teknis).
    """

    case_code: str
    case_version: str
    det_score: Decimal | None
    llm_score: Decimal | None
    graded: bool


def neutralize_cell(value: str) -> str:
    """Awali dengan tanda kutip sel yang akan dibaca spreadsheet sebagai formula."""
    berbahaya = value.startswith(_AWAL_KONTROL) or value.lstrip(_SPASI_DEPAN).startswith(
        _AWAL_FORMULA
    )
    return "'" + value if berbahaya else value


def _skor(value: Decimal | None, label: CsvLabels) -> str:
    """Dua desimal, dibulatkan setengah ke atas seperti tampilan skor lainnya."""
    if value is None:
        return ""
    return str(value.quantize(_CENT, rounding=ROUND_HALF_UP)).replace(".", label.decimal_separator)


def _sel(row: ScoreCsvRow, session: ScoreCsvSession, label: CsvLabels) -> list[str]:
    """Satu baris berkas, urutannya sama dengan header, setiap sel sudah dinetralkan.

    Label sistem tidak dinetralkan di sini; tes menjaga tidak ada yang mirip formula.
    """
    nilai = [
        row.case_code,
        row.case_version or label.not_recorded,
        session.product_name,
        label.kinds[MeasurementKind(session.measurement_kind)],
        label.graded if row.graded else label.not_graded,
        _skor(row.det_score, label),
        _skor(row.llm_score, label),
        session.rubric_version or label.not_recorded,
        session.product_model_version or label.not_recorded,
        session.judge_model_version or label.not_recorded,
        label.yes if session.trial else label.no,
    ]
    return [neutralize_cell(sel) for sel in nilai]


def render_score_csv(
    session: ScoreCsvSession, rows: Sequence[ScoreCsvRow], language: ReportLanguage
) -> bytes:
    """Byte berkas CSV: header lalu satu baris per kasus, UTF-8 dengan BOM untuk Excel."""
    buffer = io.StringIO()
    penulis = csv.writer(buffer)
    label = CSV_LABELS[language]
    penulis.writerow(label.header)
    for row in rows:
        penulis.writerow(_sel(row, session, label))
    return buffer.getvalue().encode("utf-8-sig")
