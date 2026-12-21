"""Тесты импорта XML БАЗИС-Мебельщика, выбора текстур и 3D-базиса текстурирования."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from app.undo import EditPropertyCommand, UndoStack
from infra import project_io
from infra.catalog.bazis_xml_import import (
    BazisXmlImportOptions,
    BazisXmlParsedItem,
    _normalize_texture_rel_path,
    import_bazis_xml,
    parse_bazis_xml_items,
    preview_bazis_xml,
)
from infra.catalog.catalog_service import CatalogService
from infra.project_migrations import migrate_project_dict
from infra.version import FORMAT_VERSION
from infra.workspace import ensure_workspace_structure
from models.panel import Block, Panel
from ui.viewport_core.gl_textures import (
    compute_panel_texture_basis,
    compute_texture_tile_and_swap,
    next_rotated_texture_direction,
    resolve_panel_material_texture,
)
from ui.viewport_core.shaders import _SOLID_FS, _SOLID_VS

_SAMPLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Database>
  <Materials>
    <Material>
      <Article>1693218</Article>
      <Name>H305 ST12 Дуб Тонсберг натуральный</Name>
      <Group_Name>Древовидная продукция/01. ЛДСП/2800x2070x16 мм</Group_Name>
      <Unit_Measure>кв.м.</Unit_Measure>
      <Price>1250</Price>
      <Length>2800</Length>
      <Width>2070</Width>
      <Thickness>16</Thickness>
      <Texture>egger\\H305.jpg</Texture>
      <Type_Group_Material>2</Type_Group_Material>
      <Color_RGB>(246, 182, 127)</Color_RGB>
      <Color_HEX>F6B67F</Color_HEX>
    </Material>
    <Material>
      <Article>1693218</Article>
      <Name>F186 ST9 Бетон Чикаго светло-серый</Name>
      <Group_Name>Столешницы/01. Постформинг 38 мм</Group_Name>
      <Unit_Measure>м.п.</Unit_Measure>
      <Price>0</Price>
      <Length>4100</Length>
      <Width>600</Width>
      <Thickness>38</Thickness>
      <Texture>egger/F186.jpg</Texture>
      <Type_Group_Material>2</Type_Group_Material>
      <Color_HEX>F6B67F</Color_HEX>
    </Material>
    <Material>
      <Article>1195879</Article>
      <Name>H305 ST12 Дуб Тонсберг натуральный</Name>
      <Group_Name>Кромка/01. АБС для ЛДСП/19х0,4 мм</Group_Name>
      <Unit_Measure>п.м.</Unit_Measure>
      <Price>45</Price>
      <Length>0</Length>
      <Width>19</Width>
      <Thickness>.4</Thickness>
      <Texture>egger\\H305.jpg</Texture>
      <Type_Group_Material>3</Type_Group_Material>
      <Color_HEX>F6B67F</Color_HEX>
    </Material>
    <Material>
      <Article>9990001</Article>
      <Name>МДФ Белый без файла</Name>
      <Group_Name>Древовидная продукция/02. МДФ</Group_Name>
      <Unit_Measure>кв.м.</Unit_Measure>
      <Price>900</Price>
      <Thickness>18</Thickness>
      <Texture>egger/MISSING.jpg</Texture>
      <Type_Group_Material>2</Type_Group_Material>
      <Color_HEX>F6B67F</Color_HEX>
    </Material>
  </Materials>
</Database>
"""


def _write_sample_xml_with_textures(base_dir: Path) -> Path:
    base_dir.mkdir(parents=True, exist_ok=True)
    xml_path = base_dir / "Egger.xml"
    xml_path.write_text(_SAMPLE_XML, encoding="utf-8")
    tex_src = base_dir / "EGGER"
    tex_src.mkdir(parents=True, exist_ok=True)
    (tex_src / "H305.jpg").write_bytes(b"fake-jpg-h305")
    (tex_src / "F186.jpg").write_bytes(b"fake-jpg-f186")
    return xml_path


def test_parse_and_preview_bazis_xml_sample(tmp_path: Path) -> None:
    """Разбор XML БАЗИСа корректно разделяет материалы/кромки, числа '.4' и регистр папок текстур."""
    xml_path = _write_sample_xml_with_textures(tmp_path)
    items = parse_bazis_xml_items(xml_path)
    assert len(items) == 4

    mats = [it for it in items if it.kind == "material"]
    edges = [it for it in items if it.kind == "edge"]
    assert len(mats) == 3
    assert len(edges) == 1
    assert mats[0].material_type == "ldsp"
    assert mats[0].texture_rel_path == "egger/H305.jpg"
    assert mats[2].material_type == "mdf"
    assert abs(edges[0].thickness_mm - 0.4) < 1e-6
    assert abs(edges[0].width_mm - 19.0) < 1e-6

    pv = preview_bazis_xml(xml_path)
    assert pv.total_items == 4
    assert pv.material_count == 3
    assert pv.edge_count == 1
    assert pv.unique_textures == 3
    assert pv.found_textures == 2
    assert pv.missing_textures == 1


def test_import_bazis_xml_creates_groups_copies_textures_and_deduplicates(tmp_path: Path) -> None:
    """Импорт создаёт дерево групп, копирует текстуры и обрабатывает дубли в skip/update."""
    xml_path = _write_sample_xml_with_textures(tmp_path / "src")
    tex_dest = tmp_path / "workspace" / "Текстуры"
    db_path = tmp_path / "workspace" / "База данных" / "cat.db"

    svc = CatalogService(db_path)
    svc.open()
    try:
        opts = BazisXmlImportOptions(
            xml_path=xml_path,
            textures_dest_dir=tex_dest,
            duplicate_mode="skip",
        )
        res = import_bazis_xml(svc, opts)
        assert res.materials_added == 3
        assert res.edges_added == 1
        assert res.groups_created >= 6
        assert res.textures_copied == 2
        assert res.textures_missing == 1

        assert (tex_dest / "egger" / "H305.jpg").read_bytes() == b"fake-jpg-h305"
        assert (tex_dest / "egger" / "F186.jpg").read_bytes() == b"fake-jpg-f186"

        all_mats = svc.list_materials(active_only=False)
        h305 = next(m for m in all_mats if m.name.startswith("H305"))
        assert h305.texture_path == "egger/H305.jpg"
        assert h305.grain_direction == "length"
        # Цвет остаётся как в XML (без вычисления по картинке)
        assert abs(h305.color_rgb[0] - (0xF6 / 255.0)) < 1e-3

        # Повторный импорт с skip ничего не добавляет
        res_skip = import_bazis_xml(svc, opts)
        assert res_skip.materials_added == 0
        assert res_skip.materials_skipped == 3
        assert res_skip.edges_added == 0
        assert res_skip.edges_skipped == 1

        # Обновление цены и повторный импорт с duplicate_mode="update"
        xml_updated = xml_path.read_text(encoding="utf-8").replace("<Price>1250</Price>", "<Price>1490</Price>")
        xml_path.write_text(xml_updated, encoding="utf-8")
        res_upd = import_bazis_xml(
            svc,
            BazisXmlImportOptions(
                xml_path=xml_path,
                textures_dest_dir=tex_dest,
                duplicate_mode="update",
            ),
        )
        assert res_upd.materials_updated == 3
        assert res_upd.edges_updated == 1
        h305_after = svc.get_material(h305.id)
        assert h305_after is not None
        assert abs(h305_after.price_per_m2 - 1490.0) < 1e-6

        # Корневые импортированные группы попадают в раздел «Импорт» (grp_import)
        groups = {g.id: g for g in svc.list_groups()}
        assert "grp_import" in groups
        h305_grp = groups[h305.group_id]
        # Поднимаемся по цепочке до корня импорта
        cur = h305_grp
        top_import_child = cur
        while cur.parent_id and cur.parent_id != "grp_import":
            cur = groups[cur.parent_id]
            top_import_child = cur
        assert cur.parent_id == "grp_import"

        # Перенос группы материалов из «Импорт» в «Листовые материалы» (grp_sheet)
        assert svc.move_group(top_import_child.id, "grp_sheet") is True
        assert svc.get_group(top_import_child.id).parent_id == "grp_sheet"

        # Запрет переноса группы внутрь самой себя/потомка и в несовместимый раздел
        with pytest.raises(ValueError):
            svc.move_group(top_import_child.id, h305_grp.id)
        with pytest.raises(ValueError):
            svc.move_group(top_import_child.id, "grp_edge")

        # Смена типа группы переносит записи между таблицами materials <-> edge_bands
        f186 = next(m for m in svc.list_materials(active_only=False) if m.name.startswith("F186"))
        f186_gid = f186.group_id
        converted_cnt = svc.convert_group_scope(f186_gid, "edge")
        assert converted_cnt == 1
        assert svc.get_material(f186.id) is None
        edges_in_grp = svc.list_edges(group_ids=[f186_gid], active_only=False)
        assert len(edges_in_grp) == 1
        assert edges_in_grp[0].name == f186.name

        back_cnt = svc.convert_group_scope(f186_gid, "material")
        assert back_cnt == 1
        assert len(svc.list_edges(group_ids=[f186_gid], active_only=False)) == 0
        assert len(svc.list_materials(group_ids=[f186_gid], active_only=False)) == 1
    finally:
        svc.close()


def test_texture_tile_proportions_and_panel_rotation(tmp_path: Path) -> None:
    """Пропорции тайла (w/h -> swap_uv) и явное направление текстуры на Panel работают корректно."""
    tx_v, ty_v, swap_v = compute_texture_tile_and_swap(685, 1475)
    assert swap_v == 1
    assert ty_v == pytest.approx(1000.0)
    assert tx_v == pytest.approx(1000.0 * (685.0 / 1475.0))

    tx_h, ty_h, swap_h = compute_texture_tile_and_swap(1475, 685)
    assert swap_h == 0
    assert tx_h == pytest.approx(1000.0)
    assert ty_h == pytest.approx(1000.0 * (685.0 / 1475.0))

    p = Panel("Боковина", 0, 0, 0, 16, 720, 560, thickness_axis=0, rebuild=False)
    assert p.texture_direction == "auto"
    assert next_rotated_texture_direction(p, "length") == "across"
    p.texture_direction = "across"
    _c, u_ac, v_ac, _n = compute_panel_texture_basis(p, "length")
    assert u_ac == pytest.approx((0.0, 0.0, 1.0))
    assert v_ac == pytest.approx((0.0, 1.0, 0.0))
    assert next_rotated_texture_direction(p, "length") == "along"


def test_panel_texture_direction_migration_roundtrip_and_undo(tmp_path: Path) -> None:
    """Миграция 0.0.15 -> 0.0.16, roundtrip .ncs, clone() и Undo без пересборки B-Rep."""
    legacy_v15 = {
        "format": "NestCraft",
        "version": "0.0.15",
        "name": "Старый проект",
        "blocks": [
            {
                "type": "block",
                "uid": "blk-1",
                "name": "Блок",
                "joints": [],
                "assoc_refs": [],
                "panels": [
                    {
                        "uid": "pnl-1",
                        "name": "Боковина",
                        "x": 0, "y": 0, "z": 0,
                        "width": 16, "height": 720, "depth": 560,
                        "thickness_axis": 0,
                    }
                ],
            }
        ],
    }
    migrated, steps = migrate_project_dict(legacy_v15, in_place=False)
    assert steps == ["0.0.15 -> 0.0.16"]
    assert migrated["version"] == FORMAT_VERSION == "0.0.16"
    assert migrated["blocks"][0]["panels"][0]["texture_direction"] == "auto"

    blk = Block("Корпус")
    p = Panel("Боковина", 0, 0, 0, 16, 720, 560, thickness_axis=0, rebuild=False)
    p_clone = p.clone()
    assert p_clone.texture_direction == "auto"

    stack = UndoStack()
    gen_before = p.geometry_generation
    stack.push(EditPropertyCommand(p, "texture_direction", "auto", "across"), execute=True)
    assert p.texture_direction == "across"
    assert p.geometry_generation == gen_before
    stack.undo()
    assert p.texture_direction == "auto"
    stack.redo()
    assert p.texture_direction == "across"

    blk.add_panel(p)
    ncs_path = tmp_path / "tex_dir.ncs"
    project_io.save_project(ncs_path, [blk], "Текстура")
    loaded = project_io.load_project(ncs_path)
    assert loaded.blocks[0].panels[0].texture_direction == "across"


def test_compute_panel_texture_basis_and_material_lookup(tmp_path: Path) -> None:
    """Базис текстуры учитывает thickness_axis, grain_direction и поворот панели."""
    p_vert = Panel("Боковина", 0, 0, 0, 16, 720, 560, thickness_axis=0, rebuild=False)
    _c, u_len, v_len, n_len = compute_panel_texture_basis(p_vert, "length")
    assert u_len == pytest.approx((0.0, 1.0, 0.0))
    assert v_len == pytest.approx((0.0, 0.0, 1.0))
    assert n_len == pytest.approx((1.0, 0.0, 0.0))

    _c, u_wid, v_wid, _n = compute_panel_texture_basis(p_vert, "width")
    assert u_wid == pytest.approx((0.0, 0.0, 1.0))
    assert v_wid == pytest.approx((0.0, 1.0, 0.0))

    p_hor = Panel("Полка", 0, 0, 0, 600, 16, 500, thickness_axis=1, rz=90.0, rebuild=False)
    _c, u_rot, v_rot, n_rot = compute_panel_texture_basis(p_hor, "length")
    # Поворот вокруг Z на 90° переводит локальную ось X в (0, 1, 0)
    assert math.isclose(u_rot[0], 0.0, abs_tol=1e-6)
    assert math.isclose(u_rot[1], 1.0, abs_tol=1e-6)
    assert v_rot == pytest.approx((0.0, 0.0, 1.0))
    assert math.isclose(n_rot[0], -1.0, abs_tol=1e-6)

    db_path = tmp_path / "cat.db"
    svc = CatalogService(db_path)
    svc.open()
    try:
        mat = svc.default_material()
        mat.texture_path = "egger/H305.jpg"
        mat.grain_direction = "width"
        svc.update_material(mat)
        p_vert.material_id = mat.id
        tex_path, grain = resolve_panel_material_texture(p_vert, svc)
        assert tex_path == "egger/H305.jpg"
        assert grain == "width"
    finally:
        svc.close()


def test_solid_shader_contains_texture_uniforms_and_clip_distance() -> None:
    """Шейдеры _SOLID_VS/_SOLID_FS содержат текстурные uniform и сохраняют GL_CLIP_DISTANCE0."""
    assert "gl_ClipDistance[0]" in _SOLID_VS
    for token in (
        "uniform sampler2D uTex;",
        "uniform int uUseTex;",
        "uniform int uTexSwap;",
        "uniform float uTexTint;",
        "uniform vec3 uPanelCenter;",
        "uniform vec3 uTexAxisU;",
        "uniform vec3 uTexAxisV;",
        "uniform vec3 uTexAxisN;",
        "uniform vec2 uTexScale;",
    ):
        assert token in _SOLID_FS


def test_gl_texture_cache_restores_unpack_alignment(tmp_path: Path, monkeypatch) -> None:
    """GLTextureCache.get_or_load_info восстанавливает GL_UNPACK_ALIGNMENT после загрузки текстуры."""
    from PyQt6.QtGui import QImage
    from ui.viewport_core.gl_textures import GLTextureCache
    import OpenGL.GL as gl_mod

    tex_file = tmp_path / "tile.png"
    img = QImage(5, 7, QImage.Format.Format_RGBA8888)
    img.fill(0xFFCC9966)
    assert img.save(str(tex_file))

    calls: list[tuple[int, int]] = []
    monkeypatch.setattr(gl_mod, "glGetIntegerv", lambda _p: 4)
    monkeypatch.setattr(gl_mod, "glGenTextures", lambda _n: 42)
    monkeypatch.setattr(gl_mod, "glBindTexture", lambda _t, _id: None)
    monkeypatch.setattr(gl_mod, "glPixelStorei", lambda pname, val: calls.append((int(pname), int(val))))
    monkeypatch.setattr(gl_mod, "glTexParameteri", lambda *_a: None)
    monkeypatch.setattr(gl_mod, "glTexImage2D", lambda *_a: None)
    monkeypatch.setattr(gl_mod, "glGenerateMipmap", lambda *_a: None)

    cache = GLTextureCache()
    info = cache.get_or_load_info(str(tex_file))
    assert info is not None
    assert info.tex_id == 42
    assert calls == [
        (int(gl_mod.GL_UNPACK_ALIGNMENT), 1),
        (int(gl_mod.GL_UNPACK_ALIGNMENT), 4),
    ]


@pytest.mark.gui
def test_gui_bazis_import_and_texture_dialogs(qapp, tmp_path: Path, monkeypatch) -> None:
    """GUI-диалоги импорта XML и редактирования материала/кромки корректно передают texture_path."""
    from PyQt6.QtGui import QImage
    from ui.bazis_import_dialog import BazisXmlImportDialog
    from ui.edge_dialog import EdgeBandEditDialog
    from ui.material_dialog import MaterialEditDialog

    ws = ensure_workspace_structure(tmp_path / "WS")
    monkeypatch.setattr("infra.workspace.workspace_dir", lambda: ws)

    # Создаём реальный маленький PNG в папке Текстуры
    tex_png = ws / "Текстуры" / "sample.png"
    img = QImage(4, 4, QImage.Format.Format_RGBA8888)
    img.fill(0xFFAA8866)
    assert img.save(str(tex_png))

    m_dlg = MaterialEditDialog()
    m_dlg.name_edit.setText("Тест с текстурой")
    m_dlg.texture_picker.path_edit.setText(str(tex_png))
    m_dlg._on_save()
    mat = m_dlg.get_material()
    assert mat is not None
    assert mat.texture_path == "sample.png"

    e_dlg = EdgeBandEditDialog()
    e_dlg.name_edit.setText("Кромка с текстурой")
    e_dlg.texture_picker.path_edit.setText(str(tex_png))
    e_dlg._on_accept()
    edge = e_dlg.get_edge_band()
    assert edge is not None
    assert edge.texture_path == "sample.png"

    xml_path = _write_sample_xml_with_textures(tmp_path / "xml_src")
    svc = CatalogService(ws / "База данных" / "cat.db")
    svc.open()
    try:
        imp_dlg = BazisXmlImportDialog(svc)
        imp_dlg._xml_edit.setText(str(xml_path))
        imp_dlg._tex_dir_edit.setText(str(xml_path.parent))
        imp_dlg._update_preview()
        assert imp_dlg._import_btn.isEnabled()
        assert imp_dlg._preview is not None
        assert imp_dlg._preview.total_items == 4

        from ui.panels.properties_panel import PropertiesDock
        from PyQt6.QtWidgets import QComboBox

        dock = PropertiesDock()
        pnl = Panel("Полка", 0, 0, 0, 600, 16, 500, thickness_axis=1, rebuild=False)
        dock.show_object_properties(pnl)
        combos = [
            dock.table.cellWidget(r, 1)
            for r in range(dock.table.rowCount())
            if isinstance(dock.table.cellWidget(r, 1), QComboBox)
            and dock.table.item(r, 0) is not None
            and dock.table.item(r, 0).data(256) == "texture_direction"
        ]
        assert len(combos) == 1
        assert combos[0].currentData() == "auto"
    finally:
        svc.close()


@pytest.mark.parametrize(
    ("raw_path", "expected"),
    [
        ("C:/Базис/Textures/oak.jpg", "Базис/Textures/oak.jpg"),
        ("C:\\Базис\\Textures\\oak.jpg", "Базис/Textures/oak.jpg"),
        ("C:oak.jpg", "oak.jpg"),
        ("a.png:stream", ""),
        ("folder/a.png:stream", ""),
        ("../../evil.png", "evil.png"),
        ("C:/../../evil.png", "evil.png"),
        ("\\\\server\\share\\oak.jpg", "server/share/oak.jpg"),
        ("./egger/./H305.jpg", "egger/H305.jpg"),
    ],
)
def test_normalize_texture_rel_path_strips_drive_and_colons(raw_path: str, expected: str) -> None:
    """Нормализация пути текстуры удаляет букву диска Windows, '..' и двоеточия."""
    norm = _normalize_texture_rel_path(raw_path)
    assert norm == expected
    assert ":" not in norm
    assert not norm.startswith(("/", "\\"))


def test_import_bazis_xml_windows_drive_path_stays_inside_textures_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Абсолютные пути с буквой диска в XML не выводят копирование за пределы папки текстур."""
    from pathlib import PureWindowsPath

    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "oak.jpg").write_bytes(b"oak-bytes")
    (src_dir / "beech.jpg").write_bytes(b"beech-bytes")

    xml_path = src_dir / "drive_paths.xml"
    xml_path.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<Database>
  <Materials>
    <Material>
      <Article>DRV-1</Article>
      <Name>Дуб с диском</Name>
      <Group_Name>ЛДСП</Group_Name>
      <Unit_Measure>кв.м.</Unit_Measure>
      <Thickness>16</Thickness>
      <Texture>C:\\Базис\\Textures\\oak.jpg</Texture>
      <Type_Group_Material>2</Type_Group_Material>
    </Material>
    <Material>
      <Article>DRV-2</Article>
      <Name>Бук относительный к диску</Name>
      <Group_Name>ЛДСП</Group_Name>
      <Unit_Measure>кв.м.</Unit_Measure>
      <Thickness>16</Thickness>
      <Texture>D:beech.jpg</Texture>
      <Type_Group_Material>2</Type_Group_Material>
    </Material>
  </Materials>
</Database>
""",
        encoding="utf-8",
    )

    dst_tex = tmp_path / "ws_textures"
    svc = CatalogService(tmp_path / "cat.db")
    svc.open()
    try:
        res = import_bazis_xml(
            svc,
            BazisXmlImportOptions(
                xml_path=xml_path,
                textures_source_dir=src_dir,
                textures_dest_dir=dst_tex,
            ),
        )
        assert res.materials_added == 2
        assert res.textures_copied == 2
        assert (dst_tex / "Базис" / "Textures" / "oak.jpg").is_file()
        assert (dst_tex / "beech.jpg").is_file()

        mats = {m.sku: m for m in svc.list_materials(active_only=False)}
        assert mats["DRV-1"].texture_path == "Базис/Textures/oak.jpg"
        assert mats["DRV-2"].texture_path == "beech.jpg"
        # Эмуляция подстановки на Windows: оба пути остаются внутри корня текстур
        for sku in ("DRV-1", "DRV-2"):
            joined = PureWindowsPath("D:/Workspace/textures") / mats[sku].texture_path
            assert joined.is_relative_to(PureWindowsPath("D:/Workspace/textures"))

        # Проверка второго уровня защиты (is_relative_to), если элемент обошёл нормализацию
        monkeypatch.setattr(
            "infra.catalog.bazis_xml_import.parse_bazis_xml_items",
            lambda _p: [
                BazisXmlParsedItem(
                    kind="material",
                    sku="ESC-1",
                    name="Побег пути",
                    group_path=("ЛДСП",),
                    material_type="ldsp",
                    category_id="cat_ldsp",
                    thickness_mm=16.0,
                    width_mm=0.0,
                    price=0.0,
                    color_rgb=(0.8, 0.8, 0.8),
                    texture_rel_path="../outside_oak.jpg",
                    notes="",
                )
            ],
        )
        (src_dir / "outside_oak.jpg").write_bytes(b"escape")
        res_esc = import_bazis_xml(
            svc,
            BazisXmlImportOptions(
                xml_path=xml_path,
                textures_source_dir=src_dir,
                textures_dest_dir=dst_tex,
            ),
        )
        assert not (tmp_path / "outside_oak.jpg").exists()
        assert res_esc.materials_added == 1
        assert any("вне рабочей папки" in w for w in res_esc.warnings)
        mats_after = {m.sku: m for m in svc.list_materials(active_only=False)}
        assert mats_after["ESC-1"].texture_path == ""
    finally:
        svc.close()
