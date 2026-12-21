"""Тесты точного raycast сквозь вырезы B-Rep и выбора деталей по рёбрам в X-Ray / Каркас."""

from __future__ import annotations

import numpy as np
import pytest

from cad import math3d
from models.panel import Block, Panel
from models.panel_modifiers import PanelModifier
from tests.test_cad_kernel_real_b123d import _real_build123d_cad_kernel
from ui.viewport_core.mouse_release_pick import ViewportMouseReleasePickMixin


class _FakePickViewport(ViewportMouseReleasePickMixin):
    """Минимальный двойник Viewport3D для проверки выбора панелей (Solid / X-Ray / Каркас)."""

    def __init__(
        self,
        panels: list[Panel],
        *,
        display_mode: str = "solid",
        wireframe_only: bool = False,
        section_plane: tuple[float, float, float, float] | None = None,
    ) -> None:
        blk = Block("Корпус")
        blk.panels = list(panels)
        self.blocks = [blk]
        self.display_mode = display_mode
        self.wireframe_only = wireframe_only
        self.ghost_others_mode = False
        self.fastener_pick_stage = 0
        self.fastener_pick_second = False
        self._section_plane = section_plane
        self._vp_size = (0, 0, 1000, 1000)
        # Ортографическая проекция: X ∈ [0, 1000] → [0, 1000] px, Y ∈ [0, 1000] → [1000, 0] px,
        # Z ∈ [0, 1000] → depth wz ∈ [1, 0] (чем больше Z, тем ближе к камере!)
        self._mvp = math3d.ortho(0.0, 1000.0, 0.0, 1000.0, -1000.0, 0.0)

    def devicePixelRatioF(self) -> float:
        return 1.0

    def current_section_plane(self):
        return self._section_plane

    def _get_focus_panels_set(self):
        return set()

    def _mouse_ray(self, mx: int, my: int):
        # Экранные (mx, my) напрямую соответствуют мировым (X=mx, Y=1000-my), луч вдоль -Z от z=1200
        return (
            np.array([float(mx), float(1000 - my), 1200.0], dtype=float),
            np.array([0.0, 0.0, -1.0], dtype=float),
        )


def test_ray_intersect_mesh_hits_and_misses_hole() -> None:
    """Мёллер–Трумбор попадает в сплошную грань и возвращает None при попадании в проём."""
    # Прямоугольник 100×100 с вырезанной левой половиной (остаётся X ∈ [50, 100])
    verts = np.array(
        [
            [50.0, 0.0, 0.0],
            [100.0, 0.0, 0.0],
            [100.0, 100.0, 0.0],
            [50.0, 100.0, 0.0],
        ],
        dtype=float,
    )
    tris = np.array([[0, 1, 2], [0, 2, 3]], dtype=int)

    t_hit = math3d.ray_intersect_mesh([75.0, 50.0, 100.0], [0.0, 0.0, -1.0], verts, tris)
    assert t_hit == pytest.approx(100.0, abs=1e-6)

    t_miss = math3d.ray_intersect_mesh([25.0, 50.0, 100.0], [0.0, 0.0, -1.0], verts, tris)
    assert t_miss is None


def test_pick_panel_in_xray_and_wireframe_selects_shelf_behind_facade_by_edge() -> None:
    """В режимах X-Ray и Каркас клик по ребру полки внутри корпуса выделяет полку сквозь фасад."""
    facade = Panel("Фасад", 0.0, 0.0, 500.0, 600.0, 720.0, 16.0, rebuild=False)
    shelf = Panel("Полка", 16.0, 350.0, 20.0, 568.0, 16.0, 480.0, rebuild=False)

    # Курсор (300, 1000 - 366 = 634) лежит прямо на переднем верхнем ребре полки (y=366, z=500),
    # далеко (>200 px) от внешних рёбер фасада.
    mx, my = 300, 634

    # 1. В сплошном виде фасад перекрывает полку — выбирается фасад
    vp_solid = _FakePickViewport([facade, shelf], display_mode="solid", wireframe_only=False)
    assert vp_solid._pick_panel_raycast(mx, my) is facade

    # 2. В режиме X-Ray приоритет ближайшего ребра выбирает полку внутри корпуса
    vp_xray = _FakePickViewport([facade, shelf], display_mode="xray", wireframe_only=False)
    assert vp_xray._pick_panel_raycast(mx, my) is shelf

    # 3. В каркасном режиме — то же самое
    vp_wire = _FakePickViewport([facade, shelf], display_mode="solid", wireframe_only=True)
    assert vp_wire._pick_panel_raycast(mx, my) is shelf

    # 4. Вдали от рёбер полки, но на ребре фасада (x=0, y=366) — выбирается фасад
    assert vp_xray._pick_panel_raycast(1, my) is facade


def test_pick_panel_edge_respects_visibility_and_section_plane() -> None:
    """Скрытые панели и отсечённые плоскостью сечения рёбра игнорируются при выборе."""
    facade = Panel("Фасад", 0.0, 0.0, 500.0, 600.0, 720.0, 16.0, rebuild=False)
    shelf = Panel("Полка", 16.0, 350.0, 20.0, 568.0, 16.0, 480.0, rebuild=False)
    mx, my = 300, 634

    # Скрытая полка не выбирается
    shelf.visible = False  # type: ignore[attr-defined]
    vp_vis = _FakePickViewport([facade, shelf], display_mode="xray")
    assert vp_vis._pick_panel_raycast(mx, my) is facade

    # Отсечённое плоскостью сечения ребро не перехватывает клик (оставляем только z <= 400)
    shelf.visible = True  # type: ignore[attr-defined]
    # Переднее ребро полки (y=366, z=500) отсечено плоскостью z <= 400, а верх фасада y=720 не здесь
    vp_sec = _FakePickViewport(
        [facade, shelf],
        display_mode="xray",
        section_plane=(0.0, 0.0, -1.0, 400.0),
    )
    # Теперь на полке остаётся ребро на z=400 (в проекции та же точка!), но фасад z∈[500,516] целиком отсечён
    assert vp_sec._pick_panel_raycast(mx, my) is shelf

    # Если же отсечена и сама полка (y >= 400), то в (300, 634) ничего не выбирается
    vp_sec_all = _FakePickViewport(
        [facade, shelf],
        display_mode="xray",
        section_plane=(0.0, 1.0, 0.0, -400.0),
    )
    assert vp_sec_all._pick_panel_raycast(mx, my) is None


def test_pick_panel_edge_tie_breaker_prefers_closer_panel() -> None:
    """При совпадении экранных рёбер двух деталей побеждает более близкая к камере."""
    front = Panel("Передняя", 100.0, 100.0, 500.0, 200.0, 200.0, 16.0, rebuild=False)
    back = Panel("Задняя", 100.0, 100.0, 200.0, 200.0, 200.0, 16.0, rebuild=False)
    vp = _FakePickViewport([back, front], display_mode="xray")
    # Курсор прямо на верхнем ребре (x=200, y=300 → my=700)
    assert vp._pick_panel_raycast(200, 700) is front


@pytest.mark.slow
def test_pick_panel_through_real_b123d_rect_cutout_and_notch() -> None:
    """Реальный build123d: луч в сплошном виде проходит сквозь вырез и L-вырез к полке сзади."""
    with _real_build123d_cad_kernel() as real_kernel:
        front = Panel("Фасад с вырезом", 0.0, 0.0, 500.0, 600.0, 720.0, 16.0, thickness_axis=2, rebuild=False)
        front.modifiers = [
            PanelModifier(
                kind="rect_cutout",
                face="Z+",
                anchor="center",
                params={"size_u_mm": 300.0, "size_v_mm": 300.0, "through": True},
            ),
            PanelModifier(
                kind="corner_notch",
                corner="u1_v1",
                params={"size_u_mm": 120.0, "size_v_mm": 120.0, "through": True},
            ),
        ]
        s_front = real_kernel.build_panel_solid(front)
        front.mesh_data = real_kernel.get_render_mesh(s_front)
        front.edge_data = real_kernel.get_edge_segments(s_front)

        shelf = Panel("Полка", 16.0, 350.0, 20.0, 568.0, 16.0, 480.0, thickness_axis=1, rebuild=False)
        back_top = Panel("Задняя полка", 400.0, 600.0, 20.0, 200.0, 100.0, 480.0, thickness_axis=1, rebuild=False)

        vp = _FakePickViewport([front, shelf, back_top], display_mode="solid")

        # 1. Клик в центр прямоугольного выреза (x=300, y=358 → my=642) попадает в полку за фасадом!
        assert vp._pick_panel_raycast(300, 642) is shelf

        # 2. Клик в сплошную часть фасада (x=50, y=50 → my=950) выбирает сам фасад
        assert vp._pick_panel_raycast(50, 950) is front

        # 3. Клик в угловой L-вырез (x=550, y=650 → my=350) проходит сквозь вырез к задней полке!
        assert vp._pick_panel_raycast(550, 350) is back_top
