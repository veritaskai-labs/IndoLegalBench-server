"""Kapan garis tren digambar ke sebuah bulan. PBI-17 SCRUM-84 SCRUM-331.

AC5, AC11, AC13. Murni, tanpa database dan tanpa HTTP. Pada skor test, perubahan rubrik,
penilai, atau suite hanya membuat garis putus-putus (AC5). Pada skor dev dan All, syarat
perbandingan sama seperti PBI-15 (AC13): bulan yang tidak memenuhinya tidak disambung dan
alasannya masuk peringatan. Bulan tanpa kasus yang sama tidak pernah disambung (AC11).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.modules.reports.comparison_rules import (
    JUDGE_MODEL,
    NO_SHARED_CASES,
    RUBRIC_VERSION,
    SUITE_VERSION,
    SessionFacts,
)
from app.modules.reports.models import ScoreScope

RUBRIC_VERSION_BREAK = "RUBRIC_VERSION_BREAK"
JUDGE_MODEL_BREAK = "JUDGE_MODEL_BREAK"
SUITE_VERSION_BREAK = "SUITE_VERSION_BREAK"

# Alasan putus yang membuat garis tidak digambar, dengan kode peringatannya (AC13). Jenis
# kasus yang memuat skor dev memakainya; Test tidak punya, jadi hanya putus-putus (AC5).
# Versi model produk tidak ada di sini karena bukan syarat AC13.
_DEV_BLOCKING_BREAKS = {
    RUBRIC_VERSION: RUBRIC_VERSION_BREAK,
    JUDGE_MODEL: JUDGE_MODEL_BREAK,
    SUITE_VERSION: SUITE_VERSION_BREAK,
}
_BLOCKING_BREAKS: dict[ScoreScope, Mapping[str, str]] = {
    ScoreScope.TEST: {},
    ScoreScope.DEV: _DEV_BLOCKING_BREAKS,
    ScoreScope.DEV_TEST: _DEV_BLOCKING_BREAKS,
}


@dataclass(frozen=True)
class LineConnection:
    """Apakah garis dari titik sebelumnya digambar ke satu titik, dan peringatan alasannya."""

    connected: bool
    warnings: tuple[str, ...]


_FIRST_POINT = LineConnection(connected=False, warnings=())


def line_connections(
    facts: Sequence[SessionFacts], breaks: Sequence[tuple[str, ...]], scope: ScoreScope
) -> list[LineConnection]:
    """Satu keputusan per titik; titik pertama tidak punya garis masuk."""
    return [
        _FIRST_POINT if i == 0 else _connection(facts[i - 1], facts[i], breaks[i], scope)
        for i in range(len(facts))
    ]


def _connection(
    before: SessionFacts, after: SessionFacts, cuts: tuple[str, ...], scope: ScoreScope
) -> LineConnection:
    blocking = _BLOCKING_BREAKS[scope]
    reasons = tuple(blocking[cut] for cut in cuts if cut in blocking)
    shares_a_case = _shares_a_case(before, after)
    warnings = reasons if shares_a_case else reasons + (NO_SHARED_CASES,)
    return LineConnection(connected=shares_a_case and not reasons, warnings=warnings)


def _shares_a_case(before: SessionFacts, after: SessionFacts) -> bool:
    """Kasus yang sama dikenali dari case_id saja.

    Versi kasus yang berubah sudah menjadi alasan putus (AC5), jadi tidak boleh membuat
    irisannya kosong; kalau tidak, garis putus-putus Test akan hilang.
    """
    ids_before = {case.case_id for case in before.scored_cases}
    return any(case.case_id in ids_before for case in after.scored_cases)
