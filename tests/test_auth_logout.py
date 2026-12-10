from __future__ import annotations

from starlette.requests import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mplacas.auth.db_models import AuthSessionRecord
from mplacas.auth.router import logout
from mplacas.auth.session_service import AuthSessionService
from mplacas.core.config import get_settings
from mplacas.db.base import Base
from mplacas.organizations.db_models import DEFAULT_ORGANIZATION_ID, OrganizationRecord
from mplacas.credentials.db_models import OperationalUserRecord


def _request(token: str) -> Request:
    return Request({
        "type": "http",
        "headers": [
            (b"cookie", f"__Secure-mplacas_rt={token}".encode()),
            (b"origin", b"https://test.example"),
            (b"x-mplacas-auth", b"1"),
        ],
    })


async def test_logout_revokes_refresh_session_and_is_idempotent(monkeypatch) -> None:
    monkeypatch.setenv("MPLACAS_JWT_SECRET", "logout-test-jwt-secret-at-least-32-bytes")
    monkeypatch.setenv("MPLACAS_CORS_ALLOWED_ORIGINS", "https://test.example")
    get_settings.cache_clear()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        organization = OrganizationRecord(
            id=DEFAULT_ORGANIZATION_ID,
            name="Logout organization",
            slug="logout-organization",
            active=True,
        )
        user = OperationalUserRecord(
            organization_id=organization.id,
            name="logout-user",
            active=True,
        )
        session.add_all([organization, user])
        await session.flush()
        token = await AuthSessionService(session).create(
            user_id=user.id,
            organization_id=organization.id,
            ttl_seconds=3600,
        )
        await session.commit()

        first = await logout(_request(token), session)
        second = await logout(_request(token), session)
        record = (
            await session.scalars(select(AuthSessionRecord))
        ).one()

        assert first.status_code == 204
        assert second.status_code == 204
        assert record.active is False
        assert record.revoked_at is not None

    await engine.dispose()
    get_settings.cache_clear()


async def test_logout_hides_invalid_token(monkeypatch) -> None:
    monkeypatch.setenv("MPLACAS_CORS_ALLOWED_ORIGINS", "https://test.example")
    get_settings.cache_clear()
    class NoDatabaseSession:
        pass

    response = await logout(
        _request("invalid"),
        NoDatabaseSession(),  # type: ignore[arg-type]
    )
    assert response.status_code == 204
    get_settings.cache_clear()
