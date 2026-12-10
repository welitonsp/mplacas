"""Exercise the coverage gate without relying on its own coverage metrics."""

from __future__ import annotations

import runpy
from pathlib import Path

import pytest

CHECK = runpy.run_path("scripts/check_risk_coverage.py")["check"]
NAME = "src/mplacas/auth/router.py"


def _report(*, lines: int = 80, branches: int = 12, branch_data: bool = True) -> dict:
    return {
        "meta": {"branch_coverage": branch_data},
        "files": {
            NAME: {
                "summary": {
                    "num_statements": 100,
                    "covered_lines": lines,
                    "num_branches": 20,
                    "covered_branches": branches,
                },
            },
        },
    }


@pytest.mark.parametrize(
    ("lines", "branches", "expected"),
    [(80, 12, []), (74, 12, ["line"]), (80, 11, ["branch"]), (74, 11, ["line", "branch"])],
)
def test_gate_checks_each_metric(tmp_path: Path, lines, branches, expected) -> None:
    source = tmp_path / NAME
    source.parent.mkdir(parents=True)
    source.write_text("pass\n", encoding="utf-8")
    failures = CHECK(_report(lines=lines, branches=branches), tmp_path, {"auth": (75, 60)})
    assert len(failures) == len(expected)
    for message, metric in zip(failures, expected, strict=True):
        assert metric in message


def test_gate_refuses_missing_source_file(tmp_path: Path) -> None:
    source = tmp_path / NAME
    source.parent.mkdir(parents=True)
    source.write_text("pass\n", encoding="utf-8")
    (source.parent / "untested.py").write_text("pass\n", encoding="utf-8")
    failures = CHECK(_report(), tmp_path, {"auth": (75, 60)})
    assert len(failures) == 1
    assert "untested.py" in failures[0]


def test_gate_refuses_report_without_branches(tmp_path: Path) -> None:
    failures = CHECK(_report(branch_data=False), tmp_path, {"auth": (75, 60)})
    assert failures == ["Branch coverage data is required"]
