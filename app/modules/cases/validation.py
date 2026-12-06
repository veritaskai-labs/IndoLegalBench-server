"""Modul validasi terpusat untuk kasus hukum.

PBI-3, SCRUM-106. Satu modul dipakai untuk tiga hal:
1. Validator Pydantic saat kasus dibuat atau diubah
2. Kode error HTTP untuk field yang gagal
3. Indikator kelengkapan yang disimpan bersama draft

TODO(Klarifikasi #7): the case_code pattern lives in completeness.py and is
reused here. PHK-001 and phk-001 are both allowed today.
TODO(SCRUM-103): adjust the field shape if the signed Case contract differs.
"""

import re
from collections.abc import Collection, Mapping
from datetime import datetime
from typing import Any, NoReturn
from zoneinfo import ZoneInfo

from app.modules.cases import completeness as completeness_module
from app.modules.cases import legal_ref_messages as pesan_rujukan
from app.shared.exceptions import ValidationError

PLACEHOLDER_CASE_CODE_PATTERN = completeness_module.PLACEHOLDER_CASE_CODE_PATTERN
PASAL_PATTERN = completeness_module.POLA_PASAL
ANGKA_PATTERN = completeness_module.POLA_ANGKA
_POLA_KODE = re.compile(PLACEHOLDER_CASE_CODE_PATTERN)

SPLIT_TAG_REQUIRED = "SPLIT_TAG_REQUIRED"
CASE_CODE_INVALID = "CASE_CODE_INVALID"
FIELD_REQUIRED = "FIELD_REQUIRED"
FIELD_NOT_ALLOWED = "FIELD_NOT_ALLOWED"
CONNECTOR_INVALID = "CONNECTOR_INVALID"
YEAR_IN_FUTURE = "YEAR_IN_FUTURE"
YEAR_TOO_OLD = "YEAR_TOO_OLD"
REGULATION_TYPE_UNKNOWN = "REGULATION_TYPE_UNKNOWN"
REGULATION_TYPE_INACTIVE = "REGULATION_TYPE_INACTIVE"

# Batas bawah tahun rujukan (keputusan Aileen 19 Okt). 1800, bukan 1945, karena
# aturan lama seperti KUHPerdata (1847) masih dirujuk.
MIN_CITATION_YEAR = 1800

# Tahun berjalan dihitung di zona waktu tim (keputusan PO 17 Okt).
WIB = ZoneInfo("Asia/Jakarta")
VALIDATION_ERROR = "VALIDATION_ERROR"
# Pesan umum saat isian tidak bisa dipetakan ke field atau pesan yang lebih jelas.
_PESAN_TIDAK_VALID = "Isian kasus tidak valid"

_TAG_SAH = completeness_module.TAG_SAH
_FIELD_TERLARANG = completeness_module.FIELD_TERLARANG_PER_BENTUK


def validate_payload(data: dict[str, Any], *, tahun_ini: int | None = None) -> None:
    """Reject a payload that breaks the save rules. A clean return may be stored.

    tahun_ini is the current year for the citation year rule. Tests pass it;
    otherwise it comes from current_year_wib().
    """
    _require_case_code(data.get("case_code"))
    _require_identity(data.get("identity"))
    _require_split_tag(data.get("split_tag"))
    tahun = tahun_ini if tahun_ini is not None else current_year_wib()
    _require_legal_refs(data.get("legal_refs"), tahun)


def check_regulation_types(
    legal_refs: list[dict[str, Any]],
    aktif: Mapping[str, bool],
    tersimpan: Collection[str],
) -> None:
    """AC2: every link type is in the list (code -> is_active).

    A deactivated type is accepted only when the version being saved already
    stored it (PO decision 17 Oct), so an old citation can be saved again.
    Runs after validate_payload, so the citations are well formed.
    """
    for indeks, rujukan in enumerate(legal_refs):
        check_citation_types(indeks, rujukan, aktif, tersimpan)


def check_citation_types(
    indeks: int,
    rujukan: dict[str, Any],
    aktif: Mapping[str, bool],
    tersimpan: Collection[str],
) -> None:
    """check_regulation_types for one well-formed citation at position `indeks`."""
    if rujukan["kind"] != "structured":
        return
    for posisi, link in enumerate(rujukan["links"]):
        code = link["regulation_type"]
        field = f"legal_refs[{indeks}].links[{posisi}].regulation_type"
        if code not in aktif:
            raise ValidationError(
                "Jenis peraturan tidak ada di daftar",
                code=REGULATION_TYPE_UNKNOWN,
                field=field,
            )
        if not aktif[code] and code not in tersimpan:
            raise ValidationError(
                "Jenis peraturan ini sudah tidak aktif. Pilih jenis lain.",
                code=REGULATION_TYPE_INACTIVE,
                field=field,
            )


def current_year_wib(now: datetime | None = None) -> int:
    """The current year in Asia/Jakarta. `now` must be timezone-aware when given."""
    saat = now if now is not None else datetime.now(WIB)
    return saat.astimezone(WIB).year


def completeness(data: dict[str, Any]) -> dict[str, Any]:
    """Indikator kelengkapan yang disimpan bersama kasus (SCRUM-107)."""
    return completeness_module.evaluate(data)


def response_from_pydantic(errors: list[dict[str, Any]]) -> dict[str, str]:
    """Map FastAPI's validation errors onto this module's error codes.

    A missing field or a blank string becomes FIELD_REQUIRED. Other
    constraints (length, range, JSON type) become VALIDATION_ERROR and keep
    the Pydantic message instead of "wajib diisi".
    """
    if not errors:
        return {"code": VALIDATION_ERROR, "message": _PESAN_TIDAK_VALID}
    dipetakan = [_map_error(error) for error in errors]
    for kode in (SPLIT_TAG_REQUIRED, CASE_CODE_INVALID):
        for item in dipetakan:
            if item["code"] == kode:
                return item
    return dipetakan[0]


def field_path(loc: Any) -> str:
    """Turn ``('body', 'legal_refs', 0, 'pasal')`` into ``legal_refs[0].pasal``."""
    bagian: list[str] = []
    for item in loc or ():
        if item == "body":
            continue
        if isinstance(item, int):
            if bagian:
                bagian[-1] = f"{bagian[-1]}[{item}]"
            else:
                bagian.append(f"[{item}]")
            continue
        bagian.append(str(item))
    return ".".join(bagian)


def _require_case_code(nilai: Any) -> None:
    """Require a non-blank case_code that matches the temporary pattern."""
    kode = _text(nilai)
    if not kode:
        raise ValidationError("Field case_code wajib diisi", code=FIELD_REQUIRED, field="case_code")
    if _POLA_KODE.fullmatch(kode) is None:
        raise ValidationError(
            "Format case_code belum final. Pola yang dipakai sekarang adalah "
            "placeholder Klarifikasi #7.",
            code=CASE_CODE_INVALID,
            field="case_code",
        )


def _require_identity(nilai: Any) -> None:
    """Require identity.title and identity.question after stripping whitespace."""
    if not isinstance(nilai, dict):
        raise ValidationError("Field identity wajib diisi", code=FIELD_REQUIRED, field="identity")
    for nama in ("title", "question"):
        if not _text(nilai.get(nama)):
            field = f"identity.{nama}"
            raise ValidationError(f"Field {field} wajib diisi", code=FIELD_REQUIRED, field=field)


def _require_split_tag(nilai: Any) -> None:
    """Require split_tag to be dev or test."""
    if nilai not in _TAG_SAH:
        raise ValidationError(
            "Tag dev/test wajib diisi",
            code=SPLIT_TAG_REQUIRED,
            field="split_tag",
        )


def _require_legal_refs(nilai: Any, tahun_ini: int) -> None:
    """Require at least one citation, each complete for its kind and link forms (PBI-21)."""
    if not isinstance(nilai, list) or len(nilai) < 1:
        raise ValidationError(
            completeness_module.PESAN_TANPA_RUJUKAN,
            code=FIELD_REQUIRED,
            field="legal_refs",
        )
    for indeks, rujukan in enumerate(nilai):
        check_citation(indeks, rujukan, tahun_ini)


def check_citation(indeks: int, rujukan: Any, tahun_ini: int) -> None:
    """Save rules for one citation at position `indeks`: required fields, then link rules.

    The first problem is raised with its full path, e.g. legal_refs[1].links[0].pasal.
    """
    kurang = completeness_module.missing_in_ref(rujukan)
    if kurang is not None:
        field = f"legal_refs[{indeks}]{kurang}"
        raise ValidationError(_required_message(field, rujukan), code=FIELD_REQUIRED, field=field)
    _check_ref_rules(f"legal_refs[{indeks}]", rujukan, tahun_ini)


def _check_ref_rules(awalan: str, rujukan: dict[str, Any], tahun_ini: int) -> None:
    """Rules that need a complete citation, link by link in reading order.

    Runs after missing_in_ref, so kind, links, and every form are known to be valid.
    """
    if rujukan["kind"] == "free_text":
        if rujukan.get("links"):
            _not_allowed(f"{awalan}.links", pesan_rujukan.LINKS_ON_FREE_TEXT)
        return
    if _text(rujukan.get("free_text")):
        _not_allowed(f"{awalan}.free_text", pesan_rujukan.FREE_TEXT_ON_STRUCTURED)
    for posisi, link in enumerate(rujukan["links"]):
        _check_link(f"{awalan}.links[{posisi}]", posisi, link, tahun_ini)


def _check_link(awalan: str, posisi: int, link: dict[str, Any], tahun_ini: int) -> None:
    """Unused fields for the form, the connector (AC6), then the year range."""
    bentuk = link["form"]
    for nama in _FIELD_TERLARANG[bentuk]:
        if _text(link.get(nama)):
            _not_allowed(f"{awalan}.{nama}", pesan_rujukan.not_allowed_in_form(nama, bentuk))
    pesan = _connector_problem(posisi, link.get("connector"))
    if pesan is not None:
        raise ValidationError(pesan, code=CONNECTOR_INVALID, field=f"{awalan}.connector")
    # Setelah missing_in_ref dan schema, year pasti int.
    if link["year"] < MIN_CITATION_YEAR:
        raise ValidationError(
            f"Tahun tidak boleh sebelum {MIN_CITATION_YEAR}",
            code=YEAR_TOO_OLD,
            field=f"{awalan}.year",
        )
    if link["year"] > tahun_ini:
        raise ValidationError(
            f"Tahun tidak boleh melewati {tahun_ini}",
            code=YEAR_IN_FUTURE,
            field=f"{awalan}.year",
        )


def _connector_problem(posisi: int, penghubung: Any) -> str | None:
    """AC6: the first link has no connector, every next link uses jo or jis."""
    if posisi == 0 and penghubung != "none":
        return "Peraturan pertama tidak memakai penghubung"
    if posisi > 0 and penghubung == "none":
        return f"Peraturan ke-{posisi + 1} wajib disambung dengan jo. atau jis."
    return None


def _not_allowed(field: str, pesan: str) -> NoReturn:
    raise ValidationError(pesan, code=FIELD_NOT_ALLOWED, field=field)


def _required_message(field: str, rujukan: Any = None) -> str:
    """Kalimat rujukan hukum (SCRUM-162), atau teks umum untuk field lain."""
    return pesan_rujukan.required(field, rujukan) or f"Field {field} wajib diisi"


def _text(nilai: Any) -> str:
    """Return the stripped text, or an empty string for None."""
    if nilai is None:
        return ""
    return str(nilai).strip()


def _map_error(error: dict[str, Any]) -> dict[str, str]:
    """Map one Pydantic error onto FIELD_REQUIRED, a specific code, or VALIDATION_ERROR."""
    field = field_path(error.get("loc", ()))
    tipe = str(error.get("type", ""))
    if field == "split_tag" or field.endswith(".split_tag"):
        return {
            "code": SPLIT_TAG_REQUIRED,
            "message": "Tag dev/test wajib diisi",
            "field": "split_tag",
        }
    if field == "case_code" and "pattern" in tipe:
        return {
            "code": CASE_CODE_INVALID,
            "message": (
                "Format case_code belum final. Pola yang dipakai sekarang adalah "
                "placeholder Klarifikasi #7."
            ),
            "field": "case_code",
        }
    if not field:
        return {"code": VALIDATION_ERROR, "message": _PESAN_TIDAK_VALID}
    if _missing_or_blank(error):
        return {
            "code": FIELD_REQUIRED,
            "message": _required_message(field),
            "field": field,
        }
    return {
        "code": VALIDATION_ERROR,
        "message": _pydantic_message(error),
        "field": field,
    }


def _missing_or_blank(error: dict[str, Any]) -> bool:
    """True when the field was omitted, sent as null, or blank after strip.

    A null year on an old Sprint 1 citation must read as "wajib diisi"
    (PBI-21, PO decision 17 Oct), not as a type error.
    """
    if str(error.get("type", "")) == "missing":
        return True
    if "input" in error and error["input"] is None:
        return True
    nilai = error.get("input")
    return isinstance(nilai, str) and not nilai.strip()


def _pydantic_message(error: dict[str, Any]) -> str:
    """Use Pydantic's message, or a generic one when that message is empty."""
    pesan = error.get("msg")
    if isinstance(pesan, str) and pesan.strip():
        return pesan
    return _PESAN_TIDAK_VALID
