"""Safe credential parsing and connection views, with no database access."""

from __future__ import annotations

import json
import re
import secrets
from collections.abc import Collection

from fastapi import HTTPException, status

from mplacas.providers.accounts import GROWATT_TOKEN, NEPVIEWER, ProviderLogin
from mplacas.providers.db_models import ProviderAccountRecord
from mplacas.providers.schemas import ProviderAccountView

_MAX_LOGIN = 254
_MAX_PASSWORD = 256


# O corpo do PUT é lido à mão, não por um modelo pydantic: o 422 padrão do
# FastAPI repete o valor recebido (``input``) em erros de tipo, campo faltando
# ou campo a mais — e um ``passwd`` digitado errado devolveria a senha.
_MAX_BODY_BYTES = 4096


def _error(code: int, detail: str) -> HTTPException:
    return HTTPException(status_code=code, detail=detail)


def _parse_body(raw: bytes, *, connectable: Collection[str]) -> tuple[str, ProviderLogin]:
    if len(raw) > _MAX_BODY_BYTES:
        raise _error(status.HTTP_413_CONTENT_TOO_LARGE, "provider_account_body_too_large")
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "provider_account_invalid") from None
    if not isinstance(body, dict) or set(body) - {"provider", "login", "password"}:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "provider_account_invalid")
    provider = body.get("provider", NEPVIEWER)
    # ADR-101: só a NEPViewer aceita conexão. A recusa vem antes de qualquer
    # leitura de credencial: nada é cifrado, gravado, logado nem enviado à marca.
    if not isinstance(provider, str) or provider not in connectable:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "provider_unsupported")
    login = body.get("login")
    password = body.get("password")
    if provider == GROWATT_TOKEN:
        # Só o token (no campo da senha). O login é derivado depois da
        # conferência (``_token_login``), nunca vem do token.
        token = password.strip() if isinstance(password, str) else ""
        # Token da OpenAPI: ASCII visível, sem espaço interno nem quebra de linha
        # (um caractere estranho viraria erro de codificação no cabeçalho).
        if not token or len(token) > _MAX_PASSWORD or not _TOKEN_CHARS.fullmatch(token):
            raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "provider_token_invalid")
        return provider, ProviderLogin(login=TOKEN_LOGIN_PENDING, password=token)
    if not isinstance(login, str) or not login.strip() or len(login.strip()) > _MAX_LOGIN:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "provider_login_invalid")
    if not isinstance(password, str) or not password or len(password) > _MAX_PASSWORD:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "provider_password_invalid")
    return provider, ProviderLogin(login=login.strip(), password=password)


TOKEN_LOGIN_PENDING = "growatt-token"
_TOKEN_CHARS = re.compile(r"[!-~]+")


def _token_login(credentials: ProviderLogin) -> ProviderLogin:
    """Login de uma conexão por token (ADR-094): identificador aleatório, nunca o token.

    O token não passa por hash nenhum (nem para impressão digital). A mesma
    usina Growatt em duas usinas do MPlacas é barrada pelas reservas de
    ``provider_plant_claims``, gravadas na conexão (ADR-100), e pelos aparelhos
    ``GW-PLANT-<id>`` (``_inverter_in_another_plant``), depois da coleta; as
    duas conferências tratam senha e token como uma família só. Na tela
    aparece mascarado ("to***3f").
    """
    return ProviderLogin(login=f"token-{secrets.token_hex(8)}", password=credentials.password)


def _view(
    record: ProviderAccountRecord | None, *, devices_found: int | None = None
) -> ProviderAccountView:
    if record is None or not record.active:
        return ProviderAccountView(status="SEM_CONEXAO")
    failing = record.last_failure_at is not None and (
        record.last_success_at is None or record.last_failure_at > record.last_success_at
    )
    return ProviderAccountView(
        status="FALHA" if failing else "CONECTADA",
        provider=record.provider,
        login_hint=record.login_hint,
        connected_at=record.rotated_at or record.created_at,
        last_success_at=record.last_success_at,
        last_failure_at=record.last_failure_at,
        devices_found=devices_found,
    )
