"""Регрессионные тесты для Пакета 3 (средний приоритет аудита)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.undo_joint_cmds import BatchPlaceJointsCommand
from domain.auto_fastener import AutoFastenerSession
from domain.guides import GuideManager
from domain.joint import JointRecord
from domain.joint_schemes import FastenerRef, JointScheme, LengthCountRule
from domain.snap_engine import SceneSnapCache, SnapEngine
from infra.catalog.bazis_xml_import import parse_bazis_xml_items
from infra.catalog.catalog_service import CatalogService
from infra.workspace import save_app_settings, settings_file_path
from models.cabinet import ParametricCabinet
from models.guide import PLANE_XY_FRONT, make_standard_workplane
from models.panel import Block, Panel
from ui.viewport_core.guide_tool import ViewportGuideToolMixin


def test_bazis_xml_rejects_dtd_supports_cp1251_and_sanitizes_numbers(tmp_path: Path) -> None:
    """Парсер БАЗИС XML отклоняет DTD, читает cp1251 и безопасно парсит пробелы/NaN/inf."""
    dtd_xml = tmp_path / "dtd.xml"
    dtd_xml.write_text(
        '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY x "y">]><Database></Database>',
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        parse_bazis_xml_items(dtd_xml)

    cp1251_xml = tmp_path / "cp1251.xml"
    cp1251_xml.write_bytes(
        (
            "<Database><Materials><Material>"
            "<Article>CP-1</Article><Name>Дуб Винтаж</Name>"
            "<Group_Name>ЛДСП</Group_Name><Thickness>16</Thickness>"
            "<Price>1 450,50</Price><Color_RGB>inf, 0, 0</Color_RGB>"
            "<Type_Group_Material>2</Type_Group_Material>"
            "</Material><Material>"
            "<Article>NAN-1</Article><Name>Тест NaN</Name>"
            "<Thickness>NaN</Thickness><Price>inf</Price>"
            "<Type_Group_Material>2</Type_Group_Material>"
            "</Material></Materials></Database>"
        ).encode("cp1251")
    )
    items = parse_bazis_xml_items(cp1251_xml)
    assert len(items) == 2
    assert items[0].name == "Дуб Винтаж"
    assert items[0].price == pytest.approx(1450.5)
    assert items[1].thickness_mm == pytest.approx(16.0)
    assert items[1].price == 0.0


def test_material_repo_empty_group_ids_returns_empty(tmp_path: Path) -> None:
    """Передача явного group_ids=[] должна возвращать [], а не всю таблицу."""
    cat = CatalogService(tmp_path / "catalog.db")
    cat.open()
    try:
        assert len(cat.list_materials(active_only=False)) > 0
        assert cat.list_materials(group_ids=[], active_only=False) == []
        assert cat.list_edges(group_ids=[], active_only=False) == []
    finally:
        cat.close()


def test_corrupt_settings_json_backed_up_before_overwrite(tmp_path: Path) -> None:
    """Повреждённый settings.json сохраняется в .corrupt.*.bak перед перезаписью."""
    sf = settings_file_path(tmp_path)
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.write_text("{broken json", encoding="utf-8")

    save_app_settings({"theme_mode": "dark"}, profile_dir=tmp_path)
    backups = list(sf.parent.glob("settings.json.corrupt.*.bak"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{broken json"


def test_panel_clone_preserves_missing_material_and_skips_rebuild(monkeypatch) -> None:
    """Panel.clone() сохраняет отсутствующий material_id и уважает rebuild=False."""
    p = Panel("Деталь", 0, 0, 0, 400, 300, 16, rebuild=False)
    p.material_id = "mat_deleted_999"
    p.material = "Удалённый ЛДСП"
    p.missing_material_id = "mat_deleted_999"

    rebuilds = {"n": 0}
    monkeypatch.setattr(Panel, "rebuild_geometry", lambda self: rebuilds.__setitem__("n", rebuilds["n"] + 1))

    c = p.clone(name="Копия", rebuild=False)
    assert rebuilds["n"] == 0
    assert c.missing_material_id == "mat_deleted_999"
    assert c.material_id == "mat_deleted_999"
    assert c.material == "Удалённый ЛДСП"


def test_cabinet_rebuild_keeps_thickness_axis_by_role_for_narrow_shelf() -> None:
    """Узкая полка (ширина < толщины) сохраняет thickness_axis=1 (Y) после rebuild()."""
    cab = ParametricCabinet("Бутылочница", width=150.0, height=720.0, depth=500.0, thickness=16.0, shelves_count=1)
    cab.width = 44.0  # inner_w = 12 мм < 16 мм
    cab.rebuild()
    shelf = next(p for p in cab.panels if p.role == "shelf_0")
    assert shelf.thickness_axis == 1


def test_batch_place_joints_command_deep_copies_params() -> None:
    """Мутация вложенного словаря в JointRecord.params не портит снимок BatchPlaceJointsCommand."""
    blk = Block("B")
    rec = JointRecord(
        panel_a_uid="a",
        panel_b_uid="b",
        preset_id="confirmat_2",
        params={"scheme": {"edge_offset_mm": 50.0}},
    )
    cmd = BatchPlaceJointsCommand([blk], [(blk, rec)])
    rec.params["scheme"]["edge_offset_mm"] = 999.0
    assert cmd.records[0][1].params["scheme"]["edge_offset_mm"] == 50.0


def test_auto_fastener_preserves_percent_edge_offset_until_overridden() -> None:
    """Схема с edge_offset_percent=True не должна принудительно превращаться в мм до ручной правки."""
    blk = Block("Корпус")
    side = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, rebuild=False)
    shelf = Panel("Полка", 16.0, 300.0, 0.0, 568.0, 16.0, 500.0, rebuild=False)
    blk.add_panel(side)
    blk.add_panel(shelf)

    pct_scheme = JointScheme(
        id="sch_pct",
        name="Процентная схема",
        main_fastener=FastenerRef(fastener_id="fst_conf_7x50", name="Конфирмат", diameter=5.0, depth=50.0),
        edge_offset_mm=15.0,
        edge_offset_percent=True,
        fix_edge_offset=False,
        length_rules=[LengthCountRule(max_length_mm=2000.0, count=2)],
    )
    sess = AutoFastenerSession([side, shelf], [blk], scheme=pct_scheme)
    eff = sess.effective_scheme()
    assert eff is not None
    assert eff.edge_offset_percent is True
    assert eff.fix_edge_offset is False

    # После явного изменения спинбокса пользователем — переключается на мм
    sess.set_overrides(edge_offset_mm=64.0)
    eff2 = sess.effective_scheme()
    assert eff2 is not None
    assert eff2.edge_offset_percent is False
    assert eff2.edge_offset_mm == pytest.approx(64.0)


def test_guide_tool_clears_cursor_uv_when_ray_misses() -> None:
    """При промахе луча и отсутствии снапа guide_cursor_uv должен сбрасываться в None."""

    class _DummyVP(ViewportGuideToolMixin):
        def __init__(self) -> None:
            self.guide_mode = True
            self.guide_state = "DRAG_ANGLE"
            self.guide_p1_uv = (0.0, 0.0)
            self.guide_cursor_world = (10.0, 20.0, 0.0)
            self.guide_cursor_uv = (10.0, 20.0)
            self.guide_snap_result = None
            self.guide_hover_edge = None
            self.guide_input_spec = None
            self.guide_preview_lines = []
            self.guide_preview_offset_mm = 0.0
            self.guide_preview_angle_deg = None
            self.guide_manager = GuideManager()
            self.scene_snap_cache = SceneSnapCache()
            self.snap_engine = SnapEngine()
            self.is_ortho = False
            self.guides_visible = True

        def _active_workplane(self):
            return make_standard_workplane(PLANE_XY_FRONT)

        def _resolve_snap_at_screen(self, *_args, **_kwargs):
            return None, None

        def _emit_guide_status(self) -> None:
            return None

        def update(self) -> None:
            return None

    vp = _DummyVP()
    vp._handle_guide_move(10, 10)
    assert vp.guide_cursor_uv is None
    assert vp.guide_cursor_world is None
