"""Тесты Этапа 5: декомпозиция 7 оставшихся крупных UI-модулей (все файлы <= 900 строк)."""

from __future__ import annotations

import ast
from pathlib import Path

from tests.test_architecture import LEGACY_LINE_LIMIT_BASELINE, MAX_MODULE_LINES

ROOT_DIR = Path(__file__).resolve().parent.parent
UI_DIR = ROOT_DIR / "ui"
MAIN_WINDOW_CORE_DIR = UI_DIR / "main_window_core"


def _extract_dunder_all(py_path: Path) -> set[str]:
    """Извлекает строковые имена из верхнеуровневого ``__all__`` без импорта PyQt6."""
    tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__all__":
                    if isinstance(node.value, (ast.List, ast.Tuple)):
                        return {
                            elt.value
                            for elt in node.value.elts
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                        }
    return set()


def test_stage5_legacy_line_limit_baseline_is_empty() -> None:
    """После Этапа 5 не должно оставаться ни одного исключения > 900 строк."""
    assert LEGACY_LINE_LIMIT_BASELINE == {}, (
        f"Ожидался пустой LEGACY_LINE_LIMIT_BASELINE, найдено: {LEGACY_LINE_LIMIT_BASELINE}"
    )


def test_stage5_all_ui_modules_within_line_limit() -> None:
    """Каждый Python-файл в ui/ (включая ui/main_window_core/ и ui/panels/) <= 900 строк."""
    oversized: list[tuple[str, int]] = []
    for py_file in sorted(UI_DIR.rglob("*.py")):
        if "__pycache__" in py_file.parts:
            continue
        lines = len(py_file.read_text(encoding="utf-8").splitlines())
        if lines > MAX_MODULE_LINES:
            oversized.append((py_file.relative_to(ROOT_DIR).as_posix(), lines))
    assert not oversized, f"Файлы в ui/ превышают {MAX_MODULE_LINES} строк: {oversized}"


def test_stage5_main_window_core_mixins_no_cycles_and_no_method_collisions() -> None:
    """Миксины ui/main_window_core/ не импортируют ui.main_window и не дублируют имена методов."""
    assert MAIN_WINDOW_CORE_DIR.is_dir(), "Ожидался подпакет ui/main_window_core/"
    mixin_files = [
        p
        for p in sorted(MAIN_WINDOW_CORE_DIR.glob("*.py"))
        if p.name != "__init__.py"
    ]
    assert len(mixin_files) >= 6, f"Ожидалось >= 6 модулей миксинов, найдено {len(mixin_files)}"

    seen_methods: dict[str, str] = {}
    collisions: list[str] = []
    reverse_imports: list[str] = []

    for py_file in mixin_files:
        rel = py_file.relative_to(ROOT_DIR).as_posix()
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("ui.main_window"):
                if node.module == "ui.main_window":
                    reverse_imports.append(f"{rel}:{node.lineno}")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "ui.main_window":
                        reverse_imports.append(f"{rel}:{node.lineno}")

        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name.endswith("Mixin"):
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        if item.name in seen_methods:
                            collisions.append(
                                f"{item.name}: {seen_methods[item.name]} vs {rel}"
                            )
                        else:
                            seen_methods[item.name] = rel

    assert not reverse_imports, f"Обратные импорты ui.main_window из миксинов: {reverse_imports}"
    assert not collisions, f"Коллизии имён методов между миксинами MainWindow: {collisions}"


def test_stage5_ui_facades_preserve_public_exports() -> None:
    """Все 7 декомпозированных UI-фасадов сохраняют свои публичные символы."""
    expected: dict[str, set[str]] = {
        "ui/fastener_constructor_dialog.py": {
            "FastenerConstructorDialog",
            "ConfirmatPreview3D",
            "_SchemeWidget",
            "_FormulaCellDelegate",
            "_recolor_svg",
            "_themed_fastener_icon",
        },
        "ui/room_layout_dialog.py": {
            "RoomLayoutDialog",
            "RoomPlan2DCanvas",
            "SnapProductToWallDialog",
            "WallGapReportDialog",
            "render_room_svg_icon",
        },
        "ui/joint_schemes_tab.py": {
            "JointSchemesTab",
            "FastenerPickerDialog",
            "JointSchemePickerDialog",
            "_collect_available_fasteners",
        },
        "ui/catalog_browser.py": {"CatalogBrowserDialog"},
        "ui/panels/properties_panel.py": {"PropertiesDock", "_fmt_joint_num"},
        "ui/panels/assoc_panel.py": {"AssocDock", "AssocPanelWidget"},
    }
    for rel, required in expected.items():
        exports = _extract_dunder_all(ROOT_DIR / rel)
        missing = required - exports
        assert not missing, f"Фасад {rel} потерял экспорты __all__: {sorted(missing)}"

    # MainWindow должен быть определён в фасаде ui/main_window.py и наследовать все миксины
    mw_tree = ast.parse(
        (UI_DIR / "main_window.py").read_text(encoding="utf-8"),
        filename="ui/main_window.py",
    )
    mw_classes = {
        n.name: [ast.unparse(b) for b in n.bases]
        for n in mw_tree.body
        if isinstance(n, ast.ClassDef)
    }
    assert "MainWindow" in mw_classes, "MainWindow должен оставаться в ui/main_window.py"
    assert "QMainWindow" in mw_classes["MainWindow"]
    assert len(mw_classes["MainWindow"]) >= 7


def test_stage5_assoc_panel_still_works_headless() -> None:
    """После выделения _assoc_qt_compat.py панель ассоциаций по-прежнему работает headless."""
    from ui.panels.assoc_panel import AssocDock, AssocPanelWidget

    dock = AssocDock()
    assert isinstance(dock.panel, AssocPanelWidget)
    assert dock.current_assoc_ref() == (None, "")
