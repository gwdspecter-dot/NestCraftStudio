"""Тесты читаемости скрытых рёбер и сетки в режиме X-Ray."""

from __future__ import annotations

from ui.gl_render_params import (
    compute_grid_colors,
    compute_xray_edge_color,
)


def _luma(rgb: tuple[float, float, float]) -> float:
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]


def test_xray_hidden_edges_have_clear_contrast_against_grid_and_visible_edges() -> None:
    """В X-Ray сплошные скрытые рёбра заметно темнее сетки и мягче видимых рёбер."""
    minor_xray, major_xray = compute_grid_colors("xray")
    minor_solid, major_solid = compute_grid_colors("solid")

    # В X-Ray сетка приглушается относительно обычного режима
    assert _luma(major_xray) > _luma(major_solid)
    assert _luma(minor_xray) > _luma(minor_solid)

    vis = compute_xray_edge_color(hidden=False)
    hid = compute_xray_edge_color(hidden=True)

    # Строгая иерархия яркости: видимые < скрытые < major сетки < minor сетки
    assert _luma(vis) < _luma(hid) < _luma(major_xray) < _luma(minor_xray)
    # Достаточный разрыв и к видимым рёбрам (чтобы в 3D не сливаться в каркас), и к сетке
    assert _luma(hid) - _luma(vis) >= 0.45
    assert _luma(major_xray) - _luma(hid) >= 0.28

    # Выделенные и наведённые скрытые рёбра отличаются от обычных
    hid_sel = compute_xray_edge_color(hidden=True, is_selected=True)
    hid_hov = compute_xray_edge_color(hidden=True, is_hovered=True)
    assert hid_sel != hid
    assert hid_hov != hid
    assert hid_sel[0] > hid_sel[2]
    assert hid_hov[2] > hid_hov[0]
