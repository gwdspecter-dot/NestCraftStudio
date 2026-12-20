"""Модель параметров, валидация, пресеты и JSON-персистентность полкодержателей конструктора."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import logging
from pathlib import Path
from typing import Any

from domain.fastener_formulas import (
    SHELF_PIN_FIELD_BOUNDS,
    SHELF_PIN_FIELD_LABELS,
    SHELF_PIN_FORMULA_FIELDS,
    apply_typed_cell_input,
    normalize_fastener_formula,
    recalculate_typed_row,
)
from domain.ports import get_workspace_subdir

_log = logging.getLogger("nestcraft.fastener_shelf_pin")


@dataclass
class ShelfPinParams:
    """Параметры полкодержателя (D — диаметр, H — глубина в боковину, Y — смещение от низа полки, мм)."""

    name: str = "Полкодержатель для деревянных полок, оцинкованный"
    d: float = 5.0   # диаметр отверстия в пласть боковины
    h: float = 8.0   # глубина глухого отверстия в пласть боковины
    y: float = 2.5   # смещение оси от нижней пласти полки вниз (+ вниз, - вверх), мм
    formulas: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        clean: dict[str, str] = {}
        if isinstance(self.formulas, dict):
            for k, v in self.formulas.items():
                key = str(k).lower().strip()
                norm = normalize_fastener_formula(str(v or ""))
                if key in SHELF_PIN_FORMULA_FIELDS and norm:
                    clean[key] = norm
        self.formulas = clean

    def clone(self) -> "ShelfPinParams":
        return ShelfPinParams(
            name=str(self.name),
            d=float(self.d),
            h=float(self.h),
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
            "y": float(self.y),
            "type": "shelf_pin",
        }
        if self.formulas:
            out["formulas"] = {k: self.formulas[k] for k in SHELF_PIN_FORMULA_FIELDS if k in self.formulas}
        return out

    def to_selected_fastener_dict(self, panel_thickness: float = 16.0) -> dict[str, Any]:
        """Словарь параметров полкодержателя для Viewport3D, JointRecord и make_joint_holes."""
        resolved = self.clone()
        if resolved.formulas:
            recalculate_shelf_pin_row(resolved, panel_thickness=panel_thickness)
        out = resolved.to_dict()
        out["diameter"] = float(resolved.d)
        out["depth"] = float(resolved.h)
        out["drill_face_diameter"] = float(resolved.d)
        out["drill_face_depth"] = float(resolved.h)
        out["drill_edge_diameter"] = 0.0
        out["drill_edge_depth"] = 0.0
        out["drill_through"] = False
        out["shelf_pin_offset_y"] = float(resolved.y)
        out["fastener_type"] = "shelf_pin"
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ShelfPinParams":
        if isinstance(data, cls):
            return data.clone()
        raw_formulas = data.get("formulas")
        formulas = raw_formulas if isinstance(raw_formulas, dict) else {}
        lo_y, hi_y = SHELF_PIN_FIELD_BOUNDS["y"]
        y_val = max(lo_y, min(hi_y, float(data.get("y", 2.5))))
        obj = cls(
            name=str(data.get("name") or "Полкодержатель для деревянных полок, оцинкованный"),
            d=max(0.0, float(data.get("d", 5.0))),
            h=max(0.0, float(data.get("h", 8.0))),
            y=y_val,
            formulas=formulas,
        )
        if obj.formulas:
            recalculate_shelf_pin_row(obj, panel_thickness=16.0)
        return obj


def shelf_pin_formula_vars(
    row: ShelfPinParams,
    *,
    panel_thickness: float = 16.0,
) -> dict[str, float]:
    """Словарь переменных для вычисления формул в строке полкодержателя."""
    return {
        "d": float(row.d),
        "h": float(row.h),
        "y": float(row.y),
        "t": max(1.0, float(panel_thickness)),
    }


def recalculate_shelf_pin_row(
    row: ShelfPinParams,
    *,
    panel_thickness: float = 16.0,
) -> dict[str, str]:
    """Пересчитывает формульные поля строки ``ShelfPinParams`` в топологическом порядке."""
    return recalculate_typed_row(
        row,
        fields=SHELF_PIN_FORMULA_FIELDS,
        labels=SHELF_PIN_FIELD_LABELS,
        bounds=SHELF_PIN_FIELD_BOUNDS,
        vars_fn=shelf_pin_formula_vars,
        panel_thickness=panel_thickness,
    )


def apply_shelf_pin_cell_input(
    row: ShelfPinParams,
    field_name: str,
    raw: str,
    *,
    panel_thickness: float = 16.0,
) -> tuple[bool, str]:
    """Применяет ввод пользователя (число, формулу или +=/-=) к полю строки ``ShelfPinParams``."""
    return apply_typed_cell_input(
        row,
        field_name,
        raw,
        fields=SHELF_PIN_FORMULA_FIELDS,
        labels=SHELF_PIN_FIELD_LABELS,
        bounds=SHELF_PIN_FIELD_BOUNDS,
        vars_fn=shelf_pin_formula_vars,
        recalc_fn=recalculate_shelf_pin_row,
        panel_thickness=panel_thickness,
    )


def validate_shelf_pin_row(
    row: ShelfPinParams,
    *,
    panel_thickness: float = 16.0,
) -> list[str]:
    """Инженерные предупреждения для строки полкодержателя (не блокирующие сохранение)."""
    warnings: list[str] = []
    t = max(1.0, float(panel_thickness))
    if row.d <= 0.0 or row.h <= 0.0:
        warnings.append("Отверстие под полкодержатель отключено (D=0 или H=0)")
        return warnings
    if row.h >= t:
        warnings.append(
            f"Глубина сверления H ({row.h:g} мм) ≥ толщины плиты t ({t:g} мм) — сквозной выход"
        )
    elif row.h > t - 3.0:
        warnings.append(
            f"Остаток стенки за глухим отверстием H ({t - row.h:g} мм) меньше 3 мм"
        )
    if row.d >= t:
        warnings.append(f"Диаметр D ({row.d:g} мм) ≥ толщины плиты t ({t:g} мм)")
    return warnings


def default_shelf_pin_rows() -> list[ShelfPinParams]:
    """Предустановленные полкодержатели (стеклодержатель и стандартный оцинкованный Ø5×8)."""
    return [
        ShelfPinParams(
            name="Стеклодержатель",
            d=2.0,
            h=2.0,
            y=-3.0,
        ),
        ShelfPinParams(
            name="Полкодержатель для деревянных полок, оцинкованный",
            d=5.0,
            h=8.0,
            y=2.5,
        ),
    ]


_SESSION_SHELF_PIN_ROWS: list[ShelfPinParams] | None = None
_SESSION_SHELF_PIN_SELECTED_INDEX: int = 0


def _shelf_pin_storage_file(custom_path: Path | None = None) -> Path:
    if custom_path is not None:
        return Path(custom_path)
    return get_workspace_subdir("fasteners") / "fastener_constructor_shelf_pin_rows.json"


def load_shelf_pin_rows(
    custom_path: Path | None = None,
) -> tuple[list[ShelfPinParams], int]:
    """Загружает сохранённые строки конструктора полкодержателей и индекс выбранной строки."""
    global _SESSION_SHELF_PIN_ROWS, _SESSION_SHELF_PIN_SELECTED_INDEX
    target = _shelf_pin_storage_file(custom_path)
    if target.is_file():
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            raw_rows = raw.get("rows") if isinstance(raw, dict) else None
            if isinstance(raw_rows, list) and raw_rows:
                rows = [
                    ShelfPinParams.from_dict(item)
                    for item in raw_rows
                    if isinstance(item, dict)
                ]
                if rows:
                    sel = int(raw.get("selected_index", 0) or 0)
                    sel = max(0, min(sel, len(rows) - 1))
                    if custom_path is None:
                        _SESSION_SHELF_PIN_ROWS = [r.clone() for r in rows]
                        _SESSION_SHELF_PIN_SELECTED_INDEX = sel
                    return rows, sel
        except Exception:  # noqa: BLE001 — граница JSON I/O
            _log.debug("Could not load fastener_constructor_shelf_pin_rows.json", exc_info=True)

    if custom_path is None and _SESSION_SHELF_PIN_ROWS:
        sel = max(0, min(_SESSION_SHELF_PIN_SELECTED_INDEX, len(_SESSION_SHELF_PIN_ROWS) - 1))
        return [r.clone() for r in _SESSION_SHELF_PIN_ROWS], sel

    return default_shelf_pin_rows(), 0


def save_shelf_pin_rows(
    rows: list[ShelfPinParams],
    selected_index: int = 0,
    custom_path: Path | None = None,
) -> None:
    """Сохраняет строки конструктора полкодержателей в память и на диск."""
    global _SESSION_SHELF_PIN_ROWS, _SESSION_SHELF_PIN_SELECTED_INDEX
    clean = [r.clone() for r in (rows or [])] or default_shelf_pin_rows()
    sel = max(0, min(int(selected_index or 0), len(clean) - 1))
    if custom_path is None:
        _SESSION_SHELF_PIN_ROWS = [r.clone() for r in clean]
        _SESSION_SHELF_PIN_SELECTED_INDEX = sel

    target = _shelf_pin_storage_file(custom_path)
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
        _log.debug("Could not save fastener_constructor_shelf_pin_rows.json", exc_info=True)


def reset_shelf_pin_rows(custom_path: Path | None = None) -> None:
    """Сбрасывает пользовательские строки полкодержателей к значениям по умолчанию."""
    global _SESSION_SHELF_PIN_ROWS, _SESSION_SHELF_PIN_SELECTED_INDEX
    if custom_path is None:
        _SESSION_SHELF_PIN_ROWS = None
        _SESSION_SHELF_PIN_SELECTED_INDEX = 0
    target = _shelf_pin_storage_file(custom_path)
    if target.is_file():
        try:
            target.unlink()
        except OSError:
            _log.debug("Could not remove fastener_constructor_shelf_pin_rows.json", exc_info=True)


def clear_shelf_pin_session_cache() -> None:
    """Сбрасывает in-memory кэш строк конструктора полкодержателей."""
    global _SESSION_SHELF_PIN_ROWS, _SESSION_SHELF_PIN_SELECTED_INDEX
    _SESSION_SHELF_PIN_ROWS = None
    _SESSION_SHELF_PIN_SELECTED_INDEX = 0
