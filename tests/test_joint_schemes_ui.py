# -*- coding: utf-8 -*-
"""Тесты вкладки «Стыки» в Конструкторе фурнитуры (Этап 3).

Включает:
- pure-stdlib проверки AST, политик оформления из AGENTS.md §10 (отсутствие hardcoded hex/rgb,
  русские подписи, SVG-иконки с currentColor, проводка сигналов в FastenerConstructorDialog и MainWindow);
- GUI-тесты (@pytest.mark.gui) для интерактивной работы дерева, редактора и валидации под PyQt6.
"""

from __future__ import annotations

import ast
import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
JOINT_SCHEMES_TAB_PY = ROOT_DIR / "ui" / "joint_schemes_tab.py"
CONSTRUCTOR_DIALOG_PY = ROOT_DIR / "ui" / "fastener_constructor_dialog.py"
MAIN_WINDOW_PY = ROOT_DIR / "ui" / "main_window.py"
ICONS_DIR = ROOT_DIR / "ui" / "icons"

_HEX_COLOR_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
_RGB_COLOR_RE = re.compile(r"\brgba?\s*\(", re.IGNORECASE)


def test_joint_schemes_tab_ast_and_theme_policy() -> None:
    """Проверяет структуру вкладки «Стыки», русские подписи и отсутствие hardcoded цветов."""
    tab_files = [
        JOINT_SCHEMES_TAB_PY,
        ROOT_DIR / "ui" / "joint_schemes_pickers.py",
        ROOT_DIR / "ui" / "joint_schemes_editor.py",
    ]
    src = "\n".join(f.read_text(encoding="utf-8") for f in tab_files)
    cls_names: set[str] = set()
    fn_names: set[str] = set()
    for tf in tab_files:
        tree = ast.parse(tf.read_text(encoding="utf-8"), filename=str(tf))
        cls_names.update(n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef))
        fn_names.update(n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef))

    assert "FastenerPickerDialog" in cls_names
    assert "JointSchemesTab" in cls_names

    for required_fn in (
        "refresh_theme",
        "selected_scheme",
        "validate_for_accept",
        "save_library",
        "is_dirty",
        "_pick_main_fastener",
        "_pick_aux_fastener",
        "_clear_aux_fastener",
        "_add_group",
        "_add_scheme",
        "_duplicate_current_scheme",
        "_rename_selected_item",
        "_delete_selected_item",
        "_on_rules_table_changed",
    ):
        assert required_fn in fn_names, f"Отсутствует метод {required_fn} в ui/joint_schemes_tab.py"

    # Политика AGENTS.md §10: никаких hardcoded hex/rgb цветов, все цвета через current_theme()
    assert not _HEX_COLOR_RE.findall(src), (
        f"Найдены захардкоженные hex-цвета в ui/joint_schemes_tab.py: {_HEX_COLOR_RE.findall(src)}"
    )
    assert not _RGB_COLOR_RE.findall(src), (
        f"Найдены захардкоженные rgb()-цвета в ui/joint_schemes_tab.py: {_RGB_COLOR_RE.findall(src)}"
    )
    assert "current_theme()" in src
    assert "QDialogButtonBox" in src
    assert "QFormLayout" in src

    # Обязательные русские подписи из макета БАЗИС-Мебельщика
    for label in (
        "Наименование схемы:",
        "Основная фурнитура:",
        "Сохранять модель фурнитуры в параметрах схемы",
        "Дополнительная фурнитура:",
        "Тип схемы:",
        "Фиксированный отступ от краев:",
        "В % от длины стыка",
        "Фиксировать отступ",
        "Смещение дополнительной фурнитуры от основной:",
        "1-2 дополнительной фурнитуры симметрично",
        "Минимальная длина стыка для установки:",
        "Минимальная ширина стыка для установки:",
        "фурнитуры на длину стыка",
        "Длина",
        "Кол-во",
    ):
        assert label in src, f"Отсутствует обязательная подпись: {label!r}"


def test_stage3_svg_icons_valid_and_themed() -> None:
    """Новые SVG-иконки для вкладки «Стыки» — валидный XML с viewBox и currentColor."""
    for name in ("struct_joint_scheme.svg", "action_subgroup.svg"):
        path = ICONS_DIR / name
        assert path.is_file(), f"Не найдена SVG-иконка {path}"
        content = path.read_text(encoding="utf-8")
        assert "currentColor" in content, f"{name} должна использовать currentColor"
        root = ET.fromstring(content)
        assert root.tag.endswith("svg")
        assert root.attrib.get("viewBox") == "0 0 24 24"


def test_fastener_constructor_and_main_window_stage3_wiring() -> None:
    """FastenerConstructorDialog подключает вкладку «Стыки» и API выбора схемы, MainWindow её обрабатывает."""
    ctor_files = [
        CONSTRUCTOR_DIALOG_PY,
        ROOT_DIR / "ui" / "fastener_constructor_table.py",
        ROOT_DIR / "ui" / "fastener_preview3d.py",
    ]
    ctor_src = "\n".join(f.read_text(encoding="utf-8") for f in ctor_files)
    ctor_fns: set[str] = set()
    for cf in ctor_files:
        ctor_tree = ast.parse(cf.read_text(encoding="utf-8"), filename=str(cf))
        ctor_fns.update(n.name for n in ast.walk(ctor_tree) if isinstance(n, ast.FunctionDef))

    for fn in (
        "active_selection_kind",
        "selected_scheme",
        "_collect_constructor_fastener_dicts",
        "_save_active_tab",
        "_on_schemes_dirty_changed",
        "_on_scheme_double_clicked",
    ):
        assert fn in ctor_fns, f"Отсутствует метод {fn} в FastenerConstructorDialog"

    assert '"Стыки"' in ctor_src
    assert "scheme_accepted" in ctor_src
    assert "joint_schemes_tab.refresh_theme()" in ctor_src
    assert "struct_joint_scheme.svg" in ctor_src

    mw_files = [MAIN_WINDOW_PY] + sorted((ROOT_DIR / "ui" / "main_window_core").glob("*.py"))
    mw_src = "\n".join(f.read_text(encoding="utf-8") for f in mw_files)
    assert 'active_selection_kind() == "scheme"' in mw_src
    assert "dlg.selected_scheme()" in mw_src


try:
    import pytest
except ImportError:  # pragma: no cover - контейнер без pytest
    pytest = None  # type: ignore[assignment]


if pytest is not None:

    @pytest.mark.gui
    def test_joint_schemes_tab_gui_editing_and_dialog_accept(qapp, tmp_path, monkeypatch) -> None:
        """GUI-проверка вкладки «Стыки»: дерево, динамический блок доп. фурнитуры, таблица и OK."""
        pytest.importorskip("PyQt6")
        assert qapp is not None
        from domain.joint_schemes import default_joint_scheme_library
        from ui.fastener_constructor_dialog import FastenerConstructorDialog
        from ui.joint_schemes_tab import JointSchemesTab

        store_file = tmp_path / "joint_schemes.json"
        monkeypatch.setattr(
            "domain.joint_schemes._schemes_storage_file",
            lambda custom_path=None: store_file if custom_path is None else Path(custom_path),
        )

        tab = JointSchemesTab(library=default_joint_scheme_library())
        dlg = None
        try:
            # По умолчанию выбрана схема без доп. фурнитуры — блок смещения скрыт
            sch0 = tab.selected_scheme()
            assert sch0 is not None
            assert not sch0.has_aux_fastener()
            assert tab._aux_settings_box.isHidden()

            # Изменение имени и отступа помечает вкладку как dirty
            tab.edit_name.setText("Тестовая схема 16 мм")
            tab.spin_edge_offset.setValue(64.0)
            assert tab.is_dirty()
            updated = tab.selected_scheme()
            assert updated is not None
            assert updated.name == "Тестовая схема 16 мм"
            assert abs(updated.edge_offset_mm - 64.0) < 1e-6

            # Очистка имени блокирует принятие
            tab.edit_name.setText("   ")
            ok, err = tab.validate_for_accept()
            assert not ok and err
            tab.edit_name.setText("Тестовая схема 16 мм")
            ok2, _ = tab.validate_for_accept()
            assert ok2

            # Сохранение снимает флаг dirty и пишет файл на диск
            assert tab.save_library()
            assert not tab.is_dirty()
            assert store_file.is_file()

            # Открытие диалога сразу на вкладке «Стыки»
            dlg = FastenerConstructorDialog(initial_tab="joints")
            assert dlg.active_selection_kind() == "scheme"
            assert dlg.selected_scheme() is not None
        finally:
            if dlg is not None:
                dlg.close()
            tab.close()
