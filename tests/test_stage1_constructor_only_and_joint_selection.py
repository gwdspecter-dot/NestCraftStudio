# -*- coding: utf-8 -*-
"""Тесты Этапа 1 (переработка стыков): отвязка от Библиотеки материалов и выделение только стыка."""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

ROOT_DIR = Path(__file__).resolve().parent.parent
JOINT_SCHEMES_TAB_PY = ROOT_DIR / "ui" / "joint_schemes_tab.py"
JOINT_SCHEMES_CORE_PY = ROOT_DIR / "domain" / "joint_schemes.py"
MAIN_WINDOW_PY = ROOT_DIR / "ui" / "main_window.py"
VIEWPORT_PY = ROOT_DIR / "ui" / "viewport.py"


def test_joint_schemes_have_zero_material_library_references() -> None:
    """Модули схем стыков (core и UI) не импортируют и не вызывают CatalogService (Библиотеку материалов)."""
    for path in (
        JOINT_SCHEMES_CORE_PY,
        JOINT_SCHEMES_TAB_PY,
        ROOT_DIR / "ui" / "joint_schemes_pickers.py",
        ROOT_DIR / "ui" / "joint_schemes_editor.py",
    ):
        src = path.read_text(encoding="utf-8")
        assert "CatalogService" not in src, f"В {path.name} не должно быть обращений к CatalogService"
        assert "infra.catalog" not in src, f"В {path.name} не должно быть импортов infra.catalog"


def test_constructor_fasteners_provider_and_builtin_schemes_only_use_constructor() -> None:
    """Провайдер Конструктора и встроенные схемы стыков используют только параметрическую фурнитуру Конструктора."""
    from domain.fastener_constructor import (
        ConfirmatParams,
        find_constructor_fastener,
        list_constructor_fasteners,
    )
    from domain.joint_schemes import default_joint_scheme_library

    rows = [
        ConfirmatParams("Конфирмат 7×50 мм, Zn", 8.0, 5.0, 50.0, 0.0),
        ConfirmatParams("Конфирмат 7×70 мм, Zn", 8.0, 5.0, 70.0, 54.0),
    ]
    items = list_constructor_fasteners(confirmat_rows=rows, panel_thickness=16.0)
    assert len(items) == 2
    assert items[0]["fastener_id"] == "ctor_conf_1"
    assert items[1]["fastener_id"] == "ctor_conf_2"
    assert items[0]["source"] == "Параметрическая"
    assert items[0]["article"] == ""
    assert items[1]["drill_edge_depth"] == 54.0

    found = find_constructor_fastener("ctor_conf_2", constructor_fasteners=items)
    assert found is not None and found["name"] == "Конфирмат 7×70 мм, Zn"

    lib = default_joint_scheme_library()
    for sch in lib.schemes:
        assert sch.main_fastener.fastener_id.startswith("ctor_")
        assert sch.main_fastener.article == ""
        assert sch.aux_fastener is None


def test_resolve_scheme_fastener_ref_respects_save_model_flag() -> None:
    """При save_model_in_scheme=False параметры подтягиваются из Конструктора, при True — хранится снимок."""
    from domain.fastener_constructor import ConfirmatParams, list_constructor_fasteners
    from domain.joint_schemes import FastenerRef, resolve_scheme_fastener_ref

    ctor = list_constructor_fasteners(
        confirmat_rows=[ConfirmatParams("Конфирмат 7×50 мм, Zn", 9.0, 5.5, 50.0, 40.0)],
        panel_thickness=16.0,
    )
    ref = FastenerRef(
        fastener_id="ctor_conf_1",
        name="Конфирмат 7×50 мм, Zn",
        diameter=8.0,
        depth=38.0,
        drill_face_diameter=8.0,
        drill_edge_diameter=5.0,
        drill_edge_depth=38.0,
    )

    live = resolve_scheme_fastener_ref(ref, prefer_constructor=True, constructor_fasteners=ctor)
    assert live is not None
    assert live.drill_face_diameter == 9.0
    assert live.drill_edge_diameter == 5.5
    assert live.drill_edge_depth == 40.0

    snap = resolve_scheme_fastener_ref(ref, prefer_constructor=False, constructor_fasteners=ctor)
    assert snap is not None
    assert snap.drill_face_diameter == 8.0
    assert snap.drill_edge_diameter == 5.0
    assert snap.drill_edge_depth == 38.0


def test_resolve_fastener_skips_catalog_for_constructor_ids(monkeypatch) -> None:
    """resolve_fastener с fastener_id='ctor_*' не обращается к CatalogService."""
    import sys
    from domain.joint import resolve_fastener

    class _ExplodingCatalog:
        @classmethod
        def instance(cls):
            raise AssertionError("CatalogService не должен вызываться для ctor_* фурнитуры")

    monkeypatch.setitem(sys.modules, "infra.catalog", SimpleNamespace(CatalogService=_ExplodingCatalog))
    assert resolve_fastener(fastener_id="ctor_conf_1") is None


def test_selecting_joint_deselects_panels_and_delete_removes_only_joint() -> None:
    """AST и логика: выбор стыка снимает выделение с панелей, а Delete удаляет только стык."""
    mw_files = [MAIN_WINDOW_PY] + sorted((ROOT_DIR / "ui" / "main_window_core").glob("*.py"))
    mw_src = "\n".join(f.read_text(encoding="utf-8") for f in mw_files)
    mw_method_sources: dict[str, str] = {}
    for mf in mw_files:
        msrc = mf.read_text(encoding="utf-8")
        mtree = ast.parse(msrc, filename=str(mf))
        for cls in mtree.body:
            if isinstance(cls, ast.ClassDef) and (cls.name == "MainWindow" or cls.name.startswith("MainWindow")):
                for fn in cls.body:
                    if isinstance(fn, ast.FunctionDef):
                        mw_method_sources[fn.name] = ast.get_source_segment(msrc, fn) or ""

    # Проверяем _on_joint_selected: ни одна панель не получает p.selected = True / in {pa_uid, pb_uid}
    on_joint_src = mw_method_sources["_on_joint_selected"]
    assert "p.selected = False" in on_joint_src
    assert "{pa_uid, pb_uid}" not in on_joint_src

    # Проверяем delete_selection: обрабатывает режим joints и _active_hole_owner до vp.delete_selected()
    del_sel_src = mw_method_sources["delete_selection"]
    assert 'mode == "joints"' in del_sel_src
    assert "_active_hole_owner" in del_sel_src
    assert del_sel_src.index('mode == "joints"') < del_sel_src.index("vp.delete_selected()")

    # Проверяем Viewport3D: сигнал joint_delete_requested подключён и срабатывает на Key_Delete
    vp_files = [VIEWPORT_PY] + sorted((ROOT_DIR / "ui" / "viewport_core").glob("*.py"))
    vp_src = "\n".join(f.read_text(encoding="utf-8") for f in vp_files)
    assert "joint_delete_requested = pyqtSignal(object, str)" in vp_src
    assert "self.joint_delete_requested.emit(" in vp_src
    assert '("joint_delete_requested", self._on_joint_deleted)' in mw_src

    # Проверяем живое поведение на модели Block + Panel + DeleteJointCommand
    from domain.joint import JointRecord
    from domain.joint_schemes import default_joint_scheme_library
    from app.undo import DeleteJointCommand, UndoStack
    from models.panel import Block, Panel

    left = Panel("Бок Л", 0, 0, 0, 16, 720, 500, rebuild=False)
    bottom = Panel("Дно", 16, 0, 0, 568, 16, 500, rebuild=False)
    left.selected = True
    bottom.selected = True
    blk = Block("Корпус")
    blk.add_panel(left)
    blk.add_panel(bottom)

    sch = default_joint_scheme_library().get_scheme("sch_conf_16_sym50")
    assert sch is not None
    jr = JointRecord.from_scheme(sch, left.uid, bottom.uid)
    blk.add_joint(jr, apply=True)
    assert len(left.holes) == 2 and len(bottom.holes) == 2

    # Имитируем выделение стыка (панели должны сброситься, активен только стык)
    for p in blk.panels:
        p.selected = False
    assert not any(p.selected for p in blk.panels)

    # Удаляем стык — панели остаются на месте, отверстия стыка сняты, Undo возвращает стык
    undo = UndoStack()
    undo.push(DeleteJointCommand(blk, jr.uid, "Удаление стыка"), execute=True)
    assert len(blk.panels) == 2
    assert len(blk.joints) == 0
    assert len(left.holes) == 0 and len(bottom.holes) == 0

    undo.undo()
    assert len(blk.panels) == 2
    assert len(blk.joints) == 1
    assert len(left.holes) == 2 and len(bottom.holes) == 2
