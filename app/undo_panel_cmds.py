"""Команды Undo/Redo для панелей: добавление, удаление, перемещение, ресайз, свойства, отверстия."""

from __future__ import annotations

from typing import Any

from app.scene_controller import SceneController
from app.undo_base import Command
from domain.drivers import (
    DRIVABLE_ATTRS,
    apply_block_drivers,
    apply_panel_drivers,
    clear_driver,
    set_driver,
    validate_driver,
)
from domain.relations import (
    reapply_blocks_relations,
    reapply_panel_block_features as _reapply_panel_block_joints,
)
from domain.validation import (
    ValidationError,
    cabinet_params_from_obj,
    validate_cabinet_params,
)
from infra.logging_setup import get_logger
from infra.project_io import _panel_to_dict
from models.panel import ParametricCabinet, assign_block_positions, bind_scene_blocks
from models.panel_modifiers import normalize_modifiers_list

_log = get_logger("undo")


class AddPanelCommand(Command):
    def __init__(self, blocks: list, block, panel, description: str | None = None):
        super().__init__(description or f"Добавление: {panel.name}")
        self.blocks = blocks
        self.block = block
        self.panel = panel
        self._block_was_missing = False

    def redo(self) -> None:

        if self.block not in self.blocks:
            self.blocks.append(self.block)
            self._block_was_missing = True
        self.panel._block = self.block
        if self.panel not in self.block.panels:
            self.block.panels.append(self.panel)
        bind_scene_blocks(self.blocks)
        reapply_blocks_relations(self.blocks)

    def undo(self) -> None:

        if self.panel in self.block.panels:
            self.block.panels.remove(self.panel)
        if self._block_was_missing and self.block in self.blocks and not self.block.panels:
            self.blocks.remove(self.block)
        bind_scene_blocks(self.blocks)
        reapply_blocks_relations(self.blocks)


class DeleteItemsCommand(Command):
    """Удаление выделенных блоков и панелей с возможностью вернуть."""

    def __init__(self, blocks: list, description: str = "Удаление"):
        super().__init__(description)
        self.blocks = blocks
        # (index_in_blocks, block) for removed whole blocks
        self.removed_blocks: list[tuple[int, Any]] = []
        # (block, index_in_panels, panel)
        self.removed_panels: list[tuple[Any, int, Any]] = []
        # (block, index_in_joints, joint_record)
        self.removed_joints: list[tuple[Any, int, Any]] = []

    def capture(self) -> bool:
        """Снять снимок того, что удалится. True если есть что удалять."""
        self.removed_blocks.clear()
        self.removed_panels.clear()
        self.removed_joints.clear()
        removed_uids: set[str] = set()
        for i, b in enumerate(self.blocks):
            # Корневой контейнер свободных панелей не удаляется целиком — только выделенные панели в нём
            if b.selected and not getattr(b, "is_root", False):
                self.removed_blocks.append((i, b))
                for p in getattr(b, "panels", []) or []:
                    uid = str(getattr(p, "uid", "") or "")
                    if uid:
                        removed_uids.add(uid)
            else:
                for j, p in enumerate(b.panels):
                    if p.selected:
                        self.removed_panels.append((b, j, p))
                        uid = str(getattr(p, "uid", "") or "")
                        if uid:
                            removed_uids.add(uid)
        if removed_uids:
            removed_block_objs = {b for _i, b in self.removed_blocks}
            for b in self.blocks:
                if b in removed_block_objs:
                    continue
                for k, jr in enumerate(getattr(b, "joints", None) or []):
                    jr_params = getattr(jr, "params", None)
                    part_uid = (
                        str(jr_params.get("partition_panel_uid") or "")
                        if isinstance(jr_params, dict)
                        else ""
                    )
                    if (
                        str(getattr(jr, "panel_a_uid", "")) in removed_uids
                        or str(getattr(jr, "panel_b_uid", "")) in removed_uids
                        or (part_uid and part_uid in removed_uids)
                    ):
                        self.removed_joints.append((b, k, jr))
        return bool(self.removed_blocks or self.removed_panels)

    def redo(self) -> None:

        had_joints = bool(self.removed_joints) or any(
            getattr(b, "joints", None) for b in self.blocks
        )
        for b, _k, jr in reversed(self.removed_joints):
            if jr in getattr(b, "joints", []):
                b.joints.remove(jr)
        for b, _j, p in reversed(self.removed_panels):
            if p in b.panels:
                b.panels.remove(p)
        for _i, b in reversed(self.removed_blocks):
            if b in self.blocks:
                self.blocks.remove(b)
        bind_scene_blocks(self.blocks)
        reapply_blocks_relations(self.blocks, force_joints=had_joints)

    def undo(self) -> None:

        for i, b in sorted(self.removed_blocks, key=lambda t: t[0]):
            if b not in self.blocks:
                self.blocks.insert(min(i, len(self.blocks)), b)
        # restore panels in original order by index
        for b, j, p in sorted(self.removed_panels, key=lambda t: t[1]):
            p._block = b
            if p not in b.panels:
                b.panels.insert(min(j, len(b.panels)), p)
        for b, k, jr in sorted(self.removed_joints, key=lambda t: t[1]):
            if not hasattr(b, "joints"):
                b.joints = []
            if jr not in b.joints:
                b.joints.insert(min(k, len(b.joints)), jr)
        bind_scene_blocks(self.blocks)
        reapply_blocks_relations(self.blocks)


class MovePanelCommand(Command):
    def __init__(self, panel, old_xyz: tuple[float, float, float], new_xyz: tuple[float, float, float]):
        super().__init__(f"Сдвиг: {panel.name}")
        self.panel = panel
        self.old_xyz = old_xyz
        self.new_xyz = new_xyz

    def can_merge_with(self, next_cmd: Command) -> bool:
        return isinstance(next_cmd, MovePanelCommand) and next_cmd.panel is self.panel

    def merge_with(self, next_cmd: Command) -> None:
        if isinstance(next_cmd, MovePanelCommand):
            self.new_xyz = next_cmd.new_xyz

    @staticmethod
    def _shift_mesh(panel, dx: float, dy: float, dz: float) -> None:
        """Сдвигает вершины текущего mesh в мировых координатах (заливка = контур)."""
        if abs(dx) < 1e-12 and abs(dy) < 1e-12 and abs(dz) < 1e-12:
            return
        md = getattr(panel, "mesh_data", None)
        if not md or len(md) < 2:
            return
        try:
            import numpy as np
            verts = np.asarray(md[0], dtype=float)
            if verts.size == 0:
                return
            verts = verts.copy()
            verts[:, 0] += float(dx)
            verts[:, 1] += float(dy)
            verts[:, 2] += float(dz)
            if len(md) >= 3 and md[2] is not None:
                panel.mesh_data = (verts, md[1], md[2])
            else:
                panel.mesh_data = (verts, md[1])
            panel._gl_arrays = None
        except Exception:  # noqa: BLE001 — граница numpy/меша при мгновенном сдвиге панели
            _log.exception("MovePanelCommand._shift_mesh failed")

    def redo(self) -> None:
        ox = float(self.panel.x)
        oy = float(self.panel.y)
        oz = float(self.panel.z)
        nx, ny, nz = (float(self.new_xyz[0]), float(self.new_xyz[1]), float(self.new_xyz[2]))
        self.panel.x, self.panel.y, self.panel.z = nx, ny, nz
        # Мгновенно двигаем mesh, чтобы заливка не отставала от контура
        self._shift_mesh(self.panel, nx - ox, ny - oy, nz - oz)
        self.panel.rebuild_geometry()
        _reapply_panel_block_joints(self.panel)

    def undo(self) -> None:
        ox = float(self.panel.x)
        oy = float(self.panel.y)
        oz = float(self.panel.z)
        nx, ny, nz = (float(self.old_xyz[0]), float(self.old_xyz[1]), float(self.old_xyz[2]))
        self.panel.x, self.panel.y, self.panel.z = nx, ny, nz
        self._shift_mesh(self.panel, nx - ox, ny - oy, nz - oz)
        self.panel.rebuild_geometry()
        _reapply_panel_block_joints(self.panel)


class MovePanelsCommand(Command):
    """Групповое перемещение нескольких панелей (и целых блоков) одной операцией Undo/Redo."""

    def __init__(
        self,
        panels: list[Any],
        old_positions: list[tuple[float, float, float]],
        new_positions: list[tuple[float, float, float]],
        *,
        moved_blocks: list[Any] | None = None,
        description: str | None = None,
    ):
        if len(panels) != len(old_positions) or len(panels) != len(new_positions):
            raise ValueError(
                "MovePanelsCommand: lengths of panels, old_positions and new_positions must match"
            )
        if description is None:
            if len(panels) == 1:
                description = f"Сдвиг: {panels[0].name}"
            else:
                description = f"Сдвиг деталей ({len(panels)} шт.)"
        super().__init__(description)
        self.panels = list(panels)
        self.old_positions = [
            (float(pos[0]), float(pos[1]), float(pos[2])) for pos in old_positions
        ]
        self.new_positions = [
            (float(pos[0]), float(pos[1]), float(pos[2])) for pos in new_positions
        ]
        # Сохраняем исходные/новые координаты целых параметрических блоков (ParametricCabinet),
        # чтобы последующий rebuild() не возвращал корпус на старую позицию.
        self._block_moves: list[
            tuple[Any, tuple[float, float, float], tuple[float, float, float]]
        ] = []
        if moved_blocks and self.panels:
            dx = self.new_positions[0][0] - self.old_positions[0][0]
            dy = self.new_positions[0][1] - self.old_positions[0][1]
            dz = self.new_positions[0][2] - self.old_positions[0][2]
            seen_blk: set[int] = set()
            for blk in moved_blocks:
                if blk is None or id(blk) in seen_blk:
                    continue
                if all(hasattr(blk, attr) for attr in ("x", "y", "z")):
                    seen_blk.add(id(blk))
                    bx, by, bz = float(blk.x), float(blk.y), float(blk.z)
                    self._block_moves.append((blk, (bx, by, bz), (bx + dx, by + dy, bz + dz)))

    def can_merge_with(self, next_cmd: Command) -> bool:
        if not isinstance(next_cmd, MovePanelsCommand):
            return False
        if len(self.panels) != len(next_cmd.panels):
            return False
        if any(a is not b for a, b in zip(self.panels, next_cmd.panels, strict=True)):
            return False
        if len(self._block_moves) != len(next_cmd._block_moves):
            return False
        return all(
            a[0] is b[0] for a, b in zip(self._block_moves, next_cmd._block_moves, strict=True)
        )

    def merge_with(self, next_cmd: Command) -> None:
        if isinstance(next_cmd, MovePanelsCommand):
            self.new_positions = list(next_cmd.new_positions)
            if len(self._block_moves) == len(next_cmd._block_moves):
                self._block_moves = [
                    (blk, old_bxyz, nb[2])
                    for (blk, old_bxyz, _old_new), nb in zip(
                        self._block_moves, next_cmd._block_moves, strict=True
                    )
                ]

    def _apply(
        self,
        target_positions: list[tuple[float, float, float]],
        *,
        use_new_blocks: bool,
    ) -> None:
        for blk, old_bxyz, new_bxyz in self._block_moves:
            bx, by, bz = new_bxyz if use_new_blocks else old_bxyz
            blk.x, blk.y, blk.z = bx, by, bz

        for panel, (nx, ny, nz) in zip(self.panels, target_positions, strict=True):
            ox = float(panel.x)
            oy = float(panel.y)
            oz = float(panel.z)
            panel.x, panel.y, panel.z = nx, ny, nz
            MovePanelCommand._shift_mesh(panel, nx - ox, ny - oy, nz - oz)
            panel.rebuild_geometry()

        # Пересчитываем стыки и ассоциации один раз для всех затронутых блоков,
        # чтобы внутренние стыки между совместно перемещёнными панелями не рвались.
        blocks_scope: list[Any] = []
        seen_blocks: set[int] = set()
        for panel in self.panels:
            blk = getattr(panel, "_block", None)
            if blk is None:
                continue
            scene_blocks = getattr(blk, "_scene_blocks", None)
            candidates = [b for b in scene_blocks if b is not None] if scene_blocks else [blk]
            for cand in candidates:
                cid = id(cand)
                if cid not in seen_blocks:
                    seen_blocks.add(cid)
                    blocks_scope.append(cand)
        if blocks_scope:
            reapply_blocks_relations(blocks_scope)

    def redo(self) -> None:
        self._apply(self.new_positions, use_new_blocks=True)

    def undo(self) -> None:
        self._apply(self.old_positions, use_new_blocks=False)



def _remap_legacy_grooves(
    grooves: list[tuple],
    old_whd: tuple[float, float, float],
    new_whd: tuple[float, float, float],
) -> list[tuple]:
    """Обновляет длину/позицию legacy-пазов panel.grooves при изменении габаритов панели."""
    if not grooves:
        return []
    ow, oh, od = (float(v) for v in old_whd)
    nw, nh, nd = (float(v) for v in new_whd)
    out: list[tuple] = []
    for g in grooves:
        if len(g) < 6:
            out.append(tuple(g))
            continue
        gx, gy, gz, gw, gh, gd = (float(g[i]) for i in range(6))
        # По каждой оси: если паз шёл на весь габарит — растягиваем; если у дальнего края — сдвигаем
        if abs(nw - ow) > 1e-6:
            if abs(gx) <= 1.0 and abs(gw - ow) <= 1.0:
                gw = max(0.1, nw)
            elif abs((gx + gw) - ow) <= 1.0 and gw < ow - 1.0:
                gx = max(0.0, gx + (nw - ow))
        if abs(nh - oh) > 1e-6:
            if abs(gy) <= 1.0 and abs(gh - oh) <= 1.0:
                gh = max(0.1, nh)
            elif abs((gy + gh) - oh) <= 1.0 and gh < oh - 1.0:
                gy = max(0.0, gy + (nh - oh))
        if abs(nd - od) > 1e-6:
            if abs(gz) <= 1.0 and abs(gd - od) <= 1.0:
                gd = max(0.1, nd)
            elif abs((gz + gd) - od) <= 1.0 and gd < od - 1.0:
                gz = max(0.0, gz + (nd - od))
        out.append((gx, gy, gz, gw, gh, gd, *g[6:]))
    return out


class ResizePanelCommand(Command):
    """Изменение габаритов и позиции панели (растягивание за угол)."""

    def __init__(self, panel, old_box: tuple, new_box: tuple):
        # box = (x, y, z, width, height, depth)
        super().__init__(f"Размер: {panel.name}")
        self.panel = panel
        self.old_box = tuple(float(v) for v in old_box)
        self.new_box = tuple(float(v) for v in new_box)
        self._old_holes = [tuple(h) for h in (getattr(panel, "holes", None) or [])]
        self._old_grooves = [tuple(g) for g in (getattr(panel, "grooves", None) or [])]
        self._old_drivers = dict(getattr(panel, "drivers", None) or {})
        self._old_joint_hole_map = {
            k: [tuple(h) for h in v]
            for k, v in (getattr(panel, "joint_hole_map", None) or {}).items()
        }

    def can_merge_with(self, next_cmd: Command) -> bool:
        return isinstance(next_cmd, ResizePanelCommand) and next_cmd.panel is self.panel

    def merge_with(self, next_cmd: Command) -> None:
        if isinstance(next_cmd, ResizePanelCommand):
            self.new_box = next_cmd.new_box

    def _remap_manual_holes_for_box(self, target_box: tuple) -> None:
        """Пересчитывает ручные отверстия от исходных габаритов к целевым."""
        if not self._old_holes:
            return
        ow, oh, od = self.old_box[3], self.old_box[4], self.old_box[5]
        nw, nh, nd = target_box[3], target_box[4], target_box[5]
        manual_holes = [h for h in self._old_holes if len(h) < 7 or not h[6]]
        tagged_holes = [h for h in self._old_holes if len(h) >= 7 and h[6]]
        remapped_manual = ParametricCabinet._remap_holes(manual_holes, ow, oh, od, nw, nh, nd)
        self.panel.holes = [*remapped_manual, *tagged_holes]

    def _apply(self, box: tuple, *, restoring_old: bool) -> None:
        self.panel.x, self.panel.y, self.panel.z = box[0], box[1], box[2]
        self.panel.width, self.panel.height, self.panel.depth = box[3], box[4], box[5]
        if restoring_old:
            self.panel.holes = [tuple(h) for h in self._old_holes]
            self.panel.grooves = [tuple(g) for g in self._old_grooves]
            self.panel.drivers = dict(self._old_drivers)
            self.panel.joint_hole_map = {
                k: [tuple(h) for h in v] for k, v in self._old_joint_hole_map.items()
            }
        else:
            self._remap_manual_holes_for_box(box)
            if self._old_grooves:
                self.panel.grooves = _remap_legacy_grooves(
                    self._old_grooves,
                    (self.old_box[3], self.old_box[4], self.old_box[5]),
                    (box[3], box[4], box[5]),
                )
            if self._old_drivers:
                new_drivers = dict(self._old_drivers)
                for idx, attr_name in ((3, "width"), (4, "height"), (5, "depth")):
                    if abs(box[idx] - self.old_box[idx]) > 1e-6:
                        new_drivers.pop(attr_name, None)
                self.panel.drivers = new_drivers
        if hasattr(self.panel, "lock_thickness_to_material"):
            self.panel.lock_thickness_to_material()
        self.panel._gl_arrays = None
        self.panel.rebuild_geometry()
        _reapply_panel_block_joints(self.panel)

    def redo(self) -> None:
        self._apply(self.new_box, restoring_old=False)

    def undo(self) -> None:
        self._apply(self.old_box, restoring_old=True)


class EditPropertyCommand(Command):
    """Изменение свойства панели или параметрического блока с поддержкой отмены.

    Важно: rebuild вызывается только для свойств, влияющих на геометрию/структуру.
    Метаданные (имя, pos_num, code) и сдвиг корпуса по XYZ больше не уничтожают
    пользовательские правки (присадка, кромка, материалы панелей).
    """

    # Свойства, которые никогда не должны вызывать пересборку
    METADATA_ATTRS = frozenset({"name", "pos_num", "code", "texture_direction"})

    # Свойства ParametricCabinet, меняющие состав/размеры панелей → полный rebuild()
    CABINET_STRUCTURE_ATTRS = frozenset({
        "width", "height", "depth", "thickness",
        "shelves_count", "has_facade", "is_upper", "has_groove",
    })

    # Атрибуты корпуса, проходящие технологическую валидацию в _apply_value (ревизия 2, п. 1.3)
    CABINET_VALIDATED_ATTRS = frozenset({
        "width", "height", "depth", "thickness", "shelves_count",
    })

    # Свойства Panel, влияющие на B-Rep
    PANEL_GEOMETRY_ATTRS = frozenset({
        "width", "height", "depth", "x", "y", "z",
        "rx", "ry", "rz", "material",
    })

    def __init__(
        self,
        obj,
        attr_name: str,
        old_val,
        new_val,
        description: str | None = None,
        *,
        formula_expr: str | None = None,
    ):
        label = getattr(obj, "name", "Объект")
        super().__init__(description or f"Свойство {attr_name}: {label}")
        self.obj = obj
        self.attr_name = attr_name
        self.old_val = old_val
        self.new_val = new_val
        # formula_expr: None = не трогать driver; "" = снять; иначе установить
        self.formula_expr = formula_expr
        self._old_driver: str | None = None
        if formula_expr is not None and hasattr(obj, "drivers"):
            drv = getattr(obj, "drivers", None) or {}
            self._old_driver = str(drv.get(attr_name)) if attr_name in (drv or {}) else None
        # Для смены материала сохраняем связку id + color + missing_material_id
        self._old_material_id = getattr(obj, "material_id", None) if attr_name == "material" else None
        self._old_color = getattr(obj, "color", None) if attr_name == "material" else None
        self._old_missing_material_id = getattr(obj, "missing_material_id", "") if attr_name == "material" else ""
        self._new_material_id: str | None = None
        self._new_color: tuple[float, float, float] | None = None
        # Словари удалённых при структурном rebuild() панелей (role -> dict) для восстановления при Undo (план §1.8)
        self._removed_panels_by_role: dict[str, dict] = {}
        # Для переключения флага «Сборочная единица» сохраняем исходные позиции блока и панелей
        self._old_block_pos_num: str = (
            str(getattr(obj, "pos_num", "") or "") if attr_name == "is_assembly" else ""
        )
        self._old_panel_pos_nums: list[tuple[Any, str]] = (
            [
                (p, str(getattr(p, "pos_num", "") or ""))
                for p in (getattr(obj, "panels", None) or [])
            ]
            if attr_name == "is_assembly"
            else []
        )
        if attr_name == "material":
            self._resolve_material_side_effects(new_val)

    def _resolve_material_side_effects(self, name_or_id: str) -> None:
        """Подбирает material_id и color по введённому имени / id через SceneController."""
        try:

            ctrl = SceneController.instance()
            mid, mname, mcolor, _mat_t, found = ctrl.resolve_material(
                material_id=str(name_or_id),
                legacy_name=str(name_or_id),
            )
            if found:
                self._new_material_id = mid
                self._new_color = mcolor
                self.new_val = mname
        except Exception:  # noqa: BLE001 — граница каталога материалов SceneController
            _log.exception("Failed to resolve material side effects for %r", name_or_id)

    def can_merge_with(self, next_cmd: Command) -> bool:
        return (
            isinstance(next_cmd, EditPropertyCommand)
            and next_cmd.obj is self.obj
            and next_cmd.attr_name == self.attr_name
        )

    def merge_with(self, next_cmd: Command) -> None:
        if isinstance(next_cmd, EditPropertyCommand):
            self.new_val = next_cmd.new_val
            if next_cmd.formula_expr is not None:
                self.formula_expr = next_cmd.formula_expr
            if self.attr_name == "material":
                self._new_material_id = next_cmd._new_material_id
                self._new_color = next_cmd._new_color
            for role, pdict in next_cmd._removed_panels_by_role.items():
                self._removed_panels_by_role.setdefault(role, pdict)

    def _is_cabinet(self) -> bool:
        return hasattr(self.obj, "rebuild") and hasattr(self.obj, "panels")

    def _snapshot_cabinet_panels_by_role(self) -> dict[str, dict]:
        """Снимает словари текущих панелей корпуса по ролям перед структурным rebuild()."""

        snap: dict[str, dict] = {}
        for p in getattr(self.obj, "panels", None) or []:
            role = getattr(p, "role", "") or ""
            if not role and hasattr(self.obj, "_infer_role_from_name"):
                role = self.obj._infer_role_from_name(getattr(p, "name", ""))
                if role:
                    p.role = role
            if role and role not in snap:
                snap[role] = _panel_to_dict(p)
        return snap

    @staticmethod
    def _sanitize_property_value(attr_name: str, value):
        """Финальный барьер: nan/inf/нелегальные размеры не попадают в модель."""
        import math
        if attr_name in ("width", "height", "depth", "thickness"):
            try:
                v = float(value)
            except (TypeError, ValueError):
                return None
            if not math.isfinite(v) or v < 1.0 or v > 10000.0:
                return None
            return v
        if attr_name in ("x", "y", "z"):
            try:
                v = float(value)
            except (TypeError, ValueError):
                return None
            if not math.isfinite(v) or abs(v) > 50000.0:
                return None
            return v
        if attr_name in ("rx", "ry", "rz"):
            try:
                v = float(value)
            except (TypeError, ValueError):
                return None
            if not math.isfinite(v) or abs(v) > 360.0:
                return None
            return v
        if attr_name == "shelves_count":
            try:
                n = int(value)
            except (TypeError, ValueError):
                return None
            if n < 0 or n > 50:
                return None
            return n
        if attr_name == "is_assembly":
            return bool(value)
        return value

    def _apply_value(self, value) -> None:
        """Записывает значение свойства (без rebuild)."""

        if self.attr_name.startswith("edge_"):
            side = self.attr_name.split("_", 1)[1]
            if hasattr(self.obj, "set_edge"):
                self.obj.set_edge(side, value)
        elif self.attr_name == "edges_all":
            if hasattr(self.obj, "set_edge"):
                if isinstance(value, dict):
                    for s, val in value.items():
                        self.obj.set_edge(s, val)
                else:
                    for s in ("top", "bottom", "left", "right"):
                        self.obj.set_edge(s, value)
        else:
            if self._is_cabinet() and self.attr_name in self.CABINET_VALIDATED_ATTRS:

                errs = validate_cabinet_params(
                    **cabinet_params_from_obj(self.obj, {self.attr_name: value})
                )
                if errs:
                    raise ValidationError(errs[0], errs)
            sanitized = self._sanitize_property_value(self.attr_name, value)
            if sanitized is None:
                return
            setattr(self.obj, self.attr_name, sanitized)

    def _apply_material_extras(self, material_id, color, missing_material_id: str = "") -> None:
        if material_id is not None:
            self.obj.material_id = material_id
        if color is not None:
            self.obj.color = color
        if hasattr(self.obj, "missing_material_id"):
            self.obj.missing_material_id = str(missing_material_id or "")
        if hasattr(self.obj, "lock_thickness_to_material"):
            self.obj.lock_thickness_to_material()

    def _shift_cabinet_panels(self, dx: float, dy: float, dz: float) -> None:
        """Сдвигает все панели корпуса на delta без пересоздания."""
        if abs(dx) < 1e-12 and abs(dy) < 1e-12 and abs(dz) < 1e-12:
            return
        panels = getattr(self.obj, "panels", None) or []
        for p in panels:
            p.x = float(p.x) + dx
            p.y = float(p.y) + dy
            p.z = float(p.z) + dz
            # Мгновенный сдвиг mesh (как в MovePanelCommand)
            md = getattr(p, "mesh_data", None)
            if md and len(md) >= 2:
                try:
                    import numpy as np
                    verts = np.asarray(md[0], dtype=float).copy()
                    if verts.size:
                        verts[:, 0] += dx
                        verts[:, 1] += dy
                        verts[:, 2] += dz
                        if len(md) >= 3 and md[2] is not None:
                            p.mesh_data = (verts, md[1], md[2])
                        else:
                            p.mesh_data = (verts, md[1])
                        p._gl_arrays = None
                except Exception:  # noqa: BLE001 — граница numpy/меша при сдвиге панелей корпуса
                    _log.exception("EditPropertyCommand._shift_cabinet_panels mesh shift failed")
            if hasattr(p, "rebuild_geometry"):
                p.rebuild_geometry()

    def _after_change(self, is_redo: bool) -> None:
        """Решает, нужен ли rebuild / сдвиг, и выполняет его."""
        attr = self.attr_name

        # 1. Метаданные — только setattr, ничего больше
        if attr in self.METADATA_ATTRS:
            return

        # 1.5. Флаг «Сборочная единица» блока — управляет расстановкой позиций
        if attr == "is_assembly":
            if is_redo:

                assign_block_positions(self.obj, getattr(self.obj, "_scene_blocks", None))
            else:
                if hasattr(self.obj, "pos_num"):
                    self.obj.pos_num = self._old_block_pos_num
                for p, old_pos in self._old_panel_pos_nums:
                    p.pos_num = old_pos
            return

        # 2. Кромки — set_edge уже применён; геометрия панели (пильный размер) может
        #    зависеть от кромки, но B-Rep панели обычно не меняется. Не трогаем.
        if attr.startswith("edge_") or attr == "edges_all":
            return

        # 3. ParametricCabinet
        if self._is_cabinet():
            if attr in ("x", "y", "z"):
                # Сдвиг корпуса: двигаем существующие панели, не пересоздаём
                if is_redo:
                    old = float(self.old_val)
                    new = float(self.new_val)
                else:
                    old = float(self.new_val)
                    new = float(self.old_val)
                dx = dy = dz = 0.0
                if attr == "x":
                    dx = new - old
                elif attr == "y":
                    dy = new - old
                else:
                    dz = new - old
                self._shift_cabinet_panels(dx, dy, dz)
                scene_blocks = getattr(self.obj, "_scene_blocks", None)
                blocks_scope = [b for b in scene_blocks if b is not None] if scene_blocks else [self.obj]
                reapply_blocks_relations(blocks_scope)
                return

            if attr in self.CABINET_STRUCTURE_ATTRS:
                # Перед структурным rebuild() сохраняем словари панелей, которые могут быть
                # удалены (например, при уменьшении shelves_count или отключении фасада),
                # и передаём сохранённые снимки для восстановления по роли при Undo/Redo.
                before_by_role = self._snapshot_cabinet_panels_by_role()
                try:
                    self.obj.rebuild(restore_by_role=self._removed_panels_by_role)
                except TypeError:
                    self.obj.rebuild()
                remaining_roles = {
                    getattr(p, "role", "") or ""
                    for p in (getattr(self.obj, "panels", None) or [])
                }
                for role, pdict in before_by_role.items():
                    if role not in remaining_roles:
                        self._removed_panels_by_role[role] = pdict
                # Пересчёт персистентных формул на панелях (cw/ch/cd)
                try:

                    apply_block_drivers(self.obj)
                except Exception:  # noqa: BLE001 — граница вычисления пользовательских формул драйверов
                    _log.exception("apply_block_drivers after cabinet rebuild failed")
                return

            # Неизвестное свойство корпуса — на всякий случай не трогаем геометрию
            return

        # 4. Обычная Panel
        if attr == "material":
            if is_redo:
                self._apply_material_extras(self._new_material_id, self._new_color, "")
            else:
                self._apply_material_extras(self._old_material_id, self._old_color, self._old_missing_material_id)
            if hasattr(self.obj, "rebuild_geometry"):
                self.obj.rebuild_geometry()
            _reapply_panel_block_joints(self.obj)
            return

        if attr in self.PANEL_GEOMETRY_ATTRS:
            if hasattr(self.obj, "rebuild_geometry"):
                self.obj.rebuild_geometry()
            _reapply_panel_block_joints(self.obj)
            return

        # Всё остальное (неизвестные attrs) — без rebuild

    def _apply_driver_side_effect(self, *, is_redo: bool) -> None:
        """Устанавливает/снимает driver для атрибута панели (если formula_expr задан)."""
        if self.formula_expr is None:
            return
        if not hasattr(self.obj, "drivers"):
            return

        if self.attr_name not in DRIVABLE_ATTRS:
            return
        if is_redo:
            if self.formula_expr == "":
                clear_driver(self.obj, self.attr_name)
            else:
                set_driver(self.obj, self.attr_name, self.formula_expr)
                try:

                    apply_panel_drivers(self.obj, attrs={self.attr_name})
                except Exception:  # noqa: BLE001 — граница вычисления формулы драйвера панели
                    _log.exception("apply_panel_drivers after set_driver failed")
        else:
            if self._old_driver:
                set_driver(self.obj, self.attr_name, self._old_driver)
                try:

                    apply_panel_drivers(self.obj, attrs={self.attr_name})
                except Exception:  # noqa: BLE001 — граница восстановления формулы драйвера панели
                    _log.exception("apply_panel_drivers after restore driver failed")
            else:
                clear_driver(self.obj, self.attr_name)

    def redo(self) -> None:
        # Валидируем формулу драйвера ДО мутации свойства, чтобы при ошибке модель осталась нетронутой
        if (
            self.formula_expr
            and hasattr(self.obj, "drivers")
            and self.attr_name in DRIVABLE_ATTRS
        ):
            validate_driver(self.obj, self.attr_name, self.formula_expr)
        self._apply_value(self.new_val)
        # material extras применяются внутри _after_change, чтобы не дублировать
        if self.attr_name == "material" and self._new_material_id is not None:
            pass  # handled in _after_change
        self._apply_driver_side_effect(is_redo=True)
        self._after_change(is_redo=True)

    def undo(self) -> None:
        self._apply_value(self.old_val)
        self._apply_driver_side_effect(is_redo=False)
        self._after_change(is_redo=False)


class ReplaceBlocksCommand(Command):
    """Замена всего списка блоков (очистка сцены / вставка шаблона пачкой)."""

    def __init__(self, blocks_ref: list, new_blocks: list, description: str):
        super().__init__(description)
        self.blocks_ref = blocks_ref
        self.old_blocks = list(blocks_ref)
        self.new_blocks = list(new_blocks)

    def redo(self) -> None:

        self.blocks_ref[:] = list(self.new_blocks)
        bind_scene_blocks(self.blocks_ref)

    def undo(self) -> None:

        self.blocks_ref[:] = list(self.old_blocks)
        bind_scene_blocks(self.blocks_ref)


class SetHolesCommand(Command):
    """Замена списка отверстий присадки на панели."""

    def __init__(self, panel, old_holes: list, new_holes: list, description: str = "Присадка"):
        super().__init__(description)
        self.panel = panel
        self.old_holes = [tuple(h) for h in old_holes]
        self.new_holes = [tuple(h) for h in new_holes]
        self.old_fastener_issues = list(getattr(panel, "fastener_issues", []) or [])

    def redo(self) -> None:
        self.panel.holes = [tuple(h) for h in self.new_holes]
        if not self.new_holes and hasattr(self.panel, "fastener_issues"):
            self.panel.fastener_issues = []
        self.panel.rebuild_geometry()

    def undo(self) -> None:
        self.panel.holes = [tuple(h) for h in self.old_holes]
        if hasattr(self.panel, "fastener_issues"):
            self.panel.fastener_issues = list(self.old_fastener_issues)
        self.panel.rebuild_geometry()


class SetPanelModifiersCommand(Command):
    """Замена списка параметрических обработок панели с пересчётом геометрии и стыков."""

    def __init__(
        self,
        panel,
        old_modifiers: list,
        new_modifiers: list,
        description: str = "Обработка панели",
    ):
        super().__init__(description)
        self.panel = panel
        self.old_modifiers = [m.clone(new_uid=False) for m in normalize_modifiers_list(old_modifiers)]
        self.new_modifiers = [m.clone(new_uid=False) for m in normalize_modifiers_list(new_modifiers)]

    def _apply_list(self, mods: list) -> None:
        self.panel.modifiers = [m.clone(new_uid=False) for m in mods]
        if hasattr(self.panel, "modifier_brep_errors"):
            self.panel.modifier_brep_errors = []
        self.panel.rebuild_geometry()
        _reapply_panel_block_joints(self.panel)

    def redo(self) -> None:
        self._apply_list(self.new_modifiers)

    def undo(self) -> None:
        self._apply_list(self.old_modifiers)
