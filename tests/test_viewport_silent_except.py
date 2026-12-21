"""Широкие except во всех слоях проекта не должны глотать ошибку молча (AGENTS.md §5)."""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_KNOWN_LAYERS = ("models", "cad", "domain", "infra", "app", "ui")
FILES = tuple(
    p.relative_to(ROOT).as_posix()
    for layer in _KNOWN_LAYERS
    for p in sorted((ROOT / layer).rglob("*.py"))
)
_BROAD = {"Exception", "BaseException"}


def _is_broad(handler: ast.ExceptHandler) -> bool:
    t = handler.type
    if t is None:
        return True
    names = t.elts if isinstance(t, ast.Tuple) else [t]
    return any(isinstance(n, ast.Name) and n.id in _BROAD for n in names)


def _logs_or_raises(handler: ast.ExceptHandler) -> bool:
    for node in ast.walk(ast.Module(body=handler.body, type_ignores=[])):
        if isinstance(node, ast.Raise):
            return True
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in {"debug", "info", "warning", "error", "exception", "critical"}
        ):
            return True
    return False


@pytest.mark.parametrize("rel", FILES)
def test_broad_except_logs(rel):
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"), filename=rel)
    offenders = [
        n.lineno for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler) and _is_broad(n) and not _logs_or_raises(n)
    ]
    assert not offenders, f"{rel}: широкий except без логирования в строках {offenders}"
