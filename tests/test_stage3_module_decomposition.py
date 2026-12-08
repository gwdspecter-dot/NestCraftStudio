"""Автотесты декомпозиции крупных не-UI модулей (Этап 3 архитектурного рефакторинга).

Проверяют:
1. Каждый модуль в слоях `models/`, `cad/`, `domain/`, `infra/`, `app/` строго <= 900 строк
   и ни один не-UI модуль не числится в `LEGACY_LINE_LIMIT_BASELINE`.
2. Все 9 фасадных модулей сохраняют публичный API и реэкспортируют символы подмодулей
   (обратная совместимость импортов и `is`-идентичность).
3. Общая логика пересчёта формул конструктора крепежа (`recalculate_typed_row` и
   `apply_typed_cell_input`) корректно работает для всех четырёх типов крепежа.
"""

from __future__ import annotations

from pathlib import Path

from tests.test_architecture import (
    LEGACY_LINE_LIMIT_BASELINE,
    MAX_MODULE_LINES,
    ROOT_DIR,
)

NON_UI_LAYERS: tuple[str, ...] = ("models", "cad", "domain", "infra", "app")


def test_all_non_ui_modules_within_900_lines_and_not_in_baseline() -> None:
    """После Этапа 3 в 5 не-UI слоях нет файлов длиннее 900 строк и нет записей в baseline."""
    non_ui_baseline = [
        rel for rel in LEGACY_LINE_LIMIT_BASELINE if rel.split("/")[0] in NON_UI_LAYERS
    ]
    assert not non_ui_baseline, (
        f"В LEGACY_LINE_LIMIT_BASELINE остались не-UI модули: {non_ui_baseline}"
    )

    oversized: list[str] = []
    for layer in NON_UI_LAYERS:
        layer_dir: Path = ROOT_DIR / layer
        for py_file in sorted(layer_dir.rglob("*.py")):
            lines = len(py_file.read_text(encoding="utf-8").splitlines())
            if lines > MAX_MODULE_LINES:
                rel = py_file.relative_to(ROOT_DIR).as_posix()
                oversized.append(f"{rel}: {lines} > {MAX_MODULE_LINES}")
    assert not oversized, "Не-UI модули превышают лимит 900 строк:\n  " + "\n  ".join(oversized)


def test_stage3_facade_reexports_preserve_symbol_identity() -> None:
    """Фасады Этапа 3 реэкспортируют те же объекты, что и выделенные подмодули."""
    from app import undo, undo_base, undo_joint_cmds, undo_panel_cmds
    from cad import room_analysis, room_geometry, room_mesh
    from domain import (
        assoc,
        assoc_geom,
        fastener_constructor,
        fastener_formulas,
        fastener_params,
        joint,
        joint_drilling,
        joint_geom,
        joint_hinge,
        joint_records,
        joint_schemes,
        joint_schemes_eval,
        joint_schemes_models,
    )
    from infra import project_io, project_migrations, project_serializer, recent_files
    from models import (
        cabinet,
        panel,
        panel_core,
        room_elements,
        room_frame,
        room_frame_model,
        room_workspace,
    )

    assert joint.Joint is joint_geom.Joint
    assert joint.find_hinge_joint is joint_hinge.find_hinge_joint
    assert joint.make_joint_holes is joint_drilling.make_joint_holes
    assert joint.JointRecord is joint_records.JointRecord

    assert fastener_constructor.ConfirmatParams is fastener_params.ConfirmatParams
    assert fastener_constructor.EccentricParams is fastener_params.EccentricParams
    assert fastener_constructor.DowelParams is fastener_params.DowelParams
    assert fastener_constructor.HingeParams is fastener_params.HingeParams
    assert fastener_constructor.recalculate_typed_row is fastener_formulas.recalculate_typed_row

    assert joint_schemes.JointScheme is joint_schemes_models.JointScheme
    assert joint_schemes.evaluate_scheme_fasteners is joint_schemes_eval.evaluate_scheme_fasteners

    assert assoc.AssocRef is assoc_geom.AssocRef
    assert assoc.tag_assoc_hole is assoc_geom.tag_assoc_hole

    assert project_io.migrate_project_dict is project_migrations.migrate_project_dict
    assert project_io.save_project is project_serializer.save_project
    assert project_io.load_project is project_serializer.load_project
    assert project_io.load_recent_files is recent_files.load_recent_files

    assert undo.UndoStack is undo_base.UndoStack
    assert undo.MovePanelCommand is undo_panel_cmds.MovePanelCommand
    assert undo.AddJointCommand is undo_joint_cmds.AddJointCommand

    assert panel.Panel is panel_core.Panel
    assert panel.Block is cabinet.Block
    assert panel.ParametricCabinet is cabinet.ParametricCabinet

    assert room_frame.RoomWall is room_elements.RoomWall
    assert room_frame.RoomFrame is room_frame_model.RoomFrame
    assert room_frame.RoomWorkspace is room_workspace.RoomWorkspace

    assert room_geometry.SimpleMesh is room_mesh.SimpleMesh
    assert room_geometry.build_wall_mesh is room_mesh.build_wall_mesh
    assert room_geometry.check_room_issues is room_analysis.check_room_issues


def test_generic_fastener_formula_engine_deduplication() -> None:
    """Единый пересчёт формул работает согласованно для конфирмата, стяжки, шканта и петли."""
    from domain.fastener_constructor import (
        apply_dowel_cell_input,
        apply_eccentric_cell_input,
        apply_fastener_cell_input,
        apply_hinge_cell_input,
        default_confirmat_rows,
        default_dowel_rows,
        default_eccentric_rows,
        default_hinge_rows,
    )

    c_row = default_confirmat_rows()[0]
    ok, err = apply_fastener_cell_input(c_row, "h", "t + 20", panel_thickness=16.0)
    assert ok and err == ""
    assert abs(c_row.h - 36.0) < 1e-6

    e_row = default_eccentric_rows()[0]
    ok, err = apply_eccentric_cell_input(e_row, "h1", "t - 3.5", panel_thickness=16.0)
    assert ok and err == ""
    assert abs(e_row.h1 - 12.5) < 1e-6

    d_row = default_dowel_rows()[0]
    ok, err = apply_dowel_cell_input(d_row, "h2", "t + 10", panel_thickness=18.0)
    assert ok and err == ""
    assert abs(d_row.h2 - 28.0) < 1e-6

    h_row = default_hinge_rows()[0]
    ok, err = apply_hinge_cell_input(h_row, "h", "t - 3.5", panel_thickness=16.0)
    assert ok and err == ""
    assert abs(h_row.h - 12.5) < 1e-6
