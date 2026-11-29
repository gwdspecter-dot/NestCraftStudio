"""Панель свойств выделенного объекта (панель / корпус)."""

from __future__ import annotations

from PyQt6.QtWidgets import (
    QDockWidget,
    QHBoxLayout,
    QLabel,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QComboBox,
    QPushButton,
    QToolButton,
    QWidget,
)
from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont

from core.joint import (
    JointRecord,
    build_joint_property_update_state,
    build_joint_scheme_update_state,
    get_joint_fastener_items,
    get_single_fastener_info,
    resolve_joint_scheme,
)
from core.logging_setup import get_logger
from models.panel import Block, Panel, ParametricCabinet
from ui.icon_utils import render_svg_icon
from ui.panels.assoc_panel import AssocPanelWidget
from ui.theme import current_theme

_log = get_logger("properties_ui")


def _fmt_joint_num(val: float) -> str:
    f = float(val)
    if abs(f - round(f)) < 1e-6:
        return str(int(round(f)))
    return f"{f:g}"


class PropertiesDock(QDockWidget):
    property_changed = pyqtSignal()
    # obj, attr_name, old_val, new_val
    property_applied = pyqtSignal(object, str, object, object)
    # Сообщение об отклонённом вводе (для statusBar)
    validation_failed = pyqtSignal(str)
    # Редактирование свойства объекта помещения: (kind, uid, attr_name, new_val)
    room_property_applied = pyqtSignal(str, str, str, object)
    # Запрос открытия размещённого изделия на редактирование: product_uid
    room_edit_product_requested = pyqtSignal(str)
    # Изменение параметров или схемы стыка: (block, joint_uid, old_state, new_state)
    joint_modified = pyqtSignal(object, str, dict, dict)

    def __init__(self, parent=None):
        super().__init__("Свойства", parent)
        self.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
        )

        self.current_obj = None
        self._room_target: tuple[str, str] | None = None
        self._room_ws_ref = None
        self._single_fastener_target: tuple[object, str] | None = None
        self._joint_target: tuple[object, str] | None = None
        self._joint_fastener_target: tuple[object, str, int] | None = None
        self._joint_blocks_ref: list = []
        self._joint_record_ref: JointRecord | None = None
        self._updating = False

        self._stack = QStackedWidget(self)

        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Параметр", "Значение"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self._on_item_changed)

        self.assoc_panel = AssocPanelWidget(self)
        self.assoc_panel.title_changed.connect(self._on_embedded_title_changed)

        self._stack.addWidget(self.table)
        self._stack.addWidget(self.assoc_panel)

        self.setWidget(self._stack)
        self.show_object_properties(None)

    def active_mode(self) -> str:
        """Текущий режим панели свойств: ``properties`` | ``single_fastener`` | ``joint_fastener`` | ``joints`` | ``assoc``."""
        cur = self._stack.currentWidget()
        if cur is self.assoc_panel:
            return "assoc"
        if self._single_fastener_target is not None:
            return "single_fastener"
        if self._joint_fastener_target is not None:
            return "joint_fastener"
        if self._joint_target is not None:
            return "joints"
        return "properties"

    def current_joint_ref(self) -> tuple[object | None, str]:
        """Возвращает ``(block, joint_uid)`` текущего открытого стыка или ``(None, '')``."""
        if self._joint_target is not None:
            return self._joint_target
        return None, ""

    def refresh_theme(self) -> None:
        if hasattr(self.assoc_panel, "refresh_theme"):
            self.assoc_panel.refresh_theme()
        if self._joint_target is not None:
            blk, juid = self._joint_target
            self.show_joint_properties(blk, juid, self._joint_blocks_ref)

    def _on_embedded_title_changed(self, title: str) -> None:
        cur = self._stack.currentWidget()
        if cur is self.assoc_panel and title.startswith("Ассоциации"):
            self.setWindowTitle(f"Свойства — {title}")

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
        self._stack.setCurrentWidget(self.table)
        self.setWindowTitle(f"Свойства — {scheme_name}")
        self.table.setRowCount(0)
        self.table.clearContents()
        self.table.setRowCount(6)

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

        self._updating = False
        return True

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
        self._stack.setCurrentWidget(self.table)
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
        self._stack.setCurrentWidget(self.table)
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
        self._updating = False
        return True

    # ── public API ────────────────────────────────────────────

    def show_object_properties(self, obj):
        self._updating = True
        self._room_target = None
        self._room_ws_ref = None
        self._single_fastener_target = None
        self._joint_target = None
        self._joint_fastener_target = None
        self._joint_record_ref = None
        self._stack.setCurrentWidget(self.table)
        self.setWindowTitle("Свойства")
        self.current_obj = obj
        self.table.setRowCount(0)
        # Убираем старые виджеты-редакторы (combo и т.п.)
        self.table.clearContents()

        if isinstance(obj, ParametricCabinet):
            props = [
                ("Наименование модуля", obj.name, "name"),
                ("Ширина корпуса (X), мм", str(int(obj.width)), "width"),
                ("Высота корпуса (Y), мм", str(int(obj.height)), "height"),
                ("Глубина корпуса (Z), мм", str(int(obj.depth)), "depth"),
                ("Толщина ЛДСП, мм", str(int(obj.thickness)), "thickness"),
                ("Количество полок, шт", str(obj.shelves_count), "shelves_count"),
                ("Фасад (1 - да, 0 - нет)", "1" if obj.has_facade else "0", "has_facade"),
                ("Позиция X, мм", str(int(obj.x)), "x"),
                ("Позиция Y, мм", str(int(obj.y)), "y"),
                ("Позиция Z, мм", str(int(obj.z)), "z"),
            ]
            self.table.setRowCount(len(props) + 1)
            for row, (label, val, attr) in enumerate(props):
                self._set_label_cell(row, label, attr)
                self._set_value_cell(row, val, editable=(attr is not None))
            asm_row = len(props)
            self._set_label_cell(asm_row, "Сборочная единица", "is_assembly")
            self.table.setCellWidget(asm_row, 1, self._make_bool_combo(obj, "is_assembly"))

        elif isinstance(obj, Block) and not getattr(obj, "is_root", False):
            is_asm = bool(getattr(obj, "is_assembly", True))
            self.table.setRowCount(5)
            self._set_label_cell(0, "Наименование блока", "name")
            self._set_value_cell(0, obj.name, editable=True)

            self._set_label_cell(1, "Сборочная единица", "is_assembly")
            self.table.setCellWidget(1, 1, self._make_bool_combo(obj, "is_assembly"))

            self._set_label_cell(2, "Позиция", "pos_num" if is_asm else None)
            self._set_value_cell(
                2,
                obj.pos_num if is_asm else "— (не сборочная)",
                editable=is_asm,
            )

            self._set_label_cell(3, "Обозначение", "code")
            self._set_value_cell(3, obj.code, editable=True)

            self._set_label_cell(4, "Элементов в блоке", None)
            self._set_value_cell(4, str(len(getattr(obj, "panels", []) or [])), editable=False)

        elif isinstance(obj, Panel):
            saw_x, saw_y, saw_z = (
                obj.get_saw_dimensions()
                if hasattr(obj, "get_saw_dimensions")
                else (obj.width, obj.height, obj.depth)
            )
            saw_str = f"{saw_x:.1f} × {saw_y:.1f} × {saw_z:.1f} мм"

            t_mm = float(obj.material_thickness_mm()) if hasattr(obj, "material_thickness_mm") else min(obj.width, obj.height, obj.depth)
            tax = int(getattr(obj, "thickness_axis", 0)) % 3
            axis_names = ("X", "Y", "Z")
            props = [
                ("Наименование", obj.name, "name"),
                # row 1: Материал (combo)
                ("Ширина (по X), мм", str(obj.width), "width" if tax != 0 else None),
                ("Высота (по Y), мм", str(obj.height), "height" if tax != 1 else None),
                ("Глубина (по Z), мм", str(obj.depth), "depth" if tax != 2 else None),
                (f"Толщина плиты (ось {axis_names[tax]}), мм", f"{t_mm:g} — из материала", None),
                ("Пильный размер (раскрой)", saw_str, None),
                ("Координата X, мм", str(obj.x), "x"),
                ("Координата Y, мм", str(obj.y), "y"),
                ("Координата Z, мм", str(obj.z), "z"),
                ("Поворот Rx, град", str(getattr(obj, "rx", 0.0)), "rx"),
                ("Поворот Ry, град", str(getattr(obj, "ry", 0.0)), "ry"),
                ("Поворот Rz, град", str(getattr(obj, "rz", 0.0)), "rz"),
                # Далее 4 строки кромки (combos)
            ]

            edge_sides = [
                ("Кромка Верх (L1)", "top"),
                ("Кромка Низ (L2)", "bottom"),
                ("Кромка Лево (W1)", "left"),
                ("Кромка Право (W2)", "right"),
            ]

            total_rows = 1 + 1 + (len(props) - 1) + len(edge_sides)
            self.table.setRowCount(total_rows)

            # 0. Наименование
            self._set_label_cell(0, "Наименование", "name")
            self._set_value_cell(0, obj.name, editable=True)

            # 1. Материал (combo)
            self._set_label_cell(1, "Материал", "material")
            combo = self._make_material_combo(obj)
            self.table.setCellWidget(1, 1, combo)

            # 2..N. Числовые свойства
            curr_row = 2
            for label, val, attr in props[1:]:
                self._set_label_cell(curr_row, label, attr)
                self._set_value_cell(curr_row, val, editable=(attr is not None))
                curr_row += 1

            # N+1..N+4. Кромкооблицовка (combos)
            for edge_label, side in edge_sides:
                self._set_label_cell(curr_row, edge_label, f"edge_{side}")
                e_combo = self._make_edge_combo(obj, side)
                self.table.setCellWidget(curr_row, 1, e_combo)
                curr_row += 1

        else:
            props = [
                ("Наименование", "Новый проект", None),
                ("Заказ", "Новый проект", None),
                ("Основной материал", "МИСТ VL 16 мм", None),
            ]
            self._fill_text_props(props)

        self._updating = False

    def show_room_object_properties(self, room_workspace, kind: str = "", uid: str = "") -> None:
        """Показывает свойства помещения, стены, проёма, препятствия или размещённого изделия."""
        self._updating = True
        self.current_obj = None
        self._single_fastener_target = None
        self._joint_target = None
        self._joint_fastener_target = None
        self._joint_record_ref = None
        self._room_ws_ref = room_workspace
        self._room_target = (kind, uid) if (kind and uid) else None
        self._stack.setCurrentWidget(self.table)
        self.table.setRowCount(0)
        self.table.clearContents()

        if room_workspace is None:
            self.setWindowTitle("Свойства")
            self._updating = False
            return

        rf = room_workspace.room_frame
        if kind == "wall" and uid:
            wall = rf.get_wall(uid)
            if wall is not None:
                info = rf.wall_geometry(wall)
                ang = info.interior_angle_start_deg
                self.setWindowTitle(f"Свойства — {wall.name}")
                props = [
                    ("Наименование стены", wall.name, "name"),
                    ("Длина стены, мм", f"{info.length_mm:.1f}", "length_mm"),
                    ("Угол в начале стены, °", f"{ang:.1f}", "start_angle_deg"),
                    ("Толщина, мм", f"{wall.thickness_mm:.1f}", "thickness_mm"),
                    ("Высота, мм", f"{wall.height_mm:.1f}", "height_mm"),
                    ("Точек замера неровности", str(len(wall.deviation_stations)), None),
                    ("Проёмов на стене", str(len(wall.openings)), None),
                ]
                self.table.setRowCount(len(props) + 1)
                for r, (lbl, val, attr) in enumerate(props):
                    self._set_label_cell(r, lbl, attr)
                    self._set_value_cell(r, val, editable=(attr is not None))
                v_row = len(props)
                self._set_label_cell(v_row, "Видимость стены", "visible")
                self.table.setCellWidget(
                    v_row, 1, self._make_room_bool_combo("wall", wall.uid, "visible", wall.visible)
                )
                self._updating = False
                return

        if kind == "opening" and uid:
            pair = rf.get_opening(uid)
            found_op = pair[1] if pair is not None else None
            if found_op is not None:
                self.setWindowTitle(f"Свойства — {found_op.name}")
                props = [
                    ("Наименование", found_op.name, "name"),
                    ("Отступ вдоль стены, мм", f"{found_op.offset_s_mm:.1f}", "offset_s_mm"),
                    ("Ширина проёма, мм", f"{found_op.width_mm:.1f}", "width_mm"),
                    ("Высота проёма, мм", f"{found_op.height_mm:.1f}", "height_mm"),
                    ("Высота подоконника, мм", f"{found_op.sill_height_mm:.1f}", "sill_height_mm"),
                    ("Угол открывания, °", f"{found_op.swing_angle_deg:.1f}", "swing_angle_deg"),
                ]
                self._fill_text_props(props)
                self._updating = False
                return

        if kind == "obstacle" and uid:
            obs = rf.get_obstacle(uid)
            if obs is not None:
                self.setWindowTitle(f"Свойства — {obs.name}")
                props = [
                    ("Наименование", obs.name, "name"),
                    ("Координата X, мм", f"{obs.x:.1f}", "x"),
                    ("Координата Y, мм", f"{obs.y:.1f}", "y"),
                    ("Координата Z, мм", f"{obs.z:.1f}", "z"),
                    ("Ширина (X), мм", f"{obs.width:.1f}", "width"),
                    ("Высота (Y), мм", f"{obs.height:.1f}", "height"),
                    ("Глубина (Z), мм", f"{obs.depth:.1f}", "depth"),
                    ("Поворот вокруг Y, °", f"{obs.rotation_y_deg:.1f}", "rotation_y_deg"),
                    ("Зона обслуживания, мм", f"{obs.clearance_mm:.1f}", "clearance_mm"),
                ]
                self._fill_text_props(props)
                self._updating = False
                return

        if kind == "product" and uid:
            prod = room_workspace.get_product(uid)
            if prod is not None:
                bf = prod.bounding_frame
                p_count = prod.panel_count()
                self.setWindowTitle(f"Свойства — {prod.name}")
                props = [
                    ("Наименование изделия", prod.name, "name"),
                    ("Номер заказа", prod.order_number, "order_number"),
                    ("Позиция X, мм", f"{prod.x:.1f}", "x"),
                    ("Позиция Y, мм", f"{prod.y:.1f}", "y"),
                    ("Позиция Z, мм", f"{prod.z:.1f}", "z"),
                    ("Поворот вокруг Y, °", f"{prod.rotation_y_deg:.1f}", "rotation_y_deg"),
                    ("Монтажный отступ от стены, мм", f"{prod.wall_offset_mm:.1f}", "wall_offset_mm"),
                    ("Габаритная рамка, мм", f"{bf.width:.0f} × {bf.height:.0f} × {bf.depth:.0f}", None),
                    ("Панелей в изделии", str(p_count), None),
                ]
                self.table.setRowCount(len(props) + 1)
                for r, (lbl, val, attr) in enumerate(props):
                    self._set_label_cell(r, lbl, attr)
                    self._set_value_cell(r, val, editable=(attr is not None))
                btn_row = len(props)
                self._set_label_cell(btn_row, "Редактор изделия", None)
                edit_btn = QPushButton("Редактировать изделие")
                edit_btn.clicked.connect(
                    lambda _checked=False, p_uid=prod.uid: self.room_edit_product_requested.emit(p_uid)
                )
                self.table.setCellWidget(btn_row, 1, edit_btn)
                self._updating = False
                return

        # Общая сводка помещения
        self.setWindowTitle("Свойства — Помещение")
        openings_cnt = sum(len(w.openings) for w in rf.walls)
        props = [
            ("Стен в контуре", str(len(rf.walls)), None),
            ("Площадь пола, м²", f"{rf.floor_area_m2():.2f}", None),
            ("Высота потолка, мм", f"{rf.ceiling_height_mm:.0f}", None),
            ("Проёмов", str(openings_cnt), None),
            ("Препятствий", str(len(rf.obstacles)), None),
            ("Размещённых изделий", str(len(room_workspace.products)), None),
        ]
        self._fill_text_props(props)
        self._updating = False

    def _make_room_bool_combo(
        self, kind: str, uid: str, attr_name: str, current: bool
    ) -> QComboBox:
        combo = QComboBox()
        combo.addItem("Да", True)
        combo.addItem("Нет", False)
        combo.setCurrentIndex(0 if current else 1)
        combo.currentIndexChanged.connect(
            lambda _idx, k=kind, u=uid, a=attr_name, c=combo: self._on_room_bool_combo_changed(
                k, u, a, c
            )
        )
        return combo

    def _on_room_bool_combo_changed(
        self, kind: str, uid: str, attr_name: str, combo: QComboBox
    ) -> None:
        if self._updating:
            return
        self.room_property_applied.emit(kind, uid, attr_name, bool(combo.currentData()))

    # ── helpers ───────────────────────────────────────────────

    def _fill_text_props(self, props: list) -> None:
        self.table.setRowCount(len(props))
        for row, (label, val, attr) in enumerate(props):
            self._set_label_cell(row, label, attr)
            self._set_value_cell(row, val, editable=(attr is not None))

    def _set_label_cell(self, row: int, label: str, attr) -> None:
        lbl_item = QTableWidgetItem(label)
        lbl_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        lbl_item.setData(Qt.ItemDataRole.UserRole, attr)
        self.table.setItem(row, 0, lbl_item)

    def _set_value_cell(self, row: int, val: str, *, editable: bool) -> None:
        val_item = QTableWidgetItem(str(val) if val is not None else "")
        if not editable:
            val_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        self.table.setItem(row, 1, val_item)

    def _make_bool_combo(self, obj, attr_name: str) -> QComboBox:
        combo = QComboBox()
        combo.addItem("Да", True)
        combo.addItem("Нет", False)
        cur = bool(getattr(obj, attr_name, True))
        combo.setCurrentIndex(0 if cur else 1)
        combo.currentIndexChanged.connect(
            lambda _idx, a=attr_name, c=combo: self._on_bool_combo_changed(a, c)
        )
        return combo

    def _on_bool_combo_changed(self, attr_name: str, combo: QComboBox) -> None:
        if self._updating or self.current_obj is None:
            return
        new_val = bool(combo.currentData())
        old_val = bool(getattr(self.current_obj, attr_name, True))
        if new_val == old_val:
            return
        self.property_applied.emit(self.current_obj, attr_name, old_val, new_val)
        self.property_changed.emit()

    def _make_material_combo(self, panel: Panel) -> QComboBox:
        """QComboBox со списком материалов из каталога."""
        combo = QComboBox()
        combo.setEditable(False)
        combo.setMaxVisibleItems(16)
        combo.setStyleSheet("QComboBox { padding: 2px 6px; }")

        current_id = getattr(panel, "material_id", "") or ""
        materials = []
        try:
            from core.catalog import CatalogService
            materials = CatalogService.instance().list_materials(active_only=True)
        except Exception:
            _log.exception("Не удалось загрузить список материалов из каталога для комбобокса")
            materials = []

        # Группируем визуально: сначала по типу, потом по толщине/имени
        # (QComboBox не умеет настоящие группы без QStandardItemModel — просто сортируем)
        materials = sorted(
            materials,
            key=lambda m: (m.material_type, m.thickness_mm, m.name),
        )

        selected_idx = 0
        for i, m in enumerate(materials):
            # «ЛДСП · МИСТ VL 16 мм»
            type_label = {
                "ldsp": "ЛДСП",
                "mdf": "МДФ",
                "hdf": "ХДФ",
                "plywood": "Фанера",
                "solid": "Массив",
            }.get(m.material_type, m.material_type.upper())
            label = f"{type_label} · {m.display_name}"
            combo.addItem(label, m.id)  # userData = material_id
            if m.id == current_id:
                selected_idx = i

        if materials:
            combo.setCurrentIndex(selected_idx)
        else:
            # Каталог пуст / недоступен — показываем текущее имя
            combo.addItem(panel.material or "—", current_id or "")
            combo.setCurrentIndex(0)

        combo.currentIndexChanged.connect(self._on_material_combo_changed)
        return combo

    def _on_material_combo_changed(self, index: int) -> None:
        if self._updating or not isinstance(self.current_obj, Panel):
            return
        combo = self.sender()
        if not isinstance(combo, QComboBox) or index < 0:
            return

        new_id = combo.currentData()
        if not new_id:
            return

        old_id = getattr(self.current_obj, "material_id", None)
        if new_id == old_id:
            return

        # Передаём material_id как new_val — EditPropertyCommand умеет резолвить и id, и имя
        old_display = self.current_obj.material
        self.property_applied.emit(self.current_obj, "material", old_display, new_id)
        self.property_changed.emit()

    def _make_edge_combo(self, panel: Panel, side: str) -> QComboBox:
        combo = QComboBox()
        combo.addItem("— (Без кромки)", "")

        edges = []
        try:
            from core.catalog import CatalogService
            edges = CatalogService.instance().list_edge_bands()
        except Exception:
            _log.exception("Не удалось загрузить список кромок из каталога для комбобокса")
            edges = []

        current_edge_id = getattr(panel, "edges", {}).get(side, "")
        selected_idx = 0

        for i, eb in enumerate(edges):
            label = f"{eb.display_name} ({eb.thickness_mm:g} мм)"
            combo.addItem(label, eb.id)
            if eb.id == current_edge_id:
                selected_idx = i + 1

        if current_edge_id and selected_idx == 0:
            from ui.icon_utils import render_svg_icon
            from ui.theme import current_theme

            warn_ico = render_svg_icon("status_warning.svg", current_theme().warning, 14)
            if warn_ico is not None:
                combo.addItem(warn_ico, f"Не найдена в каталоге ({current_edge_id})", current_edge_id)
            else:
                combo.addItem(f"Не найдена в каталоге ({current_edge_id})", current_edge_id)
            selected_idx = combo.count() - 1

        combo.setCurrentIndex(selected_idx)
        combo.currentIndexChanged.connect(lambda idx, s=side, c=combo: self._on_edge_combo_changed(s, c))
        return combo

    def _on_edge_combo_changed(self, side: str, combo: QComboBox) -> None:
        if self._updating or not isinstance(self.current_obj, Panel):
            return
        new_edge_id = combo.currentData() or ""
        old_edge_id = getattr(self.current_obj, "edges", {}).get(side, "")
        if new_edge_id == old_edge_id:
            return

        self.current_obj.set_edge(side, new_edge_id)
        self.property_applied.emit(self.current_obj, f"edge_{side}", old_edge_id, new_edge_id)
        self.property_changed.emit()
        self.show_object_properties(self.current_obj)

    # ── text cell editing ─────────────────────────────────────

    # Габариты / толщина: конечные положительные мм
    _SIZE_ATTRS = frozenset({"width", "height", "depth", "thickness"})
    _SIZE_MIN = 1.0
    _SIZE_MAX = 10000.0
    # Координаты: конечные, разумный диапазон цеха
    _COORD_ATTRS = frozenset({"x", "y", "z"})
    _COORD_MIN = -50000.0
    _COORD_MAX = 50000.0
    # Углы поворота, градусы
    _ANGLE_ATTRS = frozenset({"rx", "ry", "rz"})
    _ANGLE_MIN = -360.0
    _ANGLE_MAX = 360.0

    @staticmethod
    def _parse_finite_float(
        text: str,
        *,
        current_value: float | None = None,
        obj: object = None,
    ) -> float:
        """Вычисляет число или арифметическую формулу (`600 - 32`, `720 / 3`, `w - 32`, `+= 16`) без nan/inf."""
        from core.formula import context_vars_from_object, eval_math_expression

        env = context_vars_from_object(obj, current_value=current_value)
        return eval_math_expression(text, current_value=current_value, variables=env)

    def _validate_numeric_attr(self, attr_name: str, raw: str):
        """Возвращает (ok, value_or_None). ok=False → откатить ячейку."""
        cur_raw = getattr(self.current_obj, attr_name, None) if self.current_obj is not None else None
        cur_float = float(cur_raw) if isinstance(cur_raw, (int, float)) and not isinstance(cur_raw, bool) else None
        try:
            if attr_name in self._SIZE_ATTRS:
                v = self._parse_finite_float(raw, current_value=cur_float, obj=self.current_obj)
                if v < self._SIZE_MIN or v > self._SIZE_MAX:
                    return False, None
                return True, v
            if attr_name in self._COORD_ATTRS:
                v = self._parse_finite_float(raw, current_value=cur_float, obj=self.current_obj)
                if v < self._COORD_MIN or v > self._COORD_MAX:
                    return False, None
                return True, v
            if attr_name in self._ANGLE_ATTRS:
                v = self._parse_finite_float(raw, current_value=cur_float, obj=self.current_obj)
                if v < self._ANGLE_MIN or v > self._ANGLE_MAX:
                    return False, None
                return True, v
            if attr_name == "shelves_count":
                v = self._parse_finite_float(raw, current_value=cur_float, obj=self.current_obj)
                n = int(round(v))
                if n < 0 or n > 50:
                    return False, None
                return True, n
            if attr_name == "has_facade":
                return True, raw.strip().lower() in ("1", "да", "true", "+", "yes", "y")
        except (ValueError, TypeError, OverflowError):
            return False, None
        return True, raw  # строки (name и т.п.)

    def _revert_item(self, item: QTableWidgetItem, attr_name: str) -> None:
        self._updating = True
        try:
            cur = getattr(self.current_obj, attr_name, "")
            if attr_name == "has_facade":
                item.setText("1" if cur else "0")
            elif isinstance(cur, float):
                item.setText(f"{cur:g}")
            else:
                item.setText(str(cur))
        except Exception:
            _log.exception("Не удалось откатить значение ячейки %s в таблице свойств", attr_name)
        self._updating = False

    def _on_item_changed(self, item: QTableWidgetItem):
        if self._updating or item.column() != 1:
            return

        if self._joint_target is not None and self._joint_record_ref is not None:
            lbl_item = self.table.item(item.row(), 0)
            attr_name = lbl_item.data(Qt.ItemDataRole.UserRole) if lbl_item is not None else None
            if attr_name not in ("joint_edge_offset_mm", "joint_step_multiple_mm", "joint_aux_offset_mm"):
                return
            owner_blk, j_uid = self._joint_target
            rec = self._joint_record_ref
            raw_text = item.text().strip()
            try:
                val = self._parse_finite_float(raw_text.replace(",", "."))
            except (ValueError, TypeError, OverflowError):
                self.validation_failed.emit(f"Недопустимое числовое значение «{raw_text}»")
                self.show_joint_properties(owner_blk, j_uid, self._joint_blocks_ref)
                return

            if attr_name == "joint_aux_offset_mm":
                if val < 1.0 or val > 500.0:
                    self.validation_failed.emit("Смещение дополнительной фурнитуры должно быть от 1 до 500 мм")
                    self.show_joint_properties(owner_blk, j_uid, self._joint_blocks_ref)
                    return
                new_state = build_joint_property_update_state(rec, aux_offset_mm=float(val))
            elif attr_name == "joint_step_multiple_mm":
                if val < 0.0 or val > 2000.0:
                    self.validation_failed.emit("Кратность шага основной фурнитуры должна быть от 0 до 2000 мм")
                    self.show_joint_properties(owner_blk, j_uid, self._joint_blocks_ref)
                    return
                new_state = build_joint_property_update_state(rec, step_multiple_mm=float(val))
            else:
                if val < 0.0 or val > 2000.0:
                    self.validation_failed.emit("Минимальный отступ от краёв должен быть от 0 до 2000 мм")
                    self.show_joint_properties(owner_blk, j_uid, self._joint_blocks_ref)
                    return
                new_state = build_joint_property_update_state(rec, edge_offset_mm=float(val))

            old_state = rec.to_dict()
            self.joint_modified.emit(owner_blk, j_uid, old_state, new_state)
            return

        if self._room_target is not None:
            attr_name = self.table.item(item.row(), 0).data(Qt.ItemDataRole.UserRole)
            if not attr_name:
                return
            kind, uid = self._room_target
            raw_text = item.text().strip()
            str_attrs = {"name", "order_number"}
            if attr_name in str_attrs:
                self.room_property_applied.emit(kind, uid, str(attr_name), raw_text)
                return
            try:
                val = self._parse_finite_float(raw_text.replace(",", "."))
            except (ValueError, TypeError, OverflowError):
                self.validation_failed.emit(f"Недопустимое числовое значение «{raw_text}»")
                if self._room_ws_ref is not None:
                    self.show_room_object_properties(self._room_ws_ref, kind, uid)
                return
            self.room_property_applied.emit(kind, uid, str(attr_name), float(val))
            return

        if self.current_obj is None:
            return

        attr_name = self.table.item(item.row(), 0).data(Qt.ItemDataRole.UserRole)
        if not attr_name or attr_name == "material" or str(attr_name).startswith("edge_"):
            return

        old_val = getattr(self.current_obj, attr_name, None)
        raw_input = item.text().strip()
        new_val_str = raw_input.replace(",", ".")
        if not new_val_str and attr_name in (
            self._SIZE_ATTRS | self._COORD_ATTRS | self._ANGLE_ATTRS | {"shelves_count"}
        ):
            self._revert_item(item, attr_name)
            return

        ok, new_val = self._validate_numeric_attr(attr_name, new_val_str)
        if not ok:
            self._revert_item(item, attr_name)
            self.validation_failed.emit(f"Недопустимое значение или формула «{raw_input}» для «{attr_name}»")
            return

        is_num_attr = attr_name in (
            self._SIZE_ATTRS | self._COORD_ATTRS | self._ANGLE_ATTRS | {"shelves_count"}
        )
        if not is_num_attr and attr_name != "has_facade":
            new_val = item.text()  # имя и прочий текст — как ввели

        # Персистентный driver: формула с переменными; «+=» — разово, голое число снимает driver
        self._pending_driver_expr = None
        if is_num_attr:
            from core.drivers import should_persist_formula
            from core.formula import is_formula_text

            if should_persist_formula(raw_input):
                self._pending_driver_expr = raw_input
            elif attr_name in ("width", "height", "depth", "x", "y", "z"):
                # явное число / разовое += → снять driver
                self._pending_driver_expr = ""

            if is_formula_text(raw_input):
                self._updating = True
                try:
                    item.setText(f"{new_val:g}" if isinstance(new_val, float) else str(new_val))
                finally:
                    self._updating = False
                prefix = "Драйвер" if self._pending_driver_expr else "Формула"
                self.validation_failed.emit(f"{prefix} [{attr_name}]: {raw_input} = {new_val:g}")

        if old_val == new_val and self._pending_driver_expr is None:
            return

        # Корпус: геометрические/технологические минимумы (план §1.3)
        if isinstance(self.current_obj, ParametricCabinet) and attr_name in (
            "width", "height", "depth", "thickness", "shelves_count"
        ):
            from core.validation import validate_cabinet_params, cabinet_params_from_obj
            params = cabinet_params_from_obj(self.current_obj, {attr_name: new_val})
            errs = validate_cabinet_params(**params)
            if errs:
                self._revert_item(item, attr_name)
                self.validation_failed.emit(errs[0])
                return

        self.property_applied.emit(self.current_obj, attr_name, old_val, new_val)
        self.property_changed.emit()

