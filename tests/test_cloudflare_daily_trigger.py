"""Contrato do Worker que dispara o ciclo diário (infra/cloudflare/disparo-ciclo-diario)."""

from __future__ import annotations

import json
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKER_DIR = ROOT / "infra" / "cloudflare" / "disparo-ciclo-diario"
WORKER_MODULE = WORKER_DIR / "src" / "index.js"


def test_wrangler_config_is_schedule_only_at_0607_brt() -> None:
    config = tomllib.loads((WORKER_DIR / "wrangler.toml").read_text(encoding="utf-8"))
    assert config["main"] == "src/index.js"
    # 09:07 UTC = 06:07 em Brasília, mesmo minuto do cron do workflow.
    assert config["triggers"]["crons"] == ["7 9 * * *"]
    # Nenhuma URL pública: o Worker só reage à agenda.
    assert config["workers_dev"] is False
    assert config["preview_urls"] is False
    # O token nunca fica no arquivo.
    assert "vars" not in config
    assert "GITHUB_DISPATCH_TOKEN" not in json.dumps(config)


def test_worker_has_no_http_route() -> None:
    source = WORKER_MODULE.read_text(encoding="utf-8")
    assert "async scheduled(" in source
    assert "fetch(request" not in source
    assert "async fetch(" not in source


def _run_node(script: str) -> dict[str, object]:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node não disponível")
    completed = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return json.loads(completed.stdout.strip().splitlines()[-1])


_HARNESS = """
import {{ dispatchDailyCycle }} from {module};
const calls = [];
const fakeFetch = async (url, init) => {{
  calls.push({{ url, init }});
  return {{ status: {status}, text: async () => "detalhe do github" }};
}};
let error = null;
let result = null;
try {{
  result = await dispatchDailyCycle({env}, fakeFetch);
}} catch (e) {{
  error = String(e.message);
}}
console.log(JSON.stringify({{ calls, error, result }}));
"""


def _harness(*, status: int, env: dict[str, str]) -> dict[str, object]:
    return _run_node(
        _HARNESS.format(
            module=json.dumps(WORKER_MODULE.as_uri()),
            status=status,
            env=json.dumps(env),
        )
    )


def test_dispatch_posts_to_operational_jobs_on_main() -> None:
    out = _harness(status=204, env={"GITHUB_DISPATCH_TOKEN": "token-falso"})
    assert out["error"] is None
    assert out["result"] == 204
    calls = out["calls"]
    assert isinstance(calls, list) and len(calls) == 1
    call = calls[0]
    assert call["url"] == (
        "https://api.github.com/repos/welitonsp/mplacas/actions/workflows/"
        "operational-jobs.yml/dispatches"
    )
    init = call["init"]
    assert init["method"] == "POST"
    assert init["headers"]["Authorization"] == "Bearer token-falso"
    assert init["headers"]["Accept"] == "application/vnd.github+json"
    # Sem target_date: a rodada passa pela trava do dia.
    assert json.loads(init["body"]) == {"ref": "main"}


def test_dispatch_fails_loudly_on_github_error_without_leaking_token() -> None:
    out = _harness(status=403, env={"GITHUB_DISPATCH_TOKEN": "token-falso"})
    assert out["error"] is not None
    assert "403" in str(out["error"])
    assert "token-falso" not in str(out["error"])


def test_dispatch_refuses_to_run_without_token() -> None:
    out = _harness(status=204, env={})
    assert out["calls"] == []
    assert "GITHUB_DISPATCH_TOKEN ausente" in str(out["error"])


def test_deploy_workflow_is_manual_main_only_and_never_touches_the_dispatch_token() -> None:
    import yaml

    path = ROOT / ".github" / "workflows" / "deploy-daily-trigger.yml"
    text = path.read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    assert set(workflow[True]) == {"workflow_dispatch"}
    assert workflow["permissions"] == {"contents": "read"}
    job = workflow["jobs"]["deploy"]
    assert job["if"] == "github.ref == 'refs/heads/main'"
    assert "GITHUB_DISPATCH_TOKEN" not in text.replace(
        "O segredo GITHUB_DISPATCH_TOKEN fica", ""
    )
    assert "secrets.MPLACAS_DATABASE_URL" not in text
    assert "wrangler deploy --config ../infra/cloudflare/disparo-ciclo-diario/wrangler.toml" in text


def test_daily_cycle_guard_is_wired_before_the_worker_can_be_enabled() -> None:
    """O Worker vira um segundo agendador; sem a trava, o GitHub repetiria o ciclo."""
    import yaml

    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "operational-jobs.yml").read_text(encoding="utf-8")
    )
    jobs = workflow["jobs"]
    assert "guard" in jobs
    assert jobs["daily-cycle"]["needs"] == "guard"
    assert "needs.guard.outputs.skip != 'true'" in jobs["daily-cycle"]["if"]


def test_deploy_workflow_blocks_publication_without_the_guard() -> None:
    import re

    text = (ROOT / ".github" / "workflows" / "deploy-daily-trigger.yml").read_text(encoding="utf-8")
    assert "Exigir a trava contra rodada dupla" in text
    workflows = ROOT / ".github" / "workflows"
    operational = (workflows / "operational-jobs.yml").read_text(encoding="utf-8")
    # Os mesmos padrões do passo de publicação precisam casar com o workflow atual.
    assert re.search(r"^  guard:", operational, re.M)
    assert re.search(r"^    needs: guard$", operational, re.M)
