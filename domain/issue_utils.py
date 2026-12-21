"""Базовые проверки толщины детали под крепёж и запись замечаний на панель."""

from __future__ import annotations

import logging

from models.issue import Issue

_log = logging.getLogger("nestcraft.issues")


def _panel_thickness_mm(panel) -> float:
    if hasattr(panel, "get_thickness") and callable(panel.get_thickness):
        return float(panel.get_thickness())
    if getattr(panel, "thickness_axis", None) is not None:
        dims = (float(panel.width), float(panel.height), float(panel.depth))
        ta = panel.thickness_axis
        if isinstance(ta, str) and ta.upper() in ("X", "Y", "Z"):
            return dims[("X", "Y", "Z").index(ta.upper())]
        return dims[int(ta) % 3]
    return float(min(panel.width, panel.height, panel.depth))


def _panel_thickness_axis_name(panel) -> str:
    dims = {"X": float(panel.width), "Y": float(panel.height), "Z": float(panel.depth)}
    ta = getattr(panel, "thickness_axis", None)
    if ta is not None:
        if isinstance(ta, str) and ta.upper() in ("X", "Y", "Z"):
            return ta.upper()
        try:
            return ("X", "Y", "Z")[int(ta) % 3]
        except (TypeError, ValueError):
            _log.debug("Invalid thickness_axis=%r on panel, falling back to min dim", ta)
    return min(dims, key=lambda k: dims[k])


def check_fastener_thickness_issue(panel, fastener) -> Issue | None:
    """Проверяет совместимость толщины панели с min/max_panel_thickness крепежа (п. 1.8)."""
    if fastener is None or panel is None:
        return None
    thickness = _panel_thickness_mm(panel)
    tmin = float(getattr(fastener, "min_panel_thickness", 0) or 0)
    tmax = float(getattr(fastener, "max_panel_thickness", 0) or 0)
    pname = str(getattr(panel, "name", "") or "Панель")
    puid = str(getattr(panel, "uid", "") or "")
    fname = str(
        getattr(fastener, "display_name", "")
        or getattr(fastener, "name", "")
        or getattr(fastener, "id", "крепёж")
    )

    if tmin > 0 and thickness + 1e-6 < tmin:
        return Issue(
            severity="warning",
            panel_uid=puid,
            code="fastener_thickness_min",
            message=(
                f"Несовместимая толщина: деталь «{pname}» ({thickness:g} мм) "
                f"тоньше допустимого минимума {tmin:g} мм для крепежа «{fname}»"
            ),
        )
    if tmax > 0 and thickness - 1e-6 > tmax:
        return Issue(
            severity="warning",
            panel_uid=puid,
            code="fastener_thickness_max",
            message=(
                f"Несовместимая толщина: деталь «{pname}» ({thickness:g} мм) "
                f"толще допустимого максимума {tmax:g} мм для крепежа «{fname}»"
            ),
        )
    return None


def record_panel_issue(panel, issue: Issue) -> None:
    """Сохраняет замечание на объекте панели без дубликатов (сбрасывается при очистке отверстий)."""
    if panel is None or issue is None:
        return
    existing: list[Issue] = list(getattr(panel, "fastener_issues", []) or [])
    for it in existing:
        if it.code == issue.code and it.message == issue.message:
            return
    existing.append(issue)
    panel.fastener_issues = existing
