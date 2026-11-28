"""Authentication, session cookies, profile consent, and account deletion."""
from dataclasses import dataclass
import re
from typing import Any
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator

from backend import supabase_client as sb
from backend.config import (
    ACCESS_COOKIE,
    REFRESH_COOKIE,
    get_app_base_url,
    is_https_request,
)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
router = APIRouter(prefix="/api/auth", tags=["auth"])


@dataclass(frozen=True)
class AuthenticatedUser:
    id: str
    email: str
    access_token: str
    email_confirmed: bool


def _normalize_email(value: str) -> str:
    cleaned = value.strip().lower()
    if len(cleaned) > 254 or not EMAIL_RE.match(cleaned):
        raise ValueError("Correo electrónico no válido.")
    return cleaned


class CredentialsPayload(BaseModel):
    email: str
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return _normalize_email(v)


class RecoverPayload(BaseModel):
    email: str

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return _normalize_email(v)


class ResetPasswordPayload(BaseModel):
    password: str = Field(min_length=8, max_length=128)


class RefreshPayload(BaseModel):
    refresh_token: str | None = None


class ConsentPayload(BaseModel):
    policy_version: str = Field(min_length=1, max_length=40)


class DeleteAccountPayload(BaseModel):
    password: str = Field(min_length=8, max_length=128)


def _set_auth_cookies(
    response: Response,
    request: Request,
    access_token: str,
    refresh_token: str | None,
    expires_in: int = 3600,
) -> None:
    secure = is_https_request(request)
    response.set_cookie(
        key=ACCESS_COOKIE,
        value=access_token,
        httponly=True,
        secure=secure,
        samesite="lax",
        max_age=max(60, int(expires_in)),
        path="/",
    )
    if refresh_token:
        response.set_cookie(
            key=REFRESH_COOKIE,
            value=refresh_token,
            httponly=True,
            secure=secure,
            samesite="lax",
            max_age=60 * 60 * 24 * 30,
            path="/",
        )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(REFRESH_COOKIE, path="/")


def _extract_token(request: Request, authorization: str | None) -> str:
    if authorization:
        parts = authorization.split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
            return parts[1].strip()
    cookie_token = request.cookies.get(ACCESS_COOKIE, "").strip()
    if cookie_token:
        return cookie_token
    raise HTTPException(status_code=401, detail="Sesión no iniciada.")


async def get_current_user(
    request: Request,
    authorization: str | None = Header(default=None),
) -> AuthenticatedUser:
    token = _extract_token(request, authorization)
    res = await sb.auth_get_user(token)
    if res.status_code != 200:
        raise HTTPException(status_code=401, detail="Sesión inválida o caducada.")
    data = res.json()
    user_id = data.get("id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Sesión inválida.")
    return AuthenticatedUser(
        id=user_id,
        email=data.get("email") or "",
        access_token=token,
        email_confirmed=bool(data.get("email_confirmed_at") or data.get("confirmed_at")),
    )


async def _ensure_profile(user_id: str, access_token: str) -> dict[str, Any]:
    params = {"select": "id,policy_version,policy_accepted_at,created_at", "id": f"eq.{user_id}"}
    rows = await sb.rest_request("GET", "profiles", user_token=access_token, params=params)
    if rows:
        return rows[0]
    created = await sb.rest_request(
        "POST",
        "profiles",
        user_token=access_token,
        json_body={"id": user_id},
        prefer="return=representation,resolution=ignore-duplicates",
    )
    if isinstance(created, list) and created:
        return created[0]
    rows = await sb.rest_request("GET", "profiles", user_token=access_token, params=params)
    return rows[0] if rows else {"id": user_id}


def _public_user_dict(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": user.get("id"),
        "email": user.get("email"),
        "email_confirmed": bool(user.get("email_confirmed_at") or user.get("confirmed_at")),
    }


@router.post("/signup", status_code=201)
async def signup(payload: CredentialsPayload, request: Request, response: Response):
    base = get_app_base_url(request)
    redirect_to = f"{base}/#welcome" if base else None
    res = await sb.auth_signup(payload.email, payload.password, redirect_to=redirect_to)
    if res.status_code >= 400:
        raise HTTPException(
            status_code=400,
            detail="No se pudo completar el registro con esos datos.",
        )
    data = res.json()
    access_token = data.get("access_token")
    refresh_token = data.get("refresh_token")
    user = data.get("user") or data
    if access_token and user.get("id"):
        _set_auth_cookies(
            response,
            request,
            access_token,
            refresh_token,
            int(data.get("expires_in") or 3600),
        )
        profile = await _ensure_profile(user["id"], access_token)
        return {
            "authenticated": True,
            "requires_email_confirmation": False,
            "user": _public_user_dict(user),
            "profile": profile,
        }
    return {
        "authenticated": False,
        "requires_email_confirmation": True,
        "message": "Si el correo es válido y nuevo, recibirás un enlace de confirmación.",
    }


@router.post("/login")
async def login(payload: CredentialsPayload, request: Request, response: Response):
    res = await sb.auth_login_password(payload.email, payload.password)
    if res.status_code != 200:
        raise HTTPException(
            status_code=401,
            detail="Correo o contraseña incorrectos, o cuenta pendiente de confirmación.",
        )
    data = res.json()
    access_token = data.get("access_token")
    refresh_token = data.get("refresh_token")
    user = data.get("user") or {}
    if not access_token or not user.get("id"):
        raise HTTPException(status_code=401, detail="No se pudo iniciar sesión.")
    _set_auth_cookies(
        response,
        request,
        access_token,
        refresh_token,
        int(data.get("expires_in") or 3600),
    )
    profile = await _ensure_profile(user["id"], access_token)
    return {
        "authenticated": True,
        "user": _public_user_dict(user),
        "profile": profile,
    }


@router.post("/refresh")
async def refresh_session(
    request: Request,
    response: Response,
    payload: RefreshPayload | None = None,
):
    token = (payload.refresh_token if payload else None) or request.cookies.get(REFRESH_COOKIE, "").strip()
    if not token:
        raise HTTPException(status_code=401, detail="No hay token de renovación.")
    res = await sb.auth_refresh(token)
    if res.status_code != 200:
        _clear_auth_cookies(response)
        raise HTTPException(status_code=401, detail="No se pudo renovar la sesión.")
    data = res.json()
    access_token = data.get("access_token")
    new_refresh = data.get("refresh_token") or token
    user = data.get("user") or {}
    if not access_token or not user.get("id"):
        _clear_auth_cookies(response)
        raise HTTPException(status_code=401, detail="Sesión caducada.")
    _set_auth_cookies(
        response,
        request,
        access_token,
        new_refresh,
        int(data.get("expires_in") or 3600),
    )
    return {"authenticated": True, "user": _public_user_dict(user)}


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    authorization: str | None = Header(default=None),
):
    try:
        token = _extract_token(request, authorization)
        await sb.auth_logout(token)
    except HTTPException:
        pass
    _clear_auth_cookies(response)
    return {"authenticated": False}


@router.post("/forgot-password")
async def forgot_password(payload: RecoverPayload, request: Request):
    base = get_app_base_url(request)
    redirect_to = f"{base}/#login" if base else None
    await sb.auth_recover(payload.email, redirect_to=redirect_to)
    return {
        "sent": True,
        "message": "Si el correo está registrado, recibirás instrucciones para restablecer la contraseña.",
    }


@router.post("/reset-password")
async def reset_password(
    payload: ResetPasswordPayload,
    user: AuthenticatedUser = Depends(get_current_user),
):
    res = await sb.auth_update_user(user.access_token, {"password": payload.password})
    if res.status_code >= 400:
        raise HTTPException(status_code=400, detail="No se pudo actualizar la contraseña.")
    return {"updated": True}


@router.get("/me")
async def me(user: AuthenticatedUser = Depends(get_current_user)):
    profile = await _ensure_profile(user.id, user.access_token)
    return {
        "authenticated": True,
        "user": {
            "id": user.id,
            "email": user.email,
            "email_confirmed": user.email_confirmed,
        },
        "profile": profile,
    }


@router.put("/consent")
async def accept_consent(
    payload: ConsentPayload,
    user: AuthenticatedUser = Depends(get_current_user),
):
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).isoformat()
    await _ensure_profile(user.id, user.access_token)
    rows = await sb.rest_request(
        "PATCH",
        "profiles",
        user_token=user.access_token,
        params={"id": f"eq.{user.id}"},
        json_body={
            "policy_version": payload.policy_version.strip(),
            "policy_accepted_at": now,
        },
        prefer="return=representation",
    )
    return {"profile": rows[0] if rows else None}


async def _purge_user_bucket_prefix(bucket: str, user_id: str) -> None:
    entries = await sb.storage_list(bucket, user_id)
    paths: list[str] = []
    for item in entries:
        name = item.get("name")
        if not name:
            continue
        if item.get("id") is None:
            sub_prefix = f"{user_id}/{name}"
            for sub in await sb.storage_list(bucket, sub_prefix):
                sub_name = sub.get("name")
                if sub_name:
                    paths.append(f"{sub_prefix}/{sub_name}")
        else:
            paths.append(f"{user_id}/{name}")
    for i in range(0, len(paths), 100):
        await sb.storage_remove(bucket, paths[i : i + 100])


@router.delete("/account")
async def delete_account(
    payload: DeleteAccountPayload,
    response: Response,
    user: AuthenticatedUser = Depends(get_current_user),
):
    if not user.email:
        raise HTTPException(status_code=400, detail="No se pudo verificar el correo de la cuenta.")
    verify = await sb.auth_login_password(user.email, payload.password)
    if verify.status_code != 200:
        raise HTTPException(status_code=403, detail="Contraseña incorrecta. No se ha eliminado la cuenta.")

    for bucket in ("samples", "libraries", "documents"):
        await _purge_user_bucket_prefix(bucket, user.id)

    await sb.auth_admin_delete_user(user.id)
    _clear_auth_cookies(response)
    return {"deleted": True}
