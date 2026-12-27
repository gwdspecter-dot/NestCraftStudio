"""Персистентное хранилище пользовательских групп избранных материалов быстрого доступа.

Хранится в единой рабочей папке пользователя: ``<Рабочая папка>/Библиотеки/favorite_materials.json``.
Слой ``infra/`` — без Qt и OpenGL, атомарная запись через ``_atomic_write_text``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

from infra.atomic_io import _atomic_write_text
from infra.logging_setup import get_logger
from infra.workspace import workspace_subdir

_log = get_logger("favorite_materials")

FAVORITE_MATERIALS_FILENAME = "favorite_materials.json"
FAVORITE_MATERIALS_VERSION = 1
DEFAULT_GROUP_UID = "sheet_default"
DEFAULT_GROUP_NAME = "Площадные"
PROJECT_VIRTUAL_GROUP_UID = "__in_project__"


def new_favorite_group_uid() -> str:
    """Генерирует стабильный идентификатор пользовательской группы избранного."""
    return f"favgrp_{uuid4().hex[:10]}"


def favorite_materials_file_path(workspace_root: Path | str | None = None) -> Path:
    """Путь к файлу групп избранных материалов в разделе «Библиотеки» рабочей папки."""
    return workspace_subdir("libraries", root=workspace_root) / FAVORITE_MATERIALS_FILENAME


@dataclass
class FavoriteMaterialGroup:
    """Пользовательская группа избранных материалов быстрого доступа."""

    uid: str
    name: str
    material_ids: list[str] = field(default_factory=list)
    kind: str = "material"

    def __post_init__(self) -> None:
        self.uid = str(self.uid or "").strip() or new_favorite_group_uid()
        self.name = str(self.name or "").strip() or DEFAULT_GROUP_NAME
        self.kind = str(self.kind or "material").strip().lower() or "material"
        seen: set[str] = set()
        clean: list[str] = []
        for mid in self.material_ids or ():
            val = str(mid or "").strip()
            if val and val not in seen:
                seen.add(val)
                clean.append(val)
        self.material_ids = clean

    def to_dict(self) -> dict[str, Any]:
        return {
            "uid": self.uid,
            "name": self.name,
            "kind": self.kind,
            "material_ids": list(self.material_ids),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "FavoriteMaterialGroup":
        mids = raw.get("material_ids")
        return cls(
            uid=str(raw.get("uid") or ""),
            name=str(raw.get("name") or DEFAULT_GROUP_NAME),
            material_ids=list(mids) if isinstance(mids, list) else [],
            kind=str(raw.get("kind") or "material"),
        )


@dataclass
class FavoriteMaterialStore:
    """Набор пользовательских групп избранных материалов и последний активный материал построения."""

    groups: list[FavoriteMaterialGroup] = field(default_factory=list)
    active_material_id: str = ""
    version: int = FAVORITE_MATERIALS_VERSION

    def ensure_default_group(self, default_material_id: str | None = None) -> FavoriteMaterialGroup:
        """Гарантирует наличие хотя бы одной группы (по умолчанию — «Площадные»)."""
        if not self.groups:
            mids = [str(default_material_id).strip()] if default_material_id else []
            grp = FavoriteMaterialGroup(
                uid=DEFAULT_GROUP_UID,
                name=DEFAULT_GROUP_NAME,
                material_ids=mids,
            )
            self.groups.append(grp)
        return self.groups[0]

    def get_group(self, group_uid: str) -> FavoriteMaterialGroup | None:
        key = str(group_uid or "").strip()
        for grp in self.groups:
            if grp.uid == key:
                return grp
        return None

    def add_group(self, name: str) -> FavoriteMaterialGroup:
        clean_name = str(name or "").strip() or "Новая группа"
        grp = FavoriteMaterialGroup(uid=new_favorite_group_uid(), name=clean_name, material_ids=[])
        self.groups.append(grp)
        return grp

    def rename_group(self, group_uid: str, new_name: str) -> bool:
        clean_name = str(new_name or "").strip()
        if not clean_name:
            return False
        grp = self.get_group(group_uid)
        if grp is None or grp.name == clean_name:
            return False
        grp.name = clean_name
        return True

    def delete_group(self, group_uid: str) -> bool:
        key = str(group_uid or "").strip()
        for idx, grp in enumerate(self.groups):
            if grp.uid == key:
                self.groups.pop(idx)
                self.ensure_default_group()
                return True
        return False

    def add_material(self, group_uid: str, material_id: str) -> bool:
        """Добавляет ``material_id`` в группу без дубликатов. Возвращает True, если добавлен."""
        mid = str(material_id or "").strip()
        if not mid:
            return False
        grp = self.get_group(group_uid)
        if grp is None or mid in grp.material_ids:
            return False
        grp.material_ids.append(mid)
        return True

    def remove_material(self, group_uid: str, material_id: str) -> bool:
        """Удаляет ``material_id`` из группы. Возвращает True, если элемент был удалён."""
        mid = str(material_id or "").strip()
        grp = self.get_group(group_uid)
        if grp is None or mid not in grp.material_ids:
            return False
        grp.material_ids.remove(mid)
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": int(self.version),
            "active_material_id": str(self.active_material_id or ""),
            "groups": [g.to_dict() for g in self.groups],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "FavoriteMaterialStore":
        raw_groups = raw.get("groups")
        groups: list[FavoriteMaterialGroup] = []
        if isinstance(raw_groups, list):
            seen_uids: set[str] = set()
            for item in raw_groups:
                if not isinstance(item, dict):
                    continue
                grp = FavoriteMaterialGroup.from_dict(item)
                if grp.uid in seen_uids:
                    grp.uid = new_favorite_group_uid()
                seen_uids.add(grp.uid)
                groups.append(grp)
        store = cls(
            groups=groups,
            active_material_id=str(raw.get("active_material_id") or "").strip(),
            version=int(raw.get("version") or FAVORITE_MATERIALS_VERSION),
        )
        store.ensure_default_group()
        return store


def load_favorite_materials(
    path: Path | str | None = None,
    *,
    default_material_id: str | None = None,
) -> FavoriteMaterialStore:
    """Загружает группы избранных материалов из JSON (при отсутствии создаёт группу «Площадные»)."""
    fpath = Path(path) if path is not None else favorite_materials_file_path()
    if not fpath.is_file():
        store = FavoriteMaterialStore(active_material_id=str(default_material_id or "").strip())
        store.ensure_default_group(default_material_id=default_material_id)
        return store
    try:
        raw = json.loads(fpath.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return FavoriteMaterialStore.from_dict(raw)
    except (OSError, json.JSONDecodeError, ValueError, TypeError):
        _log.exception("Не удалось прочитать группы избранных материалов из %s", fpath)
    store = FavoriteMaterialStore(active_material_id=str(default_material_id or "").strip())
    store.ensure_default_group(default_material_id=default_material_id)
    return store


def save_favorite_materials(
    store: FavoriteMaterialStore,
    path: Path | str | None = None,
) -> Path:
    """Атомарно сохраняет группы избранных материалов в JSON."""
    fpath = Path(path) if path is not None else favorite_materials_file_path()
    store.ensure_default_group()
    text = json.dumps(store.to_dict(), ensure_ascii=False, indent=2)
    _atomic_write_text(fpath, text)
    return fpath
