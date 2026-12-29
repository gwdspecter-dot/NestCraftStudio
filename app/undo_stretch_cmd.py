"""Команда Undo/Redo для инструмента «Резиновая нить» (Stretch)."""

from __future__ import annotations

from typing import Any

from app.undo_base import Command
from app.undo_panel_cmds import MovePanelCommand, _remap_legacy_grooves
from domain.hole_utils import hole_joint_uid
from domain.relations import reapply_blocks_relations
from domain.stretch import (
    DEFAULT_MIN_STRETCH_SIZE_MM,
    StretchPlan,
    compute_stretched_box,
    remap_manual_holes_for_stretch,
)


def _replace_manual_holes(panel: Any, target_manual: list[tuple]) -> None:
    """Заменяет только ручные отверстия панели, сохраняя отверстия стыков и ассоциаций."""
    raw = list(getattr(panel, "holes", None) or [])
    preserved: list[tuple] = []
    for h in raw:
        if len(h) < 6:
            continue
        if hole_joint_uid(h):
            preserved.append(tuple(h))
            continue
        raw_tag = str(h[6] or "").strip() if len(h) >= 7 else ""
        if raw_tag.startswith("a:"):
            preserved.append(tuple(h))
    panel.holes = preserved + [tuple(h) for h in target_manual]


class StretchPanelsCommand(Command):
    """Атомарное перемещение и растяжение группы панелей («Резиновая нить») с пересчётом стыков."""

    def __init__(
        self,
        plan: StretchPlan,
        delta_xyz: tuple[float, float, float],
        *,
        min_size_mm: float = DEFAULT_MIN_STRETCH_SIZE_MM,
        description: str | None = None,
    ) -> None:
        dx, dy, dz = float(delta_xyz[0]), float(delta_xyz[1]), float(delta_xyz[2])
        if description is None:
            parts = []
            if abs(dx) > 1e-6:
                parts.append(f"ΔX={dx:+.1f}")
            if abs(dy) > 1e-6:
                parts.append(f"ΔY={dy:+.1f}")
            if abs(dz) > 1e-6:
                parts.append(f"ΔZ={dz:+.1f}")
            delta_str = ", ".join(parts) if parts else "0"
            description = (
                f"Резиновая нить ({delta_str} мм; "
                f"перенос {plan.move_count}, растяжение {plan.stretch_count})"
            )
        super().__init__(description)
        self.delta_xyz = (dx, dy, dz)

        # (panel, mode, old_box, new_box, old_manual_holes, new_manual_holes)
        self._entries: list[
            tuple[
                Any,
                str,
                tuple[float, float, float, float, float, float],
                tuple[float, float, float, float, float, float],
                list[tuple],
                list[tuple],
            ]
        ] = []
        # Для растянутых панелей: сохранённые legacy-пазы и драйверы для точного Undo
        self._stretch_extras: dict[int, tuple[list[tuple], list[tuple], dict, dict]] = {}
        for item in plan.items:
            old_box = item.orig_box
            new_box = compute_stretched_box(item, self.delta_xyz, min_size_mm=min_size_mm)
            old_manual = [tuple(h) for h in item.orig_manual_holes]
            if item.mode == "stretch":
                new_manual = remap_manual_holes_for_stretch(
                    old_manual,
                    (old_box[3], old_box[4], old_box[5]),
                    (new_box[3], new_box[4], new_box[5]),
                    item.axis_modes,
                )
                old_grooves = [tuple(g) for g in (getattr(item.panel, "grooves", None) or [])]
                new_grooves = _remap_legacy_grooves(
                    old_grooves, (old_box[3], old_box[4], old_box[5]), (new_box[3], new_box[4], new_box[5])
                )
                old_drivers = dict(getattr(item.panel, "drivers", None) or {})
                new_drivers = dict(old_drivers)
                for idx, attr_name in ((3, "width"), (4, "height"), (5, "depth")):
                    if abs(new_box[idx] - old_box[idx]) > 1e-6:
                        new_drivers.pop(attr_name, None)
                self._stretch_extras[id(item.panel)] = (
                    old_grooves,
                    new_grooves,
                    old_drivers,
                    new_drivers,
                )
            else:
                new_manual = list(old_manual)
            self._entries.append(
                (item.panel, item.mode, old_box, new_box, old_manual, new_manual)
            )

        self._block_moves: list[
            tuple[Any, tuple[float, float, float], tuple[float, float, float]]
        ] = []
        seen_blk: set[int] = set()
        for blk in plan.whole_moved_blocks:
            if blk is None or id(blk) in seen_blk:
                continue
            if all(hasattr(blk, attr) for attr in ("x", "y", "z")):
                seen_blk.add(id(blk))
                bx, by, bz = float(blk.x), float(blk.y), float(blk.z)
                self._block_moves.append((blk, (bx, by, bz), (bx + dx, by + dy, bz + dz)))

    def has_changes(self) -> bool:
        """True, если хотя бы одна панель реально меняет позицию или габариты."""
        for _panel, _mode, old_box, new_box, _om, _nm in self._entries:
            if any(abs(a - b) > 1e-6 for a, b in zip(old_box, new_box, strict=True)):
                return True
        return False

    def _apply(self, *, use_new: bool) -> None:
        for blk, old_bxyz, new_bxyz in self._block_moves:
            bx, by, bz = new_bxyz if use_new else old_bxyz
            blk.x, blk.y, blk.z = bx, by, bz

        for panel, mode, old_box, new_box, old_manual, new_manual in self._entries:
            box = new_box if use_new else old_box
            if mode == "move":
                ox, oy, oz = float(panel.x), float(panel.y), float(panel.z)
                nx, ny, nz = box[0], box[1], box[2]
                panel.x, panel.y, panel.z = nx, ny, nz
                MovePanelCommand._shift_mesh(panel, nx - ox, ny - oy, nz - oz)
                panel.rebuild_geometry()
            else:
                panel.x, panel.y, panel.z = box[0], box[1], box[2]
                panel.width, panel.height, panel.depth = box[3], box[4], box[5]
                if hasattr(panel, "lock_thickness_to_material"):
                    panel.lock_thickness_to_material()
                target_manual = new_manual if use_new else old_manual
                _replace_manual_holes(panel, target_manual)
                extras = self._stretch_extras.get(id(panel))
                if extras is not None:
                    old_gr, new_gr, old_drv, new_drv = extras
                    if old_gr or new_gr:
                        panel.grooves = [tuple(g) for g in (new_gr if use_new else old_gr)]
                    if old_drv or new_drv:
                        panel.drivers = dict(new_drv if use_new else old_drv)
                panel._gl_arrays = None
                panel.rebuild_geometry()

        # Пересчитываем стыки и ассоциативные ссылки один раз для всех затронутых блоков сцены
        blocks_scope: list[Any] = []
        seen_blocks: set[int] = set()
        for panel, _mode, _ob, _nb, _om, _nm in self._entries:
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
        self._apply(use_new=True)

    def undo(self) -> None:
        self._apply(use_new=False)
