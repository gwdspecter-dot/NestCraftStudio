# -*- coding: utf-8 -*-
"""Проверки технологичности отверстий: выход за границы детали и превышение глубины сверления."""

from __future__ import annotations

import logging
from typing import Any

from cad.cad_kernel import parse_hole_axis
from domain.issue_utils import _panel_thickness_axis_name
from domain.ports import get_catalog
from models.issue import Issue

_log = logging.getLogger("nestcraft.issues")

# Допуск на погрешность вычислений координат отверстия относительно граней, мм
_HOLE_BOUNDS_TOL_MM = 0.5
# Допуск для отличия сквозного отверстия от глухого, мм
_THROUGH_HOLE_TOL_MM = 0.5


def _iter_panels(blocks):
    for b in blocks or []:
        for p in getattr(b, "panels", []) or []:
            yield p


def _active_catalog() -> Any:
    try:
        return get_catalog(auto_init=False)
    except Exception:  # noqa: BLE001 — граница провайдера каталога
        _log.exception("Failed to acquire active CatalogService in hole depth check")
        return None


def check_hole_bounds_and_depth_in_blocks(blocks) -> list[Issue]:
    """Проверяет выход отверстий за пределы панели, превышение толщины и лимитов каталога.

    Коды замечаний:
    - `hole_out_of_bounds` (error): центр или тело отверстия выходит за пределы детали;
    - `hole_depth_exceeds_panel` (error): глубина сверления превышает габарит панели по оси;
    - `hole_depth_exceeds_material_limit` (warning): глубина глухого отверстия в пласть или
      сверления в торец превышает `max_drill_depth_face` / `max_drill_depth_edge` материала.
    """
    out: list[Issue] = []
    catalog = _active_catalog()

    for p in _iter_panels(blocks):
        holes = getattr(p, "holes", None) or []
        if not holes:
            continue
        pname = str(getattr(p, "name", "") or "Панель")
        puid = str(getattr(p, "uid", "") or "")
        dims = {
            "X": float(getattr(p, "width", 0.0)),
            "Y": float(getattr(p, "height", 0.0)),
            "Z": float(getattr(p, "depth", 0.0)),
        }
        ta_axis = _panel_thickness_axis_name(p)

        mat_face_limit = 0.0
        mat_edge_limit = 0.0
        mat_id = str(getattr(p, "material_id", "") or "")
        if catalog is not None and mat_id and hasattr(catalog, "get_material"):
            try:
                mat = catalog.get_material(mat_id)
            except Exception:  # noqa: BLE001 — граница каталога SQLite
                _log.debug("Failed to read material %s for drill depth limits", mat_id, exc_info=True)
                mat = None
            if mat is not None:
                mat_face_limit = float(getattr(mat, "max_drill_depth_face", 0.0) or 0.0)
                mat_edge_limit = float(getattr(mat, "max_drill_depth_edge", 0.0) or 0.0)

        for idx, h in enumerate(holes, start=1):
            if len(h) < 6:
                continue
            hx, hy, hz, _radius, raw_depth, raw_axis = h[:6]
            axis, axis_sign = parse_hole_axis(raw_axis)
            depth = float(raw_depth)
            coords = {"X": float(hx), "Y": float(hy), "Z": float(hz)}
            span_axis = dims[axis]

            c_axis = coords[axis]
            if axis_sign < 0:
                h_start, h_end = c_axis - depth, c_axis
            else:
                h_start, h_end = c_axis, c_axis + depth

            # 1. Выход центра отверстия по поперечным осям за пределы панели
            perp_axes = [a for a in ("X", "Y", "Z") if a != axis]
            perp_oob = any(
                coords[a] < -_HOLE_BOUNDS_TOL_MM or coords[a] > dims[a] + _HOLE_BOUNDS_TOL_MM
                for a in perp_axes
            )
            if perp_oob:
                out.append(
                    Issue(
                        severity="error",
                        panel_uid=puid,
                        code="hole_out_of_bounds",
                        message=(
                            f"Деталь «{pname}»: отверстие #{idx} выходит за пределы детали"
                        ),
                    )
                )
                continue

            # 2. Глубина сверления больше габарита детали по оси сверления
            if depth > span_axis + _HOLE_BOUNDS_TOL_MM:
                out.append(
                    Issue(
                        severity="error",
                        panel_uid=puid,
                        code="hole_depth_exceeds_panel",
                        message=(
                            f"Деталь «{pname}»: глубина отверстия #{idx} ({depth:g} мм) "
                            f"превышает габарит детали по оси {axis} ({span_axis:g} мм)"
                        ),
                    )
                )
                continue

            # 3. Полный или частичный выход цилиндра сверления за пределы плиты по оси сверления
            axis_oob = h_start < -_HOLE_BOUNDS_TOL_MM or h_end > span_axis + _HOLE_BOUNDS_TOL_MM
            if axis_oob:
                out.append(
                    Issue(
                        severity="error",
                        panel_uid=puid,
                        code="hole_out_of_bounds",
                        message=(
                            f"Деталь «{pname}»: отверстие #{idx} выходит за пределы детали "
                            f"по оси {axis} ([{h_start:g}…{h_end:g}] при габарите {span_axis:g} мм)"
                        ),
                    )
                )
                continue

            # 3. Лимиты материала из каталога (пласть / торец)
            is_face = axis == ta_axis
            is_through = is_face and depth >= (span_axis - _THROUGH_HOLE_TOL_MM)
            if is_face and not is_through and mat_face_limit > 0.0 and depth > mat_face_limit + 1e-3:
                out.append(
                    Issue(
                        severity="warning",
                        panel_uid=puid,
                        code="hole_depth_exceeds_material_limit",
                        message=(
                            f"Деталь «{pname}»: глухое отверстие #{idx} в пласть ({depth:g} мм) "
                            f"превышает лимит материала ({mat_face_limit:g} мм)"
                        ),
                    )
                )
            elif not is_face and mat_edge_limit > 0.0 and depth > mat_edge_limit + 1e-3:
                out.append(
                    Issue(
                        severity="warning",
                        panel_uid=puid,
                        code="hole_depth_exceeds_material_limit",
                        message=(
                            f"Деталь «{pname}»: отверстие #{idx} в торец ({depth:g} мм) "
                            f"превышает лимит материала ({mat_edge_limit:g} мм)"
                        ),
                    )
                )

    return out
