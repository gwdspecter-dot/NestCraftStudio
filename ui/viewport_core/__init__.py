"""Подмодули 3D-вьюпорта NestCraft Studio (декомпозиция Viewport3D)."""

from __future__ import annotations

from ui.viewport_core.camera import ViewportCameraMixin
from ui.viewport_core.snapping import ViewportSnappingMixin
from ui.viewport_core.gl_resources import ViewportGpuMixin
from ui.viewport_core.scene_render import ViewportSceneRenderMixin
from ui.viewport_core.room_render import ViewportRoomRenderMixin
from ui.viewport_core.section_collision import ViewportSectionCollisionMixin
from ui.viewport_core.fastener_mode import ViewportFastenerModeMixin
from ui.viewport_core.fastener_placement import ViewportFastenerPlacementMixin
from ui.viewport_core.auto_fastener_mode import ViewportAutoFastenerMixin
from ui.viewport_core.hole_nav import ViewportHoleNavMixin
from ui.viewport_core.measure_tool import ViewportMeasureMixin
from ui.viewport_core.drag_paste import ViewportDragPasteMixin
from ui.viewport_core.stretch_mode import ViewportStretchModeMixin
from ui.viewport_core.resize_handles import ViewportResizeHandlesMixin
from ui.viewport_core.panel_placement import ViewportPanelPlacementMixin
from ui.viewport_core.machining_mode import ViewportMachiningModeMixin
from ui.viewport_core.guide_tool import ViewportGuideToolMixin
from ui.viewport_core.mouse_press_move import ViewportMousePressMoveMixin
from ui.viewport_core.mouse_release_pick import ViewportMouseReleasePickMixin
from ui.viewport_core.visibility_menu import ViewportVisibilityMenuMixin
from ui.viewport_core.keyboard_events import ViewportKeyboardEventsMixin
from ui.viewport_core.shaders import (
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

__all__ = [
    "ViewportCameraMixin",
    "ViewportSnappingMixin",
    "ViewportGpuMixin",
    "ViewportSceneRenderMixin",
    "ViewportRoomRenderMixin",
    "ViewportSectionCollisionMixin",
    "ViewportFastenerModeMixin",
    "ViewportFastenerPlacementMixin",
    "ViewportAutoFastenerMixin",
    "ViewportHoleNavMixin",
    "ViewportMeasureMixin",
    "ViewportDragPasteMixin",
    "ViewportStretchModeMixin",
    "ViewportResizeHandlesMixin",
    "ViewportPanelPlacementMixin",
    "ViewportMachiningModeMixin",
    "ViewportGuideToolMixin",
    "ViewportMousePressMoveMixin",
    "ViewportMouseReleasePickMixin",
    "ViewportVisibilityMenuMixin",
    "ViewportKeyboardEventsMixin",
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
