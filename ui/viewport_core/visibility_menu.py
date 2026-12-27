"""Управление видимостью панелей и контекстное меню ПКМ в 3D-вьюпорте."""

from __future__ import annotations

from PyQt6.QtWidgets import QMenu

from domain.visibility import (
    collect_selected_panels as _collect_selected_panels_vis,
    count_hidden_panels as _count_hidden_panels,
    hide_selected_panels as _hide_selected_panels_domain,
    hide_unselected_panels as _hide_unselected_panels_domain,
    show_all_hidden_panels as _show_all_hidden_panels_domain,
    show_panels as _show_panels_domain,
)
from models.panel import Panel, normalize_texture_direction
from ui.viewport_core.gl_textures import (
    next_rotated_texture_direction,
    resolve_panel_material_texture,
    texture_direction_options_for_panel,
)


class ViewportVisibilityMenuMixin:
    """Скрытие/показ панелей и контекстные меню по короткому ПКМ в 3D-вьюпорте."""

    def hide_selected_panels(self, panels: list[Panel] | None = None) -> int:
        """Скрывает выделенные (или переданные) панели в 3D-вьюпорте."""
        hidden = _hide_selected_panels_domain(self.blocks, explicit_panels=panels)
        if not hidden:
            self.fastener_message.emit("Скрытие: нет выделенных видимых деталей")
            return 0
        self.panel_clicked.emit(None)
        self.scene_structure_changed.emit()
        self.fastener_message.emit(
            f"Скрыто деталей: {len(hidden)} (ПКМ → «Показать все скрытые» или Alt+H для возврата)"
        )
        self.update()
        return len(hidden)

    def hide_unselected_panels(self, keep_panels: list[Panel] | None = None) -> int:
        """Скрывает все видимые панели, кроме выделенных (или `keep_panels`)."""
        hidden = _hide_unselected_panels_domain(self.blocks, keep_panels=keep_panels)
        if not hidden:
            self.fastener_message.emit("Скрытие невыделенного: нет других видимых деталей")
            return 0
        self.scene_structure_changed.emit()
        self.fastener_message.emit(
            f"Скрыто невыделенных деталей: {len(hidden)} (ПКМ → «Показать все скрытые» или Alt+H)"
        )
        self.update()
        return len(hidden)

    def show_panels(self, panels: list[Panel]) -> int:
        """Возвращает видимость указанным панелям."""
        shown = _show_panels_domain(panels)
        if not shown:
            return 0
        self.scene_structure_changed.emit()
        self.fastener_message.emit(f"Показано деталей: {len(shown)}")
        self.update()
        return len(shown)

    def show_all_hidden_panels(self) -> int:
        """Показывает все скрытые панели в сцене."""
        shown = _show_all_hidden_panels_domain(self.blocks)
        if not shown:
            self.fastener_message.emit("Скрытых деталей нет")
            return 0
        self.scene_structure_changed.emit()
        self.fastener_message.emit(f"Восстановлена видимость деталей: {len(shown)}")
        self.update()
        return len(shown)

    def _has_visibility_context_actions(self) -> bool:
        """True, если на пустом пространстве 3D есть что показать в ПКМ-меню видимости."""
        return bool(_collect_selected_panels_vis(self.blocks)) or _count_hidden_panels(self.blocks) > 0

    def _show_visibility_context_menu(self, global_pos) -> None:
        """Контекстное меню видимости по короткому ПКМ на пустом пространстве 3D."""
        sel_panels = _collect_selected_panels_vis(self.blocks)
        hidden_count = _count_hidden_panels(self.blocks)
        if not sel_panels and hidden_count == 0:
            return
        menu = QMenu(self)
        act_hide_sel = None
        act_hide_unsel = None
        act_show_all = None
        if sel_panels:
            lbl = (
                f"Скрыть выделенное ({len(sel_panels)})"
                if len(sel_panels) > 1
                else "Скрыть выделенное"
            )
            act_hide_sel = menu.addAction(lbl)
            act_hide_unsel = menu.addAction("Скрыть невыделенное")
        if hidden_count > 0:
            if sel_panels:
                menu.addSeparator()
            act_show_all = menu.addAction(f"Показать все скрытые ({hidden_count})")
        chosen = menu.exec(global_pos)
        if chosen is None:
            return
        if chosen is act_hide_sel:
            self.hide_selected_panels()
        elif chosen is act_hide_unsel:
            self.hide_unselected_panels()
        elif chosen is act_show_all:
            self.show_all_hidden_panels()

    def _show_panel_context_menu(self, panel: Panel, global_pos) -> None:
        """Контекстное меню по короткому ПКМ на панели в 3D (видимость и направление текстуры)."""
        if not getattr(panel, "selected", False):
            for blk in self.blocks:
                blk.selected = False
                for p in blk.panels:
                    p.selected = (p is panel)
            self.panel_clicked.emit(panel)
            self.update()

        sel_panels = _collect_selected_panels_vis(self.blocks)
        hidden_count = _count_hidden_panels(self.blocks)

        menu = QMenu(self)
        if len(sel_panels) > 1:
            title_act = menu.addAction(f"Выделено деталей: {len(sel_panels)}")
        else:
            title_act = menu.addAction(f"Деталь: {panel.name}")
        title_act.setEnabled(False)
        menu.addSeparator()

        hide_sel_label = (
            f"Скрыть выделенное ({len(sel_panels)})"
            if len(sel_panels) > 1
            else "Скрыть выделенное"
        )
        act_hide_sel = menu.addAction(hide_sel_label)
        act_hide_unsel = menu.addAction("Скрыть невыделенное")
        act_show_all = (
            menu.addAction(f"Показать все скрытые ({hidden_count})")
            if hidden_count > 0
            else None
        )
        menu.addSeparator()

        ctx = getattr(self, "app_context", None)
        catalog = getattr(ctx, "catalog", None) if ctx is not None else None
        _tex_path, grain_dir = resolve_panel_material_texture(panel, catalog)
        next_dir = next_rotated_texture_direction(panel, grain_dir)
        act_rotate = menu.addAction("Повернуть текстуру на 90°")

        dir_menu = menu.addMenu("Направление текстуры")
        cur_dir = normalize_texture_direction(getattr(panel, "texture_direction", "auto"))
        dir_actions: dict = {}
        for label, code in texture_direction_options_for_panel(panel):
            act = dir_menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(cur_dir == code)
            dir_actions[act] = code

        chosen = menu.exec(global_pos)
        if chosen is None:
            return
        if chosen is act_hide_sel:
            self.hide_selected_panels()
        elif chosen is act_hide_unsel:
            self.hide_unselected_panels()
        elif act_show_all is not None and chosen is act_show_all:
            self.show_all_hidden_panels()
        elif chosen is act_rotate:
            self.panel_texture_direction_requested.emit(panel, next_dir)
        elif chosen in dir_actions:
            new_code = dir_actions[chosen]
            if new_code != cur_dir:
                self.panel_texture_direction_requested.emit(panel, new_code)
