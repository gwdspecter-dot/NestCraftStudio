"""Подсветка и навигация по отверстиям, выбор отверстий и контекстное меню."""

from __future__ import annotations

import numpy as np
from OpenGL.GL import GL_DEPTH_TEST, glDisable, glEnable
from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QFont, QPainter, QPen
from PyQt6.QtWidgets import QMenu
from cad import math3d
from domain.hole_nav import HoleHit, collect_owner_holes, describe_hole_hit, pick_hole_at_ray
from domain.joint import (
    compute_joint_record_placements,
    find_joint_for_record,
    find_joint_placement_for_hole,
    is_single_joint_record,
)
from infra.logging_setup import get_logger
from models.panel import Panel

_log = get_logger("viewport")


class ViewportHoleNavMixin:
    """Подсветка и навигация по отверстиям, выбор отверстий и контекстное меню."""

    def set_assoc_preview_point(self, point: tuple[float, float, float] | None) -> None:
        """Показать/скрыть мировую точку превью ассоциации."""
        if point is None:
            self.assoc_preview_point = None
        else:
            self.assoc_preview_point = (float(point[0]), float(point[1]), float(point[2]))
        self.update()

    def _draw_assoc_preview(self) -> None:
        pt = self.assoc_preview_point
        if pt is None:
            return
        try:
            glDisable(GL_DEPTH_TEST)
            x, y, z = float(pt[0]), float(pt[1]), float(pt[2])
            r = 4.0
            # Крест в трёх осях
            lines = np.asarray(
                [
                    [x - r, y, z],
                    [x + r, y, z],
                    [x, y - r, z],
                    [x, y + r, z],
                    [x, y, z - r],
                    [x, y, z + r],
                ],
                dtype=np.float32,
            )
            self._draw_lines(lines[0:2], (0.15, 0.55, 1.0), 2.5)
            self._draw_lines(lines[2:4], (0.15, 0.55, 1.0), 2.5)
            self._draw_lines(lines[4:6], (0.15, 0.55, 1.0), 2.5)
            glEnable(GL_DEPTH_TEST)
        except Exception as exc:
            _log.debug("Превью ассоциативной точки не отрисовано: %s", exc)

    def set_active_hole_owner(self, block, kind: str = "", owner_uid: str = "") -> None:
        """Подсветить в 3D все отверстия выбранного стыка (joint) или ассоциации (assoc)."""
        uid = str(owner_uid or "").strip()
        if block is None or kind not in ("joint", "assoc") or not uid:
            if self._active_hole_owner is not None:
                self._active_hole_owner = None
                self.update()
            return
        new_owner = (block, kind, uid)
        if self._active_hole_owner != new_owner:
            self._active_hole_owner = new_owner
            self.update()

    def _draw_highlighted_holes(self) -> None:
        """Отрисовка 3D-подсветки отверстий выбранного или наведённого стыка/ассоциации."""
        try:
            glDisable(GL_DEPTH_TEST)
            drawn: set[tuple[int, tuple]] = set()

            # 1. Группа отверстий активного владельца (выбранного в структуре / свойствах)
            if self._active_hole_owner is not None:
                blk, kind, uid = self._active_hole_owner
                color = (0.12, 0.62, 1.0) if kind == "assoc" else (1.0, 0.56, 0.06)
                for panel, hole in collect_owner_holes(blk, kind, uid, blocks=self.blocks):
                    key = (id(panel), hole[:6])
                    if key in drawn:
                        continue
                    drawn.add(key)
                    hx, hy, hz, radius, length, axis = hole[:6]
                    self._draw_panel_hole_wire(
                        panel, hx, hy, hz, radius, length, axis,
                        segs=24, color=color, width=2.4,
                    )

            # 2. Наведённое курсором отверстие + все отверстия того же стыка/ассоциации
            hit = self._hovered_hole
            if hit is not None:
                if hit.has_owner:
                    grp_color = (0.18, 0.78, 1.0) if hit.kind == "assoc" else (1.0, 0.72, 0.12)
                    for panel, hole in collect_owner_holes(
                        hit.block, hit.kind, hit.owner_uid, blocks=self.blocks
                    ):
                        hx, hy, hz, radius, length, axis = hole[:6]
                        self._draw_panel_hole_wire(
                            panel, hx, hy, hz, radius, length, axis,
                            segs=24, color=grp_color, width=2.4,
                        )
                # Акцент на самом отверстии под курсором
                spot_color = (
                    (0.25, 0.88, 1.0)
                    if hit.kind == "assoc"
                    else ((1.0, 0.88, 0.20) if hit.kind == "joint" else (0.95, 0.95, 0.95))
                )
                hx, hy, hz, radius, length, axis = hit.hole[:6]
                self._draw_panel_hole_wire(
                    hit.panel, hx, hy, hz, radius, length, axis,
                    segs=28, color=spot_color, width=3.0,
                )

            glEnable(GL_DEPTH_TEST)
        except Exception as exc:
            _log.debug("Подсветка отверстий не отрисована: %s", exc)

    def _draw_hole_hover_overlay(self, painter: QPainter) -> None:
        """Компактная 2D-подсказка рядом с отверстием под курсором в стиле системной темы."""
        hit = self._hovered_hole
        if hit is None or hit.screen_mid is None:
            return
        text = describe_hole_hit(hit, include_hint=False, compact=True, blocks=self.blocks)
        font = QFont("Segoe UI", 8)
        painter.setFont(font)
        fm = painter.fontMetrics()
        tw = fm.horizontalAdvance(text)
        th = fm.height()

        stripe_w = 3
        pad_x, pad_y = 7, 3
        bw = tw + pad_x * 2 + stripe_w
        bh = th + pad_y * 2

        sx, sy = hit.screen_mid
        bx = int(sx + 14)
        by = int(sy - bh - 10)
        vw = max(1, self.width())
        vh = max(1, self.height())
        if bx + bw > vw - 8:
            bx = max(8, int(sx - bw - 14))
        if by < 8:
            by = min(vh - bh - 8, int(sy + 16))
        bx = max(8, min(vw - bw - 8, bx))
        by = max(8, min(vh - bh - 8, by))

        bg, border, text_col, _text_dim, theme_accent, theme_warning = self._overlay_palette()
        if hit.kind == "assoc":
            kind_accent = theme_accent
        elif hit.kind == "joint":
            kind_accent = theme_warning
        else:
            kind_accent = border

        rect = QRect(bx, by, bw, bh)
        painter.setPen(QPen(border, 1.0))
        painter.setBrush(bg)
        painter.drawRoundedRect(rect, 3, 3)
        painter.fillRect(QRect(bx + 1, by + 2, 2, max(1, bh - 4)), kind_accent)
        painter.setPen(text_col)
        painter.drawText(
            rect.adjusted(pad_x + stripe_w, 0, -pad_x, 0),
            Qt.AlignmentFlag.AlignVCenter,
            text,
        )

    def _pick_panel_with_depth(self, origin: np.ndarray, ray_dir: np.ndarray) -> tuple[Panel | None, float | None]:
        """Возвращает ближайшую панель под лучом и параметр глубины ``t`` (с учётом плоскости сечения)."""
        plane = self.current_section_plane()
        focus_set = self._get_focus_panels_set() if self.ghost_others_mode else set()
        has_ghosts = bool(self.ghost_others_mode and focus_set)

        closest_opaque = None
        min_t_opaque = float("inf")
        closest_ghost = None
        min_t_ghost = float("inf")

        for block in self.blocks:
            for p in block.panels:
                if not getattr(p, "visible", True):
                    continue
                t_hit = self._intersect_ray_panel(origin, ray_dir, p)
                if t_hit is None:
                    continue
                hit_pt = origin + t_hit * ray_dir
                if plane is not None and not math3d.point_passes_clip_plane(
                    float(hit_pt[0]), float(hit_pt[1]), float(hit_pt[2]), plane
                ):
                    continue
                if has_ghosts and p not in focus_set and not (self.fastener_pick_stage != 0 or self.fastener_pick_second):
                    if t_hit < min_t_ghost:
                        min_t_ghost = t_hit
                        closest_ghost = p
                else:
                    if t_hit < min_t_opaque:
                        min_t_opaque = t_hit
                        closest_opaque = p

        if closest_opaque is not None:
            return closest_opaque, float(min_t_opaque)
        if closest_ghost is not None:
            return closest_ghost, float(min_t_ghost)
        return None, None

    def pick_hole_at_screen(self, mx: int, my: int, *, max_screen_px: float = 12.0) -> HoleHit | None:
        """Выбирает ближайшее 3D-отверстие под экранной точкой ``(mx, my)``."""
        if not self.blocks:
            return None
        self._sync_viewport_matrices()
        origin, ray_dir = self._mouse_ray(mx, my)
        front_panel, occluded_t = self._pick_panel_with_depth(origin, ray_dir)
        ignore_occlusion = (
            self.display_mode in ("wireframe", "xray")
            or bool(self.wireframe_only)
        )
        return pick_hole_at_ray(
            self.blocks,
            origin,
            ray_dir,
            mvp=self._mvp,
            viewport=self._vp_size,
            mouse_xy=(float(mx), float(my)),
            dpr=float(self.devicePixelRatioF()),
            max_screen_px=max_screen_px,
            section_plane=self.current_section_plane(),
            occluded_t=occluded_t,
            front_panel=front_panel,
            ignore_occlusion=ignore_occlusion,
        )

    def _can_pick_hole_in_current_mode(self) -> bool:
        return not (
            self.drag_mode
            or self.fastener_mode
            or self.fastener_pick_stage != 0
            or self.fastener_pick_second
            or self._joint_drag_state is not None
            or self.measure_mode
            or self.resize_mode
            or self.paste_mode
            or self.clipboard_await_anchor
            or self.panel_place_mode
            or self.machining_mode
            or getattr(self, "auto_fastener_mode", False)
        )

    def _find_draggable_joint_fastener(self, hit: HoleHit | None):
        """Если ``hit`` указывает на крепёж любого стыка, возвращает ``(owner_block, JointRecord, Joint, placement)``."""
        if hit is None or hit.kind != "joint" or not hit.owner_uid:
            return None
        target_uid = str(hit.owner_uid)
        owner_blk = None
        rec = None
        search_blocks = []
        if hit.block is not None:
            search_blocks.append(hit.block)
        for blk in self.blocks:
            if blk is not None and blk not in search_blocks:
                search_blocks.append(blk)
        for blk in search_blocks:
            for jr in getattr(blk, "joints", None) or []:
                if str(getattr(jr, "uid", "")) == target_uid:
                    owner_blk = blk
                    rec = jr
                    break
            if rec is not None:
                break
        if owner_blk is None or rec is None:
            return None

        by_uid: dict[str, Panel] = {}
        for blk in self.blocks:
            for panel in getattr(blk, "panels", None) or []:
                uid = str(getattr(panel, "uid", "") or "")
                if uid:
                    by_uid[uid] = panel
        pa = by_uid.get(str(rec.panel_a_uid or ""))
        pb = by_uid.get(str(rec.panel_b_uid or ""))
        if pa is None or pb is None or pa is pb:
            return None
        joint = find_joint_for_record(pa, pb, rec, all_panels=list(by_uid.values()))
        if joint is None:
            return None

        placement = find_joint_placement_for_hole(joint, rec, hit.panel, hit.hole)
        if placement is None and is_single_joint_record(rec):
            placements = compute_joint_record_placements(joint, rec)
            placement = placements[0] if placements else None
        if placement is None:
            return None
        return owner_blk, rec, joint, placement

    def _find_draggable_single_joint(self, hit: HoleHit | None):
        """Обратно совместимая обёртка: возвращает ``(block, JointRecord, Joint)`` для одиночного крепежа."""
        found = self._find_draggable_joint_fastener(hit)
        if found is None:
            return None
        owner_blk, rec, joint, _placement = found
        if not is_single_joint_record(rec):
            return None
        return owner_blk, rec, joint

    def _update_hole_hover(self, mx: int, my: int) -> None:
        if (
            not self._can_pick_hole_in_current_mode()
            or self._viewcube_hover is not None
            or self.resize_hover_face is not None
            or self.resize_hover_corner is not None
        ):
            if self._hovered_hole is not None:
                self._hovered_hole = None
                self.update()
            return
        try:
            hit = self.pick_hole_at_screen(mx, my)
        except Exception as exc:
            _log.debug("Hole hover pick failed: %s", exc)
            hit = None

        prev = self._hovered_hole
        changed = (
            (prev is None) != (hit is None)
            or (
                prev is not None
                and hit is not None
                and (prev.panel is not hit.panel or prev.hole_index != hit.hole_index)
            )
        )
        if changed:
            self._hovered_hole = hit
            try:
                if hit is not None and self._find_draggable_joint_fastener(hit) is not None:
                    self.setCursor(Qt.CursorShape.OpenHandCursor)
                elif hit is not None and hit.has_owner:
                    self.setCursor(Qt.CursorShape.PointingHandCursor)
                elif self._viewcube_hover is None and self.fastener_pick_stage == 0:
                    self.unsetCursor()
            except Exception as exc:
                _log.debug("Hole hover cursor update failed: %s", exc)
            self.update()

    def _navigate_to_hole_hit(self, hit: HoleHit) -> bool:
        """Переход от 3D-отверстия к породившему стыку, ассоциации или свойствам детали."""
        if hit.has_owner:
            self._active_hole_owner = (hit.block, hit.kind, hit.owner_uid)
        else:
            self._active_hole_owner = None
        self.hole_navigated.emit(hit.block, hit.kind, hit.owner_uid, hit.panel)
        self.update()
        return True

    def _show_hole_context_menu(self, hit: HoleHit, global_pos) -> None:
        """Контекстное меню по короткому ПКМ на 3D-отверстии."""
        menu = QMenu(self)
        title_act = menu.addAction(
            describe_hole_hit(hit, include_hint=False, compact=False, blocks=self.blocks)
        )
        title_act.setEnabled(False)
        menu.addSeparator()

        act_nav = None
        act_edit = None
        if hit.kind == "joint":
            is_single_hit = False
            for blk in self.blocks:
                for raw_jr in getattr(blk, "joints", None) or []:
                    if str(getattr(raw_jr, "uid", "")) == str(hit.owner_uid):
                        is_single_hit = is_single_joint_record(raw_jr)
                        break
                if is_single_hit:
                    break
            act_nav = menu.addAction(
                "Свойства крепежа" if is_single_hit else "Перейти к стыку в панели «Свойства»"
            )
        elif hit.kind == "assoc":
            act_nav = menu.addAction("Перейти к ассоциации в панели «Свойства»")
            act_edit = menu.addAction("Правка ассоциации…")
        else:
            act_nav = menu.addAction("Выбрать деталь и открыть «Свойства»")

        act_focus = menu.addAction("Сфокусировать камеру на отверстии")

        chosen = menu.exec(global_pos)
        if chosen is None:
            return
        if chosen is act_nav:
            self._navigate_to_hole_hit(hit)
        elif act_edit is not None and chosen is act_edit:
            self._active_hole_owner = (hit.block, hit.kind, hit.owner_uid)
            self.hole_edit_requested.emit(hit.block, hit.kind, hit.owner_uid, hit.panel)
            self.update()
        elif chosen is act_focus:
            self.animate_camera_to(
                float(self.rot_x),
                float(self.rot_y),
                is_ortho=self.is_ortho,
                target_pivot=hit.world_mid,
            )
            self.fastener_message.emit(
                f"Фокус на отверстие ({hit.world_mid[0]:.0f}, {hit.world_mid[1]:.0f}, {hit.world_mid[2]:.0f}) мм"
            )
