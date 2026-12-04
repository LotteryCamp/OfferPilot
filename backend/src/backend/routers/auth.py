"""Registration, login, session, and password routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Request, Response, UploadFile, status
from fastapi.responses import JSONResponse

from backend.avatars import MAX_AVATAR_BYTES
from backend.config import Settings
from backend.errors import ApiError
from backend.routers.deps import (
    AvatarStoreDep,
    ClockDep,
    CurrentUserDep,
    SessionDep,
    SettingsDep,
)
from backend.schemas import (
    LoginRequest,
    PasswordChangeRequest,
    ProfileUpdateRequest,
    RegisterRequest,
)
from backend.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(
    body: RegisterRequest,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> dict:
    auth_session = auth_service.register_account(
        session,
        settings,
        body,
        now=clock.now(),
    )
    _set_session_cookie(response, auth_session, settings)
    return {
        "user": auth_session.user,
        "session": auth_service.session_payload(auth_session),
    }


@router.post("/login")
def login(
    request: Request,
    body: LoginRequest,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> dict:
    auth_session = auth_service.login(
        session,
        settings,
        body,
        now=clock.now(),
        client_ip=request.client.host if request.client else None,
    )
    _set_session_cookie(response, auth_session, settings)
    return {
        "user": auth_session.user,
        "session": auth_service.session_payload(auth_session),
    }


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> Response:
    token = request.cookies.get(auth_service.SESSION_COOKIE_NAME)
    if token:
        auth_service.logout(session, token, now=clock.now())
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_session_cookie(response, settings)
    return response


@router.get("/me")
def get_current_account(current_user: CurrentUserDep) -> dict:
    return {
        "user": auth_service.serialize_current_user(current_user),
        "session": {
            "expires_at": current_user.session_expires_at.isoformat(),
            "remember": current_user.remember,
        },
    }


@router.patch("/me")
def update_current_account(
    body: ProfileUpdateRequest,
    current_user: CurrentUserDep,
    session: SessionDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> JSONResponse:
    user, session_revoked = auth_service.update_profile(
        session,
        current_user,
        body,
        now=clock.now(),
    )
    response = JSONResponse(
        {"user": user, "session_revoked": session_revoked},
    )
    if session_revoked:
        _clear_session_cookie(response, settings)
    return response


@router.get("/avatar")
def get_avatar(current_user: CurrentUserDep, store: AvatarStoreDep) -> Response:
    data = store.read(current_user.user_id) if current_user.avatar_version else None
    if data is None:
        raise ApiError(
            404,
            "avatar_not_found",
            "尚未设置头像",
            next_step="上传头像后重试",
        )
    return Response(
        content=data,
        media_type="image/webp",
        headers={
            "Cache-Control": "private, max-age=31536000, immutable",
            "ETag": f'"{current_user.avatar_version}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.put("/avatar")
def upload_avatar(
    file: Annotated[UploadFile, File()],
    current_user: CurrentUserDep,
    session: SessionDep,
    clock: ClockDep,
    store: AvatarStoreDep,
) -> dict:
    data = file.file.read(MAX_AVATAR_BYTES + 1)
    if len(data) > MAX_AVATAR_BYTES:
        raise ApiError(
            413,
            "avatar_too_large",
            "头像图片不能超过 2 MB",
            next_step="压缩图片后重试",
        )
    if not data:
        raise ApiError(
            422,
            "invalid_avatar_image",
            "图片内容无法识别",
            next_step="更换为有效的图片后重试",
        )
    return {
        "user": auth_service.update_avatar(
            session,
            current_user,
            store,
            data,
            now=clock.now(),
        )
    }


@router.delete("/avatar", status_code=status.HTTP_204_NO_CONTENT)
def delete_avatar(
    current_user: CurrentUserDep,
    session: SessionDep,
    clock: ClockDep,
    store: AvatarStoreDep,
) -> Response:
    auth_service.remove_avatar(
        session,
        current_user,
        store,
        now=clock.now(),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: PasswordChangeRequest,
    current_user: CurrentUserDep,
    session: SessionDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> Response:
    auth_service.change_password(
        session,
        current_user,
        body,
        now=clock.now(),
    )
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_session_cookie(response, settings)
    return response


def _set_session_cookie(
    response: Response,
    auth_session: auth_service.AuthSession,
    settings: Settings,
) -> None:
    response.set_cookie(
        key=auth_service.SESSION_COOKIE_NAME,
        value=auth_session.token,
        max_age=(
            settings.remember_session_ttl_seconds if auth_session.remember else None
        ),
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def _clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=auth_service.SESSION_COOKIE_NAME,
        path="/",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
