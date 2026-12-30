"""Тесты миграции .ncs 0.0.17 → 0.0.18 и roundtrip сохранения drawing_view_angles / parent_uid."""

from __future__ import annotations

from pathlib import Path

from infra.project_io import load_project, migrate_project_dict, save_project
from infra.version import FORMAT_VERSION
from models.cabinet import Block, ParametricCabinet
from models.panel import Panel


def test_migrate_0_0_17_to_0_0_18_sets_defaults() -> None:
    """Старый проект 0.0.17 без drawing_view_angles и parent_uid мигрирует без потерь."""
    old_data = {
        "format": "NestCraft",
        "version": "0.0.17",
        "name": "Старый шкаф",
        "order_number": "Z-100",
        "workspace_mode": "product",
        "bounding_frame": None,
        "room_workspace": None,
        "guides": [],
        "guide_plane_visibility": {},
        "blocks": [
            {
                "type": "block",
                "uid": "blk_1",
                "name": "Корпус 1",
                "pos_num": "1",
                "code": "K1",
                "is_assembly": True,
                "is_root": False,
                "panels": [
                    {
                        "name": "Боковина",
                        "x": 0.0,
                        "y": 0.0,
                        "z": 0.0,
                        "width": 16.0,
                        "height": 720.0,
                        "depth": 500.0,
                        "pos_num": "1.1",
                        "code": "",
                        "material": "МИСТ VL 16 мм",
                        "material_id": "mat_mist_vl_16",
                        "thickness_axis": 0,
                        "visible": True,
                    }
                ],
                "joints": [],
                "assoc_refs": [],
            }
        ],
    }

    migrated, steps = migrate_project_dict(old_data)
    assert migrated["version"] == FORMAT_VERSION
    assert any("0.0.18" in s for s in steps)
    bd = migrated["blocks"][0]
    assert bd["drawing_view_angles"] is None
    assert bd["parent_uid"] == ""


def test_roundtrip_drawing_view_angles_and_parent_uid(tmp_path: Path) -> None:
    """Ракурс чертежа и parent_uid на Block и ParametricCabinet сохраняются при save → load."""
    parent_cab = ParametricCabinet(
        "Тумба 600",
        x=0,
        y=0,
        z=0,
        width=600,
        height=720,
        depth=560,
        rebuild_on_init=False,
        drawing_view_angles=(25.5, -40.0),
    )
    parent_cab.add_panel(
        Panel("Боковина", 0, 0, 0, 16, 720, 560, pos_num="1.1", rebuild=False)
    )

    child_block = Block(
        "Ящик 1",
        pos_num="1.01",
        parent_uid=parent_cab.uid,
        drawing_view_angles=(18.0, 35.0),
    )
    child_block.add_panel(
        Panel("Дно ящика", 20, 50, 20, 520, 16, 480, pos_num="1.01.1", rebuild=False)
    )

    out_path = tmp_path / "test_angles.ncs"
    save_project(str(out_path), [parent_cab, child_block], project_name="Тест", order_number="007")

    loaded = load_project(str(out_path))
    assert loaded.version == FORMAT_VERSION
    assert len(loaded.blocks) == 2

    loaded_parent, loaded_child = loaded.blocks
    assert loaded_parent.uid == parent_cab.uid
    assert loaded_parent.drawing_view_angles == (25.5, -40.0)
    assert loaded_parent.parent_uid == ""

    assert loaded_child.uid == child_block.uid
    assert loaded_child.parent_uid == parent_cab.uid
    assert loaded_child.drawing_view_angles == (18.0, 35.0)
