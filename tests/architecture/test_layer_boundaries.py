"""Architecture guardrails for BIXOHEROAI (AI_RULES rules 1, 3 and 4; ADR-009).

Static analysis only: project code is parsed with ``ast`` and never imported,
so these tests need nothing but pytest (Python 3.10+).

Checks
------
1. Layer boundaries: which first-party layers each layer may import, and
   kernel purity (standard library + kernel only).
2. Import cycles inside every service package (``core/*/app``, ``apps/*/app``).
"""

from __future__ import annotations

import ast
import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
STDLIB = set(sys.stdlib_module_names)
SKIP_DIRS = {
    ".venv",
    "venv",
    "pos_env",
    "node_modules",
    "__pycache__",
    ".git",
    ".kilo",
    "site-packages",
}

LAYERS = ("kernel", "infrastructure", "shared", "services", "core", "apps")

# First-party layers each layer may import (ADR-009). Every layer may use
# kernel ports; nobody may reach into another layer's internals.
ALLOWED: dict[str, set[str]] = {
    "kernel": {"kernel"},
    "infrastructure": {"kernel", "infrastructure"},
    "shared": {"kernel", "shared"},
    "services": {"kernel", "shared", "services"},
    "core": {"kernel", "shared", "core"},
    "apps": {"kernel", "shared", "services", "apps"},
}

# Composition roots wire adapters to ports, so they may import infrastructure.
COMPOSITION_ROOTS = {"main.py", "bootstrap.py", "wiring.py"}
COMPOSITION_LAYERS = {"services", "core", "apps"}

# Known cycles that are tracked and scheduled to be fixed (path relative to repo root),
# for example {"core/some-service/app": "reason and the phase that fixes it"}.
KNOWN_CYCLES: dict[str, str] = {}


def _py_files(base: Path) -> Iterator[Path]:
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            if name.endswith(".py"):
                yield Path(dirpath) / name


def _tree(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _absolute_imports(path: Path) -> Iterator[str]:
    for node in ast.walk(_tree(path)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module


# --------------------------------------------------------------------------- #
# 1. Layer boundaries
# --------------------------------------------------------------------------- #


def _layer_violations(layer: str) -> list[str]:
    problems: list[str] = []
    for path in _py_files(ROOT / layer):
        rel = path.relative_to(ROOT).as_posix()
        allowed = set(ALLOWED[layer])
        if layer in COMPOSITION_LAYERS and path.name in COMPOSITION_ROOTS:
            allowed.add("infrastructure")
        for module in _absolute_imports(path):
            top = module.split(".")[0]
            if top in STDLIB:
                continue
            if top in LAYERS:
                if top not in allowed:
                    problems.append(f"{rel}: '{layer}' must not import '{module}'")
            elif layer == "kernel":
                problems.append(f"{rel}: kernel must not import third-party '{module}'")
    return problems


@pytest.mark.parametrize("layer", LAYERS)
def test_layer_boundaries(layer: str) -> None:
    problems = _layer_violations(layer)
    assert not problems, "\n" + "\n".join(problems)


# --------------------------------------------------------------------------- #
# 2. Import cycles inside service packages
# --------------------------------------------------------------------------- #


def _service_packages() -> Iterator[Path]:
    for group in ("core", "apps"):
        base = ROOT / group
        if base.is_dir():
            for service in sorted(base.iterdir()):
                if (service / "app").is_dir():
                    yield service / "app"


def _module_graph(pkg: Path) -> dict[str, set[str]]:
    """Map each module of a service package to the sibling modules it imports.

    Package ``__init__`` files are not nodes: they usually only re-export, and
    including them produces false cycles.
    """
    root = pkg.parent
    files: dict[str, Path] = {}
    for path in _py_files(pkg):
        name_parts = list(path.relative_to(root).with_suffix("").parts)
        if name_parts[-1] == "__init__":
            continue
        files[".".join(name_parts)] = path

    graph: dict[str, set[str]] = {name: set() for name in files}
    for name, path in files.items():
        package = name.rpartition(".")[0]
        for node in ast.walk(_tree(path)):
            targets: list[str] = []
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    package_parts = package.split(".")
                    anchor = ".".join(package_parts[: len(package_parts) - (node.level - 1)])
                    full = ".".join(p for p in (anchor, node.module) if p)
                else:
                    full = node.module or ""
                targets = [full] + [f"{full}.{alias.name}" for alias in node.names]
            for target in targets:
                if target in graph and target != name:
                    graph[name].add(target)
    return graph


def _find_cycle(graph: dict[str, set[str]]) -> list[str] | None:
    white, grey, black = 0, 1, 2
    color = {node: white for node in graph}
    stack: list[str] = []

    def visit(node: str) -> list[str] | None:
        color[node] = grey
        stack.append(node)
        for neighbour in sorted(graph[node]):
            if color[neighbour] == grey:
                return stack[stack.index(neighbour):] + [neighbour]
            if color[neighbour] == white:
                cycle = visit(neighbour)
                if cycle:
                    return cycle
        stack.pop()
        color[node] = black
        return None

    for node in sorted(graph):
        if color[node] == white:
            cycle = visit(node)
            if cycle:
                return cycle
    return None


def _cycle_params() -> list:
    params = []
    for pkg in _service_packages():
        rel = pkg.relative_to(ROOT).as_posix()
        marks = []
        if rel in KNOWN_CYCLES:
            marks.append(pytest.mark.xfail(strict=False, reason=KNOWN_CYCLES[rel]))
        params.append(pytest.param(pkg, id=rel, marks=marks))
    return params


@pytest.mark.parametrize("pkg", _cycle_params())
def test_no_import_cycles(pkg: Path) -> None:
    cycle = _find_cycle(_module_graph(pkg))
    assert cycle is None, "import cycle: " + " -> ".join(cycle or [])
