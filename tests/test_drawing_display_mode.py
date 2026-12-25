"""Тесты режима отображения «Чертёж (Ч/Б контур)» (display_mode='drawing')."""

from __future__ import annotations

import math

from cad.room_mesh import compute_room_wall_alpha, room_display_style
from ui.gl_render_params import (
    compute_panel_edge_color,
    compute_panel_fill_color,
    is_drawing_display_mode,
)
from ui.main_window_core.room_view_controls import MainWindowRoomViewControlsMixin
from ui.viewport_core.mouse_release_pick import ViewportMouseReleasePickMixin
from ui.viewport_core.shaders import _SOLID_FS


def test_drawing_display_mode_colors_and_flags() -> None:
    """В режиме «Чертёж» обычная панель чисто белая, рёбра контрастные чёрные."""
    assert is_drawing_display_mode("drawing") is True
    assert is_drawing_display_mode("DRAWING") is True
    assert is_drawing_display_mode("drawing", wireframe_only=True) is False
    assert is_drawing_display_mode("solid") is False
    assert is_drawing_display_mode("xray") is False

    # Обычная панель в режиме «Чертёж» — чисто белая, независимо от цвета материала и geometry_pending
    assert compute_panel_fill_color((0.4, 0.3, 0.2), display_mode="drawing") == (1.0, 1.0, 1.0)
    assert compute_panel_fill_color(
        (0.4, 0.3, 0.2), display_mode="drawing", geometry_pending=True
    ) == (1.0, 1.0, 1.0)

    # Выделение, наведение и коллизия остаются различимыми
    sel_col = compute_panel_fill_color((0.4, 0.3, 0.2), display_mode="drawing", is_selected=True)
    hov_col = compute_panel_fill_color((0.4, 0.3, 0.2), display_mode="drawing", is_hovered=True)
    col_col = compute_panel_fill_color((0.4, 0.3, 0.2), display_mode="drawing", is_colliding=True)
    assert sel_col != (1.0, 1.0, 1.0)
    assert hov_col != (1.0, 1.0, 1.0)
    assert col_col != (1.0, 1.0, 1.0)

    # В обычном режиме solid сохраняется цвет материала
    assert compute_panel_fill_color((0.4, 0.3, 0.2), display_mode="solid") == (0.4, 0.3, 0.2)

    # Рёбра в режиме «Чертёж» темнее, чем в solid
    draw_edge = compute_panel_edge_color(display_mode="drawing")
    solid_edge = compute_panel_edge_color(display_mode="solid")
    assert draw_edge == (0.05, 0.05, 0.05)
    assert draw_edge[0] < solid_edge[0]
    assert compute_panel_edge_color(display_mode="drawing", is_ghost=True) == (0.72, 0.75, 0.80)


def test_room_display_style_and_wall_alpha_for_drawing() -> None:
    """Стены помещения в режиме «Чертёж» имеют стиль 'drawing' и непрозрачную заливку по умолчанию."""
    assert room_display_style("drawing") == "drawing"
    assert room_display_style("drawing", wireframe_only=True) == "wireframe"
    assert compute_room_wall_alpha("drawing", walls_translucent=False) == 1.0
    assert math.isclose(
        compute_room_wall_alpha("drawing", walls_translucent=True, custom_alpha=0.4),
        0.4,
    )


def test_solid_fragment_shader_supports_flat_shading_uniform() -> None:
    """Фрагментный шейдер _SOLID_FS поддерживает uFlatShading для матовой заливки без теней."""
    assert "uniform int uFlatShading;" in _SOLID_FS
    assert "if (uFlatShading == 1)" in _SOLID_FS


def test_drawing_mode_uses_opaque_picking_not_transparent() -> None:
    """Режим «Чертёж» непрозрачный — выбор деталей идёт обычным raycast, а не сквозным X-Ray."""

    class _PickDummy(ViewportMouseReleasePickMixin):
        def __init__(self, mode: str) -> None:
            self.display_mode = mode
            self.wireframe_only = False

    assert _PickDummy("drawing")._is_transparent_pick_mode() is False
    assert _PickDummy("xray")._is_transparent_pick_mode() is True
    assert _PickDummy("wireframe")._is_transparent_pick_mode() is True


def test_toggle_drawing_wireframe_xray_mutually_exclusive() -> None:
    """Переключатели Каркас / X-Ray / Чертёж взаимно исключают друг друга и возвращают в solid."""

    class _FakeAction:
        def __init__(self) -> None:
            self.checked = False
            self.blocked = False

        def blockSignals(self, flag: bool) -> None:
            self.blocked = flag

        def setChecked(self, val: bool) -> None:
            self.checked = bool(val)

    class _FakeVP:
        def __init__(self) -> None:
            self.display_mode = "solid"
            self.wireframe_only = False
            self.updates = 0

        def update(self) -> None:
            self.updates += 1

    class _FakeWorkspace:
        def __init__(self, vp: _FakeVP) -> None:
            self._vp = vp

        def current_viewport(self) -> _FakeVP:
            return self._vp

    class _FakeMW(MainWindowRoomViewControlsMixin):
        def __init__(self) -> None:
            self.vp = _FakeVP()
            self.workspace = _FakeWorkspace(self.vp)
            self.act_wireframe = _FakeAction()
            self.act_xray = _FakeAction()
            self.act_drawing = _FakeAction()

    mw = _FakeMW()

    # Включаем Чертёж
    mw.act_drawing.setChecked(True)
    mw._toggle_drawing(True)
    assert mw.vp.display_mode == "drawing"
    assert mw.vp.wireframe_only is False
    assert mw.act_wireframe.checked is False
    assert mw.act_xray.checked is False

    # Переключаемся на X-Ray — Чертёж снимается
    mw.act_xray.setChecked(True)
    mw._toggle_xray(True)
    assert mw.vp.display_mode == "xray"
    assert mw.act_drawing.checked is False
    assert mw.act_wireframe.checked is False

    # Переключаемся обратно на Чертёж, затем на Каркас
    mw.act_drawing.setChecked(True)
    mw._toggle_drawing(True)
    assert mw.vp.display_mode == "drawing"
    assert mw.act_xray.checked is False

    mw.act_wireframe.setChecked(True)
    mw._toggle_wireframe(True)
    assert mw.vp.display_mode == "wireframe"
    assert mw.vp.wireframe_only is True
    assert mw.act_drawing.checked is False

    # Отключаем Чертёж → возврат в solid
    mw._toggle_drawing(False)
    assert mw.vp.display_mode == "solid"
    assert mw.vp.wireframe_only is False
