"""Модели параметров и инженерная валидация строк конструктора крепежа."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from domain.fastener_formulas import (
    DOWEL_FIELD_BOUNDS,
    DOWEL_FIELD_LABELS,
    DOWEL_FORMULA_FIELDS,
    ECCENTRIC_FIELD_BOUNDS,
    ECCENTRIC_FIELD_LABELS,
    ECCENTRIC_FORMULA_FIELDS,
    FASTENER_FIELD_BOUNDS,
    FASTENER_FIELD_LABELS,
    FASTENER_FORMULA_FIELDS,
    HINGE_FIELD_BOUNDS,
    HINGE_FIELD_LABELS,
    HINGE_FORMULA_FIELDS,
    apply_typed_cell_input,
    normalize_fastener_formula,
    recalculate_typed_row,
)
from domain.fastener_corner_bracket import (
    CornerBracketParams,
    recalculate_corner_bracket_row,
)
from domain.fastener_double_minifix import (
    DoubleMinifixParams,
    recalculate_double_minifix_row,
)
from domain.fastener_shelf_pin import ShelfPinParams, recalculate_shelf_pin_row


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
    """Пересчитывает все формульные поля строки ``row`` в топологическом порядке."""
    return recalculate_typed_row(
        row,
        fields=FASTENER_FORMULA_FIELDS,
        labels=FASTENER_FIELD_LABELS,
        bounds=FASTENER_FIELD_BOUNDS,
        vars_fn=fastener_formula_vars,
        panel_thickness=panel_thickness,
    )


def apply_fastener_cell_input(
    row: ConfirmatParams,
    field_name: str,
    raw: str,
    *,
    panel_thickness: float = 16.0,
) -> tuple[bool, str]:
    """Применяет пользовательский ввод (число, формулу или +=/-=) к полю строки ``row``."""
    return apply_typed_cell_input(
        row,
        field_name,
        raw,
        fields=FASTENER_FORMULA_FIELDS,
        labels=FASTENER_FIELD_LABELS,
        bounds=FASTENER_FIELD_BOUNDS,
        vars_fn=fastener_formula_vars,
        recalc_fn=recalculate_confirmat_row,
        panel_thickness=panel_thickness,
        empty_allowed_fields=frozenset({"h1"}),
    )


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
    return recalculate_typed_row(
        row,
        fields=ECCENTRIC_FORMULA_FIELDS,
        labels=ECCENTRIC_FIELD_LABELS,
        bounds=ECCENTRIC_FIELD_BOUNDS,
        vars_fn=eccentric_formula_vars,
        panel_thickness=panel_thickness,
    )


def apply_eccentric_cell_input(
    row: EccentricParams,
    field_name: str,
    raw: str,
    *,
    panel_thickness: float = 16.0,
) -> tuple[bool, str]:
    """Применяет ввод пользователя (число, формулу или +=/-=) к полю строки ``EccentricParams``."""
    return apply_typed_cell_input(
        row,
        field_name,
        raw,
        fields=ECCENTRIC_FORMULA_FIELDS,
        labels=ECCENTRIC_FIELD_LABELS,
        bounds=ECCENTRIC_FIELD_BOUNDS,
        vars_fn=eccentric_formula_vars,
        recalc_fn=recalculate_eccentric_row,
        panel_thickness=panel_thickness,
    )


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
    return recalculate_typed_row(
        row,
        fields=DOWEL_FORMULA_FIELDS,
        labels=DOWEL_FIELD_LABELS,
        bounds=DOWEL_FIELD_BOUNDS,
        vars_fn=dowel_formula_vars,
        panel_thickness=panel_thickness,
    )


def apply_dowel_cell_input(
    row: DowelParams,
    field_name: str,
    raw: str,
    *,
    panel_thickness: float = 16.0,
) -> tuple[bool, str]:
    """Применяет ввод пользователя (число, формулу или +=/-=) к полю строки ``DowelParams``."""
    return apply_typed_cell_input(
        row,
        field_name,
        raw,
        fields=DOWEL_FORMULA_FIELDS,
        labels=DOWEL_FIELD_LABELS,
        bounds=DOWEL_FIELD_BOUNDS,
        vars_fn=dowel_formula_vars,
        recalc_fn=recalculate_dowel_row,
        panel_thickness=panel_thickness,
    )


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


@dataclass
class HingeParams:
    """Параметры мебельной петли (обычной 90° и терминальной 180° для фальш-панелей).

    Единицы измерения — мм:
    - ``d``, ``h``, ``y`` — диаметр чашки, глубина чашки и отступ центра чашки от базового края;
    - ``d1``, ``h1``, ``y1``, ``a1`` — крепёжные отверстия фланца чашки (смещение ``Y + Y1``, межосевое ``A1``);
    - ``d2``, ``h2``, ``a2``, ``x1``, ``x2``, ``x3`` — отверстия ответной планки на боковине / фальш-панели;
    - ``d3``, ``h3`` — центральное отверстие ответной планки на расстоянии ``X2``.
    Любой диаметр или глубина ``0`` отключает соответствующую группу отверстий.
    """

    name: str = "MAKMART Corso Петля 105 накладная с доводчиком, Clip-on"
    d: float = 35.0
    h: float = 14.0
    y: float = 22.0
    d1: float = 0.0
    h1: float = 0.0
    y1: float = 9.5
    a1: float = 45.0
    d2: float = 3.0
    h2: float = 1.0
    a2: float = 0.0
    x1: float = 20.0
    x2: float = 0.0
    x3: float = 52.0
    d3: float = 0.0
    h3: float = 0.0
    formulas: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        clean: dict[str, str] = {}
        if isinstance(self.formulas, dict):
            for k, v in self.formulas.items():
                key = str(k).lower().strip()
                norm = normalize_fastener_formula(str(v or ""))
                if key in HINGE_FORMULA_FIELDS and norm:
                    clean[key] = norm
        self.formulas = clean

    def clone(self) -> "HingeParams":
        return HingeParams(
            name=str(self.name),
            d=float(self.d),
            h=float(self.h),
            y=float(self.y),
            d1=float(self.d1),
            h1=float(self.h1),
            y1=float(self.y1),
            a1=float(self.a1),
            d2=float(self.d2),
            h2=float(self.h2),
            a2=float(self.a2),
            x1=float(self.x1),
            x2=float(self.x2),
            x3=float(self.x3),
            d3=float(self.d3),
            h3=float(self.h3),
            formulas=dict(self.formulas),
        )

    def has_formula(self, field_name: str) -> bool:
        return str(field_name).lower() in self.formulas

    def formula_for(self, field_name: str) -> str:
        return self.formulas.get(str(field_name).lower(), "")

    def is_terminal_default(self) -> bool:
        """True, если строка по имени или геометрии относится к терминальной (180°) петле."""
        low = str(self.name or "").lower()
        if "терминальн" in low or "180" in low or "фальш" in low:
            return True
        return self.x2 > 0.0 and self.a2 > 0.0 and self.x1 <= 0.0 and self.x3 <= 0.0

    def hinge_params_dict(self) -> dict[str, float]:
        """Словарь всех 15 числовых параметров петли (мм)."""
        return {k: float(getattr(self, k)) for k in HINGE_FORMULA_FIELDS}

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": str(self.name),
            **self.hinge_params_dict(),
            "type": "hinge",
        }
        if self.formulas:
            out["formulas"] = {k: self.formulas[k] for k in HINGE_FORMULA_FIELDS if k in self.formulas}
        return out

    def to_selected_fastener_dict(self, panel_thickness: float = 16.0) -> dict[str, Any]:
        """Словарь параметров петли для Viewport3D, JointRecord и make_hinge_holes."""
        resolved = self.clone()
        if resolved.formulas:
            recalculate_hinge_row(resolved, panel_thickness=panel_thickness)
        out = resolved.to_dict()
        eff_dia = (
            float(resolved.d)
            if resolved.d > 0
            else (float(resolved.d2) if resolved.d2 > 0 else float(resolved.d1))
        )
        eff_dep = (
            float(resolved.h)
            if resolved.h > 0
            else (float(resolved.h2) if resolved.h2 > 0 else float(resolved.h1))
        )
        out["diameter"] = eff_dia
        out["depth"] = eff_dep
        out["drill_face_diameter"] = float(resolved.d)
        out["drill_face_depth"] = float(resolved.h)
        out["drill_through"] = False
        out["fastener_type"] = "hinge"
        out["hinge_params"] = resolved.hinge_params_dict()
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "HingeParams":
        if isinstance(data, cls):
            return data.clone()
        raw_formulas = data.get("formulas")
        formulas = raw_formulas if isinstance(raw_formulas, dict) else {}
        obj = cls(
            name=str(data.get("name") or "MAKMART Corso Петля 105 накладная с доводчиком, Clip-on"),
            d=max(0.0, float(data.get("d", 35.0))),
            h=max(0.0, float(data.get("h", 14.0))),
            y=max(0.0, float(data.get("y", 22.0))),
            d1=max(0.0, float(data.get("d1", 0.0))),
            h1=max(0.0, float(data.get("h1", 0.0))),
            y1=max(0.0, float(data.get("y1", 9.5))),
            a1=max(0.0, float(data.get("a1", 45.0))),
            d2=max(0.0, float(data.get("d2", 3.0))),
            h2=max(0.0, float(data.get("h2", 1.0))),
            a2=max(0.0, float(data.get("a2", 0.0))),
            x1=max(0.0, float(data.get("x1", 20.0))),
            x2=max(0.0, float(data.get("x2", 0.0))),
            x3=max(0.0, float(data.get("x3", 52.0))),
            d3=max(0.0, float(data.get("d3", 0.0))),
            h3=max(0.0, float(data.get("h3", 0.0))),
            formulas=formulas,
        )
        if obj.formulas:
            recalculate_hinge_row(obj, panel_thickness=16.0)
        return obj


def hinge_formula_vars(
    row: HingeParams,
    *,
    panel_thickness: float = 16.0,
) -> dict[str, float]:
    """Словарь переменных для вычисления формул в строке петли."""
    env = row.hinge_params_dict()
    env["t"] = max(1.0, float(panel_thickness))
    return env

def recalculate_hinge_row(
    row: HingeParams,
    *,
    panel_thickness: float = 16.0,
) -> dict[str, str]:
    """Пересчитывает формульные поля строки ``HingeParams`` в топологическом порядке."""
    return recalculate_typed_row(
        row,
        fields=HINGE_FORMULA_FIELDS,
        labels=HINGE_FIELD_LABELS,
        bounds=HINGE_FIELD_BOUNDS,
        vars_fn=hinge_formula_vars,
        panel_thickness=panel_thickness,
    )


def apply_hinge_cell_input(
    row: HingeParams,
    field_name: str,
    raw: str,
    *,
    panel_thickness: float = 16.0,
) -> tuple[bool, str]:
    """Применяет ввод пользователя (число, формулу или +=/-=) к полю строки ``HingeParams``."""
    return apply_typed_cell_input(
        row,
        field_name,
        raw,
        fields=HINGE_FORMULA_FIELDS,
        labels=HINGE_FIELD_LABELS,
        bounds=HINGE_FIELD_BOUNDS,
        vars_fn=hinge_formula_vars,
        recalc_fn=recalculate_hinge_row,
        panel_thickness=panel_thickness,
    )


def validate_hinge_row(
    row: HingeParams,
    *,
    panel_thickness: float = 16.0,
) -> list[str]:
    """Инженерные предупреждения для строки петли (не блокирующие сохранение)."""
    warnings: list[str] = []
    t = max(1.0, float(panel_thickness))
    has_cup = row.d > 0 and row.h > 0
    has_cup_screws = row.d1 > 0 and row.h1 > 0
    has_plate_pos = row.x1 > 0 or row.x2 > 0 or row.x3 > 0
    has_plate = row.d2 > 0 and row.h2 > 0 and has_plate_pos
    has_plate_center = row.d3 > 0 and row.h3 > 0 and row.x2 > 0
    if not (has_cup or has_cup_screws or has_plate or has_plate_center):
        warnings.append("Все отверстия петли отключены (диаметры или глубины равны 0)")
        return warnings
    if has_cup and row.h >= t:
        warnings.append(f"Глубина чашки H ({row.h:g} мм) ≥ толщины плиты t ({t:g} мм) — сквозной выход")
    if has_cup_screws and row.h1 >= t:
        warnings.append(f"Глубина винтов чашки H1 ({row.h1:g} мм) ≥ толщины плиты t ({t:g} мм) — сквозной выход")
    if has_plate and row.h2 >= t:
        warnings.append(f"Глубина планки H2 ({row.h2:g} мм) ≥ толщины плиты t ({t:g} мм) — сквозной выход")
    if has_plate_center and row.h3 >= t:
        warnings.append(f"Глубина центр. отв. H3 ({row.h3:g} мм) ≥ толщины плиты t ({t:g} мм) — сквозной выход")
    if has_cup and (row.y - row.d * 0.5) < 2.0:
        warnings.append(
            f"Чашка ØD={row.d:g} мм при Y={row.y:g} мм подходит слишком близко к краю фасада (< 2 мм)"
        )
    return warnings


def compute_rows_dirty_state(
    current_rows: list[Any],
    saved_rows: list[Any],
    *,
    panel_thickness: float = 16.0,
) -> tuple[bool, set[int]]:
    """Сравнивает текущий список строк с последним сохранённым снимком.

    Поддерживает ``ConfirmatParams``, ``EccentricParams``, ``DowelParams``, ``HingeParams``,
    ``ShelfPinParams``, ``CornerBracketParams`` и ``DoubleMinifixParams``.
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
            elif isinstance(c, HingeParams):
                recalculate_hinge_row(c, panel_thickness=panel_thickness)
            elif isinstance(c, ShelfPinParams):
                recalculate_shelf_pin_row(c, panel_thickness=panel_thickness)
            elif isinstance(c, CornerBracketParams):
                recalculate_corner_bracket_row(c, panel_thickness=panel_thickness)
            elif isinstance(c, DoubleMinifixParams):
                recalculate_double_minifix_row(c, panel_thickness=panel_thickness)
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
