"""Тесты многовкладочного режима проектов и изоляции автосохранения по вкладкам."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from infra.project_io import (
    DEFAULT_PROJECT_NAME,
    autosave_file_path,
    clear_autosave,
    extract_autosave_pid,
    load_autosave,
    write_autosave,
)
from models.panel import Block, Panel
from ui.document_state import DocumentState

ROOT_DIR = Path(__file__).resolve().parent.parent


def test_document_state_unique_tab_ids_and_defaults() -> None:
    d1 = DocumentState(project_name="Шкаф 1")
    d2 = DocumentState(project_name="Шкаф 2")

    assert d1.tab_id
    assert d2.tab_id
    assert d1.tab_id != d2.tab_id
    assert d1.project_name == "Шкаф 1"
    assert d2.project_name == "Шкаф 2"
    assert d1.project_path is None
    assert d1.is_modified is False
    assert d1.editing_room_context is None

    # Независимое изменение одного документа не затрагивает второй
    d1.is_modified = True
    d1.project_path = "C:/tmp/a.ncs"
    assert d2.is_modified is False
    assert d2.project_path is None

    default_state = DocumentState()
    assert default_state.project_name == DEFAULT_PROJECT_NAME


def test_autosave_per_tab_isolation(tmp_path: Path) -> None:
    pid = os.getpid()
    p1 = Block("Блок 1")
    p1.add_panel(Panel("Боковина 1", 0, 0, 0, 16, 720, 560, rebuild=False))
    p2 = Block("Блок 2")
    p2.add_panel(Panel("Боковина 2", 0, 0, 0, 16, 800, 500, rebuild=False))

    path_a = write_autosave(
        [p1],
        project_name="Проект A",
        base_dir=tmp_path,
        pid=pid,
        tab_id="tabA123",
    )
    path_b = write_autosave(
        [p2],
        project_name="Проект B",
        base_dir=tmp_path,
        pid=pid,
        tab_id="tabB456",
    )

    assert path_a != path_b
    assert path_a.is_file()
    assert path_b.is_file()
    assert extract_autosave_pid(path_a) == pid
    assert extract_autosave_pid(path_b) == pid
    assert path_a == autosave_file_path(tmp_path, pid=pid, tab_id="tabA123")

    res_a, meta_a = load_autosave(autosave_path=path_a)
    assert res_a.name == "Проект A"
    assert meta_a["tab_id"] == "tabA123"

    # Очистка вкладки A не должна удалять резервную копию вкладки B
    clear_autosave(base_dir=tmp_path, pid=pid, tab_id="tabA123")
    assert not path_a.exists()
    assert path_b.is_file()

    # Общая очистка процесса (например, при корректном выходе) удаляет оставшиеся файлы вкладок
    clear_autosave(base_dir=tmp_path, pid=pid, clear_orphaned=False)
    assert not path_b.exists()


def test_file_menu_replaces_empty_project_with_create_model() -> None:
    menus_src = (ROOT_DIR / "ui" / "main_window_core" / "menus_toolbars.py").read_text(encoding="utf-8")
    io_src = (ROOT_DIR / "ui" / "main_window_core" / "project_io_actions.py").read_text(encoding="utf-8")

    assert "Новый пустой проект" not in menus_src
    assert "self.new_project" not in menus_src
    assert "def new_project(" not in io_src
    assert "Создать модель…" in menus_src
    assert "self._on_home_create_model" in menus_src
    assert "Закрыть вкладку" in menus_src


@pytest.mark.gui
def test_central_workspace_tabs_and_close_last_emits_signal(monkeypatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication
    from ui.viewport import CentralWorkspace

    _app = QApplication.instance() or QApplication([])
    ws = CentralWorkspace(create_initial_tab=False)

    last_closed: list[bool] = []
    ws.last_tab_closed.connect(lambda: last_closed.append(True))

    vp1 = ws.add_new_model("Первый")
    vp1.doc_state.project_path = str(ROOT_DIR / "first.ncs")
    vp2 = ws.add_new_model("Второй")
    assert ws.count() == 2
    assert ws.current_viewport() is vp2
    assert ws.find_viewport_by_path(str(ROOT_DIR / "first.ncs")) is vp1

    # Кнопка «+» должна быть прижата справа к последней вкладке, а не в правом углу окна
    ws.resize(900, 400)
    ws._position_new_tab_button()
    last_tab_right = ws.tabBar().x() + ws.tabBar().tabRect(ws.count() - 1).right()
    assert ws.cornerWidget() is None
    assert ws._new_tab_btn.x() == last_tab_right + 4

    # Блокировка закрытия через before_close_tab
    ws.before_close_tab = lambda target: target is not vp2
    assert ws.close_tab(ws.indexOf(vp2)) is False
    assert ws.count() == 2

    # Разрешённое закрытие всех вкладок вызывает last_tab_closed
    ws.before_close_tab = None
    assert ws.close_tab(ws.indexOf(vp2)) is True
    assert ws.count() == 1
    assert last_closed == []

    assert ws.close_tab(ws.indexOf(vp1)) is True
    assert ws.count() == 0
    assert last_closed == [True]


@pytest.mark.gui
def test_main_window_init_and_doc_state_before_workspace(monkeypatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication
    from ui.main_window import MainWindow

    _app = QApplication.instance() or QApplication([])
    win = MainWindow()
    try:
        assert win.is_home_page_visible() is True
        assert win.project_name == DEFAULT_PROJECT_NAME
        assert win.is_modified is False
        assert hasattr(win, "act_create_model")
        assert hasattr(win, "act_close_tab")
    finally:
        win._autosave_timer.stop()
        win._autosave_recovery_timer.stop()
        win.close()
