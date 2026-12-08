"""Тесты изоляции слоёв и механизмов инверсии зависимостей (Этап 2 архитектуры).

Проверяют без Qt и build123d:
- models/issue.py — единый класс Issue для cad/room_geometry и domain/issues;
- models/hooks.py — работу Panel/Block в изолированном режиме и при регистрации хуков;
- domain/ports.py — провайдеры каталога и user_data_dir (включая fallback без infra);
- domain/relations.py — координатор пересчёта стыков и ассоциаций без app/undo;
- нулевой LEGACY_REVERSE_IMPORT_BASELINE в tests/test_architecture.py.
"""

from __future__ import annotations

from pathlib import Path

from domain import ports as domain_ports
from domain.issues import Issue as DomainIssue
from domain.relations import reapply_block_features, reapply_panel_block_features
from models import hooks as model_hooks
from models.issue import Issue as ModelIssue
from models.panel import Block, Panel
from tests import test_architecture


def test_reverse_import_baseline_is_empty() -> None:
    """На Этапе 2 все обратные межслойные импорты устранены."""
    assert test_architecture.LEGACY_REVERSE_IMPORT_BASELINE == {}


def test_issue_identity_shared_between_models_cad_and_domain() -> None:
    """models.issue.Issue, cad.room_geometry.Issue и domain.issues.Issue — один класс."""
    from cad.room_geometry import Issue as CadIssue

    assert ModelIssue is DomainIssue
    assert ModelIssue is CadIssue
    err = ModelIssue(severity="error", panel_uid="u1", code="c1", message="Тест")
    assert err.format_line() == "[Ошибка] Тест"


def test_domain_ports_data_dir_and_catalog_providers() -> None:
    """Порты domain.ports поддерживают регистрацию провайдеров и безопасный fallback."""
    prev_dir = domain_ports._data_dir_provider
    prev_cat = domain_ports._catalog_provider
    try:
        domain_ports.register_data_dir_provider(None)
        fallback = domain_ports.get_user_data_dir()
        assert isinstance(fallback, Path)
        assert "NestCraft" in str(fallback)

        custom = Path("/tmp/nestcraft_stage2_test_dir")
        domain_ports.register_data_dir_provider(lambda: custom)
        assert domain_ports.get_user_data_dir() == custom

        domain_ports.register_catalog_provider(None)
        assert domain_ports.get_catalog(auto_init=False) is None
        assert domain_ports.get_catalog(auto_init=True) is None

        calls: list[bool] = []
        sentinel = object()

        def _fake_provider(auto_init: bool):
            calls.append(auto_init)
            return sentinel if auto_init else None

        domain_ports.register_catalog_provider(_fake_provider)
        assert domain_ports.get_catalog(auto_init=False) is None
        assert domain_ports.get_catalog(auto_init=True) is sentinel
        assert calls == [False, True]
    finally:
        domain_ports.register_data_dir_provider(prev_dir)
        domain_ports.register_catalog_provider(prev_cat)


def test_models_hooks_isolated_manual_holes_and_controller_binding() -> None:
    """models/hooks работает без регистрации верхних слоёв и корректно связывает контроллер."""
    prev_manual = model_hooks._manual_holes_fn
    prev_factory = model_hooks._controller_factory
    prev_sc = Panel._scene_controller
    prev_unbound = Panel._controller_unbound
    try:
        model_hooks._manual_holes_fn = None
        p = Panel("Деталь", 0, 0, 0, 600, 400, 16, rebuild=False)
        manual_h = (50.0, 50.0, 0.0, 2.5, 12.0, "Z")
        joint_h = (100.0, 50.0, 0.0, 2.5, 12.0, "Z", "j_uid_1")
        assoc_h = (150.0, 50.0, 0.0, 2.5, 12.0, "Z", "a:ref_1")
        p.holes = [manual_h, joint_h, assoc_h]
        assert p.get_manual_holes() == [manual_h]

        bound_calls: list[bool] = []

        class _FakeController:
            def bind_to_panel_class(self) -> None:
                bound_calls.append(True)
                Panel._scene_controller = self
                Panel._controller_unbound = False

        fake = _FakeController()
        Panel._scene_controller = None
        Panel._controller_unbound = True
        model_hooks.register_controller_factory(lambda: fake)
        assert Panel._get_controller() is None

        res = Panel.ensure_controller_bound()
        assert res is fake
        assert bound_calls == [True]
        assert Panel._scene_controller is fake
        assert Panel._controller_unbound is False
    finally:
        model_hooks._manual_holes_fn = prev_manual
        model_hooks.register_controller_factory(prev_factory)
        Panel._scene_controller = prev_sc
        Panel._controller_unbound = prev_unbound


def test_domain_relations_and_undo_delegate_are_unified() -> None:
    """app.undo._reapply_panel_block_joints ссылается на domain.relations.reapply_panel_block_features."""
    from app.undo import _reapply_panel_block_joints

    assert _reapply_panel_block_joints is reapply_panel_block_features

    # Безопасный no-op на пустом блоке и панели без блока
    empty_block = Block("Пустой")
    reapply_block_features(empty_block)
    p = Panel("Отдельная", 0, 0, 0, 200, 200, 16, rebuild=False)
    reapply_panel_block_features(p)
