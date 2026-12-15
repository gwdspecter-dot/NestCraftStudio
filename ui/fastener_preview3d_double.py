"""3D-геометрия предпросмотра двухсторонней стяжки для Конструктора фурнитуры."""

from __future__ import annotations

from typing import Callable

from PyQt6.QtGui import QColor

from domain.fastener_constructor import DoubleMinifixParams
from domain.joint_double_minifix import resolve_double_minifix_dimensions


def is_double_minifix_partition_default(params: DoubleMinifixParams) -> bool:
    """Возвращает True, если пресет рассчитан на установку сквозь перегородку."""
    if float(params.h) > 2.0 * float(params.h2) + 1.0:
        return True
    if float(params.a) > 2.0 * float(params.x) + 1.0:
        return True
    return False


def build_double_minifix_preview_geometry(
    pr: DoubleMinifixParams,
    *,
    panel_thickness: float,
    preview_mode: str,
    add_box: Callable[..., None],
    add_cylinder: Callable[..., None],
    add_cylinder_y: Callable[..., None],
    add_cylinder_z: Callable[..., None],
    panel_color: QColor,
    panel_edge: QColor,
    screw_color: QColor,
    screw_edge: QColor,
    hole_fill: QColor,
    hole_edge: QColor,
) -> tuple[str, str]:
    """Строит 3D-примитивы двухсторонней стяжки в режиме торец-торец или сквозь перегородку.

    Возвращает две информационные строки (``label_line1``, ``label_line2``) для оверлея.
    """
    t = max(4.0, float(panel_thickness))
    mode = "partition" if str(preview_mode).strip() == "partition" else "butt"
    t_part = t if mode == "partition" else 0.0

    d_rod = max(float(pr.d), 0.0)
    d1_cam = max(float(pr.d1), 0.0)
    h1_cam = max(float(pr.h1), 0.0)
    y_off = float(pr.y)

    edge_depth, cam_offset = resolve_double_minifix_dimensions(
        pr.double_minifix_params_dict(),
        partition_thickness=t_part,
    )
    has_rod = d_rod > 0.05 and (edge_depth > 0.05 or t_part > 0.05)
    has_cam = d1_cam > 0.05 and h1_cam > 0.05 and cam_offset > 0.05
    h1_vis = min(h1_cam, t) if has_cam else 0.0

    wing_len = max(
        (edge_depth + 14.0) if has_rod else 0.0,
        (cam_offset + d1_cam * 0.5 + 12.0) if has_cam else 0.0,
        44.0,
    )
    panel_span = max(40.0, d1_cam * 2.4, d_rod * 3.5)

    if mode == "partition":
        # Сквозь перегородку: вертикальная стойка в центре [-t/2, +t/2] + две горизонтальные полки
        stand_h = max(72.0, t * 4.2)
        half_p = t * 0.5
        y_axis = -t * 0.5 + y_off

        add_box(-half_p, -stand_h * 0.5, -panel_span * 0.5, t, stand_h, panel_span, panel_color, panel_edge)
        add_box(-half_p - wing_len, -t * 0.5, -panel_span * 0.5, wing_len, t, panel_span, panel_color, panel_edge)
        add_box(half_p, -t * 0.5, -panel_span * 0.5, wing_len, t, panel_span, panel_color, panel_edge)

        if has_rod:
            # Сквозное отверстие в перегородке и два глухих канала в торцах полок
            add_cylinder(-half_p, y_axis, 0.0, t, d_rod * 0.5, hole_fill, hole_edge)
            if edge_depth > 0.05:
                add_cylinder(-half_p - edge_depth, y_axis, 0.0, edge_depth, d_rod * 0.5, hole_fill, hole_edge)
                add_cylinder(half_p, y_axis, 0.0, edge_depth, d_rod * 0.5, hole_fill, hole_edge)

            rod_arm = min(edge_depth, cam_offset) if (has_cam and cam_offset > 0.1) else edge_depth
            add_cylinder(-half_p, y_axis, 0.0, t, d_rod * 0.46, screw_color, screw_edge)
            if rod_arm > 0.05:
                add_cylinder(-half_p - rod_arm, y_axis, 0.0, rod_arm, d_rod * 0.46, screw_color, screw_edge)
                add_cylinder(half_p, y_axis, 0.0, rod_arm, d_rod * 0.46, screw_color, screw_edge)

        if has_cam:
            for cam_x in (-half_p - cam_offset, half_p + cam_offset):
                add_cylinder_y(cam_x, -t * 0.5, 0.0, h1_vis, d1_cam * 0.5, hole_fill, hole_edge)
                add_cylinder_y(cam_x, -t * 0.5, 0.0, h1_vis, d1_cam * 0.48, screw_color, screw_edge)

        mode_txt = "Сквозь перегородку"
    else:
        # Торец-торец: две вертикальные панели по X с линией стыка x=0, чашки смотрят на зрителя (+Z)
        z_axis = t * 0.5 - y_off
        add_box(-wing_len, -panel_span * 0.5, -t * 0.5, wing_len, panel_span, t, panel_color, panel_edge)
        add_box(0.0, -panel_span * 0.5, -t * 0.5, wing_len, panel_span, t, panel_color, panel_edge)

        if has_rod and edge_depth > 0.05:
            add_cylinder(-edge_depth, 0.0, z_axis, edge_depth, d_rod * 0.5, hole_fill, hole_edge)
            add_cylinder(0.0, 0.0, z_axis, edge_depth, d_rod * 0.5, hole_fill, hole_edge)

            rod_arm = min(edge_depth, cam_offset) if (has_cam and cam_offset > 0.1) else edge_depth
            if rod_arm > 0.05:
                add_cylinder(-rod_arm, 0.0, z_axis, rod_arm, d_rod * 0.46, screw_color, screw_edge)
                add_cylinder(0.0, 0.0, z_axis, rod_arm, d_rod * 0.46, screw_color, screw_edge)

        if has_cam:
            z_start = t * 0.5 - h1_vis
            for cam_x in (-cam_offset, cam_offset):
                add_cylinder_z(cam_x, 0.0, z_start, h1_vis, d1_cam * 0.5, hole_fill, hole_edge)
                add_cylinder_z(cam_x, 0.0, z_start, h1_vis, d1_cam * 0.48, screw_color, screw_edge)

        mode_txt = "Торец-торец"

    label_line1 = (
        f"D={pr.d:g} · H={pr.h:g} · H2={pr.h2:g} · "
        f"D1={pr.d1:g}×H1={pr.h1:g} · X={pr.x:g} · Y={pr.y:g} · A={pr.a:g}"
    )
    parts_info: list[str] = [mode_txt, f"Плита t={t:g} мм"]
    if has_rod and edge_depth > 0.05:
        parts_info.append(f"в торец {edge_depth:g} мм")
    if has_cam:
        parts_info.append(f"чашка на {cam_offset:g} мм")
    label_line2 = " · ".join(parts_info)
    return label_line1, label_line2
