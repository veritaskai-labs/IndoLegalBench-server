"""Endpoint HTTP modul auth.

PBI-1 Login aman dan manajemen akses tim.

Router hanya menerjemahkan HTTP ke pemanggilan service. Tidak ada
logika bisnis dan tidak ada query database di file ini.
"""

from typing import Annotated
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.modules.auth import service
from app.modules.auth.cookies import (
    clear_session_cookie,
    session_id_from_cookie,
    set_session_cookie,
)
from app.modules.auth.login_log import log_login_outcome
from app.modules.auth.oidc import OidcClient, get_oidc_client
from app.modules.auth.schemas import (
    ConfirmationRequiredBody,
    ErrorBody,
    MeResponse,
    UserCreateRequest,
    UserLanguageUpdateRequest,
    UserResponse,
    UserUpdateRoleRequest,
)
from app.modules.auth.service import AuthService
from app.shared.config import get_settings
from app.shared.database import get_db
from app.shared.exceptions import DomainError
from app.shared.security import (
    ABSOLUTE_EXPIRES_HEADER,
    ACTIVITY_HEADER,
    IDLE_DEADLINE_HEADER,
    IDLE_TIMEOUT_HEADER,
    PASSIVE_ACTIVITY,
    CurrentUser,
    Role,
    get_current_user,
    require_roles,
)

router = APIRouter()

auth_router = APIRouter(tags=["auth"])


def _me_body(user: CurrentUser) -> MeResponse:
    return MeResponse(
        id=user.user_id,
        name=user.name,
        email=user.email,
        role=user.role,
        language=user.language,
    )


# Dideklarasikan supaya ikut terbit di openapi.json. Tanpa ini kontrak
# hanya memuat jalur sukses, dan frontend harus menebak bentuk error lalu
# menulis tipenya sendiri.
#
# Dua kode berbeda berbagi status 401 dan memang disengaja: frontend
# membedakan "belum login" dari "sesi habis" lewat `code`, bukan lewat
# status, supaya bisa menampilkan pesan "Sesi Anda telah berakhir".
_SESSION_RESPONSES: dict[int | str, dict] = {
    401: {
        "model": ErrorBody,
        "description": (
            "Tidak ada sesi aktif (`UNAUTHENTICATED`), atau sesi sudah melewati "
            "batas idle (`SESSION_EXPIRED`)."
        ),
    }
}

# Every get_current_user / require_role route honors the request header and
# sets these three response headers. They are declared here, on the session
# reads SCRUM-254 will call.
_ACTIVITY_HEADER = Header(
    alias=ACTIVITY_HEADER,
    description=(
        f"Exact value `{PASSIVE_ACTIVITY}` authenticates without updating "
        "last_activity_at. Any other value, or omitting the header, refreshes "
        "activity. Every route that uses get_current_user or require_role honors "
        "this header and, on success, sets X-Veritask-Idle-Timeout, "
        "X-Veritask-Idle-Deadline, and X-Veritask-Absolute-Expires-At."
    ),
)
_DEADLINE_HEADERS = {
    IDLE_TIMEOUT_HEADER: {
        "description": "Configured idle timeout in seconds (IDLE_TIMEOUT_MINUTES * 60).",
        "schema": {"type": "string"},
    },
    IDLE_DEADLINE_HEADER: {
        "description": (
            "When the idle window ends, after this request's activity decision. "
            "Not taken from the client."
        ),
        "schema": {"type": "string", "format": "date-time"},
    },
    ABSOLUTE_EXPIRES_HEADER: {
        "description": "sessions.expires_at, set at login and not extended by requests.",
        "schema": {"type": "string", "format": "date-time"},
    },
}
_SESSION_READ_RESPONSES: dict[int | str, dict] = {
    **_SESSION_RESPONSES,
    200: {"headers": _DEADLINE_HEADERS},
}


def _done_url_with_error(done_url: str, code: str) -> str:
    """Tempelkan kode error sebagai query param di URL /auth/done."""
    separator = "&" if "?" in done_url else "?"
    return f"{done_url}{separator}{urlencode({'error': code})}"


@auth_router.get("/auth/login", status_code=302, summary="Mulai login OIDC")
def login(
    sub: str | None = None,
    email: str | None = None,
    oidc: OidcClient = Depends(get_oidc_client),
) -> RedirectResponse:
    # TODO: drop `sub` and `email`; fake-only backdoor to pick a seed identity
    result = service.start_login(oidc=oidc, sub=sub, email=email)
    return RedirectResponse(url=result.authorization_url, status_code=302)


@auth_router.get(
    "/auth/callback",
    status_code=302,
    summary="Callback OIDC",
    description=(
        "Selalu membalas 302, termasuk saat gagal. Kegagalan dibelokkan ke "
        "`/auth/done?error=<CODE>` dengan kode seperti `USER_NOT_REGISTERED`, "
        "`USER_DEACTIVATED`, `INVALID_OIDC_STATE`, atau `OIDC_EXCHANGE_FAILED`. "
        "Endpoint ini adalah navigasi halaman penuh dari IdP, jadi sengaja tidak "
        "pernah membalas badan error JSON."
    ),
)
def callback(
    code: str | None = None,
    state: str | None = None,
    db: Session = Depends(get_db),
    oidc: OidcClient = Depends(get_oidc_client),
) -> RedirectResponse:
    settings = get_settings()

    # Endpoint ini adalah navigasi halaman penuh yang datang dari IdP,
    # bukan XHR. Kalau DomainError dibiarkan naik, handler global di
    # main.py membalas JSON dan browser menampilkan JSON mentah itu ke
    # pengguna. Frontend (SCRUM-94) sudah menunggu kodenya sebagai query
    # param di /auth/done supaya bisa menampilkan halaman error yang
    # sesuai, jadi seluruh kegagalan di sini dibelokkan ke sana.
    #
    # Hanya callback yang diperlakukan begini. /me dan endpoint lain
    # tetap membalas JSON, karena frontend memanggilnya lewat fetch dan
    # membaca field code dari body.
    try:
        result = service.complete_login(db, oidc=oidc, code=code, state=state)
    except DomainError as error:
        # Never a 5xx, so this log line is the only place a failed login shows up.
        log_login_outcome(error.code)
        return RedirectResponse(
            url=_done_url_with_error(settings.auth_done_url, error.code),
            status_code=302,
        )

    log_login_outcome(None)
    response = RedirectResponse(url=result.redirect_url, status_code=302)
    set_session_cookie(response, settings, result.session_id)
    return response


@auth_router.post("/auth/logout", status_code=302, summary="Hapus sesi dan logout IdP")
def logout(
    request: Request,
    db: Session = Depends(get_db),
    oidc: OidcClient = Depends(get_oidc_client),
) -> RedirectResponse:
    settings = get_settings()
    url = service.logout(db, oidc=oidc, session_id=session_id_from_cookie(request, settings))
    response = RedirectResponse(url=url, status_code=302)
    clear_session_cookie(response, settings)
    return response


@auth_router.get(
    "/auth/done",
    response_model=MeResponse,
    summary="Landing lokal setelah login",
    responses=_SESSION_READ_RESPONSES,
)
def auth_done(
    user: CurrentUser = Depends(get_current_user),
    _activity: Annotated[str | None, _ACTIVITY_HEADER] = None,
) -> MeResponse:
    """Same payload as /me. Used when there is no frontend on :3000."""
    return _me_body(user)


@auth_router.get(
    "/me",
    response_model=MeResponse,
    summary="Profil pengguna yang sedang login",
    responses=_SESSION_READ_RESPONSES,
)
def me(
    user: CurrentUser = Depends(get_current_user),
    _activity: Annotated[str | None, _ACTIVITY_HEADER] = None,
) -> MeResponse:
    return _me_body(user)


admin_router = APIRouter(
    prefix="/admin/users", tags=["Admin Members"], dependencies=[Depends(require_roles(Role.ADMIN))]
)


def get_auth_service(db: Session = Depends(get_db)) -> AuthService:
    return AuthService(db)


# PBI-24 AC8: ubah peran / nonaktifkan reviewer yang masih punya kasus menunggu
# penilaian dibalas 409 sampai Admin mengirim ulang dengan confirm=true.
_CONFIRM = Query(
    default=False,
    description="true setelah Admin menyetujui dialog konfirmasi dari respons 409",
)
_CONFIRM_RESPONSES: dict[int | str, dict] = {
    409: {
        "model": ConfirmationRequiredBody,
        "description": (
            "Masih ada kasus menunggu penilaian anggota ini (`CONFIRMATION_REQUIRED`). "
            "Kirim ulang dengan confirm=true setelah Admin setuju."
        ),
    }
}


@admin_router.get("", response_model=list[UserResponse])
def get_users(
    is_active: bool | None = Query(default=None), service: AuthService = Depends(get_auth_service)
):
    return service.list_users(is_active=is_active)


@admin_router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(payload: UserCreateRequest, service: AuthService = Depends(get_auth_service)):
    return service.create_member(payload)


@admin_router.patch("/{user_id}", response_model=UserResponse, responses=_CONFIRM_RESPONSES)
def update_user_role(
    user_id: UUID,
    payload: UserUpdateRoleRequest,
    confirm: bool = _CONFIRM,
    current_user: CurrentUser = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
):
    return service.update_member_role(user_id, payload, current_user=current_user, confirm=confirm)


@admin_router.post(
    "/{user_id}/deactivate", response_model=UserResponse, responses=_CONFIRM_RESPONSES
)
def deactivate_user(
    user_id: UUID,
    confirm: bool = _CONFIRM,
    current_user: CurrentUser = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
):
    return service.deactivate_member(
        target_user_id=user_id, current_user=current_user, confirm=confirm
    )


@admin_router.post("/{user_id}/activate", response_model=UserResponse)
def activate_user(user_id: UUID, service: AuthService = Depends(get_auth_service)):
    return service.activate_member(target_user_id=user_id)


@auth_router.patch(
    "/me/language",
    response_model=MeResponse,
    summary="Simpan bahasa antarmuka pengguna yang sedang login",
    responses=_SESSION_RESPONSES,
)
def update_my_language(
    payload: UserLanguageUpdateRequest,
    current_user: CurrentUser = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
) -> MeResponse:
    return MeResponse.model_validate(service.set_language(current_user.user_id, payload.language))


router.include_router(auth_router)
router.include_router(admin_router)
