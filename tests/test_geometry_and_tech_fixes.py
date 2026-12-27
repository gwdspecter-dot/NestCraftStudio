# -*- coding: utf-8 -*-
"""Регрессионные тесты Пакета Б (C4, H1, NC-02, F1, NC-01, F7).

- C4: `ResizePanelCommand` пересчитывает ручные отверстия при смене габаритов и точно
  восстанавливает их при Undo; отверстия за пределами детали ловятся в `domain/issues.py`.
- H1: `domain/issues.py` ловит отверстия глубже толщины/габарита плиты и превышение лимитов
  `max_drill_depth_face` / `max_drill_depth_edge` из каталога материалов.
- NC-02: персистентные драйверы запрещают прямую самоссылку (`width = w + 10`) и
  не накапливают изменение при повторном `apply_panel_drivers`.
- F1: `build_mirror_panel` отражает составной поворот `rx/ry/rz` через `M @ R @ M`,
  сохраняя точное зеркало мировых вершин панели.
- NC-01: `_find_joint_obb` использует полный 15-осевой SAT (включая 9 перекрёстных осей)
  и не даёт ложных контактов на разделённых повёрнутых панелях.
- F7: неизвестный `preset_id` в `JointRecord` помечается `unknown_preset=True` и
  попадает в замечания `check_broken_joints_in_blocks`.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from app.undo_panel_cmds import ResizePanelCommand
from cad.array_mirror import build_mirror_panel
from domain import ports as domain_ports
from domain.drivers import apply_panel_drivers, driver_has_self_reference, set_driver
from domain.issues import check_broken_joints_in_blocks, check_scene_issues
from domain.joint_geom import find_joint
from domain.joint_records import JointRecord
from models.panel import Block, Panel


def test_resize_panel_command_remaps_manual_holes_and_restores_on_undo() -> None:
    """C4: ResizePanelCommand(568 -> 400) переносит ручное отверстие у правого края и откатывает."""
    p = Panel("Полка", 0.0, 0.0, 0.0, 568.0, 16.0, 500.0, thickness_axis=1, rebuild=False)
    # Отверстие в 20 мм от правого края (x=548)
    p.holes = [(548.0, 0.0, 100.0, 4.0, 12.0, "Y")]

    cmd = ResizePanelCommand(
        p,
        old_box=(0.0, 0.0, 0.0, 568.0, 16.0, 500.0),
        new_box=(0.0, 0.0, 0.0, 400.0, 16.0, 500.0),
    )
    cmd.redo()

    assert p.width == pytest.approx(400.0)
    assert len(p.holes) == 1
    assert p.holes[0][0] == pytest.approx(380.0, abs=1e-4)  # 400 - 20 = 380, внутри детали

    cmd.undo()
    assert p.width == pytest.approx(568.0)
    assert p.holes[0][0] == pytest.approx(548.0, abs=1e-4)


def test_issues_detect_hole_out_of_bounds_and_depth_exceeding_panel() -> None:
    """C4 + H1: отверстие за пределами детали и глухое отверстие 25 мм в плите 16 мм дают error."""
    blk = Block("Блок")
    p = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, thickness_axis=0, rebuild=False)
    p.holes = [
        (0.0, 800.0, 100.0, 4.0, 12.0, "X"),  # y=800 > height=720 → out of bounds
        (0.0, 100.0, 100.0, 4.0, 25.0, "X"),  # depth=25 > width=16 → exceeds panel
    ]
    blk.add_panel(p)

    issues = check_scene_issues([blk], include_collisions=False)
    codes = {iss.code for iss in issues}
    assert "hole_out_of_bounds" in codes
    assert "hole_depth_exceeds_panel" in codes


def test_issues_detect_material_drill_depth_limits_face_and_edge(monkeypatch) -> None:
    """H1: лимиты max_drill_depth_face / max_drill_depth_edge материала проверяются в issues."""
    fake_mat = SimpleNamespace(
        id="mat_test_16",
        name="Тест ЛДСП 16",
        thickness=16.0,
        max_drill_depth_face=13.0,
        max_drill_depth_edge=34.0,
    )
    fake_catalog = SimpleNamespace(
        get_material=lambda mid: fake_mat if mid == "mat_test_16" else None,
        get_edge=lambda _eid: None,
    )
    monkeypatch.setattr(domain_ports, "_catalog_provider", lambda _auto: fake_catalog)

    blk = Block("Блок")
    p = Panel(
        "Боковина",
        0.0,
        0.0,
        0.0,
        16.0,
        720.0,
        500.0,
        thickness_axis=0,
        rebuild=False,
    )
    p.material_id = "mat_test_16"
    p.holes = [
        (0.0, 100.0, 100.0, 4.0, 14.5, "X"),  # глухое в пласть 14.5 > 13.0 → warning
        (8.0, 0.0, 100.0, 4.0, 40.0, "Y"),    # в торец 40.0 > 34.0 → warning
        (0.0, 200.0, 100.0, 4.0, 16.0, "X"),  # сквозное в пласть 16.0 == thickness → OK
    ]
    blk.add_panel(p)

    issues = check_scene_issues([blk], include_collisions=False)
    limit_issues = [iss for iss in issues if iss.code == "hole_depth_exceeds_material_limit"]
    assert len(limit_issues) == 2


def test_drivers_reject_self_reference_and_do_not_accumulate() -> None:
    """NC-02: драйвер не может ссылаться на своё свойство и не накапливает 100 -> 110 -> 120."""
    assert driver_has_self_reference("width", "w + 10") is True
    assert driver_has_self_reference("width", "cur + 10") is True
    assert driver_has_self_reference("width", "cw - 2*ct") is False

    p = Panel("Полка", 0.0, 0.0, 0.0, 100.0, 16.0, 500.0, rebuild=False)
    with pytest.raises(ValueError):
        set_driver(p, "width", "w + 10")

    # Даже если самоссылка попала из старого файла напрямую в dict, apply_panel_drivers не накапливает её
    p.drivers["width"] = "w + 10"
    changed_1 = apply_panel_drivers(p)
    changed_2 = apply_panel_drivers(p)
    assert changed_1 == []
    assert changed_2 == []
    assert p.width == pytest.approx(100.0)


def test_build_mirror_panel_preserves_compound_rotation_geometry() -> None:
    """F1: зеркалирование панели с составным поворотом (rx=30, ry=20, rz=10) даёт точное зеркало вершин."""
    src = Panel(
        "Наклонная",
        100.0,
        50.0,
        20.0,
        600.0,
        720.0,
        16.0,
        rx=30.0,
        ry=20.0,
        rz=10.0,
        rebuild=False,
    )
    plane_x = 0.0
    mir = build_mirror_panel(src, axis="X", mode="custom", custom_coord=plane_x, rebuild=False)

    # Множество 8 мировых вершин зеркальной панели должно совпадать с отражением вершин оригинала по X=0
    src_corners = np.asarray(src.world_corners(), dtype=float)
    expected_corners = src_corners.copy()
    expected_corners[:, 0] = 2.0 * plane_x - expected_corners[:, 0]

    mir_corners = np.asarray(mir.world_corners(), dtype=float)
    # Сравниваем как неупорядоченные множества вершин
    for pt in expected_corners:
        dists = np.linalg.norm(mir_corners - pt, axis=1)
        assert float(np.min(dists)) < 1e-3, f"Отражённая вершина {pt} не совпала с {mir_corners}"


def test_obb_joint_sat_rejects_separated_rotated_panels() -> None:
    """NC-01: две повёрнутые панели, разделённые по перекрёстной/диагональной оси, не дают ложного стыка."""
    # Две тонкие панели в одной плоскости Z=0..16, повёрнутые на 45° и 0°,
    # сдвинутые так, чтобы их проекции на оси A и B пересекались, но сами прямоугольники не касались.
    # Проверяем именно 15-осевой SAT: для двух скрещивающихся брусков в 3D (поворот по разным осям),
    # у которых 6 базовых осей перекрываются, но cross(ua[i], ub[j]) их разделяет.
    a = Panel("Брус A", 0.0, 0.0, 0.0, 200.0, 20.0, 20.0, rx=0.0, ry=0.0, rz=45.0, rebuild=False)
    b = Panel("Брус B", 0.0, 0.0, 30.0, 200.0, 20.0, 20.0, rx=45.0, ry=0.0, rz=-45.0, rebuild=False)
    assert find_joint(a, b, tol=2.5) is None


def test_joint_record_flags_unknown_preset_and_reports_issue() -> None:
    """F7: неизвестный preset_id помечается unknown_preset=True и выводится в замечаниях."""
    blk = Block("Корпус")
    pa = Panel("Стойка", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, rebuild=False)
    pb = Panel("Полка", 16.0, 300.0, 0.0, 568.0, 16.0, 500.0, rebuild=False)
    blk.add_panel(pa)
    blk.add_panel(pb)

    jr = JointRecord(panel_a_uid=pa.uid, panel_b_uid=pb.uid, preset_id="nonexistent_preset_xyz")
    assert jr.unknown_preset is True
    blk.joints.append(jr)

    issues = check_broken_joints_in_blocks([blk])
    assert any(iss.code == "joint_unknown_preset" for iss in issues)


def test_mirror_panel_edges_matches_saw_dimensions_axes() -> None:
    """C3: отражение кромок согласовано с осями длины/ширины из Panel.get_saw_dimensions()."""
    # Вертикальная боковина 16×720×560: length_axis=Y (left/right), width_axis=Z (top/bottom), thickness=X
    side = Panel(
        "Боковина",
        0.0,
        0.0,
        0.0,
        16.0,
        720.0,
        560.0,
        edges={"left": "L", "right": "R", "top": "T", "bottom": "B"},
        rebuild=False,
    )
    mir_x = build_mirror_panel(side, axis="X", mode="custom", custom_coord=300.0, rebuild=False)
    assert mir_x.edges == {"left": "L", "right": "R", "top": "T", "bottom": "B"}

    mir_y = build_mirror_panel(side, axis="Y", mode="custom", custom_coord=360.0, rebuild=False)
    assert mir_y.edges == {"left": "R", "right": "L", "top": "T", "bottom": "B"}

    mir_z = build_mirror_panel(side, axis="Z", mode="custom", custom_coord=280.0, rebuild=False)
    assert mir_z.edges == {"left": "L", "right": "R", "top": "B", "bottom": "T"}

    # Горизонтальная полка 600×16×500: length_axis=X (left/right), width_axis=Z (top/bottom), thickness=Y
    shelf = Panel(
        "Полка",
        0.0,
        0.0,
        0.0,
        600.0,
        16.0,
        500.0,
        edges={"left": "L", "right": "R", "top": "T", "bottom": "B"},
        rebuild=False,
    )
    assert build_mirror_panel(shelf, axis="X", mode="custom", custom_coord=300.0, rebuild=False).edges == {
        "left": "R",
        "right": "L",
        "top": "T",
        "bottom": "B",
    }
    assert build_mirror_panel(shelf, axis="Y", mode="custom", custom_coord=100.0, rebuild=False).edges == {
        "left": "L",
        "right": "R",
        "top": "T",
        "bottom": "B",
    }
    assert build_mirror_panel(shelf, axis="Z", mode="custom", custom_coord=250.0, rebuild=False).edges == {
        "left": "L",
        "right": "R",
        "top": "B",
        "bottom": "T",
    }
