"""Компактный виджет списка обработок панели внутри панели «Свойства»."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from models.panel import Panel
from models.panel_modifiers import PanelModifier
from ui.theme import current_theme


def format_modifier_summary(mod: PanelModifier) -> str:
    """Короткая подпись обработки для списков в «Свойствах» и «Структуре»."""
    p = mod.params or {}
    if mod.kind == "corner_fillet":
        return f"Скругление R{float(p.get('radius_mm', 0)):g} ({mod.corner})"
    if mod.kind == "corner_chamfer":
        return f"Фаска {float(p.get('d_u_mm', 0)):g}×{float(p.get('d_v_mm', 0)):g} ({mod.corner})"
    if mod.kind == "corner_notch":
        return f"Вырез угла {float(p.get('size_u_mm', 0)):g}×{float(p.get('size_v_mm', 0)):g} ({mod.corner})"
    if mod.kind == "groove":
        w = float(p.get("width_mm", 0))
        d = float(p.get("depth_mm", 0))
        return f"Паз {w:g}×{d:g} [{mod.face}]"
    if mod.kind == "rect_cutout":
        return f"Вырез {float(p.get('size_u_mm', 0)):g}×{float(p.get('size_v_mm', 0)):g} [{mod.face}]"
    if mod.kind == "circle_cutout":
        return f"Отверстие Ø{float(p.get('diameter_mm', 0)):g} [{mod.face}]"
    return mod.display_title()


class PanelModifiersWidget(QWidget):
    """Секция «Обработки панели» в док-панели «Свойства» (вкл/выкл, удаление, добавление)."""

    # (panel, new_modifiers_list, undo_description)
    modifiers_changed = pyqtSignal(object, list, str)
    # Запрос открытия Конструктора обработок панели
    add_modifier_requested = pyqtSignal()
    # Подсветка выбранной обработки в 3D: (panel, mod_uid)
    modifier_highlighted = pyqtSignal(object, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._panel: Panel | None = None
        self._updating = False

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 6, 4, 4)
        root.setSpacing(4)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        root.addWidget(sep)
        self._sep = sep

        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(6)
        self._title_lbl = QLabel("Обработки панели (0)")
        hdr.addWidget(self._title_lbl, 1)

        self._btn_add = QPushButton("+ Добавить…")
        self._btn_add.setToolTip("Открыть Конструктор обработок панели (Ctrl+Shift+E)")
        self._btn_add.clicked.connect(self.add_modifier_requested.emit)
        hdr.addWidget(self._btn_add)
        root.addLayout(hdr)

        self._list = QListWidget()
        self._list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._list.currentRowChanged.connect(self._on_current_row_changed)
        self._list.setMaximumHeight(160)
        root.addWidget(self._list)

        self.refresh_theme()
        self.setVisible(False)

    def refresh_theme(self) -> None:
        c = current_theme()
        self._title_lbl.setStyleSheet(f"font-weight: 600; color: {c.heading};")
        self._sep.setStyleSheet(f"color: {c.border};")
        self._list.setStyleSheet(
            f"QListWidget {{ background: {c.bg_input}; border: 1px solid {c.border}; }}"
        )

    def set_panel(self, panel: Panel | None) -> None:
        """Обновляет список обработок для выделенной панели (скрывается для не-панелей)."""
        self._updating = True
        try:
            self._panel = panel if isinstance(panel, Panel) else None
            self._list.clear()
            if self._panel is None:
                self.setVisible(False)
                return

            mods = list(getattr(self._panel, "modifiers", None) or [])
            self._title_lbl.setText(f"Обработки панели ({len(mods)})")
            self._list.setVisible(bool(mods))
            for mod in mods:
                item = QListWidgetItem(self._list)
                item.setData(Qt.ItemDataRole.UserRole, str(mod.uid))
                row_w = self._make_row_widget(mod)
                item.setSizeHint(row_w.sizeHint())
                self._list.addItem(item)
                self._list.setItemWidget(item, row_w)

            self.setVisible(True)
        finally:
            self._updating = False

    def _make_row_widget(self, mod: PanelModifier) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(6)

        chk = QCheckBox()
        chk.setChecked(bool(mod.enabled))
        chk.setToolTip("Включить / отключить обработку без удаления")
        uid = str(mod.uid)
        chk.toggled.connect(lambda checked, u=uid: self._on_toggle_modifier(u, checked))
        lay.addWidget(chk)

        summary = format_modifier_summary(mod)
        if mod.label and mod.label not in summary:
            summary = f"{mod.label} — {summary}"
        lbl = QLabel(summary)
        lbl.setToolTip(summary)
        if not mod.enabled:
            lbl.setStyleSheet(f"color: {current_theme().text_dim}; text-decoration: line-through;")
        lay.addWidget(lbl, 1)

        btn_del = QPushButton("×")
        btn_del.setFixedWidth(22)
        btn_del.setToolTip("Удалить обработку")
        btn_del.clicked.connect(lambda _checked=False, u=uid: self._on_delete_modifier(u))
        lay.addWidget(btn_del)
        return w

    def _on_current_row_changed(self, row: int) -> None:
        if self._updating or self._panel is None:
            return
        if row < 0:
            self.modifier_highlighted.emit(self._panel, "")
            return
        item = self._list.item(row)
        uid = str(item.data(Qt.ItemDataRole.UserRole) or "") if item is not None else ""
        self.modifier_highlighted.emit(self._panel, uid)

    def _on_toggle_modifier(self, uid: str, enabled: bool) -> None:
        if self._updating or self._panel is None:
            return
        new_mods: list[PanelModifier] = []
        changed_title = "Обработка"
        for m in getattr(self._panel, "modifiers", None) or []:
            cm = m.clone()
            if str(cm.uid) == uid:
                cm.enabled = bool(enabled)
                changed_title = cm.display_title()
            new_mods.append(cm)
        state = "Включена" if enabled else "Отключена"
        self.modifiers_changed.emit(self._panel, new_mods, f"{state} обработка: {changed_title}")

    def _on_delete_modifier(self, uid: str) -> None:
        if self._updating or self._panel is None:
            return
        old_mods = list(getattr(self._panel, "modifiers", None) or [])
        removed = next((m for m in old_mods if str(m.uid) == uid), None)
        if removed is None:
            return
        new_mods = [m.clone() for m in old_mods if str(m.uid) != uid]
        self.modifiers_changed.emit(
            self._panel,
            new_mods,
            f"Удаление обработки: {removed.display_title()}",
        )
