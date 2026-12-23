"""O passo "A API responde?" do vigia: repetições antes de acusar queda."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

WORKFLOW = Path(__file__).resolve().parent.parent / ".github/workflows/watchdog.yml"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="precisa de bash")


def _script() -> str:
    text = WORKFLOW.read_text(encoding="utf-8")
    match = re.search(
        r"- name: A API responde\?\n.*?        run: \|\n(.*?)\n\n      - name:", text, re.DOTALL
    )
    assert match is not None
    return textwrap.dedent(match.group(1))


def _run(tmp_path: Path, codes: list[str]) -> tuple[str, list[str]]:
    """Roda o passo com ``curl`` e ``sleep`` falsos; devolve a saída e as esperas."""
    (tmp_path / "codes").write_text("\n".join(codes) + "\n")
    fakes = {
        "curl": (
            f'head -n 1 "{tmp_path}/codes" | tr -d "\\n"\n'
            f'sed -i 1d "{tmp_path}/codes"\n'
        ),
        "sleep": f'echo "$1" >> "{tmp_path}/sleeps"\n',
    }
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in fakes.items():
        fake = bin_dir / name
        fake.write_text("#!/bin/bash\n" + body)
        fake.chmod(0o755)
    output = tmp_path / "output"
    output.touch()
    (tmp_path / "sleeps").touch()
    subprocess.run(
        ["bash", "-e", "-c", _script()],
        check=True,
        capture_output=True,
        env={
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "API_URL": "https://api.example",
            "GITHUB_OUTPUT": str(output),
        },
    )
    return output.read_text(), (tmp_path / "sleeps").read_text().split()


def test_throttled_wake_up_is_not_an_outage(tmp_path: Path) -> None:
    output, sleeps = _run(tmp_path, ["429", "429", "200"])
    assert "codigo=200" in output
    assert "problema=" not in output
    assert sleeps == ["20", "40"]


def test_healthy_api_does_not_wait(tmp_path: Path) -> None:
    output, sleeps = _run(tmp_path, ["200"])
    assert "problema=" not in output
    assert sleeps == []


@pytest.mark.parametrize("code", ["429", "503", "000"])
def test_persistent_failure_is_still_reported(tmp_path: Path, code: str) -> None:
    output, sleeps = _run(tmp_path, [code] * 4)
    assert f"problema=API respondeu HTTP {code}" in output
    assert sleeps == ["20", "40", "60"]
