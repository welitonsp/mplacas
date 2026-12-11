"""Operational tariffs routines, with explicit runtime dependencies."""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mplacas.jobs.public_log import _single_line_public


def _import_tariffs(
    args: argparse.Namespace,
    *,
    SessionFactory: async_sessionmaker[AsyncSession],
    set_platform_context: Callable[[AsyncSession], Awaitable[None]],
) -> int:
    import tempfile

    import httpx

    from mplacas.tariffs.aneel_import import (
        ANEEL_TARIFFS_CSV_URL,
        AneelImportError,
        parse_aneel,
        read_csv,
        upsert_periods,
    )

    url = args.url or ANEEL_TARIFFS_CSV_URL
    with tempfile.TemporaryFile(mode="w+b") as raw:
        with httpx.stream("GET", url, timeout=600, follow_redirects=True) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                raw.write(chunk)
        raw.seek(0)
        with open(raw.fileno(), encoding="utf-8-sig", newline="", closefd=False) as text:
            parsed = parse_aneel(read_csv(text))
    periods = parsed.periods

    by_distributor: dict[str, int] = {}
    by_class: dict[str, int] = {}
    for period in periods:
        by_distributor[period.distributor] = by_distributor.get(period.distributor, 0) + 1
        by_class[period.tariff_class] = by_class.get(period.tariff_class, 0) + 1
    print(
        f"aneel_tariffs periods={len(periods)} distributors={len(by_distributor)} "
        f"skipped={len(parsed.skipped)} classes={dict(sorted(by_class.items()))}"
    )
    for reason in parsed.skipped:
        print(f"  AVISO (base da ANEEL, chave ignorada): {_single_line_public(reason)}")
    # Sanidade: a base precisa conter a distribuidora já cadastrada e conferida
    # nas faturas; sem ela, o formato mudou — nunca um "sucesso" vazio.
    if "EQUATORIAL_GO" not in by_distributor or len(by_distributor) < 20:
        raise AneelImportError(
            f"base da ANEEL incompleta ou com formato novo: {len(by_distributor)} distribuidoras"
        )
    for period in periods:
        if (
            period.distributor == "EQUATORIAL_GO"
            and period.tariff_class == "B1_RESIDENCIAL_CONVENCIONAL"
            and period.valid_to.year >= 2024
        ):
            print(
                f"  {period.distributor} {period.tariff_class} {period.valid_from}.."
                f"{period.valid_to} cheia={period.full_brl_kwh} scee={period.scee_brl_kwh} "
                f"({_single_line_public(period.source)})"
            )
    if args.no_db:
        return 0

    async def _run() -> str:
        async with SessionFactory() as session:
            # Tarifas são dado público global (fora do RLS por organização);
            # o job roda como plataforma, como os demais jobs operacionais.
            await set_platform_context(session)
            report = await upsert_periods(session, periods, dry_run=args.dry_run)
            if args.dry_run:
                await session.rollback()
            else:
                await session.commit()
            lines = [
                f"aneel_tariffs dry_run={args.dry_run} periods={report.periods} "
                f"inserted={report.inserted} extended={report.extended} "
                f"unchanged={report.unchanged} skipped={len(report.skipped)}"
            ]
            lines += [
                f"  AVISO (cadastro mantido): {_single_line_public(reason)}"
                for reason in report.skipped
            ]
            return "\n".join(lines)

    print(asyncio.run(_run()))
    return 0
