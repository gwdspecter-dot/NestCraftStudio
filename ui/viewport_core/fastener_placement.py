"""Превью 3D-крепежа, визуализация стыков и фиксация крепежа/схем в модели."""

from __future__ import annotations

import numpy as np
from OpenGL.GL import GL_DEPTH_TEST, glDisable, glEnable
from app.undo import PlaceJointFastenerCommand
from domain.joint import (
    JointRecord,
    SINGLE_FASTENER_PRESET_ID,
    build_fastener_preview_cylinders,
    build_scheme_joint_commit,
    capture_hinge_assoc,
    compute_joint_record_points,
    explain_empty_scheme_on_joint,
    get_fastener_preset,
    hole_joint_uid,
    is_single_joint_record,
    make_corner_bracket_holes,
    make_double_minifix_holes,
    make_hinge_holes,
    make_joint_eccentric_cam_hole,
    make_joint_holes,
    project_ray_on_joint_axis,
    resolve_fastener,
    single_joint_edge_margin,
    tag_joint_hole,
)
from models.panel import bind_scene_blocks, ensure_root_block


class ViewportFastenerPlacementMixin:
    """Превью 3D-крепежа, визуализация стыков и фиксация крепежа/схем в модели."""

    def _draw_fastener_preview_parts(
        self,
        joint,
        world_pt,
        *,
        diameter: float,
        depth: float,
        color: tuple[float, float, float],
        fastener_id: str = "",
        face_diameter: float | None = None,
        face_depth: float | None = None,
        edge_diameter: float | None = None,
        edge_depth: float | None = None,
        butt_edge_depth: float | None = None,
        cam_diameter: float | None = None,
        cam_depth: float | None = None,
        cam_offset_x: float | None = None,
        cam_side: int | None = None,
        shelf_pin_offset_y: float | None = None,
        hinge_params: dict | None = None,
        corner_bracket_params: dict | None = None,
        double_minifix_params: dict | None = None,
    ) -> bool:
        """Отрисовывает реальную многокомпонентную 3D-геометрию крепежа в точке стыка.

        Показывает ступенчатый конфирмат (пласть ØD1×t + торец ØD2×H1), эксцентриковую
        стяжку (шпилька ØD1×H1 + шток ØD×H + чашка ØD2×H2 на X), VB20 без торцевого
        отверстия, шкант (пласть ØD×H1 + торец ØD×H2 либо торец-торец 0,5 H),
        полкодержатель (отверстие ØD×H со смещением Y + буртик + опорный штифт),
        уголок (Крыло 1 + Крыло 2 с разным цветом для наглядного переворота по R),
        двухстороннюю стяжку (шток в торцах/перегородке + две чашки) или
        петлю 90°/180° (чашка ØD×H + винты чашки ØD1×H1 + ответная планка ØD2×H2/ØD3×H3).
        Отключённые через 0 отверстия не рисуются.
        """
        cyls = build_fastener_preview_cylinders(
            joint,
            world_pt,
            diameter=float(diameter),
            depth=float(depth),
            fastener_id=fastener_id or None,
            face_diameter=face_diameter,
            face_depth=face_depth,
            edge_diameter=edge_diameter,
            edge_depth=edge_depth,
            butt_edge_depth=butt_edge_depth,
            cam_diameter=cam_diameter,
            cam_depth=cam_depth,
            cam_offset_x=cam_offset_x,
            cam_side=cam_side,
            shelf_pin_offset_y=shelf_pin_offset_y,
            hinge_params=hinge_params,
            corner_bracket_params=corner_bracket_params,
            double_minifix_params=double_minifix_params,
        )
        if not cyls:
            return False
        is_aux = float(color[2]) > float(color[0])
        for cyl in cyls:
            part = str(cyl.get("part") or "edge")
            if part == "cup":
                part_color = (0.24, 0.88, 1.0) if is_aux else (1.0, 0.72, 0.14)
                segs = 28
                width = 2.4
            elif part == "cup_screw":
                part_color = (0.30, 0.82, 1.0) if is_aux else (1.0, 0.56, 0.12)
                segs = 14
                width = 1.8
            elif part == "plate":
                part_color = (0.38, 0.94, 0.98) if is_aux else (0.22, 0.86, 1.0)
                segs = 14
                width = 2.0
            elif part == "bracket_wing1":
                part_color = (0.24, 0.84, 1.0) if is_aux else (1.0, 0.64, 0.14)
                segs = 16
                width = 2.2
            elif part == "bracket_wing2":
                part_color = (0.42, 0.96, 0.88) if is_aux else (0.22, 0.88, 1.0)
                segs = 16
                width = 2.2
            elif part == "double_rod":
                part_color = (0.26, 0.88, 1.0) if is_aux else (0.22, 0.86, 1.0)
                segs = 20
                width = 2.2
            elif part in ("cam", "collar"):
                part_color = (0.28, 0.94, 0.98) if is_aux else (1.0, 0.86, 0.14)
                segs = 24
                width = 2.2
            elif part == "pin_support":
                part_color = (0.25, 0.82, 1.0) if is_aux else (1.0, 0.62, 0.12)
                segs = 20
                width = 2.0
            elif part == "face":
                part_color = (0.35, 0.84, 1.0) if is_aux else (1.0, 0.72, 0.16)
                segs = 20
                width = 2.0
            else:
                part_color = color
                segs = 20
                width = 2.0
            start = cyl["start"]
            self._draw_cylinder_wire(
                float(start[0]),
                float(start[1]),
                float(start[2]),
                float(cyl["radius"]),
                float(cyl["length"]),
                str(cyl.get("axis") or joint.drill_axis),
                segs=segs,
                color=part_color,
                axis_vec=cyl["axis_vec"],
                u_vec=cyl["u_vec"],
                v_vec=cyl["v_vec"],
                width=width,
            )
        return True

    def _draw_joint_and_preview(self):
        j = self.fastener_joint
        if j is None:
            return
        glDisable(GL_DEPTH_TEST)

        p0 = j.origin + j.t_min * j.slide_dir + 0.5 * (j.s_min + j.s_max) * j.slide_dir2
        p1 = j.origin + j.t_max * j.slide_dir + 0.5 * (j.s_min + j.s_max) * j.slide_dir2
        self._draw_lines(
            np.asarray([p0, p1], dtype=np.float32),
            (0.1, 0.75, 0.3), 3.0,
        )

        if self.fastener_scheme is not None and self.fastener_scheme_placements:
            cb_side = int(getattr(self, "_corner_bracket_side", 0) or 0)
            cb_swap = bool(getattr(self, "_corner_bracket_swap", False))
            dm_side = int(getattr(self, "_double_minifix_cam_side", 0) or 0)
            for pl in self.fastener_scheme_placements:
                color = (0.15, 0.72, 1.0) if pl.role == "aux" else (1.0, 0.55, 0.05)
                pl_cb = getattr(pl, "corner_bracket_params", None)
                if isinstance(pl_cb, dict) and pl_cb:
                    pl_cb = dict(pl_cb)
                    if cb_side != 0:
                        pl_cb["bracket_side"] = cb_side
                    if cb_swap:
                        pl_cb["swap_wings"] = True
                pl_dm = getattr(pl, "double_minifix_params", None)
                if isinstance(pl_dm, dict) and pl_dm:
                    pl_dm = dict(pl_dm)
                    if dm_side != 0:
                        pl_dm["cam_side"] = dm_side
                self._draw_fastener_preview_parts(
                    j,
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
                    cam_side=dm_side if dm_side != 0 else None,
                    shelf_pin_offset_y=getattr(pl, "shelf_pin_offset_y", None),
                    hinge_params=getattr(pl, "hinge_params", None),
                    corner_bracket_params=pl_cb,
                    double_minifix_params=pl_dm,
                )
            glEnable(GL_DEPTH_TEST)
            return

        pts = self.fastener_preview_points
        if not pts and self.fastener_preview is not None:
            pts = [self.fastener_preview]
        if pts:
            color = (1.0, 0.55, 0.05)
            preset = get_fastener_preset(self.fastener_preset_id) or {}
            fastener_id = str(preset.get("fastener_id") or "")
            custom = getattr(self, "_last_fastener_params", None)
            use_custom = isinstance(custom, dict) and not str(self.fastener_preset_id).startswith("dowel")
            face_dia: float | None = None
            face_dep: float | None = None
            edge_dia: float | None = None
            edge_dep: float | None = None
            butt_dep: float | None = None
            cam_dia: float | None = None
            cam_dep: float | None = None
            cam_x: float | None = None
            shelf_pin_y: float | None = None
            hinge_p: dict | None = None
            cb_p: dict | None = None
            dm_p: dict | None = None
            if use_custom and custom is not None:
                if custom.get("fastener_id"):
                    fastener_id = str(custom["fastener_id"])
                if custom.get("drill_face_diameter") is not None:
                    face_dia = max(0.0, float(custom["drill_face_diameter"]))
                elif custom.get("d1") is not None:
                    face_dia = max(0.0, float(custom["d1"]))
                if custom.get("drill_face_depth") is not None:
                    face_dep = max(0.0, float(custom["drill_face_depth"]))
                if custom.get("drill_edge_diameter") is not None:
                    edge_dia = max(0.0, float(custom["drill_edge_diameter"]))
                elif custom.get("d2") is not None:
                    edge_dia = max(0.0, float(custom["d2"]))
                if custom.get("drill_edge_depth") is not None:
                    edge_dep = max(0.0, float(custom["drill_edge_depth"]))
                elif custom.get("depth") is not None:
                    edge_dep = max(0.0, float(custom["depth"]))
                if custom.get("drill_butt_depth") is not None:
                    butt_dep = max(0.0, float(custom["drill_butt_depth"]))
                if custom.get("cam_diameter") is not None and float(custom["cam_diameter"]) > 0:
                    cam_dia = float(custom["cam_diameter"])
                if custom.get("cam_depth") is not None and float(custom["cam_depth"]) > 0:
                    cam_dep = float(custom["cam_depth"])
                if custom.get("cam_offset_x") is not None and float(custom["cam_offset_x"]) > 0:
                    cam_x = float(custom["cam_offset_x"])
                if custom.get("shelf_pin_offset_y") is not None:
                    shelf_pin_y = float(custom["shelf_pin_offset_y"])
                if isinstance(custom.get("hinge_params"), dict):
                    hinge_p = dict(custom["hinge_params"])
                if isinstance(custom.get("corner_bracket_params"), dict):
                    cb_p = dict(custom["corner_bracket_params"])
                    cb_side = int(getattr(self, "_corner_bracket_side", 0) or 0)
                    cb_swap = bool(getattr(self, "_corner_bracket_swap", False))
                    if cb_side != 0:
                        cb_p["bracket_side"] = cb_side
                    if cb_swap:
                        cb_p["swap_wings"] = True
                if isinstance(custom.get("double_minifix_params"), dict):
                    dm_p = dict(custom["double_minifix_params"])
                    dm_side = int(getattr(self, "_double_minifix_cam_side", 0) or 0)
                    if dm_side != 0:
                        dm_p["cam_side"] = dm_side
            for c in pts:
                self._draw_fastener_preview_parts(
                    j,
                    c,
                    diameter=float(self.fastener_diameter),
                    depth=float(self.fastener_depth),
                    color=color,
                    fastener_id=fastener_id,
                    face_diameter=face_dia,
                    face_depth=face_dep,
                    edge_diameter=edge_dia,
                    edge_depth=edge_dep,
                    butt_edge_depth=butt_dep,
                    cam_diameter=cam_dia,
                    cam_depth=cam_dep,
                    cam_offset_x=cam_x,
                    cam_side=int(getattr(self, "_double_minifix_cam_side", 0) or 0) or None,
                    shelf_pin_offset_y=shelf_pin_y,
                    hinge_params=hinge_p,
                    corner_bracket_params=cb_p,
                    double_minifix_params=dm_p,
                )

        glEnable(GL_DEPTH_TEST)

    def _draw_joint_drag_preview(self) -> None:
        """Отрисовка линии стыка и текущего положения перетаскиваемого крепежа стыка."""
        st = self._joint_drag_state
        if not st:
            return
        j = st.get("joint")
        pt = st.get("current_pt")
        if j is None or pt is None:
            return
        glDisable(GL_DEPTH_TEST)
        try:
            mid_s = 0.5 * (float(j.s_min) + float(j.s_max))
            p0 = j.origin + j.t_min * j.slide_dir + mid_s * j.slide_dir2
            p1 = j.origin + j.t_max * j.slide_dir + mid_s * j.slide_dir2
            self._draw_lines(
                np.asarray([p0, p1], dtype=np.float32),
                (0.1, 0.75, 0.3),
                3.0,
            )
            color = (0.15, 0.72, 0.98) if st.get("role") == "aux" else (1.0, 0.55, 0.05)
            self._draw_fastener_preview_parts(
                j,
                pt,
                diameter=float(st.get("diameter", 7.0)),
                depth=float(st.get("depth", 42.0)),
                color=color,
                fastener_id=str(st.get("fastener_id") or ""),
                face_diameter=st.get("face_diameter"),
                face_depth=st.get("face_depth"),
                edge_diameter=st.get("edge_diameter"),
                edge_depth=st.get("edge_depth"),
                butt_edge_depth=st.get("butt_edge_depth"),
                cam_diameter=st.get("cam_diameter"),
                cam_depth=st.get("cam_depth"),
                cam_offset_x=st.get("cam_offset_x"),
                cam_side=st.get("cam_side"),
                shelf_pin_offset_y=st.get("shelf_pin_offset_y"),
                hinge_params=st.get("hinge_params"),
                corner_bracket_params=st.get("corner_bracket_params"),
                double_minifix_params=st.get("double_minifix_params"),
            )
        finally:
            glEnable(GL_DEPTH_TEST)

    def _update_fastener_preview(self, mx: int, my: int):
        if not self.fastener_mode or self.fastener_joint is None:
            return
        if self.fastener_scheme is not None:
            # В режиме схемы стыка позиции крепежа параметрические — мышью не сдвигаем
            return
        j = self.fastener_joint
        self._sync_viewport_matrices()
        origin, direction = self._mouse_ray(mx, my)
        eff_margin = (
            single_joint_edge_margin(self.fastener_diameter, self.fastener_margin)
            if self.fastener_single_mode
            else float(self.fastener_margin)
        )
        t_pos, pt = project_ray_on_joint_axis(
            j,
            origin,
            direction,
            margin=eff_margin,
            diameter=self.fastener_diameter,
        )
        self.fastener_preview = pt
        if self.fastener_single_mode:
            self.fastener_preview_points = [pt]
            from_start = max(0.0, float(t_pos) - float(j.t_min))
            from_end = max(0.0, float(j.t_max) - float(t_pos))
            self.fastener_message.emit(
                f"Одиночный крепёж по стыку: {from_start:.1f} мм от начала / "
                f"{from_end:.1f} мм от конца | ЛКМ — поставить, Esc — выход"
            )
        else:
            self._refresh_fastener_preview_points(center_t=t_pos)
        self.update()

    def _place_scheme_at_preview(self) -> bool:
        """Подтверждает установку активной схемы стыка и остаётся в режиме выбора следующих панелей."""
        if not self.fastener_mode or self.fastener_joint is None or self.fastener_scheme is None:
            return False
        j = self.fastener_joint
        sch = self.fastener_scheme

        bind_scene_blocks(self.blocks)
        block_a = getattr(j.panel_a, "_block", None)
        block_b = getattr(j.panel_b, "_block", None)
        if block_a is None or block_b is None:
            for b in self.blocks:
                if block_a is None and j.panel_a in b.panels:
                    block_a = b
                if block_b is None and j.panel_b in b.panels:
                    block_b = b

        pa_uid = str(getattr(j.panel_a, "uid", "") or "")
        pb_uid = str(getattr(j.panel_b, "uid", "") or "")

        existing_uid = ""
        existing_block = None
        if pa_uid and pb_uid:
            for b in self.blocks:
                for existing in getattr(b, "joints", None) or []:
                    ea = str(getattr(existing, "panel_a_uid", ""))
                    eb = str(getattr(existing, "panel_b_uid", ""))
                    if {ea, eb} == {pa_uid, pb_uid} and not is_single_joint_record(existing):
                        existing_uid = str(getattr(existing, "uid", ""))
                        existing_block = b
                        break
                if existing_block is not None:
                    break

        if existing_block is not None:
            target_block = existing_block
        elif (
            block_a is not None
            and block_a is block_b
            and not getattr(block_a, "is_root", False)
        ):
            target_block = block_a
        else:
            target_block = ensure_root_block(self.blocks, name=getattr(self, "title", "Изделие"))
            bind_scene_blocks(self.blocks)

        cb_side = int(getattr(self, "_corner_bracket_side", 0) or 0)
        cb_swap = bool(getattr(self, "_corner_bracket_swap", False))
        dm_side = int(getattr(self, "_double_minifix_cam_side", 0) or 0)
        joint_record, placements, holes_a, holes_b, joint_issues = build_scheme_joint_commit(
            j,
            sch,
            existing_uid=existing_uid,
            bracket_side=cb_side if cb_side != 0 else None,
            swap_wings=True if cb_swap else None,
            cam_side=dm_side if dm_side != 0 else None,
        )
        if joint_record is None or not placements:
            self.fastener_message.emit(explain_empty_scheme_on_joint(j, sch))
            return False

        part_p = getattr(j, "partition_panel", None)
        n_main = sum(1 for pl in placements if pl.role == "main")
        n_aux = sum(1 for pl in placements if pl.role == "aux")
        counts_txt = f"{n_main} осн. + {n_aux} доп." if n_aux else f"{n_main} осн."
        cmd = PlaceJointFastenerCommand(
            j.panel_a, list(j.panel_a.holes), holes_a,
            j.panel_b, list(j.panel_b.holes), holes_b,
            f"Схема стыка «{sch.name}» ({counts_txt})",
            block=target_block,
            joint_record=joint_record,
            panel_c=part_p,
            holes_c_old=list(part_p.holes) if part_p is not None else None,
        )
        self.undo_stack.push(cmd, execute=True)
        self.scene_structure_changed.emit()

        if joint_issues:
            warn_txt = "; ".join(iss.format_line() for iss in joint_issues)
            done_msg = (
                f"Поставлен стык «{sch.name}» ({counts_txt}) | {warn_txt} — "
                "выберите следующую пару панелей (1/2) или Esc для выхода"
            )
        else:
            done_msg = (
                f"Поставлен стык «{sch.name}» ({counts_txt}) — "
                "выберите следующую пару панелей (1/2) или Esc для выхода"
            )
        self._continue_scheme_pick_mode(done_msg)
        return True

    def _place_fastener_at_preview(self) -> bool:
        if not self.fastener_mode or self.fastener_joint is None:
            return False
        if self.fastener_scheme is not None:
            return self._place_scheme_at_preview()
        j = self.fastener_joint
        pts = self.fastener_preview_points
        if not pts and self.fastener_preview is not None:
            pts = [self.fastener_preview]
        if not pts:
            return False

        bind_scene_blocks(self.blocks)
        block_a = getattr(j.panel_a, "_block", None)
        block_b = getattr(j.panel_b, "_block", None)
        if block_a is None or block_b is None:
            for b in self.blocks:
                if block_a is None and j.panel_a in b.panels:
                    block_a = b
                if block_b is None and j.panel_b in b.panels:
                    block_b = b

        is_single = bool(self.fastener_single_mode)
        preset_id = (
            SINGLE_FASTENER_PRESET_ID
            if is_single
            else (getattr(self, "fastener_preset_id", "") or "confirmat_3")
        )
        preset = get_fastener_preset(preset_id)
        fastener_id = str(preset.get("fastener_id") or "") if preset else ""

        pt_main = np.asarray(pts[0], dtype=float)
        rel_main = pt_main - np.asarray(j.origin, dtype=float)
        t_pos = float(np.dot(rel_main, np.asarray(j.slide_dir, dtype=float)))
        mid_t = 0.5 * (float(j.t_min) + float(j.t_max))
        center_offset = t_pos - mid_t
        position_t = t_pos - float(j.t_min)

        pa_uid = str(getattr(j.panel_a, "uid", "") or "")
        pb_uid = str(getattr(j.panel_b, "uid", "") or "")

        # В одиночном режиме проверяем защиту от случайного двойного клика в ту же точку,
        # но НЕ перезаписываем существующие одиночные крепежи — на стыке их может быть несколько.
        if is_single and pa_uid and pb_uid:
            min_sep = max(2.0, float(self.fastener_diameter) * 0.6)
            for b in self.blocks:
                for existing in getattr(b, "joints", None) or []:
                    ea = str(getattr(existing, "panel_a_uid", ""))
                    eb = str(getattr(existing, "panel_b_uid", ""))
                    if {ea, eb} != {pa_uid, pb_uid} or not is_single_joint_record(existing):
                        continue
                    ex_pts = compute_joint_record_points(j, existing)
                    for ept in ex_pts:
                        if float(np.linalg.norm(np.asarray(ept, dtype=float) - pt_main)) < min_sep:
                            self.fastener_message.emit(
                                "В этой точке уже стоит крепёж — сдвиньте вдоль стыка (Esc — выход)"
                            )
                            return False

        existing_uid = ""
        existing_block = None
        if not is_single and pa_uid and pb_uid:
            for b in self.blocks:
                for existing in getattr(b, "joints", None) or []:
                    ea = str(getattr(existing, "panel_a_uid", ""))
                    eb = str(getattr(existing, "panel_b_uid", ""))
                    if {ea, eb} == {pa_uid, pb_uid} and not is_single_joint_record(existing):
                        existing_uid = str(getattr(existing, "uid", ""))
                        existing_block = b
                        break
                if existing_block is not None:
                    break

        if existing_block is not None:
            target_block = existing_block
        elif (
            block_a is not None
            and block_a is block_b
            and not getattr(block_a, "is_root", False)
        ):
            target_block = block_a
        else:
            target_block = ensure_root_block(self.blocks, name=getattr(self, "title", "Изделие"))
            bind_scene_blocks(self.blocks)

        custom = getattr(self, "_last_fastener_params", None)
        use_custom = isinstance(custom, dict) and not str(preset_id).startswith("dowel")
        face_dia: float | None = None
        face_dep: float | None = None
        edge_dia: float | None = None
        edge_dep: float | None = None
        butt_dep: float | None = None
        cam_dia: float | None = None
        cam_dep: float | None = None
        cam_x: float | None = None
        shelf_pin_y: float | None = None
        hinge_p: dict | None = None
        eff_margin = (
            single_joint_edge_margin(self.fastener_diameter, self.fastener_margin)
            if is_single
            else float(self.fastener_margin)
        )
        record_params: dict = {
            "diameter": float(self.fastener_diameter),
            "depth": float(self.fastener_depth),
            "margin": float(eff_margin),
            "count": 1 if is_single else int(self.fastener_count),
            "pitch": None if is_single else (float(self.fastener_pitch) if self.fastener_pitch is not None else None),
            "center_offset": round(float(center_offset), 2),
        }
        if is_single:
            record_params["single"] = True
            record_params["position_t"] = round(float(position_t), 2)
        if use_custom and custom is not None:
            raw_face_dia = custom.get("drill_face_diameter")
            if raw_face_dia is None:
                raw_face_dia = custom.get("d1", self.fastener_diameter)
            face_dia = max(0.0, float(raw_face_dia))
            raw_edge_dia = custom.get("drill_edge_diameter")
            if raw_edge_dia is None:
                raw_edge_dia = custom.get("d2", 5.0)
            edge_dia = max(0.0, float(raw_edge_dia))
            raw_edge_dep = custom.get("drill_edge_depth")
            if raw_edge_dep is None:
                raw_edge_dep = custom.get("depth", self.fastener_depth)
            edge_dep = max(0.0, float(raw_edge_dep))
            raw_face_dep = custom.get("drill_face_depth")
            if raw_face_dep is not None:
                face_dep = max(0.0, float(raw_face_dep))
            raw_butt_dep = custom.get("drill_butt_depth")
            if raw_butt_dep is not None:
                butt_dep = max(0.0, float(raw_butt_dep))
            raw_cam_dia = custom.get("cam_diameter")
            raw_cam_dep = custom.get("cam_depth")
            raw_cam_x = custom.get("cam_offset_x")
            if raw_cam_dia is not None and float(raw_cam_dia) > 0:
                cam_dia = float(raw_cam_dia)
            if raw_cam_dep is not None and float(raw_cam_dep) > 0:
                cam_dep = float(raw_cam_dep)
            if raw_cam_x is not None and float(raw_cam_x) > 0:
                cam_x = float(raw_cam_x)
            if custom.get("shelf_pin_offset_y") is not None:
                shelf_pin_y = float(custom["shelf_pin_offset_y"])
            if isinstance(custom.get("hinge_params"), dict):
                hinge_p = dict(custom["hinge_params"])
            cb_p: dict | None = None
            if isinstance(custom.get("corner_bracket_params"), dict):
                cb_p = dict(custom["corner_bracket_params"])
                cb_side = int(getattr(self, "_corner_bracket_side", 0) or 0)
                cb_swap = bool(getattr(self, "_corner_bracket_swap", False))
                if cb_side != 0:
                    cb_p["bracket_side"] = cb_side
                if cb_swap:
                    cb_p["swap_wings"] = True
            dm_p: dict | None = None
            if isinstance(custom.get("double_minifix_params"), dict):
                dm_p = dict(custom["double_minifix_params"])
                dm_side = int(getattr(self, "_double_minifix_cam_side", 0) or 0)
                if dm_side != 0:
                    dm_p["cam_side"] = dm_side
            record_params.update(
                {
                    "d1": face_dia,
                    "d2": float(custom.get("d2", edge_dia)),
                    "h": float(custom.get("h", 50.0)),
                    "h1": float(custom.get("h1", 0.0)),
                    "drill_face_diameter": face_dia,
                    "drill_edge_diameter": edge_dia,
                    "drill_edge_depth": edge_dep,
                    "custom_name": str(custom.get("name") or ""),
                }
            )
            if custom.get("type"):
                record_params["fastener_type"] = str(custom.get("type"))
            if custom.get("fastener_id"):
                fastener_id = str(custom["fastener_id"])
            if face_dep is not None:
                record_params["drill_face_depth"] = face_dep
            if butt_dep is not None:
                record_params["drill_butt_depth"] = butt_dep
            if cam_dia is not None:
                record_params["cam_diameter"] = cam_dia
            if cam_dep is not None:
                record_params["cam_depth"] = cam_dep
            if cam_x is not None:
                record_params["cam_offset_x"] = cam_x
            ecc_side_val = int(getattr(self, "_double_minifix_cam_side", 0) or 0)
            if cam_dia is not None and cam_dep is not None and cam_x is not None and ecc_side_val != 0:
                record_params["cam_side"] = 1 if ecc_side_val > 0 else -1
            if shelf_pin_y is not None:
                record_params["shelf_pin_offset_y"] = shelf_pin_y
            if hinge_p is not None:
                record_params["fastener_type"] = "hinge"
                record_params["hinge_params"] = dict(hinge_p)
                if j.hinge_frame is not None:
                    record_params["facade_side"] = str(j.hinge_frame.facade_side)
                    record_params["hinge_mode"] = str(j.hinge_frame.mode)
                    assoc_snap = capture_hinge_assoc(j)
                    if assoc_snap is not None:
                        record_params["hinge_assoc"] = assoc_snap
            if cb_p is not None:
                record_params["fastener_type"] = "corner_bracket"
                record_params["corner_bracket_params"] = dict(cb_p)
                if cb_p.get("bracket_side"):
                    record_params["bracket_side"] = int(cb_p["bracket_side"])
                if cb_p.get("swap_wings"):
                    record_params["swap_wings"] = True
            if dm_p is not None:
                record_params["fastener_type"] = "double_minifix"
                record_params["double_minifix_params"] = dict(dm_p)
                if dm_p.get("cam_side"):
                    record_params["cam_side"] = int(dm_p["cam_side"])
                part_panel = getattr(j, "partition_panel", None)
                if part_panel is not None and str(getattr(part_panel, "uid", "") or "").strip():
                    record_params["partition_panel_uid"] = str(part_panel.uid).strip()
            if custom.get("edge_offset_y") is not None:
                record_params["edge_offset_y"] = float(custom["edge_offset_y"])
            if custom.get("face_offset_a") is not None:
                record_params["face_offset_a"] = float(custom["face_offset_a"])
            custom_article = str(custom.get("article") or custom.get("sku") or "").strip()
            if custom_article:
                record_params["article"] = custom_article
        else:
            cb_p = None
            dm_p = None
        if is_single and not str(record_params.get("article") or "").strip() and fastener_id:
            fst_obj = resolve_fastener(fastener_id=fastener_id)
            if fst_obj is not None and getattr(fst_obj, "sku", ""):
                record_params["article"] = str(fst_obj.sku).strip()

        joint_record = JointRecord(
            uid=existing_uid,
            panel_a_uid=pa_uid,
            panel_b_uid=pb_uid,
            preset_id=preset_id,
            fastener_id=fastener_id,
            params=record_params,
        )

        part_p = getattr(j, "partition_panel", None)
        holes_a = [
            h for h in j.panel_a.holes
            if not (existing_uid and hole_joint_uid(h) == existing_uid)
        ]
        holes_b = [
            h for h in j.panel_b.holes
            if not (existing_uid and hole_joint_uid(h) == existing_uid)
        ]
        holes_c_old = list(part_p.holes) if part_p is not None else None
        holes_c = [
            h for h in (part_p.holes if part_p is not None else [])
            if not (existing_uid and hole_joint_uid(h) == existing_uid)
        ]
        joint_issues = []
        for pt in pts:
            if hinge_p is not None and j.hinge_frame is not None:
                ha_list, hb_list = make_hinge_holes(
                    j, pt, hinge_p, issues=joint_issues
                )
                for h_item in ha_list:
                    holes_a.append(tag_joint_hole(h_item, joint_record.uid))
                for h_item in hb_list:
                    holes_b.append(tag_joint_hole(h_item, joint_record.uid))
                continue
            if cb_p is not None:
                ha_list, hb_list = make_corner_bracket_holes(
                    j, pt, cb_p, issues=joint_issues
                )
                for h_item in ha_list:
                    holes_a.append(tag_joint_hole(h_item, joint_record.uid))
                for h_item in hb_list:
                    holes_b.append(tag_joint_hole(h_item, joint_record.uid))
                continue
            if dm_p is not None:
                ha_list, hb_list, hp_list = make_double_minifix_holes(
                    j, pt, dm_p, issues=joint_issues
                )
                for h_item in ha_list:
                    holes_a.append(tag_joint_hole(h_item, joint_record.uid))
                for h_item in hb_list:
                    holes_b.append(tag_joint_hole(h_item, joint_record.uid))
                if part_p is not None:
                    for h_item in hp_list:
                        holes_c.append(tag_joint_hole(h_item, joint_record.uid))
                continue
            ha, hb = make_joint_holes(
                j, pt,
                self.fastener_diameter, self.fastener_depth,
                fastener_id=fastener_id or None,
                issues=joint_issues,
                face_diameter=face_dia,
                face_depth=face_dep,
                edge_diameter=edge_dia,
                edge_depth=edge_dep,
                butt_edge_depth=butt_dep,
                shelf_pin_offset_y=shelf_pin_y,
            )
            if ha is not None:
                holes_a.append(tag_joint_hole(ha, joint_record.uid))
            if hb is not None:
                holes_b.append(tag_joint_hole(hb, joint_record.uid))
            if cam_dia is not None and cam_dep is not None and cam_x is not None:
                ecc_side_arg = int(getattr(self, "_double_minifix_cam_side", 0) or 0) or None
                cam_side, cam_hole = make_joint_eccentric_cam_hole(
                    j, pt,
                    cam_diameter=cam_dia,
                    cam_depth=cam_dep,
                    cam_offset_x=cam_x,
                    cam_side=ecc_side_arg,
                )
                if cam_hole is not None:
                    tagged_cam = tag_joint_hole(cam_hole, joint_record.uid)
                    if cam_side == "a":
                        holes_a.append(tagged_cam)
                    elif cam_side == "b":
                        holes_b.append(tagged_cam)
        n = len(pts)
        if hinge_p is not None:
            h_name = str(record_params.get("custom_name") or "Петля")
            cmd_desc = (
                f"Петля «{h_name}» на стыке ({position_t:.0f} мм)"
                if is_single
                else f"Петли ×{n} «{h_name}» на стыке"
            )
        else:
            cmd_desc = (
                f"Одиночный крепёж Ø{self.fastener_diameter:g} на стыке ({position_t:.0f} мм)"
                if is_single
                else f"Крепёж ×{n} Ø{self.fastener_diameter:.0f} на стыке"
            )
        cmd = PlaceJointFastenerCommand(
            j.panel_a, list(j.panel_a.holes), holes_a,
            j.panel_b, list(j.panel_b.holes), holes_b,
            cmd_desc,
            block=target_block,
            joint_record=joint_record,
            panel_c=part_p,
            holes_c_old=holes_c_old,
            holes_c_new=holes_c if part_p is not None else None,
        )
        self.undo_stack.push(cmd, execute=True)
        self.scene_structure_changed.emit()
        if joint_issues:
            warn_txt = "; ".join(iss.format_line() for iss in joint_issues)
            self.fastener_message.emit(
                f"Поставлено крепежей: {n} (Ø{self.fastener_diameter:g}) | {warn_txt}"
            )
        elif hinge_p is not None and is_single:
            self.fastener_message.emit(
                f"Поставлена петля ({position_t:.1f} мм от начала) — "
                "кликните следующую точку, R — поменять сторону, Esc — выход"
            )
        elif is_single:
            self.fastener_message.emit(
                f"Поставлен крепёж Ø{self.fastener_diameter:g} ({position_t:.1f} мм от начала) — "
                "кликните следующую точку на стыке или Esc для выхода"
            )
        else:
            self.fastener_message.emit(f"Поставлено крепежей: {n} (Ø{self.fastener_diameter:.0f})")
        self.update()
        return True
