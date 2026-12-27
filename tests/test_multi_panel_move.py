"""Тесты группового перемещения нескольких деталей и блоков (G, стрелки, Undo/Redo)."""

from __future__ import annotations

import numpy as np
import pytest
from PyQt6.QtCore import QPoint, Qt

from app.undo import MovePanelsCommand, UndoStack
from domain.joint import JointRecord, apply_joints
from models.panel import Block, Panel, ParametricCabinet, bind_scene_blocks
from ui.viewport_core.drag_paste import ViewportDragPasteMixin
from ui.viewport_core.fastener_mode import ViewportFastenerModeMixin
from ui.viewport_core.keyboard_events import ViewportKeyboardEventsMixin
from ui.viewport_core.mouse_release_pick import ViewportMouseReleasePickMixin
from ui.viewport_core.snapping import ViewportSnappingMixin


class _DummySignal:
    def __init__(self) -> None:
        self.events: list[tuple] = []

    def emit(self, *args) -> None:
        self.events.append(args)


class _DummyMouseEvent:
    def __init__(
        self,
        x: int,
        y: int,
        button: Qt.MouseButton = Qt.MouseButton.LeftButton,
        modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
    ) -> None:
        self._pos = QPoint(int(x), int(y))
        self._button = button
        self._modifiers = modifiers

    def pos(self) -> QPoint:
        return self._pos

    def button(self) -> Qt.MouseButton:
        return self._button

    def modifiers(self) -> Qt.KeyboardModifier:
        return self._modifiers


class _DummyKeyEvent:
    def __init__(
        self,
        key: Qt.Key,
        modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
    ) -> None:
        self._key = key
        self._modifiers = modifiers

    def key(self) -> Qt.Key:
        return self._key

    def modifiers(self) -> Qt.KeyboardModifier:
        return self._modifiers


class _FakeDragViewport(
    ViewportDragPasteMixin,
    ViewportSnappingMixin,
    ViewportMouseReleasePickMixin,
    ViewportKeyboardEventsMixin,
    ViewportFastenerModeMixin,
):
    """Облегчённый двойник Viewport3D для headless-тестов группового перемещения."""

    def __init__(self, blocks: list[Block]) -> None:
        self.blocks = blocks
        bind_scene_blocks(self.blocks)
        self.undo_stack = UndoStack()
        self.fastener_message = _DummySignal()
        self.coordinates_changed = _DummySignal()
        self.scene_structure_changed = _DummySignal()
        self.panel_clicked = _DummySignal()

        self.drag_mode = False
        self.drag_stage = 0
        self.drag_panel = None
        self.drag_panels = []
        self.drag_blocks = []
        self.drag_orig_pos = None
        self.drag_orig_positions = []
        self.drag_base_point = None
        self.drag_base_desc = ""
        self.drag_target_point = None
        self.drag_target_desc = ""
        self.drag_hover_point = None
        self.drag_hover_desc = ""
        self.drag_axis_lock = None

        self.resize_mode = False
        self.resize_panel = None
        self.resize_corner = None
        self.resize_face = None
        self.resize_face_snap_desc = ""
        self.resize_orig_box = None
        self.machining_mode = False
        self.panel_place_mode = False
        self.auto_fastener_mode = False
        self.guide_mode = False
        self.measure_mode = False
        self.fastener_mode = False
        self.fastener_pick_stage = 0
        self.fastener_pick_second = False
        self.fastener_joint = None
        self.fastener_scheme = None
        self.paste_mode = False
        self.clipboard = None
        self.clipboard_await_anchor = False
        self.ctrl_held = False
        self.face_snap_enabled = True
        self.grid_enabled = False
        self.grid_step = 50.0
        self.is_ortho = False
        self.move_step = 10.0
        self.is_dragging = False
        self.press_pos = QPoint(0, 0)
        self.last_mouse_pos = QPoint(0, 0)
        self._vc_press_pos = None
        self._vc_press_hit = None
        self._vc_dragging = False
        self._vc_pivot = None
        self._joint_drag_state = None
        self._middle_press_pos = None
        self._middle_did_drag = False
        self._right_press_pos = None
        self._right_did_drag = False
        self._orbit_active = False
        self._shortcuts_managed_by_window = False
        self._active_hole_owner = None
        self.bounding_frame = None
        self.room_workspace = None
        self.workspace_mode = "product"
        self._vp_size = (0, 0, 800, 600)
        self._mvp = np.eye(4, dtype=np.float32)

    def width(self) -> int:
        return 800

    def height(self) -> int:
        return 600

    def devicePixelRatioF(self) -> float:
        return 1.0

    def setMouseTracking(self, _enabled: bool) -> None:
        return None

    def update(self) -> None:
        return None

    def stop_measure_mode(self) -> None:
        self.measure_mode = False

    def stop_fastener_mode(self) -> None:
        self.fastener_mode = False

    def _end_orbit(self) -> None:
        self._orbit_active = False

    def current_section_plane(self):
        return None

    def _camera_axes(self):
        return (
            np.array([1.0, 0.0, 0.0], dtype=float),
            np.array([0.0, 1.0, 0.0], dtype=float),
            np.array([0.0, 0.0, -1.0], dtype=float),
        )

    def _focus_reference_point(self):
        return np.array([0.0, 0.0, 0.0], dtype=float)

    def _mouse_ray(self, mx: int, my: int):
        return (
            np.array([float(mx), float(my), 1000.0], dtype=float),
            np.array([0.0, 0.0, -1.0], dtype=float),
        )

    def _check_panels_collisions(self, panels, vol_eps: float = 0.1):
        return []


def test_move_panels_command_redo_undo_and_merge() -> None:
    """MovePanelsCommand двигает несколько панелей, откатывает и объединяет последовательные шаги."""
    blk = Block("Модуль")
    p1 = Panel("Боковина Л", 0.0, 0.0, 0.0, 16.0, 720.0, 560.0, rebuild=False)
    p2 = Panel("Полка", 16.0, 300.0, 0.0, 568.0, 16.0, 560.0, rebuild=False)
    blk.add_panel(p1)
    blk.add_panel(p2)
    bind_scene_blocks([blk])

    stack = UndoStack()
    cmd1 = MovePanelsCommand(
        [p1, p2],
        [(0.0, 0.0, 0.0), (16.0, 300.0, 0.0)],
        [(100.0, 20.0, 5.0), (116.0, 320.0, 5.0)],
    )
    stack.push(cmd1, execute=True, merge=True)
    assert (p1.x, p1.y, p1.z) == pytest.approx((100.0, 20.0, 5.0))
    assert (p2.x, p2.y, p2.z) == pytest.approx((116.0, 320.0, 5.0))

    cmd2 = MovePanelsCommand(
        [p1, p2],
        [(100.0, 20.0, 5.0), (116.0, 320.0, 5.0)],
        [(150.0, 20.0, 5.0), (166.0, 320.0, 5.0)],
    )
    stack.push(cmd2, execute=True, merge=True)
    # Объединилось в одну команду Undo
    assert len(stack._undo) == 1
    assert (p1.x, p1.y, p1.z) == pytest.approx((150.0, 20.0, 5.0))
    assert (p2.x, p2.y, p2.z) == pytest.approx((166.0, 320.0, 5.0))

    assert stack.undo() is not None
    assert (p1.x, p1.y, p1.z) == pytest.approx((0.0, 0.0, 0.0))
    assert (p2.x, p2.y, p2.z) == pytest.approx((16.0, 300.0, 0.0))

    assert stack.redo() is not None
    assert (p1.x, p1.y, p1.z) == pytest.approx((150.0, 20.0, 5.0))
    assert (p2.x, p2.y, p2.z) == pytest.approx((166.0, 320.0, 5.0))


def test_move_panels_command_preserves_internal_joints() -> None:
    """При совместном перемещении состыкованных панелей их стык и присадка сохраняются."""
    blk = Block("Тумба")
    side = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, rebuild=False)
    shelf = Panel("Полка", 16.0, 350.0, 0.0, 568.0, 16.0, 500.0, rebuild=False)
    blk.add_panel(side)
    blk.add_panel(shelf)
    bind_scene_blocks([blk])

    jr = JointRecord(
        panel_a_uid=side.uid,
        panel_b_uid=shelf.uid,
        preset_id="confirmat_2",
        params={"count": 2, "margin": 50.0, "diameter": 7.0, "depth": 42.0},
    )
    blk.joints.append(jr)
    apply_joints(blk)
    holes_before_side = len(side.holes)
    holes_before_shelf = len(shelf.holes)
    assert holes_before_side > 0 and holes_before_shelf > 0

    cmd = MovePanelsCommand(
        [side, shelf],
        [(0.0, 0.0, 0.0), (16.0, 350.0, 0.0)],
        [(600.0, 100.0, 50.0), (616.0, 450.0, 50.0)],
    )
    cmd.redo()

    assert len(side.holes) == holes_before_side
    assert len(shelf.holes) == holes_before_shelf
    assert not any("broken" in str(x).lower() for x in getattr(blk, "joint_issues", []))


def test_move_panels_command_updates_parametric_cabinet_origin() -> None:
    """Перемещение целого ParametricCabinet обновляет его x/y/z так, что rebuild() не откатывает сдвиг."""
    cab = ParametricCabinet(
        "Нижняя тумба",
        width=600.0,
        height=720.0,
        depth=560.0,
        x=0.0,
        y=0.0,
        z=0.0,
        rebuild_on_init=True,
    )
    bind_scene_blocks([cab])
    old_positions = [(p.x, p.y, p.z) for p in cab.panels]
    new_positions = [(ox + 600.0, oy + 100.0, oz) for ox, oy, oz in old_positions]

    stack = UndoStack()
    cmd = MovePanelsCommand(
        list(cab.panels),
        old_positions,
        new_positions,
        moved_blocks=[cab],
    )
    stack.push(cmd, execute=True)

    assert (cab.x, cab.y, cab.z) == pytest.approx((600.0, 100.0, 0.0))
    cab.rebuild()
    assert min(p.x for p in cab.panels) == pytest.approx(600.0)
    assert min(p.y for p in cab.panels) == pytest.approx(100.0)

    stack.undo()
    assert (cab.x, cab.y, cab.z) == pytest.approx((0.0, 0.0, 0.0))
    assert min(p.x for p in cab.panels) == pytest.approx(0.0)


def test_move_panels_command_rejects_mismatched_lengths() -> None:
    p = Panel("Деталь", 0.0, 0.0, 0.0, 100.0, 16.0, 100.0, rebuild=False)
    with pytest.raises(ValueError):
        MovePanelsCommand([p], [(0.0, 0.0, 0.0)], [])


def test_drag_mode_moves_multiple_selected_panels_together() -> None:
    """Интерактивное перемещение (G) двигает все выделенные панели на одинаковую дельту."""
    blk = Block("Кухня")
    p1 = Panel("Панель 1", 0.0, 0.0, 0.0, 100.0, 16.0, 100.0, rebuild=False)
    p2 = Panel("Панель 2", 200.0, 50.0, 0.0, 100.0, 16.0, 100.0, rebuild=False)
    p3 = Panel("Неподвижная", 500.0, 0.0, 0.0, 100.0, 16.0, 100.0, rebuild=False)
    p1.selected = True
    p2.selected = True
    p3.selected = False
    blk.add_panel(p1)
    blk.add_panel(p2)
    blk.add_panel(p3)

    vp = _FakeDragViewport([blk])
    vp.start_drag_mode()
    assert vp.drag_mode is True
    assert vp.drag_stage == 1
    assert vp.drag_panels == [p1, p2]
    assert vp.drag_panel is p1

    # Этап 1: клик по базовой точке
    vp.drag_hover_point = np.array([0.0, 0.0, 0.0], dtype=float)
    vp.drag_hover_desc = "Панель 1: Угол детали"
    vp.press_pos = QPoint(10, 10)
    vp.mouseReleaseEvent(_DummyMouseEvent(10, 10))
    assert vp.drag_stage == 2

    # Этап 2: клик по целевой точке (+300 по X, +40 по Y, -10 по Z)
    vp.drag_target_point = np.array([300.0, 40.0, -10.0], dtype=float)
    vp.press_pos = QPoint(100, 100)
    vp.mouseReleaseEvent(_DummyMouseEvent(100, 100))

    assert vp.drag_mode is False
    assert (p1.x, p1.y, p1.z) == pytest.approx((300.0, 40.0, -10.0))
    assert (p2.x, p2.y, p2.z) == pytest.approx((500.0, 90.0, -10.0))
    assert (p3.x, p3.y, p3.z) == pytest.approx((500.0, 0.0, 0.0))

    # Одна отмена возвращает обе панели
    vp.undo_stack.undo()
    assert (p1.x, p1.y, p1.z) == pytest.approx((0.0, 0.0, 0.0))
    assert (p2.x, p2.y, p2.z) == pytest.approx((200.0, 50.0, 0.0))


def test_drag_mode_supports_whole_selected_block() -> None:
    """Если в дереве структуры выделен блок целиком (b.selected=True), G двигает все его панели."""
    cab = ParametricCabinet("Шкаф", width=600.0, height=720.0, depth=560.0, rebuild_on_init=True)
    cab.selected = True
    for p in cab.panels:
        p.selected = False

    vp = _FakeDragViewport([cab])
    vp.start_drag_mode()
    assert vp.drag_mode is True
    assert len(vp.drag_panels) == len(cab.panels)
    assert vp.drag_blocks == [cab]

    vp.drag_base_point = np.array([0.0, 0.0, 0.0], dtype=float)
    vp.drag_target_point = np.array([250.0, 0.0, 0.0], dtype=float)
    vp.drag_stage = 2
    vp.press_pos = QPoint(50, 50)
    vp.mouseReleaseEvent(_DummyMouseEvent(50, 50))

    assert cab.x == pytest.approx(250.0)
    assert min(p.x for p in cab.panels) == pytest.approx(250.0)


def test_target_magnetic_snap_excludes_all_dragged_panels() -> None:
    """Магнитная привязка при групповом перемещении игнорирует все перетаскиваемые панели."""
    blk = Block("Сцена")
    p1 = Panel("Тащим 1", 0.0, 0.0, 0.0, 100.0, 16.0, 100.0, rebuild=False)
    p2 = Panel("Тащим 2", 0.0, 0.0, 0.0, 100.0, 16.0, 100.0, rebuild=False)
    other = Panel("Опора", 0.0, 0.0, 0.0, 100.0, 16.0, 100.0, rebuild=False)
    p1.selected = True
    p2.selected = True
    blk.add_panel(p1)
    blk.add_panel(p2)
    blk.add_panel(other)

    vp = _FakeDragViewport([blk])
    # Орто-матрица: точка (0, 0, 0) проецируется в центр экрана (400, 300)
    pt, desc = vp._find_magnetic_snap_point(400, 300, exclude_panel=(p1, p2), base_radius=50.0)
    assert pt is not None
    assert "Опора" in desc

    # Если исключить все три панели — привязка ничего не вернёт
    pt_none, _ = vp._find_magnetic_snap_point(400, 300, exclude_panel=(p1, p2, other), base_radius=50.0)
    assert pt_none is None


def test_keyboard_arrows_move_multiple_selected_panels_and_merge_undo() -> None:
    """Стрелки на клавиатуре двигают все выделенные панели и объединяют шаги в Undo."""
    blk = Block("Модуль")
    p1 = Panel("Панель 1", 10.0, 20.0, 30.0, 100.0, 16.0, 100.0, rebuild=False)
    p2 = Panel("Панель 2", 110.0, 20.0, 30.0, 100.0, 16.0, 100.0, rebuild=False)
    p1.selected = True
    p2.selected = True
    blk.add_panel(p1)
    blk.add_panel(p2)

    vp = _FakeDragViewport([blk])
    vp.move_step = 25.0

    vp.keyPressEvent(_DummyKeyEvent(Qt.Key.Key_Right))
    vp.keyPressEvent(_DummyKeyEvent(Qt.Key.Key_Right))

    assert (p1.x, p1.y, p1.z) == pytest.approx((60.0, 20.0, 30.0))
    assert (p2.x, p2.y, p2.z) == pytest.approx((160.0, 20.0, 30.0))
    assert len(vp.undo_stack._undo) == 1

    vp.undo_stack.undo()
    assert (p1.x, p1.y, p1.z) == pytest.approx((10.0, 20.0, 30.0))
    assert (p2.x, p2.y, p2.z) == pytest.approx((110.0, 20.0, 30.0))
