"""Bahasa antarmuka dan format tanggal serta angka per bahasa (PBI-26, SCRUM-354).

Modul ini murni: tanpa database dan HTTP. Aturan tiap bahasa disimpan sebagai
data di LOCALE_RULES, jadi bahasa baru cukup satu entri baru tanpa mengubah
format_date atau format_number.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum


class Language(StrEnum):
    """Bahasa yang didukung. Bawaan Inggris (PBI-26 AC1)."""

    EN = "en"
    ID = "id"


@dataclass(frozen=True)
class LocaleRules:
    months: tuple[str, ...]
    thousands_separator: str
    decimal_separator: str
    date_pattern: Callable[[int, str, int], str]


LOCALE_RULES: dict[Language, LocaleRules] = {
    Language.ID: LocaleRules(
        months=(
            "Januari",
            "Februari",
            "Maret",
            "April",
            "Mei",
            "Juni",
            "Juli",
            "Agustus",
            "September",
            "Oktober",
            "November",
            "Desember",
        ),
        thousands_separator=".",
        decimal_separator=",",
        date_pattern=lambda day, month, year: f"{day} {month} {year}",
    ),
    Language.EN: LocaleRules(
        months=(
            "January",
            "February",
            "March",
            "April",
            "May",
            "June",
            "July",
            "August",
            "September",
            "October",
            "November",
            "December",
        ),
        thousands_separator=",",
        decimal_separator=".",
        date_pattern=lambda day, month, year: f"{month} {day}, {year}",
    ),
}


def format_date(value: date, language: Language) -> str:
    """'5 November 2026' (id) atau 'November 5, 2026' (en).

    Yang dipakai hari kalender dari value apa adanya. Pemanggil yang memegang
    datetime berzona waktu mengubahnya ke zona yang diinginkan lebih dulu.
    """
    rules = LOCALE_RULES[language]
    return rules.date_pattern(value.day, rules.months[value.month - 1], value.year)


def format_number(value: int | float | Decimal, language: Language, *, decimals: int = 2) -> str:
    """'1.000,50' (id) atau '1,000.50' (en), dibulatkan half-up ke `decimals` digit.

    float dibaca lewat str() supaya 2.675 menjadi 2,68 seperti yang tertulis,
    bukan 2,67 akibat representasi biner. Nilai negatif yang membulat ke nol
    dicetak '0,00', bukan '-0,00'.
    """
    if decimals < 0:
        raise ValueError("decimals must not be negative")
    number = value if isinstance(value, Decimal) else Decimal(str(value))
    if not number.is_finite():
        raise ValueError("value must be finite")

    rounded = number.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    sign = "-" if rounded < 0 else ""
    whole, _, fraction = f"{abs(rounded):f}".partition(".")

    rules = LOCALE_RULES[language]
    grouped = f"{int(whole):,}".replace(",", rules.thousands_separator)
    return f"{sign}{grouped}{rules.decimal_separator}{fraction}" if fraction else f"{sign}{grouped}"
