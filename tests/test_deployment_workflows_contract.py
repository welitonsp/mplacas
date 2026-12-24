from __future__ import annotations

import re
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


def test_operational_workflow_runs_from_src_with_runtime_lock() -> None:
    workflow = (ROOT / ".github/workflows/operational-jobs.yml").read_text(encoding="utf-8")

    assert "PYTHONPATH: ${{ github.workspace }}/src" in workflow
    assert "pip install --require-hashes -r requirements.lock" in workflow
    assert "pip install --no-deps --no-build-isolation -e ." not in workflow
    assert "smoke --operational" in workflow


def test_migration_workflow_runs_from_src_with_runtime_lock() -> None:
    workflow = (ROOT / ".github/workflows/migrate.yml").read_text(encoding="utf-8")

    assert "PYTHONPATH: ${{ github.workspace }}/src" in workflow
    assert "pip install --require-hashes -r requirements.lock" in workflow
    assert "pip install --no-deps --no-build-isolation -e ." not in workflow


def test_render_requires_manual_promotion_and_keeps_runtime_secrets_out_of_git() -> None:
    blueprint = (ROOT / "render.yaml").read_text(encoding="utf-8")

    assert yaml.safe_load(blueprint)["services"][0]["autoDeployTrigger"] == "off"
    for name in (
        "MPLACAS_DATABASE_URL",
        "MPLACAS_OPERATIONS_API_KEY",
        "MPLACAS_JWT_SECRET",
        "MPLACAS_TELEGRAM_BOT_TOKEN",
        "MPLACAS_TELEGRAM_WEBHOOK_SECRET",
        "MPLACAS_TELEGRAM_ALERT_CHAT_ID",
        "MPLACAS_PROVIDER_SECRET_KEYS",
        "MPLACAS_PROXY_SHARED_SECRET",
    ):
        pattern = rf"- key: {name}[^\n]*\n\s+sync: false"
        assert re.search(pattern, blueprint)


def _operational_steps() -> list[dict]:
    workflow = yaml.safe_load(
        (ROOT / ".github/workflows/operational-jobs.yml").read_text(encoding="utf-8")
    )
    return workflow["jobs"]["daily-cycle"]["steps"]


def test_secrets_never_reach_the_dependency_install_step() -> None:
    """Segredo no `env` do job vaza para o `pip install`, que roda codigo de terceiros."""
    workflow = yaml.safe_load(
        (ROOT / ".github/workflows/operational-jobs.yml").read_text(encoding="utf-8")
    )
    job_env = workflow["jobs"]["daily-cycle"].get("env", {})

    assert [key for key, value in job_env.items() if "secrets." in str(value)] == []

    for step in _operational_steps():
        if "pip install" in str(step.get("run", "")):
            assert "secrets." not in str(step.get("env", {}))


def test_data_collection_is_not_blocked_by_alert_only_configuration() -> None:
    """Variavel so do digest ausente nao pode custar a telemetria irrecuperavel do dia."""
    gates = {
        step["run"].split("cloud_jobs")[1].strip().split()[0]: str(step.get("if", ""))
        for step in _operational_steps()
        if "cloud_jobs" in str(step.get("run", ""))
    }

    for command in ("collect", "drain-collection", "daily-pipeline", "retention"):
        assert "steps.smoke.outcome" in gates[command]
        assert "smoke_operational" not in gates[command]

    for command in ("dispatch-outbox", "daily-digest"):
        assert "steps.smoke_operational.outcome" in gates[command]


def test_schedule_pins_the_operation_timezone_explicitly() -> None:
    """Cron do GitHub e UTC por padrao; sem timezone o ciclo roda 3h antes do previsto."""
    workflow = yaml.safe_load(
        (ROOT / ".github/workflows/operational-jobs.yml").read_text(encoding="utf-8")
    )
    schedule = workflow[True]["schedule"][0]

    assert schedule["timezone"] == "America/Sao_Paulo"


def test_watchdog_observes_both_failure_modes_without_burning_the_free_tier() -> None:
    """Vigia externo (auditoria 2026-08-26, A-04/A-05).

    Cobre os dois modos de falha, que são diferentes: a API cai por ERRO, e o
    ciclo operacional falha por AUSÊNCIA — um ciclo que nunca roda não gera
    notificação nenhuma.

    A frequência é parte do contrato, não detalhe: cada verificação acorda o
    serviço no Render, cujo plano free dá 750 h/mês contra ~730 h que o mês tem.
    Um intervalo curto manteria o serviço acordado o mês inteiro e estouraria a
    franquia — o mesmo tipo de erro que estourou a cota do Neon em 2026-08-21.
    """
    workflow = yaml.safe_load(
        (ROOT / ".github/workflows/watchdog.yml").read_text(encoding="utf-8")
    )
    texto = (ROOT / ".github/workflows/watchdog.yml").read_text(encoding="utf-8")

    assert workflow[True]["schedule"][0]["cron"] == "23 */6 * * *"
    assert "/health" in texto
    assert "operational-jobs.yml" in texto
    # Sem a porta de entrada, o vigia alertaria a cada 6 h enquanto VITE_API_URL
    # ainda apontar para o Google Cloud, antes do deploy no Render.
    assert "vigia inativo" in texto
    assert "grep -q" in texto
    # Somente leitura: um vigia não precisa de permissão de escrita.
    assert workflow["permissions"] == {"contents": "read", "actions": "read"}


def test_backfill_e_manual_compartilha_lock_e_nao_entrega_alerta() -> None:
    """Recuperação de dias não coletados (backfill).

    Três invariantes, cada uma correspondendo a um jeito conhecido de causar
    dano com este workflow:

    1. Só manual. Backfill agendado seria consumo recorrente contra o provedor
       e contra o banco, contrariando docs/POLITICA_CUSTO_ZERO.md.
    2. Mesmo grupo de concorrência do ciclo diário. Os dois escrevendo ao mesmo
       tempo disputariam os locks por usina/data.
    3. Não executa `dispatch-outbox` nem `daily-digest`. O pipeline enfileira um
       alerta por dia processado; entregar em massa durante o backfill inunda o
       Telegram com eventos históricos.
    """
    caminho = ROOT / ".github/workflows/backfill.yml"
    workflow = yaml.safe_load(caminho.read_text(encoding="utf-8"))
    texto = caminho.read_text(encoding="utf-8")

    gatilhos = workflow[True]
    assert "workflow_dispatch" in gatilhos
    assert "schedule" not in gatilhos

    assert workflow["concurrency"]["group"] == "operational-jobs"

    # Verificar os COMANDOS, não o texto: o cabeçalho do arquivo cita os dois
    # justamente para explicar por que não os executa.
    comandos = " ".join(
        etapa.get("run", "") for etapa in workflow["jobs"]["recuperar"]["steps"]
    )
    assert "cloud_jobs dispatch-outbox" not in comandos
    assert "cloud_jobs daily-digest" not in comandos
    assert "cloud_jobs collect" in comandos
    assert "cloud_jobs daily-pipeline" in comandos

    # Teto de dias: um ano digitado errado viraria centenas de execuções.
    assert "MAXIMO_DIAS" in texto


def test_telegram_token_reaches_every_step_that_needs_it() -> None:
    """Fecha a classe de bug do run 35872372368 (ciclo diário falhando desde 13/09).

    `daily-pipeline` levanta ``RuntimeError("Telegram alert delivery must be
    configured for daily pipeline")`` em `cloud_jobs.py` quando o token está
    ausente — mesmo com `MPLACAS_TELEGRAM_ALERT_CHAT_ID` presente no `env` do
    job, o `env` do passo em si não tinha `MPLACAS_TELEGRAM_BOT_TOKEN`. O
    `operational-watchdog` então acusava "latest daily pipeline execution is
    delayed beyond 26 hours", todo dia.

    Qualquer passo, em qualquer um dos dois workflows, que rode
    `daily-pipeline`, `dispatch-outbox` ou `daily-digest` — os três comandos
    cujo caminho de código exige Telegram configurado — precisa do token no
    `env` do PRÓPRIO passo. `env` do job não basta: um passo sem o segredo no
    seu bloco simplesmente não o enxerga.
    """
    comandos_que_exigem_telegram = ("daily-pipeline", "dispatch-outbox", "daily-digest")

    for caminho in (
        ROOT / ".github/workflows/operational-jobs.yml",
        ROOT / ".github/workflows/backfill.yml",
    ):
        workflow = yaml.safe_load(caminho.read_text(encoding="utf-8"))
        for job_name, job in workflow["jobs"].items():
            for step in job.get("steps", []):
                run = str(step.get("run", ""))
                if not any(f"cloud_jobs {cmd}" in run for cmd in comandos_que_exigem_telegram):
                    continue
                step_env = step.get("env") or {}
                assert "MPLACAS_TELEGRAM_BOT_TOKEN" in step_env, (
                    f"{caminho.name}: job '{job_name}', passo "
                    f"'{step.get('name', '?')}' roda cloud_jobs sem "
                    "MPLACAS_TELEGRAM_BOT_TOKEN no env do passo"
                )


def test_climate_history_workflow_is_guarded_and_alert_free() -> None:
    workflow = (ROOT / ".github/workflows/climate-history.yml").read_text(encoding="utf-8")

    assert "workflow_dispatch" in workflow
    assert 'Digite exatamente CLIMA' in workflow
    assert "group: operational-jobs" in workflow
    assert "collect-climate" in workflow
    # Settings recusa subir em produção sem a chave de operações.
    assert "MPLACAS_OPERATIONS_API_KEY: ${{ secrets.MPLACAS_OPERATIONS_API_KEY }}" in workflow
    # Sem análise nem alerta: nenhum segredo de Telegram ou do provedor solar.
    assert "TELEGRAM" not in workflow
    assert "NEP_PASSWORD" not in workflow
    # E-06: o recálculo das análises é opcional e só roda quando pedido.
    assert "recalcular_analises" in workflow
    assert "if: ${{ inputs.recalcular_analises }}" in workflow
    assert "recalculate-analyses" in workflow


def test_cloud_jobs_exposes_collect_climate_command() -> None:
    from mplacas.cloud_jobs import _build_parser

    args = _build_parser().parse_args(
        ["collect-climate", "--start-date", "2024-08-15", "--end-date", "2026-05-17"]
    )
    assert args.start_date == "2024-08-15"
    assert args.handler.__name__ == "_handle_collect_climate"


# Production runtime is explicitly promoted after schema and API validation.
# Keep the workflow pins and this contract in sync; candidate CI stays on HEAD.
_STABLE_PRODUCTION_REF = "d850097880c885992c2f91975e1c0abef66b3bcb"
_PINNED_PRODUCTION_WORKFLOWS = {
    "backfill.yml", "climate-history.yml", "import-tariffs.yml",
    "nep-day-curve-probe.yml", "operational-jobs.yml", "provider-accounts.yml",
    "purge-discontinued-plants.yml",
}


def test_production_database_workflows_pin_promoted_release() -> None:
    workflows = ROOT / ".github" / "workflows"
    direct_production = {
        path.name for path in workflows.glob("*.yml")
        if "secrets.MPLACAS_DATABASE_URL" in path.read_text(encoding="utf-8")
    }
    assert direct_production == _PINNED_PRODUCTION_WORKFLOWS
    for name in direct_production:
        workflow = yaml.safe_load((workflows / name).read_text(encoding="utf-8"))
        checkouts = [
            step for job in workflow["jobs"].values() for step in job.get("steps", [])
            if str(step.get("uses", "")).startswith("actions/checkout@")
        ]
        assert len(checkouts) == 1, name
        expected = _STABLE_PRODUCTION_REF
        if name == "import-tariffs.yml":
            expected = (
                "${{ github.event_name == 'pull_request' && github.sha || '"
                + _STABLE_PRODUCTION_REF + "' }}"
            )
        assert checkouts[0]["with"]["ref"] == expected, name


def test_migration_is_manual_and_candidate_ci_is_not_pinned() -> None:
    workflows = ROOT / ".github" / "workflows"
    migrate = yaml.safe_load((workflows / "migrate.yml").read_text(encoding="utf-8"))
    assert set(migrate[True]) == {"workflow_dispatch"}
    assert _STABLE_PRODUCTION_REF not in (workflows / "migrate.yml").read_text(encoding="utf-8")
    ci = (workflows / "ci.yml").read_text(encoding="utf-8")
    assert _STABLE_PRODUCTION_REF not in ci
    assert "alembic upgrade head" in ci
