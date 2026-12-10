"""One-attempt manufacturer inspection, independent of HTTP routes."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from mplacas.providers.accounts import SUPPORTED_PROVIDERS, ProviderAccountError, ProviderLogin
from mplacas.providers.base import PlantProfile
from mplacas.providers.factory import ClosableProvider

@dataclass(frozen=True, slots=True)
class ProviderInspection:
    """O que a conferência da conta trouxe: aparelhos e o cadastro da usina."""

    serials: list[str]
    profile: PlantProfile | None = field(default=None)


Verifier = Callable[[str, ProviderLogin], Awaitable[ProviderInspection]]


async def verify_with_provider(
    provider: str,
    credentials: ProviderLogin,
    *,
    build_client: Callable[..., ClosableProvider],
    logger: logging.Logger,
) -> ProviderInspection:
    """Entra na conta da marca, lista os aparelhos e lê o cadastro da usina.

    Uma sessão só (um login, sem retry): a Growatt bloqueia por excesso de
    logins. NEPViewer devolve números de série de inversores; Growatt, as
    usinas da conta (``GW-PLANT-<id>``, ADR-092). O cadastro é melhor esforço:
    se falhar, a conexão segue sem ele.
    """
    if provider not in SUPPORTED_PROVIDERS:
        raise ProviderAccountError("unsupported provider")
    client = build_client(provider, account=credentials.login, password=credentials.password)
    try:
        devices = await client.list_devices()
        try:
            profile = await client.plant_profile()
        except Exception as exc:  # noqa: BLE001 — cadastro é bônus; nunca derruba a conexão
            logger.info(
                "provider_plant_profile_unavailable",
                extra={"provider": provider, "error_code": type(exc).__name__},
            )
            profile = None
    finally:
        await client.aclose()
    return ProviderInspection([device.serial_number for device in devices], profile)
