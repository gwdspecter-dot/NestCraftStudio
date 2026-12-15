"""Константы полей, парсинг и параметризованный пересчёт формул конструктора крепежа."""

from __future__ import annotations

import ast
import math
import re
from typing import Any

from domain.formula import eval_math_expression

FASTENER_FORMULA_FIELDS: tuple[str, ...] = ("d1", "d2", "h", "h1")
FASTENER_FIELD_LABELS: dict[str, str] = {
    "d1": "D1",
    "d2": "D2",
    "h": "H",
    "h1": "H1",
}
FASTENER_FIELD_BOUNDS: dict[str, tuple[float, float]] = {
    "d1": (0.0, 100.0),
    "d2": (0.0, 100.0),
    "h": (0.0, 500.0),
    "h1": (0.0, 500.0),
}

# Эксцентриковая стяжка: порядок полей согласован с конфирматом (D1/H1 → D/H → D2/H2 → X/Y/A)
ECCENTRIC_FORMULA_FIELDS: tuple[str, ...] = ("d1", "h1", "d", "h", "d2", "h2", "x", "y", "a")
ECCENTRIC_FIELD_LABELS: dict[str, str] = {
    "d1": "D1",
    "h1": "H1",
    "d": "D",
    "h": "H",
    "d2": "D2",
    "h2": "H2",
    "x": "X",
    "y": "Y",
    "a": "A",
}
ECCENTRIC_FIELD_BOUNDS: dict[str, tuple[float, float]] = {
    "d1": (0.0, 100.0),
    "h1": (0.0, 200.0),
    "d": (0.0, 100.0),
    "h": (0.0, 500.0),
    "d2": (0.0, 100.0),
    "h2": (0.0, 200.0),
    "x": (0.0, 500.0),
    "y": (0.0, 200.0),
    "a": (-100.0, 100.0),
}

# Шкант: порядок полей согласован с конфирматом (D, H, H1, H2, Y)
DOWEL_FORMULA_FIELDS: tuple[str, ...] = ("d", "h", "h1", "h2", "y")
DOWEL_FIELD_LABELS: dict[str, str] = {
    "d": "D",
    "h": "H",
    "h1": "H1",
    "h2": "H2",
    "y": "Y",
}
DOWEL_FIELD_BOUNDS: dict[str, tuple[float, float]] = {
    "d": (0.0, 100.0),
    "h": (0.0, 500.0),
    "h1": (0.0, 200.0),
    "h2": (0.0, 200.0),
    "y": (0.0, 200.0),
}

# Петля (обычная 90° и терминальная 180° для фальш-панелей): порядок колонок согласован с конфирматом
HINGE_FORMULA_FIELDS: tuple[str, ...] = (
    "d",
    "h",
    "y",
    "d1",
    "h1",
    "y1",
    "a1",
    "d2",
    "h2",
    "a2",
    "x1",
    "x2",
    "x3",
    "d3",
    "h3",
)
HINGE_FIELD_LABELS: dict[str, str] = {
    "d": "D",
    "h": "H",
    "y": "Y",
    "d1": "D1",
    "h1": "H1",
    "y1": "Y1",
    "a1": "A1",
    "d2": "D2",
    "h2": "H2",
    "a2": "A2",
    "x1": "X1",
    "x2": "X2",
    "x3": "X3",
    "d3": "D3",
    "h3": "H3",
}
HINGE_FIELD_BOUNDS: dict[str, tuple[float, float]] = {
    "d": (0.0, 100.0),
    "h": (0.0, 200.0),
    "y": (0.0, 200.0),
    "d1": (0.0, 100.0),
    "h1": (0.0, 200.0),
    "y1": (0.0, 200.0),
    "a1": (0.0, 300.0),
    "d2": (0.0, 100.0),
    "h2": (0.0, 200.0),
    "a2": (0.0, 300.0),
    "x1": (0.0, 300.0),
    "x2": (0.0, 300.0),
    "x3": (0.0, 300.0),
    "d3": (0.0, 100.0),
    "h3": (0.0, 200.0),
}

# Полкодержатель: порядок колонок согласован с конфирматом (D, H, Y; Y допускает отрицательные значения)
SHELF_PIN_FORMULA_FIELDS: tuple[str, ...] = ("d", "h", "y")
SHELF_PIN_FIELD_LABELS: dict[str, str] = {
    "d": "D",
    "h": "H",
    "y": "Y",
}
SHELF_PIN_FIELD_BOUNDS: dict[str, tuple[float, float]] = {
    "d": (0.0, 100.0),
    "h": (0.0, 200.0),
    "y": (-100.0, 100.0),
}

# Уголок (2 независимых крыла в одной таблице): D1/H1/X1/A1/N1/B1 + D2/H2/X2/A2/N2/B2
CORNER_BRACKET_FORMULA_FIELDS: tuple[str, ...] = (
    "d1",
    "h1",
    "x1",
    "a1",
    "n1",
    "b1",
    "d2",
    "h2",
    "x2",
    "a2",
    "n2",
    "b2",
)
CORNER_BRACKET_FIELD_LABELS: dict[str, str] = {
    "d1": "D1",
    "h1": "H1",
    "x1": "X1",
    "a1": "A1",
    "n1": "N1",
    "b1": "B1",
    "d2": "D2",
    "h2": "H2",
    "x2": "X2",
    "a2": "A2",
    "n2": "N2",
    "b2": "B2",
}
CORNER_BRACKET_FIELD_BOUNDS: dict[str, tuple[float, float]] = {
    "d1": (0.0, 50.0),
    "h1": (0.0, 200.0),
    "x1": (0.0, 300.0),
    "a1": (0.0, 300.0),
    "n1": (0.0, 10.0),
    "b1": (0.0, 300.0),
    "d2": (0.0, 50.0),
    "h2": (0.0, 200.0),
    "x2": (0.0, 300.0),
    "a2": (0.0, 300.0),
    "n2": (0.0, 10.0),
    "b2": (0.0, 300.0),
}

# Двухсторонняя стяжка (торец-торец и сквозь перегородку): D/H/H2 → D1/H1 → X/Y/A
DOUBLE_MINIFIX_FORMULA_FIELDS: tuple[str, ...] = ("d", "h", "h2", "d1", "h1", "x", "y", "a")
DOUBLE_MINIFIX_FIELD_LABELS: dict[str, str] = {
    "d": "D",
    "h": "H",
    "h2": "H2",
    "d1": "D1",
    "h1": "H1",
    "x": "X",
    "y": "Y",
    "a": "A",
}
DOUBLE_MINIFIX_FIELD_BOUNDS: dict[str, tuple[float, float]] = {
    "d": (0.0, 100.0),
    "h": (0.0, 500.0),
    "h2": (0.0, 300.0),
    "d1": (0.0, 100.0),
    "h1": (0.0, 200.0),
    "x": (0.0, 300.0),
    "y": (0.0, 200.0),
    "a": (0.0, 500.0),
}
_DECIMAL_COMMA_RE = re.compile(r"(?<=\d),(?=\d)")
_REL_PREFIXES = ("+=", "-=", "*=", "/=")


def is_fastener_formula(raw: str) -> bool:
    """True, если строка является формулой для поля конструктора (а не простым числом и не разовым +=/-=)."""
    s = str(raw or "").strip()
    if not s:
        return False
    if s.startswith(_REL_PREFIXES):
        return False
    if s.startswith("="):
        return True
    s_norm = _DECIMAL_COMMA_RE.sub(".", s.replace("×", "*").replace("÷", "/"))
    try:
        val = float(s_norm)
    except ValueError:
        return True
    return not math.isfinite(val)


def normalize_fastener_formula(raw: str) -> str:
    """Нормализует текст формулы (убирает пробелы по краям и ведущий знак '=')."""
    s = str(raw or "").strip()
    if s.startswith("="):
        s = s[1:].strip()
    return s


def extract_formula_deps(
    expr: str,
    *,
    fields: tuple[str, ...] = FASTENER_FORMULA_FIELDS,
) -> set[str]:
    """Возвращает множество полей конструктора из ``fields``, на которые ссылается формула."""
    norm = normalize_fastener_formula(expr)
    if not norm:
        return set()
    base = norm.replace("×", "*").replace("÷", "/")
    candidates = (
        _DECIMAL_COMMA_RE.sub(".", base).replace(";", ","),
        base.replace(";", ","),
    )
    tree = None
    for cand in candidates:
        try:
            tree = ast.parse(cand, mode="eval")
            break
        except SyntaxError:
            continue
    if tree is None:
        return set()
    deps: set[str] = set()
    field_set = set(fields)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            name = node.id.lower()
            if name in field_set:
                deps.add(name)
    return deps


def detect_formula_cycle(
    formulas: dict[str, str],
    *,
    fields: tuple[str, ...] = FASTENER_FORMULA_FIELDS,
) -> list[str] | None:
    """Обнаруживает цикл в зависимостях формул (включая самоссылку). Возвращает путь цикла или None."""
    graph: dict[str, set[str]] = {}
    for fld, expr in (formulas or {}).items():
        key = str(fld).lower()
        if key in fields and str(expr or "").strip():
            graph[key] = extract_formula_deps(str(expr), fields=fields)

    state: dict[str, int] = {}  # 0 = unvisited, 1 = visiting, 2 = done
    stack: list[str] = []

    def _dfs(node: str) -> list[str] | None:
        state[node] = 1
        stack.append(node)
        for dep in sorted(graph.get(node, ())):
            if dep == node:
                return [node, node]
            if dep not in graph:
                continue
            st = state.get(dep, 0)
            if st == 1:
                idx = stack.index(dep)
                return stack[idx:] + [dep]
            if st == 0:
                cyc = _dfs(dep)
                if cyc is not None:
                    return cyc
        stack.pop()
        state[node] = 2
        return None

    for fld in fields:
        if fld in graph and state.get(fld, 0) == 0:
            cyc = _dfs(fld)
            if cyc is not None:
                return cyc
    return None


def _topological_formula_order(
    formulas: dict[str, str],
    *,
    fields: tuple[str, ...] = FASTENER_FORMULA_FIELDS,
) -> list[str]:
    """Возвращает порядок вычисления формульных полей (зависимости раньше зависимых)."""
    active = [f for f in fields if f in formulas and str(formulas[f]).strip()]
    active_set = set(active)
    visited: set[str] = set()
    order: list[str] = []

    def _visit(node: str, trail: set[str]) -> None:
        if node in visited or node in trail:
            return
        trail.add(node)
        for dep in sorted(extract_formula_deps(formulas[node], fields=fields)):
            if dep in active_set and dep != node:
                _visit(dep, trail)
        trail.discard(node)
        visited.add(node)
        order.append(node)

    for fld in active:
        _visit(fld, set())
    return order

def recalculate_typed_row(
    row: Any,
    *,
    fields: tuple[str, ...],
    labels: dict[str, str],
    bounds: dict[str, tuple[float, float]],
    vars_fn: Any,
    panel_thickness: float = 16.0,
) -> dict[str, str]:
    """Единый топологический пересчёт формульных полей для любой строки конструктора."""
    if not row.formulas:
        return {}

    cycle = detect_formula_cycle(row.formulas, fields=fields)
    if cycle is not None:
        chain = " → ".join(labels.get(c, c.upper()) for c in cycle)
        msg = f"Циклическая зависимость формул: {chain}"
        return {c: msg for c in cycle[:-1]}

    errors: dict[str, str] = {}
    order = _topological_formula_order(row.formulas, fields=fields)
    for fld in order:
        expr = row.formulas.get(fld, "")
        if not expr:
            continue
        env = vars_fn(row, panel_thickness=panel_thickness)
        cur_val = float(getattr(row, fld))
        try:
            val = eval_math_expression(expr, current_value=cur_val, variables=env)
        except ValueError as exc:
            errors[fld] = f"{labels[fld]}: ошибка формулы «{expr}» ({exc})"
            continue
        lo, hi = bounds[fld]
        if val < lo or val > hi:
            errors[fld] = (
                f"{labels[fld]}={val:g} вне допустимого диапазона [{lo:g}..{hi:g}]"
            )
            continue
        setattr(row, fld, round(float(val), 3))
    return errors


def apply_typed_cell_input(
    row: Any,
    field_name: str,
    raw: str,
    *,
    fields: tuple[str, ...],
    labels: dict[str, str],
    bounds: dict[str, tuple[float, float]],
    vars_fn: Any,
    recalc_fn: Any,
    panel_thickness: float = 16.0,
    empty_allowed_fields: frozenset[str] | None = None,
) -> tuple[bool, str]:
    """Единый обработчик ввода (число / формула / +=-=) с откатом для строк конструктора."""
    fld = str(field_name).lower().strip()
    if fld not in fields:
        return False, f"Неизвестное поле: {field_name}"

    text = str(raw or "").strip()
    backup = row.clone()

    def _rollback(msg: str) -> tuple[bool, str]:
        row.name = backup.name
        for key in fields:
            setattr(row, key, getattr(backup, key))
        row.formulas = dict(backup.formulas)
        return False, msg

    if not text:
        if empty_allowed_fields is None or fld in empty_allowed_fields:
            setattr(row, fld, 0.0)
            row.formulas.pop(fld, None)
            errs = recalc_fn(row, panel_thickness=panel_thickness)
            if errs:
                return _rollback(next(iter(errs.values())))
            return True, ""
        return _rollback(f"Поле {labels[fld]} не может быть пустым")

    lo, hi = bounds[fld]
    env = vars_fn(row, panel_thickness=panel_thickness)
    cur_val = float(getattr(row, fld))

    if text.startswith(_REL_PREFIXES):
        try:
            val = eval_math_expression(text, current_value=cur_val, variables=env)
        except ValueError as exc:
            return _rollback(f"{labels[fld]}: ошибка выражения «{text}» ({exc})")
        if val < lo or val > hi:
            return _rollback(f"{labels[fld]}={val:g} вне допустимого диапазона [{lo:g}..{hi:g}]")
        row.formulas.pop(fld, None)
        setattr(row, fld, round(float(val), 3))
        errs = recalc_fn(row, panel_thickness=panel_thickness)
        if errs:
            return _rollback(next(iter(errs.values())))
        return True, ""

    if is_fastener_formula(text):
        norm = normalize_fastener_formula(text)
        if not norm:
            return _rollback(f"{labels[fld]}: пустая формула")
        row.formulas[fld] = norm
        errs = recalc_fn(row, panel_thickness=panel_thickness)
        if errs:
            return _rollback(next(iter(errs.values())))
        return True, ""

    try:
        val = eval_math_expression(text, current_value=cur_val, variables=env)
    except ValueError as exc:
        return _rollback(f"{labels[fld]}: неверное число «{text}» ({exc})")
    if val < lo or val > hi:
        return _rollback(f"{labels[fld]}={val:g} вне допустимого диапазона [{lo:g}..{hi:g}]")
    row.formulas.pop(fld, None)
    setattr(row, fld, round(float(val), 3))
    errs = recalc_fn(row, panel_thickness=panel_thickness)
    if errs:
        return _rollback(next(iter(errs.values())))
    return True, ""
