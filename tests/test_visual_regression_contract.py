from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_visual_comparison_uses_exact_base_and_never_updates_candidate() -> None:
    workflow = yaml.safe_load(
        (ROOT / ".github/workflows/visual-regression.yml").read_text(encoding="utf-8")
    )
    assert set(workflow[True]) == {"pull_request"}
    assert workflow["permissions"] == {"contents": "read"}
    job = workflow["jobs"]["visual-regression"]
    steps = job["steps"]
    base = next(step for step in steps if step.get("name") == "Checkout exact approved base")
    assert base["with"]["ref"] == "${{ github.event.pull_request.base.sha }}"
    reference = next(
        step for step in steps if step.get("name", "").startswith("Generate reference")
    )
    compare = next(step for step in steps if step.get("name", "").startswith("Compare candidate"))
    assert steps.index(reference) < steps.index(compare)
    assert "cp -a ../visual-base/frontend/dist dist" in reference["run"]
    assert "--update-snapshots=all" in reference["run"]
    assert "--update-snapshots=none" in compare["run"]
    assert "--update-snapshots=all" not in compare["run"]
    assert "eq 16" in reference["run"] and "eq 16" in compare["run"]


def test_capture_harness_fixes_clock_and_checks_pixel_differences() -> None:
    source = (ROOT / "frontend/e2e/screenshots.spec.ts").read_text(encoding="utf-8")
    assert "page.clock.setFixedTime" in source
    assert "toHaveScreenshot" in source
    assert "maxDiffPixelRatio: 0.001" in source
    assert "threshold: 0.15" in source
