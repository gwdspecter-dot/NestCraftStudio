"""Публичный фасад моделей панелей, сборочных блоков и параметрических корпусов."""

from __future__ import annotations

from models.cabinet import (
    Block,
    ParametricCabinet,
    assign_block_positions,
    bind_scene_blocks,
    ensure_root_block,
    next_assembly_pos_num,
)
from models.panel_core import (
    DEFAULT_MATERIAL_COLOR,
    DEFAULT_MATERIAL_ID,
    DEFAULT_MATERIAL_NAME,
    TEXTURE_DIRECTION_VALUES,
    Panel,
    new_uid,
    normalize_texture_direction,
)

from models.panel_modifiers import PanelModifier

__all__ = [
    "Block",
    "DEFAULT_MATERIAL_COLOR",
    "DEFAULT_MATERIAL_ID",
    "DEFAULT_MATERIAL_NAME",
    "Panel",
    "PanelModifier",
    "ParametricCabinet",
    "TEXTURE_DIRECTION_VALUES",
    "assign_block_positions",
    "bind_scene_blocks",
    "ensure_root_block",
    "new_uid",
    "next_assembly_pos_num",
    "normalize_texture_direction",
]
