"""Состояние документа (проекта) для отдельной вкладки 3D-вьюпорта."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from infra.project_io import DEFAULT_PROJECT_NAME


@dataclass
class DocumentState:
    """Метаданные и кэш одного открытого проекта в рамках вкладки."""

    tab_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    project_path: str | None = None
    project_name: str = DEFAULT_PROJECT_NAME
    order_number: str = ""
    is_modified: bool = False
    loaded_from_newer_version: str | None = None
    editing_room_context: dict | None = None
    collision_cache_sig: tuple | None = None
    collision_cache_hits: list | None = None


__all__ = ["DocumentState"]
