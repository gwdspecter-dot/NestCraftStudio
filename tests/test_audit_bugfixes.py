"""Регрессионные тесты для ошибок, выявленных при аудите кодовой базы."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.undo import AddMultiplePanelsCommand, AddPanelCommand, DeleteItemsCommand
from domain.assoc import AssocRef
from domain.issues import check_broken_joints_in_blocks
from domain.joint import (
    JointRecord,
    apply_joints_in_blocks,
    build_scheme_joint_commit,
    find_double_minifix_joint,
)
from domain.joint_schemes import (
    FastenerRef,
    JointScheme,
    LengthCountRule,
    resolve_scheme_fastener_ref,
)
from domain.fastener_constructor import default_double_minifix_rows, list_constructor_fasteners
from infra.project_io import scene_to_dict
from models.bounding_frame import BoundingFrame
from models.cabinet import ParametricCabinet
from models.panel import Block, Panel
from models.room_workspace import PlacedProduct, RoomFrame, RoomWorkspace
from ui.viewport_core.drag_paste import ViewportDragPasteMixin
from ui.viewport_core.fastener_mode import ViewportFastenerModeMixin


def test_double_minifix_partition_not_reported_as_broken_issue() -> None:
    """Сквозная двухсторонняя стяжка через перегородку не должна давать ложное joint_broken."""
    shelf_l = Panel("Полка Л", 0.0, 300.0, 0.0, 400.0, 16.0, 400.0)
    partition = Panel("Перегородка", 400.0, 0.0, 0.0, 16.0, 720.0, 400.0)
    shelf_r = Panel("Полка П", 416.0, 300.0, 0.0, 400.0, 16.0, 400.0)

    blk = Block("Секция")
    blk.add_panel(shelf_l)
    blk.add_panel(partition)
    blk.add_panel(shelf_r)

    rastex = default_double_minifix_rows()[1]
    ctor_list = list_constructor_fasteners(double_minifix_rows=[rastex])
    resolved = resolve_scheme_fastener_ref(
        FastenerRef(fastener_id="ctor_double_minifix_1", name=rastex.name),
        constructor_fasteners=ctor_list,
    )
    scheme = JointScheme(
        id="sch_dm_issue",
        name="Стяжка сквозь перегородку",
        main_fastener=resolved,
        edge_offset_mm=60.0,
        length_rules=[LengthCountRule(max_length_mm=2000.0, count=2)],
    )
    joint = find_double_minifix_joint(shelf_l, shelf_r, all_panels=blk.panels)
    assert joint is not None
    jr, _pls, _ha, _hb, issues = build_scheme_joint_commit(joint, scheme, cam_side=-1)
    assert issues == []
    assert isinstance(jr, JointRecord)
    blk.joints.append(jr)
    apply_joints_in_blocks([blk])

    assert len(partition.holes) > 0
    broken = check_broken_joints_in_blocks([blk])
    assert broken == []


def test_panel_clone_strips_relation_tags_when_requested_and_copies_drivers() -> None:
    """Клон панели при снятии тегов связей сохраняет отверстия как ручные и копирует drivers."""
    side = Panel("Стойка", 0.0, 0.0, 0.0, 16.0, 720.0, 400.0)
    shelf = Panel("Полка", 16.0, 300.0, 0.0, 400.0, 16.0, 400.0)
    shelf.drivers = {"width": "w - 32"}
    blk = Block("Корпус")
    blk.add_panel(side)
    blk.add_panel(shelf)
    blk.joints.append(
        JointRecord(
            panel_a_uid=shelf.uid,
            panel_b_uid=side.uid,
            preset_id="confirmat_2",
        )
    )
    apply_joints_in_blocks([blk])
    assert len(shelf.holes) > 0
    assert all(len(h) == 7 for h in shelf.holes)

    clone = shelf.clone(name="Полка (копия)", keep_relation_tags=False)
    assert clone.drivers == {"width": "w - 32"}
    assert len(clone.holes) == len(shelf.holes)
    assert all(len(h) == 6 for h in clone.holes)

    cmd = AddPanelCommand([blk], blk, clone)
    cmd.redo()
    assert len(clone.holes) == len(shelf.holes)


def test_undo_commands_reapply_assoc_refs_without_joints() -> None:
    """AddPanel/DeleteItems/AddMultiplePanels пересчитывают assoc_refs даже без blk.joints."""
    side = Panel("Стойка", 0.0, 0.0, 0.0, 16.0, 720.0, 400.0)
    shelf = Panel("Полка", 16.0, 350.0, 0.0, 400.0, 16.0, 400.0)
    blk = Block("Секция")
    blk.add_panel(side)

    ref = AssocRef(
        uid="assoc_1",
        kind="face_hole",
        target_uid=shelf.uid,
        source_uid=side.uid,
        source_face="X+",
        params={"u": 0.0, "v": 0.0, "diameter": 8.0, "depth": 20.0},
    )
    blk.assoc_refs.append(ref)

    # При добавлении полки через AddPanelCommand должно создаться ассоциативное отверстие
    add_cmd = AddPanelCommand([blk], blk, shelf)
    add_cmd.redo()
    assert any(len(h) >= 7 and h[6] == "a:assoc_1" for h in shelf.holes)

    # Удаление стойки через DeleteItemsCommand должно снять отверстие с полки (и вернуть при undo)
    side.selected = True
    del_cmd = DeleteItemsCommand([blk], "Удаление стойки")
    assert del_cmd.capture() is True
    del_cmd.redo()
    assert not any(len(h) >= 7 and h[6] == "a:assoc_1" for h in shelf.holes)
    del_cmd.undo()
    assert any(len(h) >= 7 and h[6] == "a:assoc_1" for h in shelf.holes)

    # AddMultiplePanelsCommand также должен пересчитывать assoc_refs
    extra_shelf = Panel("Полка 2", 16.0, 500.0, 0.0, 400.0, 16.0, 400.0)
    ref2 = AssocRef(
        uid="assoc_2",
        kind="face_hole",
        target_uid=extra_shelf.uid,
        source_uid=side.uid,
        source_face="X+",
        params={"u": 148.0, "v": 0.0, "diameter": 8.0, "depth": 20.0},
    )
    blk.assoc_refs.append(ref2)
    multi_cmd = AddMultiplePanelsCommand([blk], blk, [extra_shelf])
    multi_cmd.redo()
    assert any(len(h) >= 7 and h[6] == "a:assoc_2" for h in extra_shelf.holes)


def test_is_scheme_hinge_detects_aux_fastener_and_modes_stop_machining() -> None:
    """_is_scheme_hinge читает aux_fastener, а drag/copy/paste/scheme выключают machining_mode."""
    plain = FastenerRef(fastener_id="confirmat", name="Конфирмат")
    hinge = FastenerRef(
        fastener_id="hinge_slide",
        name="Петля",
        hinge_params={"cup_d": 35.0, "cup_depth": 12.5},
    )
    scheme = JointScheme(
        id="sch_aux_hinge",
        name="Схема с петлёй в aux",
        main_fastener=plain,
        aux_fastener=hinge,
    )
    assert ViewportFastenerModeMixin._is_scheme_hinge(scheme) is True

    class _DummyViewport(ViewportDragPasteMixin, ViewportFastenerModeMixin):
        def __init__(self) -> None:
            self.blocks = [Block("B")]
            self.panels = [
                Panel("P1", 0, 0, 0, 16, 400, 300),
                Panel("P2", 16, 0, 0, 400, 16, 300),
            ]
            self.panels[0].selected = True
            self.panels[1].selected = True
            self.blocks[0].panels.extend(self.panels)
            self.machining_mode = True
            self.drag_mode = False
            self.paste_mode = False
            self.clipboard_await_anchor = False
            self.panel_place_mode = False
            self.measure_mode = False
            self.fastener_mode = False
            self.fastener_pick_stage = 0
            self.fastener_pick_second = False
            self.selected_fastener = {"type": "confirmat"}
            self.stopped_machining = 0

        def stop_machining_mode(self, *, quiet: bool = False) -> None:
            self.machining_mode = False
            self.stopped_machining += 1

        def stop_measure_mode(self) -> None:
            self.measure_mode = False

        def stop_fastener_mode(self) -> None:
            self.fastener_mode = False

        def cancel_drag_mode(self, *, quiet: bool = False) -> None:
            self.drag_mode = False

        def cancel_paste_mode(self) -> None:
            self.paste_mode = False
            self.clipboard_await_anchor = False

        def get_selected_panels(self):
            return [p for p in self.panels if p.selected]

        def get_selected_blocks(self):
            return []

        def setCursor(self, *_args) -> None:
            return None

        def update(self) -> None:
            return None

        class _Sig:
            def emit(self, *_args) -> None:
                return None

        fastener_message = _Sig()

        def _activate_scheme_joint_preview(self, *_args) -> str:
            return "OK"

        def begin_scheme_two_click_pick(self, *_args) -> str:
            return "OK"

    vp = _DummyViewport()
    vp.start_scheme_placement(scheme)
    assert vp.machining_mode is False
    assert vp.stopped_machining == 1

    vp.machining_mode = True
    vp.copy_selection()
    assert vp.machining_mode is False
    assert vp.stopped_machining == 2


def test_pack_src_excludes_venv_and_project_io_exports_0_0_14() -> None:
    """pack_src.sh исключает venv/.venv, а project_io реэкспортирует _migrate_to_0_0_14."""
    from infra import project_io

    assert hasattr(project_io, "_migrate_to_0_0_14")
    pack_sh = (Path(__file__).resolve().parent.parent / "scripts" / "pack_src.sh").read_text(encoding="utf-8")
    assert "venv/*" in pack_sh
    assert ".venv/*" in pack_sh


def test_open_startup_project_checks_autosave_before_open() -> None:
    """При старте с путём проекта сначала проверяется автосохранение, чтобы open_project не стёр его."""
    import main as app_main

    events: list[str] = []

    class _FakeWin:
        def _check_autosave_recovery(self) -> bool:
            events.append("check_autosave")
            return True

        def open_project_from_path(self, path: str, *, confirm_discard: bool = True) -> bool:
            events.append(f"open:{path}:{confirm_discard}")
            return True

    app_main._open_startup_project(_FakeWin(), "demo.ncs")
    assert events == ["check_autosave"]

    events.clear()

    class _FakeWinNoAutosave:
        def _check_autosave_recovery(self) -> bool:
            events.append("check_autosave")
            return False

        def open_project_from_path(self, path: str, *, confirm_discard: bool = True) -> bool:
            events.append(f"open:{path}:{confirm_discard}")
            return True

    app_main._open_startup_project(_FakeWinNoAutosave(), "demo.ncs")
    assert events == ["check_autosave", "open:demo.ncs:False"]


@pytest.mark.gui
def test_enter_room_product_edit_and_delete_room_product(qapp, monkeypatch, tmp_path: Path) -> None:
    """Редактирование изделия помещения и клавиша Delete в режиме помещения работают корректно."""
    from app.context import AppContext
    from ui.main_window import MainWindow

    monkeypatch.setattr(MainWindow, "_check_autosave_recovery", lambda self: False)
    monkeypatch.setattr(MainWindow, "_perform_autosave", lambda self, *, async_run=True, vp=None: None)
    with AppContext.create_isolated(tmp_path / "catalog.db") as ctx:
        win = MainWindow(context=ctx)
        try:
            vp = win._ensure_workspace_viewport("Помещение")
            assert vp is not None

            # Собираем локальную геометрию изделия через scene_to_dict
            prod_blk = Block("Тумба")
            prod_blk.add_panel(Panel("Дно", 0.0, 0.0, 0.0, 600.0, 16.0, 500.0))
            payload = scene_to_dict([prod_blk], "Тумба", bounding_frame=BoundingFrame(600.0, 720.0, 500.0, visible=False))

            prod = PlacedProduct(
                name="Тумба 600",
                bounding_frame=BoundingFrame(600.0, 720.0, 500.0, visible=False),
                blocks_data=list(payload["blocks"]),
            )
            ws = RoomWorkspace(
                room_frame=RoomFrame.create_rectangular(3000.0, 2500.0),
                products=[prod],
            )
            vp.set_room_workspace(ws)
            vp.set_room_selection("product", prod.uid)
            vp.clearFocus()

            # Вход в редактирование изделия помещения (раньше падал из-за неверной сигнатуры ProjectDataSnapshot)
            win._enter_room_product_edit(prod.uid)
            assert vp.workspace_mode == "product"
            assert win._editing_room_context is not None
            assert len(vp.blocks) == 1
            assert len(vp.blocks[0].panels) == 1
            assert vp.blocks[0].panels[0].name == "Дно"

            # Выход обратно в помещение и проверка delete_selection по выделенному изделию
            win._return_to_room_workspace()
            assert vp.workspace_mode == "room"
            assert vp.room_workspace is not None
            assert len(vp.room_workspace.products) == 1
            vp.set_room_selection("product", prod.uid)
            assert win.delete_selection() is True
            assert vp.room_workspace is not None
            assert vp.room_workspace.products == []
        finally:
            win.is_modified = False
            win.close()


@pytest.mark.gui
def test_duplicate_selected_panel_and_live_resize_release(qapp, monkeypatch, tmp_path: Path) -> None:
    """Ctrl+D не теряет отверстия, а live Push-Pull пересчитывает стыки при отпускании ЛКМ."""
    from PyQt6.QtCore import QEvent, QPointF, Qt
    from PyQt6.QtGui import QMouseEvent
    from app.context import AppContext
    from ui.main_window import MainWindow

    monkeypatch.setattr(MainWindow, "_check_autosave_recovery", lambda self: False)
    monkeypatch.setattr(MainWindow, "_perform_autosave", lambda self, *, async_run=True, vp=None: None)
    with AppContext.create_isolated(tmp_path / "catalog.db") as ctx:
        win = MainWindow(context=ctx)
        try:
            vp = win._ensure_workspace_viewport("Тест")
            assert vp is not None
            blk = Block("Корпус")
            side = Panel("Стойка", 0.0, 0.0, 0.0, 16.0, 720.0, 400.0)
            shelf = Panel("Полка", 16.0, 300.0, 0.0, 400.0, 16.0, 400.0)
            blk.add_panel(side)
            blk.add_panel(shelf)
            blk.joints.append(
                JointRecord(
                    panel_a_uid=shelf.uid,
                    panel_b_uid=side.uid,
                    preset_id="confirmat_2",
                )
            )
            vp.blocks[:] = [blk]
            apply_joints_in_blocks(vp.blocks)
            orig_holes_count = len(shelf.holes)
            assert orig_holes_count > 0

            # Дублирование полки (Ctrl+D) сохраняет отверстия
            shelf.selected = True
            win.duplicate_selected_panel()
            dup = next(p for p in blk.panels if p is not shelf and p is not side)
            assert len(dup.holes) == orig_holes_count

            # Live Push-Pull отрыв полки от стойки пересчитывает стык сразу при отпускании ЛКМ
            assert len(side.holes) > 0
            vp.resize_mode = True
            vp.resize_panel = shelf
            vp.resize_orig_box = (shelf.x, shelf.y, shelf.z, shelf.width, shelf.height, shelf.depth)
            vp.press_pos = QPointF(10.0, 10.0)
            shelf.x = 120.0  # отодвинули от стойки при перетаскивании
            shelf.width = 296.0
            rel_ev = QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                QPointF(50.0, 10.0),
                QPointF(50.0, 10.0),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
            vp.mouseReleaseEvent(rel_ev)
            # Стык между shelf и side должен быть пересчитан (снят со стойки при потере касания)
            assert len(side.holes) == 0
        finally:
            win.is_modified = False
            win.close()


@pytest.mark.gui
def test_properties_dock_cabinet_floats_and_comma_formulas(qapp) -> None:
    """PropertiesDock не отбрасывает дробную часть корпуса и не ломает формулы с запятой."""
    from ui.panels.properties_panel import PropertiesDock

    dock = PropertiesDock()
    try:
        cab = ParametricCabinet(
            "Шкаф",
            width=568.5,
            height=720.25,
            depth=500.5,
            thickness=18.5,
            x=10.5,
            y=2.25,
            z=3.75,
        )
        dock.show_object_properties(cab)
        values = {}
        for row in range(dock.table.rowCount()):
            lbl = dock.table.item(row, 0)
            val = dock.table.item(row, 1)
            if lbl is not None and val is not None:
                values[lbl.data(0x0100)] = val.text()  # Qt.ItemDataRole.UserRole
        assert values["width"] == "568.5"
        assert values["height"] == "720.25"
        assert values["thickness"] == "18.5"
        assert values["x"] == "10.5"

        panel = Panel("Панель", 0.0, 0.0, 0.0, 100.0, 200.0, 16.0)
        applied: list[tuple[object, str, object, object]] = []
        dock.property_applied.connect(lambda o, a, ov, nv: applied.append((o, a, ov, nv)))
        dock.show_object_properties(panel)
        for row in range(dock.table.rowCount()):
            lbl = dock.table.item(row, 0)
            if lbl is not None and lbl.data(0x0100) == "width":
                dock.table.item(row, 1).setText("max(120, 250)")
                break
        assert applied == [(panel, "width", 100.0, 250.0)]
    finally:
        dock.close()
