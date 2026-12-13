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


def _run(tmp_path: Path, *, gh_body: str, target_date: str = "") -> tuple[str, str]:
    """Roda o script com um `gh` falso; devolve (saída do GITHUB_OUTPUT, stdout)."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    gh = fake_bin / "gh"
    gh.write_text(f"#!/usr/bin/env bash\necho \"$@\" > {tmp_path}/gh-args\n{gh_body}\n")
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
        "OPERATION_TZ": "America/Sao_Paulo",
    }
    script = tmp_path / "guard.sh"
    script.write_text(_guard_script())
    result = subprocess.run(
        ["bash", str(script)], env=env, capture_output=True, text=True, check=True
    )
    return output.read_text().strip(), result.stdout


def test_second_successful_cycle_of_the_day_is_skipped(tmp_path: Path) -> None:
    out, stdout = _run(tmp_path, gh_body="echo 1")
    assert out == "skip=true"
    assert "já rodou" in stdout
    args = (tmp_path / "gh-args").read_text()
    assert "status=success" in args
    assert "created=>=" in args


def test_first_cycle_of_the_day_runs(tmp_path: Path) -> None:
    out, _ = _run(tmp_path, gh_body="echo 0")
    assert out == "skip=false"


def test_manual_target_date_is_never_blocked(tmp_path: Path) -> None:
    out, _ = _run(tmp_path, gh_body="echo 5", target_date="2026-12-01")
    assert out == "skip=false"
    assert not (tmp_path / "gh-args").exists()


@pytest.mark.parametrize("gh_body", ["exit 1", "echo 'not json'"])
def test_doubt_runs_the_cycle(tmp_path: Path, gh_body: str) -> None:
    out, stdout = _run(tmp_path, gh_body=gh_body)
    assert out == "skip=false"
    assert "roda mesmo assim" in stdout


def test_query_starts_at_local_midnight_and_excludes_this_run(tmp_path: Path) -> None:
    _run(tmp_path, gh_body="echo 0")
    args = (tmp_path / "gh-args").read_text()
    # Meia-noite em São Paulo é 03:00 UTC (sem horário de verão desde 2019).
    assert "T03:00:00Z" in args
    assert ".id != 42" in args
    assert 'display_title == "ciclo diário"' in args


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
