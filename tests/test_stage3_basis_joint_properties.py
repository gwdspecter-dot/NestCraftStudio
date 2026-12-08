# -*- coding: utf-8 -*-
"""Тесты Этапа 3: свойства стыка в стиле БАЗИС в PropertiesDock и выбор схемы/фурнитуры."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_properties_dock_replaces_joints_panel_with_basis_properties_ast() -> None:
    """PropertiesDock больше не встраивает старую JointsPanelWidget и не имеет кнопки X в верхней строке."""
    prop_files = [
        ROOT / "ui" / "panels" / "properties_panel.py",
        ROOT / "ui" / "panels" / "properties_joint_views.py",
    ]
    prop_src = "\n".join(f.read_text(encoding="utf-8") for f in prop_files)
    mw_files = [ROOT / "ui" / "main_window.py"] + sorted((ROOT / "ui" / "main_window_core").glob("*.py"))
    mw_src = "\n".join(f.read_text(encoding="utf-8") for f in mw_files)
    tab_files = [
        ROOT / "ui" / "joint_schemes_tab.py",
        ROOT / "ui" / "joint_schemes_pickers.py",
        ROOT / "ui" / "joint_schemes_editor.py",
    ]
    tab_src = "\n".join(f.read_text(encoding="utf-8") for f in tab_files)

    assert "JointsPanelWidget" not in prop_src
    assert "self.properties_dock.joints_panel" not in mw_src

    # Проверяем наличие всех 6 строк БАЗИС-свойств стыка
    for expected in (
        "Основная фурнитура",
        "Дополнительная фурнитура",
        "Минимальный отступ от краёв, мм",
        "Кратность шага основной фурнитуры, мм",
        "Смещение дополнительной фурнитуры, мм",
        "show_joint_properties",
        "show_joint_fastener_properties",
        "current_joint_ref",
    ):
        assert expected in prop_src

    # Диалог выбора схемы и поле кратности шага в редакторе схем
    assert "class JointSchemePickerDialog" in tab_src
    assert "QDialogButtonBox" in tab_src
    assert "spin_step_multiple" in tab_src

    # MainWindow подключает сигналы нового потока
    assert "self.properties_dock.joint_modified.connect(self._on_joint_modified)" in mw_src
    assert (
        "self.structure_dock.joint_fastener_selected.connect(self._on_structure_joint_fastener_selected)"
        in mw_src
    )

    # Нет захардкоженных hex/rgb цветов в новом коде JointSchemePickerDialog и properties_panel.py
    assert re.search(r"#[0-9a-fA-F]{3,6}\b|rgb\(", prop_src) is None
    picker_src = ""
    for tf in tab_files:
        tsrc = tf.read_text(encoding="utf-8")
        ttree = ast.parse(tsrc, filename=str(tf))
        for n in ttree.body:
            if isinstance(n, ast.ClassDef) and n.name == "JointSchemePickerDialog":
                picker_src = ast.get_source_segment(tsrc, n) or ""
                break
    assert picker_src, "JointSchemePickerDialog не найден"
    assert re.search(r"#[0-9a-fA-F]{3,6}\b|rgb\(", picker_src) is None


def test_basis_joint_property_edits_preserve_library_and_update_only_instance() -> None:
    """Локальная смена фурнитуры и параметров меняет только стык на сцене, не трогая библиотеку."""
    from domain.fastener_constructor import list_constructor_fasteners
    from domain.joint import (
        JointRecord,
        build_joint_property_update_state,
        build_joint_scheme_update_state,
        get_joint_fastener_items,
        resolve_joint_scheme,
    )
    from domain.joint_schemes import FastenerRef, default_joint_scheme_library
    from app.undo import EditJointCommand, UndoStack
    from models.panel import Block, Panel

    lib = default_joint_scheme_library()
    base_scheme = lib.get_scheme("sch_conf_16_sym50")
    assert base_scheme is not None
    orig_main_name = base_scheme.main_fastener.name

    left = Panel("Бок Л", 0, 0, 0, 16, 720, 500, rebuild=False)
    bottom = Panel("Дно", 16, 0, 0, 568, 16, 500, rebuild=False)
    blk = Block("Корпус")
    blk.add_panel(left)
    blk.add_panel(bottom)

    jr = JointRecord.from_scheme(base_scheme, left.uid, bottom.uid)
    blk.add_joint(jr, apply=True)
    undo = UndoStack()

    # 1. Локальная смена основной фурнитуры (через "...") не меняет имя схемы и библиотеку
    ctor_list = list_constructor_fasteners()
    assert len(ctor_list) >= 1
    alt_ref = FastenerRef(
        fastener_id="ctor_conf_alt",
        name="Конфирмат 7×70 мм, Zn",
        diameter=8.0,
        depth=52.0,
        drill_face_diameter=8.0,
        drill_edge_diameter=5.0,
        drill_edge_depth=52.0,
    )
    old_st = blk.joints[0].to_dict()
    new_st = build_joint_property_update_state(blk.joints[0], main_fastener=alt_ref)
    undo.push(EditJointCommand(blk, jr.uid, old_st, new_st, "Основная фурнитура"), execute=True)

    cur_scheme = resolve_joint_scheme(blk.joints[0])
    assert cur_scheme is not None
    assert cur_scheme.id == "sch_conf_16_sym50"
    assert cur_scheme.main_fastener.name == alt_ref.name
    # Пресет в библиотеке остался нетронутым
    fresh_lib_scheme = default_joint_scheme_library().get_scheme("sch_conf_16_sym50")
    assert fresh_lib_scheme is not None
    assert fresh_lib_scheme.main_fastener.name == orig_main_name

    # 2. Добавление и последующая очистка дополнительной фурнитуры
    st_aux = build_joint_property_update_state(blk.joints[0], aux_fastener=alt_ref)
    undo.push(EditJointCommand(blk, jr.uid, blk.joints[0].to_dict(), st_aux, "Доп. фурнитура"), execute=True)
    items_with_aux = get_joint_fastener_items(blk.joints[0], [blk])
    assert any(it["role"] == "aux" for it in items_with_aux)
    assert all(it.get("point") is not None for it in items_with_aux)

    st_no_aux = build_joint_property_update_state(blk.joints[0], aux_fastener=None)
    undo.push(EditJointCommand(blk, jr.uid, blk.joints[0].to_dict(), st_no_aux, "Убрать доп."), execute=True)
    items_no_aux = get_joint_fastener_items(blk.joints[0], [blk])
    assert all(it["role"] == "main" for it in items_no_aux)

    # 3. Замена схемы целиком через "..." в верхней строке
    other = lib.get_scheme("sch_conf_18_sym64")
    assert other is not None
    st_rep = build_joint_scheme_update_state(blk.joints[0], other, reset_offsets=True)
    undo.push(EditJointCommand(blk, jr.uid, blk.joints[0].to_dict(), st_rep, "Замена схемы"), execute=True)
    rep_scheme = resolve_joint_scheme(blk.joints[0])
    assert rep_scheme is not None
    assert rep_scheme.id == "sch_conf_18_sym64"


@pytest.mark.gui
def test_properties_dock_basis_joint_ui_and_scheme_picker_gui() -> None:
    """GUI-проверка 6 строк БАЗИС-свойств стыка (без X в верхней строке), дочернего крепежа и диалога схем."""
    pytest.importorskip("PyQt6")
    from PyQt6.QtWidgets import QApplication, QToolButton

    from domain.joint import JointRecord
    from domain.joint_schemes import default_joint_scheme_library
    from models.panel import Block, Panel
    from ui.joint_schemes_tab import JointSchemePickerDialog
    from ui.panels.properties_panel import PropertiesDock
    from ui.theme import DARK, LIGHT, apply_theme

    app = QApplication.instance() or QApplication([])
    apply_theme(app, LIGHT)

    left = Panel("Бок Л", 0, 0, 0, 16, 720, 500, rebuild=False)
    bottom = Panel("Дно", 16, 0, 0, 568, 16, 500, rebuild=False)
    blk = Block("Корпус")
    blk.add_panel(left)
    blk.add_panel(bottom)

    lib = default_joint_scheme_library()
    sch = lib.get_scheme("sch_conf_16_sym50")
    assert sch is not None
    jr = JointRecord.from_scheme(sch, left.uid, bottom.uid)
    blk.add_joint(jr, apply=True)

    dock = PropertiesDock()
    emitted: list[tuple] = []
    dock.joint_modified.connect(lambda b, uid, old_s, new_s: emitted.append((b, uid, old_s, new_s)))

    assert dock.show_joint_properties(blk, jr.uid, [blk]) is True
    assert dock.active_mode() == "joints"
    assert dock.current_joint_ref() == (blk, jr.uid)
    assert dock.table.rowCount() == 6

    # Строка 0: "2 шт." и ТОЛЬКО кнопка "..." (без кнопки X!)
    assert dock.table.item(0, 0).text() == "2 шт."
    row0_widget = dock.table.cellWidget(0, 1)
    assert row0_widget is not None
    row0_btns = row0_widget.findChildren(QToolButton)
    assert len(row0_btns) == 1
    assert row0_btns[0].objectName() == "joint_pick_btn"

    # Строка 1: Основная фурнитура — только кнопка "..."
    assert dock.table.item(1, 0).text() == "Основная фурнитура"
    row1_btns = dock.table.cellWidget(1, 1).findChildren(QToolButton)
    assert len(row1_btns) == 1

    # Строка 2: Дополнительная фурнитура — кнопки "..." и "×" (отключена, т.к. доп. не задана)
    assert dock.table.item(2, 0).text() == "Дополнительная фурнитура"
    row2_btns = dock.table.cellWidget(2, 1).findChildren(QToolButton)
    assert len(row2_btns) == 2
    clear_btn = next(b for b in row2_btns if b.objectName() == "joint_clear_btn")
    assert not clear_btn.isEnabled()

    # Редактирование кратности шага в таблице эмитит joint_modified с step_multiple_mm=32
    dock.table.item(4, 1).setText("32")
    assert len(emitted) == 1
    assert emitted[0][3]["params"]["scheme"]["step_multiple_mm"] == 32.0

    # Проверка переключения темы на DARK без ошибок
    apply_theme(app, DARK)
    dock.refresh_theme()
    assert dock.active_mode() == "joints"

    # Дочерний крепёж внутри стыка открывает read-only свойства с мировыми координатами
    assert dock.show_joint_fastener_properties(blk, jr.uid, 1, [blk]) is True
    assert dock.active_mode() == "joint_fastener"
    assert dock.table.rowCount() == 6
    assert dock.table.item(0, 0).text() == "Имя"

    # Диалог выбора схемы стыка
    dlg = JointSchemePickerDialog(library=lib, current_scheme_id="sch_conf_16_sym50")
    dlg._on_accept()
    picked = dlg.selected_scheme()
    assert picked is not None
    assert picked.id == "sch_conf_16_sym50"

    dock.close()
    dlg.close()
