# -*- coding: utf-8 -*-
"""Модульные тесты схем стыков в стиле БАЗИС-Мебельщика (Этап 2)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from domain.joint_schemes import (
    DEFAULT_LENGTH_TABLE_ROWS,
    FastenerRef,
    JointScheme,
    JointSchemeLibrary,
    LengthCountRule,
    compute_scheme_aux_positions_t,
    compute_scheme_main_positions_t,
    default_joint_scheme_library,
    evaluate_scheme_fasteners,
    load_joint_scheme_library,
    reset_joint_scheme_library,
    save_joint_scheme_library,
    validate_joint_scheme,
)


@dataclass
class _StubJoint:
    """Минимальный duck-typed стык для pure-stdlib тестов без numpy."""

    origin: tuple[float, float, float]
    slide_dir: tuple[float, float, float]
    slide_dir2: tuple[float, float, float]
    t_min: float
    t_max: float
    s_min: float
    s_max: float


def _make_stub_joint(length_mm: float = 500.0, width_mm: float = 16.0) -> _StubJoint:
    return _StubJoint(
        origin=(16.0, 0.0, 0.0),
        slide_dir=(0.0, 0.0, 1.0),
        slide_dir2=(0.0, 1.0, 0.0),
        t_min=0.0,
        t_max=float(length_mm),
        s_min=0.0,
        s_max=float(width_mm),
    )


# ── Pure-stdlib тесты (работают без numpy / PyQt6) ────────────────────────────


def test_default_library_groups_subgroups_and_schemes():
    """Встроенная библиотека содержит дерево групп/подгрупп и типовые схемы на базе Конструктора фурнитуры."""
    lib = default_joint_scheme_library()
    roots = lib.list_child_groups(None)
    root_ids = [g.id for g in roots]
    assert root_ids == ["grp_confirmat"]

    subgroups = lib.list_child_groups("grp_confirmat")
    assert [g.id for g in subgroups] == ["grp_confirmat_16", "grp_confirmat_18"]

    sch_plain = lib.get_scheme("sch_conf_16_sym50")
    assert sch_plain is not None
    assert not sch_plain.has_aux_fastener()
    assert sch_plain.main_fastener.fastener_id == "ctor_conf_1"
    assert sch_plain.main_fastener.article == ""
    assert sch_plain.main_fastener.display_label() == "Конфирмат 7×50 мм, Zn"
    assert FastenerRef().display_label() == "(отсутствует)"
    assert len(sch_plain.padded_length_rules()) == DEFAULT_LENGTH_TABLE_ROWS

    sch_unif = lib.get_scheme("sch_conf_16_uniform")
    assert sch_unif is not None
    assert sch_unif.scheme_type == "uniform"

    sch_18 = lib.get_scheme("sch_conf_18_sym64")
    assert sch_18 is not None
    assert sch_18.edge_offset_mm == 64.0
    assert validate_joint_scheme(sch_plain) == []
    assert validate_joint_scheme(sch_unif) == []
    assert validate_joint_scheme(sch_18) == []


def test_length_rules_resolve_unsorted_table_like_basis():
    """Таблица «Длина → Кол-во» сортируется по длине и выбирает минимальный порог >= длины стыка."""
    scheme = JointScheme(
        name="Тест таблицы",
        main_fastener=FastenerRef(fastener_id="fst_conf_7x50", name="Конфирмат"),
        min_joint_length_mm=20.0,
        length_rules=[
            LengthCountRule(700, 2),
            LengthCountRule(1400, 3),
            LengthCountRule(2100, 4),
            LengthCountRule(2800, 5),
            LengthCountRule(80, 1),
            LengthCountRule(0, 0),
        ],
    )
    assert scheme.resolve_main_count(15.0) == 0   # короче min_joint_length_mm
    assert scheme.resolve_main_count(20.0) == 1
    assert scheme.resolve_main_count(80.0) == 1
    assert scheme.resolve_main_count(81.0) == 2
    assert scheme.resolve_main_count(500.0) == 2
    assert scheme.resolve_main_count(700.0) == 2
    assert scheme.resolve_main_count(1000.0) == 3
    assert scheme.resolve_main_count(1400.0) == 3
    assert scheme.resolve_main_count(1800.0) == 4
    assert scheme.resolve_main_count(2600.0) == 5
    assert scheme.resolve_main_count(3600.0) == 5  # длиннее max правила -> макс. кол-во


def test_symmetric_fixed_and_unfixed_offset_and_percent():
    """Проверяет фиксированный отступ в мм и %, снятие фиксации, равномерную и от начала/конца схемы."""
    base_rules = [LengthCountRule(80, 1), LengthCountRule(700, 2), LengthCountRule(1400, 3)]
    main = FastenerRef(fastener_id="fst_conf_7x50", name="Конфирмат", diameter=7.0)

    # 1. Симметричная, фиксированный отступ 50 мм
    sch_mm = JointScheme(
        name="Sym50",
        main_fastener=main,
        scheme_type="symmetric",
        edge_offset_mm=50.0,
        edge_offset_percent=False,
        fix_edge_offset=True,
        length_rules=base_rules,
    )
    ts_2 = compute_scheme_main_positions_t(0.0, 500.0, sch_mm)
    assert len(ts_2) == 2
    assert abs(ts_2[0] - 50.0) < 1e-6 and abs(ts_2[1] - 450.0) < 1e-6

    ts_3 = compute_scheme_main_positions_t(0.0, 1000.0, sch_mm)
    assert [round(x, 4) for x in ts_3] == [50.0, 500.0, 950.0]

    ts_1 = compute_scheme_main_positions_t(0.0, 60.0, sch_mm)
    assert [round(x, 4) for x in ts_1] == [30.0]

    # 2. Отступ в % от длины стыка (10 % от 600 мм = 60 мм)
    sch_pct = sch_mm.clone()
    sch_pct.edge_offset_mm = 10.0
    sch_pct.edge_offset_percent = True
    ts_pct = compute_scheme_main_positions_t(0.0, 600.0, sch_pct)
    assert [round(x, 4) for x in ts_pct] == [60.0, 540.0]

    # 3. Нефиксированный отступ (fix_edge_offset=False): центры равных сегментов
    sch_unfixed = sch_mm.clone()
    sch_unfixed.fix_edge_offset = False
    ts_unf = compute_scheme_main_positions_t(0.0, 600.0, sch_unfixed)
    assert [round(x, 4) for x in ts_unf] == [150.0, 450.0]

    # 4. От начала / от конца стыка (1 крепёж)
    sch_start = sch_mm.clone()
    sch_start.scheme_type = "from_start"
    sch_start.edge_offset_mm = 25.0
    assert [round(x, 4) for x in compute_scheme_main_positions_t(0.0, 75.0, sch_start)] == [25.0]

    sch_end = sch_mm.clone()
    sch_end.scheme_type = "from_end"
    sch_end.edge_offset_mm = 25.0
    assert [round(x, 4) for x in compute_scheme_main_positions_t(0.0, 75.0, sch_end)] == [50.0]


def test_min_joint_length_and_width_filtering():
    """Стык короче min_joint_length_mm или уже min_joint_width_mm пропускается."""
    scheme = JointScheme(
        name="Мин. ограничения",
        main_fastener=FastenerRef(fastener_id="fst_conf_7x50", name="Конфирмат"),
        min_joint_length_mm=100.0,
        min_joint_width_mm=18.0,
        length_rules=[LengthCountRule(1000, 2)],
    )
    assert compute_scheme_main_positions_t(0.0, 80.0, scheme, joint_width_mm=22.0) == []
    assert compute_scheme_main_positions_t(0.0, 500.0, scheme, joint_width_mm=16.0) == []
    assert len(compute_scheme_main_positions_t(0.0, 500.0, scheme, joint_width_mm=18.0)) == 2


def _make_main_aux_test_scheme() -> JointScheme:
    return JointScheme(
        id="sch_test_combo",
        name="Конфирмат + Доп. крепёж 16 мм., (симетр.-50 мм.)",
        main_fastener=FastenerRef(
            fastener_id="ctor_conf_1",
            name="Конфирмат 7×50 мм, Zn",
            diameter=7.0,
            depth=38.0,
            drill_face_diameter=7.0,
            drill_edge_diameter=5.0,
            drill_edge_depth=38.0,
        ),
        aux_fastener=FastenerRef(
            fastener_id="ctor_aux_1",
            name="Доп. крепёж 8×35",
            diameter=8.0,
            depth=21.0,
            drill_face_diameter=8.0,
            drill_edge_diameter=8.0,
            drill_edge_depth=21.0,
        ),
        save_model_in_scheme=True,
        scheme_type="symmetric",
        edge_offset_mm=50.0,
        fix_edge_offset=True,
        aux_offset_mm=32.0,
        aux_symmetric_pair=False,
        min_joint_length_mm=20.0,
        length_rules=[
            LengthCountRule(80, 1),
            LengthCountRule(700, 2),
            LengthCountRule(1400, 3),
            LengthCountRule(2100, 4),
            LengthCountRule(2800, 5),
        ],
    )


def test_aux_fastener_inward_offset_32mm():
    """Доп. крепёж привязывается к каждому основному со смещением 32 мм к центру стыка; режим 1-2 симметрично."""
    sch = _make_main_aux_test_scheme()

    # Длина 500 мм: 2 основных (50, 450) -> 2 доп. к центру (82, 418)
    main_500 = compute_scheme_main_positions_t(0.0, 500.0, sch)
    aux_500 = compute_scheme_aux_positions_t(0.0, 500.0, main_500, sch)
    assert [round(x, 3) for x in main_500] == [50.0, 450.0]
    assert [round(t, 3) for t, _ in aux_500] == [82.0, 418.0]

    # Длина 1000 мм: 3 основных (50, 500, 950)
    # При aux_symmetric_pair=False у центрального 1 доп. (+32 -> 532)
    main_1000 = compute_scheme_main_positions_t(0.0, 1000.0, sch)
    aux_1000 = compute_scheme_aux_positions_t(0.0, 1000.0, main_1000, sch)
    assert [round(x, 3) for x in main_1000] == [50.0, 500.0, 950.0]
    assert [round(t, 3) for t, _ in aux_1000] == [82.0, 532.0, 918.0]

    # При aux_symmetric_pair=True у центрального 2 симметричных доп. (468 и 532)
    sch_sym2 = sch.clone()
    sch_sym2.aux_symmetric_pair = True
    aux_1000_sym2 = compute_scheme_aux_positions_t(0.0, 1000.0, main_1000, sch_sym2)
    assert [round(t, 3) for t, _ in aux_1000_sym2] == [82.0, 468.0, 532.0, 918.0]


def test_aux_fastener_short_joint_collision_and_dedup():
    """На коротком стыке пересекающиеся доп. крепежи схлопываются в 1 по центру и не наезжают на основные."""
    sch = JointScheme(
        name="Короткий стык",
        main_fastener=FastenerRef(fastener_id="ctor_conf_1", name="Конфирмат", diameter=7.0),
        aux_fastener=FastenerRef(fastener_id="ctor_aux_1", name="Доп. крепёж", diameter=8.0),
        save_model_in_scheme=True,
        edge_offset_mm=30.0,
        aux_offset_mm=32.0,
        length_rules=[LengthCountRule(500, 2)],
    )
    # Длина 130 мм: основные на 30 и 100 -> кандидаты доп. 62 и 68 (расстояние 6 < 10) -> 1 по центру на 65!
    main_ts = compute_scheme_main_positions_t(0.0, 130.0, sch)
    aux_ts = compute_scheme_aux_positions_t(0.0, 130.0, main_ts, sch)
    assert [round(x, 3) for x in main_ts] == [30.0, 100.0]
    assert len(aux_ts) == 1
    assert abs(aux_ts[0][0] - 65.0) < 1e-6


def test_evaluate_scheme_fasteners_world_coordinates_and_centerline():
    """evaluate_scheme_fasteners возвращает мировые координаты строго на центральной линии (s_mid)."""
    sch = _make_main_aux_test_scheme()

    joint = _make_stub_joint(length_mm=500.0, width_mm=16.0)
    placements = evaluate_scheme_fasteners(joint, sch)
    assert len(placements) == 4
    assert [p.role for p in placements] == ["main", "aux", "aux", "main"]
    assert [round(p.point[2], 3) for p in placements] == [50.0, 82.0, 418.0, 450.0]
    for p in placements:
        assert abs(p.point[0] - 16.0) < 1e-6
        assert abs(p.point[1] - 8.0) < 1e-6  # строго середина 16 мм стыка
    assert placements[0].fastener_id == "ctor_conf_1"
    assert placements[1].fastener_id == "ctor_aux_1"


def test_library_crud_validation_and_atomic_json_persistence(tmp_path: Path):
    """CRUD групп/подгрупп/схем, валидация и атомарное сохранение/загрузка JSON."""
    store = tmp_path / "joint_schemes.json"
    lib = default_joint_scheme_library()

    # Группа и подгруппа
    custom_grp = lib.add_group("Пользовательские")
    sub_grp = lib.add_group("Кухня 16 мм", parent_id=custom_grp.id)
    assert lib.rename_group(sub_grp.id, "Кухня 18 мм") is True
    assert lib.get_group(sub_grp.id).name == "Кухня 18 мм"

    # Дублирование и перенос схемы
    dup = lib.duplicate_scheme("sch_conf_16_sym50")
    assert dup is not None
    assert dup.id != "sch_conf_16_sym50"
    assert lib.move_scheme(dup.id, sub_grp.id) is True
    assert len(lib.list_schemes_in_group(sub_grp.id)) == 1
    assert len(lib.find_schemes("копия")) >= 1

    # Флаг save_model_in_scheme управляет сохранением параметров сверления в JSON схемы
    dup.save_model_in_scheme = True
    assert lib.update_scheme(dup) is True
    saved_dict = dup.to_dict()
    assert "drill_face_diameter" in saved_dict["main_fastener"]

    # Валидация
    bad = JointScheme(
        name="   ",
        main_fastener=FastenerRef(),
        edge_offset_mm=60.0,
        edge_offset_percent=True,
        length_rules=[],
    )
    errs = validate_joint_scheme(bad)
    assert len(errs) >= 3

    # Сохранение / загрузка / сброс
    save_joint_scheme_library(lib, custom_path=store)
    assert store.is_file()
    loaded = load_joint_scheme_library(custom_path=store)
    assert loaded.get_group(sub_grp.id) is not None
    assert loaded.get_scheme(dup.id) is not None
    assert loaded.get_scheme(dup.id).save_model_in_scheme is True

    # Удаление группы каскадно удаляет подгруппу и её схемы
    assert loaded.delete_group(custom_grp.id) is True
    assert loaded.get_group(sub_grp.id) is None
    assert loaded.get_scheme(dup.id) is None

    # Нельзя удалить последнюю группу
    single_grp_lib = JointSchemeLibrary(groups=[], schemes=[])
    assert len(single_grp_lib.groups) == 1
    assert single_grp_lib.delete_group(single_grp_lib.groups[0].id) is False

    # Сброс удаляет файл и восстанавливает встроенную библиотеку
    reset_lib = reset_joint_scheme_library(custom_path=store)
    assert not store.is_file()
    assert reset_lib.get_scheme("sch_conf_16_sym50") is not None


# ── Интеграционные тесты с domain.joint / Panel / project_io (требуют numpy) ───


def test_joint_record_from_scheme_drills_main_and_aux_and_roundtrips(tmp_path: Path):
    """JointRecord.from_scheme сверлит и конфирматы, и шканты, пересчитывается при ресайзе и сохраняется в .b3d."""
    from domain.hole_nav import HoleHit, describe_hole_hit
    from domain.joint import (
        JOINT_SCHEME_PRESET_ID,
        JointRecord,
        apply_joints,
        get_joint_fastener_items,
        is_scheme_joint_record,
        is_single_joint_record,
    )
    from infra.project_io import load_project, save_project
    from models.panel import Block, Panel
    from ui.panels.joints_panel import JointsPanelWidget

    sch = _make_main_aux_test_scheme()

    block = Block("Корпус")
    side = Panel("Боковина", 0.0, 0.0, 0.0, 16.0, 720.0, 500.0, rebuild=False)
    bottom = Panel("Дно", 16.0, 0.0, 0.0, 568.0, 16.0, 500.0, rebuild=False)
    block.add_panel(side)
    block.add_panel(bottom)

    jr = JointRecord.from_scheme(sch, side.uid, bottom.uid)
    assert jr.preset_id == JOINT_SCHEME_PRESET_ID
    assert is_scheme_joint_record(jr) is True
    assert is_single_joint_record(jr) is False
    block.add_joint(jr, apply=True)

    # На стыке 500 мм: 2 основных (50, 450) + 2 доп. (82, 418) = 4 отверстия в каждой детали
    assert len(side.holes) == 4
    assert len(bottom.holes) == 4
    zs = sorted(round(float(h[2]), 2) for h in bottom.holes)
    assert zs == [50.0, 82.0, 418.0, 450.0]

    # В торце дна: основной Ø5 мм (r=2.5), доп. Ø8 мм (r=4.0)
    radii_by_z = {round(float(h[2]), 1): round(float(h[3]), 2) for h in bottom.holes}
    assert radii_by_z[50.0] == 2.5
    assert radii_by_z[450.0] == 2.5
    assert radii_by_z[82.0] == 4.0
    assert radii_by_z[418.0] == 4.0

    # В структуре модели перечисляются оба типа крепежа
    items = get_joint_fastener_items(jr, [block])
    assert len(items) == 4
    names = [it["name"] for it in items]
    assert any("Конфирмат" in n for n in names)
    assert any("Доп. крепёж" in n for n in names)

    # Форматирование в панели «Стыки» и подсказке отверстия использует имя схемы
    fmt = JointsPanelWidget._format_joint_item(block, jr)
    assert sch.name in fmt
    hit = HoleHit(
        block=block,
        panel=bottom,
        hole_index=0,
        hole=tuple(bottom.holes[0]),
        kind="joint",
        owner_uid=jr.uid,
        world_p0=(16.0, 8.0, 50.0),
        world_p1=(54.0, 8.0, 50.0),
        world_mid=(35.0, 8.0, 50.0),
        ray_t=100.0,
        screen_dist_px=1.0,
    )
    assert sch.name in describe_hole_hit(hit, blocks=[block])

    # Ресайз до 1000 мм -> по таблице становится 3 конфирмата + 3 шканта = 6 отверстий
    side.depth = 1000.0
    bottom.depth = 1000.0
    apply_joints(block, rebuild_geometry=False)
    assert len(bottom.holes) == 6
    assert sorted(round(float(h[2]), 2) for h in bottom.holes) == [50.0, 82.0, 500.0, 532.0, 918.0, 950.0]

    # Круговой save -> load .b3d сохраняет схему и все 6 отверстий
    proj_file = tmp_path / "scheme_joint.b3d"
    save_project(proj_file, [block], project_name="scheme_joint")
    loaded = load_project(proj_file)
    lb = loaded.blocks[0]
    assert len(lb.joints) == 1
    assert is_scheme_joint_record(lb.joints[0]) is True
    loaded_bottom = [p for p in lb.panels if p.name == "Дно"][0]
    assert len(loaded_bottom.holes) == 6
    assert sorted(round(float(h[2]), 2) for h in loaded_bottom.holes) == [50.0, 82.0, 500.0, 532.0, 918.0, 950.0]
