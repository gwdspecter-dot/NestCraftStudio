# -*- coding: utf-8 -*-
"""Регрессионные тесты по оставшимся хвостам аудита (M01, M02, M04, M07, L01, L02)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.undo_panel_cmds import DeleteItemsCommand
from cad.array_mirror import build_mirror_panel
from cad.cad_kernel import CADKernel
from domain.joint_records import JointRecord
from infra.project_io import create_autosave_snapshot, quarantine_broken_autosaves
from models.panel import Block, Panel


def test_m01_mirror_and_clone_preserve_and_swap_edge_thicknesses() -> None:
    """M01: Panel.clone и build_mirror_panel переносят кэш edge_thicknesses вместе с ID кромок."""
    p = Panel(
        "Полка",
        0.0,
        0.0,
        0.0,
        100.0,
        80.0,
        16.0,
        thickness_axis=2,
        edges={"left": "edge_2", "right": "", "top": "", "bottom": ""},
        rebuild=False,
    )
    p.edge_thicknesses = {"left": 2.0}
    assert p.get_saw_dimensions()[0] == pytest.approx(98.0)

    cloned = p.clone(rebuild=False)
    assert cloned.edge_thicknesses.get("left") == pytest.approx(2.0)
    assert cloned.get_saw_dimensions()[0] == pytest.approx(98.0)

    mirrored = build_mirror_panel(p, axis="X", mode="custom", custom_coord=100.0, rebuild=False)
    assert mirrored.edges["right"] == "edge_2"
    assert mirrored.edges["left"] == ""
    assert mirrored.edge_thicknesses.get("right") == pytest.approx(2.0)
    assert mirrored.edge_thicknesses.get("left", 0.0) == pytest.approx(0.0)
    assert mirrored.get_saw_dimensions()[0] == pytest.approx(98.0)


def test_m02_cad_kernel_reports_disconnected_or_empty_solids(monkeypatch) -> None:
    """M02: если после cut тело пустое или распалось на >1 тел, записывается ошибка в modifier_errors_out."""
    import cad.cad_kernel as ck

    class _SplitSolid:
        is_valid = True

        def __init__(self, count: int) -> None:
            self._count = count

        def cut(self, *_cutters):
            return _SplitSolid(self._count)

        def __sub__(self, _other):
            return _SplitSolid(self._count)

        def __rmul__(self, _other):
            return self

        def solids(self):
            return [object() for _ in range(self._count)]

    monkeypatch.setattr(ck, "Box", lambda *_a, **_kw: _SplitSolid(3))
    errs_split: list[str] = []
    CADKernel.build_panel_solid_data(
        0.0,
        0.0,
        0.0,
        100.0,
        80.0,
        16.0,
        grooves=[(45.0, 0.0, 0.0, 5.0, 80.0, 16.0)],
        modifier_errors_out=errs_split,
    )
    assert any("3" in e for e in errs_split)

    monkeypatch.setattr(ck, "Box", lambda *_a, **_kw: _SplitSolid(0))
    errs_empty: list[str] = []
    CADKernel.build_panel_solid_data(
        0.0,
        0.0,
        0.0,
        100.0,
        80.0,
        16.0,
        grooves=[(0.0, 0.0, 0.0, 100.0, 80.0, 16.0)],
        modifier_errors_out=errs_empty,
    )
    assert len(errs_empty) >= 1


def test_m04_autosave_snapshot_deep_copies_nested_joint_params() -> None:
    """M04: мутация вложенного словаря в JointRecord.params не меняет уже созданный снимок."""
    blk = Block("Блок")
    pa = Panel("A", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, rebuild=False)
    pb = Panel("B", 16.0, 300.0, 0.0, 568.0, 16.0, 500.0, rebuild=False)
    blk.add_panel(pa)
    blk.add_panel(pb)

    jr = JointRecord(
        panel_a_uid=pa.uid,
        panel_b_uid=pb.uid,
        preset_id="confirmat_3",
        params={"fastener_offsets": {"0": 12.0}},
    )
    blk.joints.append(jr)

    snap = create_autosave_snapshot([blk], project_name="DeepCopyTest")
    jr.params["fastener_offsets"]["0"] = 44.0

    snap_jr_params = snap["blocks"][0]["joints"][0]["params"]
    assert snap_jr_params["fastener_offsets"]["0"] == pytest.approx(12.0)


def test_m07_delete_partition_panel_removes_double_minifix_joint_and_restores_on_undo() -> None:
    """M07: удаление перегородки C удаляет стык double_minifix с partition_panel_uid=C и возвращает на Undo."""
    blk = Block("Блок")
    pa = Panel("Полка Л", 0.0, 300.0, 0.0, 400.0, 16.0, 400.0, rebuild=False)
    pc = Panel("Перегородка", 400.0, 0.0, 0.0, 16.0, 720.0, 400.0, rebuild=False)
    pb = Panel("Полка П", 416.0, 300.0, 0.0, 400.0, 16.0, 400.0, rebuild=False)
    blk.add_panel(pa)
    blk.add_panel(pc)
    blk.add_panel(pb)

    jr = JointRecord(
        panel_a_uid=pa.uid,
        panel_b_uid=pb.uid,
        preset_id="confirmat_3",
        params={"partition_panel_uid": pc.uid},
    )
    blk.joints.append(jr)

    pc.selected = True
    cmd = DeleteItemsCommand([blk])
    assert cmd.capture() is True

    cmd.redo()
    assert pc not in blk.panels
    assert blk.joints == []

    cmd.undo()
    assert pc in blk.panels
    assert len(blk.joints) == 1
    assert blk.joints[0].params["partition_panel_uid"] == pc.uid


def test_l01_link_program_deletes_vertex_shader_when_fragment_compile_fails(monkeypatch) -> None:
    """L01: при ошибке компиляции фрагментного шейдера вершинный шейдер освобождается в finally."""
    import ui.viewport_core.shaders as sh

    deleted: list[int] = []
    call_idx = 0

    def _fake_compile(_src: str, stype: int) -> int:
        nonlocal call_idx
        call_idx += 1
        if call_idx == 1:
            return 101  # vs
        raise RuntimeError("fragment shader compile error")

    monkeypatch.setattr(sh, "_compile_shader", _fake_compile)
    monkeypatch.setattr(sh, "glDeleteShader", lambda sid: deleted.append(int(sid)))

    with pytest.raises(RuntimeError, match="fragment shader compile error"):
        sh._link_program("vs", "fs")

    assert deleted == [101]


def test_l02_quarantine_broken_autosaves_moves_invalid_json_to_broken(tmp_path: Path) -> None:
    """L02: файл автосохранения с битым JSON `{BAD` переносится в `.broken`."""
    bad = tmp_path / "autosave_recovery_999999_tab1.ncs"
    bad.write_text("{BAD", encoding="utf-8")

    moved = quarantine_broken_autosaves(base_dir=tmp_path, current_pid=1)
    assert len(moved) == 1
    assert not bad.exists()
    assert Path(moved[0]).name == "autosave_recovery_999999_tab1.ncs.broken"
    assert Path(moved[0]).read_text(encoding="utf-8") == "{BAD"
