"""Персистентность, встроенные пресеты и фасад конструктора крепежа."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from domain.fastener_formulas import (
    CORNER_BRACKET_FIELD_BOUNDS,
    CORNER_BRACKET_FIELD_LABELS,
    CORNER_BRACKET_FORMULA_FIELDS,
    DOUBLE_MINIFIX_FIELD_BOUNDS,
    DOUBLE_MINIFIX_FIELD_LABELS,
    DOUBLE_MINIFIX_FORMULA_FIELDS,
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
    SHELF_PIN_FIELD_BOUNDS,
    SHELF_PIN_FIELD_LABELS,
    SHELF_PIN_FORMULA_FIELDS,
    _topological_formula_order,
    apply_typed_cell_input,
    detect_formula_cycle,
    extract_formula_deps,
    is_fastener_formula,
    normalize_fastener_formula,
    recalculate_typed_row,
)
from domain.fastener_corner_bracket import (
    CornerBracketParams,
    _corner_bracket_storage_file,
    apply_corner_bracket_cell_input,
    corner_bracket_formula_vars,
    corner_bracket_row_offsets,
    default_corner_bracket_rows,
    load_corner_bracket_rows,
    recalculate_corner_bracket_row,
    reset_corner_bracket_rows,
    save_corner_bracket_rows,
    validate_corner_bracket_row,
)
from domain.fastener_double_minifix import (
    DoubleMinifixParams,
    _double_minifix_storage_file,
    apply_double_minifix_cell_input,
    default_double_minifix_rows,
    double_minifix_formula_vars,
    load_double_minifix_rows,
    recalculate_double_minifix_row,
    reset_double_minifix_rows,
    save_double_minifix_rows,
    validate_double_minifix_row,
)
from domain.fastener_params import (
    ConfirmatParams,
    DowelParams,
    EccentricParams,
    HingeParams,
    apply_dowel_cell_input,
    apply_eccentric_cell_input,
    apply_fastener_cell_input,
    apply_hinge_cell_input,
    compute_rows_dirty_state,
    dowel_formula_vars,
    eccentric_formula_vars,
    fastener_formula_vars,
    format_constructor_title,
    format_row_number_label,
    hinge_formula_vars,
    recalculate_confirmat_row,
    recalculate_dowel_row,
    recalculate_eccentric_row,
    recalculate_hinge_row,
    validate_confirmat_row,
    validate_dowel_row,
    validate_eccentric_row,
    validate_hinge_row,
)
from domain.fastener_shelf_pin import (
    ShelfPinParams,
    _shelf_pin_storage_file,
    apply_shelf_pin_cell_input,
    default_shelf_pin_rows,
    load_shelf_pin_rows,
    recalculate_shelf_pin_row,
    reset_shelf_pin_rows,
    save_shelf_pin_rows,
    shelf_pin_formula_vars,
    validate_shelf_pin_row,
)
from domain.ports import get_workspace_subdir

_log = logging.getLogger("nestcraft.fastener_constructor")

__all__ = [
    "CORNER_BRACKET_FIELD_BOUNDS", "CORNER_BRACKET_FIELD_LABELS", "CORNER_BRACKET_FORMULA_FIELDS",
    "ConfirmatParams", "CornerBracketParams", "DOUBLE_MINIFIX_FIELD_BOUNDS",
    "DOUBLE_MINIFIX_FIELD_LABELS", "DOUBLE_MINIFIX_FORMULA_FIELDS", "DOWEL_FIELD_BOUNDS",
    "DOWEL_FIELD_LABELS", "DOWEL_FORMULA_FIELDS", "DoubleMinifixParams", "DowelParams",
    "ECCENTRIC_FIELD_BOUNDS", "ECCENTRIC_FIELD_LABELS", "ECCENTRIC_FORMULA_FIELDS",
    "EccentricParams", "FASTENER_FIELD_BOUNDS", "FASTENER_FIELD_LABELS",
    "FASTENER_FORMULA_FIELDS", "HINGE_FIELD_BOUNDS", "HINGE_FIELD_LABELS", "HINGE_FORMULA_FIELDS",
    "HingeParams", "SHELF_PIN_FIELD_BOUNDS", "SHELF_PIN_FIELD_LABELS", "SHELF_PIN_FORMULA_FIELDS",
    "ShelfPinParams", "_corner_bracket_storage_file", "_double_minifix_storage_file",
    "_shelf_pin_storage_file", "_topological_formula_order", "apply_corner_bracket_cell_input",
    "apply_double_minifix_cell_input", "apply_dowel_cell_input", "apply_eccentric_cell_input",
    "apply_fastener_cell_input", "apply_hinge_cell_input", "apply_shelf_pin_cell_input",
    "apply_typed_cell_input", "compute_rows_dirty_state", "corner_bracket_formula_vars",
    "corner_bracket_row_offsets", "default_confirmat_rows", "default_corner_bracket_rows",
    "default_double_minifix_rows", "default_dowel_rows", "default_eccentric_rows",
    "default_hinge_rows", "default_shelf_pin_rows", "detect_formula_cycle",
    "double_minifix_formula_vars", "dowel_formula_vars", "eccentric_formula_vars",
    "extract_formula_deps", "fastener_formula_vars", "find_constructor_fastener",
    "format_constructor_title", "format_row_number_label", "hinge_formula_vars",
    "is_fastener_formula", "list_constructor_fasteners", "load_confirmat_rows",
    "load_corner_bracket_rows", "load_double_minifix_rows", "load_dowel_rows",
    "load_eccentric_rows", "load_hinge_rows", "load_shelf_pin_rows", "normalize_fastener_formula",
    "recalculate_confirmat_row", "recalculate_corner_bracket_row",
    "recalculate_double_minifix_row", "recalculate_dowel_row", "recalculate_eccentric_row",
    "recalculate_hinge_row", "recalculate_shelf_pin_row", "recalculate_typed_row",
    "reset_confirmat_rows", "reset_corner_bracket_rows", "reset_double_minifix_rows",
    "reset_dowel_rows", "reset_eccentric_rows", "reset_hinge_rows", "reset_shelf_pin_rows",
    "save_confirmat_rows", "save_corner_bracket_rows", "save_double_minifix_rows",
    "save_dowel_rows", "save_eccentric_rows", "save_hinge_rows", "save_shelf_pin_rows",
    "shelf_pin_formula_vars", "validate_confirmat_row", "validate_corner_bracket_row",
    "validate_double_minifix_row", "validate_dowel_row", "validate_eccentric_row",
    "validate_hinge_row", "validate_shelf_pin_row",
]


def default_confirmat_rows() -> list[ConfirmatParams]:
    return [
        ConfirmatParams("Конфирмат 7×50 мм, Zn", 8.0, 5.0, 50.0, 0.0),
    ]


_SESSION_ROWS: list[ConfirmatParams] | None = None
_SESSION_SELECTED_INDEX: int = 0


def _storage_file(custom_path: Path | None = None) -> Path:
    if custom_path is not None:
        return Path(custom_path)
    return get_workspace_subdir("fasteners") / "fastener_constructor_rows.json"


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
    return get_workspace_subdir("fasteners") / "fastener_constructor_eccentric_rows.json"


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
    return get_workspace_subdir("fasteners") / "fastener_constructor_dowel_rows.json"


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


def default_hinge_rows() -> list[HingeParams]:
    """Предустановленные мебельные петли MAKMART Corso (3 обычных 105° и 2 терминальных 90°/180°)."""
    return [
        HingeParams(
            name="MAKMART Corso Петля 105 вкладная с доводчиком, Clip-on",
            d=35.0,
            h=14.0,
            y=22.0,
            d1=0.0,
            h1=0.0,
            y1=9.5,
            a1=45.0,
            d2=3.0,
            h2=1.0,
            a2=0.0,
            x1=20.0,
            x2=0.0,
            x3=52.0,
            d3=0.0,
            h3=0.0,
        ),
        HingeParams(
            name="MAKMART Corso Петля 105 накладная с доводчиком, Clip-on",
            d=35.0,
            h=14.0,
            y=22.0,
            d1=0.0,
            h1=0.0,
            y1=9.5,
            a1=45.0,
            d2=3.0,
            h2=1.0,
            a2=0.0,
            x1=20.0,
            x2=0.0,
            x3=52.0,
            d3=0.0,
            h3=0.0,
        ),
        HingeParams(
            name="MAKMART Corso Петля 105 полунакладная с доводчиком, Clip-on",
            d=35.0,
            h=14.0,
            y=22.0,
            d1=0.0,
            h1=0.0,
            y1=9.5,
            a1=45.0,
            d2=3.0,
            h2=1.0,
            a2=0.0,
            x1=20.0,
            x2=0.0,
            x3=52.0,
            d3=0.0,
            h3=0.0,
        ),
        HingeParams(
            name="MAKMART Corso Петля 90 (180) терминальная с доводчиком, Clip-on +Ответная планка H2 под шуруп",
            d=35.0,
            h=14.0,
            y=24.0,
            d1=0.0,
            h1=0.0,
            y1=9.5,
            a1=45.0,
            d2=3.0,
            h2=1.0,
            a2=32.0,
            x1=0.0,
            x2=21.5,
            x3=0.0,
            d3=0.0,
            h3=0.0,
        ),
        HingeParams(
            name="MAKMART Corso Петля 90 (180) терминальная с доводчиком, Clip-on +Ответная планка H2 под Евровинт",
            d=35.0,
            h=14.0,
            y=24.0,
            d1=0.0,
            h1=0.0,
            y1=9.5,
            a1=45.0,
            d2=5.0,
            h2=13.0,
            a2=32.0,
            x1=0.0,
            x2=21.5,
            x3=0.0,
            d3=0.0,
            h3=0.0,
        ),
    ]
_SESSION_HINGE_ROWS: list[HingeParams] | None = None
_SESSION_HINGE_SELECTED_INDEX: int = 0


def _hinge_storage_file(custom_path: Path | None = None) -> Path:
    if custom_path is not None:
        return Path(custom_path)
    return get_workspace_subdir("fasteners") / "fastener_constructor_hinge_rows.json"


def load_hinge_rows(
    custom_path: Path | None = None,
) -> tuple[list[HingeParams], int]:
    """Загружает сохранённые строки конструктора петель и индекс выбранной строки."""
    global _SESSION_HINGE_ROWS, _SESSION_HINGE_SELECTED_INDEX
    target = _hinge_storage_file(custom_path)
    if target.is_file():
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            raw_rows = raw.get("rows") if isinstance(raw, dict) else None
            if isinstance(raw_rows, list) and raw_rows:
                rows = [
                    HingeParams.from_dict(item)
                    for item in raw_rows
                    if isinstance(item, dict)
                ]
                if rows:
                    sel = int(raw.get("selected_index", 0) or 0)
                    sel = max(0, min(sel, len(rows) - 1))
                    if custom_path is None:
                        _SESSION_HINGE_ROWS = [r.clone() for r in rows]
                        _SESSION_HINGE_SELECTED_INDEX = sel
                    return rows, sel
        except Exception:  # noqa: BLE001 — граница JSON I/O
            _log.debug("Could not load fastener_constructor_hinge_rows.json", exc_info=True)

    if custom_path is None and _SESSION_HINGE_ROWS:
        sel = max(0, min(_SESSION_HINGE_SELECTED_INDEX, len(_SESSION_HINGE_ROWS) - 1))
        return [r.clone() for r in _SESSION_HINGE_ROWS], sel

    return default_hinge_rows(), 0


def save_hinge_rows(
    rows: list[HingeParams],
    selected_index: int = 0,
    custom_path: Path | None = None,
) -> None:
    """Сохраняет строки конструктора петель в память и на диск."""
    global _SESSION_HINGE_ROWS, _SESSION_HINGE_SELECTED_INDEX
    clean = [r.clone() for r in (rows or [])] or default_hinge_rows()
    sel = max(0, min(int(selected_index or 0), len(clean) - 1))
    if custom_path is None:
        _SESSION_HINGE_ROWS = [r.clone() for r in clean]
        _SESSION_HINGE_SELECTED_INDEX = sel

    target = _hinge_storage_file(custom_path)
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
        _log.debug("Could not save fastener_constructor_hinge_rows.json", exc_info=True)


def reset_hinge_rows(custom_path: Path | None = None) -> None:
    """Сбрасывает пользовательские строки петель к значениям по умолчанию."""
    global _SESSION_HINGE_ROWS, _SESSION_HINGE_SELECTED_INDEX
    if custom_path is None:
        _SESSION_HINGE_ROWS = None
        _SESSION_HINGE_SELECTED_INDEX = 0
    target = _hinge_storage_file(custom_path)
    if target.is_file():
        try:
            target.unlink()
        except OSError:
            _log.debug("Could not remove fastener_constructor_hinge_rows.json", exc_info=True)


def clear_fastener_constructor_session_cache() -> None:
    """Сбрасывает in-memory кэш строк конструкторов крепежа (например, при смене рабочей папки)."""
    global _SESSION_ROWS, _SESSION_SELECTED_INDEX
    global _SESSION_ECCENTRIC_ROWS, _SESSION_ECCENTRIC_SELECTED_INDEX
    global _SESSION_DOWEL_ROWS, _SESSION_DOWEL_SELECTED_INDEX
    global _SESSION_HINGE_ROWS, _SESSION_HINGE_SELECTED_INDEX
    _SESSION_ROWS = None
    _SESSION_SELECTED_INDEX = 0
    _SESSION_ECCENTRIC_ROWS = None
    _SESSION_ECCENTRIC_SELECTED_INDEX = 0
    _SESSION_DOWEL_ROWS = None
    _SESSION_DOWEL_SELECTED_INDEX = 0
    _SESSION_HINGE_ROWS = None
    _SESSION_HINGE_SELECTED_INDEX = 0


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
    hinge_rows: list[HingeParams] | None = None,
    hinge_custom_path: Path | None = None,
    include_hinge: bool | None = None,
    shelf_pin_rows: list[ShelfPinParams] | None = None,
    shelf_pin_custom_path: Path | None = None,
    include_shelf_pin: bool | None = None,
    corner_bracket_rows: list[CornerBracketParams] | None = None,
    corner_bracket_custom_path: Path | None = None,
    include_corner_bracket: bool | None = None,
    double_minifix_rows: list[DoubleMinifixParams] | None = None,
    double_minifix_custom_path: Path | None = None,
    include_double_minifix: bool | None = None,
) -> list[dict[str, Any]]:
    """Возвращает единый список параметрической фурнитуры Конструктора (без Библиотеки материалов).

    Включает параметрические конфирматы (``ctor_conf_*``), эксцентриковые стяжки (``ctor_ecc_*``),
    шканты (``ctor_dowel_*``), петли (``ctor_hinge_*``), полкодержатели (``ctor_shelf_pin_*``),
    уголки (``ctor_corner_bracket_*``) и двухсторонние стяжки (``ctor_double_minifix_*``).
    Если явно переданы только отдельные списки строк без флагов ``include_*``, возвращает только
    переданные категории для обратной совместимости.
    """
    any_explicit_rows = any(
        x is not None
        for x in (
            confirmat_rows,
            eccentric_rows,
            dowel_rows,
            hinge_rows,
            shelf_pin_rows,
            corner_bracket_rows,
            double_minifix_rows,
        )
    )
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
        else (eccentric_rows is not None or not any_explicit_rows)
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
        else (dowel_rows is not None or not any_explicit_rows)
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

    want_hinge = (
        bool(include_hinge)
        if include_hinge is not None
        else (hinge_rows is not None or not any_explicit_rows)
    )
    if want_hinge:
        if hinge_rows is not None:
            h_rows = [r.clone() for r in hinge_rows] or default_hinge_rows()
        else:
            h_rows, _ = load_hinge_rows(custom_path=hinge_custom_path)
        for idx, h_row in enumerate(h_rows, start=1):
            hd = h_row.to_selected_fastener_dict(panel_thickness=panel_thickness)
            hd["fastener_id"] = f"ctor_hinge_{idx}"
            hd["source"] = "Параметрическая"
            hd["type_label"] = "Петля"
            hd["article"] = ""
            items.append(hd)

    want_shelf_pin = (
        bool(include_shelf_pin)
        if include_shelf_pin is not None
        else (shelf_pin_rows is not None or not any_explicit_rows)
    )
    if want_shelf_pin:
        if shelf_pin_rows is not None:
            sp_rows = [r.clone() for r in shelf_pin_rows] or default_shelf_pin_rows()
        else:
            sp_rows, _ = load_shelf_pin_rows(custom_path=shelf_pin_custom_path)
        for idx, sp_row in enumerate(sp_rows, start=1):
            sd = sp_row.to_selected_fastener_dict(panel_thickness=panel_thickness)
            sd["fastener_id"] = f"ctor_shelf_pin_{idx}"
            sd["source"] = "Параметрическая"
            sd["type_label"] = "Полкодержатель"
            sd["article"] = ""
            items.append(sd)

    want_corner_bracket = (
        bool(include_corner_bracket)
        if include_corner_bracket is not None
        else (corner_bracket_rows is not None or not any_explicit_rows)
    )
    if want_corner_bracket:
        if corner_bracket_rows is not None:
            cb_rows = [r.clone() for r in corner_bracket_rows] or default_corner_bracket_rows()
        else:
            cb_rows, _ = load_corner_bracket_rows(custom_path=corner_bracket_custom_path)
        for idx, cb_row in enumerate(cb_rows, start=1):
            cbd = cb_row.to_selected_fastener_dict(panel_thickness=panel_thickness)
            cbd["fastener_id"] = f"ctor_corner_bracket_{idx}"
            cbd["source"] = "Параметрическая"
            cbd["type_label"] = "Уголок"
            cbd["article"] = ""
            items.append(cbd)

    want_double_minifix = (
        bool(include_double_minifix)
        if include_double_minifix is not None
        else (double_minifix_rows is not None or not any_explicit_rows)
    )
    if want_double_minifix:
        if double_minifix_rows is not None:
            dm_rows = [r.clone() for r in double_minifix_rows] or default_double_minifix_rows()
        else:
            dm_rows, _ = load_double_minifix_rows(custom_path=double_minifix_custom_path)
        for idx, dm_row in enumerate(dm_rows, start=1):
            dmd = dm_row.to_selected_fastener_dict(panel_thickness=panel_thickness)
            dmd["fastener_id"] = f"ctor_double_minifix_{idx}"
            dmd["source"] = "Параметрическая"
            dmd["type_label"] = "Двухсторонняя стяжка"
            dmd["article"] = ""
            items.append(dmd)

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

