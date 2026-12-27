"""Главный 3D-вьюпорт (Viewport3D) и контейнер вкладок моделей (CentralWorkspace).

Модуль служит композиционным фасадом: реализация сгруппирована по подмодулям
пакета ``ui.viewport_core`` (камера, привязки, GPU-ресурсы, рендер сцены и
помещения, сечение/коллизии, крепёж, навигация по отверстиям, линейка,
перетаскивание, ручки ресайза, мышь и клавиатура).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

import numpy as np
from PyQt6.QtCore import (
    QPoint,
    QRect,
    QSize,
    QTimer,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import QAction, QSurfaceFormat
from PyQt6.QtOpenGLWidgets import QOpenGLWidget
from PyQt6.QtWidgets import QMenu, QTabWidget, QToolButton
from app.clipboard import ClipboardPayload
from app.context import AppContext
from app.undo import UndoStack
from cad import math3d
from cad.room_geometry import WallGapReport
from domain.dimension import DimensionAngle, DimensionLine, MeasureTarget
from domain.guides import GuideManager
from domain.hole_nav import HoleHit
from domain.joint import SINGLE_FASTENER_PRESET_ID
from domain.joint_schemes import JointScheme, SchemeFastenerPlacement
from domain.panel_niche import NichePlacementResult
from domain.panel_placement import PanelBox, PanelPlacementConfig
from domain.panel_placement_input import PlacementInputSpec
from domain.snap_engine import SceneSnapCache, SnapEngine, SnapResult
from infra.logging_setup import get_logger
from models.bounding_frame import BoundingFrame
from models.guide import GuideLine
from models.panel import Block, Panel, ParametricCabinet, bind_scene_blocks
from models.room_frame import RoomWorkspace
from ui.document_state import DocumentState
from ui.icon_utils import render_svg_icon
from ui.theme import current_theme
from ui.viewport_core.gl_line_cache import StaticLineBatchCache
from ui.viewport_core import (
    ViewportCameraMixin,
    ViewportSnappingMixin,
    ViewportGpuMixin,
    ViewportSceneRenderMixin,
    ViewportRoomRenderMixin,
    ViewportSectionCollisionMixin,
    ViewportFastenerModeMixin,
    ViewportFastenerPlacementMixin,
    ViewportAutoFastenerMixin,
    ViewportHoleNavMixin,
    ViewportMeasureMixin,
    ViewportDragPasteMixin,
    ViewportStretchModeMixin,
    ViewportResizeHandlesMixin,
    ViewportPanelPlacementMixin,
    ViewportMachiningModeMixin,
    ViewportGuideToolMixin,
    ViewportMousePressMoveMixin,
    ViewportMouseReleasePickMixin,
    ViewportVisibilityMenuMixin,
    ViewportKeyboardEventsMixin,
    _GL_ARRAYS_SEQ,
    _GPU_ID_SEQ,
    _LINE_FS,
    _LINE_VS,
    _SECTION_CAP_FS,
    _SECTION_CAP_VS,
    _SECTION_MASK_FS,
    _SECTION_MASK_VS,
    _SOLID_FS,
    _SOLID_VS,
    _compile_shader,
    _link_program,
)

_log = get_logger("viewport")


class Viewport3D(
    ViewportCameraMixin,
    ViewportSnappingMixin,
    ViewportGpuMixin,
    ViewportSceneRenderMixin,
    ViewportRoomRenderMixin,
    ViewportSectionCollisionMixin,
    ViewportFastenerModeMixin,
    ViewportFastenerPlacementMixin,
    ViewportAutoFastenerMixin,
    ViewportHoleNavMixin,
    ViewportMeasureMixin,
    ViewportDragPasteMixin,
    ViewportStretchModeMixin,
    ViewportResizeHandlesMixin,
    ViewportPanelPlacementMixin,
    ViewportMachiningModeMixin,
    ViewportGuideToolMixin,
    ViewportMousePressMoveMixin,
    ViewportMouseReleasePickMixin,
    ViewportVisibilityMenuMixin,
    ViewportKeyboardEventsMixin,
    QOpenGLWidget,
):
    panel_clicked = pyqtSignal(object)
    coordinates_changed = pyqtSignal(float, float, float)
    fastener_message = pyqtSignal(str)
    scene_structure_changed = pyqtSignal()
    measurement_updated = pyqtSignal(str)
    hole_navigated = pyqtSignal(object, str, str, object)  # (block, kind, owner_uid, panel)
    hole_edit_requested = pyqtSignal(object, str, str, object)  # (block, kind, owner_uid, panel)
    joint_delete_requested = pyqtSignal(object, str)  # (block, joint_uid)
    room_object_selected = pyqtSignal(str, str)  # (kind, uid)
    room_product_edit_requested = pyqtSignal(str)  # product_uid
    panel_placement_committed = pyqtSignal(object, object)  # (PanelBox, PanelPlacementConfig)
    panel_placement_state_changed = pyqtSignal(bool, object)  # (active, PanelPlacementConfig | None)
    auto_fastener_state_changed = pyqtSignal(bool, object)  # (active, AutoFastenerSession | None)
    guide_mode_changed = pyqtSignal(bool)
    guides_changed = pyqtSignal()
    stretch_mode_changed = pyqtSignal(bool)
    panel_texture_direction_requested = pyqtSignal(object, str)  # (panel, new_direction)


    def __init__(self, title="Модель", *, context: AppContext | None = None):
        super().__init__()
        self.app_context: AppContext = context if context is not None else AppContext.current()
        # Core Profile 3.3+ (дополнительно к setDefaultFormat в main)
        fmt = QSurfaceFormat()
        fmt.setVersion(3, 3)
        fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        fmt.setDepthBufferSize(24)
        fmt.setStencilBufferSize(8)
        fmt.setSamples(4)
        self.setFormat(fmt)

        self.title = title
        self.doc_state = DocumentState(project_name=title)
        self.blocks: list[Block] = []
        self.bounding_frame: BoundingFrame | None = None
        self.order_number: str = ""
        # Режим рабочего пространства: "product" (изделие) | "room" (габаритная рамка помещения)
        self.workspace_mode: str = "product"
        self.room_workspace: RoomWorkspace | None = None
        self.selected_room_object: tuple[str, str] | None = None
        self.room_gap_overlay: WallGapReport | None = None

        # Параметры камеры (орбитальная модель: цель target + дистанция distance)
        self.rot_x = 25.0
        self.rot_y = -35.0
        self.camera_target: tuple[float, float, float] = (300.0, 350.0, 280.0)
        self.camera_distance: float = 1800.0
        self.zoom = -1800.0
        self._last_synced_zoom: float = -1800.0
        self.pan_x = -300.0
        self.pan_y = -350.0

        self.is_ortho = False
        self._ortho_blend: float = 0.0
        self._focus_pivot: tuple[float, float, float] | None = None
        self._orbit_active: bool = False
        self._orbit_pivot: tuple[float, float, float] | None = None
        self._orbit_delta_view: tuple[float, float, float] = (0.0, 0.0, 0.0)
        self.view_name = "iso"
        # ViewCube (правый верхний угол) + плавная анимация камеры и вращение перетаскиванием куба
        self._viewcube_drawable = None
        self._viewcube_hover: tuple[str, str] | None = None
        self._vc_press_pos: QPoint | None = None
        self._vc_press_hit: tuple[str, str] | None = None
        self._vc_dragging: bool = False
        self._vc_pivot: tuple[float, float, float] | None = None
        self._view_anim: dict | None = None
        self._view_anim_timer = QTimer(self)
        self._view_anim_timer.setInterval(16)
        self._view_anim_timer.timeout.connect(self._on_view_anim_tick)
        self._middle_press_pos: QPoint | None = None
        self._middle_did_drag = False
        self.wireframe_only = False
        # solid | wireframe | xray (прозрачный + серые скрытые рёбра)
        self.display_mode = "solid"
        self.textures_enabled: bool = True
        self._gl_texture_cache = None
        self.move_step = 50.0
        # Сетка только в 2D-видах (как в Базисе): вкл/выкл и шаг привязки
        self.grid_enabled = True
        self.grid_step = 50.0
        self._grid_cache_key = None
        self._grid_cache_pts = None

        # Пакет 2: Аппаратное 3D-сечение (GL_CLIP_DISTANCE0) и режим «Призраки окружения» (Isolate / Ghost Others)
        self.section_enabled: bool = False
        self.section_axis: str = "Z"
        self.section_ratio: float = 0.5
        self.section_flip: bool = False
        self.section_cap_enabled: bool = True
        self._has_stencil_buffer: bool = False
        self._stencil_checked_fbo: int = -1
        self.ghost_others_mode: bool = False
        self.ghost_alpha: float = 0.18
        self._clip_plane_active: bool = False

        # Пункт 3: Живая подсветка 3D-коллизий в реальном времени
        self.live_collision_mode: bool = True
        self._live_collision_cache_key: tuple | None = None
        self._live_collision_hits: list[tuple[Panel, Panel, tuple[float, float, float, float, float, float], float]] = []
        self._live_colliding_panels: set[Panel] = set()

        # Состояния мыши и рамки выделения
        self.last_mouse_pos = QPoint()
        self.press_pos = QPoint()
        self.is_dragging = False
        self.selecting_rect: QRect | None = None
        self.selection_crossing = False

        # Режим крепежа по стыку (по умолчанию — одиночный крепёж по центру стыка)
        self.fastener_mode = False
        self.fastener_pick_stage = 0  # 0: выкл, 1: выбор 1-й панели, 2: выбор 2-й панели
        self.fastener_pick_second = False  # совместимость: True когда fastener_pick_stage == 2
        self._fastener_hover_panel: Panel | None = None
        self.fastener_single_mode = True
        self.fastener_anchor = None
        self.fastener_joint = None
        self.fastener_preview = None
        self.fastener_diameter = 7.0
        self.fastener_depth = 42.0
        # Массив / одиночный крепёж вдоль стыка + пресет
        self.fastener_count = 1
        self.fastener_margin = 10.0
        self.fastener_pitch: float | None = None  # None = равномерно по count / одиночный
        self.fastener_preset_id = SINGLE_FASTENER_PRESET_ID
        self.fastener_preview_points: list | None = None
        self.fastener_scheme: JointScheme | None = None
        self.fastener_scheme_placements: list[SchemeFastenerPlacement] = []
        self.auto_fastener_mode: bool = False
        self.auto_fastener_session = None
        self._auto_fastener_hover_uid: str = ""
        self._last_fastener_params: dict | None = None
        self._hinge_facade_side: str = "auto"
        self._joint_drag_state: dict | None = None
        self.assoc_preview_point: tuple[float, float, float] | None = None
        # Навигация от отверстия в 3D к стыку / ассоциации
        self._hovered_hole: HoleHit | None = None
        self._active_hole_owner: tuple[object, str, str] | None = None
        self._right_press_pos: QPoint | None = None
        self._right_did_drag: bool = False
        # Магнитная привязка при перемещении (G), вставке и растягивании граней/углов
        self.face_snap_enabled = True
        self.drag_face_snap_desc = ""

        # Инструмент «Рулетка / Размерные линии и углы»
        self.measure_mode = False
        self.measure_pt1: np.ndarray | None = None
        self.measure_pt2: np.ndarray | None = None
        self.measure_current_pt: np.ndarray | None = None
        self.measure_target1: MeasureTarget | None = None
        self.measure_current_target: MeasureTarget | None = None
        self.measure_preview_dim: DimensionLine | None = None
        self.measure_preview_angle: DimensionAngle | None = None
        self.measure_snap_info: tuple[np.ndarray, str] | None = None
        self.measure_mouse_pos: tuple[int, int] | None = None
        self.measure_snap_screen_pos: tuple[int, int] | None = None
        self.measure_is_magnetic: bool = False
        self.measure_snap_category: str = "space"
        self.measure_snap_dist_px: float = 0.0
        self.ctrl_held: bool = False
        self.dimensions: list[DimensionLine] = []
        self.angles: list[DimensionAngle] = []

        # Интерактивное перемещение мышкой по базовой точке (G)
        self.drag_mode = False
        self.drag_stage = 0  # 0: выкл, 1: выбор базовой точки на детали, 2: перемещение превью
        # Ctrl+C / Ctrl+V
        self.clipboard: ClipboardPayload | None = None
        self.clipboard_await_anchor = False  # после Ctrl+C ждём клик точки привязки
        self.paste_mode = False  # после Ctrl+V: превью и клик размещения
        self.paste_target_point: np.ndarray | None = None
        self.drag_panel: Panel | None = None
        self.drag_panels: list[Panel] = []
        self.drag_blocks: list = []
        self.drag_orig_pos: tuple[float, float, float] | None = None
        self.drag_orig_positions: list[tuple[float, float, float]] = []
        self.drag_base_point: np.ndarray | None = None
        self.drag_base_desc: str = ""
        self.drag_target_point: np.ndarray | None = None
        self.drag_target_desc: str = ""
        self.drag_hover_point: np.ndarray | None = None
        self.drag_hover_desc: str = ""
        # Фиксация оси при Grab: None | "X" | "Y" | "Z"
        self.drag_axis_lock: str | None = None

        # Инструмент «Резиновая нить» (Stretch, S)
        self.stretch_mode: bool = False
        self.stretch_stage: int = 0
        self.stretch_rect: QRect | None = None
        self.stretch_plan = None
        self.stretch_base_point: np.ndarray | None = None
        self.stretch_target_point: np.ndarray | None = None
        self.stretch_hover_point: np.ndarray | None = None
        self.stretch_hover_desc: str = ""
        self.stretch_target_desc: str = ""
        self.stretch_axis_lock: str | None = None
        self.stretch_input_buffer: str = ""

        # Растягивание за углы и вытягивание торцов в 3D (Direct Face Push-Pull)
        self.resize_mode = False
        self.resize_panel: Panel | None = None
        self.resize_corner: tuple[int, int, int] | None = None  # (sx,sy,sz) 0=min 1=max
        self.resize_face: tuple[int, int] | None = None  # (axis_idx 0|1|2, side 0=min|1=max)
        self.resize_orig_box: tuple | None = None  # x,y,z,w,h,d
        self.resize_hover_corner: tuple[int, int, int] | None = None
        self.resize_hover_face: tuple[int, int] | None = None
        self.resize_face_snap_desc: str = ""
        self.resize_handle_px = 9.0

        # Интерактивная постановка панелей (по 2 точкам, в проём и режим «Штамп»)
        self.panel_place_mode: bool = False
        self.panel_place_stage: int = 0
        self.panel_place_config: PanelPlacementConfig | None = None
        self.panel_place_p1: np.ndarray | None = None
        self.panel_place_p1_desc: str = ""
        self.panel_place_cursor: np.ndarray | None = None
        self.panel_place_cursor_desc: str = ""
        self.panel_place_preview_box: PanelBox | None = None
        self.panel_place_niche_result: NichePlacementResult | None = None
        self.panel_place_input_text: str = ""
        self.panel_place_input_spec: PlacementInputSpec | None = None
        self.panel_place_dim_step: int = 0
        self.panel_place_locked_dim1: float | None = None

        # Интерактивный режим нанесения обработок панели (скругления, фаски, пазы, вырезы)
        self.machining_mode: bool = False
        self.machining_stage: int = 0
        self.machining_spec: dict | None = None
        self.machining_panel: Panel | None = None
        self.machining_face: str = ""
        self.machining_hover_panel: Panel | None = None
        self.machining_hover_face: str = ""
        self.machining_start_uv: tuple[float, float] | None = None
        self.machining_cursor_uv: tuple[float, float] | None = None
        self.machining_snap_desc: str = ""
        self.machining_preview_mod = None
        self.machining_preview_valid: bool = True
        self.machining_preview_reason: str = ""
        self.machining_swapped_ab: bool = False
        self.machining_align: str = "center"
        self.machining_stamp_anchor: str = "center"
        self.machining_input_buf: str = ""
        self.highlighted_modifier_panel: Panel | None = None
        self.highlighted_modifier_uid: str = ""

        # Вспомогательные направляющие и движок привязок (Guide Lines & Snap Engine)
        self.guide_manager: GuideManager = GuideManager()
        self.scene_snap_cache: SceneSnapCache = SceneSnapCache()
        self.snap_engine: SnapEngine = SnapEngine()
        self.guides_visible: bool = True
        self.guide_mode: bool = False
        self.guide_state: str = "IDLE"
        self.guide_base_origin: tuple[float, float] | None = None
        self.guide_base_dir: tuple[float, float] | None = None
        self.guide_base_source_id: str | None = None
        self.guide_base_desc: str = ""
        self.guide_p1_uv: tuple[float, float] | None = None
        self.guide_cursor_world: tuple[float, float, float] | None = None
        self.guide_cursor_uv: tuple[float, float] | None = None
        self.guide_input_buf: str = ""
        self.guide_input_spec = None
        self.guide_preview_lines: list[GuideLine] = []
        self.guide_preview_offset_mm: float = 0.0
        self.guide_snap_result: SnapResult | None = None
        self.guide_hover_edge: tuple[tuple[float, float], tuple[float, float], str, str] | None = None
        self.guide_shift_held: bool = False

        # Core Profile ресурсы
        self._prog_solid = 0
        self._prog_line = 0
        self._prog_section_mask = 0
        self._prog_section_cap = 0
        self._cap_vao = 0
        self._cap_vbo = 0
        self._grid_vao = 0
        self._grid_vbo = 0
        self._grid_count = 0
        self._line_vao = 0
        self._line_vbo = 0
        self._room_vao = 0
        self._room_vbo = 0
        self._room_ebo = 0
        # stable panel._gpu_id -> {vao, vbo, ebo, count, arrays_token}
        self._panel_gpu: dict[int, dict] = {}
        # Множество _gpu_id панелей текущей сцены для O(1) проверки в _panel_belongs_here
        self._scene_gpu_ids: set[int] = set()
        self._scene_gpu_ids_token: tuple | None = None
        # Батчинг линий кадра по цвету: (r, g, b) -> list[np.ndarray]
        self._line_batch_active: bool = False
        self._line_batches: dict[tuple[float, float, float], list[np.ndarray]] = {}
        # Отложенное удаление GL-объектов (только при текущем контексте в paintGL)
        self._gpu_delete_queue: list[dict] = []
        self._uniform_cache: dict[tuple[int, str], int] = {}
        self._gpu_reconcile_dirty: bool = True
        self._solid_pass_active: bool = False
        self._static_line_cache = StaticLineBatchCache()
        self._gl_ready = False
        self._gl_init_error: str | None = None
        self._gl_error_notified: bool = False
        self._mvp = math3d.identity()
        self._view = math3d.identity()
        self._proj = math3d.identity()
        self._vp_size = (0, 0, 1, 1)  # x, y, w, h
        self._light_dir = np.array([0.4, 0.9, 0.6], dtype=np.float32)
        # Core Profile: часто только width=1.0; кэш диапазона из драйвера
        self._line_width_range = (1.0, 1.0)

        self.undo_stack = UndoStack(limit=50)

        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)

        # Гарантируем привязку SceneController и GeometryService через AppContext (Этап 6)
        self.app_context.scene.bind_to_panel_class()

        # Async B-Rep: когда worker закончил — обновить VBO и перерисовать
        svc = self.app_context.geometry
        svc.panel_geometry_updated.connect(self._on_panel_geometry_updated)
        self.scene_structure_changed.connect(self._rebuild_scene_gpu_ids)

        self._init_default_scene()
        self._rebuild_scene_gpu_ids()

    def toggle_textures_mode(self, enabled: bool | None = None) -> bool:
        """Включает или выключает отображение текстур материалов на панелях в 3D."""
        self.textures_enabled = (not self.textures_enabled) if enabled is None else bool(enabled)
        self.update()
        return self.textures_enabled

    def invalidate_texture_cache(self, *, clear_loaded: bool = False) -> None:
        """Сбрасывает кэш текстур (после импорта, правки материала или смены рабочей папки)."""
        cache = getattr(self, "_gl_texture_cache", None)
        if cache is None:
            return
        if clear_loaded and getattr(self, "_gl_ready", False):
            try:
                self.makeCurrent()
                cache.clear_gl()
                self.doneCurrent()
            except Exception as exc:  # noqa: BLE001 — граница GL-контекста при сбросе текстур
                _log.debug("Не удалось очистить GL-текстуры при смене рабочей папки: %s", exc)
        else:
            cache.invalidate_missing()
        self.update()

    def _init_default_scene(self):
        b1 = ParametricCabinet(
            name="Блок1 (Тумба 600)", x=0, y=100, z=0,
            width=600, height=720, depth=560,
            shelves_count=1, has_facade=False, is_upper=False,
            pos_num="1", code="01.00"
        )
        root_block = Block("Изделие", "", "", is_assembly=False, is_root=True)
        self.blocks.extend([b1, root_block])
        bind_scene_blocks(self.blocks)
        cx, cy, cz, _r = self._scene_center_and_radius()
        self._set_camera_state(
            rot_x=self.rot_x,
            rot_y=self.rot_y,
            target=(cx, cy, cz),
            distance=self.camera_distance,
        )


class CentralWorkspace(QTabWidget):
    new_model_requested = pyqtSignal()
    last_tab_closed = pyqtSignal()
    open_folder_requested = pyqtSignal(str)

    def __init__(self, *, create_initial_tab: bool = True, context: AppContext | None = None):
        super().__init__()
        self.app_context: AppContext = context if context is not None else AppContext.current()
        self.before_close_tab: Callable[[Viewport3D], bool] | None = None
        self.after_close_tab: Callable[[Viewport3D], None] | None = None
        self.setTabsClosable(True)
        self.setMovable(True)
        self.setDocumentMode(True)
        tab_bar = self.tabBar()
        tab_bar.setExpanding(False)
        tab_bar.setElideMode(Qt.TextElideMode.ElideRight)
        tab_bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        tab_bar.customContextMenuRequested.connect(self._on_tab_context_menu)

        self._new_tab_btn = QToolButton(self)
        self._new_tab_btn.setAutoRaise(True)
        self._new_tab_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._new_tab_btn.setToolTip("Создать модель… (Ctrl+N)")
        self._new_tab_btn.setFixedSize(22, 22)
        self._new_tab_btn.setIconSize(QSize(14, 14))
        self._new_tab_btn.clicked.connect(self.new_model_requested.emit)
        self.refresh_theme()
        tab_bar.tabMoved.connect(lambda _from, _to: self._schedule_new_tab_button_position())
        self.tabCloseRequested.connect(self.close_tab)
        if create_initial_tab:
            self.add_new_model("Новый проект.ncs")
        self._schedule_new_tab_button_position()

    def _schedule_new_tab_button_position(self) -> None:
        QTimer.singleShot(0, self._position_new_tab_button)

    def _position_new_tab_button(self) -> None:
        """Размещает кнопку «+» сразу справа от последней вкладки (как в браузере)."""
        tab_bar = self.tabBar()
        btn = getattr(self, "_new_tab_btn", None)
        if tab_bar is None or btn is None:
            return
        btn_w = btn.width()
        btn_h = btn.height()
        if self.count() > 0:
            last_rect = tab_bar.tabRect(self.count() - 1)
            x = tab_bar.x() + last_rect.right() + 4
            bar_h = max(tab_bar.height(), last_rect.height())
            y = tab_bar.y() + max(0, (bar_h - btn_h) // 2)
        else:
            x = tab_bar.x() + 4
            y = tab_bar.y() + 2
        max_x = max(4, self.width() - btn_w - 4)
        btn.move(min(x, max_x), y)
        btn.raise_()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._position_new_tab_button()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._position_new_tab_button()

    def tabInserted(self, index: int) -> None:  # noqa: N802
        super().tabInserted(index)
        self._schedule_new_tab_button_position()

    def tabRemoved(self, index: int) -> None:  # noqa: N802
        super().tabRemoved(index)
        self._schedule_new_tab_button_position()

    def setTabText(self, index: int, text: str) -> None:  # noqa: N802
        super().setTabText(index, text)
        self._schedule_new_tab_button_position()

    def refresh_theme(self) -> None:
        """Обновляет оформление кнопки «+» в стиле кнопки закрытия вкладки."""
        ico = render_svg_icon("plus.svg", size=14)
        if ico is not None:
            self._new_tab_btn.setIcon(ico)
            self._new_tab_btn.setText("")
        else:
            self._new_tab_btn.setText("+")
        self._new_tab_btn.setStyleSheet(
            f"QToolButton {{ color: {current_theme().text_dim}; background: transparent; "
            f"border: none; border-radius: 3px; padding: 1px; }}"
            "QToolButton:hover { background: rgba(128, 128, 128, 0.35); }"
        )

    def add_new_model(self, name: str, *, set_current: bool = True) -> Viewport3D:
        viewport = Viewport3D(name, context=self.app_context)
        self.addTab(viewport, name)
        if set_current:
            self.setCurrentWidget(viewport)
        return viewport

    def current_viewport(self) -> Viewport3D | None:
        w = self.currentWidget()
        return w if isinstance(w, Viewport3D) else None

    def iter_viewports(self) -> list[Viewport3D]:
        """Возвращает список всех открытых 3D-вьюпортов в порядке вкладок."""
        result: list[Viewport3D] = []
        for idx in range(self.count()):
            w = self.widget(idx)
            if isinstance(w, Viewport3D):
                result.append(w)
        return result

    def find_viewport_by_path(self, path: str | Path) -> Viewport3D | None:
        """Ищет уже открытую вкладку по пути файла проекта."""
        if not path:
            return None
        target = os.path.normcase(os.path.abspath(str(path)))
        for vp in self.iter_viewports():
            vp_path = vp.doc_state.project_path
            if vp_path and os.path.normcase(os.path.abspath(vp_path)) == target:
                return vp
        return None

    def next_tab(self) -> None:
        """Переключается на следующую вкладку (по кругу)."""
        if self.count() > 1:
            self.setCurrentIndex((self.currentIndex() + 1) % self.count())

    def prev_tab(self) -> None:
        """Переключается на предыдущую вкладку (по кругу)."""
        if self.count() > 1:
            self.setCurrentIndex((self.currentIndex() - 1) % self.count())

    def close_tab(self, index: int) -> bool:
        """Закрывает вкладку по индексу; возвращает True, если вкладка закрыта."""
        if index < 0 or index >= self.count():
            return False
        w = self.widget(index)
        if isinstance(w, Viewport3D) and self.before_close_tab is not None:
            if not self.before_close_tab(w):
                return False
        if isinstance(w, Viewport3D):
            try:
                w.close()  # closeEvent → free GPU + disconnect
            except Exception:
                _log.exception("Ошибка при закрытии вкладки 3D-вьюпорта")
        self.removeTab(index)
        if isinstance(w, Viewport3D) and self.after_close_tab is not None:
            self.after_close_tab(w)
        if w is not None:
            w.deleteLater()
        if self.count() == 0:
            self.last_tab_closed.emit()
        return True

    def close_other_tabs(self, keep_index: int) -> None:
        """Закрывает все вкладки, кроме указанной."""
        keep_widget = self.widget(keep_index)
        for idx in range(self.count() - 1, -1, -1):
            if self.widget(idx) is not keep_widget:
                if not self.close_tab(idx):
                    return

    def close_all_tabs(self) -> bool:
        """Закрывает все вкладки. Возвращает False, если пользователь отменил закрытие."""
        for idx in range(self.count() - 1, -1, -1):
            if not self.close_tab(idx):
                return False
        return True

    def _on_tab_context_menu(self, pos: QPoint) -> None:
        tab_bar = self.tabBar()
        idx = tab_bar.tabAt(pos)
        if idx < 0:
            return
        w = self.widget(idx)
        menu = QMenu(self)
        act_close = QAction("Закрыть вкладку", menu)
        act_close.triggered.connect(lambda: self.close_tab(idx))
        menu.addAction(act_close)

        act_close_others = QAction("Закрыть другие вкладки", menu)
        act_close_others.setEnabled(self.count() > 1)
        act_close_others.triggered.connect(lambda: self.close_other_tabs(idx))
        menu.addAction(act_close_others)

        act_close_all = QAction("Закрыть все вкладки", menu)
        act_close_all.triggered.connect(self.close_all_tabs)
        menu.addAction(act_close_all)

        if isinstance(w, Viewport3D) and w.doc_state.project_path:
            menu.addSeparator()
            proj_path = w.doc_state.project_path
            act_open_dir = QAction("Открыть папку файла", menu)
            act_open_dir.triggered.connect(lambda: self.open_folder_requested.emit(proj_path))
            menu.addAction(act_open_dir)

        menu.exec(tab_bar.mapToGlobal(pos))


__all__ = [
    "CentralWorkspace",
    "Viewport3D",
    "_GL_ARRAYS_SEQ",
    "_GPU_ID_SEQ",
    "_LINE_FS",
    "_LINE_VS",
    "_SECTION_CAP_FS",
    "_SECTION_CAP_VS",
    "_SECTION_MASK_FS",
    "_SECTION_MASK_VS",
    "_SOLID_FS",
    "_SOLID_VS",
    "_compile_shader",
    "_link_program",
]
