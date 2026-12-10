"""Fail CI if critical modules lack line or branch coverage (MPL-010)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "mplacas"
# Initial floors, to be tightened after the first measured baseline.
FLOORS = {
    "auth": (75, 60),
    "credentials": (75, 60),
    "billing": (75, 60),
    "intelligence": (75, 60),
    "core/jwt.py": (75, 60),
    "core/security.py": (75, 60),
    "core/tenancy.py": (75, 60),
}


def check(report: dict[str, Any], root: Path, floors: dict[str, tuple[int, int]]) -> list[str]:
    if report.get("meta", {}).get("branch_coverage") is not True:
        return ["Branch coverage data is required"]
    files = {
        (root / name).resolve(): data["summary"]
        for name, data in report["files"].items()
    }
    failures = []
    for scope, (line_floor, branch_floor) in floors.items():
        path = root / "src" / "mplacas" / scope
        expected = [path] if path.is_file() else sorted(path.rglob("*.py"))
        if not expected:
            failures.append(f"{scope}: no source files")
            continue
        missing = [file for file in expected if file.resolve() not in files]
        if missing:
            failures.append(f"{scope}: missing coverage for {', '.join(p.name for p in missing)}")
            continue
        summaries = [files[file.resolve()] for file in expected]
        statements = sum(item["num_statements"] for item in summaries)
        covered = sum(item["covered_lines"] for item in summaries)
        branches = sum(item["num_branches"] for item in summaries)
        covered_branches = sum(item["covered_branches"] for item in summaries)
        if statements <= 0:
            failures.append(f"{scope}: no executable statements measured")
            continue
        line_percent = 100 * covered / statements
        branch_percent = 100 * covered_branches / branches if branches else None
        branch_text = f"{branch_percent:.2f}%" if branch_percent is not None else "n/a"
        print(f"{scope}: lines {line_percent:.2f}% / branches {branch_text}")
        if covered * 100 < line_floor * statements:
            failures.append(f"{scope}: line coverage below {line_floor}%")
        if branches and covered_branches * 100 < branch_floor * branches:
            failures.append(f"{scope}: branch coverage below {branch_floor}%")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    report = json.loads(args.report.read_text(encoding="utf-8"))
    failures = check(report, ROOT, FLOORS)
    for failure in failures:
        print(f"FAIL: {failure}")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
