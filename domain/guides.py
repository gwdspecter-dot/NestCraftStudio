"""Менеджер вспомогательных направляющих, парсер inline-ввода и расчёт деления проёма.

Слой ``domain/``: только stdlib, ``models`` и ``cad``. Без Qt, OpenGL и ФС.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Literal
from uuid import uuid4

from cad.guide_math import (
    ANGLE_SNAP_TOL_DEG,
    LINE_PARALLEL_EPS,
    compute_parallel_offset,
    line_normal_2d,
    normalize_dir_2d,
    quantize_direction_2d,
    signed_offset_from_line_2d,
    snap_round,
)
from domain.formula import eval_math_expression
from models.guide import PLANE_XY_FRONT, GuideKind, GuideLine, WorkPlane

_DIVIDE_CMD_RE = re.compile(r"^\s*/\s*(\d+)\s*$")
MAX_DIVIDE_COUNT: int = 100


@dataclass(frozen=True, slots=True)
class GuideInlineSpec:
    """Результат разбора клавиатурного inline-буфера инструмента направляющих."""

    kind: Literal["empty", "offset", "divide", "invalid"]
    value_mm: float | None = None
    divide_count: int | None = None
    error: str = ""

    @property
    def is_valid(self) -> bool:
        return self.kind in ("offset", "divide")


def safe_eval_expr(raw: str) -> float | None:
    """Безопасно вычисляет арифметическое выражение на базе ``domain.formula`` (без ``eval``).

    Поддерживает ``+``, ``-``, ``*``, ``/``, унарный ``-``, скобки и запятую как десятичный
    разделитель. Возвращает ``None`` при синтаксической ошибке или делении на ноль.
    """
    s = str(raw or "").strip()
    if not s:
        return None
    # Блокируем относительные префиксы (+=, -= и т.д.) для чистого калькуляторного ввода
    if s.startswith(("=", "+=", "-=", "*=", "/=")):
        return None
    try:
        val = float(eval_math_expression(s))
    except (ValueError, TypeError, OverflowError):
        return None
    if not math.isfinite(val):
        return None
    return val


def parse_guide_inline_input(raw_text: str) -> GuideInlineSpec:
    """Разбирает inline-ввод инструмента направляющих (число/формула или ``/N``)."""
    s = str(raw_text or "").strip()
    if not s:
        return GuideInlineSpec(kind="empty")

    m = _DIVIDE_CMD_RE.match(s)
    if m:
        cnt = int(m.group(1))
        if cnt < 2:
            return GuideInlineSpec(kind="invalid", error="Деление требует N >= 2")
        if cnt > MAX_DIVIDE_COUNT:
            return GuideInlineSpec(kind="invalid", error=f"Максимум делений: {MAX_DIVIDE_COUNT}")
        return GuideInlineSpec(kind="divide", divide_count=cnt)

    val = safe_eval_expr(s)
    if val is None:
        return GuideInlineSpec(kind="invalid", error="Некорректное выражение")
    return GuideInlineSpec(kind="offset", value_mm=snap_round(val))


def new_guide_id() -> str:
    """Генерирует короткий уникальный идентификатор направляющей."""
    return f"g_{uuid4().hex[:10]}"


class GuideManager:
    """Хранилище и менеджер вспомогательных направляющих, сгруппированных по ``plane_id``."""

    def __init__(self) -> None:
        self._by_plane: dict[str, list[GuideLine]] = {}
        self._plane_visibility: dict[str, bool] = {}
        self.active_plane_id: str = PLANE_XY_FRONT

    def _quantize_guide(self, guide: GuideLine, *, quantize_angle: bool) -> GuideLine:
        du, dv = guide.direction
        if quantize_angle:
            du, dv = quantize_direction_2d(du, dv, tol_deg=ANGLE_SNAP_TOL_DEG)
        else:
            du, dv = normalize_dir_2d(du, dv)
        return GuideLine(
            id=guide.id,
            plane_id=guide.plane_id,
            origin=(snap_round(guide.origin[0]), snap_round(guide.origin[1])),
            direction=(du, dv),
            kind=guide.kind,
            source_id=guide.source_id,
            offset_mm=snap_round(guide.offset_mm),
            locked=guide.locked,
            visible=guide.visible,
            end_point=(
                (snap_round(guide.end_point[0]), snap_round(guide.end_point[1]))
                if guide.end_point is not None
                else None
            ),
        )

    def add_guide(self, guide: GuideLine, *, quantize_angle: bool = True) -> GuideLine:
        """Добавляет направляющую на её плоскость ``plane_id`` и возвращает сохранённую копию."""
        norm = self._quantize_guide(guide, quantize_angle=quantize_angle)
        bucket = self._by_plane.setdefault(norm.plane_id, [])
        # Не дублируем по id
        for idx, existing in enumerate(bucket):
            if existing.id == norm.id:
                bucket[idx] = norm
                return norm.clone()
        bucket.append(norm)
        return norm.clone()

    def add_guides_batch(
        self,
        guides: list[GuideLine],
        *,
        quantize_angle: bool = True,
    ) -> list[GuideLine]:
        """Добавляет пакет направляющих (например, после команды ``/N``)."""
        added: list[GuideLine] = []
        for g in guides:
            added.append(self.add_guide(g, quantize_angle=quantize_angle))
        return added

    def remove_guide(self, guide_id: str) -> GuideLine | None:
        """Удаляет направляющую по ``guide_id`` и возвращает удалённую копию (или ``None``)."""
        gid = str(guide_id or "").strip()
        if not gid:
            return None
        for pid, bucket in self._by_plane.items():
            for idx, existing in enumerate(bucket):
                if existing.id == gid:
                    removed = bucket.pop(idx)
                    if not bucket:
                        self._by_plane.pop(pid, None)
                    return removed.clone()
        return None

    def update_guide(
        self,
        guide_id: str,
        *,
        quantize_angle: bool = True,
        **changes: Any,
    ) -> GuideLine | None:
        """Обновляет поля существующей направляющей и возвращает обновлённую копию."""
        gid = str(guide_id or "").strip()
        if not gid:
            return None
        for old_pid, bucket in list(self._by_plane.items()):
            for idx, cur in enumerate(bucket):
                if cur.id != gid:
                    continue
                new_pid = str(changes.get("plane_id", cur.plane_id) or old_pid)
                raw_kind: GuideKind = changes.get("kind", cur.kind)
                updated = GuideLine(
                    id=cur.id,
                    plane_id=new_pid,
                    origin=changes.get("origin", cur.origin),
                    direction=changes.get("direction", cur.direction),
                    kind=raw_kind,
                    source_id=changes.get("source_id", cur.source_id),
                    offset_mm=changes.get("offset_mm", cur.offset_mm),
                    locked=changes.get("locked", cur.locked),
                    visible=changes.get("visible", cur.visible),
                    end_point=changes.get("end_point", cur.end_point),
                )
                norm = self._quantize_guide(updated, quantize_angle=quantize_angle)
                if new_pid == old_pid:
                    bucket[idx] = norm
                else:
                    bucket.pop(idx)
                    if not bucket:
                        self._by_plane.pop(old_pid, None)
                    self._by_plane.setdefault(new_pid, []).append(norm)
                return norm.clone()
        return None

    def get_guide(self, guide_id: str) -> GuideLine | None:
        """Возвращает копию направляющей по ``guide_id`` или ``None``."""
        gid = str(guide_id or "").strip()
        for bucket in self._by_plane.values():
            for g in bucket:
                if g.id == gid:
                    return g.clone()
        return None

    def clear_plane(self, plane_id: str) -> list[GuideLine]:
        """Удаляет все направляющие указанной плоскости и возвращает удалённый список."""
        pid = str(plane_id or "").strip()
        removed = self._by_plane.pop(pid, [])
        return [g.clone() for g in removed]

    def clear_all(self) -> list[GuideLine]:
        """Удаляет все направляющие со всех плоскостей и возвращает удалённый список."""
        removed = self.all_guides()
        self._by_plane.clear()
        return removed

    def set_plane_visibility(self, plane_id: str, visible: bool) -> None:
        """Задаёт видимость всех направляющих плоскости ``plane_id``."""
        pid = str(plane_id or "").strip()
        if pid:
            self._plane_visibility[pid] = bool(visible)

    def is_plane_visible(self, plane_id: str) -> bool:
        """Возвращает ``True``, если плоскость видима (по умолчанию видимы все)."""
        return bool(self._plane_visibility.get(str(plane_id or "").strip(), True))

    def guides_for_plane(self, plane_id: str, *, only_visible: bool = False) -> list[GuideLine]:
        """Возвращает список направляющих для ``plane_id``."""
        pid = str(plane_id or "").strip()
        if only_visible and not self.is_plane_visible(pid):
            return []
        bucket = self._by_plane.get(pid, [])
        if only_visible:
            return [g.clone() for g in bucket if g.visible]
        return [g.clone() for g in bucket]

    def plane_ids(self) -> list[str]:
        """Возвращает отсортированный список ``plane_id``, на которых есть направляющие."""
        return sorted(self._by_plane.keys())

    def all_guides(self, *, only_visible: bool = False) -> list[GuideLine]:
        """Возвращает все направляющие по всем плоскостям."""
        out: list[GuideLine] = []
        for pid, bucket in self._by_plane.items():
            if only_visible and not self.is_plane_visible(pid):
                continue
            for g in bucket:
                if only_visible and not g.visible:
                    continue
                out.append(g.clone())
        return out

    def count(self, plane_id: str | None = None) -> int:
        """Количество направляющих (на плоскости или во всей сцене)."""
        if plane_id is not None:
            return len(self._by_plane.get(str(plane_id), ()))
        return sum(len(b) for b in self._by_plane.values())

    def plane_visibility_map(self) -> dict[str, bool]:
        """Возвращает копию карты видимости плоскостей направляющих."""
        return {str(k): bool(v) for k, v in self._plane_visibility.items()}

    def load_plane_visibility(self, visibility: dict[str, bool] | None) -> None:
        """Загружает карту видимости плоскостей направляющих."""
        self._plane_visibility = {str(k): bool(v) for k, v in (visibility or {}).items()}

    def clone(self) -> GuideManager:
        """Возвращает глубокую копию менеджера направляющих."""
        copy_mgr = GuideManager()
        copy_mgr.active_plane_id = self.active_plane_id
        copy_mgr._plane_visibility = dict(self._plane_visibility)
        for pid, bucket in self._by_plane.items():
            copy_mgr._by_plane[pid] = [g.clone() for g in bucket]
        return copy_mgr

    def to_list(self) -> list[dict[str, Any]]:
        """Сериализует все направляющие в список словарей для файла ``.ncs``."""
        return [g.to_dict() for g in self.all_guides()]

    def load_from_list(self, items: list[dict[str, Any]] | list[GuideLine] | None) -> None:
        """Загружает направляющие из списка словарей или ``GuideLine`` (сбрасывая текущие)."""
        self._by_plane.clear()
        for item in items or ():
            if isinstance(item, GuideLine):
                self.add_guide(item, quantize_angle=False)
            elif isinstance(item, dict):
                self.add_guide(GuideLine.from_dict(item), quantize_angle=False)


def compute_divide_span_guides(
    base_origin: tuple[float, float],
    base_direction: tuple[float, float],
    side_point: tuple[float, float],
    divide_count: int,
    plane: WorkPlane,
    *,
    guide_manager: GuideManager | None = None,
    candidate_segments_uv: list[tuple[tuple[float, float], tuple[float, float]]] | None = None,
    source_id: str | None = None,
) -> tuple[list[GuideLine], float | None]:
    """Строит ``N - 1`` равноудалённых параллельных направляющих по команде ``/N``.

    Находит ближайшую параллельную линию или ребро в направлении ``side_point`` (на проёме
    длиной ``L``) и делит интервал ``[0, L]`` на ``N`` равных шагов.
    Возвращает ``(created_guides, span_length_mm)``.
    """
    n = int(divide_count)
    if n < 2:
        return [], None

    b_dir = normalize_dir_2d(base_direction[0], base_direction[1])
    b_orig = (float(base_origin[0]), float(base_origin[1]))
    side_signed = signed_offset_from_line_2d(b_orig, b_dir, side_point)
    sign = 1.0 if side_signed >= 0.0 else -1.0
    nx, ny = line_normal_2d(b_dir)
    search_point = (b_orig[0] + nx * sign * 10.0, b_orig[1] + ny * sign * 10.0)

    best_dist: float | None = None

    def _consider_parallel(p_orig: tuple[float, float], p_dir: tuple[float, float]) -> None:
        nonlocal best_dist
        pdx, pdy = normalize_dir_2d(p_dir[0], p_dir[1])
        cross = abs(b_dir[0] * pdy - b_dir[1] * pdx)
        if cross > 1e-4:
            return
        signed = signed_offset_from_line_2d(b_orig, b_dir, p_orig)
        dist = signed * sign
        if dist <= 1e-3:
            return
        if best_dist is None or dist < best_dist:
            best_dist = dist

    if guide_manager is not None:
        for g in guide_manager.guides_for_plane(plane.plane_id, only_visible=True):
            _consider_parallel(g.origin, g.direction)

    side_t = (
        (float(side_point[0]) - b_orig[0]) * b_dir[0]
        + (float(side_point[1]) - b_orig[1]) * b_dir[1]
    )
    _PROJ_OVERLAP_TOL_MM = 50.0
    for seg_a, seg_b in candidate_segments_uv or ():
        s_dx = float(seg_b[0]) - float(seg_a[0])
        s_dy = float(seg_b[1]) - float(seg_a[1])
        if math.hypot(s_dx, s_dy) < LINE_PARALLEL_EPS:
            continue
        ta = (float(seg_a[0]) - b_orig[0]) * b_dir[0] + (float(seg_a[1]) - b_orig[1]) * b_dir[1]
        tb = (float(seg_b[0]) - b_orig[0]) * b_dir[0] + (float(seg_b[1]) - b_orig[1]) * b_dir[1]
        lo_t, hi_t = (ta, tb) if ta <= tb else (tb, ta)
        if side_t < lo_t - _PROJ_OVERLAP_TOL_MM or side_t > hi_t + _PROJ_OVERLAP_TOL_MM:
            continue
        _consider_parallel(seg_a, (s_dx, s_dy))

    if best_dist is None or best_dist <= 1e-3:
        return [], None

    step = best_dist / float(n)
    created: list[GuideLine] = []
    for idx in range(1, n):
        off = snap_round(step * float(idx))
        new_orig = compute_parallel_offset(b_orig, b_dir, search_point, off)
        created.append(
            GuideLine(
                id=new_guide_id(),
                plane_id=plane.plane_id,
                origin=(snap_round(new_orig[0]), snap_round(new_orig[1])),
                direction=b_dir,
                kind="infinite",
                source_id=source_id,
                offset_mm=off,
            )
        )
    return created, snap_round(best_dist)
