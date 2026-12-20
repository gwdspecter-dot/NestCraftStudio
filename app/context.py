"""Точка композиции сервисов приложения (Composition Root — Этап 6).

Объединяет основные сервисы времени выполнения (каталог, B-Rep геометрия,
контроллер сцены и менеджер фоновых задач) в единый контейнер ``AppContext``
с поддержкой как штатного запуска приложения (``create_default``), так и
полностью изолированного запуска в тестах (``create_isolated``).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Optional

from app.background_tasks import BackgroundTaskManager
from app.geometry_service import GeometryService
from app.scene_controller import SceneController
from domain.fastener_constructor import clear_fastener_constructor_session_cache
from domain.fastener_corner_bracket import clear_corner_bracket_session_cache
from domain.fastener_double_minifix import clear_double_minifix_session_cache
from domain.fastener_shelf_pin import clear_shelf_pin_session_cache
from domain.joint_schemes import clear_joint_schemes_session_cache
from infra.catalog import CatalogService
from infra.catalog.db import get_default_db_path
from infra.logging_setup import get_logger
from models.panel import Panel

_log = get_logger("app_context")


@dataclass
class AppContext:
    """Контейнер основных сервисов NestCraft Studio."""

    catalog: CatalogService
    geometry: GeometryService
    scene: SceneController
    bg_tasks: BackgroundTaskManager
    isolated: bool = False
    _closed: bool = field(default=False, init=False, repr=False)
    _prev_context: Optional["AppContext"] = field(default=None, init=False, repr=False)
    _prev_panel_controller: Any = field(default=None, init=False, repr=False)
    _prev_panel_unbound: bool = field(default=False, init=False, repr=False)

    _current: ClassVar[Optional["AppContext"]] = None

    # ── Фабрики ───────────────────────────────────────────────

    @classmethod
    def create_default(cls, db_path: Optional[Path | str] = None) -> "AppContext":
        """Создаёт и регистрирует рабочий контекст приложения поверх стандартных сервисов."""
        catalog = CatalogService.instance(db_path)
        geometry = GeometryService.instance()
        scene = SceneController(catalog_service=catalog, geometry_service=geometry)
        SceneController.set_instance(scene)
        bg_tasks = BackgroundTaskManager.instance()
        ctx = cls(
            catalog=catalog,
            geometry=geometry,
            scene=scene,
            bg_tasks=bg_tasks,
            isolated=False,
        )
        cls._current = ctx
        return ctx

    @classmethod
    def create_isolated(cls, db_path: Path | str) -> "AppContext":
        """Создаёт полностью изолированный контекст с собственной БД каталога.

        Не изменяет глобальные синглтоны ``CatalogService`` / ``GeometryService`` /
        ``BackgroundTaskManager`` — подходит для изолированных тестов и вложенных
        сценариев через ``with AppContext.create_isolated(...):``.
        """
        catalog = CatalogService(db_path)
        catalog.open()
        geometry = GeometryService()
        scene = SceneController(catalog_service=catalog, geometry_service=geometry)
        bg_tasks = BackgroundTaskManager()
        return cls(
            catalog=catalog,
            geometry=geometry,
            scene=scene,
            bg_tasks=bg_tasks,
            isolated=True,
        )

    @classmethod
    def current(cls) -> "AppContext":
        """Возвращает текущий активный контекст, лениво создавая стандартный."""
        if cls._current is None or cls._current._closed:
            return cls.create_default()
        return cls._current

    @classmethod
    def peek_current(cls) -> Optional["AppContext"]:
        """Возвращает активный контекст без ленивой инициализации (или ``None``)."""
        if cls._current is not None and cls._current._closed:
            return None
        return cls._current

    @classmethod
    def set_current(cls, ctx: Optional["AppContext"]) -> None:
        """Явно задаёт текущий активный контекст (или сбрасывает его в ``None``)."""
        cls._current = ctx
        if ctx is not None:
            ctx.scene.bind_to_panel_class()

    @classmethod
    def reset(cls) -> None:
        """Сбрасывает ссылку на текущий контекст без принудительного закрытия чужих ресурсов."""
        cls._current = None

    # ── Контекстный менеджер и завершение ─────────────────────

    def activate(self) -> "AppContext":
        """Делает этот контекст текущим и привязывает его ``scene`` к ``Panel``."""
        self._prev_context = type(self)._current
        self._prev_panel_controller = Panel._scene_controller
        self._prev_panel_unbound = bool(Panel._controller_unbound)
        type(self)._current = self
        self.scene.bind_to_panel_class()
        return self

    def __enter__(self) -> "AppContext":
        return self.activate()

    def __exit__(self, _exc_type: Any, _exc_val: Any, _exc_tb: Any) -> None:
        prev_ctx = self._prev_context
        prev_ctrl = self._prev_panel_controller
        prev_unbound = self._prev_panel_unbound
        was_current = type(self)._current is self
        try:
            self.shutdown(close_shared=False)
        finally:
            if was_current or type(self)._current is self:
                type(self)._current = prev_ctx
            Panel._scene_controller = prev_ctrl
            Panel._controller_unbound = prev_unbound

    def close_catalog(self) -> None:
        """Закрывает текущее соединение БД каталога (например, перед переносом рабочей папки)."""
        try:
            self.catalog.close()
        except (sqlite3.Error, RuntimeError, OSError) as exc:
            _log.debug("Закрытие CatalogService перед сменой рабочей папки пропущено: %s", exc)

    def reload_workspace(self) -> None:
        """Переоткрывает каталог по актуальному пути рабочей папки и сбрасывает кэши конструкторов."""
        self.catalog.reopen(get_default_db_path())
        clear_fastener_constructor_session_cache()
        clear_corner_bracket_session_cache()
        clear_double_minifix_session_cache()
        clear_shelf_pin_session_cache()
        clear_joint_schemes_session_cache()

    def shutdown(self, *, timeout_ms: int = 2000, close_shared: bool = True) -> None:
        """Корректно завершает фоновые задачи и закрывает ресурсы контекста."""
        if self._closed:
            return
        self._closed = True

        try:
            self.bg_tasks.wait_for_done(timeout_ms)
        except (RuntimeError, OSError) as exc:
            _log.debug("Ожидание BackgroundTaskManager при shutdown пропущено: %s", exc)

        geo_pool = getattr(self.geometry, "_pool", None)
        if geo_pool is not None:
            try:
                geo_pool.waitForDone(timeout_ms)
            except (RuntimeError, OSError) as exc:
                _log.debug("Ожидание пула GeometryService при shutdown пропущено: %s", exc)

        if self.isolated:
            try:
                self.catalog.close()
            except (sqlite3.Error, RuntimeError, OSError) as exc:
                _log.debug("Закрытие CatalogService при shutdown пропущено: %s", exc)
            if Panel._scene_controller is self.scene:
                Panel._scene_controller = None
                Panel._controller_unbound = False
        elif close_shared:
            try:
                if CatalogService._instance is self.catalog:
                    CatalogService.reset()
                else:
                    self.catalog.close()
            except (sqlite3.Error, RuntimeError, OSError) as exc:
                _log.debug("Закрытие CatalogService при shutdown пропущено: %s", exc)
            if SceneController._instance is self.scene:
                SceneController.reset()
            elif Panel._scene_controller is self.scene:
                Panel._scene_controller = None
                Panel._controller_unbound = False

        if type(self)._current is self:
            type(self)._current = None


__all__ = ["AppContext"]
