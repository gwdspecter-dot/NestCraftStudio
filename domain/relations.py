"""Доменный координатор пересчёта зависимых связей сцены (стыки и ассоциации).

Вынесен в слой `domain/`, чтобы разрывать циклическую зависимость между
`domain.drivers` и `app.undo`: оба модуля вызывают единую точку пересчёта.
"""

from __future__ import annotations

from typing import Any


def reapply_blocks_relations(blocks: list[Any], *, force_joints: bool = False) -> None:
    """Пересчитывает стыки и ассоциативные ссылки для указанного списка блоков."""
    blocks_scope = [b for b in (blocks or []) if b is not None]
    if not blocks_scope:
        return
    has_joints = bool(force_joints) or any(bool(getattr(b, "joints", None)) for b in blocks_scope)
    if has_joints:
        from domain.joint import apply_joints_in_blocks

        apply_joints_in_blocks(blocks_scope)
        return
    if any(bool(getattr(b, "assoc_refs", None)) for b in blocks_scope):
        from domain.assoc import apply_assoc_refs_in_blocks

        apply_assoc_refs_in_blocks(blocks_scope)


def reapply_block_features(block: Any) -> None:
    """Пересчитывает стыки и ассоциативные ссылки в области видимости сцены блока."""
    if block is None:
        return
    scene_blocks = getattr(block, "_scene_blocks", None)
    blocks_scope = [b for b in scene_blocks if b is not None] if scene_blocks else [block]
    reapply_blocks_relations(blocks_scope)


def reapply_panel_block_features(panel: Any) -> None:
    """Пересчитывает зависимые связи сцены после перемещения, ресайза или драйверов панели."""
    block = getattr(panel, "_block", None)
    if block is None:
        return
    reapply_block_features(block)
