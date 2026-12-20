"""JSON-персистентность и фасад Конструктора обработок панели (скругления, фаски, пазы, вырезы)."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from domain.machining_params import (
    CHOICE_LABELS,
    MACHINING_COLUMNS,
    MACHINING_TYPE_ORDER,
    MACHINING_TYPE_TITLES,
    MachiningPresetRow,
    apply_machining_cell_input,
    default_machining_rows,
    is_machining_formula,
    machining_formula_vars,
    normalize_machining_formula,
    preset_to_placement_spec,
    recalculate_machining_row,
    validate_machining_row,
)
from domain.ports import get_workspace_subdir

_log = logging.getLogger("nestcraft.machining_constructor")

__all__ = [
    "CHOICE_LABELS",
    "MACHINING_COLUMNS",
    "MACHINING_TYPE_ORDER",
    "MACHINING_TYPE_TITLES",
    "MachiningPresetRow",
    "apply_machining_cell_input",
    "default_machining_rows",
    "is_machining_formula",
    "load_machining_rows",
    "machining_formula_vars",
    "machining_storage_file",
    "normalize_machining_formula",
    "preset_to_placement_spec",
    "recalculate_machining_row",
    "reset_machining_rows",
    "save_machining_rows",
    "validate_machining_row",
]


def machining_storage_file(data_dir: Path | None = None) -> Path:
    """Путь к JSON-файлу пользовательских таблиц пресетов Конструктора обработок."""
    base = Path(data_dir) if data_dir is not None else Path(get_workspace_subdir("libraries"))
    return base / "machining_constructor_rows.json"


def _read_all_storage(data_dir: Path | None = None) -> dict[str, list[dict]]:
    path = machining_storage_file(data_dir)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {
                str(k): v
                for k, v in raw.items()
                if isinstance(v, list)
            }
    except (OSError, json.JSONDecodeError, ValueError):
        _log.exception("Не удалось прочитать пресеты Конструктора обработок из %s", path)
    return {}


def _write_all_storage(payload: dict[str, list[dict]], data_dir: Path | None = None) -> None:
    path = machining_storage_file(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def load_machining_rows(
    kind: str,
    *,
    panel_thickness: float = 16.0,
    data_dir: Path | None = None,
) -> list[MachiningPresetRow]:
    """Загружает таблицу пресетов для ``kind`` из JSON или возвращает встроенные пресеты."""
    store = _read_all_storage(data_dir)
    raw_list = store.get(kind)
    if not raw_list:
        return default_machining_rows(kind, panel_thickness=panel_thickness)
    rows: list[MachiningPresetRow] = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        try:
            row = MachiningPresetRow.from_dict(kind, item)
            recalculate_machining_row(row, panel_thickness=panel_thickness)
            rows.append(row)
        except ValueError:
            _log.warning("Пропущена некорректная строка пресета обработки kind=%s", kind)
    return rows if rows else default_machining_rows(kind, panel_thickness=panel_thickness)


def save_machining_rows(
    kind: str,
    rows: list[MachiningPresetRow],
    *,
    data_dir: Path | None = None,
) -> None:
    """Атомарно сохраняет таблицу пресетов для ``kind`` в JSON."""
    store = _read_all_storage(data_dir)
    store[kind] = [r.to_dict() for r in rows]
    _write_all_storage(store, data_dir=data_dir)


def reset_machining_rows(
    kind: str,
    *,
    panel_thickness: float = 16.0,
    data_dir: Path | None = None,
) -> list[MachiningPresetRow]:
    """Сбрасывает таблицу пресетов ``kind`` на встроенные значения по умолчанию."""
    defaults = default_machining_rows(kind, panel_thickness=panel_thickness)
    save_machining_rows(kind, defaults, data_dir=data_dir)
    return defaults
