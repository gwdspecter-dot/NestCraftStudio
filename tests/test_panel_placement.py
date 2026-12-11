"""Тесты чистой геометрии и параметров интерактивной постановки панелей (Этап 1)."""

from __future__ import annotations

import math

from domain.panel_placement import (
    MIN_PANEL_SPAN_MM,
    PanelPlacementConfig,
    compute_stamp_panel_box,
    compute_two_point_panel_box,
    cycle_stamp_anchor,
    cycle_thickness_side,
    default_panel_name,
    default_span_dims_from_bounding_frame,
    format_panel_display_name,
    intersect_ray_axis_plane,
    stamp_anchor_label,
    thickness_axis_for_type,
    thickness_side_label,
)
from models.bounding_frame import BoundingFrame


def test_config_normalization_and_clone() -> None:
    cfg = PanelPlacementConfig(
        panel_type="UNKNOWN",
        mode="INVALID",
        name="  ",
        thickness_mm=-5.0,
        thickness_side="weird",
        stamp_dim1_mm=2.0,
        stamp_dim2_mm=float("nan"),
        stamp_anchor="bad",
    )
    assert cfg.panel_type == "vertical"
    assert cfg.mode == "two_point"
    assert cfg.thickness_side == "positive"
    assert cfg.stamp_anchor == "min"
    assert cfg.thickness_mm == 1.0
    assert cfg.stamp_dim1_mm == MIN_PANEL_SPAN_MM
    assert cfg.stamp_dim2_mm == 560.0
    assert cfg.effective_base_name() == default_panel_name("vertical")

    cloned = cfg.clone()
    cloned.panel_type = "horizontal"
    assert cfg.panel_type == "vertical"


def test_two_point_vertical_thickness_sides_and_reverse_order() -> None:
    base_cfg = PanelPlacementConfig(panel_type="vertical", thickness_mm=16.0, thickness_side="positive")
    # Точки переданы в обратном порядке (p2 < p1 по Y и Z)
    box_pos = compute_two_point_panel_box((100.0, 820.0, 560.0), (100.0, 100.0, 0.0), base_cfg)
    assert box_pos.valid is True
    assert box_pos.thickness_axis == 0
    assert (box_pos.x, box_pos.y, box_pos.z) == (100.0, 100.0, 0.0)
    assert (box_pos.width, box_pos.height, box_pos.depth) == (16.0, 720.0, 560.0)

    cfg_center = PanelPlacementConfig(panel_type="vertical", thickness_mm=16.0, thickness_side="center")
    box_center = compute_two_point_panel_box((100.0, 0.0, 0.0), (100.0, 720.0, 560.0), cfg_center)
    assert box_center.x == 92.0
    assert box_center.width == 16.0

    cfg_neg = PanelPlacementConfig(panel_type="vertical", thickness_mm=16.0, thickness_side="negative")
    box_neg = compute_two_point_panel_box((100.0, 0.0, 0.0), (100.0, 720.0, 560.0), cfg_neg)
    assert box_neg.x == 84.0
    assert box_neg.width == 16.0


def test_two_point_horizontal_and_frontal_axes() -> None:
    cfg_h = PanelPlacementConfig(panel_type="horizontal", thickness_mm=18.0, thickness_side="negative")
    box_h = compute_two_point_panel_box((16.0, 400.0, 0.0), (584.0, 400.0, 520.0), cfg_h)
    assert box_h.valid is True
    assert box_h.thickness_axis == 1
    assert (box_h.x, box_h.y, box_h.z) == (16.0, 382.0, 0.0)
    assert (box_h.width, box_h.height, box_h.depth) == (568.0, 18.0, 520.0)

    cfg_f = PanelPlacementConfig(panel_type="frontal", thickness_mm=19.0, thickness_side="positive")
    box_f = compute_two_point_panel_box((0.0, 100.0, 560.0), (596.0, 816.0, 560.0), cfg_f)
    assert box_f.valid is True
    assert box_f.thickness_axis == 2
    assert (box_f.x, box_f.y, box_f.z) == (0.0, 100.0, 560.0)
    assert (box_f.width, box_f.height, box_f.depth) == (596.0, 716.0, 19.0)


def test_two_point_rejects_too_small_span() -> None:
    cfg = PanelPlacementConfig(panel_type="horizontal", thickness_mm=16.0)
    box = compute_two_point_panel_box((0.0, 200.0, 0.0), (5.0, 200.0, 500.0), cfg)
    assert box.valid is False
    assert box.reason


def test_two_point_ortho_2d_view_uses_fallback_depth() -> None:
    """В 2D-виде спереди (нормаль Z=2) полка и боковина автоматически берут глубину по умолчанию."""
    cfg_shelf = PanelPlacementConfig(
        panel_type="horizontal",
        thickness_mm=16.0,
        stamp_dim1_mm=600.0,
        stamp_dim2_mm=540.0,
    )
    box_shelf = compute_two_point_panel_box(
        (16.0, 350.0, 0.0),
        (584.0, 350.0, 0.0),
        cfg_shelf,
        ortho_normal_axis=2,
    )
    assert box_shelf.valid is True
    assert (box_shelf.x, box_shelf.y, box_shelf.z) == (16.0, 350.0, 0.0)
    assert (box_shelf.width, box_shelf.height, box_shelf.depth) == (568.0, 16.0, 540.0)

    cfg_side = PanelPlacementConfig(
        panel_type="vertical",
        thickness_mm=16.0,
        stamp_dim1_mm=720.0,
        stamp_dim2_mm=500.0,
    )
    box_side = compute_two_point_panel_box(
        (0.0, 100.0, 20.0),
        (0.0, 820.0, 20.0),
        cfg_side,
        ortho_normal_axis=2,
    )
    assert box_side.valid is True
    assert (box_side.x, box_side.y, box_side.z) == (0.0, 100.0, 20.0)
    assert (box_side.width, box_side.height, box_side.depth) == (16.0, 720.0, 500.0)


def test_stamp_mode_anchors_and_thickness_sides() -> None:
    cfg_min = PanelPlacementConfig(
        panel_type="horizontal",
        mode="stamp",
        thickness_mm=16.0,
        thickness_side="positive",
        stamp_dim1_mm=600.0,
        stamp_dim2_mm=500.0,
        stamp_anchor="min",
    )
    b_min = compute_stamp_panel_box((100.0, 200.0, 50.0), cfg_min)
    assert b_min.valid is True
    assert (b_min.x, b_min.y, b_min.z) == (100.0, 200.0, 50.0)
    assert (b_min.width, b_min.height, b_min.depth) == (600.0, 16.0, 500.0)

    cfg_center = cfg_min.clone()
    cfg_center.stamp_anchor = "center"
    cfg_center.thickness_side = "center"
    b_center = compute_stamp_panel_box((400.0, 200.0, 300.0), cfg_center)
    assert (b_center.x, b_center.y, b_center.z) == (100.0, 192.0, 50.0)
    assert (b_center.width, b_center.height, b_center.depth) == (600.0, 16.0, 500.0)

    cfg_max = cfg_min.clone()
    cfg_max.stamp_anchor = "max"
    cfg_max.thickness_side = "negative"
    b_max = compute_stamp_panel_box((700.0, 200.0, 550.0), cfg_max)
    assert (b_max.x, b_max.y, b_max.z) == (100.0, 184.0, 50.0)
    assert (b_max.width, b_max.height, b_max.depth) == (600.0, 16.0, 500.0)

    # Углы max_min (право-зад) и min_max (лево-перед) для горизонтальной панели
    cfg_max_min = cfg_min.clone()
    cfg_max_min.stamp_anchor = "max_min"
    b_max_min = compute_stamp_panel_box((700.0, 200.0, 50.0), cfg_max_min)
    assert (b_max_min.x, b_max_min.y, b_max_min.z) == (100.0, 200.0, 50.0)
    assert (b_max_min.width, b_max_min.height, b_max_min.depth) == (600.0, 16.0, 500.0)

    cfg_min_max = cfg_min.clone()
    cfg_min_max.stamp_anchor = "min_max"
    b_min_max = compute_stamp_panel_box((100.0, 200.0, 550.0), cfg_min_max)
    assert (b_min_max.x, b_min_max.y, b_min_max.z) == (100.0, 200.0, 50.0)
    assert (b_min_max.width, b_min_max.height, b_min_max.depth) == (600.0, 16.0, 500.0)


def test_cycle_helpers_and_labels() -> None:
    assert cycle_thickness_side("positive") == "center"
    assert cycle_thickness_side("center") == "negative"
    assert cycle_thickness_side("negative") == "positive"
    assert cycle_thickness_side("positive", step=-1) == "negative"

    # 4 угла по часовой стрелке + центр плоскости
    assert cycle_stamp_anchor("min") == "max_min"
    assert cycle_stamp_anchor("max_min") == "max"
    assert cycle_stamp_anchor("max") == "min_max"
    assert cycle_stamp_anchor("min_max") == "center"
    assert cycle_stamp_anchor("center") == "min"
    assert cycle_stamp_anchor("min", step=-1) == "center"

    assert thickness_axis_for_type("vertical") == 0
    assert thickness_axis_for_type("horizontal") == 1
    assert thickness_axis_for_type("frontal") == 2
    assert "+X" in thickness_side_label("vertical", "positive")
    assert "+Y" in thickness_side_label("horizontal", "positive")
    assert "+Z" in thickness_side_label("frontal", "positive")
    assert stamp_anchor_label("center")
    assert "Лево-Зад" in stamp_anchor_label("min", "horizontal")
    assert "Право-Зад" in stamp_anchor_label("max_min", "horizontal")
    assert "Верх-Перед" in stamp_anchor_label("max", "vertical")
    assert "Лево-Верх" in stamp_anchor_label("min_max", "frontal")


def test_intersect_ray_axis_plane() -> None:
    # Луч сверху вниз на плоскость Y=100
    hit = intersect_ray_axis_plane((50.0, 500.0, 20.0), (0.0, -2.0, 0.0), 1, 100.0)
    assert hit is not None
    assert math.isclose(hit[0], 50.0)
    assert math.isclose(hit[1], 100.0)
    assert math.isclose(hit[2], 20.0)

    # Почти параллельный луч отклоняется
    assert intersect_ray_axis_plane((0.0, 10.0, 0.0), (1.0, 0.01, 0.0), 1, 0.0) is None
    # Пересечение позади камеры отклоняется
    assert intersect_ray_axis_plane((0.0, 100.0, 0.0), (0.0, 1.0, 0.0), 1, 0.0) is None


def test_default_span_dims_from_bounding_frame_and_display_name() -> None:
    bf = BoundingFrame(width=800.0, height=2100.0, depth=550.0)
    assert default_span_dims_from_bounding_frame("vertical", bf) == (2100.0, 550.0)
    assert default_span_dims_from_bounding_frame("horizontal", bf) == (800.0, 550.0)
    # Для frontal dim1=ширина (X), dim2=высота (Y)
    assert default_span_dims_from_bounding_frame("frontal", bf) == (800.0, 2100.0)

    cfg = PanelPlacementConfig(panel_type="vertical", name="Боковина левая", thickness_mm=16.0)
    box = compute_two_point_panel_box((0.0, 0.0, 0.0), (0.0, 720.0, 560.0), cfg)
    assert format_panel_display_name(cfg.effective_base_name(), box) == "Боковина левая (16x720x560)"
