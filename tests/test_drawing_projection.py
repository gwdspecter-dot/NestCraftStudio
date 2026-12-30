"""Тесты векторного 2D-проектора с HLR (cad/drawing_projection) и выносок (domain/drawing_callouts)."""

from __future__ import annotations

from cad.drawing_projection import project_panels_2d
from domain.drawing_callouts import build_assembly_sheet_plans, layout_callouts_2d
from models.cabinet import Block
from models.panel import Panel


def test_hlr_front_panel_occludes_back_panel_edges() -> None:
    """Передняя панель (Z+) должна перекрывать рёбра задней панели (Z-) при виде спереди."""
    back = Panel("Задняя", 100, 100, 0, 200, 200, 16, thickness_axis=2, rebuild=False)
    front = Panel("Передняя", 0, 0, 200, 400, 400, 16, thickness_axis=2, rebuild=False)

    proj = project_panels_2d(
        [(back, "b1"), (front, "b1")],
        rot_x_deg=0.0,
        rot_y_deg=0.0,
        compute_hlr=True,
    )
    back_segs = [s for s in proj.segments if s.panel_uid == back.uid]
    front_segs = [s for s in proj.segments if s.panel_uid == front.uid]

    assert back_segs, "У задней панели должны быть спроецированные рёбра"
    assert all(not s.visible for s in back_segs), "Все рёбра меньшей задней панели должны быть скрыты передней"
    assert any(s.visible for s in front_segs), "Передняя панель должна иметь видимые рёбра"
    assert proj.size_xyz_mm == (400.0, 400.0, 216.0)
    assert len(proj.overall_dims) >= 2


def test_callouts_layout_has_no_shelf_overlap() -> None:
    """Полки выносок на одной стороне не накладываются друг на друга."""
    # Все 6 якорей в одной точке справа — алгоритм обязан развести их по V
    targets = [(f"1.{i}", "part", 250.0, 100.0) for i in range(1, 7)]
    callouts = layout_callouts_2d(targets, (-300.0, -300.0, 300.0, 300.0))

    assert len(callouts) == 6
    right_vs = sorted(c.shelf_v for c in callouts if c.side == "right")
    assert len(right_vs) == 6
    for i in range(1, len(right_vs)):
        assert right_vs[i] - right_vs[i - 1] >= 13.9


def test_assembly_sheet_hierarchy_overview_block_and_subblock() -> None:
    """Иерархия листов: Общая схема -> Блок -> Вложенный подблок (ящик)."""
    cab = Block("Тумба", pos_num="1", drawing_view_angles=(20.0, -30.0))
    cab.add_panel(Panel("Боковина Л", 0, 0, 0, 16, 720, 560, pos_num="1.1", rebuild=False))
    cab.add_panel(Panel("Боковина П", 584, 0, 0, 16, 720, 560, pos_num="1.2", rebuild=False))

    drawer = Block("Ящик", pos_num="1.01", parent_uid=cab.uid, drawing_view_angles=(15.0, 25.0))
    drawer.add_panel(Panel("Дно ящика", 20, 100, 20, 540, 16, 500, pos_num="1.01.1", rebuild=False))

    sheets = build_assembly_sheet_plans([cab, drawer], project_name="Кухня", order_number="42")
    assert len(sheets) == 3
    assert sheets[0].is_overview is True
    assert sheets[1].block_uid == cab.uid
    assert sheets[1].rot_x_deg == 20.0 and sheets[1].rot_y_deg == -30.0
    # На листе тумбы должна быть выноска подблока «Ящик» с kind="subassembly"
    assert any(c.kind == "subassembly" and c.label == "1.01" for c in sheets[1].callouts)
    # Третий лист — сам подблок «Ящик» со своим ракурсом
    assert sheets[2].block_uid == drawer.uid
    assert sheets[2].rot_x_deg == 15.0 and sheets[2].rot_y_deg == 25.0
