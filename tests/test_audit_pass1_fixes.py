# -*- coding: utf-8 -*-
"""Регрессионные тесты Захода 1 по итогам аудита коммита 5a3e0a0 (H01–H05, H10).

- H01: на узкой планке (16×10×500, thickness_axis=X) кромка не уменьшает толщину плиты
  и не переворачивается при зеркалировании по оси толщины.
- H02: ручное отверстие, совпавшее координатами со стыковым, не исчезает при пересчёте.
- H03: при копировании и вставке целого блока `AssocRef` перенацеливается и сохраняется.
- H04: знаковые оси (`+X`/`-X`/`+Y`/`-Y`) дают те же результаты в `check_hole_groove_collision`,
  `check_holes_intersection_in_blocks` и `check_hole_edge_distance_in_blocks`, что и беззнаковые.
- H05: `_remap_holes` не превращает глухое отверстие 99/100 в сквозное 120 и корректно
  растягивает сквозное отверстие со знаковой осью `-X`.
- H10: частичный выход сверления за пределы плиты (`[10..22]` при `Z=16`) выявляется.
"""

from __future__ import annotations

import pytest

from app.clipboard import capture_selection, materialize, set_anchor
from cad.array_mirror import build_mirror_panel
from domain.assoc import AssocRef, apply_assoc_refs
from domain.hole_utils import extract_manual_holes
from domain.issues import (
    check_hole_edge_distance_in_blocks,
    check_holes_in_grooves_in_blocks,
    check_holes_intersection_in_blocks,
    check_scene_issues,
)
from domain.joint import JointRecord, apply_joints
from models.panel import Block, Panel, ParametricCabinet


def test_h01_narrow_strip_saw_dimensions_and_mirror_preserve_thickness() -> None:
    """H01: планка 16×10×500 с thickness_axis=0 (X) и кромкой top=2 → 16×8×500, зеркало X не меняет кромки."""
    strip = Panel(
        "Планка",
        0.0,
        0.0,
        0.0,
        16.0,
        10.0,
        500.0,
        thickness_axis=0,
        edges={"top": "edge_2", "bottom": "", "left": "", "right": ""},
        rebuild=False,
    )
    strip.edge_thicknesses = {"top": 2.0}

    saw_x, saw_y, saw_z = strip.get_saw_dimensions()
    assert saw_x == pytest.approx(16.0)
    assert saw_y == pytest.approx(8.0)
    assert saw_z == pytest.approx(500.0)

    mir_x = build_mirror_panel(strip, axis="X", mode="custom", custom_coord=100.0, rebuild=False)
    assert mir_x.edges["top"] == "edge_2"
    assert mir_x.edges["bottom"] == ""

    mir_y = build_mirror_panel(strip, axis="Y", mode="custom", custom_coord=100.0, rebuild=False)
    assert mir_y.edges["top"] == ""
    assert mir_y.edges["bottom"] == "edge_2"


def test_h02_manual_hole_coincident_with_joint_hole_survives_reapply() -> None:
    """H02: ручное отверстие, совпавшее со стыковым, не поглощается legacy-картой joint_hole_map."""
    blk = Block("Корпус")
    side = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 560.0, rebuild=False)
    shelf = Panel("Полка", 16.0, 300.0, 0.0, 568.0, 16.0, 560.0, rebuild=False)
    blk.add_panel(side)
    blk.add_panel(shelf)

    jr = JointRecord(panel_a_uid=side.uid, panel_b_uid=shelf.uid, preset_id="confirmat_3")
    blk.joints.append(jr)
    apply_joints(blk, rebuild_geometry=False)
    assert len(side.holes) == 3

    # Добавляем ручное отверстие с теми же 6 координатами, что и 1-е стыковое
    dup_manual = tuple(side.holes[0][:6])
    side.holes.append(dup_manual)
    assert len(side.holes) == 4
    assert len(extract_manual_holes(side)) == 1

    # После повторного apply_joints ручное отверстие не исчезает
    apply_joints(blk, rebuild_geometry=False)
    assert len(extract_manual_holes(side)) == 1

    # После удаления стыка и пересчёта ручное отверстие остаётся на детали
    blk.joints.clear()
    apply_joints(blk, rebuild_geometry=False)
    assert len(side.holes) == 1
    assert side.holes[0][:6] == dup_manual


def test_h03_clipboard_paste_whole_block_preserves_and_remaps_assoc_ref() -> None:
    """H03: копирование и вставка целого блока сохраняет AssocRef с перенацеленными UID."""
    blk = Block("Блок")
    target = Panel("Дно", 0.0, 0.0, 0.0, 100.0, 80.0, 16.0, thickness_axis=2, rebuild=False)
    source = Panel("Стойка", 0.0, 0.0, 16.0, 16.0, 80.0, 100.0, thickness_axis=0, rebuild=False)
    blk.add_panel(target)
    blk.add_panel(source)

    ref = AssocRef(
        target_uid=target.uid,
        source_uid=source.uid,
        source_face="Z-",
        params={"u": 40.0, "v": 40.0, "diameter": 4.0, "depth": 6.0},
        fixed=True,
        fixed_local=(40.0, 40.0, 0.0),
        fixed_axis="Z",
    )
    blk.assoc_refs.append(ref)
    apply_assoc_refs(blk, rebuild_geometry=False)
    assert len(target.holes) == 1

    blk.selected = True
    target.selected = True
    source.selected = True
    payload = capture_selection([blk])
    assert payload is not None
    assert payload.count_blocks == 1
    set_anchor(payload, 0.0, 0.0, 0.0)
    new_blocks = materialize(payload, (120.0, 0.0, 0.0))
    assert len(new_blocks) == 1
    pasted = new_blocks[0]

    assert len(pasted.assoc_refs) == 1
    pasted_ref = pasted.assoc_refs[0]
    pasted_uids = {p.uid for p in pasted.panels}
    assert pasted_ref.uid != ref.uid
    assert pasted_ref.target_uid in pasted_uids
    assert pasted_ref.source_uid in pasted_uids
    assert pasted_ref.target_uid != target.uid

    pasted_target = next(p for p in pasted.panels if p.uid == pasted_ref.target_uid)
    assert len(pasted_target.holes) == 1
    assert pasted_target.holes[0][6] == f"a:{pasted_ref.uid}"
    assert ref.uid not in pasted_target.assoc_hole_map


def test_h04_signed_axes_consistent_across_groove_intersection_and_edge_checks() -> None:
    """H04: знаковые оси +X/-X/+Y дают те же замечания, что и беззнаковые X/Y."""
    blk = Block("Блок")
    p = Panel("Плита", 0.0, 0.0, 0.0, 100.0, 80.0, 16.0, thickness_axis=2, rebuild=False)
    p.grooves = [(80.0, 35.0, 0.0, 5.0, 10.0, 10.0)]

    for hole in (
        (70.0, 40.0, 8.0, 2.0, 30.0, "X"),
        (70.0, 40.0, 8.0, 2.0, 30.0, "+X"),
        (100.0, 40.0, 8.0, 2.0, 30.0, "-X"),
    ):
        assert p.check_hole_groove_collision(hole) is True
        p.holes = [hole]
        blk.panels = [p]
        assert len(check_holes_in_grooves_in_blocks([blk])) == 1

    # Пересечение двух отверстий со знаковой осью -X и Z
    p.grooves = []
    p.holes = [
        (100.0, 40.0, 8.0, 2.0, 30.0, "-X"),
        (80.0, 40.0, 0.0, 2.0, 12.0, "Z"),
    ]
    assert len(check_holes_intersection_in_blocks([blk])) == 1

    # Расстояние до кромки для +Y совпадает с Y (нет ложного hole_near_edge)
    p.holes = [(50.0, 0.0, 8.0, 2.0, 20.0, "+Y")]
    assert check_hole_edge_distance_in_blocks([blk]) == []


def test_h05_remap_holes_preserves_blind_hole_and_stretches_signed_through_hole() -> None:
    """H05: глухое отверстие 99/100 не становится 120; сквозное 100 по -X становится 120."""
    holes = [
        (0.0, 40.0, 8.0, 2.0, 99.0, "X"),     # глухое (стенка 1 мм) → остаётся 99
        (100.0, 60.0, 8.0, 2.0, 100.0, "-X"),  # сквозное по -X → становится 120
    ]
    remapped = ParametricCabinet._remap_holes(holes, 100.0, 80.0, 16.0, 120.0, 80.0, 16.0)
    assert remapped[0][4] == pytest.approx(99.0)
    assert remapped[1][0] == pytest.approx(120.0)
    assert remapped[1][4] == pytest.approx(120.0)


def test_h10_partial_hole_protrusion_is_detected() -> None:
    """H10: отверстие [10..22] в плите Z=16 (выход на 6 мм) фиксируется как hole_out_of_bounds."""
    blk = Block("Блок")
    p = Panel("Плита", 0.0, 0.0, 0.0, 100.0, 80.0, 16.0, thickness_axis=2, rebuild=False)
    p.holes = [(50.0, 40.0, 10.0, 2.0, 12.0, "Z")]
    blk.add_panel(p)

    issues = check_scene_issues([blk], include_collisions=False)
    assert any(iss.code == "hole_out_of_bounds" for iss in issues)
