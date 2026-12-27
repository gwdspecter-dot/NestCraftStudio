"""Чистая логика управления видимостью панелей в сцене (скрыть выделенное / невыделенное / показать все)."""

from __future__ import annotations

from typing import Any, Iterable


def panel_is_visible(panel: Any) -> bool:
    """True, если панель видима в 3D-вьюпорте."""
    if panel is None:
        return False
    return bool(getattr(panel, "visible", True))


def iter_scene_panels(blocks: Iterable[Any]) -> list[Any]:
    """Возвращает плоский список всех панелей сцены в порядке блоков без дубликатов."""
    result: list[Any] = []
    seen: set[int] = set()
    for block in blocks or []:
        for panel in getattr(block, "panels", None) or []:
            if panel is None:
                continue
            pid = id(panel)
            if pid not in seen:
                seen.add(pid)
                result.append(panel)
    return result


def collect_selected_panels(blocks: Iterable[Any]) -> list[Any]:
    """Возвращает выделенные панели (включая панели целиком выделенных не-корневых блоков)."""
    selected: list[Any] = []
    seen: set[int] = set()
    for block in blocks or []:
        block_selected = bool(getattr(block, "selected", False)) and not bool(
            getattr(block, "is_root", False)
        )
        for panel in getattr(block, "panels", None) or []:
            if panel is None:
                continue
            if block_selected or bool(getattr(panel, "selected", False)):
                pid = id(panel)
                if pid not in seen:
                    seen.add(pid)
                    selected.append(panel)
    return selected


def count_hidden_panels(blocks: Iterable[Any]) -> int:
    """Возвращает количество скрытых панелей в сцене."""
    return sum(1 for p in iter_scene_panels(blocks) if not panel_is_visible(p))


def hide_selected_panels(
    blocks: Iterable[Any],
    explicit_panels: Iterable[Any] | None = None,
) -> list[Any]:
    """Скрывает выделенные (или явно переданные) панели и снимает с них выделение.

    Возвращает список панелей, которые были переведены из видимого состояния в скрытое.
    """
    targets = (
        [p for p in explicit_panels if p is not None]
        if explicit_panels is not None
        else collect_selected_panels(blocks)
    )
    hidden_now: list[Any] = []
    target_ids = {id(p) for p in targets}
    for panel in targets:
        if panel_is_visible(panel):
            panel.visible = False
            hidden_now.append(panel)
        panel.selected = False

    # Снимаем выделение с блоков, у которых все панели стали скрыты
    for block in blocks or []:
        b_panels = getattr(block, "panels", None) or []
        if b_panels and all(id(p) in target_ids or not panel_is_visible(p) for p in b_panels):
            block.selected = False
    return hidden_now


def hide_unselected_panels(
    blocks: Iterable[Any],
    keep_panels: Iterable[Any] | None = None,
) -> list[Any]:
    """Скрывает все видимые панели сцены, кроме выделенных (или `keep_panels`).

    Если нет ни одной выделенной панели — ничего не скрывает и возвращает пустой список.
    """
    kept = (
        [p for p in keep_panels if p is not None]
        if keep_panels is not None
        else collect_selected_panels(blocks)
    )
    if not kept:
        return []
    keep_ids = {id(p) for p in kept}
    hidden_now: list[Any] = []
    for panel in iter_scene_panels(blocks):
        if id(panel) in keep_ids:
            continue
        if panel_is_visible(panel):
            panel.visible = False
            hidden_now.append(panel)
        panel.selected = False

    for block in blocks or []:
        b_panels = getattr(block, "panels", None) or []
        if b_panels and all(not panel_is_visible(p) for p in b_panels):
            block.selected = False
    return hidden_now


def show_panels(panels: Iterable[Any]) -> list[Any]:
    """Возвращает видимость указанным панелям. Возвращает список реально показанных панелей."""
    shown: list[Any] = []
    for panel in panels or []:
        if panel is not None and not panel_is_visible(panel):
            panel.visible = True
            shown.append(panel)
    return shown


def show_all_hidden_panels(blocks: Iterable[Any]) -> list[Any]:
    """Показывает все скрытые панели сцены. Возвращает список реально показанных панелей."""
    return show_panels(iter_scene_panels(blocks))
