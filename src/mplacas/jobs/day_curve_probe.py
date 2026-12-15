"""Sonda só de leitura: a NEPViewer entrega a curva do dia em pontos curtos?

Item 3 do checklist de melhorias (15/12/2026): antes de gravar qualquer curva,
confirmar com a conta real da usina se a API devolve pontos a cada poucos
minutos e em que formato. O repositório e o log do GitHub são públicos, então
a saída é só a FORMA da resposta: chaves, quantidade de pontos, passo entre
horários, primeiro e último horário, nomes das séries e quantos valores vieram
preenchidos. Nunca imprime login, número de série, id da usina nem os valores.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from statistics import median
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mplacas.jobs.public_log import OperatorError
from mplacas.providers.accounts import NEPVIEWER

_MAX_DEVICES = 4


def _minutes(label: Any) -> int | None:
    """Minutos desde 0h de um rótulo ``HH:MM`` ou ``... HH:MM[:SS]``; senão ``None``."""
    if not isinstance(label, str):
        return None
    text = label.strip().split(" ")[-1]
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return parsed.hour * 60 + parsed.minute
    return None


def _label_shape(label: Any) -> str:
    """Molde do rótulo sem o valor: dígitos viram ``9`` (``"05:30"`` -> ``"99:99"``)."""
    if not isinstance(label, str):
        return type(label).__name__
    return "".join("9" if ch.isdigit() else ch for ch in label)[:24]


def describe_day_curve(data: Any) -> list[str]:
    """Linhas legíveis com a forma da resposta, sem nenhum valor de produção."""
    if not isinstance(data, dict):
        return [f"resposta: {type(data).__name__}, não é objeto"]
    lines = [f"chaves: {', '.join(sorted(str(key) for key in data))}"]
    labels = data.get("xAxisData")
    if not isinstance(labels, list):
        lines.append("xAxisData: ausente")
    else:
        minutes = [m for m in (_minutes(label) for label in labels) if m is not None]
        steps = sorted({b - a for a, b in zip(minutes, minutes[1:], strict=False) if b > a})
        diffs = [b - a for a, b in zip(minutes, minutes[1:], strict=False) if b > a]
        shape = _label_shape(labels[0]) if labels else "-"
        lines.append(f"horários: {len(labels)} (molde {shape})")
        if minutes:
            first, last = minutes[0], minutes[-1]
            lines.append(
                f"de {first // 60:02d}:{first % 60:02d} a {last // 60:02d}:{last % 60:02d}"
            )
        if diffs:
            lines.append(
                f"passo em minutos: mediana {median(diffs):g}, "
                f"menor {min(diffs)}, maior {max(diffs)}, distintos {steps[:6]}"
            )
    series = data.get("series")
    if not isinstance(series, list):
        lines.append("series: ausente")
        return lines
    for index, item in enumerate(series[:6]):
        if not isinstance(item, dict):
            lines.append(f"série {index}: {type(item).__name__}")
            continue
        values = item.get("data")
        raw_name = item.get("name")
        name: str = raw_name if isinstance(raw_name, str) else "-"
        if not isinstance(values, list):
            lines.append(f"série {index} ({name[:30]}): data ausente")
            continue
        filled = sum(1 for value in values if value not in (None, ""))
        positive = 0
        for value in values:
            try:
                positive += float(value) > 0
            except (TypeError, ValueError):
                continue
        lines.append(
            f"série {index} ({name[:30]}): {len(values)} valores, "
            f"{filled} preenchidos, {positive} acima de zero"
        )
    return lines


async def run_day_curve_probe(
    *,
    day: date,
    SessionFactory: async_sessionmaker[AsyncSession],
    set_platform_context: Callable[[AsyncSession], Awaitable[None]],
    build_client: Callable[..., Any],
    logger: logging.Logger,
) -> str:
    """Pede a curva do dia de cada inversor NEPViewer e devolve só a forma."""
    from mplacas.core.secret_box import secret_box_from_settings
    from mplacas.providers.accounts import ProviderAccountService

    box = secret_box_from_settings()
    async with SessionFactory() as session:
        await set_platform_context(session)
        service = ProviderAccountService(session, box)
        logins = [
            service.open(record)
            for record in await service.list_active()
            if record.provider == NEPVIEWER
        ]
    if not logins:
        raise OperatorError("no active NEPViewer connection to probe")

    out: list[str] = [f"Curva do dia {day.isoformat()} na NEPViewer"]
    for plant_index, login in enumerate(logins, start=1):
        client = build_client(NEPVIEWER, account=login.login, password=login.password)
        try:
            devices = await client.list_devices()
            out.append(f"usina {plant_index}: {len(devices)} inversor(es)")
            for device_index, device in enumerate(devices[:_MAX_DEVICES], start=1):
                try:
                    data = await client.get_day_power_curve_raw(device.serial_number, day)
                except Exception as exc:  # noqa: BLE001 — a sonda só relata
                    out.append(f"  inversor {device_index}: falhou ({type(exc).__name__})")
                    continue
                out.append(f"  inversor {device_index}:")
                out.extend(f"    {line}" for line in describe_day_curve(data))
        except Exception as exc:  # noqa: BLE001 — a sonda só relata
            logger.warning("day_curve_probe_failed", extra={"error_code": type(exc).__name__})
            out.append(f"usina {plant_index}: falhou ({type(exc).__name__})")
        finally:
            await client.aclose()
    return "\n".join(out)
