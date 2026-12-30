"""Сборочный блок (`Block`), параметрический корпус (`ParametricCabinet`) и утилиты позиций."""

from __future__ import annotations

import re
from typing import Optional

from models import hooks as _hooks
from models.panel_core import Panel, new_uid, parse_hole_axis


def normalize_drawing_view_angles(raw: object) -> Optional[tuple[float, float]]:
    """Нормализует сохранённый ракурс чертежа `(rot_x_deg, rot_y_deg)` или возвращает `None`."""
    if raw is None:
        return None
    if isinstance(raw, (list, tuple)) and len(raw) >= 2:
        try:
            return (float(raw[0]), float(raw[1]))
        except (TypeError, ValueError):
            return None
    if isinstance(raw, dict) and "rot_x" in raw and "rot_y" in raw:
        try:
            return (float(raw["rot_x"]), float(raw["rot_y"]))
        except (TypeError, ValueError):
            return None
    return None


class Block:
    """Базовый сборочный блок."""

    def __init__(
        self,
        name: str,
        pos_num: str = "",
        code: str = "",
        uid: str = "",
        joints: list | None = None,
        assoc_refs: list | None = None,
        is_assembly: bool = True,
        is_root: bool = False,
        parent_uid: str = "",
        drawing_view_angles: Optional[tuple[float, float]] = None,
    ):
        self.uid = str(uid).strip() if uid else new_uid()
        self.name = name
        self.pos_num = pos_num
        self.code = code
        self.panels: list[Panel] = []
        self.joints: list = list(joints) if joints else []
        self.assoc_refs: list = list(assoc_refs) if assoc_refs else []
        self.selected = False
        self.is_assembly = bool(is_assembly)
        self.is_root = bool(is_root)
        self.parent_uid: str = str(parent_uid or "").strip()
        self.drawing_view_angles: Optional[tuple[float, float]] = normalize_drawing_view_angles(
            drawing_view_angles
        )
        self._scene_blocks: list | None = None

    def add_panel(self, panel: Panel):
        panel._block = self
        self.panels.append(panel)

    def get_panel_by_uid(self, uid: str) -> Optional[Panel]:
        target = str(uid or "").strip()
        if not target:
            return None
        for p in self.panels:
            if str(getattr(p, "uid", "")) == target:
                return p
        return None

    def get_joint_by_uid(self, uid: str):
        target = str(uid or "").strip()
        if not target:
            return None
        for jr in self.joints:
            if str(getattr(jr, "uid", "")) == target:
                return jr
        return None

    def add_joint(self, record, *, apply: bool = True):
        rec = _hooks.coerce_joint_record(record)
        for i, existing in enumerate(self.joints):
            if str(getattr(existing, "uid", "")) == rec.uid:
                self.joints[i] = rec
                break
        else:
            self.joints.append(rec)
        if apply:
            _hooks.apply_block_joints(self)
        return rec

    def remove_joint(self, uid: str, *, apply: bool = True) -> bool:
        target = str(uid or "").strip()
        if not target:
            return False
        before = len(self.joints)
        self.joints = [jr for jr in self.joints if str(getattr(jr, "uid", "")) != target]
        removed = len(self.joints) < before
        if removed and apply:
            _hooks.apply_block_joints(self)
        return removed

    def get_assoc_by_uid(self, uid: str):
        target = str(uid or "").strip()
        if not target:
            return None
        for ref in getattr(self, "assoc_refs", []) or []:
            if str(getattr(ref, "uid", "")) == target:
                return ref
        return None

    def add_assoc_ref(self, record, *, apply: bool = True):
        rec = _hooks.coerce_assoc_record(record)
        refs = list(getattr(self, "assoc_refs", []) or [])
        for i, existing in enumerate(refs):
            if str(getattr(existing, "uid", "")) == rec.uid:
                refs[i] = rec
                break
        else:
            refs.append(rec)
        self.assoc_refs = refs
        if apply:
            _hooks.apply_block_assoc_refs(self)
        return rec

    def remove_assoc_ref(self, uid: str, *, apply: bool = True) -> bool:
        target = str(uid or "").strip()
        if not target:
            return False
        refs = list(getattr(self, "assoc_refs", []) or [])
        before = len(refs)
        self.assoc_refs = [r for r in refs if str(getattr(r, "uid", "")) != target]
        removed = len(self.assoc_refs) < before
        if removed and apply:
            _hooks.apply_block_assoc_refs(self)
        return removed


class ParametricCabinet(Block):
    """Умный параметрический корпус на базе твердотельного ядра."""

    def __init__(
        self,
        name: str,
        x: float = 0,
        y: float = 0,
        z: float = 0,
        width: float = 600,
        height: float = 720,
        depth: float = 560,
        thickness: float = 16,
        shelves_count: int = 1,
        has_facade: bool = True,
        is_upper: bool = False,
        has_groove: bool = True,
        pos_num: str = "1",
        code: str = "01.00",
        uid: str = "",
        joints: list | None = None,
        rebuild_on_init: bool = True,
        is_assembly: bool = True,
        parent_uid: str = "",
        drawing_view_angles: Optional[tuple[float, float]] = None,
    ):
        super().__init__(
            name,
            pos_num,
            code,
            uid=uid,
            joints=joints,
            is_assembly=is_assembly,
            is_root=False,
            parent_uid=parent_uid,
            drawing_view_angles=drawing_view_angles,
        )
        self.x = float(x)
        self.y = float(y)
        self.z = float(z)
        self.width = float(width)
        self.height = float(height)
        self.depth = float(depth)
        self.thickness = float(thickness)
        self.shelves_count = int(shelves_count)
        self.has_facade = bool(has_facade)
        self.is_upper = bool(is_upper)
        self.has_groove = bool(has_groove)  # Паз под заднюю стенку ХДФ

        if rebuild_on_init:
            self.rebuild()

    # ── умная пересборка ──────────────────────────────────────

    @staticmethod
    def _infer_role_from_name(name: str) -> str:
        """Эвристика для старых проектов без поля role."""
        n = (name or "").lower()
        if "боковина лев" in n or ("лев" in n and "боков" in n):
            return "left"
        if "боковина прав" in n or ("прав" in n and "боков" in n):
            return "right"
        if "дно" in n:
            return "bottom"
        if "крышк" in n:
            return "top"
        if "царга перед" in n:
            return "tsarga_front"
        if "царга зад" in n:
            return "tsarga_back"
        if n.startswith("полка") or "полка " in n:
            m = re.search(r"полка\s*(\d+)", n)
            if m:
                return f"shelf_{int(m.group(1)) - 1}"
            return "shelf_0"
        if "фасад" in n:
            return "facade"
        return ""

    def _desired_specs(self) -> list[dict]:
        """Спецификации панелей корпуса при текущих параметрах."""
        t = self.thickness
        w, h, d = self.width, self.height, self.depth
        bx, by, bz = self.x, self.y, self.z
        inner_w = w - 2 * t
        specs: list[dict] = []

        def groove_depth() -> float:
            return min(6.0, max(1.0, t - 1.0))

        left_grooves: list[tuple] = []
        right_grooves: list[tuple] = []
        if self.has_groove:
            gd, gw, gz = groove_depth(), 4.0, 16.0
            left_grooves = [(t - gd, 0, gz, gd, h, gw)]
            right_grooves = [(0, 0, gz, gd, h, gw)]
        specs.append({
            "role": "left",
            "name": f"Боковина левая {int(h)}x{int(d)}x{int(t)}",
            "x": bx, "y": by, "z": bz,
            "width": t, "height": h, "depth": d,
            "grooves": left_grooves,
        })
        specs.append({
            "role": "right",
            "name": f"Боковина правая {int(h)}x{int(d)}x{int(t)}",
            "x": bx + w - t, "y": by, "z": bz,
            "width": t, "height": h, "depth": d,
            "grooves": right_grooves,
        })

        bottom_grooves: list[tuple] = []
        if self.has_groove:
            gd = groove_depth()
            bottom_grooves = [(0, t - gd, 16, inner_w, gd, 4)]
        specs.append({
            "role": "bottom",
            "name": f"Дно вкладное {int(inner_w)}x{int(d)}x{int(t)}",
            "x": bx + t, "y": by, "z": bz,
            "width": inner_w, "height": t, "depth": d,
            "grooves": bottom_grooves,
        })

        if self.is_upper:
            top_grooves: list[tuple] = []
            if self.has_groove:
                gd = groove_depth()
                top_grooves = [(0, 0, 16, inner_w, gd, 4)]
            specs.append({
                "role": "top",
                "name": f"Крышка вкладная {int(inner_w)}x{int(d)}x{int(t)}",
                "x": bx + t, "y": by + h - t, "z": bz,
                "width": inner_w, "height": t, "depth": d,
                "grooves": top_grooves,
            })
        else:
            tsarga_d = 100.0
            specs.append({
                "role": "tsarga_front",
                "name": f"Царга передняя {int(inner_w)}x100x{int(t)}",
                "x": bx + t, "y": by + h - t, "z": bz + d - tsarga_d,
                "width": inner_w, "height": t, "depth": tsarga_d,
                "grooves": [],
            })
            specs.append({
                "role": "tsarga_back",
                "name": f"Царга задняя {int(inner_w)}x100x{int(t)}",
                "x": bx + t, "y": by + h - t, "z": bz + 20,
                "width": inner_w, "height": t, "depth": tsarga_d,
                "grooves": [],
            })

        if self.shelves_count > 0:
            step_y = h / (self.shelves_count + 1)
            shelf_w = inner_w - 2
            shelf_d = d - 35
            for i in range(self.shelves_count):
                sy = by + step_y * (i + 1) - t / 2
                specs.append({
                    "role": f"shelf_{i}",
                    "name": f"Полка {i+1} ({int(shelf_w)}x{int(shelf_d)}x{int(t)})",
                    "x": bx + t + 1, "y": sy, "z": bz + 22,
                    "width": shelf_w, "height": t, "depth": shelf_d,
                    "grooves": [],
                })

        if self.has_facade:
            gap = 2.0
            fw = w - 2 * gap
            fh = h - 2 * gap
            specs.append({
                "role": "facade",
                "name": f"Фасад {int(fw)}x{int(fh)}x{int(t)}",
                "x": bx + gap, "y": by + gap, "z": bz + d + 2,
                "width": fw, "height": fh, "depth": t,
                "grooves": [],
                "default_color": (0.42, 0.32, 0.25),
            })

        return specs

    @staticmethod
    def _remap_local_coord(old_c: float, old_size: float, new_size: float) -> float:
        """Привязка одиночной координаты к ближайшему ребру при смене габарита."""
        if old_size <= 1e-9:
            return float(old_c)
        dist_min = float(old_c)
        dist_max = float(old_size) - float(old_c)
        if dist_min <= dist_max:
            return dist_min
        return float(new_size) - dist_max

    @staticmethod
    def _stretch_coord(
        c: float, lo: float, hi: float, old_dim: float, new_dim: float
    ) -> float:
        """Растягивает координату в ряду отверстий [lo..hi] с сохранением краевых отступов."""
        if old_dim <= 1e-9:
            return float(c)
        if hi - lo < 1e-9:
            return float(c) if c <= old_dim / 2.0 else float(new_dim) - (float(old_dim) - float(c))
        new_lo = float(lo)
        new_hi = float(new_dim) - (float(old_dim) - float(hi))
        return new_lo + (float(c) - float(lo)) * (new_hi - new_lo) / (float(hi) - float(lo))

    @staticmethod
    def _remap_holes(
        holes: list,
        old_w: float, old_h: float, old_d: float,
        new_w: float, new_h: float, new_d: float,
    ) -> list:
        """Пересчитывает локальные координаты отверстий под новые габариты панели.

        Группы из >= 2 отверстий, лежащих на одной прямой вдоль изменившегося габарита
        (одинаковая ось сверления и поперечные координаты), растягиваются между крайними
        отверстиями с сохранением отступов от краёв. Одиночные отверстия привязываются
        к ближайшему ребру.
        """
        if not holes:
            return list(holes)
        if (
            abs(old_w - new_w) < 1e-9
            and abs(old_h - new_h) < 1e-9
            and abs(old_d - new_d) < 1e-9
        ):
            return list(holes)

        old_dims = (float(old_w), float(old_h), float(old_d))
        new_dims = (float(new_w), float(new_h), float(new_d))

        valid_indices: list[int] = []
        old_coords: dict[int, tuple[float, float, float]] = {}
        drill_axes: dict[int, str] = {}

        for idx, h in enumerate(holes):
            if not h or len(h) < 3:
                continue
            valid_indices.append(idx)
            old_coords[idx] = (float(h[0]), float(h[1]), float(h[2]))
            ax = str(h[5]).upper() if len(h) >= 6 else "Z"
            drill_axes[idx] = ax

        new_coords: dict[int, list[float]] = {
            idx: list(old_coords[idx]) for idx in valid_indices
        }

        for axis_idx in range(3):
            old_dim = old_dims[axis_idx]
            new_dim = new_dims[axis_idx]
            if abs(old_dim - new_dim) < 1e-9:
                continue

            other_a, other_b = [i for i in range(3) if i != axis_idx]
            groups: dict[tuple[str, float, float], list[int]] = {}
            for idx in valid_indices:
                oc = old_coords[idx]
                key = (drill_axes[idx], round(oc[other_a], 3), round(oc[other_b], 3))
                groups.setdefault(key, []).append(idx)

            for grp in groups.values():
                if len(grp) >= 2:
                    vals = [old_coords[i][axis_idx] for i in grp]
                    lo, hi = min(vals), max(vals)
                    for i in grp:
                        new_coords[i][axis_idx] = ParametricCabinet._stretch_coord(
                            old_coords[i][axis_idx], lo, hi, old_dim, new_dim
                        )
                else:
                    i = grp[0]
                    new_coords[i][axis_idx] = ParametricCabinet._remap_local_coord(
                        old_coords[i][axis_idx], old_dim, new_dim
                    )

        remapped = []
        for idx, h in enumerate(holes):
            if idx not in new_coords:
                remapped.append(h)
                continue
            lx, ly, lz = new_coords[idx]
            rest = list(h[3:])
            if len(rest) >= 2:
                radius = float(rest[0])
                depth = float(rest[1])
                axis = rest[2] if len(rest) >= 3 else "Z"
                ax, _ = parse_hole_axis(axis)
                # Строгий допуск 0.25 мм: глухое отверстие со стенкой 1 мм не должно становиться сквозным
                through_tol = 0.25
                if ax == "X" and abs(depth - old_w) < through_tol:
                    depth = float(new_w)
                elif ax == "Y" and abs(depth - old_h) < through_tol:
                    depth = float(new_h)
                elif ax == "Z" and abs(depth - old_d) < through_tol:
                    depth = float(new_d)
                lx = max(0.0, min(lx, max(0.0, new_w)))
                ly = max(0.0, min(ly, max(0.0, new_h)))
                lz = max(0.0, min(lz, max(0.0, new_d)))
                remapped.append((lx, ly, lz, radius, depth, axis) + tuple(rest[3:]))
            else:
                remapped.append((lx, ly, lz) + tuple(h[3:]))
        return remapped

    def _update_panel_from_spec(self, panel: Panel, spec: dict, pos_num: str) -> None:
        """Обновляет геометрию существующей панели, сохраняя user-данные."""
        old_w = float(panel.width)
        old_h = float(panel.height)
        old_d = float(panel.depth)

        panel.role = spec["role"]
        panel.x = float(spec["x"])
        panel.y = float(spec["y"])
        panel.z = float(spec["z"])
        panel.width = float(spec["width"])
        panel.height = float(spec["height"])
        panel.depth = float(spec["depth"])
        panel.pos_num = pos_num

        new_name = spec["name"]
        old_name = (panel.name or "").strip()
        is_auto_name = (
            not old_name
            or bool(
                re.match(
                    r"^(Боковина левая|Боковина правая|Дно вкладное|Крышка вкладная|"
                    r"Царга передняя|Царга задняя|Полка \d+|Фасад)\s*\(?\d+x\d+x\d+\)?$",
                    old_name,
                )
            )
        )
        if is_auto_name:
            panel.name = new_name

        # Структурные пазы корпуса пересчитываем
        panel.grooves = [tuple(g) for g in spec.get("grooves", [])]
        panel._block = self

        # Ручные отверстия всегда ремапим под новые габариты (ревизия 4 §1.1).
        # Отверстия стыков и ассоциаций сбрасываем — в конце rebuild() перестроим их заново.
        if getattr(self, "joints", None) or getattr(self, "assoc_refs", None):
            manual = panel.get_manual_holes()
            panel.joint_hole_map = {}
            if hasattr(panel, "assoc_hole_map"):
                panel.assoc_hole_map = {}
            panel.holes = self._remap_holes(
                manual,
                old_w, old_h, old_d,
                panel.width, panel.height, panel.depth,
            )
        else:
            # Без JointRecord: все отверстия (ряды / привязка к рёбрам)
            panel.holes = self._remap_holes(
                list(getattr(panel, "holes", []) or []),
                old_w, old_h, old_d,
                panel.width, panel.height, panel.depth,
            )

        role_key = str(spec.get("role") or getattr(panel, "role", "") or "")
        if role_key in ("left", "right"):
            panel.thickness_axis = 0
        elif role_key == "facade":
            panel.thickness_axis = 2
        elif role_key:
            panel.thickness_axis = 1
        else:
            dims = (panel.width, panel.height, panel.depth)
            panel.thickness_axis = int(min(range(3), key=lambda i: dims[i]))

        panel._gl_arrays = None
        panel.rebuild_geometry()

    def _create_panel_from_spec(self, spec: dict, pos_num: str) -> Panel:
        p = Panel(
            name=spec["name"],
            x=spec["x"], y=spec["y"], z=spec["z"],
            width=spec["width"], height=spec["height"], depth=spec["depth"],
            pos_num=pos_num,
            role=spec["role"],
            rebuild=False,
        )
        p._block = self
        p.grooves = [tuple(g) for g in spec.get("grooves", [])]
        if spec.get("role") == "facade" and "default_color" in spec:
            p.color = spec["default_color"]
        p.rebuild_geometry()
        return p

    def rebuild(self, restore_by_role: dict[str, dict] | None = None):
        """Diff-пересборка по role: не уничтожает присадку, кромку, материал."""
        specs = self._desired_specs()
        desired_roles = {s["role"] for s in specs}

        by_role: dict[str, Panel] = {}
        orphans: list[Panel] = []
        for p in self.panels:
            role = getattr(p, "role", "") or ""
            if not role:
                role = self._infer_role_from_name(getattr(p, "name", ""))
                if role:
                    p.role = role
            if role and role not in by_role:
                by_role[role] = p
            else:
                orphans.append(p)

        new_panels: list[Panel] = []
        idx = 1

        def next_num() -> str:
            nonlocal idx
            if not getattr(self, "is_assembly", True):
                return ""
            prefix = str(self.pos_num or "1")
            res = f"{prefix}.{idx}"
            idx += 1
            return res

        for spec in specs:
            role = spec["role"]
            pos = next_num()
            existing = by_role.pop(role, None)
            if existing is None and restore_by_role and role in restore_by_role:
                existing = Panel.from_dict(restore_by_role[role], rebuild=False)
            if existing is not None:
                was_selected = bool(getattr(existing, "selected", False))
                self._update_panel_from_spec(existing, spec, pos)
                existing.selected = was_selected
                new_panels.append(existing)
            else:
                new_panels.append(self._create_panel_from_spec(spec, pos))

        for p in orphans:
            role = getattr(p, "role", "") or ""
            if role and role not in desired_roles:
                continue
            if not role:
                p.pos_num = next_num()
                new_panels.append(p)

        self.panels = new_panels
        for p in self.panels:
            p._block = self
        if getattr(self, "joints", None):
            _hooks.apply_block_joints(self)
        elif getattr(self, "assoc_refs", None):
            _hooks.apply_block_assoc_refs(self)


def bind_scene_blocks(blocks: list[Block] | None) -> None:
    """Привязывает ссылку на список блоков сцены ко всем блокам и обратные ссылки панелей."""
    if not isinstance(blocks, list):
        return
    for b in blocks:
        if b is None:
            continue
        b._scene_blocks = blocks
        for p in getattr(b, "panels", None) or []:
            p._block = b


def ensure_root_block(blocks: list[Block], name: str = "Изделие") -> Block:
    """Возвращает корневой контейнер свободных панелей или создаёт его в начале списка."""
    for b in blocks:
        if bool(getattr(b, "is_root", False)):
            bind_scene_blocks(blocks)
            return b
    root = Block(
        name=name or "Изделие",
        pos_num="",
        code="",
        is_assembly=False,
        is_root=True,
    )
    blocks.insert(0, root)
    bind_scene_blocks(blocks)
    return root


def next_assembly_pos_num(blocks: list[Block] | None) -> str:
    """Возвращает следующий свободный номер позиции для блока-сборочной единицы."""
    used: set[int] = set()
    for b in blocks or []:
        if bool(getattr(b, "is_root", False)):
            continue
        if not bool(getattr(b, "is_assembly", True)):
            continue
        raw = str(getattr(b, "pos_num", "") or "").strip()
        if raw.isdigit():
            used.add(int(raw))
    n = 1
    while n in used:
        n += 1
    return str(n)


def assign_block_positions(block: Block, blocks: list[Block] | None = None) -> None:
    """Расставляет или очищает позиции блока и его панелей в зависимости от ``is_assembly``.

    - Если ``is_root=True``: блок позиции не имеет (``""``).
    - Если ``is_assembly=True``: блоку назначается номер позиции (если пуст), панелям — ``<поз>.1``, ``<поз>.2``, …
    - Если ``is_assembly=False``: позиции блока и его панелей очищаются (``""``).
    """
    if block is None:
        return
    if bool(getattr(block, "is_root", False)):
        block.pos_num = ""
        return
    if bool(getattr(block, "is_assembly", True)):
        if not str(getattr(block, "pos_num", "") or "").strip():
            block.pos_num = next_assembly_pos_num(blocks)
        prefix = str(block.pos_num).strip()
        for idx, panel in enumerate(getattr(block, "panels", None) or [], start=1):
            panel.pos_num = f"{prefix}.{idx}"
    else:
        block.pos_num = ""
        for panel in getattr(block, "panels", None) or []:
            panel.pos_num = ""
