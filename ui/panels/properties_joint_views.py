"""Отображение свойств стыков, одиночного крепежа и выбор схем для PropertiesDock."""

from __future__ import annotations
from PyQt6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QWidget,
)
from PyQt6.QtCore import (
    QSize,
    Qt,
)
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
)
from domain.joint import (
    JointRecord,
    build_joint_property_update_state,
    build_joint_scheme_update_state,
    get_joint_fastener_items,
    get_single_fastener_info,
    resolve_joint_scheme,
)
from domain.joint_schemes import scheme_has_cam_fastener
from infra.logging_setup import get_logger
from ui.icon_utils import render_svg_icon
from ui.theme import current_theme

_log = get_logger("properties_ui")


def _fmt_joint_num(val: float) -> str:
    f = float(val)
    if abs(f - round(f)) < 1e-6:
        return str(int(round(f)))
    return f"{f:g}"


class PropertiesJointViewsMixin:
    """Миксин отображения стыков, одиночной фурнитуры и встроенных панелей в PropertiesDock."""

    @staticmethod
    def _find_joint_record(
        block,
        joint_uid: str,
        blocks: list | None = None,
    ) -> tuple[object | None, JointRecord | None]:
        target_uid = str(joint_uid or "").strip()
        if not target_uid:
            return None, None
        candidates = []
        if block is not None:
            candidates.append(block)
        for blk in blocks or []:
            if blk is not None and blk is not block:
                candidates.append(blk)
        for blk in candidates:
            for raw in getattr(blk, "joints", None) or []:
                cand = raw if isinstance(raw, JointRecord) else JointRecord.from_dict(raw)
                if str(getattr(cand, "uid", "")) == target_uid:
                    return blk, cand
        return None, None

    def _make_joint_picker_cell(
        self,
        text: str,
        *,
        on_pick,
        pick_tooltip: str,
        on_clear=None,
        clear_tooltip: str = "",
        clear_enabled: bool = True,
        is_header: bool = False,
    ) -> QWidget:
        """Ячейка таблицы свойств стыка с подписью, кнопкой «...» и (опционально) «×»."""
        c = current_theme()
        wrap = QWidget()
        if is_header:
            wrap.setStyleSheet(f"background-color: {c.bg_alt};")
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(4, 1, 2, 1)
        lay.setSpacing(2)

        lbl = QLabel(text)
        lbl.setTextFormat(Qt.TextFormat.PlainText)
        lbl.setToolTip(text)
        if is_header:
            font = QFont(lbl.font())
            font.setBold(True)
            lbl.setFont(font)
        lay.addWidget(lbl, 1)

        btn_pick = QToolButton()
        btn_pick.setText("...")
        btn_pick.setFixedSize(24, 22)
        btn_pick.setToolTip(pick_tooltip)
        btn_pick.setObjectName("joint_pick_btn")
        btn_pick.clicked.connect(on_pick)
        lay.addWidget(btn_pick)

        if on_clear is not None:
            btn_clear = QToolButton()
            btn_clear.setFixedSize(22, 22)
            btn_clear.setIconSize(QSize(12, 12))
            ico = render_svg_icon("action_clear.svg", c.text_dim, 12)
            if ico is not None:
                btn_clear.setIcon(ico)
            else:
                btn_clear.setText("×")
            btn_clear.setToolTip(clear_tooltip)
            btn_clear.setEnabled(bool(clear_enabled))
            btn_clear.setObjectName("joint_clear_btn")
            btn_clear.clicked.connect(on_clear)
            lay.addWidget(btn_clear)

        return wrap

    def show_joint_properties(
        self,
        block,
        joint_uid: str,
        blocks: list | None = None,
    ) -> bool:
        """Показывает компактные свойства стыка в стиле БАЗИС-Мебельщика (6 строк)."""
        owner_blk, rec = self._find_joint_record(block, joint_uid, blocks)
        if owner_blk is None or rec is None:
            self.show_object_properties(None)
            return False

        scene_blocks = list(blocks) if blocks is not None else [owner_blk]
        items = get_joint_fastener_items(rec, scene_blocks)
        count_n = len(items)
        scheme = resolve_joint_scheme(rec)
        params = rec.params if isinstance(rec.params, dict) else {}

        if scheme is not None:
            scheme_name = str(scheme.name or params.get("scheme_name") or "Схема стыка")
            main_label = scheme.main_fastener.display_label()
            has_aux = scheme.has_aux_fastener() and scheme.aux_fastener is not None
            aux_label = (
                scheme.aux_fastener.display_label()
                if has_aux and scheme.aux_fastener is not None
                else "(отсутствует)"
            )
            edge_offset_mm = float(scheme.edge_offset_mm)
            step_multiple_mm = float(scheme.step_multiple_mm)
            aux_offset_mm = float(scheme.aux_offset_mm)
        else:
            scheme_name = str(params.get("scheme_name") or rec.preset_id or "Стык")
            main_label = str(params.get("name") or rec.preset_id or "Конфирмат")
            has_aux = False
            aux_label = "(отсутствует)"
            raw_m = params.get("margin")
            edge_offset_mm = float(raw_m) if raw_m is not None else 50.0
            step_multiple_mm = 0.0
            aux_offset_mm = 32.0

        c = current_theme()

        self._updating = True
        self.current_obj = None
        self._room_target = None
        self._room_ws_ref = None
        self._single_fastener_target = None
        self._joint_fastener_target = None
        self._joint_target = (owner_blk, str(rec.uid))
        self._joint_blocks_ref = scene_blocks
        self._joint_record_ref = rec
        self._switch_to_table_page()
        self.setWindowTitle(f"Свойства — {scheme_name}")
        self.table.setRowCount(0)
        self.table.clearContents()
        has_cam = False
        if scheme is not None and scheme_has_cam_fastener(scheme):
            has_cam = True
        elif (
            (params.get("cam_diameter") and params.get("cam_depth") and params.get("cam_offset_x"))
            or isinstance(params.get("double_minifix_params"), dict)
        ):
            has_cam = True

        self.table.setRowCount(7 if has_cam else 6)

        # Строка 0: «N шт.» | [Название схемы] [ ... ] (без кнопки X)
        self._set_label_cell(0, f"{count_n} шт.", "joint_scheme")
        hdr_item = self.table.item(0, 0)
        if hdr_item is not None:
            hdr_font = QFont(hdr_item.font())
            hdr_font.setBold(True)
            hdr_item.setFont(hdr_font)
            hdr_item.setBackground(QBrush(QColor(c.bg_alt)))
        self.table.setCellWidget(
            0,
            1,
            self._make_joint_picker_cell(
                scheme_name,
                on_pick=self._on_pick_joint_scheme,
                pick_tooltip="Заменить схему стыка…",
                on_clear=None,
                is_header=True,
            ),
        )

        # Строка 1: Основная фурнитура | [Имя] [ ... ]
        self._set_label_cell(1, "Основная фурнитура", "joint_main_fastener")
        self.table.setCellWidget(
            1,
            1,
            self._make_joint_picker_cell(
                main_label,
                on_pick=self._on_pick_joint_main_fastener,
                pick_tooltip="Сменить основную фурнитуру только у этого стыка…",
                on_clear=None,
            ),
        )

        # Строка 2: Дополнительная фурнитура | [Имя / (отсутствует)] [ ... ] [ × ]
        self._set_label_cell(2, "Дополнительная фурнитура", "joint_aux_fastener")
        self.table.setCellWidget(
            2,
            1,
            self._make_joint_picker_cell(
                aux_label,
                on_pick=self._on_pick_joint_aux_fastener,
                pick_tooltip="Выбрать дополнительную фурнитуру только для этого стыка…",
                on_clear=self._on_clear_joint_aux_fastener,
                clear_tooltip="Убрать дополнительную фурнитуру у этого стыка",
                clear_enabled=has_aux,
            ),
        )

        # Строка 3: Минимальный отступ от краёв, мм
        self._set_label_cell(3, "Минимальный отступ от краёв, мм", "joint_edge_offset_mm")
        self._set_value_cell(3, _fmt_joint_num(edge_offset_mm), editable=True)

        # Строка 4: Кратность шага основной фурнитуры, мм
        self._set_label_cell(4, "Кратность шага основной фурнитуры, мм", "joint_step_multiple_mm")
        self._set_value_cell(4, _fmt_joint_num(step_multiple_mm), editable=True)

        # Строка 5: Смещение дополнительной фурнитуры, мм
        self._set_label_cell(
            5,
            "Смещение дополнительной фурнитуры, мм",
            "joint_aux_offset_mm" if has_aux else None,
        )
        self._set_value_cell(
            5,
            _fmt_joint_num(aux_offset_mm) if has_aux else "—",
            editable=has_aux,
        )

        if has_cam:
            self._set_label_cell(6, "Пласть чашки стяжки", "joint_cam_side")
            cam_combo = QComboBox()
            cam_combo.addItem("Базовая (−)", -1)
            cam_combo.addItem("Противоположная (+)", 1)
            cur_cam_side = 1 if int(params.get("cam_side", 0) or 0) > 0 else -1
            c_idx = cam_combo.findData(cur_cam_side)
            if c_idx >= 0:
                cam_combo.setCurrentIndex(c_idx)
            cam_combo.setToolTip("Развернуть чашку эксцентрика на противоположную пласть панели")
            cam_combo.currentIndexChanged.connect(self._on_joint_cam_side_changed)
            self.table.setCellWidget(6, 1, cam_combo)

        self._updating = False
        return True

    def _on_joint_cam_side_changed(self, _index: int, *, row: int = 6) -> None:
        target = self._joint_target or self._single_fastener_target
        if self._updating or target is None or self._joint_record_ref is None:
            return
        owner_blk, juid = target
        rec = self._joint_record_ref
        combo = self.table.cellWidget(row, 1)
        if not isinstance(combo, QComboBox):
            return
        new_side = 1 if int(combo.currentData() or -1) > 0 else -1
        old_state = rec.to_dict()
        new_state = rec.to_dict()
        p = dict(new_state.get("params") or {})
        old_side = 1 if int(p.get("cam_side", 0) or 0) > 0 else -1
        if new_side == old_side:
            return
        p["cam_side"] = new_side
        if isinstance(p.get("double_minifix_params"), dict):
            dm = dict(p["double_minifix_params"])
            dm["cam_side"] = new_side
            p["double_minifix_params"] = dm
        new_state["params"] = p
        self.joint_modified.emit(owner_blk, str(juid), old_state, new_state)

    def show_joints_panel(self, blocks: list, joint_uid: str = "") -> None:
        """Совместимость: открывает свойства указанного стыка в стиле БАЗИС (или сбрасывает панель)."""
        uid = str(joint_uid or "").strip()
        if uid:
            owner_blk, rec = self._find_joint_record(None, uid, blocks)
            if owner_blk is not None and rec is not None:
                self.show_joint_properties(owner_blk, uid, blocks)
                return
        self.show_object_properties(None)

    def show_joint_fastener_properties(
        self,
        block,
        joint_uid: str,
        fastener_index: int,
        blocks: list | None = None,
    ) -> bool:
        """Показывает read-only свойства дочернего крепежа внутри стыка (имя, артикул, мировые X/Y/Z)."""
        owner_blk, rec = self._find_joint_record(block, joint_uid, blocks)
        if owner_blk is None or rec is None:
            self.show_object_properties(None)
            return False

        scene_blocks = list(blocks) if blocks is not None else [owner_blk]
        items = get_joint_fastener_items(rec, scene_blocks)
        if not items:
            return self.show_joint_properties(owner_blk, joint_uid, scene_blocks)

        target_item = next(
            (it for it in items if int(it.get("index", 0)) == int(fastener_index)),
            items[0],
        )
        name = str(target_item.get("name") or "Крепёж")
        article = str(target_item.get("article") or "").strip()
        role_txt = "Дополнительная" if str(target_item.get("role") or "") == "aux" else "Основная"
        pt = target_item.get("point")

        self._updating = True
        self.current_obj = None
        self._room_target = None
        self._room_ws_ref = None
        self._single_fastener_target = None
        self._joint_target = None
        self._joint_record_ref = None
        self._joint_fastener_target = (owner_blk, str(rec.uid), int(target_item.get("index", fastener_index)))
        self._joint_blocks_ref = scene_blocks
        self._switch_to_table_page()
        self.setWindowTitle(f"Свойства — {name}")
        self.table.setRowCount(0)
        self.table.clearContents()

        props = [
            ("Имя", name, None),
            ("Роль в стыке", role_txt, None),
            ("Артикул", article or "—", None),
            ("Положение X, мм", f"{pt[0]:.1f}" if pt is not None else "—", None),
            ("Положение Y, мм", f"{pt[1]:.1f}" if pt is not None else "—", None),
            ("Положение Z, мм", f"{pt[2]:.1f}" if pt is not None else "—", None),
        ]
        self._fill_text_props(props)
        self._updating = False
        return True

    def _on_pick_joint_scheme(self) -> None:
        """Кнопка «...» в верхней строке: выбор другой схемы стыка из библиотеки."""
        if self._joint_target is None or self._joint_record_ref is None:
            return
        owner_blk, j_uid = self._joint_target
        rec = self._joint_record_ref
        cur_scheme = resolve_joint_scheme(rec)
        cur_sid = str(cur_scheme.id if cur_scheme is not None else (rec.params.get("scheme_id") or ""))

        from ui.joint_schemes_tab import JointSchemePickerDialog

        dlg = JointSchemePickerDialog(self, current_scheme_id=cur_sid)
        if not dlg.exec():
            return
        chosen = dlg.selected_scheme()
        if chosen is None:
            return
        old_state = rec.to_dict()
        new_state = build_joint_scheme_update_state(rec, chosen, reset_offsets=True)
        self.joint_modified.emit(owner_blk, j_uid, old_state, new_state)

    def _on_pick_joint_main_fastener(self) -> None:
        """Кнопка «...» у основной фурнитуры: локальная замена только у этого стыка."""
        if self._joint_target is None or self._joint_record_ref is None:
            return
        owner_blk, j_uid = self._joint_target
        rec = self._joint_record_ref
        cur_scheme = resolve_joint_scheme(rec)

        from ui.joint_schemes_tab import FastenerPickerDialog

        dlg = FastenerPickerDialog(
            self,
            title="Выбор основной фурнитуры стыка",
            current_ref=cur_scheme.main_fastener if cur_scheme is not None else None,
        )
        if not dlg.exec():
            return
        picked = dlg.selected_fastener_ref()
        if picked is None:
            return
        old_state = rec.to_dict()
        new_state = build_joint_property_update_state(rec, main_fastener=picked)
        self.joint_modified.emit(owner_blk, j_uid, old_state, new_state)

    def _on_pick_joint_aux_fastener(self) -> None:
        """Кнопка «...» у дополнительной фурнитуры: локальная замена только у этого стыка."""
        if self._joint_target is None or self._joint_record_ref is None:
            return
        owner_blk, j_uid = self._joint_target
        rec = self._joint_record_ref
        cur_scheme = resolve_joint_scheme(rec)

        from ui.joint_schemes_tab import FastenerPickerDialog

        dlg = FastenerPickerDialog(
            self,
            title="Выбор дополнительной фурнитуры стыка",
            current_ref=cur_scheme.aux_fastener if cur_scheme is not None else None,
        )
        if not dlg.exec():
            return
        picked = dlg.selected_fastener_ref()
        if picked is None:
            return
        old_state = rec.to_dict()
        new_state = build_joint_property_update_state(rec, aux_fastener=picked)
        self.joint_modified.emit(owner_blk, j_uid, old_state, new_state)

    def _on_clear_joint_aux_fastener(self) -> None:
        """Кнопка «×» у дополнительной фурнитуры: убрать доп. фурнитуру только у этого стыка."""
        if self._joint_target is None or self._joint_record_ref is None:
            return
        owner_blk, j_uid = self._joint_target
        rec = self._joint_record_ref
        old_state = rec.to_dict()
        new_state = build_joint_property_update_state(rec, aux_fastener=None)
        self.joint_modified.emit(owner_blk, j_uid, old_state, new_state)

    def show_assoc_panel(self, blocks: list, assoc_uid: str = "") -> None:
        """Переключает док-панель «Свойства» в режим редактирования ассоциаций."""
        self.current_obj = None
        self._single_fastener_target = None
        self._joint_target = None
        self._joint_fastener_target = None
        self._joint_record_ref = None
        self.assoc_panel.load_assocs(blocks)
        if assoc_uid:
            self.assoc_panel.select_assoc_by_uid(assoc_uid)
        self._stack.setCurrentWidget(self.assoc_panel)
        self.setWindowTitle(f"Свойства — {self.assoc_panel.panel_title()}")

    def show_single_fastener_properties(
        self,
        block,
        joint_uid: str,
        blocks: list | None = None,
    ) -> bool:
        """Показывает свойства одиночного крепежа (только чтение: имя, артикул, мировые X/Y/Z)."""
        owner_blk, rec = self._find_joint_record(block, joint_uid, blocks)
        if owner_blk is None or rec is None:
            self.show_object_properties(None)
            return False

        scene_blocks = list(blocks) if blocks is not None else [owner_blk]
        info = get_single_fastener_info(rec, scene_blocks)
        pt = info.get("point")

        self._updating = True
        self.current_obj = None
        self._room_target = None
        self._room_ws_ref = None
        self._joint_target = None
        self._joint_fastener_target = None
        self._joint_record_ref = None
        self._single_fastener_target = (owner_blk, str(rec.uid))
        self._joint_record_ref = rec
        self._switch_to_table_page()
        self.setWindowTitle(f"Свойства — {info['name']}")
        self.table.setRowCount(0)
        self.table.clearContents()

        props = [
            ("Имя", str(info["name"] or "Крепёж"), None),
            ("Артикул", str(info["article"] or "—"), None),
            ("Положение X, мм", f"{pt[0]:.1f}" if pt is not None else "—", None),
            ("Положение Y, мм", f"{pt[1]:.1f}" if pt is not None else "—", None),
            ("Положение Z, мм", f"{pt[2]:.1f}" if pt is not None else "—", None),
        ]
        self._fill_text_props(props)
        params = rec.params if isinstance(rec.params, dict) else {}
        has_cam = bool(
            (params.get("cam_diameter") and params.get("cam_depth") and params.get("cam_offset_x"))
            or isinstance(params.get("double_minifix_params"), dict)
        )
        if has_cam:
            cam_row = self.table.rowCount()
            self.table.insertRow(cam_row)
            self._set_label_cell(cam_row, "Пласть чашки стяжки", "joint_cam_side")
            cam_combo = QComboBox()
            cam_combo.addItem("Базовая (−)", -1)
            cam_combo.addItem("Противоположная (+)", 1)
            cur_cam_side = 1 if int(params.get("cam_side", 0) or 0) > 0 else -1
            c_idx = cam_combo.findData(cur_cam_side)
            if c_idx >= 0:
                cam_combo.setCurrentIndex(c_idx)
            cam_combo.setToolTip("Развернуть чашку эксцентрика на противоположную пласть панели")
            cam_combo.currentIndexChanged.connect(
                lambda idx, r=cam_row: self._on_joint_cam_side_changed(idx, row=r)
            )
            self.table.setCellWidget(cam_row, 1, cam_combo)
        self._updating = False
        return True
