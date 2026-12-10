from pathlib import Path


def test_intelligence_does_not_import_billing_persistence_models() -> None:
    intelligence = Path("src/mplacas/intelligence")

    violations = [
        str(path)
        for path in intelligence.glob("*.py")
        if "mplacas.billing.db_models" in path.read_text(encoding="utf-8")
    ]

    assert violations == []


def test_report_runtime_modules_do_not_depend_on_compatibility_facade() -> None:
    reports = Path("src/mplacas/reports")

    violations = [
        str(path)
        for path in reports.glob("*.py")
        if path.name != "service.py"
        and "mplacas.reports.service" in path.read_text(encoding="utf-8")
    ]

    assert violations == []


def test_report_core_modules_remain_focused() -> None:
    reports = Path("src/mplacas/reports")
    focused_modules = (
        "contract.py",
        "projection.py",
        "report_projection.py",
        "serialization.py",
        "service.py",
        "snapshot.py",
    )

    oversized = {
        name: len((reports / name).read_text(encoding="utf-8").splitlines())
        for name in focused_modules
        if len((reports / name).read_text(encoding="utf-8").splitlines()) > 300
    }

    assert oversized == {}


def test_outbox_modules_remain_focused() -> None:
    modules = (
        Path("src/mplacas/alerts/outbox.py"),
        Path("src/mplacas/events/outbox.py"),
    )

    oversized = {
        str(path): len(path.read_text(encoding="utf-8").splitlines())
        for path in modules
        if len(path.read_text(encoding="utf-8").splitlines()) > 300
    }

    assert oversized == {}


def test_observability_modules_remain_focused() -> None:
    modules = Path("src/mplacas/observability").glob("*.py")
    oversized = {
        str(path): len(path.read_text(encoding="utf-8").splitlines())
        for path in modules
        if len(path.read_text(encoding="utf-8").splitlines()) > 300
    }

    assert oversized == {}


def test_production_modules_stay_within_modularization_budget() -> None:
    oversized = {}
    for directory, suffixes, limit in (
        ("src/mplacas", {".py"}, 50_000),
        ("frontend/src", {".ts", ".tsx"}, 30_000),
    ):
        for path in Path(directory).rglob("*"):
            if path.suffix not in suffixes or not path.is_file():
                continue
            if ".test." in path.name or ".spec." in path.name:
                continue
            if path.stat().st_size > limit:
                oversized[str(path)] = path.stat().st_size
    assert oversized == {}


def test_job_modules_do_not_import_the_compatibility_facade() -> None:
    violations = [
        str(path)
        for path in Path("src/mplacas/jobs").glob("*.py")
        if any(
            line.startswith(("from mplacas.cloud_jobs", "import mplacas.cloud_jobs"))
            or line.startswith("from mplacas import cloud_jobs")
            for line in path.read_text(encoding="utf-8").splitlines()
        )
    ]
    assert violations == []
