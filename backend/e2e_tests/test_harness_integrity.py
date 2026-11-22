"""Pre-M4/M6 E2E test harness integrity, AST, isolation, and coverage checks."""

from __future__ import annotations

import ast
import py_compile
import re
from pathlib import Path

import pytest

E2E_DIR = Path(__file__).resolve().parent
EXPECTED_FILES = (
    "conftest.py",
    "test_harness_integrity.py",
    "test_e2e_tier1_features.py",
    "test_e2e_tier2_boundaries.py",
    "test_e2e_tier3_combinations.py",
    "test_e2e_tier4_workflows.py",
)
TIER_FILE_MARKERS = {
    "test_harness_integrity.py": "harness",
    "test_e2e_tier1_features.py": "tier1",
    "test_e2e_tier2_boundaries.py": "tier2",
    "test_e2e_tier3_combinations.py": "tier3",
    "test_e2e_tier4_workflows.py": "tier4",
}
AREA_PATTERN = re.compile(r"^test_t1_(area\d{2})_")


def _iter_decorator_names(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    names: list[str] = []
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Attribute):
            names.append(target.attr)
        elif isinstance(target, ast.Name):
            names.append(target.id)
    return names


def _has_asyncio_session_marker(node: ast.AsyncFunctionDef) -> bool:
    for dec in node.decorator_list:
        if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.func.attr == "asyncio":
            for kw in dec.keywords:
                if (
                    kw.arg == "loop_scope"
                    and isinstance(kw.value, ast.Constant)
                    and kw.value.value == "session"
                ):
                    return True
    return False


@pytest.mark.harness
def test_harness_isolation_no_init_or_pytest_ini() -> None:
    """e2e_tests/ must omit __init__.py and pytest.ini so pytest tests/ stays isolated."""
    assert not (E2E_DIR / "__init__.py").exists(), "e2e_tests/__init__.py must not exist"
    assert not (E2E_DIR / "pytest.ini").exists(), "e2e_tests/pytest.ini must not exist"
    for filename in EXPECTED_FILES:
        assert (E2E_DIR / filename).is_file(), f"Missing E2E suite file: {filename}"


@pytest.mark.harness
def test_harness_py_compile_all_files() -> None:
    """Every file in backend/e2e_tests/ must compile cleanly via py_compile."""
    for filename in EXPECTED_FILES:
        py_compile.compile(str(E2E_DIR / filename), doraise=True)


@pytest.mark.harness
def test_harness_zero_top_level_app_or_scripts_imports() -> None:
    """All E2E files must keep app.* and scripts.* imports lazy inside functions/fixtures."""
    forbidden_prefixes = ("app", "scripts")
    for filename in EXPECTED_FILES:
        tree = ast.parse((E2E_DIR / filename).read_text(encoding="utf-8"), filename=filename)
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root not in forbidden_prefixes, (
                        f"{filename}:{node.lineno} has forbidden top-level import '{alias.name}'"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                assert root not in forbidden_prefixes, (
                    f"{filename}:{node.lineno} has forbidden top-level import from '{node.module}'"
                )


@pytest.mark.harness
def test_harness_opaque_box_zero_private_app_imports() -> None:
    """Opaque-box rule: never import private '_' symbols from app.* or scripts.* anywhere."""
    for filename in EXPECTED_FILES:
        tree = ast.parse((E2E_DIR / filename).read_text(encoding="utf-8"), filename=filename)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                if root in ("app", "scripts"):
                    for part in node.module.split("."):
                        assert not part.startswith("_"), (
                            f"{filename}:{node.lineno} imports private module '{node.module}'"
                        )
                    for alias in node.names:
                        assert not alias.name.startswith("_"), (
                            f"{filename}:{node.lineno} imports private symbol '{alias.name}' from '{node.module}'"
                        )


@pytest.mark.harness
def test_harness_tier_markers_and_asyncio_loop_scope() -> None:
    """Every test function must carry its tier marker, and async tests must set loop_scope='session'."""
    for filename, expected_marker in TIER_FILE_MARKERS.items():
        tree = ast.parse((E2E_DIR / filename).read_text(encoding="utf-8"), filename=filename)
        test_nodes = [
            n
            for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")
        ]
        assert test_nodes, f"{filename} contains no test functions"
        for node in test_nodes:
            decs = _iter_decorator_names(node)
            assert expected_marker in decs, (
                f"{filename}:{node.lineno} {node.name} missing @pytest.mark.{expected_marker}"
            )
            if isinstance(node, ast.AsyncFunctionDef):
                assert _has_asyncio_session_marker(node), (
                    f"{filename}:{node.lineno} {node.name} missing @pytest.mark.asyncio(loop_scope='session')"
                )


@pytest.mark.harness
def test_harness_zero_non_pg_only_skips() -> None:
    """No runtime test file may call pytest.skip; only conftest.py may skip @pytest.mark.pg_only."""
    for filename in TIER_FILE_MARKERS:
        tree = ast.parse((E2E_DIR / filename).read_text(encoding="utf-8"), filename=filename)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Attribute) and func.attr == "skip":
                    if isinstance(func.value, ast.Name) and func.value.id == "pytest":
                        raise AssertionError(
                            f"{filename}:{node.lineno} calls pytest.skip(); use pytest.fail() instead"
                        )


@pytest.mark.harness
def test_harness_tier_coverage_thresholds() -> None:
    """Verify Tier 1 (>=5/area across 13 areas, >=65 total), Tier 2 (>=20), Tier 3 (>=8), Tier 4 (>=5)."""
    # Tier 1: 13 feature areas, >= 5 each
    t1_tree = ast.parse((E2E_DIR / "test_e2e_tier1_features.py").read_text(encoding="utf-8"))
    area_counts: dict[str, int] = {}
    t1_total = 0
    for node in t1_tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            t1_total += 1
            match = AREA_PATTERN.match(node.name)
            assert match is not None, f"Tier 1 test '{node.name}' must match test_t1_areaXX_..."
            area = match.group(1)
            area_counts[area] = area_counts.get(area, 0) + 1

    expected_areas = [f"area{i:02d}" for i in range(1, 14)]
    for area in expected_areas:
        assert area_counts.get(area, 0) >= 5, (
            f"Feature {area} has {area_counts.get(area, 0)} Tier 1 tests; expected >= 5"
        )
    assert t1_total >= 65, f"Tier 1 total {t1_total} < 65"

    # Tier 2: >= 20
    t2_tree = ast.parse((E2E_DIR / "test_e2e_tier2_boundaries.py").read_text(encoding="utf-8"))
    t2_count = sum(
        1
        for n in t2_tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")
    )
    assert t2_count >= 20, f"Tier 2 total {t2_count} < 20"

    # Tier 3: >= 8
    t3_tree = ast.parse((E2E_DIR / "test_e2e_tier3_combinations.py").read_text(encoding="utf-8"))
    t3_count = sum(
        1
        for n in t3_tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")
    )
    assert t3_count >= 8, f"Tier 3 total {t3_count} < 8"

    # Tier 4: >= 5 (6 scenarios)
    t4_tree = ast.parse((E2E_DIR / "test_e2e_tier4_workflows.py").read_text(encoding="utf-8"))
    t4_count = sum(
        1
        for n in t4_tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")
    )
    assert t4_count >= 5, f"Tier 4 total {t4_count} < 5"
