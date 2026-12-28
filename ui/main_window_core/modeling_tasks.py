"""Команды моделирования деталей, замечания, фоновые задачи анализа коллизий и Undo/Redo."""

from __future__ import annotations

from PyQt6.QtWidgets import QMessageBox
from app.background_tasks import (
    CollisionAnalysisResult,
    CollisionAnalysisSnapshot,
    TASK_AUTOSAVE,
    TASK_COLLISION,
    TASK_PROJECT_LOAD,
)
from app.undo import AddMultiplePanelsCommand, AddPanelCommand, ReplaceBlocksCommand
from cad.room_geometry import check_room_issues
from domain.panel_placement import (
    DEFAULT_PANEL_NAMES,
    PanelBox,
    PanelPlacementConfig,
    default_panel_name,
    default_span_dims_from_bounding_frame,
    format_panel_display_name,
)
from infra.catalog import CatalogService
from infra.logging_setup import get_logger
from infra.project_io import ProjectDataSnapshot, materialize_project_snapshot
from models.panel import (
    Block,
    Panel,
    ParametricCabinet,
    ensure_root_block,
    next_assembly_pos_num,
)
from pathlib import Path
from ui.dialogs import CreatePanelDialog, LinearArrayDialog, MirrorPanelDialog
from ui.theme import current_theme

_log = get_logger("ui")


class MainWindowModelingTasksMixin:
    """Команды моделирования деталей, замечания, фоновые задачи анализа коллизий и Undo/Redo."""

    def add_new_panel(self, panel_type: str):
        """Открывает конструктор панели и добавляет её в сцену"""
        vp = self.workspace.current_viewport()
        if not vp:
            return

        # Если сейчас выделена какая-то деталь, предлагаем ставить новую рядом с ней;
        # иначе ориентируемся на начало координат габаритной рамки изделия (если задана).
        sel = vp.get_selected_panel()
        bf = getattr(vp, "bounding_frame", None)
        base_x = float(bf.x) if bf is not None else 0.0
        base_y = float(bf.y) if bf is not None else 0.0
        base_z = float(bf.z) if bf is not None else 0.0
        if (
            sel is None
            and bf is None
            and getattr(vp, "workspace_mode", "product") == "room"
            and getattr(vp, "room_workspace", None) is not None
        ):
            rf = vp.room_workspace.room_frame
            (rx0, ry0, rz0), (rx1, _ry1, rz1) = rf.world_aabb()
            base_x = round(0.5 * (rx0 + rx1), 1)
            base_y = float(ry0)
            base_z = round(0.5 * (rz0 + rz1), 1)
        def_x = sel.x + sel.width if (sel and panel_type != "vertical") else (sel.x if sel else base_x)
        def_y = sel.y if sel else base_y
        def_z = sel.z if sel else base_z

        active_mat_id = (
            self._get_active_build_material_id()
            if hasattr(self, "_get_active_build_material_id")
            else ""
        )
        dlg = CreatePanelDialog(
            panel_type,
            def_x,
            def_y,
            def_z,
            self,
            bounding_frame=bf,
            material_id=active_mat_id or None,
        )
        if dlg.exec():
            data = dlg.get_panel_data()

            # Новые панели добавляются напрямую в структуру модели без создания блока
            target_block = ensure_root_block(vp.blocks, name=self.project_name or "Изделие")

            p = Panel(
                data["name"], data["x"], data["y"], data["z"],
                data["width"], data["height"], data["depth"],
                "",
                material_id=active_mat_id or None,
            )
            # Ось толщины по типу панели
            if panel_type == "vertical":
                p.thickness_axis = 0
            elif panel_type == "horizontal":
                p.thickness_axis = 1
            else:
                p.thickness_axis = 2
            p.lock_thickness_to_material()
            if data["has_groove"]:
                groove_side = "right" if panel_type == "vertical" else "top"
                p.add_back_groove(side=groove_side)

            for b in vp.blocks:
                for old_p in b.panels:
                    old_p.selected = False
            p.selected = True
            vp.selected_room_object = None

            vp.undo_stack.push(AddPanelCommand(vp.blocks, target_block, p, f"Построение: {p.name}"))
            self._refresh_structure()
            self.structure_dock.highlight_object(p)
            self.properties_dock.show_object_properties(p)
            self._update_coord_boxes(p.x, p.y, p.z)
            vp.update()

    def _sync_panel_placement_actions(self, active: bool, panel_type: str | None = None) -> None:
        """Синхронизирует состояние кнопок постановки панелей без повторного вызова слотов."""
        mapping = (
            ("act_panel_vert", "vertical"),
            ("act_panel_hor", "horizontal"),
            ("act_panel_front", "frontal"),
        )
        for attr, ptype in mapping:
            act = getattr(self, attr, None)
            if act is None:
                continue
            act.blockSignals(True)
            act.setChecked(bool(active and panel_type == ptype))
            act.blockSignals(False)

    def _build_initial_placement_config(self, panel_type: str, vp) -> PanelPlacementConfig:
        """Формирует стартовые настройки постановки с учётом текущего материала и габаритной рамки."""
        prev_cfg = getattr(self, "_last_panel_placement_config", None)
        mat_id = ""
        mat_name = ""
        thickness_mm = 16.0

        try:
            ctx = getattr(self, "app_context", None)
            cat = ctx.catalog if (ctx is not None and getattr(ctx, "catalog", None) is not None) else CatalogService.instance()
            mat = None
            active_mid = (
                self._get_active_build_material_id()
                if hasattr(self, "_get_active_build_material_id")
                else ""
            )
            if active_mid:
                mat = cat.get_material(active_mid)
            if mat is None and isinstance(prev_cfg, PanelPlacementConfig) and prev_cfg.material_id:
                mat = cat.get_material(prev_cfg.material_id)
            if mat is None:
                mat = cat.default_material()
            if mat is not None:
                mat_id = str(mat.id)
                mat_name = str(mat.display_name)
                if float(mat.thickness_mm) > 0:
                    thickness_mm = float(mat.thickness_mm)
        except Exception:
            _log.exception("Не удалось прочитать материал каталога для постановки панели")

        bf = getattr(vp, "bounding_frame", None)
        d1, d2 = default_span_dims_from_bounding_frame(panel_type, bf, thickness_mm)

        mode = prev_cfg.mode if isinstance(prev_cfg, PanelPlacementConfig) else "two_point"
        side = prev_cfg.thickness_side if isinstance(prev_cfg, PanelPlacementConfig) else "positive"
        anchor = prev_cfg.stamp_anchor if isinstance(prev_cfg, PanelPlacementConfig) else "min"
        niche_clr = prev_cfg.niche_clearance_mm if isinstance(prev_cfg, PanelPlacementConfig) else 0.0
        niche_front = prev_cfg.niche_front_inset_mm if isinstance(prev_cfg, PanelPlacementConfig) else 0.0
        niche_back = prev_cfg.niche_back_inset_mm if isinstance(prev_cfg, PanelPlacementConfig) else 0.0
        niche_z = prev_cfg.niche_z_align if isinstance(prev_cfg, PanelPlacementConfig) else "front"
        niche_cnt = prev_cfg.niche_count if isinstance(prev_cfg, PanelPlacementConfig) else 1
        groove = prev_cfg.has_groove if isinstance(prev_cfg, PanelPlacementConfig) else False
        serial = prev_cfg.serial_mode if isinstance(prev_cfg, PanelPlacementConfig) else True
        name = default_panel_name(panel_type)
        if isinstance(prev_cfg, PanelPlacementConfig) and prev_cfg.name:
            if prev_cfg.name not in DEFAULT_PANEL_NAMES.values():
                name = prev_cfg.name

        return PanelPlacementConfig(
            panel_type=panel_type,
            mode=mode,
            name=name,
            material_id=mat_id,
            material_name=mat_name,
            thickness_mm=thickness_mm,
            thickness_side=side,
            stamp_dim1_mm=d1,
            stamp_dim2_mm=d2,
            stamp_anchor=anchor,
            niche_clearance_mm=niche_clr,
            niche_front_inset_mm=niche_front,
            niche_back_inset_mm=niche_back,
            niche_z_align=niche_z,
            niche_count=niche_cnt,
            has_groove=groove,
            serial_mode=serial,
        )

    def start_panel_placement_tool(self, panel_type: str) -> None:
        """Включает (или выключает повторным кликом) интерактивную постановку панели во вьюпорте."""
        vp = self.workspace.current_viewport()
        if not vp:
            self._sync_panel_placement_actions(False)
            return

        if (
            getattr(vp, "panel_place_mode", False)
            and getattr(vp, "panel_place_config", None) is not None
            and vp.panel_place_config.panel_type == panel_type
        ):
            vp.stop_panel_placement()
            return

        cfg = self._build_initial_placement_config(panel_type, vp)
        self._last_panel_placement_config = cfg.clone()
        vp.start_panel_placement(cfg)
        if hasattr(self, "properties_dock") and self.properties_dock is not None:
            self.properties_dock.show()
            self.properties_dock.show_panel_placement(cfg, reload_materials=True)

    def _on_panel_placement_config_changed(self, config: PanelPlacementConfig) -> None:
        """Передаёт изменения параметров из панели «Свойства» в активный инструмент вьюпорта."""
        if not isinstance(config, PanelPlacementConfig):
            return
        self._last_panel_placement_config = config.clone()
        if config.material_id and hasattr(self, "_on_active_build_material_selected"):
            self._on_active_build_material_selected(config.material_id, sync_placement=False)
        vp = self.workspace.current_viewport()
        if vp is not None and getattr(vp, "panel_place_mode", False):
            vp.update_panel_placement_config(config)
            self._sync_panel_placement_actions(True, config.panel_type)

    def _on_panel_placement_manual_requested(self, panel_type: str) -> None:
        """Переключает пользователя из интерактивного режима в классический диалог координат."""
        vp = self.workspace.current_viewport()
        if vp is not None and getattr(vp, "panel_place_mode", False):
            vp.stop_panel_placement(quiet=True)
        self.add_new_panel(panel_type)

    def _on_panel_placement_finish_requested(self) -> None:
        """Завершает режим интерактивной постановки по кнопке в панели «Свойства»."""
        vp = self.workspace.current_viewport()
        if vp is not None:
            vp.stop_panel_placement()

    def _on_panel_placement_state_changed(
        self,
        active: bool,
        config: PanelPlacementConfig | None,
    ) -> None:
        """Синхронизирует тулбар и панель «Свойства» при входе/выходе и горячих клавишах Space/Tab."""
        if active and isinstance(config, PanelPlacementConfig):
            self._last_panel_placement_config = config.clone()
            self._sync_panel_placement_actions(True, config.panel_type)
            if hasattr(self, "properties_dock") and self.properties_dock is not None:
                if self.properties_dock.active_mode() == "panel_placement":
                    self.properties_dock.show_panel_placement(config, reload_materials=False)
            return

        self._sync_panel_placement_actions(False)
        if hasattr(self, "properties_dock") and self.properties_dock is not None:
            if self.properties_dock.active_mode() == "panel_placement":
                vp = self.workspace.current_viewport()
                sel = vp.get_selected_panel() if vp is not None else None
                self.properties_dock.show_object_properties(sel)

    def _on_panel_placement_committed(
        self,
        box_or_boxes: PanelBox | list[PanelBox] | tuple[PanelBox, ...],
        config: PanelPlacementConfig,
    ) -> None:
        """Создаёт одну или серию панелей (равное деление проёма) за один шаг Undo."""
        vp = self.workspace.current_viewport()
        if vp is None:
            return
        if isinstance(box_or_boxes, PanelBox):
            boxes = [box_or_boxes] if box_or_boxes.valid else []
        elif isinstance(box_or_boxes, (list, tuple)):
            boxes = [b for b in box_or_boxes if isinstance(b, PanelBox) and b.valid]
        else:
            return
        if not boxes:
            return

        target_block = ensure_root_block(vp.blocks, name=self.project_name or "Изделие")
        base_name = config.effective_base_name()
        multi = len(boxes) > 1
        created: list[Panel] = []
        for idx, box in enumerate(boxes, start=1):
            label_base = f"{base_name} {idx}" if multi else base_name
            display_name = format_panel_display_name(label_base, box)
            p = Panel(
                display_name,
                float(box.x),
                float(box.y),
                float(box.z),
                float(box.width),
                float(box.height),
                float(box.depth),
                "",
                material_id=config.material_id or None,
                thickness_axis=int(box.thickness_axis),
                rebuild=False,
            )
            p.lock_thickness_to_material()
            if config.has_groove:
                groove_side = "right" if config.panel_type == "vertical" else "top"
                p.add_back_groove(side=groove_side)
            else:
                p.rebuild_geometry()
            created.append(p)

        for b in vp.blocks:
            for old_p in b.panels:
                old_p.selected = False
        for p in created:
            p.selected = True
        vp.selected_room_object = None

        first = created[0]
        if len(created) == 1:
            vp.undo_stack.push(AddPanelCommand(vp.blocks, target_block, first, f"Построение: {first.name}"))
            status = f"Создана панель «{first.name}» в ({first.x:.1f}, {first.y:.1f}, {first.z:.1f}) мм"
        else:
            vp.undo_stack.push(
                AddMultiplePanelsCommand(
                    vp.blocks,
                    target_block,
                    created,
                    f"Деление проёма: {len(created)} × {base_name}",
                )
            )
            status = f"Создано {len(created)} панелей «{base_name}» (равное деление проёма)"

        self._refresh_structure()
        self.structure_dock.highlight_object(first)
        if not config.serial_mode:
            self.properties_dock.show_object_properties(first)
        self._update_coord_boxes(first.x, first.y, first.z)
        self._show_status(status, 6000)
        vp.update()

    @staticmethod
    def _next_copy_name(base_name: str, existing_names: set[str]) -> str:
        """Имя копии без «(Копия) (Копия)…»: «Стол» → «Стол (Копия)», затем «Стол (Копия 2)»."""
        import re
        name = (base_name or "Панель").strip()
        # Срезаем хвост « (Копия)» / « (Копия N)»
        m = re.match(r"^(.*?)(?:\s*\(Копия(?:\s+\d+)?\))+$", name)
        if m:
            name = m.group(1).strip() or name
        candidate = f"{name} (Копия)"
        if candidate not in existing_names:
            return candidate
        n = 2
        while True:
            candidate = f"{name} (Копия {n})"
            if candidate not in existing_names:
                return candidate
            n += 1

    @staticmethod
    def _next_pos_num(block, preferred_prefix: str = "") -> str:
        """Уникальный pos_num внутри блока: prefix.N или просто свободный индекс."""
        used = {str(getattr(p, "pos_num", "") or "") for p in getattr(block, "panels", [])}
        prefix = preferred_prefix or str(getattr(block, "pos_num", "") or "1")
        idx = len(getattr(block, "panels", [])) + 1
        while True:
            cand = f"{prefix}.{idx}"
            if cand not in used:
                return cand
            idx += 1

    def duplicate_selected_panel(self):
        """Дублирует выбранную панель (Ctrl+D) со сдвигом на шаг сетки.

        Копируются: размеры, поворот, кромка, материал, пазы, присадка.
        """
        vp = self.workspace.current_viewport()
        if not vp:
            return
        sel = vp.get_selected_panel()
        if not sel:
            return

        target_block = None
        for b in vp.blocks:
            if sel in b.panels:
                target_block = b
                break
        if target_block is None:
            target_block = ensure_root_block(vp.blocks, name=self.project_name or "Изделие")

        # Сдвиг: вертикальные — по X, горизонтальные — по Y
        offset_x = vp.move_step if sel.width <= sel.height else 0.0
        offset_y = vp.move_step if sel.width > sel.height else 0.0

        existing_names = {
            str(getattr(p, "name", "") or "")
            for b in vp.blocks
            for p in getattr(b, "panels", [])
        }
        new_name = self._next_copy_name(sel.name, existing_names)
        if getattr(target_block, "is_root", False) or not getattr(target_block, "is_assembly", True):
            new_pos = ""
        else:
            new_pos = self._next_pos_num(target_block, str(getattr(target_block, "pos_num", "") or "1"))

        clone = sel.clone(
            name=new_name,
            x=float(sel.x) + offset_x,
            y=float(sel.y) + offset_y,
            z=float(sel.z),
            pos_num=new_pos,
            role="",  # не структурная деталь корпуса
            keep_relation_tags=False,  # копия не принадлежит стыкам/ассоциациям оригинала
        )

        sel.selected = False
        clone.selected = True
        vp.undo_stack.push(AddPanelCommand(vp.blocks, target_block, clone, f"Дублирование: {clone.name}"))
        self._refresh_structure()
        self.properties_dock.show_object_properties(clone)
        self._update_coord_boxes(clone.x, clone.y, clone.z)
        vp.update()

    def mirror_selected_panel(self):
        """Создаёт зеркальную копию выбранной детали (Ctrl+M) с отражением кромок, пазов и сверловки."""
        from cad.array_mirror import build_mirror_panel, compute_mirror_plane_coord

        vp = self.workspace.current_viewport()
        if not vp:
            return
        sel = vp.get_selected_panel()
        if not sel:
            self.statusBar().showMessage("Зеркальная копия: сначала выберите деталь в 3D или дереве проекта", 4000)
            return

        target_block = None
        for b in vp.blocks:
            if sel in b.panels:
                target_block = b
                break
        if target_block is None:
            target_block = ensure_root_block(vp.blocks, name=self.project_name or "Изделие")

        dlg = MirrorPanelDialog(sel, target_block, self)
        if not dlg.exec():
            return
        params = dlg.get_mirror_params()

        existing_names = {
            str(getattr(p, "name", "") or "")
            for b in vp.blocks
            for p in getattr(b, "panels", [])
        }
        if getattr(target_block, "is_root", False) or not getattr(target_block, "is_assembly", True):
            new_pos = ""
        else:
            new_pos = self._next_pos_num(target_block, str(getattr(target_block, "pos_num", "") or "1"))
        plane_c = compute_mirror_plane_coord(
            sel,
            axis=params["axis"],
            mode=params["mode"],
            custom_coord=params["custom_coord"],
            block=target_block,
        )

        mirrored = build_mirror_panel(
            sel,
            axis=params["axis"],
            mode=params["mode"],
            custom_coord=params["custom_coord"],
            mirror_features=params["mirror_features"],
            existing_names=existing_names,
            pos_num=new_pos,
            block=target_block,
        )

        sel.selected = False
        mirrored.selected = True
        vp.undo_stack.push(AddPanelCommand(vp.blocks, target_block, mirrored, f"Зеркальная копия: {mirrored.name}"))
        self._refresh_structure()
        self.properties_dock.show_object_properties(mirrored)
        self._update_coord_boxes(mirrored.x, mirrored.y, mirrored.z)
        self.statusBar().showMessage(
            f"Создана зеркальная копия «{mirrored.name}» по оси {params['axis']} (плоскость {plane_c:.1f} мм)",
            5000,
        )
        vp.update()

    def array_selected_panel(self):
        """Создаёт линейный массив копий выбранной детали (Ctrl+Shift+A) с шагом, просветом или делением проёма."""
        from cad.array_mirror import build_linear_array_panels

        vp = self.workspace.current_viewport()
        if not vp:
            return
        sel = vp.get_selected_panel()
        if not sel:
            self.statusBar().showMessage("Линейный массив: сначала выберите деталь (полку, перегородку, стойку)", 4000)
            return

        target_block = None
        for b in vp.blocks:
            if sel in b.panels:
                target_block = b
                break
        if target_block is None:
            target_block = ensure_root_block(vp.blocks, name=self.project_name or "Изделие")

        dlg = LinearArrayDialog(sel, self)
        if not dlg.exec():
            return
        params = dlg.get_array_params()

        existing_names = {
            str(getattr(p, "name", "") or "")
            for b in vp.blocks
            for p in getattr(b, "panels", [])
        }
        assign_pos = (
            not getattr(target_block, "is_root", False)
            and bool(getattr(target_block, "is_assembly", True))
        )
        prefix = str(getattr(target_block, "pos_num", "") or "1")
        clones = build_linear_array_panels(
            sel,
            axis=params["axis"],
            count=params["count"],
            spacing_mode=params["spacing_mode"],
            value_mm=params["value_mm"],
            existing_names=existing_names,
            pos_prefix=prefix,
            start_pos_index=len(getattr(target_block, "panels", [])) + 1,
        )
        if not clones:
            return
        if not assign_pos:
            for c in clones:
                c.pos_num = ""

        sel.selected = False
        for c in clones:
            c.selected = False
        clones[-1].selected = True

        vp.undo_stack.push(
            AddMultiplePanelsCommand(
                vp.blocks,
                target_block,
                clones,
                f"Линейный массив ({len(clones)} шт.): {sel.name}",
            )
        )
        self._refresh_structure()
        self.properties_dock.show_object_properties(clones[-1])
        self._update_coord_boxes(clones[-1].x, clones[-1].y, clones[-1].z)
        self.statusBar().showMessage(
            f"Линейный массив: добавлено {len(clones)} шт. вдоль оси {params['axis']}",
            5000,
        )
        vp.update()

    def clear_scene(self):
        """Очищает сцену для конструирования изделия с нуля"""
        vp = self.workspace.current_viewport()
        if not vp:
            return
        if hasattr(vp, "_free_all_panel_gpu"):
            vp._free_all_panel_gpu()
        empty = [Block("Изделие", "", "", is_assembly=False, is_root=True)]
        vp.undo_stack.push(
            ReplaceBlocksCommand(vp.blocks, empty, "Очистка сцены"),
            execute=True,
        )
        self._refresh_structure()
        self.properties_dock.show_object_properties(None)
        vp.update()

    def add_cabinet_from_template(self, template_code: str):
        vp = self.workspace.current_viewport()
        if not vp:
            return

        pos_str = next_assembly_pos_num(vp.blocks)
        idx = int(pos_str)
        code_str = f"{idx:02d}.00"

        next_x_base = max([b.x + b.width for b in vp.blocks if isinstance(b, ParametricCabinet) and b.y < 1000], default=0.0)
        next_x_upper = max([b.x + b.width for b in vp.blocks if isinstance(b, ParametricCabinet) and b.y >= 1000], default=0.0)

        if template_code == "base_600":
            cab = ParametricCabinet(f"Блок{idx} (Тумба 600)", next_x_base, 100, 0, 600, 720, 560, 16, 1, False, False, True, pos_str, code_str)
        elif template_code == "base_800":
            cab = ParametricCabinet(f"Блок{idx} (Тумба 800)", next_x_base, 100, 0, 800, 720, 560, 16, 2, False, False, True, pos_str, code_str)
        elif template_code == "upper_600":
            cab = ParametricCabinet(f"Блок{idx} (Верх 600)", next_x_upper, 1400, 0, 600, 720, 320, 16, 2, True, True, True, pos_str, code_str)
        elif template_code == "tall_600":
            cab = ParametricCabinet(f"Блок{idx} (Пенал 600)", next_x_base, 100, 0, 600, 2140, 560, 16, 4, True, True, True, pos_str, code_str)
        else:
            return

        new_list = list(vp.blocks) + [cab]
        vp.undo_stack.push(
            ReplaceBlocksCommand(vp.blocks, new_list, f"Модуль: {cab.name}"),
            execute=True,
        )
        self._refresh_structure()
        vp.update()

    def select_panel_by_uid(self, panel_uid: str) -> bool:
        """Выделяет деталь в сцене по её uid (по двойному клику в списке «Проблемы»)."""
        uid = str(panel_uid or "").strip()
        if not uid:
            return False
        vp = self.workspace.current_viewport()
        if not vp:
            return False
        target = None
        for b in vp.blocks:
            for p in getattr(b, "panels", []):
                is_match = str(getattr(p, "uid", "")) == uid
                p.selected = is_match
                if is_match:
                    target = p
        if target is None:
            return False
        self.properties_dock.show_object_properties(target)
        self.structure_dock.highlight_object(target)
        self._update_coord_boxes(target.x, target.y, target.z)
        vp.update()
        return True

    def _refresh_issues_only(self, extra_issues: list | None = None) -> None:
        """Обновляет единый список «Проблемы» (материалы, кромки, толщина крепежа, отступы, пазы, кэш коллизий) в AnalysisDock."""
        from cad.cad_kernel import CADKernel
        from domain.issues import check_scene_issues, issues_from_collision_hits

        if not hasattr(self, "analysis_dock") or self.analysis_dock is None:
            return
        vp = self.workspace.current_viewport()
        if not vp:
            return
        issues = list(extra_issues or [])
        if getattr(vp, "workspace_mode", "product") == "room" and getattr(vp, "room_workspace", None) is not None:
            issues.extend(check_room_issues(vp.room_workspace))
        issues.extend(check_scene_issues(vp.blocks, include_collisions=False))

        all_panels = [p for b in vp.blocks for p in getattr(b, "panels", [])]
        if self._collision_cache_hits is not None and self._collision_cache_sig is not None:
            try:
                cur_sig = tuple(CADKernel._panel_collision_token(p) for p in all_panels)
                if cur_sig == self._collision_cache_sig:
                    live_set = set(all_panels)
                    live_hits = [
                        (p1, p2, vol)
                        for p1, p2, vol in self._collision_cache_hits
                        if p1 in live_set and p2 in live_set
                    ]
                    issues.extend(issues_from_collision_hits(live_hits))
            except Exception:
                _log.exception("Ошибка проверки кэша коллизий при обновлении списка проблем")

        if hasattr(self.analysis_dock, "set_issues"):
            self.analysis_dock.set_issues(issues)
        else:
            self.analysis_dock.list_widget.clear()
            for iss in issues:
                self.analysis_dock.list_widget.addItem(iss.format_line())

    def _apply_collision_results(
        self,
        vp,
        all_panels: list[Panel],
        hits: list[tuple[Panel, Panel, float | None]],
    ) -> None:
        from domain.issues import check_scene_issues, issues_from_collision_hits

        live_set = set(all_panels)
        all_issues = []
        if vp is not None:
            all_issues.extend(check_scene_issues(vp.blocks, include_collisions=False))

        live_hits = []
        for p1, p2, vol in hits:
            if p1 not in live_set or p2 not in live_set:
                continue
            p1.selected = True
            p2.selected = True
            live_hits.append((p1, p2, vol))

        all_issues.extend(issues_from_collision_hits(live_hits))
        if hasattr(self.analysis_dock, "set_issues"):
            self.analysis_dock.set_issues(all_issues)
        else:
            self.analysis_dock.list_widget.clear()
            if all_issues:
                for iss in all_issues:
                    self.analysis_dock.list_widget.addItem(iss.format_line())
            else:
                self.analysis_dock.list_widget.addItem(
                    "Ошибок нет! Замечаний и пересечений деталей не обнаружено."
                )
        if vp is not None:
            vp.update()

    def _on_bg_task_started(self, task_id: int, kind: str, message: str) -> None:
        if not self.bg_tasks.is_latest(task_id, kind):
            return
        if message:
            self._show_status(message, 4000, icon_name="status_busy.svg")

    def _on_bg_task_progress(
        self,
        task_id: int,
        kind: str,
        current: int,
        total: int,
        message: str,
    ) -> None:
        if not self.bg_tasks.is_latest(task_id, kind):
            return
        if total > 0:
            pct = int(round(current * 100.0 / max(1, total)))
            text = f"{message} ({pct}%)" if message else f"Выполнение ({current}/{total}, {pct}%)"
        else:
            text = message
        if text:
            self._show_status(text, 4000, icon_name="status_busy.svg")

    def _on_bg_task_finished(self, task_id: int, kind: str, result: object) -> None:
        # Загрузки нескольких файлов (пакетный Drag&Drop) применяются все, а не только последняя
        if kind != TASK_PROJECT_LOAD and not self.bg_tasks.is_latest(task_id, kind):
            return
        if kind == TASK_AUTOSAVE:
            if isinstance(result, Path):
                _log.debug("Background autosave completed: %s", result)
            return
        if kind == TASK_PROJECT_LOAD and isinstance(result, ProjectDataSnapshot):
            try:
                loaded = materialize_project_snapshot(
                    result,
                    progress_cb=lambda cur, tot, msg: self._show_status(msg, 3000, icon_name="status_busy.svg"),
                )
                self._apply_loaded_project_result(result.path, loaded)
            except Exception as exc:
                _log.exception("Failed to materialize loaded project %s", result.path)
                QMessageBox.critical(self, "Ошибка открытия", str(exc))
            return
        if kind == TASK_COLLISION and isinstance(result, CollisionAnalysisResult):
            self._on_collision_result_ready(result, task_id=task_id)

    def _on_bg_task_failed(self, task_id: int, kind: str, error_msg: str) -> None:
        if not self.bg_tasks.is_latest(task_id, kind):
            return
        self._show_status(
            f"Ошибка фоновой операции ({kind}): {error_msg}",
            6000,
            icon_name="status_warning.svg",
            color_hex=current_theme().warning,
        )
        if kind == TASK_PROJECT_LOAD:
            QMessageBox.critical(self, "Ошибка открытия", error_msg)

    def run_collision_analysis(self, async_run: bool = True):

        vp = self.workspace.current_viewport()
        if not vp:
            return

        self.analysis_dock.list_widget.clear()
        all_panels = [p for b in vp.blocks for p in b.panels]

        # Коллизии строятся из CollisionPanelSnapshot (свой B-Rep в воркере),
        # ждать geometry_pending нельзя — флаг мог зависнуть, анализ «Проблемы» блокировался навсегда.
        pending_n = sum(1 for p in all_panels if getattr(p, "geometry_pending", False))
        if pending_n:
            self._show_status(
                f"У {pending_n} дет. ещё строится mesh-превью; анализ коллизий всё равно запускается",
                4000,
                icon_name="status_busy.svg",
            )

        snap = CollisionAnalysisSnapshot.from_panels(all_panels, min_volume=0.1)
        scene_sig = snap.scene_sig
        if (
            self._collision_cache_sig == scene_sig
            and self._collision_cache_hits is not None
        ):
            self._apply_collision_results(vp, all_panels, self._collision_cache_hits)
            return

        if async_run:
            if hasattr(self.analysis_dock, "set_busy_message"):
                self.analysis_dock.set_busy_message("Анализ пересечений…")
            else:
                self.analysis_dock.list_widget.addItem("Анализ пересечений…")

        task_id, _snap = self.bg_tasks.submit_collision_analysis(
            snap,
            min_volume=0.1,
            sync=not async_run,
        )
        self._collision_run_seq = task_id
        task_tabs = getattr(self, "_collision_task_tabs", None)
        if not isinstance(task_tabs, dict):
            task_tabs = {}
            self._collision_task_tabs = task_tabs
        if hasattr(vp, "doc_state"):
            task_tabs[task_id] = vp.doc_state.tab_id

    def _on_collision_result_ready(
        self,
        result: CollisionAnalysisResult,
        *,
        task_id: int | None = None,
    ) -> None:
        target_vp = None
        task_tabs = getattr(self, "_collision_task_tabs", None)
        if task_id is not None and isinstance(task_tabs, dict):
            origin_tab_id = task_tabs.pop(task_id, None)
            if origin_tab_id:
                for cand in self.workspace.iter_viewports():
                    if hasattr(cand, "doc_state") and cand.doc_state.tab_id == origin_tab_id:
                        target_vp = cand
                        break
                if target_vp is None:
                    # Вкладка-инициатор уже закрыта — отбрасываем устаревший результат
                    return
        if target_vp is None:
            target_vp = self.workspace.current_viewport()
        if not target_vp:
            return
        all_panels = [p for b in target_vp.blocks for p in b.panels]
        current_sig = CollisionAnalysisSnapshot.from_panels(all_panels).scene_sig
        if result.scene_sig != current_sig:
            _log.debug(
                "Discard stale collision result (task_id=%s): scene changed during analysis",
                task_id,
            )
            return
        live_hits = result.resolve_for_panels(all_panels)
        has_errors = any(vol is None for _, _, vol in live_hits)
        if hasattr(target_vp, "doc_state"):
            target_vp.doc_state.collision_cache_sig = None if has_errors else result.scene_sig
            target_vp.doc_state.collision_cache_hits = None if has_errors else live_hits
        else:
            self._collision_cache_sig = None if has_errors else result.scene_sig
            self._collision_cache_hits = None if has_errors else live_hits
        if target_vp is self.workspace.current_viewport():
            self._apply_collision_results(target_vp, all_panels, live_hits)
            self._show_status(
                f"Анализ пересечений завершён (найдено: {len(live_hits)})",
                4000,
                icon_name="status_ok.svg",
                color_hex=current_theme().success,
            )

    def undo_action(self):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        desc = vp.undo()
        if desc:
            self._refresh_structure()
            sel = vp.get_selected_panel()
            self.properties_dock.show_object_properties(sel)
            if sel:
                self._update_coord_boxes(sel.x, sel.y, sel.z)

    def redo_action(self):
        vp = self.workspace.current_viewport()
        if not vp:
            return
        desc = vp.redo()
        if desc:
            self._refresh_structure()
            sel = vp.get_selected_panel()
            self.properties_dock.show_object_properties(sel)
            if sel:
                self._update_coord_boxes(sel.x, sel.y, sel.z)
