"""Тесты вспомогательных направляющих (Guide Lines), движка привязок (Snap Engine) и миграции .ncs v0.0.15."""

from __future__ import annotations

import json
import math
from pathlib import Path

from app.undo import (
    AddGuideCommand,
    AddGuidesBatchCommand,
    ClearPlaneGuidesCommand,
    RemoveGuideCommand,
    UndoStack,
)
from cad.guide_math import (
    clip_infinite_line_to_rect_2d,
    compute_parallel_offset,
    intersect_line_segment_2d,
    intersect_lines_2d,
    project_point_to_line_2d,
    quantize_angle_deg,
    snap_round,
)
from domain.guides import (
    GuideManager,
    compute_divide_span_guides,
    new_guide_id,
    parse_guide_inline_input,
    safe_eval_expr,
)
from domain.issues import check_scene_issues
from domain.snap_engine import SceneSnapCache, SnapEngine, SnapType
from infra.project_io import (
    create_autosave_snapshot,
    load_autosave,
    load_project,
    migrate_project_dict,
    save_project,
    write_autosave_snapshot,
)
from infra.version import FORMAT_VERSION
from models.bounding_frame import BoundingFrame
from models.guide import (
    PLANE_XY_FRONT,
    PLANE_XZ_TOP,
    GuideLine,
    make_standard_workplane,
    plane_id_for_view,
)
from models.panel import Block, Panel


def _ortho_camera(pt: tuple[float, float, float]) -> tuple[float, float, float]:
    """Простая ортографическая камера XY (1 мм = 1 px) для быстрых unit-тестов."""
    return (float(pt[0]), float(pt[1]), 0.5)


def test_intersect_lines():
    """Перпендикулярные и наклонные линии пересекаются; параллельные возвращают None."""
    p_perp = intersect_lines_2d((0.0, 100.0), (1.0, 0.0), (250.0, 0.0), (0.0, 1.0))
    assert p_perp is not None
    assert math.isclose(p_perp[0], 250.0, abs_tol=1e-9)
    assert math.isclose(p_perp[1], 100.0, abs_tol=1e-9)

    p_diag = intersect_lines_2d((0.0, 0.0), (1.0, 1.0), (0.0, 100.0), (1.0, -1.0))
    assert p_diag is not None
    assert math.isclose(p_diag[0], 50.0, abs_tol=1e-9)
    assert math.isclose(p_diag[1], 50.0, abs_tol=1e-9)

    assert intersect_lines_2d((0.0, 0.0), (1.0, 0.0), (0.0, 50.0), (1.0, 0.0)) is None
    assert intersect_lines_2d((0.0, 0.0), (1.0, 1.0), (10.0, 20.0), (-2.0, -2.0)) is None


def test_snap_round():
    """Санитайзер убирает float-хвосты и -0.0."""
    assert snap_round(1172.9999834819392) == 1173.0
    res_zero = snap_round(-0.0)
    assert res_zero == 0.0
    assert math.copysign(1.0, res_zero) > 0.0
    assert snap_round(-1e-12) == 0.0
    assert snap_round(16.004) == 16.0
    assert snap_round(16.006) == 16.01
    assert snap_round(0.45) == 0.45


def test_safe_eval_expr():
    """Безопасный AST-парсер вычисляет арифметику и запятую и блокирует инъекции/деление на 0."""
    assert safe_eval_expr("(1200-32-2)/2") == 583.0
    assert safe_eval_expr("350,5 + 10") == 360.5
    assert safe_eval_expr("-250") == -250.0
    assert safe_eval_expr("__import__('os')") is None
    assert safe_eval_expr("100 / 0") is None
    assert safe_eval_expr("100 + * 5") is None
    assert safe_eval_expr("") is None


def test_guide_inline_parser():
    """Парсер inline-ввода распознаёт отступы/формулы и команду /N."""
    s1 = parse_guide_inline_input("(1200-32-2)/2")
    assert s1.is_valid and s1.kind == "offset" and s1.value_mm == 583.0

    s2 = parse_guide_inline_input("/4")
    assert s2.is_valid and s2.kind == "divide" and s2.divide_count == 4

    s_bad = parse_guide_inline_input("/1")
    assert not s_bad.is_valid and s_bad.kind == "invalid"

    s_empty = parse_guide_inline_input("   ")
    assert s_empty.kind == "empty"


def test_snap_priority():
    """При наличии VERTEX, GUIDE_EDGE и INTERSECTION в радиусе 14 px выбирается INTERSECTION."""
    blk = Block("Корпус")
    # Панель с вершиной в (100, 100, 0)
    blk.add_panel(Panel("Стенка", 100.0, 100.0, 0.0, 16.0, 500.0, 300.0))
    cache = SceneSnapCache()
    cache.sync([blk])

    gm = GuideManager()
    # Пересечение двух направляющих в (104, 102) — в радиусе 14 px от (101, 101)
    gm.add_guide(GuideLine("g1", PLANE_XY_FRONT, (0.0, 102.0), (1.0, 0.0)))
    gm.add_guide(GuideLine("g2", PLANE_XY_FRONT, (104.0, 0.0), (0.0, 1.0)))

    wp = make_standard_workplane(PLANE_XY_FRONT)
    eng = SnapEngine()
    res = eng.resolve(
        (103.0, 102.5),
        wp,
        _ortho_camera,
        guide_manager=gm,
        snap_cache=cache,
        snap_radius_px=14.0,
        cursor_world_on_plane=(103.0, 102.5, 0.0),
    )
    assert res is not None
    assert res.snap_type == SnapType.INTERSECTION
    assert res.plane_uv == (104.0, 102.0)


def test_snap_hysteresis():
    """При сдвиге курсора на 1 px активная привязка не перескакивает на соседнего кандидата."""
    blk = Block("Тест")
    # Две панели с вершинами на (100, 100) и (101.5, 100) (близко по экрану)
    blk.add_panel(Panel("П1", 100.0, 100.0, 0.0, 16.0, 200.0, 100.0))
    blk.add_panel(Panel("П2", 101.5, 100.0, 0.0, 16.0, 200.0, 100.0))
    cache = SceneSnapCache()
    cache.sync([blk])

    wp = make_standard_workplane(PLANE_XY_FRONT)
    eng = SnapEngine()

    res1 = eng.resolve((100.2, 100.0), wp, _ortho_camera, snap_cache=cache, snap_radius_px=14.0)
    assert res1 is not None
    assert res1.plane_uv == (100.0, 100.0)
    first_id = res1.target_id

    # Сдвиг курсора на 1 px ближе ко второй вершине (101.2 ближе к 101.5, чем к 100.0)
    res2 = eng.resolve((101.2, 100.0), wp, _ortho_camera, snap_cache=cache, snap_radius_px=14.0)
    assert res2 is not None
    assert res2.target_id == first_id


def test_divide_span():
    """Команда /4 на проёме 1000 мм создаёт 3 линии (250, 500, 750) одной транзакцией Undo/Redo."""
    gm = GuideManager()
    wp = make_standard_workplane(PLANE_XY_FRONT)
    g_bottom = gm.add_guide(GuideLine("g_bot", PLANE_XY_FRONT, (0.0, 0.0), (1.0, 0.0)))
    gm.add_guide(GuideLine("g_top", PLANE_XY_FRONT, (0.0, 1000.0), (1.0, 0.0)))

    created, span = compute_divide_span_guides(
        g_bottom.origin,
        g_bottom.direction,
        side_point=(200.0, 300.0),
        divide_count=4,
        plane=wp,
        guide_manager=gm,
        source_id=g_bottom.id,
    )
    assert span == 1000.0
    assert len(created) == 3
    assert [g.origin[1] for g in created] == [250.0, 500.0, 750.0]

    stack = UndoStack()
    cmd = AddGuidesBatchCommand(gm, created, "Деление /4")
    stack.push(cmd, execute=True)
    assert gm.count(PLANE_XY_FRONT) == 5

    stack.undo()
    assert gm.count(PLANE_XY_FRONT) == 2

    stack.redo()
    assert gm.count(PLANE_XY_FRONT) == 5
    ys = sorted(g.origin[1] for g in gm.guides_for_plane(PLANE_XY_FRONT))
    assert ys == [0.0, 250.0, 500.0, 750.0, 1000.0]


def test_guide_angle_quantization_and_math():
    """Углы 0/45/90/135/180 притягиваются в допуске ±0.5°, clip и projection работают точно."""
    assert quantize_angle_deg(0.3) == 0.0
    assert quantize_angle_deg(45.4) == 45.0
    assert quantize_angle_deg(89.6) == 90.0
    assert quantize_angle_deg(135.4) == 135.0
    assert quantize_angle_deg(179.7) == 180.0
    assert quantize_angle_deg(22.0) == 22.0

    # Пересечение направляющей с конечным отрезком
    hit = intersect_line_segment_2d((50.0, 0.0), (0.0, 1.0), (0.0, 120.0), (100.0, 120.0))
    assert hit is not None and math.isclose(hit[0], 50.0) and math.isclose(hit[1], 120.0)
    assert intersect_line_segment_2d((150.0, 0.0), (0.0, 1.0), (0.0, 120.0), (100.0, 120.0)) is None

    # Проекция и смещение
    proj = project_point_to_line_2d((30.0, 80.0), (0.0, 20.0), (1.0, 0.0))
    assert proj == (30.0, 20.0)
    off_orig = compute_parallel_offset((0.0, 0.0), (1.0, 0.0), (10.0, 50.0), 100.0)
    assert off_orig == (0.0, 100.0)

    # Обрезка бесконечной линии по прямоугольнику
    clipped = clip_infinite_line_to_rect_2d((50.0, 50.0), (1.0, 0.0), 0.0, 0.0, 200.0, 100.0)
    assert clipped == ((0.0, 50.0), (200.0, 50.0))


def test_guide_manager_crud_visibility_and_undo():
    """GuideManager и Undo-команды (add/remove/clear_plane/visibility) работают обратимо."""
    gm = GuideManager()
    stack = UndoStack()
    g1 = GuideLine(new_guide_id(), PLANE_XY_FRONT, (0.0, 100.0), (1.0, 0.4))
    g2 = GuideLine(new_guide_id(), PLANE_XZ_TOP, (50.0, 0.0), (0.0, 1.0))

    stack.push(AddGuideCommand(gm, g1), execute=True)
    stack.push(AddGuideCommand(gm, g2), execute=True)
    assert gm.count(PLANE_XY_FRONT) == 1
    assert gm.count(PLANE_XZ_TOP) == 1

    # Видимость плоскости
    gm.set_plane_visibility(PLANE_XY_FRONT, False)
    assert gm.guides_for_plane(PLANE_XY_FRONT, only_visible=True) == []
    gm.set_plane_visibility(PLANE_XY_FRONT, True)
    assert len(gm.guides_for_plane(PLANE_XY_FRONT, only_visible=True)) == 1

    # Update
    updated = gm.update_guide(g1.id, offset_mm=120.0)
    assert updated is not None and updated.offset_mm == 120.0

    # Удаление и откат
    stack.push(RemoveGuideCommand(gm, g1.id), execute=True)
    assert gm.count(PLANE_XY_FRONT) == 0
    stack.undo()
    assert gm.count(PLANE_XY_FRONT) == 1

    # Очистка плоскости одной транзакцией
    stack.push(ClearPlaneGuidesCommand(gm, PLANE_XY_FRONT), execute=True)
    assert gm.count(PLANE_XY_FRONT) == 0
    assert gm.count(PLANE_XZ_TOP) == 1
    stack.undo()
    assert gm.count(PLANE_XY_FRONT) == 1

    assert plane_id_for_view("front") == PLANE_XY_FRONT
    assert plane_id_for_view("top") == PLANE_XZ_TOP


def test_scene_snap_cache_guide_edge_intersection_and_isolation():
    """SnapEngine находит пересечение направляющей с ребром панели; направляющие не попадают в BOM/issues."""
    blk = Block("Шкаф")
    blk.add_panel(Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 560.0))
    bf = BoundingFrame(600.0, 720.0, 560.0)

    cache = SceneSnapCache()
    cache.sync([blk], bounding_frame=bf)
    assert len(cache.vertices) > 0
    assert len(cache.edges) > 0

    gm = GuideManager()
    # Горизонтальная направляющая Y=350 пересекает левое/правое ребро боковины X=0 и X=16
    gm.add_guide(GuideLine("gh", PLANE_XY_FRONT, (0.0, 350.0), (1.0, 0.0)))

    wp = make_standard_workplane(PLANE_XY_FRONT, bf)
    eng = SnapEngine()
    res = eng.resolve(
        (16.0, 350.0),
        wp,
        _ortho_camera,
        guide_manager=gm,
        snap_cache=cache,
        snap_radius_px=14.0,
        cursor_world_on_plane=(16.0, 350.0, 0.0),
    )
    assert res is not None
    assert res.snap_type == SnapType.INTERSECTION
    assert res.plane_uv == (16.0, 350.0)

    # Направляющие изолированы от панелей и проверки технологичности
    assert len(blk.panels) == 1
    issues = check_scene_issues([blk], include_collisions=False)
    assert all("guide" not in i.code for i in issues)


def test_project_migration_0_0_14_to_0_0_15_and_roundtrip(tmp_path: Path):
    """Миграция v0.0.14 -> v0.0.15 и круговое сохранение/загрузка (и автосохранение) направляющих."""
    legacy_v14 = {
        "format": "NestCraft",
        "version": "0.0.14",
        "name": "Шкаф v14",
        "order_number": "",
        "bounding_frame": None,
        "workspace_mode": "product",
        "room_workspace": None,
        "blocks": [],
    }
    migrated, steps = migrate_project_dict(legacy_v14, in_place=False)
    assert steps == ["0.0.14 -> 0.0.15", "0.0.15 -> 0.0.16"]
    assert migrated["version"] == FORMAT_VERSION == "0.0.16"
    assert migrated["guides"] == []
    assert migrated["guide_plane_visibility"] == {}

    gm = GuideManager()
    gm.add_guide(GuideLine("g1", PLANE_XY_FRONT, (0.0, 100.0), (1.0, 0.0), offset_mm=100.0))
    gm.add_guide(GuideLine("g2", PLANE_XZ_TOP, (250.0, 0.0), (0.0, 1.0), offset_mm=250.0))
    gm.set_plane_visibility(PLANE_XZ_TOP, False)

    blk = Block("Модуль")
    blk.add_panel(Panel("Дно", 0.0, 100.0, 0.0, 600.0, 16.0, 560.0))

    ncs_path = tmp_path / "with_guides.ncs"
    save_project(
        ncs_path,
        [blk],
        "Тест направляющих",
        guides=gm.all_guides(),
        guide_plane_visibility=dict(gm._plane_visibility),
    )
    raw = json.loads(ncs_path.read_text(encoding="utf-8"))
    assert raw["version"] == FORMAT_VERSION
    assert len(raw["guides"]) == 2
    assert raw["guide_plane_visibility"] == {PLANE_XZ_TOP: False}

    loaded = load_project(ncs_path)
    assert len(loaded.guides) == 2
    assert loaded.guides[0].id == "g1"
    assert loaded.guides[0].origin == (0.0, 100.0)
    assert loaded.guide_plane_visibility == {PLANE_XZ_TOP: False}

    # Автосохранение тоже сохраняет и восстанавливает направляющие
    auto_path = tmp_path / "autosave_recovery_guides.ncs"
    snap = create_autosave_snapshot(
        [blk],
        project_name="Тест направляющих",
        original_path=ncs_path,
        guides=gm.all_guides(),
        guide_plane_visibility=dict(gm._plane_visibility),
        autosave_path=auto_path,
        pid=99991,
    )
    write_autosave_snapshot(snap, autosave_path=auto_path)
    auto_res, _meta = load_autosave(autosave_path=auto_path)
    assert len(auto_res.guides) == 2
    assert auto_res.guide_plane_visibility == {PLANE_XZ_TOP: False}
