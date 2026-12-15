"""Модели пресетов, формульный пересчёт и валидация для Конструктора обработок панели."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any

from domain.formula import eval_math_expression
from models.panel_modifiers import MODIFIER_KINDS

# Спецификация столбцов таблицы Конструктора для каждого из 6 типов обработок:
# (field_key, header_label, kind: "float" | "choice", default_val, min_val, max_val, choices)
MACHINING_TYPE_ORDER: tuple[str, ...] = MODIFIER_KINDS

MACHINING_TYPE_TITLES: dict[str, str] = {
    "corner_fillet": "Скругление угла",
    "corner_chamfer": "Скос / фаска угла",
    "groove": "Паз",
    "rect_cutout": "Прямоугольный вырез",
    "circle_cutout": "Круглый вырез",
    "corner_notch": "Угловой L-вырез",
}

MACHINING_COLUMNS: dict[str, tuple[tuple[str, str, str, Any, float, float, tuple[str, ...]], ...]] = {
    "corner_fillet": (
        ("radius_mm", "R, мм", "float", 20.0, 1.0, 2000.0, ()),
    ),
    "corner_chamfer": (
        ("d_u_mm", "D1, мм", "float", 30.0, 1.0, 2000.0, ()),
        ("d_v_mm", "D2, мм", "float", 30.0, 1.0, 2000.0, ()),
    ),
    "groove": (
        ("width_mm", "W, мм", "float", 4.0, 1.0, 200.0, ()),
        ("depth_mm", "H, мм", "float", 6.0, 0.5, 200.0, ()),
        ("offset_mm", "Отступ, мм", "float", 16.0, 0.0, 2000.0, ()),
        ("mode", "Способ", "choice", "edge", 0.0, 0.0, ("edge", "segment")),
    ),
    "rect_cutout": (
        ("size_u_mm", "A, мм", "float", 560.0, 5.0, 3000.0, ()),
        ("size_v_mm", "B, мм", "float", 490.0, 5.0, 3000.0, ()),
        ("corner_radius_mm", "R, мм", "float", 10.0, 0.0, 500.0, ()),
        ("depth_mm", "H (0=скв.), мм", "float", 0.0, 0.0, 200.0, ()),
        ("placement_mode", "Постановка", "choice", "stamp", 0.0, 0.0, ("stamp", "two_point")),
    ),
    "circle_cutout": (
        ("diameter_mm", "ØD, мм", "float", 60.0, 2.0, 2000.0, ()),
        ("depth_mm", "H (0=скв.), мм", "float", 0.0, 0.0, 200.0, ()),
    ),
    "corner_notch": (
        ("size_u_mm", "A, мм", "float", 80.0, 5.0, 2000.0, ()),
        ("size_v_mm", "B, мм", "float", 80.0, 5.0, 2000.0, ()),
        ("inner_radius_mm", "R, мм", "float", 8.0, 0.0, 500.0, ()),
        ("depth_mm", "H (0=скв.), мм", "float", 0.0, 0.0, 200.0, ()),
        ("placement_mode", "Постановка", "choice", "fixed", 0.0, 0.0, ("fixed", "point")),
    ),
}

CHOICE_LABELS: dict[str, str] = {
    "edge": "Вдоль кромки",
    "segment": "По траектории",
    "stamp": "Штамп",
    "two_point": "По 2 точкам",
    "fixed": "Фиксированный",
    "point": "По точке",
}


@dataclass
class MachiningPresetRow:
    """Строка таблицы пресетов в Конструкторе обработок с поддержкой формул ``fx``."""

    kind: str
    name: str
    values: dict[str, Any] = field(default_factory=dict)
    formulas: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.kind = str(self.kind or "").strip().lower()
        if self.kind not in MACHINING_COLUMNS:
            raise ValueError(f"Неизвестный тип обработки: {self.kind!r}")
        self.name = str(self.name or "").strip() or MACHINING_TYPE_TITLES[self.kind]
        norm_vals: dict[str, Any] = {}
        for key, _lbl, ctype, default_val, _lo, _hi, choices in MACHINING_COLUMNS[self.kind]:
            raw = self.values.get(key, default_val)
            if ctype == "choice":
                sval = str(raw or default_val).strip().lower()
                norm_vals[key] = sval if sval in choices else str(default_val)
            else:
                try:
                    fv = float(raw)
                    norm_vals[key] = fv if math.isfinite(fv) else float(default_val)
                except (TypeError, ValueError):
                    norm_vals[key] = float(default_val)
        self.values = norm_vals
        self.formulas = {
            str(k): str(v).strip()
            for k, v in (self.formulas or {}).items()
            if k in norm_vals and v is not None and str(v).strip()
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "name": self.name,
            "values": dict(self.values),
            "formulas": dict(self.formulas),
        }

    @classmethod
    def from_dict(cls, kind: str, raw: dict[str, Any]) -> "MachiningPresetRow":
        raw_values = raw.get("values")
        raw_formulas = raw.get("formulas")
        values_dict: dict[str, Any] = dict(raw_values) if isinstance(raw_values, dict) else {}
        formulas_dict: dict[str, str] = (
            {str(k): str(v) for k, v in raw_formulas.items()} if isinstance(raw_formulas, dict) else {}
        )
        return cls(
            kind=kind,
            name=str(raw.get("name") or ""),
            values=values_dict,
            formulas=formulas_dict,
        )

    def clone(self) -> "MachiningPresetRow":
        return MachiningPresetRow(
            kind=self.kind,
            name=self.name,
            values=dict(self.values),
            formulas=dict(self.formulas),
        )


def is_machining_formula(text: str) -> bool:
    """True, если в ячейке введена формула (начинается с ``=`` или содержит переменную/оператор)."""
    s = str(text or "").strip()
    if not s:
        return False
    if s.startswith("="):
        return True
    try:
        float(s.replace(",", "."))
        return False
    except ValueError:
        return True


def normalize_machining_formula(text: str) -> str:
    """Приводит формулу ячейки к каноническому виду с ведущим ``=``."""
    s = str(text or "").strip()
    if not s:
        return ""
    return s if s.startswith("=") else f"={s}"


def machining_formula_vars(row: MachiningPresetRow, panel_thickness: float = 16.0) -> dict[str, float]:
    """Словарь переменных для вычисления формул строки пресета (включая ``t`` — толщину плиты)."""
    vars_map: dict[str, float] = {
        "t": max(1.0, float(panel_thickness)),
        "T": max(1.0, float(panel_thickness)),
    }
    aliases = {
        "radius_mm": ("r", "R"),
        "d_u_mm": ("d1", "D1"),
        "d_v_mm": ("d2", "D2"),
        "width_mm": ("w", "W"),
        "depth_mm": ("h", "H"),
        "offset_mm": ("off", "offset"),
        "size_u_mm": ("a", "A"),
        "size_v_mm": ("b", "B"),
        "corner_radius_mm": ("r", "R"),
        "diameter_mm": ("d", "D"),
        "inner_radius_mm": ("r", "R"),
    }
    for key, val in row.values.items():
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            fv = float(val)
            vars_map[key] = fv
            for alias in aliases.get(key, ()):
                vars_map[alias] = fv
    return vars_map


def recalculate_machining_row(
    row: MachiningPresetRow,
    panel_thickness: float = 16.0,
) -> tuple[MachiningPresetRow, list[str]]:
    """Пересчитывает все формульные поля строки (в 2 прохода для ссылок вроде ``D2 = D1``)."""
    errors: list[str] = []
    if not row.formulas:
        return row, errors
    col_specs = {spec[0]: spec for spec in MACHINING_COLUMNS[row.kind]}
    for _pass in range(2):
        pass_errors: list[str] = []
        env = machining_formula_vars(row, panel_thickness=panel_thickness)
        for key, expr in list(row.formulas.items()):
            spec = col_specs.get(key)
            if spec is None or spec[2] != "float":
                continue
            raw_expr = expr.lstrip("=").strip()
            if not raw_expr:
                continue
            try:
                val = float(eval_math_expression(raw_expr, variables=env))
                if not math.isfinite(val):
                    raise ValueError("нечисловой результат")
                row.values[key] = round(val, 3)
            except Exception as exc:  # noqa: BLE001 — пользовательский ввод формулы
                pass_errors.append(f"Поле «{spec[1]}»: ошибка формулы «{expr}» ({exc})")
        errors = pass_errors
    return row, errors


def apply_machining_cell_input(
    row: MachiningPresetRow,
    field_key: str,
    raw_text: str,
    panel_thickness: float = 16.0,
) -> tuple[bool, str]:
    """Применяет ввод пользователя в числовую или перечислимую ячейку строки пресета."""
    col_specs = {spec[0]: spec for spec in MACHINING_COLUMNS[row.kind]}
    spec = col_specs.get(field_key)
    if spec is None:
        return False, f"Неизвестное поле: {field_key}"
    _key, label, ctype, _default, lo, hi, choices = spec
    text = str(raw_text or "").strip()
    if ctype == "choice":
        low = text.lower()
        for ch in choices:
            if low == ch or low == CHOICE_LABELS.get(ch, "").lower():
                row.values[field_key] = ch
                return True, ""
        return False, f"Недопустимое значение «{text}» для «{label}»"

    if not text:
        return False, f"Поле «{label}» не может быть пустым"

    if is_machining_formula(text):
        formula = normalize_machining_formula(text)
        old_val = row.values.get(field_key)
        old_formula = row.formulas.get(field_key)
        row.formulas[field_key] = formula
        _, errs = recalculate_machining_row(row, panel_thickness=panel_thickness)
        if errs:
            row.values[field_key] = old_val
            if old_formula is None:
                row.formulas.pop(field_key, None)
            else:
                row.formulas[field_key] = old_formula
            return False, errs[0]
        v = float(row.values[field_key])
        if v < lo or v > hi:
            row.values[field_key] = old_val
            if old_formula is None:
                row.formulas.pop(field_key, None)
            else:
                row.formulas[field_key] = old_formula
            return False, f"Значение «{label}» ({v:g}) вне диапазона [{lo:g}..{hi:g}]"
        return True, ""

    try:
        v = float(text.replace(",", "."))
    except ValueError:
        return False, f"Ожидается число или формула в поле «{label}»"
    if not math.isfinite(v) or v < lo or v > hi:
        return False, f"Значение «{label}» ({v:g}) вне диапазона [{lo:g}..{hi:g}]"
    row.formulas.pop(field_key, None)
    row.values[field_key] = round(v, 3)
    recalculate_machining_row(row, panel_thickness=panel_thickness)
    return True, ""


def validate_machining_row(
    row: MachiningPresetRow,
    panel_thickness: float = 16.0,
) -> list[str]:
    """Инженерная проверка строки пресета (возвращает список предупреждений)."""
    warnings: list[str] = []
    t = max(1.0, float(panel_thickness))
    v = row.values
    if row.kind == "groove":
        h = float(v.get("depth_mm", 0.0))
        if h >= t - 1.0:
            warnings.append(f"Глубина паза {h:g} мм почти равна толщине плиты {t:g} мм (возможен пробой)")
    elif row.kind == "rect_cutout":
        a = float(v.get("size_u_mm", 0.0))
        b = float(v.get("size_v_mm", 0.0))
        r = float(v.get("corner_radius_mm", 0.0))
        if r > 0.5 * min(a, b) - 0.1:
            warnings.append(f"Радиус R={r:g} мм превышает половину меньшей стороны ({min(a, b) * 0.5:g} мм)")
    elif row.kind == "corner_notch":
        a = float(v.get("size_u_mm", 0.0))
        b = float(v.get("size_v_mm", 0.0))
        r = float(v.get("inner_radius_mm", 0.0))
        if r >= min(a, b) - 0.1:
            warnings.append(f"Внутренний радиус R={r:g} мм должен быть меньше сторон {a:g}×{b:g} мм")
    return warnings


def default_machining_rows(kind: str, panel_thickness: float = 16.0) -> list[MachiningPresetRow]:
    """Встроенные стартовые пресеты для каждого из 6 типов обработок."""
    presets: dict[str, list[MachiningPresetRow]] = {
        "corner_fillet": [
            MachiningPresetRow("corner_fillet", "Скругление R10", {"radius_mm": 10.0}),
            MachiningPresetRow("corner_fillet", "Скругление R20", {"radius_mm": 20.0}),
            MachiningPresetRow("corner_fillet", "Радиусная полка R50", {"radius_mm": 50.0}),
            MachiningPresetRow("corner_fillet", "Радиусный угол R100", {"radius_mm": 100.0}),
        ],
        "corner_chamfer": [
            MachiningPresetRow(
                "corner_chamfer",
                "Фаска 45° 20×20",
                {"d_u_mm": 20.0, "d_v_mm": 20.0},
                {"d_v_mm": "=D1"},
            ),
            MachiningPresetRow(
                "corner_chamfer",
                "Скос 45° 50×50",
                {"d_u_mm": 50.0, "d_v_mm": 50.0},
                {"d_v_mm": "=D1"},
            ),
            MachiningPresetRow(
                "corner_chamfer",
                "Скос угловой 150×80",
                {"d_u_mm": 150.0, "d_v_mm": 80.0},
            ),
        ],
        "groove": [
            MachiningPresetRow(
                "groove",
                "Паз под ХДФ 4×6 (отступ 16)",
                {"width_mm": 4.0, "depth_mm": 6.0, "offset_mm": 16.0, "mode": "edge"},
            ),
            MachiningPresetRow(
                "groove",
                "Паз под LED-профиль 12×8",
                {"width_mm": 12.0, "depth_mm": 8.0, "offset_mm": 40.0, "mode": "segment"},
            ),
            MachiningPresetRow(
                "groove",
                "Торцевой паз под шпонку 4×10",
                {"width_mm": 4.0, "depth_mm": 10.0, "offset_mm": 8.0, "mode": "edge"},
                {"offset_mm": "=t/2"},
            ),
        ],
        "rect_cutout": [
            MachiningPresetRow(
                "rect_cutout",
                "Варочная панель 560×490 R10",
                {
                    "size_u_mm": 560.0,
                    "size_v_mm": 490.0,
                    "corner_radius_mm": 10.0,
                    "depth_mm": 0.0,
                    "placement_mode": "stamp",
                },
            ),
            MachiningPresetRow(
                "rect_cutout",
                "Вентрешётка 450×60 R5",
                {
                    "size_u_mm": 450.0,
                    "size_v_mm": 60.0,
                    "corner_radius_mm": 5.0,
                    "depth_mm": 0.0,
                    "placement_mode": "stamp",
                },
            ),
            MachiningPresetRow(
                "rect_cutout",
                "Свободный вырез (по 2 точкам)",
                {
                    "size_u_mm": 200.0,
                    "size_v_mm": 150.0,
                    "corner_radius_mm": 0.0,
                    "depth_mm": 0.0,
                    "placement_mode": "two_point",
                },
            ),
        ],
        "circle_cutout": [
            MachiningPresetRow("circle_cutout", "Кабель-канал Ø60", {"diameter_mm": 60.0, "depth_mm": 0.0}),
            MachiningPresetRow("circle_cutout", "Вытяжка Ø125", {"diameter_mm": 125.0, "depth_mm": 0.0}),
            MachiningPresetRow("circle_cutout", "Труба Ø50", {"diameter_mm": 50.0, "depth_mm": 0.0}),
        ],
        "corner_notch": [
            MachiningPresetRow(
                "corner_notch",
                "Вырез под стояк 80×80 R8",
                {"size_u_mm": 80.0, "size_v_mm": 80.0, "inner_radius_mm": 8.0, "depth_mm": 0.0, "placement_mode": "fixed"},
            ),
            MachiningPresetRow(
                "corner_notch",
                "Вырез под колонну 150×150 R5",
                {"size_u_mm": 150.0, "size_v_mm": 150.0, "inner_radius_mm": 5.0, "depth_mm": 0.0, "placement_mode": "fixed"},
            ),
            MachiningPresetRow(
                "corner_notch",
                "Свободный L-вырез (по точке)",
                {"size_u_mm": 100.0, "size_v_mm": 100.0, "inner_radius_mm": 0.0, "depth_mm": 0.0, "placement_mode": "point"},
            ),
        ],
    }
    rows = [r.clone() for r in presets.get(kind, [])]
    for r in rows:
        recalculate_machining_row(r, panel_thickness=panel_thickness)
    return rows


def preset_to_placement_spec(
    row: MachiningPresetRow,
    panel_thickness: float = 16.0,
) -> dict[str, Any]:
    """Преобразует выбранную строку пресета в словарь конфигурации для 3D-постановки."""
    copy_row = row.clone()
    recalculate_machining_row(copy_row, panel_thickness=panel_thickness)
    v = dict(copy_row.values)
    depth_val = float(v.get("depth_mm", 0.0) or 0.0)
    through = depth_val <= 1e-6
    return {
        "kind": copy_row.kind,
        "name": copy_row.name,
        "params": v,
        "through": through,
        "depth_mm": depth_val,
        "mode": str(v.get("mode", v.get("placement_mode", "edge"))),
    }
