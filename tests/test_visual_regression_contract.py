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
    assert "permissions" not in job  # write scope never reaches the comparison job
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
    assert "PLAYWRIGHT_JSON_OUTPUT_NAME=e2e/base-report.json" in reference["run"]
    assert "--update-snapshots=none" in compare["run"]
    assert "--update-snapshots=all" not in compare["run"]
    assert "eq 16" in reference["run"]
    require = next(step for step in steps if step.get("name") == "Require every candidate capture")
    assert "eq 16" in require["run"] and "continue-on-error" not in require


APPROVAL_LABEL = "visual-change-approved"


def _workflow() -> dict:
    return yaml.safe_load(
        (ROOT / ".github/workflows/visual-regression.yml").read_text(encoding="utf-8")
    )


def test_visual_approval_label_reruns_check_and_counts_only_on_its_own_event() -> None:
    workflow = _workflow()
    types = set(workflow[True]["pull_request"]["types"])
    assert {"opened", "synchronize", "reopened", "labeled", "unlabeled"} <= types
    job = workflow["jobs"]["visual-regression"]
    # The required check must always run: a skipped required job counts as passing.
    assert "if" not in job
    steps = job["steps"]
    compare = next(step for step in steps if step.get("name", "").startswith("Compare candidate"))
    assert compare["id"] == "compare"
    assert compare.get("continue-on-error") is True
    assert "--reporter=line,json" in compare["run"]
    decision = next(step for step in steps if step.get("name") == "Visual decision")
    assert steps.index(compare) < steps.index(decision)
    assert "continue-on-error" not in decision
    env = decision["env"]
    assert "github.event.action == 'labeled'" in env["LABELED_APPROVAL"]
    assert f"github.event.label.name == '{APPROVAL_LABEL}'" in env["LABELED_APPROVAL"]
    # A label merely present on the PR must never approve.
    assert "pull_request.labels" not in str(env)
    assert env["EVENT_HEAD_SHA"] == "${{ github.event.pull_request.head.sha }}"
    assert env["COMPARE_OUTCOME"] == "${{ steps.compare.outcome }}"
    assert '[ "$compared_head" = "$EVENT_HEAD_SHA" ]' in decision["run"]
    assert '"$COMPARE_OUTCOME" e2e/base-report.json' in decision["run"]
    assert "scripts/visual-decision.mjs" in decision["run"]
    upload = next(step for step in steps if step.get("name") == "Upload visual evidence")
    assert upload["if"] == "always()"


def test_stale_visual_label_is_removed_with_minimal_write_scope() -> None:
    reset = _workflow()["jobs"]["reset-visual-approval"]
    assert "'synchronize'" in reset["if"] and "'reopened'" in reset["if"]
    assert APPROVAL_LABEL in reset["if"]
    assert reset["permissions"] == {"pull-requests": "write"}
    (step,) = reset["steps"]
    assert "-X DELETE" in step["run"] and APPROVAL_LABEL in step["run"]
    assert "uses" not in step  # no third-party code runs with write scope


def test_capture_harness_fixes_clock_and_checks_pixel_differences() -> None:
    source = (ROOT / "frontend/e2e/screenshots.spec.ts").read_text(encoding="utf-8")
    assert "page.clock.setFixedTime" in source
    assert "toHaveScreenshot" in source
    assert "MPLACAS_VISUAL_COMPARE" in source
    assert "maxDiffPixelRatio: 0.001" in source
    assert "threshold: 0.15" in source
