"""Реестр настраиваемых горячих клавиш NestCraft Studio."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping

from PyQt6.QtGui import QAction, QKeySequence

_TRAILING_SHORTCUT_RE = re.compile(r"\s*\([^()]*\)\s*$")
_TRAILING_BRACKET_RE = re.compile(r"\s*\[[^\[\]]*\]\s*$")


@dataclass(frozen=True)
class ShortcutSpec:
    """Описание одной настраиваемой команды."""

    action_id: str
    category: str
    label: str
    default_shortcut: str
    show_in_text: bool = False


SHORTCUT_SPECS: tuple[ShortcutSpec, ...] = (
    # Файл
    ShortcutSpec("file.new", "Файл", "Создать модель…", "Ctrl+N"),
    ShortcutSpec("file.open", "Файл", "Открыть…", "Ctrl+O"),
    ShortcutSpec("file.close_tab", "Файл", "Закрыть вкладку", "Ctrl+W"),
    ShortcutSpec("file.next_tab", "Файл", "Следующая вкладка", "Ctrl+Tab"),
    ShortcutSpec("file.prev_tab", "Файл", "Предыдущая вкладка", "Ctrl+Shift+Tab"),
    ShortcutSpec("file.save", "Файл", "Сохранить", "Ctrl+S"),
    ShortcutSpec("file.save_as", "Файл", "Сохранить как…", "Ctrl+Shift+S"),
    # Правка
    ShortcutSpec("edit.undo", "Правка", "Отменить", "Ctrl+Z", show_in_text=True),
    ShortcutSpec("edit.redo", "Правка", "Повторить", "Ctrl+Y", show_in_text=True),
    ShortcutSpec("edit.copy", "Правка", "Копировать", "Ctrl+C", show_in_text=True),
    ShortcutSpec("edit.paste", "Правка", "Вставить", "Ctrl+V", show_in_text=True),
    ShortcutSpec("edit.duplicate", "Правка", "Дублировать деталь", "Ctrl+D", show_in_text=True),
    ShortcutSpec("edit.mirror", "Правка", "Зеркальная копия…", "Ctrl+M", show_in_text=True),
    ShortcutSpec("edit.array", "Правка", "Линейный массив…", "Ctrl+Shift+A", show_in_text=True),
    ShortcutSpec("edit.delete", "Правка", "Удалить", "Del"),
    ShortcutSpec("edit.drag_move", "Правка", "Переместить мышкой", "G"),
    ShortcutSpec("edit.stretch", "Правка", "Резиновая нить (Stretch)", "S"),
    # Вид
    ShortcutSpec("view.iso", "Вид", "3D Изометрия", "F5", show_in_text=True),
    ShortcutSpec("view.front", "Вид", "Вид спереди (XY)", "F1", show_in_text=True),
    ShortcutSpec("view.top", "Вид", "Вид сверху (XZ)", "F2", show_in_text=True),
    ShortcutSpec("view.left", "Вид", "Вид слева (ZY)", "F3", show_in_text=True),
    ShortcutSpec("view.right", "Вид", "Вид справа (ZY)", "F4", show_in_text=True),
    ShortcutSpec("view.fit", "Вид", "Показать всё / вписать выделение", "F", show_in_text=True),
    ShortcutSpec("view.isolate", "Вид", "Призраки окружения (Isolate)", "I"),
    ShortcutSpec("view.show_all_hidden", "Вид", "Показать все скрытые", "Alt+H", show_in_text=True),
    ShortcutSpec("view.section", "Вид", "Сечение 3D-вида (GL Clip)", "Alt+S"),
    ShortcutSpec("view.collisions", "Вид", "Живые коллизии 3D", "Alt+C"),
    # Инструменты
    ShortcutSpec("tools.measure", "Инструменты", "Рулетка / Измерения", "M"),
    ShortcutSpec("tools.guide", "Инструменты", "Вспомогательная линия", "L", show_in_text=True),
    ShortcutSpec("tools.fastener", "Инструменты", "Крепёж по стыку", "Ctrl+H", show_in_text=True),
    ShortcutSpec("tools.assoc_hole", "Инструменты", "Ассоциативное отверстие…", "Ctrl+Shift+H"),
    ShortcutSpec("tools.machining", "Инструменты", "Обработки панели…", "Ctrl+Shift+E", show_in_text=True),
    ShortcutSpec("tools.catalog", "Инструменты", "Библиотека материалов и крепежа…", "Ctrl+Shift+M"),
)

SHORTCUT_SPECS_BY_ID: dict[str, ShortcutSpec] = {spec.action_id: spec for spec in SHORTCUT_SPECS}


def normalize_shortcut_text(raw: str) -> str:
    """Нормализует запись сочетания клавиш в канонический вид Qt (PortableText)."""
    text = str(raw or "").strip()
    if not text:
        return ""
    seq = QKeySequence(text)
    return seq.toString(QKeySequence.SequenceFormat.PortableText).strip()


def effective_shortcuts(overrides: Mapping[str, str] | None = None) -> dict[str, str]:
    """Возвращает итоговую карту `{action_id: shortcut}` с учётом переопределений."""
    ov = overrides or {}
    result: dict[str, str] = {}
    for spec in SHORTCUT_SPECS:
        if spec.action_id in ov:
            result[spec.action_id] = str(ov[spec.action_id]).strip()
        else:
            result[spec.action_id] = spec.default_shortcut
    return result


def build_shortcut_overrides(effective: Mapping[str, str]) -> dict[str, str]:
    """Вычисляет минимальный словарь отличий от сочетаний клавиш по умолчанию."""
    overrides: dict[str, str] = {}
    for spec in SHORTCUT_SPECS:
        raw = str(effective.get(spec.action_id, spec.default_shortcut)).strip()
        if normalize_shortcut_text(raw) != normalize_shortcut_text(spec.default_shortcut):
            overrides[spec.action_id] = raw
    return overrides


def find_shortcut_conflicts(effective: Mapping[str, str]) -> dict[str, list[str]]:
    """Возвращает конфликты `{canonical_shortcut: [action_id, ...]}` для дублирующихся сочетаний."""
    by_key: dict[str, list[str]] = {}
    for action_id, seq_text in effective.items():
        norm = normalize_shortcut_text(seq_text)
        if not norm:
            continue
        by_key.setdefault(norm.lower(), []).append(action_id)
    return {k: ids for k, ids in by_key.items() if len(ids) > 1}


def _replace_label_shortcut(base_label: str, shortcut: str) -> str:
    clean = _TRAILING_SHORTCUT_RE.sub("", base_label).strip()
    if shortcut:
        return f"{clean} ({shortcut})"
    return clean


def apply_shortcuts_to_actions(
    actions: Mapping[str, QAction],
    overrides: Mapping[str, str] | None = None,
) -> None:
    """Применяет текущие сочетания клавиш к зарегистрированным `QAction` главного окна."""
    eff = effective_shortcuts(overrides)
    for spec in SHORTCUT_SPECS:
        act = actions.get(spec.action_id)
        if act is None:
            continue
        seq_text = eff.get(spec.action_id, spec.default_shortcut)
        act.setShortcut(QKeySequence(seq_text) if seq_text else QKeySequence())
        if spec.show_in_text:
            act.setText(_replace_label_shortcut(spec.label, seq_text))
        tip = act.toolTip()
        if tip:
            first_line, sep, rest = tip.partition("\n")
            updated_first = _TRAILING_BRACKET_RE.sub("", first_line)
            updated_first = _TRAILING_SHORTCUT_RE.sub("", updated_first).strip()
            if seq_text:
                updated_first = f"{updated_first} ({seq_text})"
            act.setToolTip(f"{updated_first}{sep}{rest}" if sep else updated_first)


__all__ = [
    "SHORTCUT_SPECS",
    "SHORTCUT_SPECS_BY_ID",
    "ShortcutSpec",
    "apply_shortcuts_to_actions",
    "build_shortcut_overrides",
    "effective_shortcuts",
    "find_shortcut_conflicts",
    "normalize_shortcut_text",
]
