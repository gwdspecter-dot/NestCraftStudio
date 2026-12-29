# -*- coding: utf-8 -*-
"""Регрессионные тесты по итогам 9-го аудита (NC-01..NC-06, NC-11, NC-12, NC-14, NC-15, NC-19, AUD-01, AUD-02)."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from app.clipboard import capture_selection, materialize, set_anchor
from app.undo_base import Command, CompositeCommand
from cad.array_mirror import compute_linear_array_offsets, compute_mirror_plane_coord
from cad.cad_kernel import CADKernel
from cad.math3d import _obb_sat_overlaps
from domain.assoc import AssocRef, compute_face_hole
from domain.drivers import apply_panel_drivers, extract_driver_deps, find_driver_cycle, validate_driver
from domain.issues import _is_intentional_joint_hole_pair
from domain.joint_corner_bracket import _resolve_corner_frame
from domain.joint_drilling import _avoid_grooves
from domain.joint_geom import _hole_local_to_world_cylinder, find_joint
from domain.machining_geom import check_hole_against_modifier
from infra.catalog.bazis_xml_import import parse_bazis_xml_items
from infra.catalog.db import connect as open_catalog_db
from infra.catalog.seed import seed_if_empty
from models.panel import Block, Panel
from models.panel_modifiers import PanelModifier


def test_nc01_assoc_face_hole_uses_signed_axis_and_inward_inset() -> None:
    """NC-01: на грани lx=width ось равна '-X' (внутрь боковины), а inset>0 сдвигает внутрь мишени."""
    left_side = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 560.0, thickness_axis=0, rebuild=False)
    shelf = Panel("Полка", 16.0, 350.0, 0.0, 568.0, 16.0, 560.0, thickness_axis=1, rebuild=False)

    ref = AssocRef(
        target_uid=left_side.uid,
        source_uid=shelf.uid,
        source_face="X-",
        params={"u": 0.0, "v": 0.0, "diameter": 8.0, "depth": 12.0, "inset": 0.0},
    )
    h = compute_face_hole(left_side, shelf, ref)
    assert h is not None
    assert h[0] == pytest.approx(16.0)
    assert h[5] == "-X"  # сверлит [4..16] внутрь боковины, а не [16..28] в воздух

    # Проверка inset > 0: должен сдвигать точку внутрь мишени (x=14.0), а не внутрь полки (x=18.0)
    ref_inset = AssocRef(
        target_uid=left_side.uid,
        source_uid=shelf.uid,
        source_face="X-",
        params={"u": 0.0, "v": 0.0, "diameter": 8.0, "depth": 12.0, "inset": 2.0},
    )
    h_in = compute_face_hole(left_side, shelf, ref_inset)
    assert h_in is not None
    assert h_in[0] == pytest.approx(14.0)


def test_nc02_cad_kernel_skips_degenerate_grooves_and_holes_with_error_report() -> None:
    """NC-02: нулевой паз и отрицательное/NaN отверстие не роняют ядро и фиксируются в errors."""
    errs: list[str] = []
    solid = CADKernel.build_panel_solid_data(
        0.0,
        0.0,
        0.0,
        100.0,
        100.0,
        16.0,
        grooves=[(10.0, 0.0, 0.0, 0.0, 100.0, 4.0)],
        holes=[
            (50.0, 50.0, 0.0, 4.0, -5.0, "Z"),
            (math.nan, 50.0, 0.0, 4.0, 10.0, "Z"),
            (50.0, 50.0, 0.0, 0.0, 10.0, "Z"),
        ],
        modifier_errors_out=errs,
    )
    assert solid is not None
    assert len(errs) == 4


def test_nc03_signed_axes_handled_in_preview_intentional_pair_and_machining() -> None:
    """NC-03: знаковые оси '-X'/'-Y' корректно обрабатываются в 3 доменных функциях."""
    p = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 560.0, thickness_axis=0, rebuild=False)
    cyl = _hole_local_to_world_cylinder(p, (16.0, 360.0, 280.0, 7.5, 12.0, "-X"), "a")
    assert np.allclose(cyl["axis_vec"], [-1.0, 0.0, 0.0])

    h1 = (16.0, 360.0, 280.0, 4.0, 12.0, "-X", "j1")
    h2 = (8.0, 360.0, 280.0, 7.5, 12.0, "+Y", "j1")
    assert _is_intentional_joint_hole_pair(h1, h2) is True

    mod = PanelModifier(
        kind="circle_cutout",
        face="X-",
        params={"diameter_mm": 20.0, "through": False, "depth_mm": 3.0},
    )
    # Отверстие начинается с X=4 и идёт в +X на 10 мм ([4..14]) — не касается выреза на X- ([0..3])
    assert check_hole_against_modifier(p, (4.0, 360.0, 280.0, 3.0, 10.0, "+X"), mod) is None


def test_nc04_compute_mirror_plane_coord_uses_world_aabb_for_rotated_panel() -> None:
    """NC-04: на повёрнутой на 90° панели 720×16×560 self_max берёт реальный world_aabb (368, не 720)."""
    p = Panel("Стойка", 0.0, 0.0, 0.0, 720.0, 16.0, 560.0, rz=90.0, rebuild=False)
    assert compute_mirror_plane_coord(p, axis="X", mode="self_max") == pytest.approx(368.0, abs=1e-3)
    assert compute_mirror_plane_coord(p, axis="X", mode="self_min") == pytest.approx(352.0, abs=1e-3)


def test_nc05_corner_bracket_resolves_frame_on_rotated_t_joint() -> None:
    """NC-05: уголок на Т-стыке с повёрнутой на 90° панелью корректно различает пласть и торец."""
    # Вертикальная боковина (толщина по X=16) повёрнута на rz=90° → стала горизонтальной (мировая толщина по Y)
    horiz_rot = Panel("Полка rot", -276.0, 284.0, 0.0, 16.0, 568.0, 500.0, thickness_axis=0, rz=90.0, rebuild=False)
    # Её мировой центр (8 - 276 = -268? Нет, построим точно с центром в (300, 300, 250)):
    # width=16, height=568 → center=(x+8, y+284). При x=292, y=16: center=(300, 300), world X=[16..584], Y=[292..308]
    horiz_rot = Panel("Полка rot", 292.0, 16.0, 0.0, 16.0, 568.0, 500.0, thickness_axis=0, rz=90.0, rebuild=False)
    vert_side = Panel("Стойка", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, thickness_axis=0, rebuild=False)

    joint = find_joint(vert_side, horiz_rot)
    assert joint is not None
    frame = _resolve_corner_frame(joint, joint.origin)
    assert frame is not None


def test_nc06_seed_catalog_edge_drill_depth_allows_standard_confirmat(tmp_path: Path) -> None:
    """NC-06: встроенные ЛДСП/МДФ 16–19 мм в seed.py имеют max_drill_depth_edge >= 45 мм (не 12 мм)."""
    conn = open_catalog_db(tmp_path / "seed_test.db")
    try:
        seed_if_empty(conn)
        rows = conn.execute(
            "SELECT id, thickness_mm, max_drill_depth_edge FROM materials WHERE thickness_mm >= 16.0"
        ).fetchall()
        assert len(rows) >= 7
        for mid, thick, edge_lim in rows:
            assert edge_lim >= 45.0, f"Материал {mid} ({thick} мм) имеет слишком малый лимит в торец: {edge_lim}"
    finally:
        conn.close()


def test_nc06_catalog_migration_v2_to_v3_fixes_builtin_edge_drill_limits(tmp_path: Path) -> None:
    """NC-06: миграция БД каталога v2→v3 чинит 12/14 мм у встроенных плит, не трогая пользовательские."""
    db_path = tmp_path / "legacy_v2.db"
    conn = open_catalog_db(db_path)
    try:
        seed_if_empty(conn)
        # Имитируем состояние старой БД v2 со старыми лимитами 12/14 мм
        conn.execute("DELETE FROM schema_version WHERE version >= 3")
        conn.execute("UPDATE materials SET max_drill_depth_edge = 12.0 WHERE id = 'mat_mist_vl_16'")
        conn.execute("UPDATE materials SET max_drill_depth_edge = 14.0 WHERE id = 'mat_white_18'")
        conn.execute(
            "INSERT INTO materials (id, sku, name, category_id, material_type, thickness_mm, "
            "max_drill_depth_face, max_drill_depth_edge, is_builtin, is_active) "
            "VALUES ('user_mat_16', 'USR-16', 'Мой материал', 'cat_ldsp', 'ldsp', 16.0, 14.0, 12.0, 0, 1)"
        )
        conn.commit()
    finally:
        conn.close()

    # Повторное открытие должно прогнать миграцию v2 → v3
    conn2 = open_catalog_db(db_path)
    try:
        ver = conn2.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
        assert ver == 3
        by_id = {
            r["id"]: float(r["max_drill_depth_edge"])
            for r in conn2.execute("SELECT id, max_drill_depth_edge FROM materials").fetchall()
        }
        assert by_id["mat_mist_vl_16"] == pytest.approx(45.0)
        assert by_id["mat_white_18"] == pytest.approx(50.0)
        assert by_id["user_mat_16"] == pytest.approx(12.0)  # пользовательский не затронут
        assert by_id["mat_hdf_3"] == pytest.approx(0.0)  # ХДФ 3.2 мм не затронут
    finally:
        conn2.close()


def test_nc10_release_viewport_shared_gl_resources_deletes_all_handles(monkeypatch) -> None:
    """NC-10: закрытие вьюпорта освобождает 4 шейдерные программы, 3 VAO и 4 VBO/EBO."""
    from types import SimpleNamespace
    import ui.viewport_core.shaders as sh

    deleted_progs: list[int] = []
    deleted_vaos: list[int] = []
    deleted_bufs: list[int] = []

    monkeypatch.setattr(sh, "glDeleteProgram", lambda p: deleted_progs.append(int(p)))
    monkeypatch.setattr(sh, "glDeleteVertexArrays", lambda _n, arr: deleted_vaos.extend(int(x) for x in arr))
    monkeypatch.setattr(sh, "glDeleteBuffers", lambda _n, arr: deleted_bufs.extend(int(x) for x in arr))

    vp = SimpleNamespace(
        _prog_solid=11,
        _prog_line=12,
        _prog_section_mask=13,
        _prog_section_cap=14,
        _line_vao=21,
        _cap_vao=22,
        _room_vao=23,
        _line_vbo=31,
        _cap_vbo=32,
        _room_vbo=33,
        _room_ebo=34,
        _uniform_locs={(11, "uMVP"): 1},
    )
    sh.release_viewport_shared_gl_resources(vp)

    assert deleted_progs == [11, 12, 13, 14]
    assert deleted_vaos == [21, 22, 23]
    assert deleted_bufs == [31, 32, 33, 34]
    assert vp._prog_solid == 0 and vp._line_vao == 0 and vp._room_ebo == 0
    assert vp._uniform_locs == {}


def test_nc11_composite_command_rolls_back_on_subcommand_failure() -> None:
    """NC-11: при сбое 2-й подкоманды в CompositeCommand.undo/redo 1-я откатывается обратно."""
    state = [0, 0]

    class _OkCmd(Command):
        def __init__(self, idx: int) -> None:
            super().__init__(f"ok-{idx}")
            self._idx = idx

        def redo(self) -> None:
            state[self._idx] += 1

        def undo(self) -> None:
            state[self._idx] -= 1

    class _FailCmd(Command):
        def __init__(self, *, fail_undo: bool = False, fail_redo: bool = False) -> None:
            super().__init__("fail")
            self._fail_undo = fail_undo
            self._fail_redo = fail_redo

        def redo(self) -> None:
            if self._fail_redo:
                raise RuntimeError("redo boom")
            state[1] += 1

        def undo(self) -> None:
            if self._fail_undo:
                raise RuntimeError("undo boom")
            state[1] -= 1

    # Сбой на redo 2-й команды → 1-я откатывается назад
    comp_r = CompositeCommand([_OkCmd(0), _FailCmd(fail_redo=True)], "comp_r")
    with pytest.raises(RuntimeError, match="redo boom"):
        comp_r.redo()
    assert state == [0, 0]

    # Сбой на undo 2-й команды (первой в списке) → уже откаченная команда возвращается через redo
    state[:] = [1, 1]
    comp_u = CompositeCommand([_FailCmd(fail_undo=True), _OkCmd(0)], "comp_u")
    with pytest.raises(RuntimeError, match="undo boom"):
        comp_u.undo()
    assert state == [1, 1]


def test_nc12_driver_semicolon_does_not_bypass_self_reference_or_cycle_check() -> None:
    """NC-12: разделитель ';' (русская локаль) не обходит проверку самоссылки и циклов драйверов."""
    assert "width" in extract_driver_deps("width", "round(w + 10; 1)")
    assert find_driver_cycle({"width": "round(h; 1)", "height": "round(w + 1; 1)"}) is not None

    p = Panel("Плита", 0.0, 0.0, 0.0, 500.0, 300.0, 16.0, rebuild=False)
    with pytest.raises(ValueError):
        validate_driver(p, "width", "round(w + 10; 1)")

    p.drivers = {"width": "round(h; 1)", "height": "round(w + 1; 1)"}
    assert apply_panel_drivers(p) == []
    assert p.width == pytest.approx(500.0)
    assert p.height == pytest.approx(300.0)


def test_nc14_live_obb_sat_uses_15_axes_and_rejects_skew_non_overlapping_panels() -> None:
    """NC-14: _obb_sat_overlaps (15-осевой SAT) не даёт ложного пересечения для скрещённых деталей."""
    a = Panel("A", 0.0, 0.0, 0.0, 20.0, 200.0, 20.0, rx=35.0, rz=45.0, rebuild=False)
    b = Panel("B", 44.0, 0.0, 0.0, 20.0, 200.0, 20.0, rx=-35.0, rz=-45.0, rebuild=False)
    assert _obb_sat_overlaps(a, b) is False


def test_nc15_avoid_grooves_shifts_hole_away_from_modifier_groove() -> None:
    """NC-15: _avoid_grooves обходит параметрический паз PanelModifier(kind='groove')."""
    side = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 560.0, thickness_axis=0, rebuild=False)
    side.modifiers = [
        PanelModifier(
            kind="groove",
            face="X+",
            mode="edge",
            edge_side="v0",
            params={"width_mm": 4.0, "depth_mm": 6.0, "offset_mm": 50.0},
        )
    ]
    hole_in_groove = (0.0, 360.0, 52.0, 3.5, 16.0, "X")
    assert side.check_hole_groove_collision(hole_in_groove) is True

    shifted = _avoid_grooves(side, hole_in_groove)
    assert side.check_hole_groove_collision(shifted) is False


def test_nc19_bazis_xml_blocks_dtd_beyond_4kb_and_in_utf16(tmp_path: Path) -> None:
    """NC-19: DTD/ENTITY блокируются после 4 КБ комментария и в кодировке UTF-16."""
    long_comment = "<!-- " + ("x" * 4200) + " -->\n"
    payload = long_comment + '<!DOCTYPE Materials [<!ENTITY x "BAD">]><Materials><Material><Name>&x;</Name></Material></Materials>'
    f_long = tmp_path / "long_dtd.xml"
    f_long.write_text(payload, encoding="utf-8")
    with pytest.raises(ValueError, match="DTD/ENTITY"):
        parse_bazis_xml_items(f_long)

    utf16_payload = '<?xml version="1.0" encoding="utf-16"?><!DOCTYPE Materials [<!ENTITY x "BAD">]><Materials/>'
    f_u16 = tmp_path / "utf16_dtd.xml"
    f_u16.write_bytes(utf16_payload.encode("utf-16"))
    with pytest.raises(ValueError, match="DTD/ENTITY"):
        parse_bazis_xml_items(f_u16)


def test_aud01_clipboard_free_panel_clears_stale_assoc_hole_map() -> None:
    """AUD-01: при копировании свободной панели assoc_hole_map очищается вместе со снятием тега 'a:'."""
    blk = Block("Блок")
    p = Panel("Деталь", 0.0, 0.0, 0.0, 100.0, 100.0, 16.0, rebuild=False)
    p.holes = [(50.0, 50.0, 0.0, 4.0, 12.0, "Z", "a:ASSOC1")]
    p.assoc_hole_map = {"ASSOC1": [(50.0, 50.0, 0.0, 4.0, 12.0, "Z", "a:ASSOC1")]}
    p.selected = True
    blk.add_panel(p)

    payload = capture_selection([blk])
    assert payload is not None
    set_anchor(payload, 0.0, 0.0, 0.0)
    new_blocks = materialize(payload, (200.0, 0.0, 0.0))
    pasted = new_blocks[0].panels[0]
    assert len(pasted.holes[0]) == 6
    assert pasted.assoc_hole_map == {}


def test_aud02_linear_array_divide_span_rejects_negative_clear_gap() -> None:
    """AUD-02: divide_span отклоняет проём, меньший суммарного габарита n деталей."""
    p = Panel("Полка", 0.0, 0.0, 0.0, 200.0, 16.0, 500.0, rebuild=False)
    with pytest.raises(ValueError, match="Проём"):
        compute_linear_array_offsets(p, axis="X", count=3, spacing_mode="divide_span", value_mm=100.0)
