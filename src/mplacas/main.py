import asyncio
import logging
from time import monotonic
from uuid import uuid4

from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from mplacas import __version__
from mplacas.alerts.router import router as alerts_router
from mplacas.auth.router import router as auth_router
from mplacas.billing.router import router as billing_router
from mplacas.climate.router import router as climate_router
from mplacas.core.config import get_settings
from mplacas.credentials.router import router as credentials_router
from mplacas.credentials.router import users_router
from mplacas.providers.router import router as provider_accounts_router
from mplacas.clients.router import router as clients_router
from mplacas.db.session import SessionFactory
from mplacas.db.tenant_context import set_platform_context
from mplacas.devices.router import router as devices_router
from mplacas.maintenance.router import router as maintenance_router
from mplacas.soiling.router import router as soiling_router
from mplacas.pvgis.router import router as pvgis_router
from mplacas.daycurve.router import router as day_curve_router
from mplacas.explanations.router import router as explanations_router
from mplacas.intelligence.router import router as intelligence_router
from mplacas.intelligence.backtest_router import router as backtest_router
from mplacas.intelligence.forecast_router import router as forecast_router
from mplacas.observability.context import (
    bind_correlation_context,
    resolve_correlation_context,
)
from mplacas.operations.router import router as operations_router
from mplacas.orchestration.router import router as orchestration_router
from mplacas.organizations.router import router as organizations_router
from mplacas.photovoltaic.router import router as photovoltaic_router
from mplacas.plants.router import router as plants_router
from mplacas.reports.router import router as reports_router
from mplacas.telegram.router import router as telegram_router
from mplacas.web.router import router as web_router

logger = logging.getLogger(__name__)
_REQUEST_ID_HEADER = "X-Request-ID"
_TRACE_ID_HEADER = "X-Trace-ID"
_TRACEPARENT_HEADER = "traceparent"
_MAX_REQUEST_ID_LENGTH = 128


def _normalize_request_id(value: str | None) -> str:
    if value is None:
        return uuid4().hex
    cleaned = value.strip()
    if not cleaned or len(cleaned) > _MAX_REQUEST_ID_LENGTH:
        return uuid4().hex
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.:")
    if any(character not in allowed for character in cleaned):
        return uuid4().hex
    return cleaned


def _production_auth_ready(settings: object) -> bool:
    env = getattr(settings, "env", "development")
    if env != "production":
        return True
    return bool(getattr(settings, "jwt_configured", False))


app = FastAPI(
    title="Mplacas API",
    version=__version__,
    description="Inteligência, auditoria e gestão energética residencial.",
)

_settings_for_startup = get_settings()
_cors_origins = _settings_for_startup.cors_allowed_origin_list


def _apply_response_headers(response: Response, request_id: str, trace_id: str) -> None:
    response.headers[_REQUEST_ID_HEADER] = request_id
    response.headers[_TRACE_ID_HEADER] = trace_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
    # MPL-004: a API só serve dados de um inquilino ou estado operacional;
    # nenhuma resposta deve ser guardada por navegador ou proxy. Quem precisar
    # de outra política declara o próprio cabeçalho, que é preservado.
    if "Cache-Control" not in response.headers:
        response.headers["Cache-Control"] = "no-store"
    if _settings_for_startup.env == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    request_id = _normalize_request_id(request.headers.get(_REQUEST_ID_HEADER))
    correlation = resolve_correlation_context(
        traceparent_header=request.headers.get(_TRACEPARENT_HEADER),
        request_id=request_id,
    )
    request.state.request_id = request_id
    request.state.trace_id = correlation.trace_id
    request.state.span_id = correlation.span_id
    started = monotonic()
    with bind_correlation_context(correlation):
        try:
            response = await call_next(request)
        except Exception:
            duration_ms = max(0, round((monotonic() - started) * 1000))
            logger.exception(
                "http_request_failed",
                extra={
                    "request_id": request_id,
                    "trace_id": correlation.trace_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": status.HTTP_500_INTERNAL_SERVER_ERROR,
                    "duration_ms": duration_ms,
                },
            )
            # Resposta 500 montada aqui, e não re-lançada: exceção re-lançada
            # vira a página do ServerErrorMiddleware do Starlette, que fica
            # FORA do CORSMiddleware e sai sem Access-Control-Allow-Origin. O
            # navegador então esconde o 500 do frontend como "erro de rede",
            # e a tela de login mostrava "o servidor demorou / verifique sua
            # conexão" para uma falha que era do servidor (2026-10-13: senha
            # do banco errada no Render). O corpo é genérico de propósito —
            # o traceback fica só no log acima, nunca na resposta.
            response = JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content={"detail": "internal server error"},
            )
            _apply_response_headers(response, request_id, correlation.trace_id)
            return response
        duration_ms = max(0, round((monotonic() - started) * 1000))
        _apply_response_headers(response, request_id, correlation.trace_id)
        principal = getattr(request.state, "operations_principal", None)
        audit_fields: dict[str, object] = {}
        if principal is not None:
            audit_fields = {
                "operations_role": principal.role.value,
                "operations_credential_id": principal.credential_id,
                "operations_plant_scope": (
                    "restricted" if principal.plant_scope.is_restricted else "unrestricted"
                ),
                "operations_plant_count": len(principal.plant_scope.plant_ids or ()),
            }
        logger.info(
            "http_request_completed",
            extra={
                "request_id": request_id,
                "trace_id": correlation.trace_id,
                "span_id": correlation.span_id,
                "trace_sampled": correlation.trace_sampled,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
                **audit_fields,
            },
        )
        return response


# CORS registrado DEPOIS do request_id_middleware para ficar por fora dele
# (no Starlette, o último middleware adicionado é o mais externo). Assim até
# o 500 montado pelo request_id_middleware leva Access-Control-Allow-Origin e
# o frontend consegue ler o status real em vez de um "erro de rede" opaco.
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )

app.include_router(auth_router)
app.include_router(operations_router)
app.include_router(credentials_router)
app.include_router(users_router)
app.include_router(billing_router)
app.include_router(telegram_router)
app.include_router(intelligence_router)
app.include_router(backtest_router)
app.include_router(forecast_router)
app.include_router(explanations_router)
app.include_router(alerts_router)
app.include_router(climate_router)
app.include_router(orchestration_router)
app.include_router(organizations_router)
app.include_router(plants_router)
app.include_router(provider_accounts_router)
app.include_router(clients_router)
app.include_router(reports_router)
app.include_router(photovoltaic_router)
app.include_router(devices_router)
app.include_router(maintenance_router)
app.include_router(soiling_router)
app.include_router(pvgis_router)
app.include_router(day_curve_router)
app.include_router(web_router)


@app.get("/health", tags=["operational"])
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "mplacas", "version": __version__}


@app.get("/ready", tags=["operational"])
async def ready(response: Response) -> dict[str, object]:
    try:
        settings = get_settings()
    except Exception:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {
            "status": "degraded",
            "configuration_valid": False,
            "database_ready": False,
        }

    database_ready = False
    try:
        async with SessionFactory() as session:
            await set_platform_context(session)
            await asyncio.wait_for(
                session.execute(text("SELECT 1")),
                timeout=settings.readiness_timeout_seconds,
            )
        database_ready = True
    except TimeoutError:
        database_ready = False
    except Exception:
        database_ready = False

    jwt_auth_configured = bool(getattr(settings, "jwt_configured", False))
    production_auth_ready = _production_auth_ready(settings)
    ready_status = "ready" if database_ready and production_auth_ready else "degraded"

    if ready_status != "ready":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {
        "status": ready_status,
        "configuration_valid": True,
        "environment": settings.env,
        "database_ready": database_ready,
        "provider_keyring_configured": bool(
            settings.provider_secret_keys is not None
            and settings.provider_secret_keys.get_secret_value().strip()
        ),
        "telegram_configured": settings.telegram_configured,
        "telegram_alerts_configured": settings.telegram_alerts_configured,
        "climate_provider_configured": bool(settings.climate_archive_base_url),
        "pipeline_runtime_configured": settings.pipeline_stale_lock_timeout_minutes > 0,
        "explanation_provider_configured": settings.explanation_provider_configured,
        "operational_auth_configured": settings.operations_api_key is not None,
        "jwt_auth_configured": jwt_auth_configured,
        "production_auth_ready": production_auth_ready,
        "timezone": settings.timezone,
    }
