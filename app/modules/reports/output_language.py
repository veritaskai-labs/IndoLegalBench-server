"""Bahasa satu keluaran laporan: PDF laporan, PDF tren, atau CSV skor. PBI-26 SCRUM-355.

Urutannya satu dan tertulis di sini (disetujui PO, 28 Nov):

1. bahasa yang diminta pemanggil (query `language`),
2. bahasa yang tercatat di laporan (reports.language, hanya untuk PDF laporan),
3. bahasa akun pengguna (users.language, setelah SCRUM-354 merge),
4. Inggris (PBI-26 AC1).

Modul ini murni, tanpa database dan HTTP.
"""

from app.modules.reports.models import ReportLanguage


def output_language(
    requested: ReportLanguage | None,
    *,
    recorded: ReportLanguage | None = None,
    account: ReportLanguage | None = None,
) -> ReportLanguage:
    for pilihan in (requested, recorded, account):
        if pilihan is not None:
            return pilihan
    return ReportLanguage.EN
