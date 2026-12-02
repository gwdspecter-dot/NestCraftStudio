"""Модель параметров, формул, статуса изменений (*) и персистентности конструктора крепежа."""

from __future__ import annotations

import ast
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.formula import eval_math_expression
from core.logging_setup import get_logger, user_data_dir

_log = get_logger("fastener_constructor")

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


@dataclass
class ConfirmatParams:
    """Параметры конфирмата (D1 — пласть, D2 — торец, H — длина, H1 — глубина в торец при >0)."""

    name: str = "Конфирмат 7×50 мм, Zn"
    d1: float = 8.0   # диаметр сверления в пласть (сквозное)
    d2: float = 5.0   # диаметр сверления в торец (глухое)
    h: float = 50.0   # общая длина метиза
    h1: float = 0.0   # явная глубина сверления в торец (если > 0; иначе вычисляется от H)
    formulas: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        clean: dict[str, str] = {}
        if isinstance(self.formulas, dict):
            for k, v in self.formulas.items():
                key = str(k).lower().strip()
                norm = normalize_fastener_formula(str(v or ""))
                if key in FASTENER_FORMULA_FIELDS and norm:
                    clean[key] = norm
        self.formulas = clean

    def clone(self) -> "ConfirmatParams":
        return ConfirmatParams(
            str(self.name),
            float(self.d1),
            float(self.d2),
            float(self.h),
            float(self.h1),
            dict(self.formulas),
        )

    def has_formula(self, field_name: str) -> bool:
        return str(field_name).lower() in self.formulas

    def formula_for(self, field_name: str) -> str:
        return self.formulas.get(str(field_name).lower(), "")

    def edge_depth(self, panel_thickness: float = 16.0) -> float:
        """Глубина глухого отверстия в торец (мм), с учётом формул и толщины плиты ``t``."""
        t_val = max(1.0, float(panel_thickness))
        if self.formulas:
            resolved = self.clone()
            errs = recalculate_confirmat_row(resolved, panel_thickness=t_val)
            if not errs:
                if float(resolved.h1) > 0:
                    return max(4.0, round(float(resolved.h1), 2))
                offset = max(8.0, t_val - 4.0)
                return max(12.0, round(float(resolved.h) - offset, 2))
        if float(self.h1) > 0:
            return max(4.0, float(self.h1))
        # Для стандартной плиты 16 мм и H=50 глубина в торец = 38 мм (H - 12)
        offset = max(8.0, t_val - 4.0)
        return max(12.0, round(float(self.h) - offset, 2))

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": str(self.name),
            "d1": float(self.d1),
            "d2": float(self.d2),
            "h": float(self.h),
            "h1": float(self.h1),
            "type": "confirmat",
        }
        if self.formulas:
            out["formulas"] = {k: self.formulas[k] for k in FASTENER_FORMULA_FIELDS if k in self.formulas}
        return out

    def to_selected_fastener_dict(self, panel_thickness: float = 16.0) -> dict[str, Any]:
        """Словарь параметров выбранного метиза для Viewport3D, JointRecord и make_joint_holes."""
        resolved = self.clone()
        if resolved.formulas:
            recalculate_confirmat_row(resolved, panel_thickness=panel_thickness)
        d = resolved.to_dict()
        edep = resolved.edge_depth(panel_thickness=panel_thickness) if resolved.d2 > 0 else 0.0
        eff_dia = float(resolved.d1) if resolved.d1 > 0 else float(resolved.d2)
        d["diameter"] = eff_dia
        d["depth"] = float(edep)
        d["drill_face_diameter"] = float(resolved.d1)
        d["drill_edge_diameter"] = float(resolved.d2)
        d["drill_edge_depth"] = float(edep)
        d["drill_through"] = True
        d["fastener_type"] = "confirmat"
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ConfirmatParams":
        if isinstance(data, cls):
            return data.clone()
        raw_formulas = data.get("formulas")
        formulas = raw_formulas if isinstance(raw_formulas, dict) else {}
        obj = cls(
            name=str(data.get("name") or "Конфирмат 7×50 мм, Zn"),
            d1=max(0.0, float(data.get("d1", 8.0))),
            d2=max(0.0, float(data.get("d2", 5.0))),
            h=max(0.0, float(data.get("h", 50.0))),
            h1=max(0.0, float(data.get("h1", 0.0))),
            formulas=formulas,
        )
        if obj.formulas:
            recalculate_confirmat_row(obj, panel_thickness=16.0)
        return obj


def fastener_formula_vars(
    row: ConfirmatParams,
    *,
    panel_thickness: float = 16.0,
) -> dict[str, float]:
    """Словарь переменных для вычисления формул в строке конструктора фурнитуры."""
    return {
        "d1": float(row.d1),
        "d2": float(row.d2),
        "h": float(row.h),
        "h1": float(row.h1),
        "t": max(1.0, float(panel_thickness)),
    }


def recalculate_confirmat_row(
    row: ConfirmatParams,
    *,
    panel_thickness: float = 16.0,
) -> dict[str, str]:
    """Пересчитывает все формульные поля строки ``row`` в топологическом порядке.

    Возвращает словарь ``{field: error_message}`` (пустой, если ошибок нет).
    """
    if not row.formulas:
        return {}

    cycle = detect_formula_cycle(row.formulas)
    if cycle is not None:
        chain = " → ".join(FASTENER_FIELD_LABELS.get(c, c.upper()) for c in cycle)
        msg = f"Циклическая зависимость формул: {chain}"
        return {c: msg for c in cycle[:-1]}

    errors: dict[str, str] = {}
    order = _topological_formula_order(row.formulas)
    for fld in order:
        expr = row.formulas.get(fld, "")
        if not expr:
            continue
        env = fastener_formula_vars(row, panel_thickness=panel_thickness)
        cur_val = float(getattr(row, fld))
        try:
            val = eval_math_expression(expr, current_value=cur_val, variables=env)
        except ValueError as exc:
            errors[fld] = f"{FASTENER_FIELD_LABELS[fld]}: ошибка формулы «{expr}» ({exc})"
            continue
        lo, hi = FASTENER_FIELD_BOUNDS[fld]
        if val < lo or val > hi:
            errors[fld] = (
                f"{FASTENER_FIELD_LABELS[fld]}={val:g} вне допустимого диапазона [{lo:g}..{hi:g}]"
            )
            continue
        setattr(row, fld, round(float(val), 3))
    return errors


def apply_fastener_cell_input(
    row: ConfirmatParams,
    field_name: str,
    raw: str,
    *,
    panel_thickness: float = 16.0,
) -> tuple[bool, str]:
    """Применяет пользовательский ввод (число, формулу или +=/-=) к полю строки ``row``.

    При любой ошибке (синтаксис, цикл, выход за границы, поломка зависимого поля)
    выполняет полный откат ``row`` и возвращает ``(False, message)``.
    """
    fld = str(field_name).lower().strip()
    if fld not in FASTENER_FORMULA_FIELDS:
        return False, f"Неизвестное поле: {field_name}"

    text = str(raw or "").strip()
    backup = row.clone()

    def _rollback(msg: str) -> tuple[bool, str]:
        row.name = backup.name
        row.d1 = backup.d1
        row.d2 = backup.d2
        row.h = backup.h
        row.h1 = backup.h1
        row.formulas = dict(backup.formulas)
        return False, msg

    if not text:
        if fld == "h1":
            row.h1 = 0.0
            row.formulas.pop("h1", None)
            errs = recalculate_confirmat_row(row, panel_thickness=panel_thickness)
            if errs:
                return _rollback(next(iter(errs.values())))
            return True, ""
        return _rollback(f"Поле {FASTENER_FIELD_LABELS[fld]} не может быть пустым")

    lo, hi = FASTENER_FIELD_BOUNDS[fld]
    env = fastener_formula_vars(row, panel_thickness=panel_thickness)
    cur_val = float(getattr(row, fld))

    # 1. Одноразовое относительное приращение (+=, -=, *=, /=): вычисляем и снимаем формулу
    if text.startswith(_REL_PREFIXES):
        try:
            val = eval_math_expression(text, current_value=cur_val, variables=env)
        except ValueError as exc:
            return _rollback(f"{FASTENER_FIELD_LABELS[fld]}: ошибка выражения «{text}» ({exc})")
        if val < lo or val > hi:
            return _rollback(
                f"{FASTENER_FIELD_LABELS[fld]}={val:g} вне допустимого диапазона [{lo:g}..{hi:g}]"
            )
        row.formulas.pop(fld, None)
        setattr(row, fld, round(float(val), 3))
        errs = recalculate_confirmat_row(row, panel_thickness=panel_thickness)
        if errs:
            return _rollback(next(iter(errs.values())))
        return True, ""

    # 2. Персистентная формула (=H - 12, D1 - 3, H - t + 4, ...)
    if is_fastener_formula(text):
        norm = normalize_fastener_formula(text)
        if not norm:
            return _rollback(f"{FASTENER_FIELD_LABELS[fld]}: пустая формула")
        row.formulas[fld] = norm
        errs = recalculate_confirmat_row(row, panel_thickness=panel_thickness)
        if errs:
            return _rollback(next(iter(errs.values())))
        return True, ""

    # 3. Обычное число — записываем значение и снимаем формулу с этого поля
    try:
        val = eval_math_expression(text, current_value=cur_val, variables=env)
    except ValueError as exc:
        return _rollback(f"{FASTENER_FIELD_LABELS[fld]}: неверное число «{text}» ({exc})")
    if val < lo or val > hi:
        return _rollback(
            f"{FASTENER_FIELD_LABELS[fld]}={val:g} вне допустимого диапазона [{lo:g}..{hi:g}]"
        )
    row.formulas.pop(fld, None)
    setattr(row, fld, round(float(val), 3))
    errs = recalculate_confirmat_row(row, panel_thickness=panel_thickness)
    if errs:
        return _rollback(next(iter(errs.values())))
    return True, ""


def validate_confirmat_row(
    row: ConfirmatParams,
    *,
    panel_thickness: float = 16.0,
) -> list[str]:
    """Возвращает список инженерных предупреждений для строки конфирмата (не блокирующих сохранение)."""
    warnings: list[str] = []
    if row.d1 <= 0 and row.d2 <= 0:
        warnings.append("Все отверстия отключены (D1=0 и D2=0)")
        return warnings
    if row.d1 > 0 and row.d2 > 0 and row.d2 > row.d1:
        warnings.append(f"D2 ({row.d2:g} мм) больше D1 ({row.d1:g} мм)")
    if row.d2 > 0 and row.h > 0:
        eff_depth = row.edge_depth(panel_thickness=panel_thickness)
        if row.h1 > 0 and row.h1 > row.h:
            warnings.append(f"Глубина H1 ({row.h1:g} мм) превышает длину H ({row.h:g} мм)")
        elif eff_depth > row.h:
            warnings.append(f"Глубина в торец ({eff_depth:g} мм) превышает длину H ({row.h:g} мм)")
    return warnings


@dataclass
class EccentricParams:
    """Параметры эксцентриковой стяжки (Rastex / Minifix / Rafix).

    Единицы измерения — мм:
    - ``d1``, ``h1`` — диаметр и глубина отверстия в пласть вертикальной детали (под дюбель/шток или чашку);
    - ``d``, ``h`` — диаметр и глубина отверстия в торец горизонтальной детали (под шток);
    - ``d2``, ``h2`` — диаметр и глубина отверстия в пласть горизонтальной детали (под чашку эксцентрика; 0 = без чашки);
    - ``x`` — расстояние от торца до оси чашки эксцентрика ``D2``;
    - ``y`` — расстояние от базовой пласти горизонтальной детали до оси отверстия ``D``;
    - ``a`` — смещение оси отверстия ``D1`` относительно оси ``D`` (для вариантов со смещённой чашкой в пласти).
    """

    name: str = "Стяжка Rastex (Twister)"
    d1: float = 5.0
    h1: float = 13.0
    d: float = 8.0
    h: float = 34.0
    d2: float = 15.0
    h2: float = 13.0
    x: float = 34.0
    y: float = 8.0
    a: float = 0.0
    formulas: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        clean: dict[str, str] = {}
        if isinstance(self.formulas, dict):
            for k, v in self.formulas.items():
                key = str(k).lower().strip()
                norm = normalize_fastener_formula(str(v or ""))
                if key in ECCENTRIC_FORMULA_FIELDS and norm:
                    clean[key] = norm
        self.formulas = clean

    def clone(self) -> "EccentricParams":
        return EccentricParams(
            name=str(self.name),
            d1=float(self.d1),
            h1=float(self.h1),
            d=float(self.d),
            h=float(self.h),
            d2=float(self.d2),
            h2=float(self.h2),
            x=float(self.x),
            y=float(self.y),
            a=float(self.a),
            formulas=dict(self.formulas),
        )

    def has_formula(self, field_name: str) -> bool:
        return str(field_name).lower() in self.formulas

    def formula_for(self, field_name: str) -> str:
        return self.formulas.get(str(field_name).lower(), "")

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": str(self.name),
            "d1": float(self.d1),
            "h1": float(self.h1),
            "d": float(self.d),
            "h": float(self.h),
            "d2": float(self.d2),
            "h2": float(self.h2),
            "x": float(self.x),
            "y": float(self.y),
            "a": float(self.a),
            "type": "minifix",
        }
        if self.formulas:
            out["formulas"] = {k: self.formulas[k] for k in ECCENTRIC_FORMULA_FIELDS if k in self.formulas}
        return out

    def to_selected_fastener_dict(self, panel_thickness: float = 16.0) -> dict[str, Any]:
        """Словарь параметров эксцентриковой стяжки для Viewport3D, JointRecord и make_joint_holes."""
        resolved = self.clone()
        if resolved.formulas:
            recalculate_eccentric_row(resolved, panel_thickness=panel_thickness)
        out = resolved.to_dict()
        # Основной диаметр для отступов от краёв стыка берём из первого активного отверстия
        eff_dia = (
            float(resolved.d1)
            if resolved.d1 > 0
            else (float(resolved.d2) if resolved.d2 > 0 else float(resolved.d))
        )
        eff_dep = (
            float(resolved.h)
            if (resolved.d > 0 and resolved.h > 0)
            else (float(resolved.h1) if (resolved.d1 > 0 and resolved.h1 > 0) else float(resolved.h2))
        )
        out["diameter"] = eff_dia
        out["depth"] = eff_dep
        out["drill_face_diameter"] = float(resolved.d1)
        out["drill_face_depth"] = float(resolved.h1)
        out["drill_edge_diameter"] = float(resolved.d)
        out["drill_edge_depth"] = float(resolved.h)
        out["drill_through"] = False
        out["cam_diameter"] = float(resolved.d2)
        out["cam_depth"] = float(resolved.h2)
        out["cam_offset_x"] = float(resolved.x)
        out["edge_offset_y"] = float(resolved.y)
        out["face_offset_a"] = float(resolved.a)
        out["fastener_type"] = "minifix"
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EccentricParams":
        if isinstance(data, cls):
            return data.clone()
        raw_formulas = data.get("formulas")
        formulas = raw_formulas if isinstance(raw_formulas, dict) else {}
        obj = cls(
            name=str(data.get("name") or "Стяжка Rastex (Twister)"),
            d1=max(0.0, float(data.get("d1", 5.0))),
            h1=max(0.0, float(data.get("h1", 13.0))),
            d=max(0.0, float(data.get("d", 8.0))),
            h=max(0.0, float(data.get("h", 34.0))),
            d2=max(0.0, float(data.get("d2", 15.0))),
            h2=max(0.0, float(data.get("h2", 13.0))),
            x=max(0.0, float(data.get("x", 34.0))),
            y=max(0.0, float(data.get("y", 8.0))),
            a=float(data.get("a", 0.0)),
            formulas=formulas,
        )
        if obj.formulas:
            recalculate_eccentric_row(obj, panel_thickness=16.0)
        return obj


def eccentric_formula_vars(
    row: EccentricParams,
    *,
    panel_thickness: float = 16.0,
) -> dict[str, float]:
    """Словарь переменных для вычисления формул в строке эксцентриковой стяжки."""
    return {
        "d1": float(row.d1),
        "h1": float(row.h1),
        "d": float(row.d),
        "h": float(row.h),
        "d2": float(row.d2),
        "h2": float(row.h2),
        "x": float(row.x),
        "y": float(row.y),
        "a": float(row.a),
        "t": max(1.0, float(panel_thickness)),
    }


def recalculate_eccentric_row(
    row: EccentricParams,
    *,
    panel_thickness: float = 16.0,
) -> dict[str, str]:
    """Пересчитывает формульные поля строки ``EccentricParams`` в топологическом порядке."""
    if not row.formulas:
        return {}

    cycle = detect_formula_cycle(row.formulas, fields=ECCENTRIC_FORMULA_FIELDS)
    if cycle is not None:
        chain = " → ".join(ECCENTRIC_FIELD_LABELS.get(c, c.upper()) for c in cycle)
        msg = f"Циклическая зависимость формул: {chain}"
        return {c: msg for c in cycle[:-1]}

    errors: dict[str, str] = {}
    order = _topological_formula_order(row.formulas, fields=ECCENTRIC_FORMULA_FIELDS)
    for fld in order:
        expr = row.formulas.get(fld, "")
        if not expr:
            continue
        env = eccentric_formula_vars(row, panel_thickness=panel_thickness)
        cur_val = float(getattr(row, fld))
        try:
            val = eval_math_expression(expr, current_value=cur_val, variables=env)
        except ValueError as exc:
            errors[fld] = f"{ECCENTRIC_FIELD_LABELS[fld]}: ошибка формулы «{expr}» ({exc})"
            continue
        lo, hi = ECCENTRIC_FIELD_BOUNDS[fld]
        if val < lo or val > hi:
            errors[fld] = (
                f"{ECCENTRIC_FIELD_LABELS[fld]}={val:g} вне допустимого диапазона [{lo:g}..{hi:g}]"
            )
            continue
        setattr(row, fld, round(float(val), 3))
    return errors


def apply_eccentric_cell_input(
    row: EccentricParams,
    field_name: str,
    raw: str,
    *,
    panel_thickness: float = 16.0,
) -> tuple[bool, str]:
    """Применяет ввод пользователя (число, формулу или +=/-=) к полю строки ``EccentricParams``."""
    fld = str(field_name).lower().strip()
    if fld not in ECCENTRIC_FORMULA_FIELDS:
        return False, f"Неизвестное поле: {field_name}"

    text = str(raw or "").strip()
    backup = row.clone()

    def _rollback(msg: str) -> tuple[bool, str]:
        row.name = backup.name
        for key in ECCENTRIC_FORMULA_FIELDS:
            setattr(row, key, getattr(backup, key))
        row.formulas = dict(backup.formulas)
        return False, msg

    if not text:
        setattr(row, fld, 0.0)
        row.formulas.pop(fld, None)
        errs = recalculate_eccentric_row(row, panel_thickness=panel_thickness)
        if errs:
            return _rollback(next(iter(errs.values())))
        return True, ""

    lo, hi = ECCENTRIC_FIELD_BOUNDS[fld]
    env = eccentric_formula_vars(row, panel_thickness=panel_thickness)
    cur_val = float(getattr(row, fld))

    if text.startswith(_REL_PREFIXES):
        try:
            val = eval_math_expression(text, current_value=cur_val, variables=env)
        except ValueError as exc:
            return _rollback(f"{ECCENTRIC_FIELD_LABELS[fld]}: ошибка выражения «{text}» ({exc})")
        if val < lo or val > hi:
            return _rollback(
                f"{ECCENTRIC_FIELD_LABELS[fld]}={val:g} вне допустимого диапазона [{lo:g}..{hi:g}]"
            )
        row.formulas.pop(fld, None)
        setattr(row, fld, round(float(val), 3))
        errs = recalculate_eccentric_row(row, panel_thickness=panel_thickness)
        if errs:
            return _rollback(next(iter(errs.values())))
        return True, ""

    if is_fastener_formula(text):
        norm = normalize_fastener_formula(text)
        if not norm:
            return _rollback(f"{ECCENTRIC_FIELD_LABELS[fld]}: пустая формула")
        row.formulas[fld] = norm
        errs = recalculate_eccentric_row(row, panel_thickness=panel_thickness)
        if errs:
            return _rollback(next(iter(errs.values())))
        return True, ""

    try:
        val = eval_math_expression(text, current_value=cur_val, variables=env)
    except ValueError as exc:
        return _rollback(f"{ECCENTRIC_FIELD_LABELS[fld]}: неверное число «{text}» ({exc})")
    if val < lo or val > hi:
        return _rollback(
            f"{ECCENTRIC_FIELD_LABELS[fld]}={val:g} вне допустимого диапазона [{lo:g}..{hi:g}]"
        )
    row.formulas.pop(fld, None)
    setattr(row, fld, round(float(val), 3))
    errs = recalculate_eccentric_row(row, panel_thickness=panel_thickness)
    if errs:
        return _rollback(next(iter(errs.values())))
    return True, ""


def validate_eccentric_row(
    row: EccentricParams,
    *,
    panel_thickness: float = 16.0,
) -> list[str]:
    """Инженерные предупреждения для строки эксцентриковой стяжки (не блокирующие сохранение)."""
    warnings: list[str] = []
    t = max(1.0, float(panel_thickness))
    has_face = row.d1 > 0 and row.h1 > 0
    has_edge = row.d > 0 and row.h > 0
    has_cam = row.d2 > 0 and row.h2 > 0
    if not (has_face or has_edge or has_cam):
        warnings.append("Все отверстия отключены (диаметр или глубина равны 0)")
        return warnings
    if has_face and row.h1 >= t:
        warnings.append(f"Глубина H1 ({row.h1:g} мм) ≥ толщины плиты t ({t:g} мм) — сквозной выход")
    if has_cam and row.h2 >= t:
        warnings.append(f"Глубина чашки H2 ({row.h2:g} мм) ≥ толщины плиты t ({t:g} мм) — сквозной выход")
    if has_edge and has_cam and row.x > 0 and row.h < row.x - row.d2 * 0.5:
        warnings.append(f"Канал штока H ({row.h:g} мм) не доходит до чашки D2 (X={row.x:g} мм)")
    if has_edge and row.y > 0 and (row.y - row.d * 0.5 < 0.5 or row.y + row.d * 0.5 > t - 0.5):
        warnings.append(f"Ось штока Y ({row.y:g} мм) при ØD={row.d:g} мм выходит к границе плиты t={t:g} мм")
    return warnings


@dataclass
class DowelParams:
    """Параметры шканта (D, H, H1, H2, Y).

    Единицы измерения — мм:
    - ``d`` — диаметр шканта и отверстий;
    - ``h`` — общая глубина отверстий в стыке торец-торец (по ``0,5 H`` в каждый торец);
    - ``h1`` — глубина глухого отверстия в пласть (Т-образный стык);
    - ``h2`` — глубина глухого отверстия в торец (Т-образный стык);
    - ``y`` — расстояние от базовой пласти горизонтальной детали до оси шканта.
    """

    name: str = "Шкант 8×35 (S=16)"
    d: float = 8.0
    h: float = 38.0
    h1: float = 12.0
    h2: float = 26.0
    y: float = 8.0
    formulas: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        clean: dict[str, str] = {}
        if isinstance(self.formulas, dict):
            for k, v in self.formulas.items():
                key = str(k).lower().strip()
                norm = normalize_fastener_formula(str(v or ""))
                if key in DOWEL_FORMULA_FIELDS and norm:
                    clean[key] = norm
        self.formulas = clean

    def clone(self) -> "DowelParams":
        return DowelParams(
            name=str(self.name),
            d=float(self.d),
            h=float(self.h),
            h1=float(self.h1),
            h2=float(self.h2),
            y=float(self.y),
            formulas=dict(self.formulas),
        )

    def has_formula(self, field_name: str) -> bool:
        return str(field_name).lower() in self.formulas

    def formula_for(self, field_name: str) -> str:
        return self.formulas.get(str(field_name).lower(), "")

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": str(self.name),
            "d": float(self.d),
            "h": float(self.h),
            "h1": float(self.h1),
            "h2": float(self.h2),
            "y": float(self.y),
            "type": "dowel",
        }
        if self.formulas:
            out["formulas"] = {k: self.formulas[k] for k in DOWEL_FORMULA_FIELDS if k in self.formulas}
        return out

    def to_selected_fastener_dict(self, panel_thickness: float = 16.0) -> dict[str, Any]:
        """Словарь параметров шканта для Viewport3D, JointRecord и make_joint_holes."""
        resolved = self.clone()
        if resolved.formulas:
            recalculate_dowel_row(resolved, panel_thickness=panel_thickness)
        out = resolved.to_dict()
        eff_dia = float(resolved.d)
        eff_dep = (
            float(resolved.h2)
            if resolved.h2 > 0
            else (round(float(resolved.h) * 0.5, 3) if resolved.h > 0 else float(resolved.h1))
        )
        out["diameter"] = eff_dia
        out["depth"] = eff_dep
        out["drill_face_diameter"] = float(resolved.d)
        out["drill_face_depth"] = float(resolved.h1)
        out["drill_edge_diameter"] = float(resolved.d)
        out["drill_edge_depth"] = float(resolved.h2)
        out["drill_butt_depth"] = round(float(resolved.h) * 0.5, 3)
        out["drill_through"] = False
        out["edge_offset_y"] = float(resolved.y)
        out["fastener_type"] = "dowel"
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DowelParams":
        if isinstance(data, cls):
            return data.clone()
        raw_formulas = data.get("formulas")
        formulas = raw_formulas if isinstance(raw_formulas, dict) else {}
        obj = cls(
            name=str(data.get("name") or "Шкант 8×35 (S=16)"),
            d=max(0.0, float(data.get("d", 8.0))),
            h=max(0.0, float(data.get("h", 38.0))),
            h1=max(0.0, float(data.get("h1", 12.0))),
            h2=max(0.0, float(data.get("h2", 26.0))),
            y=max(0.0, float(data.get("y", 8.0))),
            formulas=formulas,
        )
        if obj.formulas:
            recalculate_dowel_row(obj, panel_thickness=16.0)
        return obj


def dowel_formula_vars(
    row: DowelParams,
    *,
    panel_thickness: float = 16.0,
) -> dict[str, float]:
    """Словарь переменных для вычисления формул в строке шканта."""
    return {
        "d": float(row.d),
        "h": float(row.h),
        "h1": float(row.h1),
        "h2": float(row.h2),
        "y": float(row.y),
        "t": max(1.0, float(panel_thickness)),
    }


def recalculate_dowel_row(
    row: DowelParams,
    *,
    panel_thickness: float = 16.0,
) -> dict[str, str]:
    """Пересчитывает формульные поля строки ``DowelParams`` в топологическом порядке."""
    if not row.formulas:
        return {}

    cycle = detect_formula_cycle(row.formulas, fields=DOWEL_FORMULA_FIELDS)
    if cycle is not None:
        chain = " → ".join(DOWEL_FIELD_LABELS.get(c, c.upper()) for c in cycle)
        msg = f"Циклическая зависимость формул: {chain}"
        return {c: msg for c in cycle[:-1]}

    errors: dict[str, str] = {}
    order = _topological_formula_order(row.formulas, fields=DOWEL_FORMULA_FIELDS)
    for fld in order:
        expr = row.formulas.get(fld, "")
        if not expr:
            continue
        env = dowel_formula_vars(row, panel_thickness=panel_thickness)
        cur_val = float(getattr(row, fld))
        try:
            val = eval_math_expression(expr, current_value=cur_val, variables=env)
        except ValueError as exc:
            errors[fld] = f"{DOWEL_FIELD_LABELS[fld]}: ошибка формулы «{expr}» ({exc})"
            continue
        lo, hi = DOWEL_FIELD_BOUNDS[fld]
        if val < lo or val > hi:
            errors[fld] = (
                f"{DOWEL_FIELD_LABELS[fld]}={val:g} вне допустимого диапазона [{lo:g}..{hi:g}]"
            )
            continue
        setattr(row, fld, round(float(val), 3))
    return errors


def apply_dowel_cell_input(
    row: DowelParams,
    field_name: str,
    raw: str,
    *,
    panel_thickness: float = 16.0,
) -> tuple[bool, str]:
    """Применяет ввод пользователя (число, формулу или +=/-=) к полю строки ``DowelParams``."""
    fld = str(field_name).lower().strip()
    if fld not in DOWEL_FORMULA_FIELDS:
        return False, f"Неизвестное поле: {field_name}"

    text = str(raw or "").strip()
    backup = row.clone()

    def _rollback(msg: str) -> tuple[bool, str]:
        row.name = backup.name
        for key in DOWEL_FORMULA_FIELDS:
            setattr(row, key, getattr(backup, key))
        row.formulas = dict(backup.formulas)
        return False, msg

    if not text:
        setattr(row, fld, 0.0)
        row.formulas.pop(fld, None)
        errs = recalculate_dowel_row(row, panel_thickness=panel_thickness)
        if errs:
            return _rollback(next(iter(errs.values())))
        return True, ""

    lo, hi = DOWEL_FIELD_BOUNDS[fld]
    env = dowel_formula_vars(row, panel_thickness=panel_thickness)
    cur_val = float(getattr(row, fld))

    if text.startswith(_REL_PREFIXES):
        try:
            val = eval_math_expression(text, current_value=cur_val, variables=env)
        except ValueError as exc:
            return _rollback(f"{DOWEL_FIELD_LABELS[fld]}: ошибка выражения «{text}» ({exc})")
        if val < lo or val > hi:
            return _rollback(
                f"{DOWEL_FIELD_LABELS[fld]}={val:g} вне допустимого диапазона [{lo:g}..{hi:g}]"
            )
        row.formulas.pop(fld, None)
        setattr(row, fld, round(float(val), 3))
        errs = recalculate_dowel_row(row, panel_thickness=panel_thickness)
        if errs:
            return _rollback(next(iter(errs.values())))
        return True, ""

    if is_fastener_formula(text):
        norm = normalize_fastener_formula(text)
        if not norm:
            return _rollback(f"{DOWEL_FIELD_LABELS[fld]}: пустая формула")
        row.formulas[fld] = norm
        errs = recalculate_dowel_row(row, panel_thickness=panel_thickness)
        if errs:
            return _rollback(next(iter(errs.values())))
        return True, ""

    try:
        val = eval_math_expression(text, current_value=cur_val, variables=env)
    except ValueError as exc:
        return _rollback(f"{DOWEL_FIELD_LABELS[fld]}: неверное число «{text}» ({exc})")
    if val < lo or val > hi:
        return _rollback(
            f"{DOWEL_FIELD_LABELS[fld]}={val:g} вне допустимого диапазона [{lo:g}..{hi:g}]"
        )
    row.formulas.pop(fld, None)
    setattr(row, fld, round(float(val), 3))
    errs = recalculate_dowel_row(row, panel_thickness=panel_thickness)
    if errs:
        return _rollback(next(iter(errs.values())))
    return True, ""


def validate_dowel_row(
    row: DowelParams,
    *,
    panel_thickness: float = 16.0,
) -> list[str]:
    """Инженерные предупреждения для строки шканта (не блокирующие сохранение)."""
    warnings: list[str] = []
    t = max(1.0, float(panel_thickness))
    has_d = row.d > 0
    has_face = has_d and row.h1 > 0
    has_edge = has_d and row.h2 > 0
    has_butt = has_d and row.h > 0
    if not (has_face or has_edge or has_butt):
        warnings.append("Все отверстия отключены (диаметр или глубина равны 0)")
        return warnings
    if has_face and row.h1 >= t:
        warnings.append(f"Глубина в пласть H1 ({row.h1:g} мм) ≥ толщины плиты t ({t:g} мм) — сквозной выход")
    if (has_edge or has_butt) and row.y > 0 and (row.y - row.d * 0.5 < 0.5 or row.y + row.d * 0.5 > t - 0.5):
        warnings.append(f"Ось шканта Y ({row.y:g} мм) при ØD={row.d:g} мм выходит к границе плиты t={t:g} мм")
    if has_face and has_edge and row.h > 0 and (row.h1 + row.h2) < row.h - 2.0:
        warnings.append(
            f"Сумма глубин H1+H2 ({row.h1 + row.h2:g} мм) меньше длины отверстий H ({row.h:g} мм)"
        )
    return warnings


def compute_rows_dirty_state(
    current_rows: list[Any],
    saved_rows: list[Any],
    *,
    panel_thickness: float = 16.0,
) -> tuple[bool, set[int]]:
    """Сравнивает текущий список строк с последним сохранённым снимком.

    Поддерживает ``ConfirmatParams``, ``EccentricParams`` и ``DowelParams``.
    Возвращает ``(is_dirty, dirty_row_indices)`` для отображения статуса ``*`` в заголовке и таблице.
    При сравнении формульные строки приводятся к одной толщине ``panel_thickness``, чтобы смена
    толщины плиты в предпросмотре не помечала неизменённые строки как несохранённые.
    """
    def _canonical(row: Any) -> dict[str, Any]:
        c = row.clone()
        if c.formulas:
            if isinstance(c, EccentricParams):
                recalculate_eccentric_row(c, panel_thickness=panel_thickness)
            elif isinstance(c, DowelParams):
                recalculate_dowel_row(c, panel_thickness=panel_thickness)
            else:
                recalculate_confirmat_row(c, panel_thickness=panel_thickness)
        return c.to_dict()

    dirty_indices: set[int] = set()
    saved_dicts = [_canonical(r) for r in (saved_rows or [])]
    for idx, row in enumerate(current_rows or []):
        if idx >= len(saved_dicts) or _canonical(row) != saved_dicts[idx]:
            dirty_indices.add(idx)
    is_dirty = bool(dirty_indices) or len(current_rows or []) != len(saved_dicts)
    return is_dirty, dirty_indices


def format_constructor_title(base_title: str, is_dirty: bool) -> str:
    """Форматирует заголовок окна конструктора с индикатором несохранённых изменений ``*``."""
    clean = str(base_title or "").rstrip(" *")
    return f"{clean} *" if is_dirty else clean


def format_row_number_label(index: int, is_dirty: bool) -> str:
    """Форматирует номер строки в колонке ``№`` (с суффиксом ``*`` для изменённой строки)."""
    return f"{int(index) + 1}*" if is_dirty else str(int(index) + 1)


def default_confirmat_rows() -> list[ConfirmatParams]:
    return [
        ConfirmatParams("Конфирмат 7×50 мм, Zn", 8.0, 5.0, 50.0, 0.0),
    ]


_SESSION_ROWS: list[ConfirmatParams] | None = None
_SESSION_SELECTED_INDEX: int = 0


def _storage_file(custom_path: Path | None = None) -> Path:
    if custom_path is not None:
        return Path(custom_path)
    return user_data_dir() / "fastener_constructor_rows.json"


def load_confirmat_rows(
    custom_path: Path | None = None,
) -> tuple[list[ConfirmatParams], int]:
    """Загружает сохранённые строки конструктора конфирматов и индекс выбранной строки."""
    global _SESSION_ROWS, _SESSION_SELECTED_INDEX
    target = _storage_file(custom_path)
    if target.is_file():
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            raw_rows = raw.get("rows") if isinstance(raw, dict) else None
            if isinstance(raw_rows, list) and raw_rows:
                rows = [
                    ConfirmatParams.from_dict(item)
                    for item in raw_rows
                    if isinstance(item, dict)
                ]
                if rows:
                    sel = int(raw.get("selected_index", 0) or 0)
                    sel = max(0, min(sel, len(rows) - 1))
                    if custom_path is None:
                        _SESSION_ROWS = [r.clone() for r in rows]
                        _SESSION_SELECTED_INDEX = sel
                    return rows, sel
        except Exception:  # noqa: BLE001 — граница JSON I/O
            _log.debug("Could not load fastener_constructor_rows.json", exc_info=True)

    if custom_path is None and _SESSION_ROWS:
        sel = max(0, min(_SESSION_SELECTED_INDEX, len(_SESSION_ROWS) - 1))
        return [r.clone() for r in _SESSION_ROWS], sel

    rows = default_confirmat_rows()
    return rows, 0


def save_confirmat_rows(
    rows: list[ConfirmatParams],
    selected_index: int = 0,
    custom_path: Path | None = None,
) -> None:
    """Сохраняет строки конструктора конфирматов в память и на диск."""
    global _SESSION_ROWS, _SESSION_SELECTED_INDEX
    clean = [r.clone() for r in (rows or [])] or default_confirmat_rows()
    sel = max(0, min(int(selected_index or 0), len(clean) - 1))
    if custom_path is None:
        _SESSION_ROWS = [r.clone() for r in clean]
        _SESSION_SELECTED_INDEX = sel

    target = _storage_file(custom_path)
    payload = {
        "selected_index": sel,
        "rows": [r.to_dict() for r in clean],
    }
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:  # noqa: BLE001 — граница JSON I/O
        _log.debug("Could not save fastener_constructor_rows.json", exc_info=True)


def reset_confirmat_rows(custom_path: Path | None = None) -> None:
    """Сбрасывает пользовательские строки конструктора к значениям по умолчанию."""
    global _SESSION_ROWS, _SESSION_SELECTED_INDEX
    if custom_path is None:
        _SESSION_ROWS = None
        _SESSION_SELECTED_INDEX = 0
    target = _storage_file(custom_path)
    if target.is_file():
        try:
            target.unlink()
        except OSError:
            _log.debug("Could not remove fastener_constructor_rows.json", exc_info=True)


def default_eccentric_rows() -> list[EccentricParams]:
    """Предустановленные эксцентриковые стяжки (Rastex Twister и Rapid S)."""
    return [
        EccentricParams(
            name="Стяжка Rastex (Twister)",
            d1=5.0,
            h1=13.0,
            d=8.0,
            h=34.0,
            d2=15.0,
            h2=13.0,
            x=34.0,
            y=8.0,
            a=0.0,
        ),
        EccentricParams(
            name="Стяжка Rastex (Rapid S)",
            d1=8.0,
            h1=13.0,
            d=8.0,
            h=34.0,
            d2=15.0,
            h2=13.0,
            x=34.0,
            y=8.0,
            a=0.0,
        ),
    ]


_SESSION_ECCENTRIC_ROWS: list[EccentricParams] | None = None
_SESSION_ECCENTRIC_SELECTED_INDEX: int = 0


def _eccentric_storage_file(custom_path: Path | None = None) -> Path:
    if custom_path is not None:
        return Path(custom_path)
    return user_data_dir() / "fastener_constructor_eccentric_rows.json"


def load_eccentric_rows(
    custom_path: Path | None = None,
) -> tuple[list[EccentricParams], int]:
    """Загружает сохранённые строки конструктора эксцентриковых стяжек и индекс выбранной строки."""
    global _SESSION_ECCENTRIC_ROWS, _SESSION_ECCENTRIC_SELECTED_INDEX
    target = _eccentric_storage_file(custom_path)
    if target.is_file():
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            raw_rows = raw.get("rows") if isinstance(raw, dict) else None
            if isinstance(raw_rows, list) and raw_rows:
                rows = [
                    EccentricParams.from_dict(item)
                    for item in raw_rows
                    if isinstance(item, dict)
                ]
                if rows:
                    sel = int(raw.get("selected_index", 0) or 0)
                    sel = max(0, min(sel, len(rows) - 1))
                    if custom_path is None:
                        _SESSION_ECCENTRIC_ROWS = [r.clone() for r in rows]
                        _SESSION_ECCENTRIC_SELECTED_INDEX = sel
                    return rows, sel
        except Exception:  # noqa: BLE001 — граница JSON I/O
            _log.debug("Could not load fastener_constructor_eccentric_rows.json", exc_info=True)

    if custom_path is None and _SESSION_ECCENTRIC_ROWS:
        sel = max(0, min(_SESSION_ECCENTRIC_SELECTED_INDEX, len(_SESSION_ECCENTRIC_ROWS) - 1))
        return [r.clone() for r in _SESSION_ECCENTRIC_ROWS], sel

    return default_eccentric_rows(), 0


def save_eccentric_rows(
    rows: list[EccentricParams],
    selected_index: int = 0,
    custom_path: Path | None = None,
) -> None:
    """Сохраняет строки конструктора эксцентриковых стяжек в память и на диск."""
    global _SESSION_ECCENTRIC_ROWS, _SESSION_ECCENTRIC_SELECTED_INDEX
    clean = [r.clone() for r in (rows or [])] or default_eccentric_rows()
    sel = max(0, min(int(selected_index or 0), len(clean) - 1))
    if custom_path is None:
        _SESSION_ECCENTRIC_ROWS = [r.clone() for r in clean]
        _SESSION_ECCENTRIC_SELECTED_INDEX = sel

    target = _eccentric_storage_file(custom_path)
    payload = {
        "selected_index": sel,
        "rows": [r.to_dict() for r in clean],
    }
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:  # noqa: BLE001 — граница JSON I/O
        _log.debug("Could not save fastener_constructor_eccentric_rows.json", exc_info=True)


def reset_eccentric_rows(custom_path: Path | None = None) -> None:
    """Сбрасывает пользовательские строки эксцентриковых стяжек к значениям по умолчанию."""
    global _SESSION_ECCENTRIC_ROWS, _SESSION_ECCENTRIC_SELECTED_INDEX
    if custom_path is None:
        _SESSION_ECCENTRIC_ROWS = None
        _SESSION_ECCENTRIC_SELECTED_INDEX = 0
    target = _eccentric_storage_file(custom_path)
    if target.is_file():
        try:
            target.unlink()
        except OSError:
            _log.debug("Could not remove fastener_constructor_eccentric_rows.json", exc_info=True)


def default_dowel_rows() -> list[DowelParams]:
    """Предустановленные шканты (8×35 и 10×35 для плиты S=16 мм)."""
    return [
        DowelParams(
            name="Шкант 8×35 (S=16)",
            d=8.0,
            h=38.0,
            h1=12.0,
            h2=26.0,
            y=8.0,
        ),
        DowelParams(
            name="Шкант 10×35 (S=16)",
            d=10.0,
            h=38.0,
            h1=12.0,
            h2=26.0,
            y=8.0,
        ),
    ]


_SESSION_DOWEL_ROWS: list[DowelParams] | None = None
_SESSION_DOWEL_SELECTED_INDEX: int = 0


def _dowel_storage_file(custom_path: Path | None = None) -> Path:
    if custom_path is not None:
        return Path(custom_path)
    return user_data_dir() / "fastener_constructor_dowel_rows.json"


def load_dowel_rows(
    custom_path: Path | None = None,
) -> tuple[list[DowelParams], int]:
    """Загружает сохранённые строки конструктора шкантов и индекс выбранной строки."""
    global _SESSION_DOWEL_ROWS, _SESSION_DOWEL_SELECTED_INDEX
    target = _dowel_storage_file(custom_path)
    if target.is_file():
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            raw_rows = raw.get("rows") if isinstance(raw, dict) else None
            if isinstance(raw_rows, list) and raw_rows:
                rows = [
                    DowelParams.from_dict(item)
                    for item in raw_rows
                    if isinstance(item, dict)
                ]
                if rows:
                    sel = int(raw.get("selected_index", 0) or 0)
                    sel = max(0, min(sel, len(rows) - 1))
                    if custom_path is None:
                        _SESSION_DOWEL_ROWS = [r.clone() for r in rows]
                        _SESSION_DOWEL_SELECTED_INDEX = sel
                    return rows, sel
        except Exception:  # noqa: BLE001 — граница JSON I/O
            _log.debug("Could not load fastener_constructor_dowel_rows.json", exc_info=True)

    if custom_path is None and _SESSION_DOWEL_ROWS:
        sel = max(0, min(_SESSION_DOWEL_SELECTED_INDEX, len(_SESSION_DOWEL_ROWS) - 1))
        return [r.clone() for r in _SESSION_DOWEL_ROWS], sel

    return default_dowel_rows(), 0


def save_dowel_rows(
    rows: list[DowelParams],
    selected_index: int = 0,
    custom_path: Path | None = None,
) -> None:
    """Сохраняет строки конструктора шкантов в память и на диск."""
    global _SESSION_DOWEL_ROWS, _SESSION_DOWEL_SELECTED_INDEX
    clean = [r.clone() for r in (rows or [])] or default_dowel_rows()
    sel = max(0, min(int(selected_index or 0), len(clean) - 1))
    if custom_path is None:
        _SESSION_DOWEL_ROWS = [r.clone() for r in clean]
        _SESSION_DOWEL_SELECTED_INDEX = sel

    target = _dowel_storage_file(custom_path)
    payload = {
        "selected_index": sel,
        "rows": [r.to_dict() for r in clean],
    }
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:  # noqa: BLE001 — граница JSON I/O
        _log.debug("Could not save fastener_constructor_dowel_rows.json", exc_info=True)


def reset_dowel_rows(custom_path: Path | None = None) -> None:
    """Сбрасывает пользовательские строки шкантов к значениям по умолчанию."""
    global _SESSION_DOWEL_ROWS, _SESSION_DOWEL_SELECTED_INDEX
    if custom_path is None:
        _SESSION_DOWEL_ROWS = None
        _SESSION_DOWEL_SELECTED_INDEX = 0
    target = _dowel_storage_file(custom_path)
    if target.is_file():
        try:
            target.unlink()
        except OSError:
            _log.debug("Could not remove fastener_constructor_dowel_rows.json", exc_info=True)


def list_constructor_fasteners(
    *,
    custom_path: Path | None = None,
    panel_thickness: float = 16.0,
    confirmat_rows: list[ConfirmatParams] | None = None,
    eccentric_rows: list[EccentricParams] | None = None,
    eccentric_custom_path: Path | None = None,
    include_eccentric: bool | None = None,
    dowel_rows: list[DowelParams] | None = None,
    dowel_custom_path: Path | None = None,
    include_dowel: bool | None = None,
) -> list[dict[str, Any]]:
    """Возвращает единый список параметрической фурнитуры Конструктора (без Библиотеки материалов).

    Включает параметрические конфирматы (``ctor_conf_*``), эксцентриковые стяжки (``ctor_ecc_*``)
    и шканты (``ctor_dowel_*``). Если явно переданы только отдельные списки строк без флагов
    ``include_*``, возвращает только переданные категории для обратной совместимости.
    """
    if confirmat_rows is not None:
        c_rows = [r.clone() for r in confirmat_rows] or default_confirmat_rows()
    else:
        c_rows, _ = load_confirmat_rows(custom_path=custom_path)

    items: list[dict[str, Any]] = []
    for idx, row in enumerate(c_rows, start=1):
        d = row.to_selected_fastener_dict(panel_thickness=panel_thickness)
        d["fastener_id"] = f"ctor_conf_{idx}"
        d["source"] = "Параметрическая"
        d["type_label"] = "Конфирмат"
        d["article"] = ""
        items.append(d)

    want_eccentric = (
        bool(include_eccentric)
        if include_eccentric is not None
        else (eccentric_rows is not None or (confirmat_rows is None and dowel_rows is None))
    )
    if want_eccentric:
        if eccentric_rows is not None:
            e_rows = [r.clone() for r in eccentric_rows] or default_eccentric_rows()
        else:
            e_rows, _ = load_eccentric_rows(custom_path=eccentric_custom_path)
        for idx, e_row in enumerate(e_rows, start=1):
            ed = e_row.to_selected_fastener_dict(panel_thickness=panel_thickness)
            ed["fastener_id"] = f"ctor_ecc_{idx}"
            ed["source"] = "Параметрическая"
            ed["type_label"] = "Эксцентриковая стяжка"
            ed["article"] = ""
            items.append(ed)

    want_dowel = (
        bool(include_dowel)
        if include_dowel is not None
        else (dowel_rows is not None or (confirmat_rows is None and eccentric_rows is None))
    )
    if want_dowel:
        if dowel_rows is not None:
            dw_rows = [r.clone() for r in dowel_rows] or default_dowel_rows()
        else:
            dw_rows, _ = load_dowel_rows(custom_path=dowel_custom_path)
        for idx, dw_row in enumerate(dw_rows, start=1):
            dd = dw_row.to_selected_fastener_dict(panel_thickness=panel_thickness)
            dd["fastener_id"] = f"ctor_dowel_{idx}"
            dd["source"] = "Параметрическая"
            dd["type_label"] = "Шкант"
            dd["article"] = ""
            items.append(dd)

    return items


def find_constructor_fastener(
    fastener_id: str = "",
    name: str = "",
    *,
    constructor_fasteners: list[dict[str, Any]] | None = None,
    custom_path: Path | None = None,
    panel_thickness: float = 16.0,
) -> dict[str, Any] | None:
    """Находит параметрическую фурнитуру Конструктора по ``fastener_id`` или наименованию."""
    items = (
        list(constructor_fasteners)
        if constructor_fasteners is not None
        else list_constructor_fasteners(custom_path=custom_path, panel_thickness=panel_thickness)
    )
    fid = str(fastener_id or "").strip()
    if fid:
        for item in items:
            if str(item.get("fastener_id") or "").strip() == fid:
                return dict(item)
    clean_name = str(name or "").strip()
    if clean_name:
        for item in items:
            if str(item.get("name") or "").strip() == clean_name:
                return dict(item)
        low = clean_name.lower()
        for item in items:
            if str(item.get("name") or "").strip().lower() == low:
                return dict(item)
    return None

