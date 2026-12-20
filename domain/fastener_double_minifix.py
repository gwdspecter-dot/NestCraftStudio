"""Модель параметров, валидация, пресеты и JSON-персистентность двухсторонних стяжек конструктора."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import logging
from pathlib import Path
from typing import Any

from domain.fastener_formulas import (
    DOUBLE_MINIFIX_FIELD_BOUNDS,
    DOUBLE_MINIFIX_FIELD_LABELS,
    DOUBLE_MINIFIX_FORMULA_FIELDS,
    apply_typed_cell_input,
    normalize_fastener_formula,
    recalculate_typed_row,
)
from domain.ports import get_workspace_subdir

_log = logging.getLogger("nestcraft.fastener_double_minifix")


@dataclass
class DoubleMinifixParams:
    """Параметры двухсторонней стяжки (торец-торец и сквозь перегородку, все размеры в мм)."""

    name: str = "FORZA FIX Эксцентрик для плит"
    d: float = 8.0      # диаметр штока и сквозного отверстия в перегородке
    h: float = 56.0     # общая длина сверления под шток (от дна до дна)
    h2: float = 28.0    # глубина сверления под шток в торец панели
    d1: float = 15.0    # диаметр чашки эксцентрика
    h1: float = 12.5    # глубина чашки эксцентрика
    x: float = 34.0     # отступ центра чашки от торца панели
    y: float = 8.0      # смещение оси штока от пласти со стороны чашки
    a: float = 68.0     # межосевое расстояние между центрами чашек
    formulas: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        clean: dict[str, str] = {}
        if isinstance(self.formulas, dict):
            for k, v in self.formulas.items():
                key = str(k).lower().strip()
                norm = normalize_fastener_formula(str(v or ""))
                if key in DOUBLE_MINIFIX_FORMULA_FIELDS and norm:
                    clean[key] = norm
        self.formulas = clean

    def clone(self) -> "DoubleMinifixParams":
        return DoubleMinifixParams(
            name=str(self.name),
            d=float(self.d),
            h=float(self.h),
            h2=float(self.h2),
            d1=float(self.d1),
            h1=float(self.h1),
            x=float(self.x),
            y=float(self.y),
            a=float(self.a),
            formulas=dict(self.formulas),
        )

    def has_formula(self, field_name: str) -> bool:
        return str(field_name).lower() in self.formulas

    def formula_for(self, field_name: str) -> str:
        return self.formulas.get(str(field_name).lower(), "")

    def double_minifix_params_dict(self) -> dict[str, float]:
        """Словарь числовых параметров двухсторонней стяжки для 3D-присадки и схем."""
        return {
            "d": float(self.d),
            "h": float(self.h),
            "h2": float(self.h2),
            "d1": float(self.d1),
            "h1": float(self.h1),
            "x": float(self.x),
            "y": float(self.y),
            "a": float(self.a),
        }

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": str(self.name),
            "d": float(self.d),
            "h": float(self.h),
            "h2": float(self.h2),
            "d1": float(self.d1),
            "h1": float(self.h1),
            "x": float(self.x),
            "y": float(self.y),
            "a": float(self.a),
            "type": "double_minifix",
        }
        if self.formulas:
            out["formulas"] = {
                k: self.formulas[k] for k in DOUBLE_MINIFIX_FORMULA_FIELDS if k in self.formulas
            }
        return out

    def to_selected_fastener_dict(self, panel_thickness: float = 16.0) -> dict[str, Any]:
        """Словарь параметров двухсторонней стяжки для Viewport3D, JointRecord и 3D-присадки."""
        resolved = self.clone()
        if resolved.formulas:
            recalculate_double_minifix_row(resolved, panel_thickness=panel_thickness)
        dm = resolved.double_minifix_params_dict()
        out = resolved.to_dict()
        out["diameter"] = float(resolved.d)
        out["depth"] = float(resolved.h)
        out["drill_face_diameter"] = float(resolved.d1)
        out["drill_face_depth"] = float(resolved.h1)
        out["drill_edge_diameter"] = float(resolved.d)
        out["drill_edge_depth"] = float(resolved.h2)
        out["drill_through"] = False
        out["double_minifix_params"] = dm
        out["fastener_type"] = "double_minifix"
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DoubleMinifixParams":
        if isinstance(data, cls):
            return data.clone()
        raw_formulas = data.get("formulas")
        formulas = raw_formulas if isinstance(raw_formulas, dict) else {}
        obj = cls(
            name=str(data.get("name") or "FORZA FIX Эксцентрик для плит"),
            d=max(0.0, float(data.get("d", 8.0))),
            h=max(0.0, float(data.get("h", 56.0))),
            h2=max(0.0, float(data.get("h2", 28.0))),
            d1=max(0.0, float(data.get("d1", 15.0))),
            h1=max(0.0, float(data.get("h1", 12.5))),
            x=max(0.0, float(data.get("x", 34.0))),
            y=max(0.0, float(data.get("y", 8.0))),
            a=max(0.0, float(data.get("a", 68.0))),
            formulas=formulas,
        )
        if obj.formulas:
            recalculate_double_minifix_row(obj, panel_thickness=16.0)
        return obj


def double_minifix_formula_vars(
    row: DoubleMinifixParams,
    *,
    panel_thickness: float = 16.0,
) -> dict[str, float]:
    """Словарь переменных для вычисления формул в строке двухсторонней стяжки."""
    return {
        "d": float(row.d),
        "h": float(row.h),
        "h2": float(row.h2),
        "d1": float(row.d1),
        "h1": float(row.h1),
        "x": float(row.x),
        "y": float(row.y),
        "a": float(row.a),
        "t": max(1.0, float(panel_thickness)),
    }


def recalculate_double_minifix_row(
    row: DoubleMinifixParams,
    *,
    panel_thickness: float = 16.0,
) -> dict[str, str]:
    """Пересчитывает формульные поля строки ``DoubleMinifixParams`` в топологическом порядке."""
    return recalculate_typed_row(
        row,
        fields=DOUBLE_MINIFIX_FORMULA_FIELDS,
        labels=DOUBLE_MINIFIX_FIELD_LABELS,
        bounds=DOUBLE_MINIFIX_FIELD_BOUNDS,
        vars_fn=double_minifix_formula_vars,
        panel_thickness=panel_thickness,
    )


def apply_double_minifix_cell_input(
    row: DoubleMinifixParams,
    field_name: str,
    raw: str,
    *,
    panel_thickness: float = 16.0,
) -> tuple[bool, str]:
    """Применяет ввод пользователя (число, формулу или +=/-=) к полю строки ``DoubleMinifixParams``."""
    return apply_typed_cell_input(
        row,
        field_name,
        raw,
        fields=DOUBLE_MINIFIX_FORMULA_FIELDS,
        labels=DOUBLE_MINIFIX_FIELD_LABELS,
        bounds=DOUBLE_MINIFIX_FIELD_BOUNDS,
        vars_fn=double_minifix_formula_vars,
        recalc_fn=recalculate_double_minifix_row,
        panel_thickness=panel_thickness,
    )


def validate_double_minifix_row(
    row: DoubleMinifixParams,
    *,
    panel_thickness: float = 16.0,
) -> list[str]:
    """Инженерные предупреждения для строки двухсторонней стяжки (не блокирующие сохранение)."""
    warnings: list[str] = []
    t = max(1.0, float(panel_thickness))
    has_rod = row.d > 0.0 and (row.h > 0.0 or row.h2 > 0.0)
    has_cam = row.d1 > 0.0 and row.h1 > 0.0
    if not has_rod and not has_cam:
        warnings.append("Все отверстия двухсторонней стяжки отключены (D/H/H2 и D1/H1 равны 0)")
        return warnings
    if has_cam and row.h1 >= t:
        warnings.append(
            f"Глубина чашки H1 ({row.h1:g} мм) ≥ толщины плиты t ({t:g} мм) — сквозной выход"
        )
    elif has_cam and row.h1 > t - 3.0:
        warnings.append(
            f"Остаток стенки под чашкой H1 ({t - row.h1:g} мм) меньше 3 мм"
        )
    if has_rod and (row.y - row.d * 0.5 < 0.0 or row.y + row.d * 0.5 > t):
        warnings.append(
            f"Ось штока Y ({row.y:g} мм) при ØD={row.d:g} мм выходит за пределы толщины плиты t ({t:g} мм)"
        )
    if has_rod and has_cam:
        edge_d = row.h2 if row.h2 > 0.0 else row.h * 0.5
        cam_x = row.x if row.x > 0.0 else row.a * 0.5
        if cam_x > 0.0 and edge_d + 1e-6 < cam_x - row.d1 * 0.5:
            warnings.append(
                f"Глубина штока H2 ({edge_d:g} мм) не доходит до чашки эксцентрика (X - D1/2 = {cam_x - row.d1 * 0.5:g} мм)"
            )
    if row.a > 0.0 and row.x > 0.0 and row.a + 1e-6 < 2.0 * row.x:
        warnings.append(
            f"Межосевое A ({row.a:g} мм) меньше удвоенного отступа 2·X ({2.0 * row.x:g} мм)"
        )
    return warnings


def default_double_minifix_rows() -> list[DoubleMinifixParams]:
    """Предустановленные двухсторонние стяжки (торец-торец FORZA FIX и сквозь перегородку Rastex 15)."""
    return [
        DoubleMinifixParams(
            name="FORZA FIX Эксцентрик для плит",
            d=8.0,
            h=56.0,
            h2=28.0,
            d1=15.0,
            h1=12.5,
            x=34.0,
            y=8.0,
            a=68.0,
        ),
        DoubleMinifixParams(
            name="Стяжка двухсторонняя Rastex 15 (сквозь перегородку)",
            d=8.0,
            h=88.0,
            h2=36.0,
            d1=15.0,
            h1=12.5,
            x=34.0,
            y=8.0,
            a=84.0,
        ),
    ]


_SESSION_DOUBLE_MINIFIX_ROWS: list[DoubleMinifixParams] | None = None
_SESSION_DOUBLE_MINIFIX_SELECTED_INDEX: int = 0


def _double_minifix_storage_file(custom_path: Path | None = None) -> Path:
    if custom_path is not None:
        return Path(custom_path)
    return get_workspace_subdir("fasteners") / "fastener_constructor_double_minifix_rows.json"


def load_double_minifix_rows(
    custom_path: Path | None = None,
) -> tuple[list[DoubleMinifixParams], int]:
    """Загружает сохранённые строки конструктора двухсторонних стяжек и индекс выбранной строки."""
    global _SESSION_DOUBLE_MINIFIX_ROWS, _SESSION_DOUBLE_MINIFIX_SELECTED_INDEX
    target = _double_minifix_storage_file(custom_path)
    if target.is_file():
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            raw_rows = raw.get("rows") if isinstance(raw, dict) else None
            if isinstance(raw_rows, list) and raw_rows:
                rows = [
                    DoubleMinifixParams.from_dict(item)
                    for item in raw_rows
                    if isinstance(item, dict)
                ]
                if rows:
                    sel = int(raw.get("selected_index", 0) or 0)
                    sel = max(0, min(sel, len(rows) - 1))
                    if custom_path is None:
                        _SESSION_DOUBLE_MINIFIX_ROWS = [r.clone() for r in rows]
                        _SESSION_DOUBLE_MINIFIX_SELECTED_INDEX = sel
                    return rows, sel
        except Exception:  # noqa: BLE001 — граница JSON I/O
            _log.debug("Could not load fastener_constructor_double_minifix_rows.json", exc_info=True)

    if custom_path is None and _SESSION_DOUBLE_MINIFIX_ROWS:
        sel = max(
            0,
            min(_SESSION_DOUBLE_MINIFIX_SELECTED_INDEX, len(_SESSION_DOUBLE_MINIFIX_ROWS) - 1),
        )
        return [r.clone() for r in _SESSION_DOUBLE_MINIFIX_ROWS], sel

    return default_double_minifix_rows(), 0


def save_double_minifix_rows(
    rows: list[DoubleMinifixParams],
    selected_index: int = 0,
    custom_path: Path | None = None,
) -> None:
    """Сохраняет строки конструктора двухсторонних стяжек в память и на диск."""
    global _SESSION_DOUBLE_MINIFIX_ROWS, _SESSION_DOUBLE_MINIFIX_SELECTED_INDEX
    clean = [r.clone() for r in (rows or [])] or default_double_minifix_rows()
    sel = max(0, min(int(selected_index or 0), len(clean) - 1))
    if custom_path is None:
        _SESSION_DOUBLE_MINIFIX_ROWS = [r.clone() for r in clean]
        _SESSION_DOUBLE_MINIFIX_SELECTED_INDEX = sel

    target = _double_minifix_storage_file(custom_path)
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
        _log.debug("Could not save fastener_constructor_double_minifix_rows.json", exc_info=True)


def reset_double_minifix_rows(custom_path: Path | None = None) -> None:
    """Сбрасывает пользовательские строки двухсторонних стяжек к значениям по умолчанию."""
    global _SESSION_DOUBLE_MINIFIX_ROWS, _SESSION_DOUBLE_MINIFIX_SELECTED_INDEX
    if custom_path is None:
        _SESSION_DOUBLE_MINIFIX_ROWS = None
        _SESSION_DOUBLE_MINIFIX_SELECTED_INDEX = 0
    target = _double_minifix_storage_file(custom_path)
    if target.is_file():
        try:
            target.unlink()
        except OSError:
            _log.debug(
                "Could not remove fastener_constructor_double_minifix_rows.json",
                exc_info=True,
            )


def clear_double_minifix_session_cache() -> None:
    """Сбрасывает in-memory кэш строк конструктора двухсторонних стяжек."""
    global _SESSION_DOUBLE_MINIFIX_ROWS, _SESSION_DOUBLE_MINIFIX_SELECTED_INDEX
    _SESSION_DOUBLE_MINIFIX_ROWS = None
    _SESSION_DOUBLE_MINIFIX_SELECTED_INDEX = 0
