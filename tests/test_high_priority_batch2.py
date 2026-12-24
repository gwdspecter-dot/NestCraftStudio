"""Регрессионные тесты для Подпакетов 2.3 (направляющие/SnapEngine) и 2.4 (B-Rep, Cabinet, mirror)."""

from __future__ import annotations

import numpy as np

from app.geometry_service import GeometryService
from cad.array_mirror import _mirror_panel_modifiers
from cad.guide_math import intersect_ray_workplane
from domain.assoc import AssocRef, apply_assoc_refs_in_blocks
from domain.guides import GuideInlineSpec, GuideManager
from domain.snap_engine import SceneSnapCache, SnapEngine, SnapType
from models.cabinet import ParametricCabinet
from models.guide import GuideLine, PLANE_XY_FRONT, PLANE_XZ_TOP, make_standard_workplane
from models.panel import Block, Panel
from models.panel_modifiers import PanelModifier
from models.room_workspace import RoomFrame, RoomWorkspace
from ui.viewport_core.guide_draw import _plane_uv_clip_rect, _scene_world_bounds
from ui.viewport_core.guide_tool import ViewportGuideToolMixin


def test_guide_bounds_include_room_workspace_and_distant_guides() -> None:
    """_scene_world_bounds учитывает room_workspace, а _plane_uv_clip_rect — удалённые направляющие."""
    ws = RoomWorkspace(room_frame=RoomFrame.create_rectangular(4000.0, 3000.0, height_mm=2700.0))

    class _FakeRoomVP:
        def __init__(self) -> None:
            self.blocks: list = []
            self.bounding_frame = None
            self.room_workspace = ws

    bmin, bmax = _scene_world_bounds(_FakeRoomVP())
    assert bmax[0] >= 4000.0
    assert bmax[2] >= 3000.0

    # В сцене шкаф 600 мм, но направляющая отложена на X = 1200 мм (дальше AABB + 300)
    plane = make_standard_workplane(PLANE_XY_FRONT)
    far_guide = GuideLine(id="g_far", plane_id=PLANE_XY_FRONT, origin=(1200.0, 0.0), direction=(0.0, 1.0))
    rect = _plane_uv_clip_rect(plane, (-300.0, -300.0, -300.0), (900.0, 1000.0, 800.0), guides=[far_guide])
    assert rect[2] >= 1200.0


def test_snap_engine_hysteresis_does_not_stick_forever_or_beat_intersection() -> None:
    """Медленное движение мыши не должно вечно удерживать VERTEX поверх INTERSECTION прямо под курсором."""
    plane = make_standard_workplane(PLANE_XY_FRONT)
    gm = GuideManager()
    # Пересечение двух направляющих в (5.0, 3.0, 0.0) вне панели
    gm.add_guide(GuideLine(id="g1", plane_id=PLANE_XY_FRONT, origin=(5.0, 0.0), direction=(0.0, 1.0)))
    gm.add_guide(GuideLine(id="g2", plane_id=PLANE_XY_FRONT, origin=(0.0, 3.0), direction=(1.0, 0.0)))

    blk = Block("B")
    # Панель ниже y=0, вершина в (0.0, 0.0, 0.0) — направляющая g2 (y=3) её не пересекает
    blk.add_panel(Panel("P", -100.0, -100.0, 0.0, 100.0, 100.0, 16.0, rebuild=False))
    cache = SceneSnapCache()
    cache.sync([blk], bounding_frame=None)

    engine = SnapEngine()

    def _proj(wpt):
        # 1 мм = 1 px в плоскости XY
        return (float(wpt[0]), float(wpt[1]), 0.5)

    # Старт на вершине (0, 0) → захватываем VERTEX (INTERSECTION в (5, 3) на расстоянии ~5.8 px)
    r0 = engine.resolve((0.0, 0.0), plane, _proj, snap_cache=cache, guide_manager=gm, grid_enabled=False)
    assert r0 is not None
    # При старте на (0, 0) даже рядом с пересечением в (5, 3) проверим переключение при медленном движении к (5, 3)
    res = None
    for step in range(1, 6):
        res = engine.resolve(
            (float(step), 0.6 * step), plane, _proj, snap_cache=cache, guide_manager=gm, grid_enabled=False
        )
    assert res is not None
    assert res.snap_type == SnapType.INTERSECTION
    assert res.plane_uv == (5.0, 3.0)


def test_guide_negative_inline_offset_and_ray_behind_camera() -> None:
    """intersect_ray_workplane отбрасывает t < 0, а отрицательный отступ в DRAG_PARALLEL идёт в обратную сторону."""
    floor_plane = make_standard_workplane(PLANE_XZ_TOP)
    # Камера на Y=500 смотрит вверх (ray_dir Y=+1) — пересечение с полом Y=0 позади камеры (t = -500)
    assert intersect_ray_workplane((0.0, 500.0, 0.0), (0.0, 1.0, 0.0), floor_plane) is None

    class _DummyGuideVP(ViewportGuideToolMixin):
        def __init__(self) -> None:
            self.bounding_frame = None
            self.guide_manager = GuideManager()
            self.guide_state = "DRAG_PARALLEL"
            self.guide_base_origin = (100.0, 0.0)
            self.guide_base_dir = (0.0, 1.0)
            self.guide_base_source_id = "edge"
            self.guide_cursor_uv = (300.0, 50.0)  # курсор справа (+X)
            self.guide_input_spec = GuideInlineSpec(kind="offset", value_mm=-250.0)
            self.guide_preview_lines = []
            self.guide_preview_offset_mm = 0.0
            self.guide_preview_angle_deg = None

        def _active_workplane(self):
            return make_standard_workplane(PLANE_XY_FRONT)

    vp = _DummyGuideVP()
    vp._recompute_guide_preview()
    assert len(vp.guide_preview_lines) == 1
    # База X=100, курсор справа (+X), отступ -250 → должен уйти влево на X = -150
    assert vp.guide_preview_lines[0].origin[0] == -150.0


def test_geometry_service_monotonic_token_and_aabb_fallback_on_empty_or_failed() -> None:
    """GeometryService не использует id(panel) как ключ и сбрасывает устаревшую сетку при сбое/пустом B-Rep."""
    svc = GeometryService()
    p1 = Panel("P1", 0, 0, 0, 400, 300, 16, rebuild=False)
    p2 = Panel("P2", 0, 0, 0, 400, 300, 16, rebuild=False)
    t1 = svc._register(p1)
    t2 = svc._register(p2)
    assert t1 != id(p1)
    assert t1 != t2
    assert svc._register(p1) == t1

    # Имитируем старую непустую сетку у панели БЕЗ modifiers
    fake_old_verts = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32)
    fake_old_tris = np.array([[0, 1, 2]], dtype=np.int32)
    p1.mesh_data = (fake_old_verts, fake_old_tris)
    p1.edge_data = np.zeros((2, 3), dtype=np.float32)
    p1.geometry_generation = 3

    failed_events: list[tuple[object, str]] = []
    svc.rebuild_failed.connect(lambda pnl, msg: failed_events.append((pnl, msg)))

    # Пустой B-Rep должен сбросить старую сетку в AABB (24 вершины граней), записать ошибку и эмитить rebuild_failed
    svc._apply(t1, 3, (np.zeros((0, 3), dtype=np.float32), np.zeros((0, 3), dtype=np.int32)), None, [])
    assert p1.mesh_data is not None
    assert len(p1.mesh_data[0]) == 24
    assert p1.edge_data is None
    assert len(p1.modifier_brep_errors) > 0
    assert len(failed_events) == 1

    # И _on_failed тоже сбрасывает старую сетку в AABB
    p1.mesh_data = (fake_old_verts, fake_old_tris)
    p1.edge_data = np.zeros((2, 3), dtype=np.float32)
    p1.geometry_generation = 4
    svc._on_failed(t1, 4, "OCC boom")
    assert len(p1.mesh_data[0]) == 24
    assert p1.edge_data is None


def test_cabinet_rebuild_preserves_and_reapplies_assoc_refs() -> None:
    """ParametricCabinet.rebuild() пересчитывает assoc_refs даже при отсутствии joints."""
    cab = ParametricCabinet("Шкаф", width=600.0, height=720.0, depth=500.0, thickness=16.0, shelves_count=1)
    right = next(p for p in cab.panels if p.role == "right")
    shelf = next(p for p in cab.panels if p.role == "shelf_0")

    cab.assoc_refs.append(
        AssocRef(
            uid="assoc_cab_1",
            kind="face_hole",
            target_uid=shelf.uid,
            source_uid=right.uid,
            source_face="X-",
            params={"u": 0.0, "v": 0.0, "diameter": 8.0, "depth": 20.0},
        )
    )
    apply_assoc_refs_in_blocks([cab])
    before = [h for h in shelf.holes if len(h) >= 7 and h[6] == "a:assoc_cab_1"]
    assert len(before) == 1

    # Очищаем отверстия вручную и делаем rebuild(): без apply_block_assoc_refs отверстие не восстановится
    shelf.holes.clear()
    cab.width = 700.0
    cab.rebuild()
    after = [h for h in shelf.holes if len(h) >= 7 and h[6] == "a:assoc_cab_1"]
    assert len(after) == 1
    assert after[0][0] > before[0][0] + 90.0


def test_mirror_modifiers_inverts_face_side_and_edge_groove_align() -> None:
    """Зеркалирование глухого corner_notch инвертирует face_side ('+'/'-'), а groove mode='edge' — align."""
    # Вертикальная боковина (толщина по X = 16, высота Y = 720, глубина Z = 500)
    side = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, rebuild=False)
    side.thickness_axis = 0

    notch = PanelModifier(
        kind="corner_notch",
        corner="u0_v0",
        face_side="+",
        params={"len_u_mm": 60.0, "len_v_mm": 60.0, "depth_mm": 10.0, "through": False},
    )
    mirrored_x = _mirror_panel_modifiers([notch], "X", (16.0, 720.0, 500.0), 0)
    assert mirrored_x[0].face_side == "-"

    # Горизонтальный паз по кромке v0 (align="left") на боковине (пласть X+, оси u=Y, v=Z) → зеркало по Z
    groove = PanelModifier(
        kind="groove",
        face="X+",
        face_side="+",
        mode="edge",
        edge_side="v0",
        align="left",
        params={"width_mm": 4.0, "depth_mm": 8.0, "offset_mm": 18.0},
    )
    mirrored_z = _mirror_panel_modifiers([groove], "Z", (16.0, 720.0, 500.0), 0)
    assert mirrored_z[0].edge_side == "v1"
    assert mirrored_z[0].align == "right"
