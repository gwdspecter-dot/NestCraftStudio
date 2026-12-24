"""Регрессионные тесты для Подпакетов 2.1 (auto_fastener) и 2.2 (БАЗИС XML, каталог, workspace)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.undo_joint_cmds import BatchPlaceJointsCommand
from domain.auto_fastener import AutoFastenerSession
from domain.joint_schemes import FastenerRef, JointScheme, LengthCountRule
from infra.catalog.bazis_xml_import import BazisXmlImportOptions, import_bazis_xml
from infra.catalog.catalog_service import CatalogService
from infra.catalog.models import CatalogGroup, EdgeBand
from infra.workspace import ensure_workspace_structure, switch_workspace_dir
from models.panel import Block, Panel


def _confirmat_scheme() -> JointScheme:
    return JointScheme(
        id="sch_conf_test",
        name="Конфирмат тест",
        main_fastener=FastenerRef(
            fastener_id="fst_conf_7x50",
            name="Конфирмат 7x50",
            diameter=5.0,
            depth=50.0,
        ),
        edge_offset_mm=50.0,
        length_rules=[LengthCountRule(max_length_mm=2000.0, count=2)],
    )


def _hinge_scheme() -> JointScheme:
    return JointScheme(
        id="sch_hinge_test",
        name="Петля накладная",
        main_fastener=FastenerRef(
            fastener_id="ctor_hinge_1",
            name="Петля 35",
            hinge_params={"cup_d": 35.0, "cup_depth": 12.5, "cup_k": 4.0},
        ),
        edge_offset_mm=80.0,
        length_rules=[LengthCountRule(max_length_mm=2000.0, count=2)],
    )


def test_auto_fastener_interblock_joint_uses_live_blocks_and_undo() -> None:
    """Межблочный стык при отсутствии корневого блока должен попадать в исходный список blocks и переживать Undo/Redo."""
    b1 = Block("Секция 1", is_root=False)
    b2 = Block("Секция 2", is_root=False)
    side = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, rebuild=False)
    shelf = Panel("Полка", 16.0, 300.0, 0.0, 500.0, 16.0, 500.0, rebuild=False)
    b1.add_panel(side)
    b2.add_panel(shelf)
    scene_blocks = [b1, b2]

    sess = AutoFastenerSession([side, shelf], scene_blocks, scheme=_confirmat_scheme())
    assert len(sess.candidates) == 1
    records, added, _warnings = sess.finish()
    assert added == 1
    assert len(records) == 1

    # Корневой блок со стыком должен быть добавлен в исходный scene_blocks
    target_blk = records[0][0]
    assert target_blk in scene_blocks
    assert len(side.holes) > 0 and len(shelf.holes) > 0

    cmd = BatchPlaceJointsCommand(scene_blocks, records, "Авторасстановка")
    cmd.undo()
    assert len(side.holes) == 0 and len(shelf.holes) == 0
    cmd.redo()
    assert len(side.holes) > 0 and len(shelf.holes) > 0


def test_auto_fastener_switch_to_incompatible_hinge_scheme_skips_candidate() -> None:
    """Переключение на несовместимую схему (петли на среднюю полку) не должно ставить сломанный JointRecord."""
    blk = Block("Корпус")
    side = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, rebuild=False)
    shelf = Panel("Полка", 16.0, 350.0, 0.0, 568.0, 16.0, 500.0, rebuild=False)
    blk.add_panel(side)
    blk.add_panel(shelf)
    blocks = [blk]

    sess = AutoFastenerSession([side, shelf], blocks, scheme=_confirmat_scheme())
    assert len(sess.active_candidates()) == 1

    sess.set_scheme(_hinge_scheme())
    assert sess.active_candidates() == []

    installed, _warnings = sess.apply_active_batch()
    assert installed == 0
    assert blk.joints == []


def test_auto_fastener_mode_blocks_hole_pick_and_cancels_on_undo() -> None:
    """auto_fastener_mode запрещает пикинг отверстий и отменяется при undo/redo."""
    from ui.viewport_core.hole_nav import ViewportHoleNavMixin
    from ui.viewport_core.keyboard_events import ViewportKeyboardEventsMixin

    class _DummyVP(ViewportHoleNavMixin, ViewportKeyboardEventsMixin):
        def __init__(self) -> None:
            self.drag_mode = False
            self.fastener_mode = False
            self.fastener_pick_stage = 0
            self.fastener_pick_second = False
            self._joint_drag_state = None
            self.measure_mode = False
            self.resize_mode = False
            self.paste_mode = False
            self.clipboard_await_anchor = False
            self.panel_place_mode = False
            self.machining_mode = False
            self.auto_fastener_mode = True
            self.canceled = 0

            class _FakeStack:
                def undo(self):
                    return None

                def redo(self):
                    return None

            self.undo_stack = _FakeStack()

        def cancel_auto_fastener_mode(self, *, quiet: bool = False) -> None:
            self.auto_fastener_mode = False
            self.canceled += 1

    vp = _DummyVP()
    assert vp._can_pick_hole_in_current_mode() is False
    vp.undo()
    assert vp.auto_fastener_mode is False
    assert vp.canceled == 1


def test_bazis_xml_reimport_after_convert_group_scope_all_and_rollback(tmp_path: Path) -> None:
    """Повторный импорт XML после convert_group_scope('all') не падает, а сбой импорта откатывает БД и кэш."""
    xml_path = tmp_path / "bazis.xml"
    xml_path.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        "<Database><Materials>"
        "  <Material>"
        "    <Article>SON-16</Article><Name>Дуб Сонома</Name>"
        "    <Group_Name>ЛДСП Импорт</Group_Name><Thickness>16</Thickness>"
        "    <Length>2800</Length><Width>2070</Width><Price>1500</Price>"
        "    <Type_Group_Material>2</Type_Group_Material>"
        "  </Material>"
        "  <Material>"
        "    <Article>WHT-16</Article><Name>Белый Гладкий</Name>"
        "    <Group_Name>ЛДСП Импорт</Group_Name><Thickness>16</Thickness>"
        "    <Length>2800</Length><Width>2070</Width><Price>1200</Price>"
        "    <Type_Group_Material>2</Type_Group_Material>"
        "  </Material>"
        "</Materials></Database>",
        encoding="utf-8",
    )

    cat = CatalogService(tmp_path / "catalog.db")
    cat.open()
    try:
        opts = BazisXmlImportOptions(
            xml_path=xml_path,
            copy_textures=False,
            duplicate_mode="update",
            textures_dest_dir=tmp_path / "tex",
        )
        r1 = import_bazis_xml(cat, opts)
        assert r1.materials_added == 2
        assert r1.groups_created >= 1

        # Переводим созданную группу в scope="all" и импортируем XML повторно
        imported_group = next(g for g in cat.list_groups() if g.name == "ЛДСП Импорт")
        cat.convert_group_scope(imported_group.id, "all")
        r2 = import_bazis_xml(cat, opts)
        assert r2.materials_updated == 2

        # Имитируем сбой на второй вставке нового XML: транзакция и кэш должны откатиться целиком
        xml_fail = tmp_path / "bazis_fail.xml"
        xml_fail.write_text(
            '<?xml version="1.0" encoding="utf-8"?>'
            "<Database><Materials>"
            "  <Material>"
            "    <Article>RB-1</Article><Name>Плита А</Name>"
            "    <Group_Name>Откат Группа</Group_Name><Thickness>16</Thickness>"
            "    <Price>100</Price><Type_Group_Material>2</Type_Group_Material>"
            "  </Material>"
            "  <Material>"
            "    <Article>RB-2</Article><Name>Плита Б</Name>"
            "    <Group_Name>Откат Группа</Group_Name><Thickness>16</Thickness>"
            "    <Price>200</Price><Type_Group_Material>2</Type_Group_Material>"
            "  </Material>"
            "</Materials></Database>",
            encoding="utf-8",
        )
        orig_insert = cat.insert_material
        calls = {"n": 0}

        def _flaky_insert(mat, *, commit: bool = True):
            calls["n"] += 1
            if calls["n"] == 2:
                raise sqlite3.IntegrityError("Simulated failure on 2nd material")
            return orig_insert(mat, commit=commit)

        cat.insert_material = _flaky_insert  # type: ignore[method-assign]
        fail_opts = BazisXmlImportOptions(
            xml_path=xml_fail,
            copy_textures=False,
            duplicate_mode="update",
            textures_dest_dir=tmp_path / "tex",
        )
        with pytest.raises(sqlite3.IntegrityError):
            import_bazis_xml(cat, fail_opts)
        cat.insert_material = orig_insert  # type: ignore[method-assign]

        # Последующий commit не должен сохранить полуимпортированную «Плиту А»
        cat.commit()
        names = {m.name for m in cat.list_materials(active_only=False)}
        assert "Плита А" not in names
        assert not any(m.name == "Плита А" for m in cat._mat_cache.values())
    finally:
        cat.close()


def test_catalog_delete_group_clears_edge_cache(tmp_path: Path) -> None:
    """CatalogService.delete_group() должен сбрасывать _edge_cache и _fst_cache."""
    cat = CatalogService(tmp_path / "catalog.db")
    cat.open()
    try:
        grp = CatalogGroup(id="grp_tmp_edge", name="Временная", parent_id=None, scope="edge")
        cat.insert_group(grp)
        edge = EdgeBand(
            id="edge_tmp_1",
            sku="E-1",
            name="Кромка 1",
            material_type="abs",
            group_id=grp.id,
            thickness_mm=2.0,
            width_mm=19.0,
        )
        cat.insert_edge(edge)
        assert cat.get_edge(edge.id).group_id == grp.id  # type: ignore[union-attr]

        cat.delete_group(grp.id)
        reloaded = cat.get_edge(edge.id)
        assert reloaded is not None
        assert reloaded.group_id is None
    finally:
        cat.close()


def test_switch_workspace_dir_move_rejects_nested_target(tmp_path: Path) -> None:
    """switch_workspace_dir(mode='move') должен отклонять перенос внутрь подпапки текущей рабочей папки."""
    profile_dir = tmp_path / "profile"
    old_ws = tmp_path / "ws_root"
    ensure_workspace_structure(old_ws)
    (old_ws / "Проекты" / "demo.ncs").write_text("{}", encoding="utf-8")

    # Зафиксируем old_ws как текущую рабочую папку
    switch_workspace_dir(old_ws, mode="connect", profile_dir=profile_dir)

    nested = old_ws / "Проекты" / "Work2"
    with pytest.raises(ValueError):
        switch_workspace_dir(nested, mode="move", profile_dir=profile_dir)
