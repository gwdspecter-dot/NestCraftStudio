"""Тесты для инструмента «Резиновая нить» (Stretch) и управления видимостью панелей."""

from __future__ import annotations

import pytest

from app.undo import StretchPanelsCommand, UndoStack
from domain.joint import JointRecord, apply_joints_in_blocks
from domain.stretch import (
    DEFAULT_MIN_STRETCH_SIZE_MM,
    apply_ortho_snap,
    build_stretch_plan,
    compute_stretched_box,
)
from domain.visibility import (
    count_hidden_panels,
    hide_selected_panels,
    hide_unselected_panels,
    show_all_hidden_panels,
    show_panels,
)
from models.panel import Block, Panel, bind_scene_blocks


def _make_panel(
    name: str,
    x: float,
    y: float,
    z: float,
    w: float,
    h: float,
    d: float,
    *,
    tax: int | None = None,
    rx: float = 0.0,
    ry: float = 0.0,
    rz: float = 0.0,
) -> Panel:
    return Panel(
        name=name,
        x=x,
        y=y,
        z=z,
        width=w,
        height=h,
        depth=d,
        thickness_axis=tax,
        rx=rx,
        ry=ry,
        rz=rz,
        rebuild=False,
    )


def _make_block(name: str, panels: list[Panel]) -> Block:
    blk = Block(name)
    for p in panels:
        blk.add_panel(p)
    return blk


def _make_cabinet_scene() -> tuple[list[Block], dict[str, Panel]]:
    """Собирает простой шкаф 800×2000×500 (ЛДСП 16 мм) для тестов Stretch и видимости."""
    left = _make_panel("Боковина левая", 0, 0, 0, 16, 2000, 500, tax=0)
    right = _make_panel("Боковина правая", 784, 0, 0, 16, 2000, 500, tax=0)
    bottom = _make_panel("Дно", 16, 0, 0, 768, 16, 500, tax=1)
    top = _make_panel("Крышка", 16, 1984, 0, 768, 16, 500, tax=1)
    shelf = _make_panel("Полка", 16, 1000, 0, 768, 16, 500, tax=1)
    block = _make_block("Шкаф", [left, right, bottom, top, shelf])
    blocks = [block]
    bind_scene_blocks(blocks)
    return blocks, {
        "left": left,
        "right": right,
        "bottom": bottom,
        "top": top,
        "shelf": shelf,
    }


# ── Тесты видимости панелей ────────────────────────────────────────────────


def test_hide_selected_and_show_all() -> None:
    blocks, p = _make_cabinet_scene()
    p["left"].selected = True
    p["top"].selected = True

    hidden = hide_selected_panels(blocks)
    assert len(hidden) == 2
    assert p["left"].visible is False
    assert p["top"].visible is False
    assert p["left"].selected is False
    assert p["top"].selected is False
    assert p["right"].visible is True
    assert count_hidden_panels(blocks) == 2

    shown = show_all_hidden_panels(blocks)
    assert len(shown) == 2
    assert count_hidden_panels(blocks) == 0
    assert all(panel.visible for panel in p.values())


def test_hide_unselected_keeps_only_selected() -> None:
    blocks, p = _make_cabinet_scene()
    p["shelf"].selected = True

    hidden = hide_unselected_panels(blocks)
    assert len(hidden) == 4
    assert p["shelf"].visible is True
    assert p["shelf"].selected is True
    assert p["left"].visible is False
    assert p["right"].visible is False
    assert p["top"].visible is False
    assert p["bottom"].visible is False

    # Показываем одну конкретную панель
    restored = show_panels([p["top"]])
    assert len(restored) == 1
    assert p["top"].visible is True
    assert count_hidden_panels(blocks) == 3


def test_hide_unselected_noop_when_nothing_selected() -> None:
    blocks, _p = _make_cabinet_scene()
    hidden = hide_unselected_panels(blocks)
    assert hidden == []
    assert count_hidden_panels(blocks) == 0


def test_hide_selected_whole_block() -> None:
    blocks, p = _make_cabinet_scene()
    blocks[0].selected = True

    hidden = hide_selected_panels(blocks)
    assert len(hidden) == 5
    assert blocks[0].selected is False
    assert count_hidden_panels(blocks) == 5
    assert all(not panel.visible for panel in p.values())


# ── Тесты «Резиновой нити» (Stretch) ───────────────────────────────────────


def test_stretch_cabinet_width_with_joints_and_undo_redo() -> None:
    """Расширение правой секции шкафа на +150 мм: удлинение горизонталей, сдвиг боковины, стыки, Undo/Redo."""
    blocks, p = _make_cabinet_scene()

    # Ставим стык между крышкой и правой боковиной
    jr = JointRecord(
        panel_a_uid=p["top"].uid,
        panel_b_uid=p["right"].uid,
        preset_id="confirmat_2",
        params={"count": 2, "margin": 50.0},
    )
    blocks[0].joints.append(jr)
    apply_joints_in_blocks(blocks)
    orig_top_holes = list(p["top"].holes)
    orig_right_holes = list(p["right"].holes)
    assert len(orig_top_holes) >= 2
    assert len(orig_right_holes) >= 2

    # Рамка выделяет правую часть шкафа (x >= 500)
    plan = build_stretch_plan(blocks, lambda wx, _wy, _wz: wx >= 500.0)
    assert plan.move_count == 1  # правая боковина
    assert plan.stretch_count == 3  # дно, крышка, полка
    by_uid = {it.panel.uid: it for it in plan.items}
    assert p["left"].uid not in by_uid
    assert by_uid[p["right"].uid].mode == "move"
    assert by_uid[p["top"].uid].mode == "stretch"
    assert by_uid[p["top"].uid].axis_modes[0] == "stretch_max"

    stack = UndoStack()
    cmd = StretchPanelsCommand(plan, (150.0, 0.0, 0.0))
    assert cmd.has_changes()
    stack.push(cmd, execute=True)

    # Проверяем новые координаты и габариты
    assert p["left"].x == pytest.approx(0.0)
    assert p["right"].x == pytest.approx(934.0)
    assert p["right"].width == pytest.approx(16.0)
    for name in ("bottom", "top", "shelf"):
        assert p[name].x == pytest.approx(16.0)
        assert p[name].width == pytest.approx(918.0)
        assert p[name].height == pytest.approx(16.0)  # толщина не изменилась

    # Стык между крышкой и правой боковиной не разорвался, отверстия пересчитаны
    assert not any(
        getattr(iss, "code", "") == "joint_broken"
        for iss in (getattr(p["top"], "fastener_issues", []) + getattr(p["right"], "fastener_issues", []))
    )
    assert len(p["top"].holes) == len(orig_top_holes)
    assert len(p["right"].holes) == len(orig_right_holes)
    # Локальный X отверстий на правом торце крышки вырос на +150 мм
    assert max(h[0] for h in p["top"].holes) == pytest.approx(
        max(h[0] for h in orig_top_holes) + 150.0, abs=0.5
    )

    # Undo возвращает всё точно назад
    assert stack.undo() is not None
    assert p["right"].x == pytest.approx(784.0)
    assert p["top"].width == pytest.approx(768.0)
    assert max(h[0] for h in p["top"].holes) == pytest.approx(
        max(h[0] for h in orig_top_holes), abs=0.5
    )

    # Redo снова применяет +150 мм
    assert stack.redo() is not None
    assert p["right"].x == pytest.approx(934.0)
    assert p["top"].width == pytest.approx(918.0)


def test_stretch_height_and_depth() -> None:
    """Растяжение шкафа вверх (+200 мм по Y) и в глубину (+100 мм по Z)."""
    blocks, p = _make_cabinet_scene()

    # Верхняя рамка (y >= 1500): крышка переносится, обе боковины растягиваются вверх
    plan_y = build_stretch_plan(blocks, lambda _wx, wy, _wz: wy >= 1500.0)
    assert plan_y.move_count == 1
    assert plan_y.stretch_count == 2
    StretchPanelsCommand(plan_y, (0.0, 200.0, 0.0)).redo()
    assert p["top"].y == pytest.approx(2184.0)
    assert p["left"].height == pytest.approx(2200.0)
    assert p["right"].height == pytest.approx(2200.0)
    assert p["shelf"].y == pytest.approx(1000.0)  # вне рамки — на месте

    # Передняя рамка (z >= 400): все 5 панелей удлиняются по глубине на +100 мм
    plan_z = build_stretch_plan(blocks, lambda _wx, _wy, wz: wz >= 400.0)
    assert plan_z.stretch_count == 5
    StretchPanelsCommand(plan_z, (0.0, 0.0, 100.0)).redo()
    for panel in p.values():
        assert panel.depth == pytest.approx(600.0)


def test_stretch_min_edge_and_clamp_minimum_size() -> None:
    """Растяжение за левый торец (stretch_min) и защита минимального габарита при сжатии."""
    panel = _make_panel("Крышка", 100, 0, 0, 200, 16, 400, tax=1)
    blocks = [_make_block("B", [panel])]
    bind_scene_blocks(blocks)

    # Захватываем левый край (x <= 150)
    plan = build_stretch_plan(blocks, lambda wx, _wy, _wz: wx <= 150.0)
    assert len(plan.items) == 1
    assert plan.items[0].axis_modes[0] == "stretch_min"

    # Тянем левый край влево на -50 мм -> x=50, width=250
    box_expand = compute_stretched_box(plan.items[0], (-50.0, 0.0, 0.0))
    assert box_expand[0] == pytest.approx(50.0)
    assert box_expand[3] == pytest.approx(250.0)

    # Слишком сильное сжатие вправо (+500 мм) зажимается на DEFAULT_MIN_STRETCH_SIZE_MM
    box_clamped = compute_stretched_box(plan.items[0], (500.0, 0.0, 0.0))
    assert box_clamped[3] == pytest.approx(DEFAULT_MIN_STRETCH_SIZE_MM)
    # Правый торец (100 + 200 = 300) остаётся неподвижным
    assert box_clamped[0] + box_clamped[3] == pytest.approx(300.0)


def test_stretch_preserves_and_remaps_manual_holes() -> None:
    """Ручные отверстия у растягиваемого края переезжают с краем, у неподвижного — остаются на месте."""
    panel = _make_panel("Полка", 0, 0, 0, 600, 16, 400, tax=1)
    # Левое отверстие (x=37) и правое отверстие (x=563, отступ 37 мм от правого края)
    panel.holes = [
        (37.0, 8.0, 200.0, 2.5, 12.0, "Y"),
        (563.0, 8.0, 200.0, 2.5, 12.0, "Y"),
    ]
    blocks = [_make_block("B", [panel])]
    bind_scene_blocks(blocks)

    plan = build_stretch_plan(blocks, lambda wx, _wy, _wz: wx >= 400.0)
    cmd = StretchPanelsCommand(plan, (100.0, 0.0, 0.0))
    cmd.redo()

    assert panel.width == pytest.approx(700.0)
    xs = sorted(h[0] for h in panel.holes)
    assert xs[0] == pytest.approx(37.0)
    assert xs[1] == pytest.approx(663.0)  # 700 - 37

    cmd.undo()
    assert panel.width == pytest.approx(600.0)
    xs_undo = sorted(h[0] for h in panel.holes)
    assert xs_undo[0] == pytest.approx(37.0)
    assert xs_undo[1] == pytest.approx(563.0)


def test_stretch_skips_hidden_panels_and_preserves_thickness_axis() -> None:
    """Скрытые панели не затрагиваются «Резиновой нитью», а толщина материала не растягивается."""
    blocks, p = _make_cabinet_scene()
    p["shelf"].visible = False

    # Рамка захватывает правую часть (включая середину правой боковины по толщине X=792)
    plan = build_stretch_plan(blocks, lambda wx, _wy, _wz: wx >= 790.0)
    uids = {it.panel.uid for it in plan.items}
    assert p["shelf"].uid not in uids  # скрытая полка пропущена
    assert p["right"].uid in uids

    # У правой боковины ось толщины X=0: она должна сдвигаться, а не растягиваться по толщине
    right_item = next(it for it in plan.items if it.panel is p["right"])
    assert right_item.axis_modes[0] == "move"
    new_box = compute_stretched_box(right_item, (100.0, 0.0, 0.0))
    assert new_box[3] == pytest.approx(16.0)
    assert new_box[0] == pytest.approx(884.0)


def test_stretch_rotated_panel() -> None:
    """Повёрнутая на 90° вокруг Z панель корректно растягивается вдоль своей локальной оси."""
    # Панель 400×16×300 (thickness_axis=1), повёрнутая на rz=90° вокруг центра (200, 8, 150)
    # В мире её длина 400 идёт вдоль оси Y (от y=-192 до y=+208)
    panel = _make_panel("Наклонная", 0, 0, 0, 400, 16, 300, tax=1, rz=90.0)
    blocks = [_make_block("B", [panel])]
    bind_scene_blocks(blocks)

    # Захватываем верхний торец в мире (wy > 100)
    plan = build_stretch_plan(blocks, lambda _wx, wy, _wz: wy > 100.0)
    assert len(plan.items) == 1
    assert plan.items[0].mode == "stretch"

    cmd = StretchPanelsCommand(plan, (0.0, 100.0, 0.0))
    cmd.redo()
    assert panel.width == pytest.approx(500.0)
    assert panel.height == pytest.approx(16.0)  # толщина сохранена
    assert panel.rz == pytest.approx(90.0)


def test_apply_ortho_snap_aligns_near_axes_and_keeps_diagonal() -> None:
    """Орто-прилипание обнуляет малую паразитную компоненту в пределах ±12° и не мешает диагонали."""
    # Почти по X (отклонение ~5.7°): Y и Z обнуляются
    assert apply_ortho_snap((100.0, 10.0, 0.0)) == pytest.approx((100.0, 0.0, 0.0))
    # Почти по Y: X обнуляется
    assert apply_ortho_snap((-5.0, -200.0, 2.0)) == pytest.approx((0.0, -200.0, 0.0))
    # Явная диагональ 45°: обе компоненты сохраняются
    assert apply_ortho_snap((100.0, 100.0, 0.0)) == pytest.approx((100.0, 100.0, 0.0))
    # Нулевой вектор
    assert apply_ortho_snap((0.0, 0.0, 0.0)) == (0.0, 0.0, 0.0)
