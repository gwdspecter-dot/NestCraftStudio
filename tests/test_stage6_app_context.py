"""Тесты Этапа 6: точка композиции AppContext и финальная архитектурная очистка."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent


def _snapshot_global_state():
    from app.background_tasks import BackgroundTaskManager
    from app.context import AppContext
    from app.scene_controller import SceneController
    from infra.catalog import CatalogService
    from models.panel import Panel

    return (
        AppContext.peek_current(),
        CatalogService._instance,
        SceneController._instance,
        Panel._scene_controller,
        bool(Panel._controller_unbound),
        BackgroundTaskManager._instance,
    )


def _restore_global_state(snap) -> None:
    from app.background_tasks import BackgroundTaskManager
    from app.context import AppContext
    from app.scene_controller import SceneController
    from infra.catalog import CatalogService
    from models.panel import Panel

    prev_ctx, prev_cat, prev_sc, prev_panel_sc, prev_unbound, prev_bg = snap
    if prev_cat is not None and getattr(prev_cat, "_conn", None) is not None:
        CatalogService._instance = prev_cat
    else:
        CatalogService._instance = None
    if prev_sc is not None and (
        getattr(prev_sc, "_catalog_service", None) is None
        or getattr(getattr(prev_sc, "_catalog_service", None), "_conn", None) is not None
    ):
        SceneController._instance = prev_sc
    else:
        SceneController._instance = None
    if prev_panel_sc is not None and (
        getattr(prev_panel_sc, "_catalog_service", None) is None
        or getattr(getattr(prev_panel_sc, "_catalog_service", None), "_conn", None) is not None
    ):
        Panel._scene_controller = prev_panel_sc
        Panel._controller_unbound = prev_unbound
    else:
        Panel._scene_controller = SceneController._instance
        Panel._controller_unbound = False if SceneController._instance is not None else prev_unbound
    BackgroundTaskManager._instance = prev_bg
    if prev_ctx is not None and not getattr(prev_ctx, "_closed", False):
        AppContext._current = prev_ctx
    else:
        AppContext._current = None


def test_app_context_create_default_current_peek_and_shutdown(tmp_path: Path) -> None:
    """AppContext.create_default связывает все сервисы и корректно освобождает ресурсы при shutdown."""
    from app.background_tasks import BackgroundTaskManager
    from app.context import AppContext
    from app.geometry_service import GeometryService
    from app.scene_controller import SceneController
    from infra.catalog import CatalogService
    from models.panel import Panel

    snap = _snapshot_global_state()
    try:
        AppContext.reset()
        SceneController.reset()
        CatalogService.reset()
        assert AppContext.peek_current() is None

        db_file = tmp_path / "default_ctx.db"
        ctx = AppContext.create_default(db_path=db_file)
        assert ctx.isolated is False
        assert AppContext.peek_current() is ctx
        assert AppContext.current() is ctx
        assert ctx.catalog is CatalogService._instance
        assert ctx.geometry is GeometryService.instance()
        assert ctx.scene is SceneController._instance
        assert ctx.bg_tasks is BackgroundTaskManager.instance()
        assert Panel._scene_controller is ctx.scene

        panel = Panel(
            name="Боковина",
            x=0,
            y=0,
            z=0,
            width=16,
            height=720,
            depth=560,
            rebuild=False,
        )
        assert panel.material_id == "mat_mist_vl_16"
        assert panel.material_thickness == 16.0

        ctx.shutdown()
        assert AppContext.peek_current() is None
        assert CatalogService._instance is None
        assert SceneController._instance is None
        assert Panel._scene_controller is None
        # Повторный shutdown идемпотентен
        ctx.shutdown()
    finally:
        CatalogService.reset()
        SceneController.reset()
        _restore_global_state(snap)


def test_app_context_isolated_preserves_shared_singletons_and_restores_previous(
    tmp_path: Path,
) -> None:
    """create_isolated работает в собственном SQLite-контексте, не трогая общие синглтоны."""
    from app.context import AppContext
    from app.scene_controller import SceneController
    from infra.catalog import CatalogService
    from infra.catalog.models import Material
    from models.panel import Panel

    snap = _snapshot_global_state()
    try:
        AppContext.reset()
        SceneController.reset()
        CatalogService.reset()

        base = AppContext.create_default(db_path=tmp_path / "shared.db")
        base_cat = base.catalog
        base_sc = base.scene

        iso_db = tmp_path / "isolated.db"
        with AppContext.create_isolated(iso_db) as iso:
            assert iso.isolated is True
            assert AppContext.peek_current() is iso
            assert CatalogService._instance is base_cat
            assert SceneController._instance is base_sc
            assert Panel._scene_controller is iso.scene

            base_mat = iso.catalog.default_material()
            custom_mat = Material(
                id="mat_iso_custom_18",
                sku="ISO-18",
                name="Изолированный ЛДСП",
                category_id=base_mat.category_id,
                material_type="ldsp",
                thickness_mm=18.0,
                is_builtin=False,
            )
            iso.catalog.insert_material(custom_mat)

            panel = Panel(
                name="Полка изо",
                x=0,
                y=0,
                z=0,
                width=568,
                height=18,
                depth=500,
                material_id="mat_iso_custom_18",
                rebuild=False,
            )
            assert panel.material_id == "mat_iso_custom_18"
            assert panel.material == "Изолированный ЛДСП 18 мм"
            assert panel.material_thickness == 18.0
            assert base_cat.get_material("mat_iso_custom_18") is None

        assert AppContext.peek_current() is base
        assert Panel._scene_controller is base_sc
        assert iso._closed is True
        assert iso.catalog._conn is None
        assert base_cat._conn is not None
        assert base_cat.default_material() is not None
    finally:
        CatalogService.reset()
        SceneController.reset()
        _restore_global_state(snap)


def test_app_context_wired_in_entry_and_ui_ast() -> None:
    """AST-проверка подключения AppContext в main.py и ключевых UI-компонентах без запуска Qt."""
    main_src = (ROOT_DIR / "main.py").read_text(encoding="utf-8")
    assert "AppContext.create_default()" in main_src
    assert "aboutToQuit.connect(app_ctx.shutdown)" in main_src
    assert "MainWindow(context=app_ctx)" in main_src

    checks = [
        ("ui/main_window.py", "MainWindow", ("context",), "self.app_context.bg_tasks"),
        ("ui/viewport.py", "Viewport3D", ("context",), "self.app_context.geometry"),
        ("ui/viewport.py", "CentralWorkspace", ("context",), "Viewport3D(name, context=self.app_context)"),
        ("ui/panels/properties_panel.py", "PropertiesDock", ("context",), "_app_context"),
        ("ui/catalog_browser.py", "CatalogBrowserDialog", ("catalog",), "self._catalog = catalog"),
    ]
    for rel, cls_name, expected_kwonly_or_arg, needle in checks:
        src = (ROOT_DIR / rel).read_text(encoding="utf-8")
        assert needle in src, f"{rel}: отсутствует ожидаемая привязка '{needle}'"
        tree = ast.parse(src, filename=rel)
        init_fn = None
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name == cls_name:
                for item in node.body:
                    if isinstance(item, ast.FunctionDef) and item.name == "__init__":
                        init_fn = item
                        break
        assert init_fn is not None, f"{rel}: не найден {cls_name}.__init__"
        arg_names = [a.arg for a in init_fn.args.args] + [a.arg for a in init_fn.args.kwonlyargs]
        for expected_arg in expected_kwonly_or_arg:
            assert expected_arg in arg_names, (
                f"{rel}: в {cls_name}.__init__ отсутствует параметр '{expected_arg}'"
            )

    menus_src = (ROOT_DIR / "ui/main_window_core/menus_toolbars.py").read_text(encoding="utf-8")
    assert 'PropertiesDock(self, context=getattr(self, "app_context", None))' in menus_src

    tools_src = (ROOT_DIR / "ui/main_window_core/tools_catalog.py").read_text(encoding="utf-8")
    assert "CatalogBrowserDialog(self, target_panel_name=target_name, catalog=catalog)" in tools_src


def test_stage6_architecture_baselines_cleared_and_clean() -> None:
    """По завершении Этапа 6 все легаси-исключения в test_architecture.py пусты, а context.py укладывается в лимит."""
    from tests import test_architecture

    assert test_architecture.LEGACY_REVERSE_IMPORT_BASELINE == {}
    assert test_architecture.LEGACY_LINE_LIMIT_BASELINE == {}
    ctx_lines = len((ROOT_DIR / "app/context.py").read_text(encoding="utf-8").splitlines())
    assert ctx_lines <= test_architecture.MAX_MODULE_LINES


def test_catalog_service_instance_reopens_if_closed_and_stage6_leaves_catalog_usable(
    tmp_path: Path,
) -> None:
    """После тестов AppContext и ручного close() вызов CatalogService.instance() не падает с 'not opened'."""
    from infra.catalog import CatalogService

    snap = _snapshot_global_state()
    try:
        CatalogService.reset()
        pre_cat = CatalogService.instance(tmp_path / "pre_existing.db")
        assert pre_cat.stats()["materials"] >= 1

        # Имитируем запуск stage6-тестов поверх уже открытого ранее каталога
        test_app_context_create_default_current_peek_and_shutdown(tmp_path)
        restored = CatalogService.instance()
        assert restored.stats()["materials"] >= 1

        # Если синглтон закрыт напрямую без reset(), instance() должен переоткрыть его
        restored.close()
        assert restored._conn is None
        reopened = CatalogService.instance()
        assert reopened._conn is not None
        assert reopened.stats()["materials"] >= 1
    finally:
        CatalogService.reset()
        _restore_global_state(snap)

