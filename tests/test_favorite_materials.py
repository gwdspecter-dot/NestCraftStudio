"""Тесты хранилища групп избранных материалов, CompositeCommand и UI быстрого доступа."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.undo import CompositeCommand, EditPropertyCommand, UndoStack
from infra.favorite_materials import (
    DEFAULT_GROUP_NAME,
    PROJECT_VIRTUAL_GROUP_UID,
    FavoriteMaterialStore,
    load_favorite_materials,
    save_favorite_materials,
)
from models.panel import Panel


# ── Быстрые тесты хранилища (без Qt) ─────────────────────────


def test_store_default_group_and_crud(tmp_path: Path) -> None:
    fpath = tmp_path / "favorite_materials.json"
    store = load_favorite_materials(fpath, default_material_id="mat_16")
    assert len(store.groups) == 1
    assert store.groups[0].name == DEFAULT_GROUP_NAME
    assert store.groups[0].material_ids == ["mat_16"]
    assert store.active_material_id == "mat_16"

    # Дубликаты не добавляются
    assert store.add_material(store.groups[0].uid, "mat_16") is False
    assert store.add_material(store.groups[0].uid, "mat_18") is True
    assert store.groups[0].material_ids == ["mat_16", "mat_18"]

    # Добавление, переименование и удаление группы
    g2 = store.add_group("Фасады")
    assert store.add_material(g2.uid, "mat_mdf") is True
    assert store.rename_group(g2.uid, "Фасады МДФ") is True
    assert store.get_group(g2.uid).name == "Фасады МДФ"

    # Сохранение и загрузка (round-trip)
    saved_path = save_favorite_materials(store, fpath)
    assert saved_path == fpath
    reloaded = load_favorite_materials(fpath)
    assert reloaded.active_material_id == "mat_16"
    assert [g.name for g in reloaded.groups] == [DEFAULT_GROUP_NAME, "Фасады МДФ"]
    assert reloaded.groups[0].material_ids == ["mat_16", "mat_18"]
    assert reloaded.groups[1].material_ids == ["mat_mdf"]

    # Удаление материала
    assert reloaded.remove_material(reloaded.groups[0].uid, "mat_18") is True
    assert reloaded.remove_material(reloaded.groups[0].uid, "mat_18") is False
    assert reloaded.groups[0].material_ids == ["mat_16"]

    # Удаление всех групп восстанавливает группу по умолчанию
    for uid in [g.uid for g in list(reloaded.groups)]:
        assert reloaded.delete_group(uid) is True
    assert len(reloaded.groups) == 1
    assert reloaded.groups[0].name == DEFAULT_GROUP_NAME


def test_load_corrupted_json_falls_back_cleanly(tmp_path: Path) -> None:
    fpath = tmp_path / "broken.json"
    fpath.write_text("{not valid json", encoding="utf-8")
    store = load_favorite_materials(fpath, default_material_id="mat_default")
    assert len(store.groups) == 1
    assert store.groups[0].name == DEFAULT_GROUP_NAME
    assert store.active_material_id == "mat_default"


def test_composite_command_undo_redo_multiple_panels() -> None:
    p1 = Panel("Боковина 1", 0, 0, 0, 16, 720, 560, "ЛДСП 16", rebuild=False)
    p2 = Panel("Боковина 2", 584, 0, 0, 16, 720, 560, "ЛДСП 16", rebuild=False)
    old_name_1 = p1.name
    old_name_2 = p2.name

    stack = UndoStack()
    cmd = CompositeCommand(
        [
            EditPropertyCommand(p1, "name", old_name_1, "Стенка Л"),
            EditPropertyCommand(p2, "name", old_name_2, "Стенка П"),
        ],
        "Пакетное переименование",
    )
    stack.push(cmd, execute=True)
    assert (p1.name, p2.name) == ("Стенка Л", "Стенка П")

    stack.undo()
    assert (p1.name, p2.name) == (old_name_1, old_name_2)

    stack.redo()
    assert (p1.name, p2.name) == ("Стенка Л", "Стенка П")


# ── GUI-тесты (PyQt6 offscreen) ──────────────────────────────


class _FakeMat:
    def __init__(self, mid: str, name: str, thickness: float, sku: str = ""):
        self.id = mid
        self.name = name
        self.thickness_mm = thickness
        self.sku = sku
        self.color_rgb = (0.7, 0.65, 0.6)
        self.color_name = "Серый"
        self.texture_path = ""
        self.material_type = "ldsp"
        self.price_per_m2 = 1200.0
        self.currency = "₽"
        self.density = 680.0
        self.grain_direction = "none"
        self.max_drill_depth_face = 13.0
        self.max_drill_depth_edge = 35.0
        self.is_builtin = True
        self.notes = ""
        self.group_id = None

    @property
    def display_name(self) -> str:
        return f"{self.name} {self.thickness_mm:g} мм"


class _FakeCatalog:
    def __init__(self, mats: list[_FakeMat]):
        self._mats = {m.id: m for m in mats}

    def get_material(self, mid: str):
        return self._mats.get(mid)

    def list_materials(self, group_ids=None, active_only=True):
        return list(self._mats.values())

    def list_edges(self, group_ids=None, active_only=True):
        return []

    def list_fasteners(self, group_ids=None, active_only=True):
        return []

    def list_fastener_types(self):
        return []

    def list_groups(self):
        return []

    def stats(self):
        return {"materials": len(self._mats), "edges": 0, "fasteners": 0, "suppliers": 0, "db_path": ""}


@pytest.fixture
def qt_app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.mark.gui
def test_favorite_popup_groups_missing_material_and_signals(qt_app, tmp_path: Path) -> None:
    from ui.favorite_materials_popup import (
        ActiveMaterialStatusButton,
        CenteredMaterialStatusBar,
        FavoriteMaterialsPopup,
    )

    m1 = _FakeMat("m_mist", "МИСТ VL", 16.0, "U10307")
    m2 = _FakeMat("m_white", "Белый базовый", 18.0, "W980")
    cat = _FakeCatalog([m1, m2])

    store = FavoriteMaterialStore(active_material_id="m_mist")
    grp = store.ensure_default_group(default_material_id="m_mist")
    store.add_material(grp.uid, "m_deleted_from_db")

    sb = CenteredMaterialStatusBar()
    sb.resize(900, 26)
    btn = ActiveMaterialStatusButton(sb)
    btn.set_material(m1)
    sb.set_center_widget(btn)
    btn.show()
    sb.update_center_position()
    assert "МИСТ VL 16 мм" in btn.text()
    assert abs((btn.x() + btn.width() // 2) - sb.width() // 2) <= 2

    saved_calls: list[int] = []
    popup = FavoriteMaterialsPopup(
        None,
        store=store,
        catalog_getter=lambda: cat,
        project_material_ids_getter=lambda: ["m_white"],
        selected_panels_count_getter=lambda: 2,
        save_callback=lambda _st: saved_calls.append(1),
    )
    popup.reload_all()

    # Группа 0 — виртуальная «В проекте», группа 1 — «Площадные»
    assert popup.group_list.count() == 2
    assert popup.group_list.item(0).data(256) == PROJECT_VIRTUAL_GROUP_UID
    assert "В проекте (1)" in popup.group_list.item(0).text()
    assert "Площадные (2)" in popup.group_list.item(1).text()

    # В таблице «Площадные»: 1 валидный и 1 удалённый из БД
    assert popup.mat_table.rowCount() == 2
    assert "МИСТ VL 16 мм" in popup.mat_table.item(0, 0).text()
    assert "не найден в базе" in popup.mat_table.item(1, 0).text()

    # Выбор удалённого материала блокирует «Выбрать» и «Применить к выделенным», но разрешает «Убрать»
    popup.mat_table.selectRow(1)
    assert popup.btn_choose.isEnabled() is False
    assert popup.btn_apply_selected.isEnabled() is False
    assert popup.btn_remove_mat.isEnabled() is True

    # Выбор валидного материала — сигналы работают
    picked: list[str] = []
    applied: list[str] = []
    popup.material_selected.connect(picked.append)
    popup.apply_to_selected_requested.connect(applied.append)

    popup.mat_table.selectRow(0)
    assert popup.btn_choose.isEnabled() is True
    assert popup.btn_apply_selected.isEnabled() is True
    assert "(2)" in popup.btn_apply_selected.text()

    popup.btn_apply_selected.click()
    assert applied == ["m_mist"]

    popup.btn_choose.click()
    assert picked == ["m_mist"]

    # Переключение на виртуальную группу «В проекте» отключает редактирование группы
    popup.group_list.setCurrentRow(0)
    assert popup.mat_table.rowCount() == 1
    assert "Белый базовый 18 мм" in popup.mat_table.item(0, 0).text()
    assert popup.btn_add_from_catalog.isEnabled() is False
    assert popup.btn_remove_mat.isEnabled() is False
    assert popup.btn_del_group.isEnabled() is False


@pytest.mark.gui
def test_catalog_browser_favorite_batch_mode(qt_app) -> None:
    from ui.catalog_browser import CatalogBrowserDialog

    m1 = _FakeMat("m_mist", "МИСТ VL", 16.0, "U10307")
    cat = _FakeCatalog([m1])

    dlg = CatalogBrowserDialog(None, catalog=cat, favorite_group_name="Площадные")
    picked: list[str] = []
    dlg.favorite_material_picked.connect(picked.append)

    assert "Площадные" in dlg.windowTitle()
    assert dlg.mat_table.rowCount() == 1
    dlg.mat_table.selectRow(0)
    assert "+ Добавить в «Площадные»" in dlg.assign_btn.text()
    assert dlg.assign_btn.isEnabled() is True

    # Двойной клик добавляет материал и НЕ закрывает диалог
    dlg._on_material_double_clicked(dlg.mat_table.model().index(0, 0))
    assert picked == ["m_mist"]
    assert dlg.result() == 0

    dlg.set_favorite_feedback("Добавлено: 1")
    assert dlg.path_label.text() == "Добавлено: 1"
    dlg.close()
