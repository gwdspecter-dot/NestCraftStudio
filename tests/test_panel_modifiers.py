"""Тесты подсистемы параметрических обработок панели и Конструктора обработок.

Покрывает:
- чистые модели `PanelModifier` (нормализация, сериализация, подпись, бокс паза);
- пресеты, формулы с толщиной `t` и JSON-персистентность Конструктора обработок;
- 2D/3D-геометрию выбора грани по лучу (включая повёрнутые панели), привязки, прямой ввод и валидацию;
- совместимость с присадкой, стыками, кромками и реестром замечаний (`domain/issues.py`);
- стек Undo/Redo (`SetPanelModifiersCommand`), пересборку `ParametricCabinet.rebuild()`,
  зеркалирование (`build_mirror_panel`), буфер обмена (`app/clipboard.py`) и миграцию `.ncs` `0.0.13 -> 0.0.14`;
- `@pytest.mark.slow`: реальные объёмы B-Rep в `build123d`;
- `@pytest.mark.gui`: диалог `MachiningConstructorDialog` и виджет `PanelModifiersWidget`.
"""

from __future__ import annotations

import contextlib
import importlib
import json
import math
import sys
import tempfile
from pathlib import Path

try:
    import pytest
except ImportError:  # pragma: no cover — позволяет прямой запуск через python3 без pytest
    class _DummyMark:
        @staticmethod
        def slow(fn):
            return fn

        @staticmethod
        def gui(fn):
            return fn

    class _DummyPytest:
        mark = _DummyMark()

    pytest = _DummyPytest()

from app.clipboard import capture_selection, materialize, set_anchor
from app.undo import SetPanelModifiersCommand, UndoStack
from cad.array_mirror import build_mirror_panel
from domain.issues import (
    check_holes_in_grooves_in_blocks,
    check_panel_modifiers_in_blocks,
)
from domain.joint import JointRecord
from domain.machining_constructor import (
    load_machining_rows,
    reset_machining_rows,
    save_machining_rows,
)
from domain.machining_geom import (
    build_modifier_from_interaction,
    is_plate_face,
    local_point_to_face_uv,
    parse_machining_direct_input,
    pick_panel_face_by_ray,
    ray_hit_panel_face_plane,
    snap_groove_segment_end,
    snap_uv_on_face,
    uv_to_local_point,
    validate_panel_modifiers_geometry,
)
from domain.machining_params import (
    MACHINING_TYPE_ORDER,
    apply_machining_cell_input,
    default_machining_rows,
    preset_to_placement_spec,
    validate_machining_row,
)
from infra.project_io import load_project, migrate_project_dict, save_project
from infra.version import FORMAT_VERSION
from models.panel import Block, Panel, ParametricCabinet
from models.panel_modifiers import (
    MODIFIER_KINDS,
    PanelModifier,
    groove_modifier_local_box,
)


def _make_panel(
    name: str = "Деталь",
    x: float = 0.0,
    y: float = 0.0,
    z: float = 0.0,
    w: float = 600.0,
    h: float = 16.0,
    d: float = 500.0,
    tax: int = 1,
) -> Panel:
    return Panel(
        name,
        x,
        y,
        z,
        w,
        h,
        d,
        thickness_axis=tax,
        rebuild=False,
    )


# ── 1. Модели PanelModifier ───────────────────────────────────


def test_panel_modifier_roundtrip_and_clone_uids():
    """Сериализация/десериализация всех 6 типов обработок и генерация новых UID при clone."""
    samples = [
        PanelModifier(kind="corner_fillet", label="R30", corner="u1_v0", params={"radius_mm": 30.0}),
        PanelModifier(kind="corner_chamfer", label="Скос", corner="u0_v1", params={"d_u_mm": 40.0, "d_v_mm": 25.0}),
        PanelModifier(
            kind="corner_notch",
            label="Труба",
            corner="u1_v1",
            face_side="+",
            params={"size_u_mm": 80.0, "size_v_mm": 60.0, "inner_radius_mm": 10.0, "through": True},
        ),
        PanelModifier(
            kind="groove",
            label="ХДФ",
            face="Y+",
            mode="edge",
            edge_side="v0",
            align="center",
            params={"width_mm": 4.0, "depth_mm": 6.0, "offset_mm": 16.0},
        ),
        PanelModifier(
            kind="rect_cutout",
            label="Мойка",
            face="Y+",
            anchor="center",
            params={"size_u_mm": 200.0, "size_v_mm": 150.0, "corner_radius_mm": 12.0, "through": True},
        ),
        PanelModifier(
            kind="circle_cutout",
            label="Кабель-канал",
            face="Y+",
            anchor="u0_v0",
            params={"offset_u_mm": 80.0, "offset_v_mm": 80.0, "diameter_mm": 60.0, "through": True},
        ),
    ]
    assert {m.kind for m in samples} == set(MODIFIER_KINDS)

    for m in samples:
        d = m.to_dict()
        restored = PanelModifier.from_dict(d)
        assert restored.uid == m.uid
        assert restored.kind == m.kind
        assert restored.signature() == m.signature()
        copied = m.clone(new_uid=True)
        assert copied.uid != m.uid
        assert copied.signature() == m.signature()


def test_groove_modifier_local_box_and_hole_collision():
    """Паз-модификатор корректно строится в локальном боксе и детектирует попадание отверстий."""
    panel = _make_panel("Полка", 0, 0, 0, 600.0, 16.0, 500.0, tax=1)
    g_mod = PanelModifier(
        kind="groove",
        face="Y-",
        mode="edge",
        edge_side="v0",
        params={"width_mm": 4.0, "depth_mm": 8.0, "offset_mm": 16.0},
    )
    box = groove_modifier_local_box(g_mod, panel.width, panel.height, panel.depth, panel.thickness_axis)
    assert box is not None
    gx, gy, gz, gw, gh, gd = box
    assert math.isclose(gx, 0.0, abs_tol=1e-4) and math.isclose(gw, 600.0, abs_tol=1e-4)
    assert math.isclose(gy, 0.0, abs_tol=1e-4) and math.isclose(gh, 8.0, abs_tol=1e-4)
    assert math.isclose(gz, 14.0, abs_tol=1e-4) and math.isclose(gd, 4.0, abs_tol=1e-4)

    panel.modifiers = [g_mod]
    # Отверстие, заходящее в зону паза z=16, y=0..10
    assert panel.check_hole_groove_collision((300.0, 0.0, 16.0, 4.0, 10.0, "Y")) is True
    # Отверстие вдали от паза
    assert panel.check_hole_groove_collision((300.0, 0.0, 250.0, 4.0, 10.0, "Y")) is False
    # Отключённый модификатор не вызывает столкновений
    g_mod.enabled = False
    assert panel.check_hole_groove_collision((300.0, 0.0, 16.0, 4.0, 10.0, "Y")) is False


# ── 2. Пресеты, формулы и JSON-хранилище Конструктора обработок


def test_machining_params_formulas_and_json_persistence(tmp_path: Path | None = None):
    """Формулы с толщиной плиты `t`, валидация и атомарное сохранение пресетов в JSON."""
    if tmp_path is None:
        with tempfile.TemporaryDirectory() as td:
            test_machining_params_formulas_and_json_persistence(Path(td))
            return

    for kind in MACHINING_TYPE_ORDER:
        rows = default_machining_rows(kind, panel_thickness=18.0)
        assert len(rows) >= 1
        for r in rows:
            errs = validate_machining_row(r, panel_thickness=18.0)
            assert errs == [], f"Неожиданные ошибки пресета {kind}: {errs}"
            spec = preset_to_placement_spec(r, panel_thickness=18.0)
            assert spec["kind"] == kind

    # Проверка формулы от толщины плиты t (например глубина паза =t/2)
    groove_rows = default_machining_rows("groove", panel_thickness=16.0)
    row = groove_rows[0]
    ok, msg = apply_machining_cell_input(row, "depth_mm", "=t/2", panel_thickness=16.0)
    assert ok, msg
    assert math.isclose(float(row.values["depth_mm"]), 8.0, abs_tol=1e-6)
    spec_18 = preset_to_placement_spec(row, panel_thickness=18.0)
    assert math.isclose(float(spec_18["params"]["depth_mm"]), 9.0, abs_tol=1e-6)

    # Сохранение / загрузка / сброс JSON в изолированном каталоге
    save_machining_rows("groove", groove_rows, data_dir=tmp_path)
    loaded = load_machining_rows("groove", panel_thickness=20.0, data_dir=tmp_path)
    assert len(loaded) == len(groove_rows)
    assert math.isclose(float(loaded[0].values["depth_mm"]), 10.0, abs_tol=1e-6)

    reset_rows = reset_machining_rows("groove", panel_thickness=16.0, data_dir=tmp_path)
    assert len(reset_rows) >= 1


# ── 3. Геометрия 3D-взаимодействия (лучи, повороты, привязки, ввод)


def test_machining_geom_ray_pick_uv_and_rotation():
    """Выбор грани по лучу и круговое преобразование UV ↔ локальные координаты (включая поворот)."""
    panel = _make_panel("Крышка", 100.0, 200.0, 50.0, 600.0, 16.0, 400.0, tax=1)
    assert is_plate_face(panel, "Y+")
    assert is_plate_face(panel, "Y-")
    assert not is_plate_face(panel, "X+")

    # Луч сверху вниз в центр грани Y+
    hit = pick_panel_face_by_ray(panel, (400.0, 500.0, 250.0), (0.0, -1.0, 0.0))
    assert hit is not None
    face, _t, _wpt, (u, v) = hit
    assert face == "Y+"
    assert math.isclose(u, 300.0, abs_tol=1e-3)
    assert math.isclose(v, 200.0, abs_tol=1e-3)

    # Круговое преобразование по всем 6 граням
    for f in ("X+", "X-", "Y+", "Y-", "Z+", "Z-"):
        lx, ly, lz = uv_to_local_point(panel, f, 10.0, 12.0, depth_into=0.0)
        ru, rv = local_point_to_face_uv(panel, f, lx, ly, lz)
        assert math.isclose(ru, 10.0, abs_tol=1e-4)
        assert math.isclose(rv, 12.0, abs_tol=1e-4)

    # Пересечение луча с плоскостью грани для повёрнутой панели (rz = 90°)
    rot_panel = _make_panel("Повёрнутая", 0.0, 0.0, 0.0, 400.0, 16.0, 300.0, tax=1)
    rot_panel.rz = 90.0
    # Центр грани Y+ в локальных координатах (200, 16, 150)
    wx, wy, wz = rot_panel.local_to_world(200.0, 16.0, 150.0)
    # Луч снаружи вдоль -X в точку (wx, wy, wz) (после rz=90 локальная +Y смотрит в -X)
    uv_rot = ray_hit_panel_face_plane(rot_panel, "Y+", (wx - 100.0, wy, wz), (1.0, 0.0, 0.0))
    assert uv_rot is not None
    assert math.isclose(uv_rot[0], 200.0, abs_tol=1e-2)
    assert math.isclose(uv_rot[1], 150.0, abs_tol=1e-2)


def test_machining_geom_snaps_direct_input_and_builder():
    """Привязки к центру/кромке/орто, прямой ввод размеров и сборка модификаторов."""
    su, sv, tag = snap_uv_on_face(304.0, 248.0, 600.0, 500.0, center_tol=10.0)
    assert math.isclose(su, 300.0, abs_tol=1e-4)
    assert math.isclose(sv, 250.0, abs_tol=1e-4)
    assert "ЦЕНТР" in tag

    eu, ev = snap_groove_segment_end(50.0, 100.0, 400.0, 118.0, 600.0, 500.0, ortho_lock=True)
    assert math.isclose(ev, 100.0, abs_tol=1e-4)

    assert parse_machining_direct_input("50") == (50.0, None)
    assert parse_machining_direct_input("150x80") == (150.0, 80.0)
    assert parse_machining_direct_input("t/2", panel_thickness=16.0) == (8.0, None)
    assert parse_machining_direct_input("bad_expr") is None

    panel = _make_panel("Столешница", 0, 0, 0, 800.0, 32.0, 600.0, tax=1)
    # Проверка swap A<->B для фаски и 2-точечного паза
    chamfer = build_modifier_from_interaction(
        {"kind": "corner_chamfer", "name": "Скос", "params": {"d_u_mm": 60.0, "d_v_mm": 30.0}},
        panel,
        "Y+",
        corner="u0_v0",
        swapped_ab=True,
    )
    assert chamfer.params["d_u_mm"] == 30.0 and chamfer.params["d_v_mm"] == 60.0

    seg_groove = build_modifier_from_interaction(
        {"kind": "groove", "name": "Паз", "mode": "segment", "params": {"width_mm": 6.0, "depth_mm": 8.0}},
        panel,
        "X+",  # паз прямо в торец!
        align="left",
        start_uv=(5.0, 50.0),
        cursor_uv=(5.0, 450.0),
    )
    assert seg_groove.face == "X+"
    assert seg_groove.mode == "segment"
    assert seg_groove.align == "left"
    assert seg_groove.params["end_v_mm"] == 450.0


# ── 4. Диагностика и совместимость со стыками, присадкой и кромками


def test_modifier_issues_diagnostics_all_codes():
    """Проверяет выявление всех технологических замечаний по модификаторам и стыкам."""
    blk = Block("Модуль")
    side = _make_panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, tax=0)
    shelf = _make_panel("Полка", 16.0, 300.0, 0.0, 568.0, 16.0, 500.0, tax=1)
    blk.add_panel(side)
    blk.add_panel(shelf)

    # 1. Конфликт двух угловых обработок на одном угле + выход за пределы + ошибка B-Rep
    m_fillet_ok = PanelModifier(kind="corner_fillet", corner="u0_v0", params={"radius_mm": 12.0})
    m_fillet_dup = PanelModifier(kind="corner_chamfer", corner="u0_v0", params={"d_u_mm": 20.0, "d_v_mm": 20.0})
    m_oob = PanelModifier(
        kind="circle_cutout",
        face="Y+",
        anchor="u0_v0",
        params={"offset_u_mm": 10.0, "offset_v_mm": 10.0, "diameter_mm": 60.0, "through": True},
    )
    m_cut = PanelModifier(
        kind="rect_cutout",
        face="Y+",
        anchor="center",
        params={"offset_u_mm": 0.0, "offset_v_mm": 0.0, "size_u_mm": 120.0, "size_v_mm": 120.0, "through": True},
    )
    # Паз на полке в z=16, глубина 8
    m_groove = PanelModifier(
        kind="groove",
        face="Y-",
        mode="edge",
        edge_side="v0",
        params={"width_mm": 4.0, "depth_mm": 8.0, "offset_mm": 16.0},
    )
    shelf.modifiers = [m_fillet_ok, m_fillet_dup, m_oob, m_cut, m_groove]
    shelf.modifier_brep_errors = ["Тестовая ошибка B-Rep"]

    # Стык боковины с полкой
    jr = JointRecord(panel_a_uid=side.uid, panel_b_uid=shelf.uid)
    blk.joints.append(jr)

    # Отверстие внутри прямоугольного выреза (центр полки: x=284, z=250),
    # отверстие вплотную к краю выреза (x=284+60+4=348, rad=3 -> стенка 1 мм < 4 мм),
    # отверстие в пазу (z=16, y=0..10) и отверстие стыка (с joint_uid) в зоне выреза
    shelf.holes = [
        (284.0, 0.0, 250.0, 4.0, 16.0, "Y"),
        (348.0, 0.0, 250.0, 3.0, 16.0, "Y"),
        (120.0, 0.0, 16.0, 3.5, 10.0, "Y"),
        (284.0, 0.0, 250.0, 4.0, 16.0, "Y", jr.uid),
    ]

    # Имитируем толстую кромку 2 мм для проверки curved_edge_band_radius (R12 < 20)
    shelf.edges["top"] = "edge_pvc_2"
    shelf.get_edge_thickness = lambda _s: 2.0

    geom_issues = validate_panel_modifiers_geometry(shelf)
    geom_codes = {code for _sev, code, _msg in geom_issues}
    assert "modifier_conflict" in geom_codes
    assert "modifier_out_of_bounds" in geom_codes
    assert "curved_edge_band_radius" in geom_codes

    all_issues = check_panel_modifiers_in_blocks([blk])
    codes = {i.code for i in all_issues}
    assert "modifier_brep_failed" in codes
    assert "modifier_conflict" in codes
    assert "modifier_out_of_bounds" in codes
    assert "curved_edge_band_radius" in codes
    assert "hole_in_cutout" in codes
    assert "hole_near_cutout_edge" in codes
    assert "joint_clipped_by_modifier" in codes

    # Проверка check_holes_in_grooves_in_blocks на паз-модификатор при пустом legacy panel.grooves
    assert shelf.grooves == []
    groove_issues = check_holes_in_grooves_in_blocks([blk])
    assert any(i.code == "hole_in_groove" for i in groove_issues)


# ── 5. Undo/Redo, rebuild корпуса, зеркало, буфер обмена, миграция 0.0.14


def test_undo_redo_set_panel_modifiers_and_clean_state():
    """SetPanelModifiersCommand обратимо применяет/отменяет обработки и отслеживает is_clean."""
    panel = _make_panel("Фасад", 0, 0, 0, 400.0, 700.0, 16.0, tax=2)
    stack = UndoStack()
    stack.mark_clean()
    assert stack.is_clean()

    m1 = PanelModifier(kind="corner_fillet", corner="u0_v0", params={"radius_mm": 25.0})
    cmd = SetPanelModifiersCommand(panel, [], [m1], description="Скругление R25")
    stack.push(cmd, execute=True)
    assert len(panel.modifiers) == 1
    assert panel.modifiers[0].uid == m1.uid
    assert not stack.is_clean()

    stack.undo()
    assert panel.modifiers == []
    assert stack.is_clean()

    stack.redo()
    assert len(panel.modifiers) == 1
    assert panel.modifiers[0].uid == m1.uid
    assert not stack.is_clean()


def test_cabinet_rebuild_preserves_panel_modifiers():
    """ParametricCabinet.rebuild() не теряет обработки и их UID при изменении габаритов корпуса."""
    cab = ParametricCabinet("Тумба", width=600.0, height=720.0, depth=560.0)
    target = cab.panels[0]
    m = PanelModifier(kind="corner_fillet", corner="u1_v1", params={"radius_mm": 30.0})
    target.modifiers = [m]
    orig_uid = target.uid

    cab.width = 800.0
    cab.rebuild()
    rebuilt = next(p for p in cab.panels if p.uid == orig_uid)
    assert len(rebuilt.modifiers) == 1
    assert rebuilt.modifiers[0].uid == m.uid
    assert rebuilt.modifiers[0].params["radius_mm"] == 30.0


def test_mirror_panel_reflects_modifiers_across_axes():
    """Зеркальная копия отражает углы, грани, вырезы и пазы-модификаторы (при mirror_features=True)."""
    # Горизонтальная полка (tax=1 -> U=X, V=Z, T=Y)
    panel = _make_panel("Полка", 0.0, 300.0, 0.0, 600.0, 16.0, 400.0, tax=1)
    panel.modifiers = [
        PanelModifier(kind="corner_fillet", corner="u0_v0", params={"radius_mm": 25.0}),
        PanelModifier(
            kind="groove",
            face="X+",
            mode="edge",
            edge_side="v0",
            align="left",
            params={"width_mm": 4.0, "depth_mm": 6.0, "offset_mm": 15.0},
        ),
        PanelModifier(
            kind="rect_cutout",
            face="Y+",
            anchor="u0_v0",
            params={"offset_u_mm": 100.0, "offset_v_mm": 80.0, "size_u_mm": 80.0, "size_v_mm": 60.0},
        ),
    ]
    # Зеркало по X (отражает ось U и грань X+ -> X-)
    mirrored = build_mirror_panel(panel, axis="X", plane_coord=300.0, mirror_features=True, rebuild=False)
    assert len(mirrored.modifiers) == 3
    m_fil, m_grv, m_rect = mirrored.modifiers
    assert m_fil.uid != panel.modifiers[0].uid
    assert m_fil.corner == "u1_v0"
    assert m_grv.face == "X-"
    assert m_rect.anchor == "u1_v0"

    # Зеркало по Y (отражает ось толщины T -> грань Y+ -> Y-)
    mirrored_y = build_mirror_panel(panel, axis="Y", plane_coord=308.0, mirror_features=True, rebuild=False)
    assert mirrored_y.modifiers[2].face == "Y-"

    # Без отражения фич — модификаторы копируются без зеркалирования координат (с новыми UID)
    bare = build_mirror_panel(panel, axis="X", plane_coord=300.0, mirror_features=False, rebuild=False)
    assert len(bare.modifiers) == 3
    assert bare.modifiers[0].uid != panel.modifiers[0].uid
    assert bare.modifiers[0].corner == "u0_v0"
    assert bare.modifiers[1].face == "X+"
    assert bare.modifiers[2].anchor == "u0_v0"


def test_clipboard_copy_paste_remaps_modifier_uids():
    """Копирование и вставка панели генерируют новые UID для модификаторов копии."""
    blk = Block("Блок")
    p = _make_panel("Стенка", 0, 0, 0, 16.0, 720.0, 500.0, tax=0)
    m = PanelModifier(kind="circle_cutout", face="X+", params={"diameter_mm": 50.0})
    p.modifiers = [m]
    p.selected = True
    blk.add_panel(p)

    payload = capture_selection([blk])
    assert payload is not None
    set_anchor(payload, 0.0, 0.0, 0.0)
    new_blocks = materialize(payload, (200.0, 0.0, 0.0))
    assert len(new_blocks) == 1
    assert len(new_blocks[0].panels) == 1
    p_copy = new_blocks[0].panels[0]
    assert p_copy.uid != p.uid
    assert len(p_copy.modifiers) == 1
    assert p_copy.modifiers[0].uid != m.uid
    assert p_copy.modifiers[0].params["diameter_mm"] == 50.0


def test_project_migration_0_0_13_to_0_0_14_and_roundtrip(tmp_path: Path | None = None):
    """Миграция старого файла v0.0.13 -> v0.0.14 и круговой save/load с модификаторами."""
    if tmp_path is None:
        with tempfile.TemporaryDirectory() as td:
            test_project_migration_0_0_13_to_0_0_14_and_roundtrip(Path(td))
            return

    legacy_v13 = {
        "format": "NestCraft",
        "version": "0.0.13",
        "name": "Старый проект",
        "order_number": "",
        "bounding_frame": None,
        "workspace_mode": "product",
        "room_workspace": None,
        "blocks": [
            {
                "type": "block",
                "uid": "blk-1",
                "name": "Блок 1",
                "panels": [
                    {
                        "uid": "pan-1",
                        "name": "Полка",
                        "x": 0.0,
                        "y": 0.0,
                        "z": 0.0,
                        "width": 600.0,
                        "height": 16.0,
                        "depth": 400.0,
                        "thickness_axis": 1,
                    }
                ],
            }
        ],
    }
    migrated, steps = migrate_project_dict(legacy_v13, in_place=False)
    assert steps == ["0.0.13 -> 0.0.14", "0.0.14 -> 0.0.15", "0.0.15 -> 0.0.16", "0.0.16 -> 0.0.17", "0.0.17 -> 0.0.18"]
    assert migrated["version"] == FORMAT_VERSION
    assert migrated["blocks"][0]["panels"][0]["modifiers"] == []

    # Круговой save -> load всех 6 типов обработок
    blk = Block("Корпус")
    p = _make_panel("Столешница", 0, 0, 0, 1000.0, 32.0, 600.0, tax=1)
    p.modifiers = [
        PanelModifier(kind="corner_fillet", corner="u0_v0", params={"radius_mm": 40.0}),
        PanelModifier(kind="corner_chamfer", corner="u1_v0", params={"d_u_mm": 50.0, "d_v_mm": 30.0}),
        PanelModifier(kind="corner_notch", corner="u0_v1", params={"size_u_mm": 70.0, "size_v_mm": 70.0}),
        PanelModifier(kind="groove", face="Y-", mode="edge", edge_side="v1", params={"width_mm": 4.0, "depth_mm": 8.0, "offset_mm": 16.0}),
        PanelModifier(kind="rect_cutout", face="Y+", anchor="center", params={"size_u_mm": 300.0, "size_v_mm": 200.0, "corner_radius_mm": 10.0}),
        PanelModifier(kind="circle_cutout", face="Y+", anchor="u1_v1", params={"offset_u_mm": 120.0, "offset_v_mm": 120.0, "diameter_mm": 60.0}),
    ]
    blk.add_panel(p)

    ncs_path = tmp_path / "machined_project.ncs"
    save_project(ncs_path, [blk], "Тест обработок")
    raw = json.loads(ncs_path.read_text(encoding="utf-8"))
    assert raw["version"] == FORMAT_VERSION
    assert len(raw["blocks"][0]["panels"][0]["modifiers"]) == 6

    loaded = load_project(ncs_path)
    p_loaded = loaded.blocks[0].panels[0]
    assert len(p_loaded.modifiers) == 6
    assert [m.uid for m in p_loaded.modifiers] == [m.uid for m in p.modifiers]
    assert [m.signature() for m in p_loaded.modifiers] == [m.signature() for m in p.modifiers]


# ── 6. Slow-тесты на реальном ядре build123d ──────────────────


@contextlib.contextmanager
def _real_build123d_cad_kernel():
    """Временно убирает стаб build123d из conftest и загружает реальный OpenCASCADE/build123d."""
    saved_b123d = sys.modules.get("build123d")
    saved_cad_kernel = sys.modules.get("cad.cad_kernel")
    saved_mod_brep = sys.modules.get("cad.panel_modifiers_brep")
    try:
        if saved_b123d is not None and not getattr(saved_b123d, "__file__", None):
            sys.modules.pop("build123d", None)

        real_b123d = pytest.importorskip(
            "build123d",
            reason="Real build123d (OpenCASCADE) is required for slow B-Rep tests",
        )
        if not getattr(real_b123d, "__file__", None):
            pytest.skip("build123d is a stub, real OpenCASCADE package is not installed")

        sys.modules.pop("cad.panel_modifiers_brep", None)
        sys.modules.pop("cad.cad_kernel", None)
        cad_kernel_mod = importlib.import_module("cad.cad_kernel")
        cad_kernel_mod.CADKernel.clear_collision_cache()
        yield cad_kernel_mod.CADKernel
    finally:
        if saved_b123d is not None:
            sys.modules["build123d"] = saved_b123d
        if saved_mod_brep is not None:
            sys.modules["cad.panel_modifiers_brep"] = saved_mod_brep
        if saved_cad_kernel is not None:
            sys.modules["cad.cad_kernel"] = saved_cad_kernel
        cad_pkg = sys.modules.get("cad")
        if cad_pkg is not None:
            if saved_mod_brep is not None:
                cad_pkg.panel_modifiers_brep = saved_mod_brep
            if saved_cad_kernel is not None:
                cad_pkg.cad_kernel = saved_cad_kernel


@pytest.mark.slow
def test_brep_panel_modifiers_volumes_and_blind_pockets():
    """Проверяет реальные объёмы B-Rep после скругления, фаски, L-выреза, паза и карманов."""
    with _real_build123d_cad_kernel() as CADKernel:
        w, h, d = 600.0, 16.0, 400.0
        base_vol = w * h * d

        # 1. Скругление R50 на одном угле: ΔV = h * R² * (1 - π/4)
        fillet = PanelModifier(kind="corner_fillet", corner="u0_v0", params={"radius_mm": 50.0})
        errs: list[str] = []
        solid_f = CADKernel.build_panel_solid_data(
            0.0, 0.0, 0.0, w, h, d, modifiers=[fillet], thickness_axis=1, modifier_errors_out=errs
        )
        assert errs == [] and solid_f is not None
        expected_f = base_vol - h * (50.0 ** 2) * (1.0 - math.pi / 4.0)
        assert math.isclose(float(solid_f.volume), expected_f, abs_tol=2.0)

        # 2. Фаска 40×60 на угле: ΔV = h * 40 * 60 / 2
        chamfer = PanelModifier(kind="corner_chamfer", corner="u1_v0", params={"d_u_mm": 40.0, "d_v_mm": 60.0})
        errs.clear()
        solid_c = CADKernel.build_panel_solid_data(
            0.0, 0.0, 0.0, w, h, d, modifiers=[chamfer], thickness_axis=1, modifier_errors_out=errs
        )
        assert errs == [] and solid_c is not None
        expected_c = base_vol - h * (40.0 * 60.0 * 0.5)
        assert math.isclose(float(solid_c.volume), expected_c, abs_tol=2.0)

        # 3. Глухой круглый карман Ø60 глубиной 8 мм (не насквозь!)
        pocket = PanelModifier(
            kind="circle_cutout",
            face="Y+",
            anchor="center",
            params={"diameter_mm": 60.0, "through": False, "depth_mm": 8.0},
        )
        errs.clear()
        solid_p = CADKernel.build_panel_solid_data(
            0.0, 0.0, 0.0, w, h, d, modifiers=[pocket], thickness_axis=1, modifier_errors_out=errs
        )
        assert errs == [] and solid_p is not None
        expected_p = base_vol - math.pi * (30.0 ** 2) * 8.0
        assert math.isclose(float(solid_p.volume), expected_p, abs_tol=2.0)

        # 4. Паз в торец X+ шириной 4 мм, глубиной 10 мм вдоль всей длины Z=400
        edge_groove = PanelModifier(
            kind="groove",
            face="X+",
            mode="edge",
            edge_side="u0",
            params={"width_mm": 4.0, "depth_mm": 10.0, "offset_mm": 8.0},
        )
        errs.clear()
        solid_g = CADKernel.build_panel_solid_data(
            0.0, 0.0, 0.0, w, h, d, modifiers=[edge_groove], thickness_axis=1, modifier_errors_out=errs
        )
        assert errs == [] and solid_g is not None
        expected_g = base_vol - 4.0 * 10.0 * d
        assert math.isclose(float(solid_g.volume), expected_g, abs_tol=2.0)


# ── 7. GUI-тесты (PyQt6 headless) ─────────────────────────────


@pytest.mark.gui
def test_gui_machining_constructor_and_modifiers_widget(qapp, tmp_path):
    """Проверка открытия Конструктора обработок и списка обработок в PanelModifiersWidget."""
    from ui.machining_constructor_dialog import MachiningConstructorDialog
    from ui.panels.panel_modifiers_widget import PanelModifiersWidget

    dlg = MachiningConstructorDialog(panel_thickness=18.0)
    spec = dlg.selected_machining()
    assert spec is not None and spec["kind"] in MACHINING_TYPE_ORDER
    dlg.close()

    panel = _make_panel("Полка", 0, 0, 0, 600.0, 16.0, 400.0, tax=1)
    panel.modifiers = [
        PanelModifier(kind="corner_fillet", corner="u0_v0", params={"radius_mm": 20.0}),
    ]
    w = PanelModifiersWidget()
    w.set_panel(panel)
    assert w._list.count() == 1
    w.close()
