"""GET /reports/sessions/{session_id}/csv. PBI-16 SCRUM-83 SCRUM-327, PBI-26 SCRUM-355.

Sumber data sesi diganti tiruan; penyimpanan memakai adapter SQL sungguhan di SQLite,
jadi tes ini juga membuktikan berkas yang diserahkan tersimpan (AC7) dan bahasanya
tercatat di nama berkas (SCRUM-355 J2). Jumlah statement SQL dihitung dengan listener
before_cursor_execute pada koneksi tes.
"""

import uuid
from contextlib import contextmanager

import pytest
from sqlalchemy import event

from app.main import app
from app.modules.reports.dependencies import get_score_source
from app.modules.reports.models import SessionScoreFile
from app.modules.runs.models import SessionStatus
from app.shared.security import Role
from tests.modules.reports.test_report_generation import _nilai, _rekaman
from tests.modules.reports.test_score_files import SumberTiruan, _data

URL = "/reports/sessions/{}/csv"


@pytest.fixture
def pasang_sumber():
    def pasang(*data):
        app.dependency_overrides[get_score_source] = lambda: SumberTiruan(*data)

    yield pasang
    app.dependency_overrides.pop(get_score_source, None)


@pytest.fixture
def layak(pasang_sumber):
    data = _data()
    pasang_sumber(data)
    return data


@pytest.fixture
def dibatalkan(pasang_sumber):
    data = _data(_rekaman("Produk B", [_nilai(1, "0.5", "0.5")], status=SessionStatus.CANCELLED))
    pasang_sumber(data)
    return data


def _url(data) -> str:
    return URL.format(data.record.facts.session_id)


class TestDownload:
    def test_sesi_layak_diunduh_sebagai_berkas_csv(self, as_role, layak):
        # Act: berkas Indonesia diminta eksplisit; bawaannya Inggris sejak SCRUM-355 (AC1).
        respons = as_role(Role.VIEWER).get(_url(layak), params={"language": "id"})

        # Assert
        sesi_id = layak.record.facts.session_id
        assert respons.status_code == 200
        assert respons.headers["content-type"] == "text/csv; charset=utf-8"
        assert respons.headers["content-disposition"] == (
            f'attachment; filename="skor-{sesi_id}-id.csv"'
        )
        teks = respons.content.decode("utf-8-sig")
        assert teks.splitlines()[0].startswith("Kasus,Versi Kasus,Produk")
        assert '"0,80"' in teks

    @pytest.mark.parametrize("role", list(Role))
    def test_semua_peran_yang_login_boleh_mengunduh(self, as_role, layak, role):
        # Act
        respons = as_role(role).get(_url(layak))

        # Assert
        assert respons.status_code == 200

    def test_berkas_yang_diunduh_tersimpan_sekali(self, as_role, layak, db_session):
        # Arrange
        client = as_role(Role.ADMIN)

        # Act
        pertama = client.get(_url(layak))
        kedua = client.get(_url(layak))

        # Assert
        assert pertama.content == kedua.content
        tersimpan = db_session.query(SessionScoreFile).one()
        assert tersimpan.session_id == layak.record.facts.session_id
        assert tersimpan.content == pertama.content


class TestRejection:
    def test_sesi_tidak_layak_ditolak_409_dengan_alasannya(self, as_role, dibatalkan, db_session):
        # Act
        respons = as_role(Role.ADMIN).get(_url(dibatalkan))

        # Assert
        assert respons.status_code == 409
        isi = respons.json()
        assert isi["code"] == "SESSION_CANCELLED"
        # Handler DomainError meratakan details ke badan respons, di samping code dan message.
        assert [alasan["code"] for alasan in isi["reasons"]] == ["SESSION_CANCELLED"]
        assert isi["reasons"][0]["message"]
        assert isi["message"]
        assert db_session.query(SessionScoreFile).count() == 0

    def test_sesi_yang_tidak_ada_404(self, as_role, pasang_sumber):
        # Arrange
        pasang_sumber()

        # Act
        respons = as_role(Role.ADMIN).get(URL.format(uuid.uuid4()))

        # Assert
        assert respons.status_code == 404

    def test_tanpa_sesi_login_401(self, client, layak):
        # Act
        respons = client.get(_url(layak))

        # Assert
        assert respons.status_code == 401


@contextmanager
def _hitung_statement(db_session):
    """Catat setiap statement SQL yang dikirim lewat koneksi sesi tes."""
    catatan: list[str] = []
    koneksi = db_session.connection()

    def catat(_conn, _cursor, statement, *_args):
        catatan.append(" ".join(statement.split()).lower())

    event.listen(koneksi, "before_cursor_execute", catat)
    try:
        yield catatan
    finally:
        event.remove(koneksi, "before_cursor_execute", catat)


class TestLanguage:
    """PBI-26 SCRUM-355: CSV dalam bahasa yang diminta, bawaan Inggris (AC1, AC6)."""

    @pytest.mark.parametrize(
        ("params", "bahasa", "awal_header", "skor"),
        [
            ({"language": "id"}, "id", "Kasus,Versi Kasus,Produk", '"0,80"'),
            ({"language": "en"}, "en", "Case,Case Version,Product", "0.80"),
            # Edge (AC1, PO poin 5): tanpa parameter berkasnya Inggris.
            ({}, "en", "Case,Case Version,Product", "0.80"),
        ],
        ids=["id", "en", "bawaan"],
    )
    def test_bahasa_berkas_mengikuti_parameter(
        self, as_role, layak, params, bahasa, awal_header, skor
    ):
        respons = as_role(Role.VIEWER).get(_url(layak), params=params)

        sesi_id = layak.record.facts.session_id
        assert respons.status_code == 200
        assert respons.headers["content-disposition"] == (
            f'attachment; filename="skor-{sesi_id}-{bahasa}.csv"'
        )
        teks = respons.content.decode("utf-8-sig")
        assert teks.splitlines()[0].startswith(awal_header)
        assert skor in teks.splitlines()[1]

    def test_bahasa_yang_tidak_didukung_ditolak_422(self, as_role, layak, db_session):
        respons = as_role(Role.ADMIN).get(_url(layak), params={"language": "fr"})

        assert respons.status_code == 422
        assert db_session.query(SessionScoreFile).count() == 0

    def test_berkas_indonesia_dan_inggris_tersimpan_sebagai_dua_baris(
        self, as_role, layak, db_session
    ):
        client = as_role(Role.ADMIN)

        client.get(_url(layak), params={"language": "id"})
        client.get(_url(layak), params={"language": "en"})
        client.get(_url(layak), params={"language": "id"})

        sesi_id = layak.record.facts.session_id
        nama = sorted(b.file_name for b in db_session.query(SessionScoreFile).all())
        assert nama == [f"skor-{sesi_id}-en.csv", f"skor-{sesi_id}-id.csv"]

    def test_unduhan_ulang_bahasa_yang_sama_tidak_menulis_lagi(self, as_role, layak, db_session):
        """Performa: permintaan ulang hanya membaca berkas tersimpan, tanpa INSERT baru."""
        client = as_role(Role.ADMIN)
        client.get(_url(layak), params={"language": "en"})

        with _hitung_statement(db_session) as ulang:
            client.get(_url(layak), params={"language": "en"})
        with _hitung_statement(db_session) as bahasa_lain:
            client.get(_url(layak), params={"language": "id"})

        def simpan(catatan):
            return [s for s in catatan if s.startswith("insert into session_score_files")]

        assert simpan(ulang) == []
        assert len(simpan(bahasa_lain)) == 1
        # Selain INSERT berkas, bahasa tidak menambah statement lain (dicatat di bukti PR).
        assert len(bahasa_lain) - len(ulang) == 1
