"""Интерактивный режим авторасстановки крепежа по стыкам выделенных панелей."""

from __future__ import annotations

from OpenGL.GL import GL_DEPTH_TEST, glDisable, glEnable
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPolygonF
from app.undo import BatchPlaceJointsCommand
from cad import math3d
from domain.auto_fastener import AutoFastenerSession, AutoJointCandidate
from domain.joint_schemes import JointScheme
from infra.logging_setup import get_logger
from ui.theme import current_theme

_log = get_logger("viewport")

_AUTO_JOINT_PICK_RADIUS_PX: float = 10.0


def _point_to_segment_dist_sq_2d(
    px: float, py: float, x0: float, y0: float, x1: float, y1: float
) -> tuple[float, float]:
    """Возвращает ``(dist_sq, t_clamped)`` от точки ``(px, py)`` до 2D-отрезка."""
    vx = x1 - x0
    vy = y1 - y0
    len_sq = vx * vx + vy * vy
    if len_sq <= 1e-9:
        dx = px - x0
        dy = py - y0
        return dx * dx + dy * dy, 0.0
    t = ((px - x0) * vx + (py - y0) * vy) / len_sq
    t = max(0.0, min(1.0, t))
    cx = x0 + t * vx
    cy = y0 + t * vy
    dx = px - cx
    dy = py - cy
    return dx * dx + dy * dy, t


class ViewportAutoFastenerMixin:
    """3D-подсветка, клик-переключение и транзакционное применение авторасстановки крепежа."""

    def start_auto_fastener_mode(self, scheme: JointScheme | None = None) -> tuple[bool, str]:
        """Запускает авторасстановку крепежа по стыкам выделенных панелей."""
        selected = self.get_selected_panels()
        if not selected:
            return False, "Выделите одну или несколько панелей для авторасстановки крепежа"

        # Останавливаем конфликтующие интерактивные режимы
        self.stop_fastener_mode()
        if getattr(self, "panel_place_mode", False) and hasattr(self, "stop_panel_placement"):
            self.stop_panel_placement(quiet=True)
        if getattr(self, "machining_mode", False) and hasattr(self, "stop_machining_mode"):
            self.stop_machining_mode(quiet=True)
        if getattr(self, "guide_mode", False) and hasattr(self, "stop_guide_mode"):
            self.stop_guide_mode(quiet=True)
        if getattr(self, "drag_mode", False):
            self.cancel_drag_mode(quiet=True)
        if getattr(self, "paste_mode", False):
            self.cancel_paste_mode()
        if getattr(self, "measure_mode", False):
            self.stop_measure_mode()

        session = AutoFastenerSession(selected, self.blocks, scheme=scheme)
        if not session.candidates:
            msg = "Свободных стыков для выделенных панелей не найдено (возможно, крепёж уже установлен)"
            self.fastener_message.emit(msg)
            return False, msg

        self.auto_fastener_mode = True
        self.auto_fastener_session = session
        self._auto_fastener_hover_uid = ""
        n = len(session.candidates)
        msg = (
            f"Авторасстановка крепежа: найдено стыков {n} | "
            "клик по стыку — отключить/включить, Esc — отмена"
        )
        self.fastener_message.emit(msg)
        self.auto_fastener_state_changed.emit(True, session)
        self.update()
        return True, msg

    def set_auto_fastener_scheme(self, scheme: JointScheme | None) -> None:
        session = getattr(self, "auto_fastener_session", None)
        if not getattr(self, "auto_fastener_mode", False) or session is None:
            return
        session.set_scheme(scheme, sync_params_from_scheme=True)
        self.auto_fastener_state_changed.emit(True, session)
        self.update()

    def set_auto_fastener_overrides(self, edge_offset_mm: float, step_multiple_mm: float) -> None:
        session = getattr(self, "auto_fastener_session", None)
        if not getattr(self, "auto_fastener_mode", False) or session is None:
            return
        session.set_overrides(
            edge_offset_mm=float(edge_offset_mm),
            step_multiple_mm=float(step_multiple_mm),
        )
        self.update()

    def set_auto_fastener_cam_side(self, cam_side: int) -> None:
        session = getattr(self, "auto_fastener_session", None)
        if not getattr(self, "auto_fastener_mode", False) or session is None:
            return
        session.set_cam_side(int(cam_side))
        self.auto_fastener_state_changed.emit(True, session)
        self.update()

    def flip_auto_fastener_cam_side(self) -> bool:
        session = getattr(self, "auto_fastener_session", None)
        if not getattr(self, "auto_fastener_mode", False) or session is None:
            return False
        if not session.has_cam_fastener():
            return False
        new_side = session.flip_cam_side()
        side_lbl = "противоположная пласть (+)" if new_side > 0 else "базовая пласть (−)"
        self.fastener_message.emit(
            f"Авторасстановка: пласть чашки — {side_lbl} (R — перевернуть)"
        )
        self.auto_fastener_state_changed.emit(True, session)
        self.update()
        return True

    def apply_auto_fastener_active(self) -> tuple[int, list[str]]:
        """Кнопка «Установить»: ставит текущую схему на активные стыки; отключённые становятся активными."""
        session = getattr(self, "auto_fastener_session", None)
        if not getattr(self, "auto_fastener_mode", False) or session is None:
            return 0, []
        installed_now, warnings = session.apply_active_batch(reactivate_disabled=True)
        remaining = len(session.pending_candidates())
        if installed_now > 0:
            self.scene_structure_changed.emit()
            if remaining > 0:
                msg = (
                    f"Установлено стыков: {installed_now} · "
                    f"осталось активных: {remaining} (выберите другую схему или нажмите «Закончить»)"
                )
            else:
                msg = f"Установлено стыков: {installed_now} · все стыки заполнены (нажмите «Закончить»)"
        elif warnings:
            msg = warnings[0]
        else:
            msg = "Нет активных стыков для установки"
        self.fastener_message.emit(msg)
        self.auto_fastener_state_changed.emit(True, session)
        self.update()
        return installed_now, warnings

    def finish_auto_fastener_mode(self) -> int:
        """Кнопка «Закончить»: устанавливает оставшиеся активные стыки и закрывает режим (единый Undo)."""
        session = getattr(self, "auto_fastener_session", None)
        if not getattr(self, "auto_fastener_mode", False) or session is None:
            return 0
        all_records, _added_now, warnings = session.finish()
        total = len(all_records)
        if total > 0:
            cmd = BatchPlaceJointsCommand(
                self.blocks,
                all_records,
                description=f"Авторасстановка крепежа (стыков: {total})",
            )
            # Записи уже применены live в session — кладём в UndoStack без повторного redo
            self.undo_stack.push(cmd, execute=False)
            self.scene_structure_changed.emit()

        self.auto_fastener_mode = False
        self.auto_fastener_session = None
        self._auto_fastener_hover_uid = ""
        try:
            self.unsetCursor()
        except Exception as exc:
            _log.debug("Cursor restore failed on auto fastener finish: %s", exc)

        if total > 0:
            msg = f"Авторасстановка завершена: установлено стыков {total}"
        elif warnings:
            msg = f"Авторасстановка завершена: {warnings[0]}"
        else:
            msg = "Авторасстановка завершена: стыки не установлены"
        self.fastener_message.emit(msg)
        self.auto_fastener_state_changed.emit(False, None)
        self.update()
        return total

    def cancel_auto_fastener_mode(self, *, quiet: bool = False) -> int:
        """Кнопка «Отменить» / Esc: полностью откатывает все стыки текущей сессии и закрывает режим."""
        session = getattr(self, "auto_fastener_session", None)
        if not getattr(self, "auto_fastener_mode", False) or session is None:
            self.auto_fastener_mode = False
            self.auto_fastener_session = None
            self._auto_fastener_hover_uid = ""
            return 0
        reverted = session.cancel()
        self.auto_fastener_mode = False
        self.auto_fastener_session = None
        self._auto_fastener_hover_uid = ""
        try:
            self.unsetCursor()
        except Exception as exc:
            _log.debug("Cursor restore failed on auto fastener cancel: %s", exc)
        if reverted > 0:
            self.scene_structure_changed.emit()
        if not quiet:
            self.fastener_message.emit("Авторасстановка крепежа отменена")
        self.auto_fastener_state_changed.emit(False, None)
        self.update()
        return reverted

    def _project_auto_joint_segment(
        self, cand: AutoJointCandidate
    ) -> tuple[float, float, float, float, float, float, float] | None:
        """Проецирует отрезок стыка в экранные координаты ``(x0, y0, x1, y1, mx, my, depth)``."""
        p0, p1 = cand.segment_world()
        dpr = max(1e-6, float(self.devicePixelRatioF()))
        vp = self._vp_size
        wx0, wy0, wz0 = math3d.project(float(p0[0]), float(p0[1]), float(p0[2]), self._mvp, vp)
        wx1, wy1, wz1 = math3d.project(float(p1[0]), float(p1[1]), float(p1[2]), self._mvp, vp)
        if wz0 < -0.05 or wz0 > 1.05 or wz1 < -0.05 or wz1 > 1.05:
            return None
        x0, y0 = wx0 / dpr, (vp[3] - wy0) / dpr
        x1, y1 = wx1 / dpr, (vp[3] - wy1) / dpr
        return x0, y0, x1, y1, 0.5 * (x0 + x1), 0.5 * (y0 + y1), 0.5 * (wz0 + wz1)

    def _project_auto_joint_quad(
        self, cand: AutoJointCandidate
    ) -> tuple[QPolygonF, float, float, float] | None:
        """Проецирует 3D-площадку соприкосновения в 2D-полигон ``(poly, mx, my, depth)``."""
        dpr = max(1e-6, float(self.devicePixelRatioF()))
        vp = self._vp_size
        pts_2d: list[QPointF] = []
        depths: list[float] = []
        for corner in cand.contact_quad_world():
            wx, wy, wz = math3d.project(
                float(corner[0]), float(corner[1]), float(corner[2]), self._mvp, vp
            )
            if wz < -0.05 or wz > 1.05:
                return None
            pts_2d.append(QPointF(wx / dpr, (vp[3] - wy) / dpr))
            depths.append(float(wz))
        poly = QPolygonF(pts_2d)
        mx = sum(p.x() for p in pts_2d) * 0.25
        my = sum(p.y() for p in pts_2d) * 0.25
        depth = sum(depths) * 0.25
        return poly, mx, my, depth

    def _pick_auto_fastener_candidate(self, sx: float, sy: float) -> AutoJointCandidate | None:
        """Возвращает ближайший неустановленный стык под курсором ``(sx, sy)``."""
        session = getattr(self, "auto_fastener_session", None)
        if not getattr(self, "auto_fastener_mode", False) or session is None:
            return None
        self._sync_viewport_matrices()

        cursor_pt = QPointF(float(sx), float(sy))
        best_cand: AutoJointCandidate | None = None
        best_key: tuple[float, float] = (1e18, 1e18)
        seg_r2 = _AUTO_JOINT_PICK_RADIUS_PX * _AUTO_JOINT_PICK_RADIUS_PX

        for cand in session.pending_candidates():
            qproj = self._project_auto_joint_quad(cand)
            if qproj is not None:
                poly, _mx, _my, qdepth = qproj
                if poly.containsPoint(cursor_pt, Qt.FillRule.OddEvenFill):
                    score = (0.0, qdepth)
                    if score < best_key:
                        best_key = score
                        best_cand = cand
                    continue

            proj = self._project_auto_joint_segment(cand)
            if proj is None:
                continue
            x0, y0, x1, y1, _mx, _my, depth = proj
            ds2, _ = _point_to_segment_dist_sq_2d(sx, sy, x0, y0, x1, y1)
            if ds2 <= seg_r2:
                score = (ds2 + 1.0, depth)
                if score < best_key:
                    best_key = score
                    best_cand = cand
        return best_cand

    def _update_auto_fastener_hover(self, sx: float, sy: float) -> None:
        cand = self._pick_auto_fastener_candidate(sx, sy)
        new_uid = cand.uid if cand is not None else ""
        if new_uid != getattr(self, "_auto_fastener_hover_uid", ""):
            self._auto_fastener_hover_uid = new_uid
            try:
                if cand is not None:
                    self.setCursor(Qt.CursorShape.PointingHandCursor)
                else:
                    self.unsetCursor()
            except Exception as exc:
                _log.debug("Cursor update failed in auto fastener hover: %s", exc)
            self.update()

    def _handle_auto_fastener_click(self, sx: float, sy: float) -> bool:
        """Обрабатывает клик ЛКМ по стыку — временно отключает или включает его."""
        session = getattr(self, "auto_fastener_session", None)
        if not getattr(self, "auto_fastener_mode", False) or session is None:
            return False
        cand = self._pick_auto_fastener_candidate(sx, sy)
        if cand is None:
            return False
        toggled = session.toggle_candidate(cand.uid)
        if toggled is None:
            return False
        state_lbl = "включён" if toggled.enabled else "временно отключён"
        self.fastener_message.emit(
            f"Стык {toggled.label()} {state_lbl} "
            f"(активных: {len(session.active_candidates())} из {len(session.pending_candidates())})"
        )
        self.auto_fastener_state_changed.emit(True, session)
        self.update()
        return True

    def _draw_auto_fastener_preview(self) -> None:
        """Рисует живое 3D-превью крепежа на активных стыках."""
        session = getattr(self, "auto_fastener_session", None)
        if not getattr(self, "auto_fastener_mode", False) or session is None:
            return

        cam_side_val = int(getattr(session, "cam_side", -1) or -1)
        glDisable(GL_DEPTH_TEST)
        try:
            for cand in session.active_candidates():
                for pl in cand.placements:
                    color = (0.15, 0.72, 1.0) if pl.role == "aux" else (1.0, 0.55, 0.05)
                    pl_dm = getattr(pl, "double_minifix_params", None)
                    if isinstance(pl_dm, dict) and pl_dm:
                        pl_dm = dict(pl_dm)
                        pl_dm["cam_side"] = cam_side_val
                    self._draw_fastener_preview_parts(
                        cand.joint,
                        pl.point,
                        diameter=float(pl.diameter),
                        depth=float(pl.depth),
                        color=color,
                        fastener_id=str(pl.fastener_id or ""),
                        face_diameter=pl.face_diameter,
                        face_depth=getattr(pl, "face_depth", None),
                        edge_diameter=pl.edge_diameter,
                        edge_depth=pl.edge_depth,
                        butt_edge_depth=getattr(pl, "butt_edge_depth", None),
                        cam_diameter=getattr(pl, "cam_diameter", None),
                        cam_depth=getattr(pl, "cam_depth", None),
                        cam_offset_x=getattr(pl, "cam_offset_x", None),
                        cam_side=cam_side_val,
                        shelf_pin_offset_y=getattr(pl, "shelf_pin_offset_y", None),
                        hinge_params=getattr(pl, "hinge_params", None),
                        corner_bracket_params=getattr(pl, "corner_bracket_params", None),
                        double_minifix_params=pl_dm,
                    )
        finally:
            glEnable(GL_DEPTH_TEST)

    def _draw_auto_fastener_overlay(self, painter: QPainter) -> None:
        """Подсвечивает площадки соприкосновения панелей заливкой цветом и показывает подсказку при наведении."""
        session = getattr(self, "auto_fastener_session", None)
        if not getattr(self, "auto_fastener_mode", False) or session is None:
            return

        self._sync_viewport_matrices()
        hover_uid = str(getattr(self, "_auto_fastener_hover_uid", "") or "")
        theme = current_theme()

        painter.save()
        try:
            hover_tip: tuple[float, float, str] | None = None
            for cand in session.candidates:
                qproj = self._project_auto_joint_quad(cand)
                if qproj is None:
                    continue
                poly, mx, my, _depth = qproj
                is_hover = (not cand.installed) and (cand.uid == hover_uid)

                if cand.installed:
                    fill = QColor(42, 145, 240, 70)
                    pen = QPen(QColor(34, 128, 224, 210), 1.4, Qt.PenStyle.SolidLine)
                elif cand.enabled:
                    if is_hover:
                        fill = QColor(255, 196, 24, 150)
                        pen = QPen(QColor(235, 160, 0, 245), 2.2, Qt.PenStyle.SolidLine)
                    else:
                        fill = QColor(28, 190, 92, 115)
                        pen = QPen(QColor(20, 155, 72, 230), 1.8, Qt.PenStyle.SolidLine)
                else:
                    if is_hover:
                        fill = QColor(220, 90, 75, 125)
                        pen = QPen(QColor(210, 68, 56, 235), 2.0, Qt.PenStyle.DashLine)
                    else:
                        fill = QColor(165, 78, 78, 70)
                        pen = QPen(QColor(150, 68, 68, 190), 1.5, Qt.PenStyle.DashLine)

                painter.setPen(pen)
                painter.setBrush(QBrush(fill))
                painter.drawPolygon(poly)

                if is_hover:
                    st = "активен (клик — отключить)" if cand.enabled else "отключён (клик — включить)"
                    hover_tip = (mx, my - 14.0, f"{cand.label()} · {st}")

            if hover_tip is not None:
                tx, ty, text = hover_tip
                tip_font = QFont()
                tip_font.setPixelSize(11)
                painter.setFont(tip_font)
                fm = painter.fontMetrics()
                tw = fm.horizontalAdvance(text) + 14
                th = fm.height() + 8
                rx = max(8.0, min(float(self.width()) - tw - 8.0, tx - 0.5 * tw))
                ry = max(8.0, ty - th)
                rect = QRectF(rx, ry, tw, th)
                bg = QColor(theme.bg_panel)
                bg.setAlpha(235)
                painter.setPen(QPen(QColor(theme.border), 1.0))
                painter.setBrush(QBrush(bg))
                painter.drawRoundedRect(rect, 4.0, 4.0)
                painter.setPen(QPen(QColor(theme.text)))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        finally:
            painter.restore()
