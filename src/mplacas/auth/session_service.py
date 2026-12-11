from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, UTC
from enum import Enum
from typing import cast

from sqlalchemy import Table, and_, case, delete, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.auth.db_models import AuthSessionRecord, LoginRateLimitRecord
from mplacas.core.jwt import JwtClaims, encode_refresh_token


logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class IssuedRefreshSession:
    """Refresh token emitido e o instante em que a sessão persistida expira.

    ``expires_at`` é o que vale (não o ``exp`` do JWT, que é sempre o TTL
    cheio): já vem limitado pelo teto absoluto da família (ADR-102) e é dele
    que sai o ``Max-Age`` do cookie.
    """

    token: str
    expires_at: datetime
    family_id: uuid.UUID


class RotationRejection(Enum):
    """Por que ``rotate_session`` não emitiu sessão (ADR-102).

    ``WITHIN_GRACE``: outro pedido acabou de rotacionar este token (duas
    abas). A sessão nova da vencedora está viva; a resposta ao cliente NÃO
    pode apagar o cookie, senão chega depois da vencedora e apaga o cookie
    novo. ``DEFINITIVE``: token inválido, expirado, revogado, replay ou teto
    — a sessão acabou de fato.
    """

    WITHIN_GRACE = "within_grace"
    DEFINITIVE = "definitive"


class AuthSessionService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        user_id: uuid.UUID,
        organization_id: uuid.UUID,
        ttl_seconds: int,
    ) -> str:
        issued = await self.create_session(
            user_id=user_id,
            organization_id=organization_id,
            ttl_seconds=ttl_seconds,
        )
        return issued.token

    async def create_session(
        self,
        *,
        user_id: uuid.UUID,
        organization_id: uuid.UUID,
        ttl_seconds: int,
        absolute_max_seconds: int | None = None,
    ) -> IssuedRefreshSession:
        """Abre uma família nova (raiz: ``id == family_id``)."""
        if absolute_max_seconds is not None:
            ttl_seconds = min(ttl_seconds, absolute_max_seconds)
        expires_at = _utc_now() + timedelta(seconds=ttl_seconds)
        session_id = uuid.uuid4()
        token = encode_refresh_token(user_id, organization_id, jti=session_id)
        self._session.add(
            AuthSessionRecord(
                id=session_id,
                user_id=user_id,
                organization_id=organization_id,
                family_id=session_id,
                refresh_token_hash=hash_refresh_token(token),
                active=True,
                expires_at=expires_at,
            )
        )
        await self._session.flush()
        return IssuedRefreshSession(token=token, expires_at=expires_at, family_id=session_id)

    async def rotate(
        self,
        *,
        token: str,
        claims: JwtClaims,
        ttl_seconds: int,
    ) -> str | None:
        issued = await self.rotate_session(
            token=token, claims=claims, ttl_seconds=ttl_seconds
        )
        return issued.token if isinstance(issued, IssuedRefreshSession) else None

    async def rotate_session(
        self,
        *,
        token: str,
        claims: JwtClaims,
        ttl_seconds: int,
        reuse_grace_seconds: int = 0,
        absolute_max_seconds: int | None = None,
    ) -> IssuedRefreshSession | RotationRejection:
        """Troca o refresh token por um novo da mesma família.

        Em falha devolve um ``RotationRejection``. O chamador DEVE fazer commit
        mesmo na falha: a revogação da família (replay ou teto absoluto) é
        escrita aqui e se perderia num rollback.

        - ``reuse_grace_seconds``: token autêntico rotacionado há menos que
          isso (duas abas) → ``WITHIN_GRACE``, sem revogar a família.
        - ``absolute_max_seconds``: a família não passa disso desde a criação
          da raiz; passou → família encerrada e ``DEFINITIVE``.
        """
        if claims.jti is None:
            return RotationRejection.DEFINITIVE
        now = _utc_now()
        token_hash = hash_refresh_token(token)
        family_id = await self._presented_family(claims, token_hash)
        if family_id is None or not await self._lock_live_family(family_id):
            return RotationRejection.DEFINITIVE
        new_session_id = uuid.uuid4()
        new_token = encode_refresh_token(claims.sub, claims.org_id, jti=new_session_id)
        claimed_family_id = (
            await self._session.execute(
                update(AuthSessionRecord)
                .where(
                    AuthSessionRecord.id == claims.jti,
                    AuthSessionRecord.active.is_(True),
                    AuthSessionRecord.user_id == claims.sub,
                    AuthSessionRecord.organization_id == claims.org_id,
                    AuthSessionRecord.refresh_token_hash == token_hash,
                    AuthSessionRecord.expires_at > now,
                )
                .values(active=False, rotated_at=now)
                .returning(AuthSessionRecord.family_id)
            )
        ).scalar_one_or_none()

        if claimed_family_id is None:
            return await self._handle_failed_rotation(
                session_id=claims.jti,
                token_hash=token_hash,
                claims=claims,
                now=now,
                reuse_grace_seconds=reuse_grace_seconds,
            )

        new_expires_at = now + timedelta(seconds=ttl_seconds)
        if absolute_max_seconds is not None:
            family_deadline = await self._family_deadline(
                family_id=claimed_family_id, absolute_max_seconds=absolute_max_seconds
            )
            if family_deadline is None or family_deadline <= now:
                await self._end_family_at_cap(
                    family_id=claimed_family_id, presented_session_id=claims.jti, now=now
                )
                return RotationRejection.DEFINITIVE
            new_expires_at = min(new_expires_at, family_deadline)

        self._session.add(
            AuthSessionRecord(
                id=new_session_id,
                user_id=claims.sub,
                organization_id=claims.org_id,
                family_id=claimed_family_id,
                refresh_token_hash=hash_refresh_token(new_token),
                active=True,
                expires_at=new_expires_at,
            )
        )
        await self._session.flush()
        await self._session.execute(
            update(AuthSessionRecord)
            .where(AuthSessionRecord.id == claims.jti)
            .values(replaced_by_session_id=new_session_id)
        )
        return IssuedRefreshSession(
            token=new_token, expires_at=new_expires_at, family_id=claimed_family_id
        )

    async def _presented_family(self, claims: JwtClaims, token_hash: str) -> uuid.UUID | None:
        if claims.jti is None:
            return None
        return await self._session.scalar(
            select(AuthSessionRecord.family_id).where(
                AuthSessionRecord.id == claims.jti,
                AuthSessionRecord.user_id == claims.sub,
                AuthSessionRecord.organization_id == claims.org_id,
                AuthSessionRecord.refresh_token_hash == token_hash,
            )
        )

    async def _lock_live_family(self, family_id: uuid.UUID) -> bool:
        # Serialize rotation and logout on the stable root, including a logout
        # carrying a cookie that has already been rotated in another tab.
        result = await self._session.execute(
            update(AuthSessionRecord)
            .where(
                AuthSessionRecord.id == family_id,
                AuthSessionRecord.family_id == family_id,
                AuthSessionRecord.revoked_at.is_(None),
            )
            .values(revoked_at=AuthSessionRecord.revoked_at)
            .returning(AuthSessionRecord.id)
        )
        return result.scalar_one_or_none() is not None

    async def revoke_presented_family(self, *, token: str, claims: JwtClaims) -> bool:
        family_id = await self._presented_family(claims, hash_refresh_token(token))
        if family_id is None:
            return False
        if await self._lock_live_family(family_id):
            await self._revoke_family(family_id, now=_utc_now())
        return True

    async def _revoke_family(self, family_id: uuid.UUID, *, now: datetime) -> None:
        await self._session.execute(
            update(AuthSessionRecord)
            .where(
                AuthSessionRecord.family_id == family_id,
                or_(
                    AuthSessionRecord.active.is_(True),
                    AuthSessionRecord.id == family_id,
                ),
            )
            .values(active=False, revoked_at=now)
        )

    async def _family_deadline(
        self, *, family_id: uuid.UUID, absolute_max_seconds: int
    ) -> datetime | None:
        """Instante-limite da família: criação da raiz + teto absoluto.

        A raiz é a sessão com ``id == family_id`` (criada por
        ``create_session``). Sem raiz (expurgada pela retenção) não há como
        provar a idade da família — falha fechada: ``None`` encerra a família.
        """
        root_created_at = await self._session.scalar(
            select(AuthSessionRecord.created_at).where(AuthSessionRecord.id == family_id)
        )
        if root_created_at is None:
            return None
        return _as_utc(root_created_at) + timedelta(seconds=absolute_max_seconds)

    async def _end_family_at_cap(
        self, *, family_id: uuid.UUID, presented_session_id: uuid.UUID, now: datetime
    ) -> None:
        await self._session.execute(
            update(AuthSessionRecord)
            .where(
                AuthSessionRecord.family_id == family_id,
                or_(
                    AuthSessionRecord.active.is_(True),
                    AuthSessionRecord.id == presented_session_id,
                    AuthSessionRecord.id == family_id,
                ),
            )
            .values(active=False, revoked_at=now)
        )
        logger.info(
            "auth_session_absolute_cap_reached",
            extra={"auth_session_family_id": str(family_id)},
        )
        await self._session.flush()

    async def _handle_failed_rotation(
        self,
        *,
        session_id: uuid.UUID,
        token_hash: str,
        claims: JwtClaims,
        now: datetime,
        reuse_grace_seconds: int = 0,
    ) -> RotationRejection:
        record = await self._session.get(AuthSessionRecord, session_id)
        if record is None:
            return RotationRejection.DEFINITIVE
        token_matches = (
            record.user_id == claims.sub
            and record.organization_id == claims.org_id
            and record.refresh_token_hash == token_hash
        )
        if not token_matches:
            return RotationRejection.DEFINITIVE
        if record.active and _as_utc(record.expires_at) <= now:
            record.active = False
            record.revoked_at = now
            await self._session.flush()
            return RotationRejection.DEFINITIVE
        if record.active:
            return RotationRejection.DEFINITIVE
        if (
            reuse_grace_seconds > 0
            and record.revoked_at is None
            and record.rotated_at is not None
            and now - _as_utc(record.rotated_at) < timedelta(seconds=reuse_grace_seconds)
        ):
            # Rotacionado agorinha por outro pedido (duas abas, ou a resposta
            # do refresh anterior se perdeu): recusa sem derrubar a família e
            # sem emitir sessão nova (ADR-102).
            logger.info(
                "refresh_token_reused_within_grace",
                extra={
                    "auth_session_id": str(session_id),
                    "auth_session_family_id": str(record.family_id),
                },
            )
            return RotationRejection.WITHIN_GRACE

        # O token autêntico já foi consumido/revogado: isso é replay. A
        # família inteira é invalidada para que o sucessor possivelmente
        # roubado não continue utilizável.
        await self._revoke_family(record.family_id, now=now)
        logger.warning(
            "refresh_token_replay_detected",
            extra={
                "auth_session_id": str(session_id),
                "auth_session_family_id": str(record.family_id),
                "user_id": str(record.user_id),
                "organization_id": str(record.organization_id),
            },
        )
        await self._session.flush()
        return RotationRejection.DEFINITIVE

    async def revoke(self, *, session_id: uuid.UUID) -> bool:
        record = await self._session.get(AuthSessionRecord, session_id)
        if record is None:
            return False
        if record.active:
            record.active = False
            record.revoked_at = _utc_now()
            await self._session.flush()
        return True

    async def revoke_all_for_organization(self, *, organization_id: uuid.UUID) -> int:
        """Revoke every currently-active session belonging to ``organization_id``.

        Used when an organization is deactivated: existing refresh tokens must
        stop working immediately, in addition to future login/refresh attempts
        already being blocked by the organization's ``active`` flag.
        """
        return await self._revoke_matching_families(organization_id=organization_id)

    async def revoke_all_for_user(self, *, user_id: uuid.UUID, organization_id: uuid.UUID) -> int:
        return await self._revoke_matching_families(
            organization_id=organization_id, user_id=user_id
        )

    async def _revoke_matching_families(
        self, *, organization_id: uuid.UUID, user_id: uuid.UUID | None = None
    ) -> int:
        now = _utc_now()
        conditions = [AuthSessionRecord.organization_id == organization_id]
        if user_id is not None:
            conditions.append(AuthSessionRecord.user_id == user_id)
        # Mark roots first so a concurrent rotation cannot resurrect the family.
        # The second statement sees the active descendant after any root lock wait.
        await self._session.execute(
            update(AuthSessionRecord)
            .where(
                *conditions,
                AuthSessionRecord.id == AuthSessionRecord.family_id,
                AuthSessionRecord.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        result = await self._session.execute(
            update(AuthSessionRecord)
            .where(*conditions, AuthSessionRecord.active.is_(True))
            .values(active=False, revoked_at=now)
        )
        await self._session.flush()
        return result.rowcount if isinstance(result, CursorResult) else 0


class LoginRateLimitService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def key_for(*, username: str, client_host: str | None) -> str:
        normalized_username = username.strip().lower() or "<blank>"
        normalized_host = (client_host or "unknown").strip().lower() or "unknown"
        digest = hashlib.sha256(
            f"{normalized_username}|{normalized_host}".encode("utf-8")
        ).hexdigest()
        return f"login:{digest}"

    @staticmethod
    def admission_keys(
        *, identity: str, client_host: str | None, kind: str = "login"
    ) -> tuple[str, str]:
        # Separate namespaces prevent a token or user name from colliding with
        # an IP bucket or with the existing pairwise failure counter.
        normalized = identity.strip().lower() if kind == "login" else identity
        host = (client_host or "unknown").strip().lower() or "unknown"
        identity_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        host_hash = hashlib.sha256(host.encode("utf-8")).hexdigest()
        return f"admission:{kind}:{identity_hash}", f"admission:ip:{host_hash}"

    async def reserve_attempt(
        self, key: str, *, max_attempts: int, window_seconds: int
    ) -> bool:
        """Atomically admit one attempt; a saturated bucket is not extended."""
        now = _utc_now()
        cutoff = now - timedelta(seconds=window_seconds)
        record = LoginRateLimitRecord
        table = cast(Table, record.__table__)
        reset = record.first_attempt_at <= cutoff
        values = dict(key=key, attempt_count=1, first_attempt_at=now, locked_until=None)
        changes = {
            "attempt_count": case((reset, 1), else_=record.attempt_count + 1),
            "first_attempt_at": case((reset, now), else_=record.first_attempt_at),
        }
        allowed = or_(reset, record.attempt_count < max_attempts)
        dialect = self._session.get_bind().dialect.name
        if dialect == "postgresql":
            stmt = pg_insert(table).values(**values).on_conflict_do_update(
                index_elements=["key"], set_=changes, where=allowed
            ).returning(record.key)
            result = await self._session.execute(stmt)
        elif dialect == "sqlite":
            sqlite_stmt = sqlite_insert(table).values(**values).on_conflict_do_update(
                index_elements=["key"], set_=changes, where=allowed
            ).returning(record.key)
            result = await self._session.execute(sqlite_stmt)
        else:
            raise RuntimeError("Unsupported authentication admission database")
        return result.scalar_one_or_none() is not None

    async def is_locked(self, key: str) -> bool:
        # Select the column, not a possibly stale ORM identity-map instance.
        record = LoginRateLimitRecord
        now = _utc_now()
        query = select(record.locked_until).where(record.key == key)
        locked_until = await self._session.scalar(query)
        if locked_until is None:
            return False
        if _as_utc(locked_until) > now:
            return True

        # An expired lock must not delete a lock renewed by a concurrent writer.
        await self._session.execute(
            delete(record).where(record.key == key, record.locked_until <= now)
        )
        locked_until = await self._session.scalar(query)
        return locked_until is not None and _as_utc(locked_until) > now

    async def record_failure(
        self,
        key: str,
        *,
        max_attempts: int,
        window_seconds: int,
        lockout_seconds: int,
    ) -> None:
        now = _utc_now()
        lock_until = now + timedelta(seconds=lockout_seconds)
        cutoff = now - timedelta(seconds=window_seconds)
        record = LoginRateLimitRecord
        table = cast(Table, record.__table__)
        values = dict(
            key=key,
            attempt_count=1,
            first_attempt_at=now,
            locked_until=lock_until if max_attempts <= 1 else None,
        )
        # PostgreSQL and SQLite serialize conflicting upserts on the same key.
        # The expressions are evaluated against the current row, not a prior
        # read in Python, including when multiple requests create the first row.
        active_lock = record.locked_until > now
        reset_window = and_(
            record.first_attempt_at <= cutoff,
            or_(record.locked_until.is_(None), record.locked_until <= now),
        )
        next_count = case(
            (reset_window, 1), else_=record.attempt_count + 1
        )
        changes = {
            "attempt_count": next_count,
            "first_attempt_at": case(
                (reset_window, now), else_=record.first_attempt_at
            ),
            "locked_until": case(
                (and_(active_lock, record.locked_until > lock_until), record.locked_until),
                (next_count >= max_attempts, lock_until),
                (reset_window, None),
                else_=record.locked_until,
            ),
        }
        dialect = self._session.get_bind().dialect.name
        if dialect == "postgresql":
            stmt = pg_insert(table).values(**values).on_conflict_do_update(
                index_elements=["key"], set_=changes
            )
            await self._session.execute(stmt)
        elif dialect == "sqlite":
            sqlite_stmt = sqlite_insert(table).values(**values).on_conflict_do_update(
                index_elements=["key"], set_=changes
            )
            await self._session.execute(sqlite_stmt)
        else:
            raise RuntimeError("Unsupported login rate-limit database")

    async def clear(self, key: str) -> None:
        await self._session.execute(
            delete(LoginRateLimitRecord).where(LoginRateLimitRecord.key == key)
        )
