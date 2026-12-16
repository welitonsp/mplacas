"""Trava contra rodada dupla do ciclo diário (job `guard` de operational-jobs.yml)."""
from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/operational-jobs.yml"


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _guard_script() -> str:
    (step,) = [s for s in _workflow()["jobs"]["guard"]["steps"] if s.get("id") == "check"]
    return step["run"]


def _epoch(local: str) -> int:
    """Instante de um horário local de São Paulo (UTC-3, sem horário de verão)."""
    result = subprocess.run(
        ["date", "-d", f"{local} -03:00", "+%s"], capture_output=True, text=True, check=True
    )
    return int(result.stdout)


def _run(
    tmp_path: Path,
    *,
    runs_body: str = "echo ''",
    jobs_body: str = "echo 1",
    target_date: str = "",
    event: str = "workflow_dispatch",
    now: str = "2026-12-16 06:08",
) -> tuple[str, str]:
    """Roda o script com um `gh` falso; devolve (saída do GITHUB_OUTPUT, stdout).

    O `gh` falso responde `runs_body` à lista de rodadas e `jobs_body` aos jobs
    de uma rodada, e anota cada chamada em gh-args.
    """
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    gh = fake_bin / "gh"
    gh.write_text(
        "#!/usr/bin/env bash\n"
        f"echo \"$@\" >> {tmp_path}/gh-args\n"
        'case "$*" in\n'
        f"  */jobs*) {jobs_body} ;;\n"
        f"  *) {runs_body} ;;\n"
        "esac\n"
    )
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    output = tmp_path / "out"
    output.touch()
    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ['PATH']}",
        "GITHUB_OUTPUT": str(output),
        "TARGET_DATE": target_date,
        "REPO": "dono/repo",
        "RUN_ID": "42",
        "EVENT_NAME": event,
        "OPERATION_TZ": "America/Sao_Paulo",
        "SCHEDULE_NOT_BEFORE": "0707",
        "NOW_EPOCH": str(_epoch(now)),
    }
    script = tmp_path / "guard.sh"
    script.write_text(_guard_script())
    result = subprocess.run(
        ["bash", str(script)], env=env, capture_output=True, text=True, check=True
    )
    return output.read_text().strip(), result.stdout


def _gh_calls(tmp_path: Path) -> str:
    calls = tmp_path / "gh-args"
    return calls.read_text() if calls.exists() else ""


def test_second_successful_cycle_of_the_day_is_skipped(tmp_path: Path) -> None:
    out, stdout = _run(tmp_path, runs_body="echo 101", jobs_body="echo 1")
    assert out == "skip=true"
    assert "já rodou" in stdout
    calls = _gh_calls(tmp_path)
    assert "status=success" in calls
    assert "created=>=" in calls
    assert "actions/runs/101/jobs" in calls
    assert 'select(.name == "daily-cycle" and .conclusion == "success")' in calls


def test_first_cycle_of_the_day_runs(tmp_path: Path) -> None:
    out, _ = _run(tmp_path, runs_body="echo ''")
    assert out == "skip=false"


def test_a_run_that_stopped_at_the_guard_does_not_count(tmp_path: Path) -> None:
    """A agenda adiantada para na trava e termina "success"; não pode bloquear o 06:07."""
    out, stdout = _run(tmp_path, runs_body="echo '101 102'", jobs_body="echo 0")
    assert out == "skip=false"
    assert "o ciclo roda" in stdout
    calls = _gh_calls(tmp_path)
    assert "actions/runs/101/jobs" in calls
    assert "actions/runs/102/jobs" in calls


def test_cycle_found_in_a_later_candidate_is_skipped(tmp_path: Path) -> None:
    jobs = 'case "$*" in *runs/102/*) echo 1 ;; *) echo 0 ;; esac'
    out, _ = _run(tmp_path, runs_body="echo '101 102'", jobs_body=jobs)
    assert out == "skip=true"


@pytest.mark.parametrize("now", ["2026-12-16 00:44", "2026-12-16 01:15", "2026-12-16 07:06"])
def test_github_schedule_before_0707_leaves_the_cycle_to_the_0607_trigger(
    tmp_path: Path, now: str
) -> None:
    out, stdout = _run(tmp_path, event="schedule", now=now, runs_body="echo ''")
    assert out == "skip=true"
    assert "disparo das 06:07" in stdout
    # Para antes de consultar a API: não depende dela.
    assert _gh_calls(tmp_path) == ""


def test_github_schedule_after_0707_is_the_fallback(tmp_path: Path) -> None:
    out, _ = _run(tmp_path, event="schedule", now="2026-12-16 07:07", runs_body="echo ''")
    assert out == "skip=false"


def test_github_schedule_after_0707_still_respects_the_cycle_already_done(tmp_path: Path) -> None:
    out, _ = _run(
        tmp_path, event="schedule", now="2026-12-16 14:30", runs_body="echo 101", jobs_body="echo 1"
    )
    assert out == "skip=true"


def test_the_0607_dispatch_is_never_held_by_the_clock(tmp_path: Path) -> None:
    out, _ = _run(tmp_path, event="workflow_dispatch", now="2026-12-16 06:07", runs_body="echo ''")
    assert out == "skip=false"


def test_manual_target_date_is_never_blocked(tmp_path: Path) -> None:
    out, _ = _run(
        tmp_path, runs_body="echo 101", target_date="2026-12-01", event="schedule",
        now="2026-12-16 01:00",
    )
    assert out == "skip=false"
    assert _gh_calls(tmp_path) == ""


@pytest.mark.parametrize(
    ("runs_body", "jobs_body"),
    [
        ("exit 1", "echo 1"),
        ("echo 'not json'", "echo 1"),
        ("echo 101", "exit 1"),
        ("echo 101", "echo 'not json'"),
    ],
)
def test_doubt_runs_the_cycle(tmp_path: Path, runs_body: str, jobs_body: str) -> None:
    out, stdout = _run(tmp_path, runs_body=runs_body, jobs_body=jobs_body)
    assert out == "skip=false"
    assert "roda mesmo assim" in stdout


def test_query_starts_at_local_midnight_and_excludes_this_run(tmp_path: Path) -> None:
    _run(tmp_path, runs_body="echo ''")
    calls = _gh_calls(tmp_path)
    # Meia-noite em São Paulo é 03:00 UTC (sem horário de verão desde 2019).
    assert "2026-12-16T03:00:00Z" in calls
    assert ".id != 42" in calls
    assert 'display_title == "ciclo diário"' in calls


def test_workflow_passes_the_event_and_the_0707_limit_to_the_guard() -> None:
    (step,) = [s for s in _workflow()["jobs"]["guard"]["steps"] if s.get("id") == "check"]
    assert step["env"]["EVENT_NAME"] == "${{ github.event_name }}"
    assert step["env"]["SCHEDULE_NOT_BEFORE"] == "0707"
    # O gancho de teste nunca é definido no workflow.
    assert "NOW_EPOCH" not in step["env"]


def test_watchdog_counts_only_runs_that_ran_the_cycle() -> None:
    """Rodada parada na trava termina "success"; o vigia não pode tomá-la por ciclo."""
    texto = (ROOT / ".github/workflows/watchdog.yml").read_text(encoding="utf-8")
    assert 'select(.name == "daily-cycle" and .conclusion == "success")' in texto


def test_workflow_wires_the_guard_fail_open() -> None:
    workflow = _workflow()
    guard = workflow["jobs"]["guard"]
    cycle = workflow["jobs"]["daily-cycle"]

    # O nome precisa casar com o filtro do script.
    assert "'ciclo diário'" in workflow["run-name"]
    assert cycle["needs"] == "guard"
    # Falha da trava não pula a coleta: só "skip == true" pula.
    assert cycle["if"] == "${{ !cancelled() && needs.guard.outputs.skip != 'true' }}"
    # A trava só lê; nenhum segredo chega nela.
    assert guard["permissions"] == {"contents": "read", "actions": "read"}
    assert "secrets." not in str(guard)
    # Sem checkout: a trava não roda código do repositório.
    assert not any("uses" in step for step in guard["steps"])
