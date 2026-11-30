"""Garis tren hanya digambar ke bulan yang bisa dibandingkan. PBI-17 SCRUM-84 SCRUM-331.

AC5, AC11, AC13. Test: break rubrik, penilai, atau suite tetap garis putus-putus, kecuali tidak
ada kasus yang sama. Dev dan All: break itu berarti garis tidak digambar dan alasannya masuk
warnings. Murni, tanpa database.
"""

import uuid
from dataclasses import replace
from decimal import Decimal

import pytest

from app.modules.cases.models import SplitTag
from app.modules.reports.comparison_rules import (
    JUDGE_MODEL,
    MODEL_VERSION_DIFFERS,
    NO_SHARED_CASES,
    RUBRIC_VERSION,
    SUITE_VERSION,
)
from app.modules.reports.models import ScoreScope
from tests.modules.reports.test_report_generation import _nilai, _ref
from tests.modules.reports.test_trend import RUBRIK_BARU, _kasus_versi, _sesi, _tren

# Kode peringatan adalah bagian dari kontrak API, jadi ditulis apa adanya di sini.
RUBRIC_VERSION_BREAK = "RUBRIC_VERSION_BREAK"
JUDGE_MODEL_BREAK = "JUDGE_MODEL_BREAK"
SUITE_VERSION_BREAK = "SUITE_VERSION_BREAK"

RUBRIK_LAIN = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
SUITE_LAIN = uuid.UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")

SPLIT_UNTUK_SCOPE = {
    ScoreScope.TEST: SplitTag.TEST,
    ScoreScope.DEV: SplitTag.DEV,
    ScoreScope.DEV_TEST: SplitTag.DEV,
}
SCOPE_DEV = [ScoreScope.DEV, ScoreScope.DEV_TEST]


def _kasus(nomor: int, scope: ScoreScope, det="0.80", llm="0.60"):
    return _nilai(nomor, det, llm, SPLIT_UNTUK_SCOPE[scope])


def _beda_suite(rekaman):
    return replace(rekaman, facts=replace(rekaman.facts, suite_ids=frozenset({SUITE_LAIN})))


def _dua_bulan(kondisi: str, scope: ScoreScope):
    """Oktober dan November untuk satu kondisi; hanya kondisi itu yang berbeda."""
    split = SPLIT_UNTUK_SCOPE[scope]
    if kondisi == "empty":
        return (
            _sesi(10, kasus=[_kasus(1, scope)], snapshot_tambahan=(_ref(2, split=split),)),
            _sesi(11, kasus=[_kasus(2, scope)], snapshot_tambahan=(_ref(1, split=split),)),
        )
    oktober = _sesi(10, kasus=[_kasus(1, scope)])
    november_ubah = {"rubric": {"rubrik": RUBRIK_BARU}, "judge": {"judge_versi": "judge-2"}}
    november = _sesi(11, kasus=[_kasus(1, scope, "0.40", "0.20")], **november_ubah.get(kondisi, {}))
    return (oktober, _beda_suite(november) if kondisi == "suite" else november)


KODE_PUTUS = {"rubric": RUBRIC_VERSION, "judge": JUDGE_MODEL, "suite": SUITE_VERSION}
PERINGATAN_DEV = {
    "rubric": RUBRIC_VERSION_BREAK,
    "judge": JUDGE_MODEL_BREAK,
    "suite": SUITE_VERSION_BREAK,
}


class TestTestScopeKeepsTheDashedLine:
    @pytest.mark.parametrize("kondisi", ["rubric", "judge", "suite"])
    def test_a_version_break_is_connected_and_does_not_warn(self, kondisi):
        # Arrange
        oktober, november = _dua_bulan(kondisi, ScoreScope.TEST)

        # Act
        tren = _tren(oktober, november, scope=ScoreScope.TEST)

        # Assert
        assert tren.points[1].breaks == (KODE_PUTUS[kondisi],)
        assert [p.connected for p in tren.points] == [False, True]
        assert tren.warnings == ()

    def test_a_new_case_version_in_test_is_still_connected_and_dashed(self):
        # Arrange
        lama = _sesi(10, kasus=[_kasus_versi(1, versi=1)])
        baru = _sesi(11, kasus=[_kasus_versi(1, versi=2)])

        # Act
        tren = _tren(lama, baru)

        # Assert
        assert tren.points[1].breaks == (SUITE_VERSION,)
        assert [p.connected for p in tren.points] == [False, True]
        assert tren.warnings == ()


class TestDevScopesDoNotDrawTheLineAcrossABreak:
    @pytest.mark.parametrize("scope", SCOPE_DEV)
    @pytest.mark.parametrize("kondisi", ["rubric", "judge", "suite"])
    def test_a_blocking_break_is_not_connected_and_warns_with_its_reason(self, scope, kondisi):
        # Arrange
        oktober, november = _dua_bulan(kondisi, scope)

        # Act
        tren = _tren(oktober, november, scope=scope)

        # Assert
        assert tren.points[1].breaks == (KODE_PUTUS[kondisi],)
        assert [p.connected for p in tren.points] == [False, False]
        assert tren.warnings == (PERINGATAN_DEV[kondisi],)

    @pytest.mark.parametrize("scope", SCOPE_DEV)
    def test_both_points_keep_their_own_value_and_case_count(self, scope):
        # Arrange
        oktober, november = _dua_bulan("rubric", scope)

        # Act
        tren = _tren(oktober, november, scope=scope)

        # Assert
        assert [p.value for p in tren.points] == [Decimal("0.70"), Decimal("0.30")]
        assert [p.case_count for p in tren.points] == [1, 1]

    @pytest.mark.parametrize("scope", SCOPE_DEV)
    def test_a_new_case_version_in_dev_is_not_connected(self, scope):
        # Arrange
        lama = _sesi(10, kasus=[_kasus_versi(1, versi=1, split=SplitTag.DEV)])
        baru = _sesi(11, kasus=[_kasus_versi(1, versi=2, split=SplitTag.DEV)])

        # Act
        tren = _tren(lama, baru, scope=scope)

        # Assert
        assert [p.connected for p in tren.points] == [False, False]
        assert tren.warnings == (SUITE_VERSION_BREAK,)

    @pytest.mark.parametrize("scope", SCOPE_DEV)
    def test_every_reason_of_the_pair_is_listed_in_break_order(self, scope):
        # Arrange
        oktober = _sesi(10, kasus=[_kasus(1, scope)])
        november = _sesi(11, kasus=[_kasus(1, scope)], rubrik=RUBRIK_BARU, judge_versi="judge-2")

        # Act
        tren = _tren(oktober, november, scope=scope)

        # Assert
        assert tren.warnings == (RUBRIC_VERSION_BREAK, JUDGE_MODEL_BREAK)

    @pytest.mark.parametrize("scope", SCOPE_DEV)
    def test_a_different_product_model_alone_stays_connected(self, scope):
        # Arrange
        oktober = _sesi(10, kasus=[_kasus(1, scope)], model="model-1")
        november = _sesi(11, kasus=[_kasus(1, scope)], model="model-2")

        # Act
        tren = _tren(oktober, november, scope=scope)

        # Assert
        assert tren.points[1].breaks == (MODEL_VERSION_DIFFERS,)
        assert [p.connected for p in tren.points] == [False, True]
        assert tren.warnings == ()

    @pytest.mark.parametrize("scope", SCOPE_DEV)
    def test_one_bad_pair_does_not_hide_the_comparable_pairs_after_it(self, scope):
        # Arrange: rubrik baru di Oktober; Oktober ke November sebanding.
        september = _sesi(9, kasus=[_kasus(1, scope)])
        oktober = _sesi(10, kasus=[_kasus(1, scope)], rubrik=RUBRIK_BARU)
        november = _sesi(11, kasus=[_kasus(1, scope)], rubrik=RUBRIK_BARU)

        # Act
        tren = _tren(september, oktober, november, scope=scope)

        # Assert
        assert [p.connected for p in tren.points] == [False, False, True]
        assert tren.warnings == (RUBRIC_VERSION_BREAK,)

    @pytest.mark.parametrize("scope", SCOPE_DEV)
    def test_the_same_reason_is_warned_once(self, scope):
        # Arrange
        september = _sesi(9, kasus=[_kasus(1, scope)])
        oktober = _sesi(10, kasus=[_kasus(1, scope)], rubrik=RUBRIK_BARU)
        november = _sesi(11, kasus=[_kasus(1, scope)], rubrik=RUBRIK_LAIN)

        # Act
        tren = _tren(september, oktober, november, scope=scope)

        # Assert
        assert tren.warnings == (RUBRIC_VERSION_BREAK,)


class TestNoSharedCasesAcrossScopes:
    @pytest.mark.parametrize("scope", list(ScoreScope))
    def test_no_shared_case_is_not_connected_and_warns(self, scope):
        # Arrange
        oktober, november = _dua_bulan("empty", scope)

        # Act
        tren = _tren(oktober, november, scope=scope)

        # Assert
        assert [p.connected for p in tren.points] == [False, False]
        assert tren.warnings == (NO_SHARED_CASES,)

    @pytest.mark.parametrize("scope", list(ScoreScope))
    def test_a_break_without_a_shared_case_warns_and_is_not_connected(self, scope):
        # Arrange: suite lain dan tidak ada kasus yang sama (TC_41).
        oktober = _sesi(10, kasus=[_kasus(1, scope)])
        november = _beda_suite(_sesi(11, kasus=[_kasus(2, scope)]))

        # Act
        tren = _tren(oktober, november, scope=scope)

        # Assert
        assert tren.points[1].breaks == (SUITE_VERSION,)
        assert [p.connected for p in tren.points] == [False, False]
        assert NO_SHARED_CASES in tren.warnings

    @pytest.mark.parametrize("scope", list(ScoreScope))
    def test_a_break_without_a_shared_case_keeps_the_value_of_each_point(self, scope):
        # Arrange
        oktober = _sesi(10, kasus=[_kasus(1, scope, "0.80", "0.60")])
        november = _beda_suite(_sesi(11, kasus=[_kasus(2, scope, "0.20", "0.14")]))

        # Act
        tren = _tren(oktober, november, scope=scope)

        # Assert
        assert [p.value for p in tren.points] == [Decimal("0.70"), Decimal("0.17")]

    def test_a_month_without_dev_scores_after_a_rubric_change_names_both_reasons(self):
        # Arrange: kasus dev ada di snapshot Desember, tetapi belum dinilai (TC_34).
        november = _sesi(11, kasus=[_nilai(1, "1.00", "1.00", SplitTag.DEV)])
        desember = _sesi(
            12, kasus=[], rubrik=RUBRIK_BARU, snapshot_tambahan=(_ref(1, split=SplitTag.DEV),)
        )

        # Act
        tren = _tren(november, desember, scope=ScoreScope.DEV)

        # Assert
        assert tren.points[1].value is None
        assert tren.points[1].case_count == 0
        assert tren.warnings == (RUBRIC_VERSION_BREAK, NO_SHARED_CASES)


class TestComparableMonthsAreUnchanged:
    @pytest.mark.parametrize("scope", list(ScoreScope))
    def test_comparable_months_are_connected_without_warning(self, scope):
        # Arrange
        september = _sesi(9, kasus=[_kasus(1, scope)])
        oktober = _sesi(10, kasus=[_kasus(1, scope)])
        november = _sesi(11, kasus=[_kasus(1, scope)])

        # Act
        tren = _tren(september, oktober, november, scope=scope)

        # Assert
        assert [p.connected for p in tren.points] == [False, True, True]
        assert all(p.breaks == () for p in tren.points)
        assert tren.warnings == ()

    @pytest.mark.parametrize("scope", list(ScoreScope))
    def test_a_partial_overlap_across_a_break_is_connected_in_test_only(self, scope):
        # Arrange: kasus 1 dan 2 di Oktober, kasus 2 dan 3 di November; rubrik berubah.
        oktober = _sesi(10, kasus=[_kasus(1, scope), _kasus(2, scope)])
        november = _sesi(11, kasus=[_kasus(2, scope), _kasus(3, scope)], rubrik=RUBRIK_BARU)

        # Act
        tren = _tren(oktober, november, scope=scope)

        # Assert
        assert tren.points[1].connected is (scope is ScoreScope.TEST)

    @pytest.mark.parametrize("scope", list(ScoreScope))
    def test_a_single_session_has_no_line_and_no_warning(self, scope):
        # Act
        tren = _tren(_sesi(10, kasus=[_kasus(1, scope)]), scope=scope)

        # Assert
        assert [p.connected for p in tren.points] == [False]
        assert tren.warnings == ()
