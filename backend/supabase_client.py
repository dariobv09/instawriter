"""Async HTTP client for Supabase Auth, PostgREST, and private Storage."""
from typing import Any
from urllib.parse import quote
import httpx
from fastapi import HTTPException

from backend.config import require_supabase_public, require_supabase_service


def _auth_headers(api_key: str, bearer_token: str | None = None) -> dict[str, str]:
    headers = {"apikey": api_key, "Content-Type": "application/json"}
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"
    return headers


def _extract_error_message(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return ""
    if isinstance(data, dict):
        return str(
            data.get("msg")
            or data.get("error_description")
            or data.get("message")
            or data.get("error")
            or ""
        )
    return ""


async def _request(
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    params: dict[str, Any] | None = None,
    json_body: Any = None,
    content: bytes | None = None,
    timeout: float = 12.0,
) -> httpx.Response:
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            return await client.request(
                method,
                url,
                headers=headers,
                params=params,
                json=json_body,
                content=content,
            )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail="No se pudo conectar con el servicio de datos.",
        ) from exc


# --- Supabase Auth ---

async def auth_signup(email: str, password: str, redirect_to: str | None = None) -> httpx.Response:
    url, key = require_supabase_public()
    body: dict[str, Any] = {"email": email, "password": password}
    headers = _auth_headers(key)
    params = {"redirect_to": redirect_to} if redirect_to else None
    return await _request("POST", f"{url}/auth/v1/signup", headers=headers, params=params, json_body=body)


async def auth_login_password(email: str, password: str) -> httpx.Response:
    url, key = require_supabase_public()
    return await _request(
        "POST",
        f"{url}/auth/v1/token",
        headers=_auth_headers(key),
        params={"grant_type": "password"},
        json_body={"email": email, "password": password},
    )


async def auth_refresh(refresh_token: str) -> httpx.Response:
    url, key = require_supabase_public()
    return await _request(
        "POST",
        f"{url}/auth/v1/token",
        headers=_auth_headers(key),
        params={"grant_type": "refresh_token"},
        json_body={"refresh_token": refresh_token},
    )


async def auth_logout(access_token: str) -> httpx.Response:
    url, key = require_supabase_public()
    return await _request(
        "POST",
        f"{url}/auth/v1/logout",
        headers=_auth_headers(key, access_token),
    )


async def auth_recover(email: str, redirect_to: str | None = None) -> httpx.Response:
    url, key = require_supabase_public()
    params = {"redirect_to": redirect_to} if redirect_to else None
    return await _request(
        "POST",
        f"{url}/auth/v1/recover",
        headers=_auth_headers(key),
        params=params,
        json_body={"email": email},
    )


async def auth_update_user(access_token: str, payload: dict[str, Any]) -> httpx.Response:
    url, key = require_supabase_public()
    return await _request(
        "PUT",
        f"{url}/auth/v1/user",
        headers=_auth_headers(key, access_token),
        json_body=payload,
    )


async def auth_get_user(access_token: str) -> httpx.Response:
    url, key = require_supabase_public()
    return await _request(
        "GET",
        f"{url}/auth/v1/user",
        headers=_auth_headers(key, access_token),
    )


async def auth_admin_delete_user(user_id: str) -> None:
    url, service_key = require_supabase_service()
    res = await _request(
        "DELETE",
        f"{url}/auth/v1/admin/users/{quote(user_id, safe='')}",
        headers=_auth_headers(service_key, service_key),
    )
    if res.status_code not in (200, 204):
        raise HTTPException(status_code=502, detail="No se pudo eliminar el usuario en Auth.")


# --- Supabase PostgREST ---

async def rest_request(
    method: str,
    table: str,
    *,
    user_token: str | None = None,
    use_service_role: bool = False,
    params: dict[str, str] | None = None,
    json_body: Any = None,
    prefer: str | None = None,
) -> Any:
    if use_service_role:
        url, key = require_supabase_service()
        bearer = key
    else:
        url, key = require_supabase_public()
        if not user_token:
            raise HTTPException(status_code=401, detail="Sesión requerida.")
        bearer = user_token

    headers = _auth_headers(key, bearer)
    if prefer:
        headers["Prefer"] = prefer

    res = await _request(
        method,
        f"{url}/rest/v1/{table}",
        headers=headers,
        params=params,
        json_body=json_body,
    )
    if res.status_code >= 400:
        msg = _extract_error_message(res)
        if res.status_code in (401, 403):
            raise HTTPException(status_code=res.status_code, detail="Acceso no autorizado.")
        if res.status_code == 409:
            raise HTTPException(status_code=409, detail=msg or "Conflicto con un registro existente.")
        raise HTTPException(status_code=502, detail=msg or "Error al consultar la base de datos.")
    if not res.content:
        return None
    return res.json()


# --- Supabase Private Storage ---

def _encoded_path(path: str) -> str:
    return "/".join(quote(part, safe="") for part in path.lstrip("/").split("/"))


async def storage_upload(
    bucket: str,
    path: str,
    data: bytes,
    content_type: str,
    *,
    upsert: bool = True,
) -> None:
    url, service_key = require_supabase_service()
    headers = {
        "apikey": service_key,
        "Authorization": f"Bearer {service_key}",
        "Content-Type": content_type,
        "x-upsert": "true" if upsert else "false",
    }
    res = await _request(
        "POST",
        f"{url}/storage/v1/object/{quote(bucket, safe='')}/{_encoded_path(path)}",
        headers=headers,
        content=data,
        timeout=30.0,
    )
    if res.status_code >= 400:
        msg = _extract_error_message(res)
        raise HTTPException(status_code=502, detail=msg or "No se pudo guardar el archivo en almacenamiento.")


async def storage_download(bucket: str, path: str) -> bytes:
    url, service_key = require_supabase_service()
    headers = {"apikey": service_key, "Authorization": f"Bearer {service_key}"}
    res = await _request(
        "GET",
        f"{url}/storage/v1/object/{quote(bucket, safe='')}/{_encoded_path(path)}",
        headers=headers,
        timeout=30.0,
    )
    if res.status_code == 404 or (
        res.status_code == 400 and ("not_found" in res.text or "Object not found" in res.text)
    ):
        raise HTTPException(status_code=404, detail="Archivo no encontrado en almacenamiento.")
    if res.status_code >= 400:
        raise HTTPException(status_code=502, detail="Error al descargar archivo privado.")
    return res.content


async def storage_create_signed_url(bucket: str, path: str, expires_in: int = 300) -> str:
    url, service_key = require_supabase_service()
    res = await _request(
        "POST",
        f"{url}/storage/v1/object/sign/{quote(bucket, safe='')}/{_encoded_path(path)}",
        headers=_auth_headers(service_key, service_key),
        json_body={"expiresIn": expires_in},
    )
    if res.status_code >= 400:
        raise HTTPException(status_code=502, detail="No se pudo generar el enlace temporal de descarga.")
    data = res.json()
    signed = data.get("signedURL") or data.get("signedUrl") or ""
    if signed.startswith("http"):
        return signed
    if signed.startswith("/"):
        return f"{url}/storage/v1{signed}" if not signed.startswith("/storage/v1") else f"{url}{signed}"
    return f"{url}/storage/v1/{signed.lstrip('/')}"


async def storage_list(bucket: str, prefix: str) -> list[dict[str, Any]]:
    url, service_key = require_supabase_service()
    res = await _request(
        "POST",
        f"{url}/storage/v1/object/list/{quote(bucket, safe='')}",
        headers=_auth_headers(service_key, service_key),
        json_body={"prefix": prefix, "limit": 1000, "offset": 0},
    )
    if res.status_code >= 400:
        return []
    data = res.json()
    return data if isinstance(data, list) else []


async def storage_remove(bucket: str, paths: list[str]) -> None:
    if not paths:
        return
    url, service_key = require_supabase_service()
    await _request(
        "DELETE",
        f"{url}/storage/v1/object/{quote(bucket, safe='')}",
        headers=_auth_headers(service_key, service_key),
        json_body={"prefixes": paths},
    )
