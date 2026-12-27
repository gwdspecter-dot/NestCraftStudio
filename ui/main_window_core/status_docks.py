"""Док-панели, строка состояния и диалоги раздела «Справка» главного окна."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QSize, Qt, QUrl
from PyQt6.QtGui import QDesktopServices, QIcon
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from app.undo import CompositeCommand, EditPropertyCommand
from infra.catalog import CatalogService
from infra.favorite_materials import (
    FavoriteMaterialStore,
    load_favorite_materials,
    save_favorite_materials,
)
from infra.logging_setup import get_logger, log_file_path, setup_logging
from infra.version import APP_VERSION
from models.panel import Panel
from ui.favorite_materials_popup import (
    ActiveMaterialStatusButton,
    CenteredMaterialStatusBar,
    FavoriteMaterialsPopup,
)
from ui.icon_utils import render_svg_pixmap
from ui.panels.browser_panel import BrowserDock
from ui.panels.history_panel import AnalysisDock, HistoryDock
from ui.panels.properties_panel import PropertiesDock
from ui.panels.structure_panel import StructureDock
from ui.theme import current_theme
from ui.whats_new_dialog import WhatsNewDialog

_ICONS_DIR = Path(__file__).resolve().parent.parent / "icons"
_log = get_logger("status_docks")


class MainWindowStatusDocksMixin:
    """Построение док-панелей, строки состояния и окон «О программе» / «Что нового»."""

    def _create_dock_panels(self):
        self.structure_dock = StructureDock(self)
        self.properties_dock = PropertiesDock(self, context=getattr(self, "app_context", None))
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.structure_dock)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.properties_dock)
        self.splitDockWidget(self.structure_dock, self.properties_dock, Qt.Orientation.Vertical)

        self.browser_dock = BrowserDock(self)
        self.analysis_dock = AnalysisDock(self)
        self.history_dock = HistoryDock(self)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.browser_dock)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.analysis_dock)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.history_dock)
        self.splitDockWidget(self.browser_dock, self.analysis_dock, Qt.Orientation.Vertical)
        self.splitDockWidget(self.analysis_dock, self.history_dock, Qt.Orientation.Vertical)
        self._editor_docks = [
            self.structure_dock,
            self.properties_dock,
            self.browser_dock,
            self.analysis_dock,
            self.history_dock,
        ]

    def _open_log_folder(self) -> None:
        """Справка → Открыть папку логов: проводник по фактическому пути log-файла."""
        path = log_file_path()
        if path is None or not path.parent.exists():
            path = setup_logging()
        folder = path.parent
        folder.mkdir(parents=True, exist_ok=True)
        ok = QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder.resolve())))
        if ok:
            self.statusBar().showMessage(f"Папка логов: {folder}", 8000)
        else:
            QMessageBox.information(
                self,
                "Папка логов",
                f"Не удалось открыть проводник.\n\nЛог-файл:\n{path}\n\nПапка:\n{folder}",
            )

    def _show_whats_new(self):
        WhatsNewDialog(self).exec()

    def _show_about(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("О программе — NestCraft Studio")
        dlg.setMinimumWidth(380)
        layout = QVBoxLayout(dlg)

        row = QHBoxLayout()
        logo_path = _ICONS_DIR / "logo.svg"
        if logo_path.is_file():
            icon_lbl = QLabel()
            icon_lbl.setPixmap(QIcon(str(logo_path)).pixmap(QSize(96, 96)))
            icon_lbl.setFixedSize(96, 96)
            row.addWidget(icon_lbl)

        c = current_theme()
        text = QLabel(
            "<h2 style='margin:0'>NestCraft Studio</h2>"
            f"<p style='margin:4px 0 0 0;color:{c.text_dim}'>Проектирование корпусной мебели</p>"
            f"<p style='margin:12px 0 0 0'>Версия <b>{APP_VERSION}</b></p>"
            f"<p style='color:{c.text_dim};font-size:11px'>B-Rep · OpenGL · каталог · кромка · крепёж</p>"
        )
        text.setTextFormat(Qt.TextFormat.RichText)
        text.setWordWrap(True)
        row.addWidget(text, 1)
        layout.addLayout(row)

        btn = QPushButton("Закрыть")
        btn.clicked.connect(dlg.accept)
        layout.addWidget(btn, alignment=Qt.AlignmentFlag.AlignRight)
        dlg.exec()

    def _create_status_bar(self):
        status = CenteredMaterialStatusBar(self)
        self.setStatusBar(status)
        self._status_icon_label = QLabel()
        self._status_icon_label.setFixedSize(16, 16)
        self._status_icon_label.setVisible(False)
        status.addWidget(self._status_icon_label)

        self._favorite_materials_store: FavoriteMaterialStore | None = None
        self._favorite_materials_popup: FavoriteMaterialsPopup | None = None
        self._active_material_btn = ActiveMaterialStatusButton(status)
        self._active_material_btn.clicked.connect(self._toggle_favorite_materials_popup)
        status.set_center_widget(self._active_material_btn)

        mat_label = QLabel("Крепёж: панель → Ctrl+H → вторая панель → мышь + ЛКМ | Esc | Ctrl+Z")
        status.addPermanentWidget(mat_label)
        status.messageChanged.connect(self._on_status_message_changed)
        self._refresh_active_material_button()

    # ── Активный материал построения и избранное в статус-баре ─

    def _get_catalog_service(self):
        ctx = getattr(self, "app_context", None)
        if ctx is not None and getattr(ctx, "catalog", None) is not None:
            return ctx.catalog
        return CatalogService.instance()

    def _ensure_favorite_materials_store(self, *, reload: bool = False) -> FavoriteMaterialStore:
        if self._favorite_materials_store is not None and not reload:
            return self._favorite_materials_store
        default_mid = ""
        try:
            cat = self._get_catalog_service()
            dmat = cat.default_material() if cat is not None else None
            if dmat is not None:
                default_mid = str(dmat.id)
        except Exception:  # noqa: BLE001 — граница SQLite при старте статус-бара
            _log.exception("Не удалось получить материал по умолчанию из каталога")
        store = load_favorite_materials(default_material_id=default_mid)
        if not store.active_material_id and default_mid:
            store.active_material_id = default_mid
        self._favorite_materials_store = store
        return store

    def _reload_favorite_materials_store(self) -> None:
        """Перезагружает группы избранного (например, после смены рабочей папки)."""
        store = self._ensure_favorite_materials_store(reload=True)
        popup = getattr(self, "_favorite_materials_popup", None)
        if popup is not None:
            popup.set_store(store)
        self._refresh_active_material_button()

    def _get_active_build_material_id(self) -> str:
        store = self._ensure_favorite_materials_store()
        mid = str(store.active_material_id or "").strip()
        if mid:
            return mid
        try:
            cat = self._get_catalog_service()
            dmat = cat.default_material() if cat is not None else None
            return str(dmat.id) if dmat is not None else ""
        except Exception:  # noqa: BLE001 — граница SQLite
            _log.exception("Не удалось определить активный материал построения")
            return ""

    def _collect_project_material_ids(self) -> list[str]:
        """Возвращает уникальные material_id всех панелей в текущей открытой модели."""
        ws = getattr(self, "workspace", None)
        vp = ws.current_viewport() if ws is not None else None
        if vp is None:
            return []
        seen: set[str] = set()
        result: list[str] = []
        for blk in getattr(vp, "blocks", None) or ():
            for panel in getattr(blk, "panels", None) or ():
                mid = str(getattr(panel, "material_id", "") or "").strip()
                if mid and mid not in seen:
                    seen.add(mid)
                    result.append(mid)
        return result

    def _selected_panels_for_material_apply(self) -> list[Panel]:
        ws = getattr(self, "workspace", None)
        vp = ws.current_viewport() if ws is not None else None
        if vp is None:
            return []
        panels = list(vp.get_selected_panels()) if hasattr(vp, "get_selected_panels") else []
        if not panels and hasattr(vp, "get_selected_panel"):
            sel = vp.get_selected_panel()
            if isinstance(sel, Panel):
                panels = [sel]
        return [p for p in panels if isinstance(p, Panel)]

    def _refresh_active_material_button(self) -> None:
        btn = getattr(self, "_active_material_btn", None)
        if btn is None:
            return
        is_home = bool(getattr(self, "_is_home_mode", False))
        btn.setVisible(not is_home)
        if is_home:
            popup = getattr(self, "_favorite_materials_popup", None)
            if popup is not None and popup.isVisible():
                popup.hide()
            return
        mid = self._get_active_build_material_id()
        mat = None
        if mid:
            try:
                cat = self._get_catalog_service()
                mat = cat.get_material(mid) if cat is not None else None
            except Exception:  # noqa: BLE001 — граница SQLite
                _log.exception("Не удалось загрузить активный материал %s", mid)
        btn.set_material(mat, material_id=mid)
        sb = self.statusBar()
        if isinstance(sb, CenteredMaterialStatusBar):
            sb.update_center_position()

    def _ensure_favorite_materials_popup(self) -> FavoriteMaterialsPopup:
        popup = getattr(self, "_favorite_materials_popup", None)
        if popup is not None:
            return popup
        store = self._ensure_favorite_materials_store()
        popup = FavoriteMaterialsPopup(
            self,
            store=store,
            catalog_getter=self._get_catalog_service,
            project_material_ids_getter=self._collect_project_material_ids,
            selected_panels_count_getter=lambda: len(self._selected_panels_for_material_apply()),
        )
        popup.material_selected.connect(self._on_active_build_material_selected)
        popup.apply_to_selected_requested.connect(self._apply_material_to_selected_panels)
        popup.popup_closed.connect(self._on_favorite_materials_popup_closed)
        self._favorite_materials_popup = popup
        return popup

    def _toggle_favorite_materials_popup(self) -> None:
        btn = getattr(self, "_active_material_btn", None)
        if btn is None:
            return
        popup = self._ensure_favorite_materials_popup()
        if popup.isVisible():
            popup.hide()
            btn.set_popup_open(False)
        else:
            btn.set_popup_open(True)
            popup.show_above(btn)

    def _on_favorite_materials_popup_closed(self) -> None:
        btn = getattr(self, "_active_material_btn", None)
        if btn is not None:
            btn.set_popup_open(False)

    def _on_active_build_material_selected(
        self,
        material_id: str,
        *,
        persist: bool = True,
        sync_placement: bool = True,
    ) -> None:
        """Обновляет активный материал построения, кнопку статус-бара и активную постановку панелей."""
        mid = str(material_id or "").strip()
        if not mid:
            return
        cat = self._get_catalog_service()
        mat = cat.get_material(mid) if cat is not None else None
        if mat is None:
            return

        store = self._ensure_favorite_materials_store()
        if store.active_material_id != mid:
            store.active_material_id = mid
            if persist:
                try:
                    save_favorite_materials(store)
                except Exception:  # noqa: BLE001 — граница файловой системы
                    _log.exception("Не удалось сохранить активный материал построения")

        self._refresh_active_material_button()

        if sync_placement:
            prev_cfg = getattr(self, "_last_panel_placement_config", None)
            if prev_cfg is not None:
                prev_cfg.material_id = str(mat.id)
                prev_cfg.material_name = str(mat.display_name)
                if float(mat.thickness_mm) > 0:
                    prev_cfg.thickness_mm = float(mat.thickness_mm)

            ws = getattr(self, "workspace", None)
            vp = ws.current_viewport() if ws is not None else None
            if (
                vp is not None
                and getattr(vp, "panel_place_mode", False)
                and getattr(vp, "panel_place_config", None) is not None
            ):
                cfg = vp.panel_place_config.clone()
                cfg.material_id = str(mat.id)
                cfg.material_name = str(mat.display_name)
                if float(mat.thickness_mm) > 0:
                    cfg.thickness_mm = float(mat.thickness_mm)
                self._last_panel_placement_config = cfg.clone()
                vp.update_panel_placement_config(cfg)
                if hasattr(self, "properties_dock") and self.properties_dock is not None:
                    if self.properties_dock.active_mode() == "panel_placement":
                        self.properties_dock.show_panel_placement(cfg, reload_materials=False)

            self._show_status(f"Активный материал построения: «{mat.display_name}»", 4000)

    def _apply_material_to_selected_panels(self, material_id: str) -> None:
        """Назначает выбранный материал всем выделенным панелям сцены за один шаг Undo/Redo."""
        ws = getattr(self, "workspace", None)
        vp = ws.current_viewport() if ws is not None else None
        if vp is None:
            return
        panels = self._selected_panels_for_material_apply()
        if not panels:
            self._show_status("Сначала выделите одну или несколько панелей в сцене", 4000)
            return

        cat = self._get_catalog_service()
        mat = cat.get_material(material_id) if cat is not None else None
        if mat is None:
            QMessageBox.warning(self, "Назначение материала", "Материал не найден в каталоге.")
            return

        cmds = [
            EditPropertyCommand(p, "material", p.material, material_id)
            for p in panels
            if getattr(p, "material_id", None) != material_id
        ]
        if not cmds:
            self._show_status(f"Выделенные панели уже с материалом «{mat.display_name}»", 4000)
            return

        if len(cmds) == 1:
            vp.undo_stack.push(cmds[0], execute=True)
            msg = f"Материал «{mat.display_name}» назначен на «{panels[0].name}»"
        else:
            vp.undo_stack.push(
                CompositeCommand(cmds, f"Материал «{mat.display_name}» ({len(cmds)} шт.)"),
                execute=True,
            )
            msg = f"Материал «{mat.display_name}» назначен на {len(cmds)} панелей"

        if hasattr(self, "properties_dock") and self.properties_dock is not None:
            if len(panels) == 1:
                self.properties_dock.show_object_properties(panels[0])
            else:
                sel = vp.get_selected_panel() if hasattr(vp, "get_selected_panel") else panels[0]
                self.properties_dock.show_object_properties(sel)
        vp.update()
        self._show_status(msg, 5000)

    def _on_status_message_changed(self, message: str) -> None:
        if not message and hasattr(self, "_status_icon_label"):
            self._status_icon_label.clear()
            self._status_icon_label.setVisible(False)

    @staticmethod
    def _infer_status_icon(text: str) -> tuple[str | None, str | None]:
        c = current_theme()
        low = text.lower()
        if "пересечение" in low or "предупреждение" in low:
            return "status_warning.svg", c.warning
        if "ошибка" in low:
            return "status_error.svg", c.error
        if "заглушка сечения" in low:
            return "section_cap.svg", c.accent
        if "направление сечения" in low:
            return "section_flip.svg", c.accent
        if "сечение" in low or "плоскость сечения" in low or "ось сечения" in low:
            return "view_section.svg", c.accent
        if "призраки окружения" in low:
            return "view_isolate.svg", c.accent
        if "магнит" in low:
            return "tool_magnet.svg", c.accent
        if (
            "скопировано" in low
            or "вставка" in low
            or "вставлено" in low
            or "буфер" in low
            or "копирование" in low
            or "точка привязки" in low
        ):
            return "status_clipboard.svg", c.text
        if "свободное перемещение" in low:
            return "status_unlock.svg", c.text
        if low.startswith("ось x") or low.startswith("ось y") or low.startswith("ось z"):
            return "status_lock.svg", c.accent
        if "вид: домой" in low:
            return "status_home.svg", c.text
        if low.startswith("вид:"):
            return "view_iso.svg", c.text
        if "угол" in low:
            return "status_angle.svg", c.accent
        if "отверстие" in low or "шаг ø" in low:
            return "status_hole.svg", c.accent
        if "направляющ" in low:
            return "tool_guide.svg", c.accent
        if (
            "отрезок" in low
            or "отступ" in low
            or "точка 1" in low
            or "точка 2" in low
            or "расстояние" in low
            or "выбрана грань" in low
        ):
            return "tool_measure.svg", c.accent
        if "драйвер" in low or "формула" in low:
            return "status_formula.svg", c.accent
        if (
            "поставлено" in low
            or "зафиксирована" in low
            or "размер [" in low
            or "завершён" in low
            or "загружен" in low
        ):
            return "status_ok.svg", c.success
        if "анализ" in low or "загрузка" in low or "автосохранение" in low or "выполнение" in low:
            return "status_busy.svg", c.accent
        if "δx=" in low or "Δx=" in text or "ΔX=" in text:
            return "tool_move.svg", c.accent
        return None, None

    def _show_status(
        self,
        text: str,
        timeout: int = 4000,
        *,
        icon_name: str | None = None,
        color_hex: str | None = None,
    ) -> None:
        if not hasattr(self, "statusBar") or self.statusBar() is None:
            return
        if icon_name is None:
            icon_name, inferred_color = self._infer_status_icon(text)
            if color_hex is None:
                color_hex = inferred_color
        if hasattr(self, "_status_icon_label"):
            if icon_name:
                pm = render_svg_pixmap(icon_name, color_hex or current_theme().text, 14)
                if pm is not None and not pm.isNull():
                    self._status_icon_label.setPixmap(pm)
                    self._status_icon_label.setVisible(True)
                else:
                    self._status_icon_label.setVisible(False)
            else:
                self._status_icon_label.clear()
                self._status_icon_label.setVisible(False)
        self.statusBar().showMessage(text, timeout)
