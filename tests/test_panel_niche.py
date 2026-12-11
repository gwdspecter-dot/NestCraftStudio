"""Тесты умного заполнения проёмов/ниш в 1 клик (domain/panel_niche.py)."""

from __future__ import annotations

from dataclasses import dataclass

from domain.panel_niche import (
    PanelBounds,
    find_niche_by_ray,
    panel_bounds_from_bounding_frame,
    solve_niche_placement,
)
from domain.panel_placement import (
    PanelPlacementConfig,
    cycle_niche_z_align,
    niche_z_align_label,
)


@dataclass
class _StubFrame:
    x: float
    y: float
    z: float
    width: float
    height: float
    depth: float


def _cabinet_carcass(
    *,
    width: float = 600.0,
    height: float = 720.0,
    depth: float = 560.0,
    t: float = 16.0,
) -> list[PanelBounds]:
    """Создаёт стандартный корпус 600×720×560 мм (левая/правая стойки, дно, крышка) без задней стенки."""
    return [
        PanelBounds("left", "Боковина левая", 0.0, 0.0, 0.0, t, height, depth, thickness_axis=0),
        PanelBounds("right", "Боковина правая", width - t, 0.0, 0.0, width, height, depth, thickness_axis=0),
        PanelBounds("bottom", "Дно", t, 0.0, 0.0, width - t, t, depth, thickness_axis=1),
        PanelBounds("top", "Крышка", t, height - t, 0.0, width - t, height, depth, thickness_axis=1),
    ]


def test_horizontal_shelf_fills_niche_with_insets_and_callouts() -> None:
    carcass = _cabinet_carcass()
    cfg = PanelPlacementConfig(
        panel_type="horizontal",
        mode="niche",
        thickness_mm=16.0,
        thickness_side="positive",
        niche_front_inset_mm=20.0,
        niche_back_inset_mm=4.0,
    )

    res = solve_niche_placement((300.0, 200.0, 280.0), carcass, cfg, midpoint_snap_mm=15.0)
    assert res is not None
    assert res.box.valid is True
    assert not res.snapped_midpoint
    # Ширина проёма 600 - 2*16 = 568 мм; глубина 560 - 20 - 4 = 536 мм
    assert res.box.x == 16.0
    assert res.box.y == 200.0
    assert res.box.z == 4.0
    assert res.box.width == 568.0
    assert res.box.height == 16.0
    assert res.box.depth == 536.0
    assert res.box.thickness_axis == 1

    # Проверяем живые выноски просветов сверху и снизу
    by_label = {c.label: c for c in res.callouts}
    assert set(by_label.keys()) == {"снизу", "сверху"}
    assert by_label["снизу"].distance_mm == 184.0   # 200 - 16
    assert by_label["сверху"].distance_mm == 488.0  # 704 - 216


def test_horizontal_shelf_midpoint_snap_equalizes_clearances() -> None:
    carcass = _cabinet_carcass()
    cfg = PanelPlacementConfig(panel_type="horizontal", mode="niche", thickness_mm=16.0)
    # Проём по Y: [16, 704] -> высота 688 мм; центр полки 16 мм -> y0 = 16 + (688 - 16)/2 = 352 мм
    # Наводим чуть выше центра (y = 360 мм, в пределах ±18 мм)
    res = solve_niche_placement((300.0, 360.0, 280.0), carcass, cfg, midpoint_snap_mm=18.0)
    assert res is not None
    assert res.snapped_midpoint is True
    assert res.box.y == 352.0
    by_label = {c.label: c for c in res.callouts}
    assert by_label["снизу"].distance_mm == 336.0
    assert by_label["сверху"].distance_mm == 336.0
    assert by_label["снизу"].is_midpoint is True
    assert by_label["сверху"].is_midpoint is True


def test_grid_snap_overrides_midpoint_and_clamps_inside_opening() -> None:
    carcass = _cabinet_carcass()
    cfg = PanelPlacementConfig(panel_type="horizontal", mode="niche", thickness_mm=16.0)

    # При удержании Ctrl привязываемся к шагу сетки 10 мм от нижней пласти (y_lo=16), а не к центру 352
    res_grid = solve_niche_placement(
        (300.0, 357.0, 280.0),
        carcass,
        cfg,
        midpoint_snap_mm=18.0,
        grid_step_mm=10.0,
        use_grid_snap=True,
    )
    assert res_grid is not None
    assert res_grid.snapped_midpoint is False
    # 357 - 16 = 341 -> округление до 340 -> y0 = 356
    assert res_grid.box.y == 356.0

    # Проверка зажима (clamping) у самой крышки, чтобы полка не пересекла крышку
    res_clamp = solve_niche_placement((300.0, 700.0, 280.0), carcass, cfg, midpoint_snap_mm=0.0)
    assert res_clamp is not None
    assert res_clamp.box.y == 688.0  # 704 - 16


def test_vertical_divider_between_top_and_bottom_with_center_snap() -> None:
    carcass = _cabinet_carcass()
    cfg = PanelPlacementConfig(panel_type="vertical", mode="niche", thickness_mm=16.0)
    # Проём по X: [16, 584] -> ширина 568 мм; центр перегородки 16 мм -> x0 = 16 + (568 - 16)/2 = 292 мм
    res = solve_niche_placement((298.0, 360.0, 280.0), carcass, cfg, midpoint_snap_mm=18.0)
    assert res is not None
    assert res.box.valid is True
    assert res.snapped_midpoint is True
    assert res.box.x == 292.0
    assert res.box.y == 16.0
    assert res.box.height == 688.0
    assert res.box.width == 16.0
    assert res.box.depth == 560.0
    assert res.box.thickness_axis == 0

    by_label = {c.label: c for c in res.callouts}
    assert by_label["слева"].distance_mm == 276.0
    assert by_label["справа"].distance_mm == 276.0


def test_frontal_niche_all_z_aligns_and_inset_clearance() -> None:
    carcass = _cabinet_carcass()
    # Вкладной фасад с зазором 2 мм по периметру
    cfg_front = PanelPlacementConfig(
        panel_type="frontal",
        mode="niche",
        thickness_mm=18.0,
        niche_clearance_mm=2.0,
        niche_z_align="front",
    )
    res_front = solve_niche_placement((300.0, 360.0, 550.0), carcass, cfg_front)
    assert res_front is not None
    assert res_front.box.valid is True
    assert res_front.box.x == 18.0
    assert res_front.box.y == 18.0
    assert res_front.box.width == 564.0
    assert res_front.box.height == 684.0
    assert res_front.box.depth == 18.0
    assert res_front.box.z == 542.0  # 560 - 18 (заподлицо внутрь)

    cfg_overlay = cfg_front.clone()
    cfg_overlay.niche_z_align = "overlay"
    res_overlay = solve_niche_placement((300.0, 360.0, 550.0), carcass, cfg_overlay)
    assert res_overlay is not None
    assert res_overlay.box.z == 560.0

    cfg_back = cfg_front.clone()
    cfg_back.niche_z_align = "back"
    cfg_back.niche_back_inset_mm = 4.0
    res_back = solve_niche_placement((300.0, 360.0, 10.0), carcass, cfg_back)
    assert res_back is not None
    assert res_back.box.z == 4.0

    cfg_center = cfg_front.clone()
    cfg_center.niche_z_align = "center"
    res_center = solve_niche_placement((300.0, 360.0, 280.0), carcass, cfg_center)
    assert res_center is not None
    assert res_center.box.z == 271.0  # 280 - 9


def test_multisection_cabinet_isolates_adjacent_bays() -> None:
    carcass = _cabinet_carcass(width=900.0)
    # Добавляем среднюю перегородку по X = [442, 458] и полку только в левой секции
    carcass.append(PanelBounds("mid", "Перегородка", 442.0, 16.0, 0.0, 458.0, 704.0, 560.0, thickness_axis=0))
    carcass.append(PanelBounds("left_shelf", "Полка Л", 16.0, 300.0, 0.0, 442.0, 316.0, 560.0, thickness_axis=1))

    cfg = PanelPlacementConfig(panel_type="horizontal", mode="niche", thickness_mm=16.0)
    # Ставим полку в правой секции: она не должна учитывать полку из левой секции
    res_right = solve_niche_placement((650.0, 360.0, 280.0), carcass, cfg, midpoint_snap_mm=18.0)
    assert res_right is not None
    assert res_right.box.x == 458.0
    assert res_right.box.width == 426.0  # 884 - 458
    assert res_right.snapped_midpoint is True
    assert res_right.box.y == 352.0

    # В левой секции над существующей полкой (316..704): просвет делится от 316 до 704
    res_left_top = solve_niche_placement((220.0, 502.0, 280.0), carcass, cfg, midpoint_snap_mm=18.0)
    assert res_left_top is not None
    assert res_left_top.box.x == 16.0
    assert res_left_top.box.width == 426.0  # 442 - 16
    assert res_left_top.snapped_midpoint is True
    assert res_left_top.box.y == 502.0  # 316 + (388 - 16)/2 = 502


def test_bounding_frame_fallback_and_real_panel_priority() -> None:
    bf = _StubFrame(0.0, 0.0, 0.0, 600.0, 720.0, 560.0)
    assert len(panel_bounds_from_bounding_frame(bf)) == 6

    # Только левая реальная стойка (0..16), справа пусто -> правую грань даёт BoundingFrame (x=600)
    only_left = [PanelBounds("left", "Боковина Л", 0.0, 0.0, 0.0, 16.0, 720.0, 560.0, thickness_axis=0)]
    cfg = PanelPlacementConfig(panel_type="horizontal", mode="niche", thickness_mm=16.0)
    res = solve_niche_placement((300.0, 360.0, 280.0), only_left, cfg, bounding_frame=bf)
    assert res is not None
    assert res.box.x == 16.0       # реальная стойка победила стенку рамки x=0
    assert res.box.width == 584.0  # до правой стенки рамки x=600
    assert res.snapped_midpoint is True
    assert res.box.y == 352.0      # середина между y=0 и y=720 рамки


def test_find_niche_by_ray_in_open_carcass_without_back_panel() -> None:
    carcass = _cabinet_carcass()
    cfg = PanelPlacementConfig(panel_type="horizontal", mode="niche", thickness_mm=16.0)

    # 1. Фронтальный луч в пустое пространство проёма (без задней стенки)
    probe, res = find_niche_by_ray(
        ray_origin=(300.0, 360.0, 1600.0),
        ray_dir=(0.0, 0.0, -1.0),
        panels=carcass,
        config=cfg,
    )
    assert probe is not None
    assert res is not None
    assert res.box.valid is True
    assert res.box.width == 568.0
    assert res.snapped_midpoint is True

    # 2. Луч под углом (3D-перспектива)
    probe_3d, res_3d = find_niche_by_ray(
        ray_origin=(700.0, 500.0, 1400.0),
        ray_dir=(-400.0, -140.0, -1120.0),
        panels=carcass,
        config=cfg,
    )
    assert probe_3d is not None
    assert res_3d is not None
    assert res_3d.box.width == 568.0

    # 3. Боковой ортографический вид (луч параллелен X, перпендикулярен Z)
    probe_side, res_side = find_niche_by_ray(
        ray_origin=(1500.0, 250.0, 280.0),
        ray_dir=(-1.0, 0.0, 0.0),
        panels=carcass,
        config=cfg,
    )
    assert probe_side is not None
    assert res_side is not None
    assert res_side.box.width == 568.0
    assert res_side.box.y == 250.0


def test_niche_rejects_too_narrow_span_and_z_align_cycle() -> None:
    narrow = [
        PanelBounds("l", "Л", 0.0, 0.0, 0.0, 16.0, 500.0, 400.0, 0),
        PanelBounds("r", "П", 28.0, 0.0, 0.0, 44.0, 500.0, 400.0, 0),
    ]
    cfg = PanelPlacementConfig(
        panel_type="horizontal",
        mode="niche",
        thickness_mm=16.0,
        niche_clearance_mm=5.0,  # 12 - 2*5 = 2 мм < MIN_PANEL_SPAN_MM (10 мм)
    )
    res = solve_niche_placement((22.0, 250.0, 200.0), narrow, cfg)
    assert res is not None
    assert res.box.valid is False
    assert "меньше минимума" in res.box.reason

    assert cycle_niche_z_align("front", 1) == "overlay"
    assert cycle_niche_z_align("overlay", 1) == "back"
    assert cycle_niche_z_align("back", 1) == "center"
    assert cycle_niche_z_align("center", 1) == "front"
    assert cycle_niche_z_align("front", -1) == "center"
    assert "вкладной" in niche_z_align_label("front")
