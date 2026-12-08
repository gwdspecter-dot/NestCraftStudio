"""Тесты Этапа 4: декомпозиция Viewport3D в пакет ui/viewport_core и фасад ui/viewport.py."""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
VIEWPORT_FACADE = ROOT_DIR / "ui" / "viewport.py"
VIEWPORT_CORE_DIR = ROOT_DIR / "ui" / "viewport_core"

EXPECTED_CORE_MODULES: tuple[str, ...] = (
    "__init__.py",
    "camera.py",
    "drag_paste.py",
    "fastener_mode.py",
    "fastener_placement.py",
    "gl_resources.py",
    "hole_nav.py",
    "keyboard_events.py",
    "measure_tool.py",
    "mouse_press_move.py",
    "mouse_release_pick.py",
    "resize_handles.py",
    "room_render.py",
    "scene_render.py",
    "section_collision.py",
    "shaders.py",
    "snapping.py",
)


def _iter_viewport_files() -> list[Path]:
    return [VIEWPORT_FACADE] + sorted(VIEWPORT_CORE_DIR.glob("*.py"))


def test_viewport_core_modules_exist_and_obey_line_limit() -> None:
    """Все подмодули ui/viewport_core/ и фасад ui/viewport.py укладываются в лимит 900 строк."""
    assert VIEWPORT_CORE_DIR.is_dir(), "Ожидался пакет ui/viewport_core/"
    present = {p.name for p in VIEWPORT_CORE_DIR.glob("*.py")}
    for expected in EXPECTED_CORE_MODULES:
        assert expected in present, f"Отсутствует подмодуль ui/viewport_core/{expected}"

    for fpath in _iter_viewport_files():
        lines = fpath.read_text(encoding="utf-8").splitlines()
        rel = fpath.relative_to(ROOT_DIR).as_posix()
        assert len(lines) <= 900, f"{rel}: {len(lines)} строк > 900"


def test_viewport_core_has_no_reverse_import_to_facade() -> None:
    """Подмодули ui/viewport_core/ не импортируют фасад ui.viewport (строгий DAG без циклов)."""
    for fpath in sorted(VIEWPORT_CORE_DIR.glob("*.py")):
        rel = fpath.relative_to(ROOT_DIR).as_posix()
        tree = ast.parse(fpath.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name != "ui.viewport", f"{rel}:{node.lineno}: цикл импорта ui.viewport"
            elif isinstance(node, ast.ImportFrom):
                assert node.module != "ui.viewport", f"{rel}:{node.lineno}: цикл импорта из ui.viewport"


def test_viewport_mixins_have_no_duplicate_method_definitions() -> None:
    """Миксины Viewport3D не перекрывают методы друг друга и сохраняют все ключевые точки входа."""
    counts: Counter[str] = Counter()
    locations: dict[str, list[str]] = {}

    for fpath in _iter_viewport_files():
        rel = fpath.relative_to(ROOT_DIR).as_posix()
        tree = ast.parse(fpath.read_text(encoding="utf-8"), filename=rel)
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and (node.name == "Viewport3D" or node.name.startswith("Viewport")):
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        counts[item.name] += 1
                        locations.setdefault(item.name, []).append(f"{rel}:{node.name}.{item.name}")

    dups = {name: locations[name] for name, cnt in counts.items() if cnt > 1}
    assert not dups, f"Дублирующиеся определения методов в миксинах Viewport3D: {dups}"

    required_api = {
        "__init__",
        "initializeGL",
        "resizeGL",
        "paintGL",
        "paintEvent",
        "mousePressEvent",
        "mouseMoveEvent",
        "mouseReleaseEvent",
        "mouseDoubleClickEvent",
        "wheelEvent",
        "keyPressEvent",
        "keyReleaseEvent",
        "closeEvent",
        "set_Standard_view",
        "animate_camera_to",
        "go_home_view",
        "start_fastener_mode",
        "start_scheme_placement",
        "stop_fastener_mode",
        "start_measure_mode",
        "start_drag_mode",
        "copy_selection",
        "begin_paste_mode",
        "toggle_section_mode",
        "toggle_section_cap",
        "toggle_ghost_others_mode",
        "toggle_live_collision_mode",
        "set_room_workspace",
        "set_bounding_frame",
        "pick_hole_at_screen",
        "delete_selected",
        "undo",
        "redo",
    }
    missing = required_api - set(counts)
    assert not missing, f"В композиции Viewport3D отсутствуют обязательные методы: {sorted(missing)}"


def test_viewport_facade_exports_and_removes_legacy_baseline() -> None:
    """Фасад ui/viewport.py экспортирует Viewport3D, CentralWorkspace и шейдеры; baseline очищен."""
    from tests.test_architecture import LEGACY_LINE_LIMIT_BASELINE

    assert "ui/viewport.py" not in LEGACY_LINE_LIMIT_BASELINE

    tree = ast.parse(VIEWPORT_FACADE.read_text(encoding="utf-8"), filename="ui/viewport.py")
    all_node = next(
        n.value
        for n in tree.body
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "__all__" for t in n.targets)
    )
    assert isinstance(all_node, ast.List)
    exported = {el.value for el in all_node.elts if isinstance(el, ast.Constant) and isinstance(el.value, str)}
    for sym in ("Viewport3D", "CentralWorkspace", "_SOLID_VS", "_SOLID_FS", "_SECTION_CAP_FS", "_link_program"):
        assert sym in exported, f"Символ '{sym}' должен реэкспортироваться из ui/viewport.py"
