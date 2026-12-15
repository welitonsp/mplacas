"""Frases do diário de manutenção para o Telegram (texto simples, sem HTML)."""

from __future__ import annotations

from mplacas.maintenance.effect import (
    NORMAL_VARIATION_PERCENT,
    STATUS_IMPROVED,
    STATUS_WAITING,
    STATUS_WITHIN_NORMAL,
    STATUS_WORSENED,
    MaintenanceEffect,
)
from mplacas.maintenance.service import MaintenanceEntry
from mplacas.messaging.format import format_date, format_percent, format_short_date

COMMANDS_HELP = (
    "/limpeza — registra uma limpeza das placas\n"
    "/visita — registra uma visita técnica\n"
    "/manutencao — registra outra manutenção\n"
    "/manutencoes — mostra as últimas e o efeito de cada uma\n"
    "/desfazer — apaga a última manutenção registrada\n"
    "Sem data vale hoje. Exemplo: /limpeza 10/12 lavou só com água"
)


def effect_sentence(effect: MaintenanceEffect) -> str:
    """O efeito numa frase, do jeito que vai para o dono da usina."""
    if effect.status == STATUS_WAITING:
        assert effect.complete_on is not None
        return (
            f"O resultado sai depois de {format_short_date(effect.complete_on)}: aí eu comparo "
            "a semana depois com as duas semanas antes, já descontando o sol de cada dia."
        )
    if effect.change_percent is None:
        return "Faltaram dias com leitura completa para medir o efeito."
    size = format_percent(abs(effect.change_percent))
    normal = format_percent(NORMAL_VARIATION_PERCENT)
    if effect.status == STATUS_IMPROVED:
        return (
            f"Na semana depois, a usina aproveitou o sol {size} melhor que nas duas semanas antes."
        )
    if effect.status == STATUS_WORSENED:
        return (
            f"Na semana depois, a usina aproveitou o sol {size} pior que nas duas "
            "semanas antes. Vale conferir se algo ficou desligado ou fora do lugar."
        )
    assert effect.status == STATUS_WITHIN_NORMAL
    if effect.change_percent == 0:
        direction = "ficou igual"
    elif effect.change_percent > 0:
        direction = f"subiu {size}"
    else:
        direction = f"caiu {size}"
    return (
        f"Na semana depois, o aproveitamento do sol {direction}. O tempo sozinho "
        f"costuma mudar até {normal}, então não dá para dizer que a manutenção mudou a "
        "produção."
    )


def entry_heading(entry: MaintenanceEntry) -> str:
    heading = f"{entry.label} de {format_date(entry.occurred_on)}"
    if entry.note:
        heading += f" ({entry.note})"
    return heading


def recorded_message(entry: MaintenanceEntry) -> str:
    return f"{entry_heading(entry)} registrada.\n\n{effect_sentence(entry.effect)}"


def list_message(entries: list[MaintenanceEntry]) -> str:
    if not entries:
        return f"Nenhuma manutenção registrada ainda.\n\n{COMMANDS_HELP}"
    blocks = [f"{entry_heading(entry)}: {effect_sentence(entry.effect)}" for entry in entries]
    return "Últimas manutenções:\n\n" + "\n\n".join(blocks)
