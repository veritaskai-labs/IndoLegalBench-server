"""Urutan sumber bahasa keluaran laporan. PBI-26 SCRUM-355 (AC1, AC6).

Fungsi murni, jadi tidak ada yang di-mock. Semua kombinasi tiga sumber diuji supaya
urutan permintaan > laporan > akun > Inggris tidak bisa tertukar diam-diam.
"""

import pytest

from app.modules.reports.models import ReportLanguage
from app.modules.reports.output_language import output_language

EN = ReportLanguage.EN
ID = ReportLanguage.ID


@pytest.mark.parametrize(
    ("requested", "recorded", "account", "hasil"),
    [
        # Positif: yang diminta selalu menang, juga bila berbeda dari laporan dan akun.
        (EN, ID, ID, EN),
        (ID, EN, EN, ID),
        (ID, None, None, ID),
        # Positif: tanpa permintaan, bahasa laporan dipakai sebelum bahasa akun.
        (None, ID, EN, ID),
        (None, EN, ID, EN),
        # Positif: tanpa permintaan dan tanpa laporan, bahasa akun dipakai.
        (None, None, ID, ID),
        # Edge: permintaan sama dengan laporan.
        (ID, ID, None, ID),
    ],
)
def test_urutan_permintaan_lalu_laporan_lalu_akun(requested, recorded, account, hasil):
    assert output_language(requested, recorded=recorded, account=account) is hasil


def test_tanpa_sumber_apa_pun_bawaannya_inggris():
    """Edge (AC1): tidak diminta, tidak tercatat, belum ada bahasa akun → Inggris."""
    assert output_language(None) is EN


def test_bawaan_inggris_juga_bila_sumber_lain_dikosongkan_eksplisit():
    assert output_language(None, recorded=None, account=None) is EN
