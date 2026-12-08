"""Размещённые мебельные изделия (`PlacedProduct`) и рабочее пространство «Помещение» (`RoomWorkspace`)."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from models.bounding_frame import BoundingFrame
from models.room_elements import (
    DEFAULT_ALLOWED_GAP_MM,
    DEFAULT_COLLISION_TOLERANCE_MM,
    _bounded_float,
    _finite_float,
    new_room_uid,
)
from models.room_frame_model import RoomFrame


@dataclass
class PlacedProduct:
    """Независимое мебельное изделие NestCraft, размещённое в рабочем пространстве помещения.

    Хранит:
    - собственную габаритную рамку изделия (`bounding_frame`) и локальные блоки/панели (`blocks_data`);
    - трансформацию размещения в координатах помещения (`x, y, z, rotation_y_deg`) и опциональную
      привязку к стене (`anchor_wall_uid`, `wall_offset_mm`).

    Изменение положения/поворота `PlacedProduct` не меняет локальные координаты панелей изделия;
    изменение самого изделия в редакторе не меняет геометрию помещения и других изделий.
    """

    name: str = "Изделие"
    order_number: str = ""
    bounding_frame: BoundingFrame = field(default_factory=BoundingFrame)
    blocks_data: list[dict[str, Any]] = field(default_factory=list)
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    rotation_y_deg: float = 0.0
    anchor_wall_uid: str = ""
    wall_offset_mm: float = 0.0
    visible: bool = True
    uid: str = field(default_factory=lambda: new_room_uid("prod"))

    def __post_init__(self) -> None:
        self.name = str(self.name or "").strip() or "Изделие"
        self.order_number = str(self.order_number or "").strip()
        if isinstance(self.bounding_frame, dict):
            bf = BoundingFrame.from_dict(self.bounding_frame)
            self.bounding_frame = bf if bf is not None else BoundingFrame()
        elif not isinstance(self.bounding_frame, BoundingFrame):
            self.bounding_frame = BoundingFrame()
        self.blocks_data = [
            copy.deepcopy(bd) for bd in (self.blocks_data or []) if isinstance(bd, dict)
        ]
        self.x = _finite_float(self.x, "Позиция X изделия")
        self.y = _finite_float(self.y, "Высота установки Y изделия")
        self.z = _finite_float(self.z, "Позиция Z изделия")
        self.rotation_y_deg = _finite_float(self.rotation_y_deg, "Поворот изделия")
        self.anchor_wall_uid = str(self.anchor_wall_uid or "").strip()
        self.wall_offset_mm = _finite_float(self.wall_offset_mm, "Отступ от стены")
        self.visible = bool(self.visible)
        self.uid = str(self.uid or "").strip() or new_room_uid("prod")

    def panel_count(self) -> int:
        return sum(len(bd.get("panels") or []) for bd in self.blocks_data if isinstance(bd, dict))

    def clone(self, *, new_uid: bool = False) -> "PlacedProduct":
        return PlacedProduct(
            name=self.name,
            order_number=self.order_number,
            bounding_frame=self.bounding_frame.clone(),
            blocks_data=copy.deepcopy(self.blocks_data),
            x=self.x,
            y=self.y,
            z=self.z,
            rotation_y_deg=self.rotation_y_deg,
            anchor_wall_uid=self.anchor_wall_uid,
            wall_offset_mm=self.wall_offset_mm,
            visible=self.visible,
            uid=new_room_uid("prod") if new_uid else self.uid,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "uid": self.uid,
            "name": self.name,
            "order_number": self.order_number,
            "bounding_frame": self.bounding_frame.to_dict(),
            "blocks_data": copy.deepcopy(self.blocks_data),
            "x": float(self.x),
            "y": float(self.y),
            "z": float(self.z),
            "rotation_y_deg": float(self.rotation_y_deg),
            "anchor_wall_uid": self.anchor_wall_uid,
            "wall_offset_mm": float(self.wall_offset_mm),
            "visible": bool(self.visible),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PlacedProduct":
        bf = BoundingFrame.from_dict(data.get("bounding_frame")) or BoundingFrame()
        return cls(
            name=str(data.get("name") or "Изделие"),
            order_number=str(data.get("order_number") or ""),
            bounding_frame=bf,
            blocks_data=list(data.get("blocks_data") or []),
            x=data.get("x", 0.0),
            y=data.get("y", 0.0),
            z=data.get("z", 0.0),
            rotation_y_deg=data.get("rotation_y_deg", 0.0),
            anchor_wall_uid=str(data.get("anchor_wall_uid") or ""),
            wall_offset_mm=data.get("wall_offset_mm", 0.0),
            visible=bool(data.get("visible", True)),
            uid=str(data.get("uid") or new_room_uid("prod")),
        )


@dataclass
class RoomWorkspace:
    """Рабочее пространство «Помещение»: габаритная рамка помещения + размещённые изделия."""

    room_frame: RoomFrame = field(default_factory=RoomFrame.create_rectangular)
    products: list[PlacedProduct] = field(default_factory=list)
    view_mode: str = "3d"  # "2d" | "3d"
    allowed_gap_mm: float = DEFAULT_ALLOWED_GAP_MM
    collision_tolerance_mm: float = DEFAULT_COLLISION_TOLERANCE_MM

    def __post_init__(self) -> None:
        if isinstance(self.room_frame, dict):
            rf = RoomFrame.from_dict(self.room_frame)
            self.room_frame = rf if rf is not None else RoomFrame.create_rectangular()
        elif not isinstance(self.room_frame, RoomFrame):
            self.room_frame = RoomFrame.create_rectangular()
        self.products = [
            p if isinstance(p, PlacedProduct) else PlacedProduct.from_dict(p)
            for p in (self.products or [])
        ]
        self.view_mode = "2d" if str(self.view_mode or "3d").lower() == "2d" else "3d"
        self.allowed_gap_mm = _bounded_float(self.allowed_gap_mm, "Допустимый зазор", min_val=0.0, max_val=500.0)
        self.collision_tolerance_mm = _bounded_float(
            self.collision_tolerance_mm, "Допуск касания", min_val=0.0, max_val=50.0
        )

    def get_product(self, product_uid: str) -> PlacedProduct | None:
        for p in self.products:
            if p.uid == product_uid:
                return p
        return None

    def add_product(self, product: PlacedProduct) -> PlacedProduct:
        self.products.append(product)
        return product

    def remove_product(self, product_uid: str) -> bool:
        before = len(self.products)
        self.products = [p for p in self.products if p.uid != product_uid]
        return len(self.products) != before

    def duplicate_product(
        self,
        product_uid: str,
        *,
        offset_x_mm: float = 200.0,
        offset_z_mm: float = 0.0,
    ) -> PlacedProduct:
        src = self.get_product(product_uid)
        if src is None:
            raise ValueError("Изделие для дублирования не найдено.")
        dup = src.clone(new_uid=True)
        dup.name = f"{src.name} (копия)"
        dup.x += float(offset_x_mm)
        dup.z += float(offset_z_mm)
        self.products.append(dup)
        return dup

    def clone(self) -> "RoomWorkspace":
        return RoomWorkspace(
            room_frame=self.room_frame.clone(),
            products=[p.clone() for p in self.products],
            view_mode=self.view_mode,
            allowed_gap_mm=self.allowed_gap_mm,
            collision_tolerance_mm=self.collision_tolerance_mm,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "room_frame": self.room_frame.to_dict(),
            "products": [p.to_dict() for p in self.products],
            "view_mode": self.view_mode,
            "allowed_gap_mm": float(self.allowed_gap_mm),
            "collision_tolerance_mm": float(self.collision_tolerance_mm),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "RoomWorkspace | None":
        if data is None:
            return None
        if isinstance(data, cls):
            return data.clone()
        if not isinstance(data, dict):
            return None
        rf = RoomFrame.from_dict(data.get("room_frame"))
        if rf is None:
            return None
        return cls(
            room_frame=rf,
            products=[
                PlacedProduct.from_dict(pd)
                for pd in (data.get("products") or [])
                if isinstance(pd, dict)
            ],
            view_mode=str(data.get("view_mode") or "3d"),
            allowed_gap_mm=data.get("allowed_gap_mm", DEFAULT_ALLOWED_GAP_MM),
            collision_tolerance_mm=data.get("collision_tolerance_mm", DEFAULT_COLLISION_TOLERANCE_MM),
        )
