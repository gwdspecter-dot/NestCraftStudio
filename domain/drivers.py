# -*- coding: utf-8 -*-
"""Персистентные формулы (drivers) для числовых свойств панелей.

Хранятся в ``panel.drivers[attr] = expression`` и пересчитываются при
изменении контекста (размеры панели / родительского корпуса).
"""

from __future__ import annotations

import ast
import logging
import re
from typing import Any

from domain.formula import context_vars_from_object, eval_math_expression, is_formula_text

_log = logging.getLogger("nestcraft.drivers")

# Свойства, для которых разрешены drivers
DRIVABLE_ATTRS = frozenset({"width", "height", "depth", "x", "y", "z"})

# Переменные контекста, соответствующие свойствам самой панели
_VAR_TO_ATTR: dict[str, str] = {
    "w": "width",
    "width": "width",
    "h": "height",
    "height": "height",
    "d": "depth",
    "depth": "depth",
    "x": "x",
    "y": "y",
    "z": "z",
}

_MAX_DRIVER_EXPR_LEN = 200


_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def extract_driver_deps(attr: str, expr: str) -> set[str]:
    """Возвращает множество свойств панели из `DRIVABLE_ATTRS`, от которых зависит `expr`."""
    norm = normalize_driver_expr(expr).replace("×", "*").replace("÷", "/").replace(";", ",")
    if not norm or len(norm) > _MAX_DRIVER_EXPR_LEN:
        return set()
    attr_key = str(attr or "").strip().lower()
    deps: set[str] = set()
    try:
        tree = ast.parse(norm, mode="eval")
        names = [node.id.lower() for node in ast.walk(tree) if isinstance(node, ast.Name)]
    except SyntaxError:
        # Даже при нестандартной запятой/синтаксисе не позволяем обойти детектор циклов
        names = [m.lower() for m in _IDENT_RE.findall(norm)]
    for name in names:
        if name == "cur" and attr_key in DRIVABLE_ATTRS:
            deps.add(attr_key)
        elif name in _VAR_TO_ATTR:
            deps.add(_VAR_TO_ATTR[name])
    return deps


def driver_has_self_reference(attr: str, expr: str) -> bool:
    """True, если выражение driver ссылается на само свойство `attr` (риск накопления при пересчёте)."""
    attr_key = str(attr or "").strip().lower()
    if attr_key not in DRIVABLE_ATTRS:
        return False
    return attr_key in extract_driver_deps(attr_key, expr)


def find_driver_cycle(drivers: dict[str, str]) -> list[str] | None:
    """Ищет цикл в графе зависимостей `drivers` (прямая самоссылка или взаимный цикл).

    Возвращает список имён атрибутов цикла или `None`, если граф ацикличен.
    """
    graph: dict[str, set[str]] = {}
    for attr, expr in (drivers or {}).items():
        ak = str(attr or "").strip().lower()
        if ak in DRIVABLE_ATTRS and expr:
            graph[ak] = extract_driver_deps(ak, str(expr))

    # 0 = не посещён, 1 = в текущем пути, 2 = завершён
    color: dict[str, int] = {k: 0 for k in graph}
    path: list[str] = []

    def _dfs(node: str) -> list[str] | None:
        color[node] = 1
        path.append(node)
        for dep in graph.get(node, ()):
            if dep not in graph:
                continue
            if color[dep] == 1:
                idx = path.index(dep)
                return path[idx:] + [dep]
            if color[dep] == 0:
                cyc = _dfs(dep)
                if cyc is not None:
                    return cyc
        path.pop()
        color[node] = 2
        return None

    for k in graph:
        if color[k] == 0:
            cyc = _dfs(k)
            if cyc is not None:
                return cyc
    return None


def _cyclic_driver_attrs(drivers: dict[str, str]) -> set[str]:
    """Возвращает множество атрибутов, участвующих в циклах зависимостей."""
    graph: dict[str, set[str]] = {
        str(a).strip().lower(): extract_driver_deps(str(a), str(e))
        for a, e in (drivers or {}).items()
        if str(a).strip().lower() in DRIVABLE_ATTRS and e
    }
    in_cycle: set[str] = set()
    for start in graph:
        visited: set[str] = set()
        stack = [d for d in graph[start] if d in graph]
        while stack:
            cur = stack.pop()
            if cur == start:
                in_cycle.add(start)
                break
            if cur in visited:
                continue
            visited.add(cur)
            stack.extend(d for d in graph[cur] if d in graph)
    return in_cycle


def _topo_order_drivers(drivers: dict[str, str], target_attrs: set[str]) -> list[str]:
    """Возвращает ациклический порядок вычисления драйверов (сначала зависимости, потом зависимые)."""
    cyclic = _cyclic_driver_attrs(drivers)
    if cyclic:
        _log.warning("Cyclic panel drivers skipped: %s", sorted(cyclic))
    active = [
        a for a in drivers
        if a in DRIVABLE_ATTRS and a in target_attrs and drivers.get(a) and a not in cyclic
    ]
    active_set = set(active)
    deps_map = {a: extract_driver_deps(a, str(drivers[a])) & active_set for a in active}

    ordered: list[str] = []
    visited: set[str] = set()

    def _visit(node: str) -> None:
        if node in visited:
            return
        visited.add(node)
        for dep in sorted(deps_map.get(node, ())):
            _visit(dep)
        ordered.append(node)

    for a in active:
        _visit(a)
    return ordered


def validate_driver(panel, attr: str, expr: str | None) -> None:
    """Проверяет допустимость формулы драйвера до записи в модель (бросает ValueError при цикле)."""
    attr_key = str(attr or "").strip().lower()
    if attr_key not in DRIVABLE_ATTRS or expr is None or str(expr).strip() == "":
        return
    if not should_persist_formula(str(expr)):
        return
    norm = normalize_driver_expr(str(expr))
    if driver_has_self_reference(attr_key, norm):
        raise ValueError(
            f"Формула драйвера для '{attr_key}' не может ссылаться на само свойство: {expr!r}"
        )
    existing = dict(getattr(panel, "drivers", None) or {})
    existing[attr_key] = norm
    cyc = find_driver_cycle(existing)
    if cyc is not None:
        raise ValueError(
            f"Циклическая зависимость драйверов ({' → '.join(cyc)}) при задании {attr_key}={expr!r}"
        )


def should_persist_formula(raw: str) -> bool:
    """True, если выражение стоит сохранить как driver (не разовое +=/-= и не голое число)."""
    s = str(raw or "").strip()
    if not s or not is_formula_text(s):
        return False
    # Относительные приращения — разовые, не drivers
    if s.startswith(("+=", "-=", "*=", "/=")):
        return False
    return True


def normalize_driver_expr(raw: str) -> str:
    """Нормализует строку driver (без ведущего '=', trim)."""
    s = str(raw or "").strip()
    if s.startswith("="):
        s = s[1:].strip()
    return s


def parent_context_object(panel) -> Any | None:
    """Родительский объект для переменных cw/ch/cd/ct — ParametricCabinet, если есть."""
    block = getattr(panel, "_block", None)
    if block is None:
        return None
    # ParametricCabinet имеет width/height/depth/thickness
    if hasattr(block, "rebuild") and hasattr(block, "width"):
        return block
    return None


def evaluate_driver(expr: str, panel, *, attr: str | None = None) -> float:
    """Вычисляет выражение driver в контексте панели и родителя."""
    if attr and driver_has_self_reference(attr, str(expr)):
        raise ValueError(
            f"Формула драйвера для '{attr}' не может ссылаться на само свойство: {expr!r}"
        )
    parent = parent_context_object(panel)
    cur = None
    if attr and hasattr(panel, attr):
        try:
            cur = float(getattr(panel, attr))
        except (TypeError, ValueError):
            cur = None
    env = context_vars_from_object(panel, current_value=cur, parent=parent)
    return float(
        eval_math_expression(
            normalize_driver_expr(expr),
            current_value=cur,
            variables=env,
        )
    )


def apply_panel_drivers(panel, *, attrs: set[str] | None = None) -> list[str]:
    """Пересчитывает drivers панели. Возвращает список изменённых атрибутов."""
    drivers = getattr(panel, "drivers", None) or {}
    if not isinstance(drivers, dict) or not drivers:
        return []
    changed: list[str] = []
    target_attrs = attrs if attrs is not None else set(drivers.keys())
    eval_order = _topo_order_drivers(drivers, target_attrs)
    for attr in eval_order:
        expr = drivers.get(attr)
        if not expr:
            continue
        try:
            new_val = evaluate_driver(str(expr), panel, attr=attr)
        except (ValueError, TypeError, ZeroDivisionError) as exc:
            _log.debug("Driver %s=%r на %s не вычислен: %s", attr, expr, getattr(panel, "name", "?"), exc)
            continue
        if attr in ("width", "height", "depth"):
            if new_val < 1.0 or new_val > 10000.0:
                _log.debug("Driver %s=%r → %s вне диапазона размера", attr, expr, new_val)
                continue
        try:
            old = float(getattr(panel, attr))
        except (TypeError, ValueError):
            old = None
        if old is not None and abs(old - new_val) < 1e-9:
            continue
        setattr(panel, attr, float(new_val))
        changed.append(attr)
    if changed and hasattr(panel, "rebuild_geometry"):
        try:
            if hasattr(panel, "lock_thickness_to_material"):
                panel.lock_thickness_to_material()
            panel.rebuild_geometry()
        except Exception as exc:  # noqa: BLE001
            _log.debug("rebuild_geometry после drivers: %s", exc)
    return changed


def apply_block_drivers(block) -> int:
    """Пересчитывает drivers всех панелей блока. Возвращает число панелей с изменениями."""
    n = 0
    for p in getattr(block, "panels", None) or []:
        if apply_panel_drivers(p):
            n += 1
    # После смены размеров панелей — стыки и assoc
    try:
        from domain.relations import reapply_panel_block_features

        panels = getattr(block, "panels", None) or []
        if panels:
            reapply_panel_block_features(panels[0])
    except Exception as exc:  # noqa: BLE001
        _log.debug("reapply joints after drivers: %s", exc)
    return n


def set_driver(panel, attr: str, expr: str | None) -> None:
    """Устанавливает или снимает driver для атрибута."""
    if not hasattr(panel, "drivers") or panel.drivers is None:
        panel.drivers = {}
    if not isinstance(panel.drivers, dict):
        panel.drivers = {}
    attr = str(attr or "")
    if attr not in DRIVABLE_ATTRS:
        return
    if expr is None or str(expr).strip() == "":
        panel.drivers.pop(attr, None)
        return
    if not should_persist_formula(str(expr)):
        panel.drivers.pop(attr, None)
        return
    validate_driver(panel, attr, str(expr))
    panel.drivers[attr] = normalize_driver_expr(str(expr))


def clear_driver(panel, attr: str) -> None:
    set_driver(panel, attr, None)
