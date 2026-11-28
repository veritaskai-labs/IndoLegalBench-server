"""Peran pengguna dan penjaga akses berbasis peran (RBAC).

Sengaja ditaruh di shared, bukan di modul auth, karena seluruh modul
perlu memakainya untuk membatasi endpoint.

Sesi platform: cookie `veritask_session` → baris `sessions` → `users.role`.
Idle timeout dan sliding `last_activity_at` ada di auth.service.resolve_session.
"""

import uuid
from datetime import UTC, timedelta
from enum import StrEnum

from fastapi import Depends, Request, Response
from sqlalchemy.orm import Session

from app.shared import request_context
from app.shared.config import get_settings
from app.shared.database import get_db
from app.shared.exceptions import ForbiddenError, UnauthenticatedError
from app.shared.locale import Language


class Role(StrEnum):
    """Satu akun satu peran (D10). Author dan Reviewer digabung jadi Kontributor (PBI-24)."""

    ADMIN = "admin"
    VIEWER = "viewer"
    # SCRUM-183: tim pengembang model AI Veritask. Hanya isi kasus dev yang boleh
    # terlihat; isi kasus test disamarkan di server.
    DEVELOPER_AI = "developer_ai"
    # PBI-24 (SCRUM-195): menulis kasus sekaligus mereview kasus orang lain,
    # tetapi tidak pernah kasusnya sendiri.
    CONTRIBUTOR = "contributor"


# PBI-24 AC2: tabel izin. Wewenang menulis (Author lama) dan mereview (Reviewer
# lama) sama-sama dipegang Kontributor. Penulis dan reviewer satu kasus dibedakan
# lewat relasi (cases.created_by, review_assignments.reviewer_id), bukan peran.
# Isinya sengaja sama: kedua wewenang tetap dinamai terpisah supaya setiap
# endpoint menyebut wewenang yang ia butuhkan, dan matriks peran berikutnya
# cukup mengubah salah satu set tanpa menyisir router.
WRITER_ROLES = frozenset({Role.CONTRIBUTOR})
REVIEWER_ROLES = frozenset({Role.CONTRIBUTOR})


class CurrentUser:
    """Pengguna yang sedang login, dari sesi platform (bukan klaim IdP)."""

    def __init__(
        self,
        user_id: uuid.UUID,
        name: str,
        email: str,
        role: Role,
        language: Language = Language.EN,
    ) -> None:
        self.user_id = user_id
        self.name = name
        self.email = email
        self.role = role
        self.language = language


# Header names are case-insensitive. PASSIVE_ACTIVITY is exact and case-sensitive.
ACTIVITY_HEADER = "X-Veritask-Activity"
PASSIVE_ACTIVITY = "passive"
IDLE_TIMEOUT_HEADER = "X-Veritask-Idle-Timeout"
IDLE_DEADLINE_HEADER = "X-Veritask-Idle-Deadline"
ABSOLUTE_EXPIRES_HEADER = "X-Veritask-Absolute-Expires-At"


def get_current_user(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> CurrentUser:
    """Ambil pengguna dari cookie sesi. Tanpa sesi → 401 UNAUTHENTICATED.

    Idle melebihi batas → hapus sesi, 401 SESSION_EXPIRED, cookie dihapus
    di domain_error_handler. Request yang lolos me-refresh max-age cookie.
    `X-Veritask-Activity: passive` tidak memperbarui last_activity_at.
    Nilai lain, atau header yang tidak ada, tetap memperbaruinya.
    Request yang lolos mengirim batas idle, deadline idle, dan expires_at.
    """
    # Imported here, not at the top: auth.models imports Role from this module,
    # so a top-level import of auth.service is circular.
    from app.modules.auth import repository as auth_repository
    from app.modules.auth import service as auth_service
    from app.modules.auth.cookies import session_id_from_cookie, set_session_cookie

    settings = get_settings()
    session_id = session_id_from_cookie(request, settings)
    if session_id is None:
        raise UnauthenticatedError("Authentication required.")
    passive = request.headers.get(ACTIVITY_HEADER.lower()) == PASSIVE_ACTIVITY
    user = auth_service.resolve_session(db, session_id, refresh_activity=not passive)
    set_session_cookie(response, settings, session_id)
    _set_session_deadlines(response, settings, auth_repository.get_session(db, session_id))
    current = CurrentUser(
        user_id=user.id,
        name=user.name,
        email=user.email,
        role=Role(user.role),
        language=Language(user.language),
    )
    _ikat_aktor(request, db, current)
    return current


def _set_session_deadlines(response: Response, settings, session_row) -> None:
    """Publish the clocks the server already stores. Does not read a client deadline."""
    last_activity = session_row.last_activity_at
    expires_at = session_row.expires_at
    if last_activity.tzinfo is None:
        last_activity = last_activity.replace(tzinfo=UTC)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    idle = timedelta(minutes=settings.idle_timeout_minutes)
    response.headers[IDLE_TIMEOUT_HEADER] = str(settings.idle_timeout_minutes * 60)
    response.headers[IDLE_DEADLINE_HEADER] = (last_activity + idle).isoformat()
    response.headers[ABSOLUTE_EXPIRES_HEADER] = expires_at.isoformat()


def require_roles(*allowed: Role):
    """Pembatas akses per peran, dipakai sebagai dependency di router.

    Tanpa sesi → 401 UNAUTHENTICATED. Peran salah → 403 FORBIDDEN.

    Contoh pemakaian:

        @router.post("/", dependencies=[Depends(require_role(Role.ADMIN))])
        def admin_only(...):
            ...
    """

    def guard(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in allowed:
            raise ForbiddenError("Peran Anda tidak berwenang atas aksi ini")
        return user

    return guard


def _ikat_aktor(request: Request, db: Session, user: CurrentUser) -> None:
    """PBI-18: pencatat audit membaca pelaku dari session database ini."""
    request_context.bind(
        db,
        user_id=user.user_id,
        role=user.role,
        request_id=getattr(request.state, "request_id", None),
    )


require_role = require_roles
