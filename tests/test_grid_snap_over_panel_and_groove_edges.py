"""Тесты исправления привязки к сетке поверх панелей и точных B-Rep рёбер для пазов/вырезов."""

from __future__ import annotations

import numpy as np
import pytest

from domain.panel_placement import PanelPlacementConfig
from models.panel import Block, Panel
from models.panel_modifiers import PanelModifier
from tests.test_cad_kernel_real_b123d import _real_build123d_cad_kernel
from ui.viewport_core.panel_placement import ViewportPanelPlacementMixin
from ui.viewport_core.scene_render import ViewportSceneRenderMixin
from ui.viewport_core.snapping import ViewportSnappingMixin


class _FakeOrthoViewport(ViewportSnappingMixin, ViewportPanelPlacementMixin):
    """Минимальный двойник Viewport3D в ортографическом виде «Сверху» (top)."""

    def __init__(self, panel: Panel, *, is_ortho: bool = True, grid_enabled: bool = True, grid_step: float = 50.0) -> None:
        blk = Block("Корпус")
        blk.panels = [panel]
        self.blocks = [blk]
        self.bounding_frame = None
        self.room_workspace = None
        self.workspace_mode = "product"
        self.is_ortho = is_ortho
        self.view_name = "top" if is_ortho else "iso"
        self.rot_x = -90.0 if is_ortho else 25.0
        self.rot_y = 0.0 if is_ortho else -35.0
        self.grid_enabled = grid_enabled
        self.grid_step = grid_step
        self.face_snap_enabled = True
        self.ctrl_held = False
        self.drag_mode = False
        self.drag_panel = None
        self.drag_base_point = None
        self.drag_axis_lock = None
        self.paste_mode = False
        self.clipboard = None
        self.panel_place_mode = True
        self.panel_place_stage = 1
        self.panel_place_config = PanelPlacementConfig(panel_type="horizontal", mode="two_point")
        self.panel_place_p1 = None
        self.panel_place_snap_result = None
        self._vp_size = (0, 0, 800, 600)
        # Простая ортографическая матрица: X ∈ [-100, 700], Z ∈ [-100, 500], Y ∈ [-1000, 1000]
        self._mvp = np.eye(4, dtype=np.float32)

    def width(self) -> int:
        return 800

    def height(self) -> int:
        return 600

    def devicePixelRatioF(self) -> float:
        return 1.0

    def _sync_viewport_matrices(self) -> None:
        return None

    def current_section_plane(self):
        return None

    def _camera_axes(self):
        return (
            np.array([1.0, 0.0, 0.0], dtype=float),
            np.array([0.0, 0.0, -1.0], dtype=float),
            np.array([0.0, -1.0, 0.0], dtype=float),
        )

    def _focus_reference_point(self):
        return np.array([300.0, 0.0, 250.0], dtype=float)

    def _mouse_ray(self, mx: int, my: int):
        # Курсор мапится напрямую в (X=mx, Z=my), луч идёт сверху вниз по -Y
        return (
            np.array([float(mx), 1000.0, float(my)], dtype=float),
            np.array([0.0, -1.0, 0.0], dtype=float),
        )

    def _panel_within_screen_radius(self, p, mx, my, radius_px, mvp, vp, dpr) -> bool:
        return True

    def _intersect_ray_panel(self, origin, ray_dir, p):
        # Пересечение вертикального луча с AABB панели (y_top = p.y + p.height)
        if p.x <= origin[0] <= p.x + p.width and p.z <= origin[2] <= p.z + p.depth:
            return float(origin[1] - (p.y + p.height))
        return None

    def _find_magnetic_snap_point(self, mx, my, exclude_panel=None, base_radius=20.0):
        # В этом тесте проверяем попадание именно в плоскую поверхность панели вдали от углов/центров
        return None, ""


def test_panel_place_snaps_to_grid_over_panel_in_2d_ortho() -> None:
    """В 2D-виде с включённой сеткой поверхность панели не отключает привязку к узлам сетки."""
    shelf = Panel("Полка", 0.0, 100.0, 0.0, 600.0, 16.0, 500.0, rebuild=False)
    vp = _FakeOrthoViewport(shelf, is_ortho=True, grid_enabled=True, grid_step=50.0)

    # Точка (123, 177) лежит прямо над поверхностью полки (вдали от углов и центра)
    pt, desc = vp._pick_panel_place_point(123, 177, stage=1)
    assert pt is not None
    assert float(pt[0]) == pytest.approx(100.0, abs=1e-6)
    assert float(pt[2]) == pytest.approx(200.0, abs=1e-6)
    # Высота по Y сохраняется на верхней пласти полки (116 мм)
    assert float(pt[1]) == pytest.approx(116.0, abs=1e-6)
    assert not desc.startswith("Магнит")
    assert "Сетка" in desc


def test_panel_place_ctrl_or_grid_off_keeps_exact_surface_hit() -> None:
    """С зажатым Ctrl или при выключенной сетке сохраняется точная точка на поверхности панели."""
    shelf = Panel("Полка", 0.0, 100.0, 0.0, 600.0, 16.0, 500.0, rebuild=False)

    vp_ctrl = _FakeOrthoViewport(shelf, is_ortho=True, grid_enabled=True, grid_step=50.0)
    vp_ctrl.ctrl_held = True
    pt_ctrl, desc_ctrl = vp_ctrl._pick_panel_place_point(123, 177, stage=1)
    assert pt_ctrl is not None
    assert float(pt_ctrl[0]) == pytest.approx(123.0, abs=1e-6)
    assert float(pt_ctrl[2]) == pytest.approx(177.0, abs=1e-6)
    assert desc_ctrl.startswith("Магнит [Ctrl]")

    vp_nogrid = _FakeOrthoViewport(shelf, is_ortho=True, grid_enabled=False, grid_step=50.0)
    pt_ng, desc_ng = vp_nogrid._pick_panel_place_point(123, 177, stage=1)
    assert pt_ng is not None
    assert float(pt_ng[0]) == pytest.approx(123.0, abs=1e-6)
    assert float(pt_ng[2]) == pytest.approx(177.0, abs=1e-6)
    assert desc_ng.startswith("Магнит:")


def test_target_snap_point_snaps_to_grid_over_panel_in_2d_ortho() -> None:
    """При перетаскивании/вставке в 2D-виде с сеткой поверхность панели не ломает привязку к сетке."""
    shelf = Panel("Полка", 0.0, 100.0, 0.0, 600.0, 16.0, 500.0, rebuild=False)
    vp = _FakeOrthoViewport(shelf, is_ortho=True, grid_enabled=True, grid_step=50.0)

    pt, desc = vp._find_target_snap_point(214, 336)
    assert pt is not None
    assert float(pt[0]) == pytest.approx(200.0, abs=1e-6)
    assert float(pt[2]) == pytest.approx(350.0, abs=1e-6)
    assert not desc.startswith("Магнит")
    assert "Сетка" in desc

    # С Ctrl остаётся точная координата поверхности
    vp.ctrl_held = True
    pt_c, desc_c = vp._find_target_snap_point(214, 336)
    assert float(pt_c[0]) == pytest.approx(214.0, abs=1e-6)
    assert float(pt_c[2]) == pytest.approx(336.0, abs=1e-6)
    assert desc_c.startswith("Магнит [Ctrl]")


def test_draw_panel_edges_uses_brep_edge_data_when_present() -> None:
    """Если у панели есть edge_data (B-Rep рёбра), рисуются они без коробки AABB и коробки паза."""

    class _EdgeRecorder(ViewportSceneRenderMixin):
        def __init__(self) -> None:
            self.lines_calls: list[np.ndarray] = []
            self.box_calls: int = 0
            self.oriented_calls: int = 0
            self.hole_calls: list[bool] = []

        def _draw_lines(self, pts, color, width=1.0) -> None:
            self.lines_calls.append(np.asarray(pts, dtype=np.float32))

        def _draw_box_wireframe(self, *args, **kwargs) -> None:
            self.box_calls += 1

        def _draw_oriented_box_wireframe(self, *args, **kwargs) -> None:
            self.oriented_calls += 1

        def _draw_panel_hole_wire(self, *args, **kwargs) -> None:
            self.hole_calls.append(bool(kwargs.get("draw_circles", True)))

    p = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, rebuild=False)
    p.grooves = [(10.0, 0.0, 16.0, 6.0, 720.0, 4.0)]
    p.holes = [(8.0, 100.0, 100.0, 4.0, 13.0, "X")]
    sample_edges = np.array([[0.0, 0.0, 0.0], [10.0, 0.0, 0.0]], dtype=np.float32)
    p.edge_data = sample_edges

    rec = _EdgeRecorder()
    rec._draw_panel_edges(p, (0.15, 0.15, 0.15), include_features=True)
    assert len(rec.lines_calls) == 1
    assert np.allclose(rec.lines_calls[0], sample_edges)
    assert rec.box_calls == 0
    assert rec.oriented_calls == 0
    # Внутренний каркас отверстий (образующие и ось) рисуется, но без дублирования окружностей B-Rep
    assert rec.hole_calls == [False]

    # Проверяем реальную генерацию сегментов _draw_cylinder_wire с draw_circles=False vs True
    lines_only: list[np.ndarray] = []

    class _CylRecorder(ViewportSceneRenderMixin):
        def _draw_lines(self, pts, color, width=1.0) -> None:
            lines_only.append(np.asarray(pts, dtype=np.float32))

    cyl_rec = _CylRecorder()
    cyl_rec._draw_cylinder_wire(0.0, 0.0, 0.0, 4.0, 13.0, "X", segs=24, draw_circles=False)
    assert len(lines_only) == 1
    assert len(lines_only[0]) == 18  # 8 образующих + 1 ось = 9 отрезков × 2 вершины

    # При include_features=False внутренний каркас отверстий не рисуется
    rec_nof = _EdgeRecorder()
    rec_nof._draw_panel_edges(p, (0.15, 0.15, 0.15), include_features=False)
    assert rec_nof.hole_calls == []

    # При отсутствии edge_data сохраняется fallback на каркас бокса и фич
    p.edge_data = None
    rec2 = _EdgeRecorder()
    rec2._draw_panel_edges(p, (0.15, 0.15, 0.15), include_features=True)
    assert rec2.box_calls == 2  # бокс панели + бокс паза
    assert rec2.hole_calls == [True]


@pytest.mark.slow
def test_real_b123d_groove_edges_follow_cutout_contour() -> None:
    """Реальный build123d: рёбра панели с пазом повторяют П-образный вырез без сплошной линии поперёк паза."""
    with _real_build123d_cad_kernel() as real_kernel:
        solid = real_kernel.build_panel_solid_data(
            584.0, 0.0, 0.0,
            16.0, 720.0, 500.0,
            grooves=[(0.0, 0.0, 16.0, 6.0, 720.0, 4.0)],
        )
        edge_data = real_kernel.get_edge_segments(solid)
    assert edge_data is not None
    arr = np.asarray(edge_data, dtype=np.float32)
    assert arr.shape == (48, 3)  # 24 ребра × 2 вершины

    # Проверяем, что на верхнем торце (x=584, y=720) НЕТ ребра, пересекающего вход паза (z=16..20)
    segs = arr.reshape(-1, 2, 3)
    for a, b in segs:
        on_top_inner = (
            abs(float(a[0]) - 584.0) < 1e-3
            and abs(float(b[0]) - 584.0) < 1e-3
            and abs(float(a[1]) - 720.0) < 1e-3
            and abs(float(b[1]) - 720.0) < 1e-3
        )
        if on_top_inner:
            z_lo, z_hi = min(float(a[2]), float(b[2])), max(float(a[2]), float(b[2]))
            assert not (z_lo < 18.0 < z_hi), f"Ребро проходит поперёк выреза паза: {a} -> {b}"

    # Проверяем наличие П-образных рёбер паза на верхнем торце (глубина x=584..590, дно z=16..20)
    has_groove_bottom_top = any(
        abs(float(a[0]) - 590.0) < 1e-3
        and abs(float(b[0]) - 590.0) < 1e-3
        and abs(float(a[1]) - 720.0) < 1e-3
        and abs(float(b[1]) - 720.0) < 1e-3
        and {round(float(a[2]), 1), round(float(b[2]), 1)} == {16.0, 20.0}
        for a, b in segs
    )
    assert has_groove_bottom_top


@pytest.mark.slow
def test_real_b123d_groove_and_hole_filters_seam_edge() -> None:
    """Реальный build123d: у отверстия остаются 2 круга, а продольное seam-ребро цилиндра отфильтровывается."""
    with _real_build123d_cad_kernel() as real_kernel:
        solid = real_kernel.build_panel_solid_data(
            0.0, 0.0, 0.0,
            16.0, 720.0, 500.0,
            grooves=[(10.0, 0.0, 16.0, 6.0, 720.0, 4.0)],
            holes=[(8.0, 100.0, 100.0, 4.0, 13.0, "X")],
        )
        edge_data = real_kernel.get_edge_segments(solid)
    arr = np.asarray(edge_data, dtype=np.float32)
    segs = arr.reshape(-1, 2, 3)

    # 24 ребра паза + 24 сегмента верхнего круга + 24 сегмента нижнего круга = 72 отрезка
    assert len(segs) == 72

    # Ни один отрезок не должен совпадать с продольным seam-ребром (8..16, 100, 96)
    for a, b in segs:
        is_seam = (
            abs(float(a[1]) - 100.0) < 1e-2
            and abs(float(b[1]) - 100.0) < 1e-2
            and abs(float(a[2]) - 96.0) < 1e-2
            and abs(float(b[2]) - 96.0) < 1e-2
            and abs(float(a[0]) - float(b[0])) > 1.0
        )
        assert not is_seam, f"Обнаружено неотфильтрованное seam-ребро отверстия: {a} -> {b}"


@pytest.mark.slow
def test_real_b123d_geometry_service_populates_and_clears_edge_data(monkeypatch) -> None:
    """GeometryService заполняет edge_data для панели с модификатором/пазом и очищает для пустой."""
    import app.geometry_service as gs_mod
    from app.geometry_service import GeometryService

    with _real_build123d_cad_kernel() as real_kernel:
        monkeypatch.setattr(gs_mod, "CADKernel", real_kernel)
        GeometryService.reset()
        svc = GeometryService.instance()
        try:
            p = Panel("Полка", 0.0, 0.0, 0.0, 600.0, 16.0, 500.0, thickness_axis=1, rebuild=False)
            p.modifiers = [
                PanelModifier(
                    kind="groove",
                    face="Y+",
                    mode="edge",
                    edge_side="v0",
                    params={"width_mm": 4.0, "depth_mm": 6.0, "offset_mm": 16.0},
                )
            ]
            svc.request_rebuild(p, sync=True)
            assert p.edge_data is not None
            assert len(p.edge_data) == 48

            # Удаляем обработку → возвращается пустая плита, edge_data сбрасывается
            p.modifiers = []
            svc.request_rebuild(p, sync=True)
            assert p.edge_data is None
        finally:
            GeometryService.reset()
