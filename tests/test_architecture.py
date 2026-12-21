"""Автоматические архитектурные тесты NestCraft Studio (6-слойная архитектура).

Проверяют без запуска Qt и build123d:
1. Отсутствие удалённого легаси-пакета `core/`.
2. Границы шестислойной архитектуры (`models` → `cad` → `domain` → `infra` → `app` → `ui`)
   — включая ленивые импорты внутри функций.
3. Запрет Qt / OpenGL в чистых слоях и запрет build123d / OCP вне `cad/`.
4. Отсутствие циклов верхнеуровневых импортов между модулями проекта.
5. Лимит размера модулей (900 строк) с механизмом «храповика» (baseline) для
   ещё не разбитых легаси-модулей: их размер может только уменьшаться.
6. Отсутствие «мёртвых» неиспользуемых приватных классов верхнего уровня.
7. Актуальность архитектурного раздела в AGENTS.md.
"""

from __future__ import annotations

import ast
from collections import Counter, defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent

# Шесть корневых слоёв проекта
KNOWN_LAYERS: tuple[str, ...] = ("models", "cad", "domain", "infra", "app", "ui")

# Матрица разрешённых межслойных импортов (импорт внутри своего слоя разрешён всегда)
ALLOWED_LAYER_IMPORTS: dict[str, frozenset[str]] = {
    "models": frozenset(),
    "cad": frozenset({"models"}),
    "domain": frozenset({"models", "cad"}),
    "infra": frozenset({"models", "cad", "domain"}),
    "app": frozenset({"models", "cad", "domain", "infra"}),
    "ui": frozenset({"models", "cad", "domain", "infra", "app"}),
}

# Запрещённые внешние библиотеки в чистых слоях (проверяются и ленивые импорты)
FORBIDDEN_EXTERNALS_BY_LAYER: dict[str, frozenset[str]] = {
    "models": frozenset({"PyQt6", "PySide6", "OpenGL", "build123d", "OCP"}),
    "cad": frozenset({"PyQt6", "PySide6", "OpenGL"}),
    "domain": frozenset({"PyQt6", "PySide6", "OpenGL", "build123d", "OCP"}),
    "infra": frozenset({"OpenGL", "build123d", "OCP"}),
}

# Обратные межслойные импорты полностью устранены на Этапе 2 (строгий DAG).
LEGACY_REVERSE_IMPORT_BASELINE: dict[tuple[str, str], int] = {}

# Жёсткий лимит строк для новых и уже декомпозированных модулей (AGENTS.md §1.3)
MAX_MODULE_LINES = 900

# Храповик размера крупных легаси-модулей: после Этапа 5 все модули всех 6 слоёв <= 900 строк.
LEGACY_LINE_LIMIT_BASELINE: dict[str, int] = {}

# Храповик ленивых внутренних импортов (AGENTS.md §1.3): число можно только уменьшать.
LEGACY_LAZY_IMPORT_BASELINE: dict[str, int] = {
    "app/background_tasks.py": 2,
    "app/clipboard.py": 4,
    "app/scene_controller.py": 2,
    "app/undo.py": 10,
    "app/undo_joint_cmds.py": 12,
    "app/undo_panel_cmds.py": 15,
    "domain/drivers.py": 1,
    "domain/issues.py": 3,
    "domain/joint.py": 2,
    "domain/joint_records.py": 4,
    "domain/joint_schemes.py": 1,
    "domain/joint_schemes_eval.py": 1,
    "infra/project_migrations.py": 3,
    "ui/catalog_browser.py": 1,
    "ui/catalog_browser_actions.py": 5,
    "ui/dialogs.py": 5,
    "ui/icon_utils.py": 1,
    "ui/main_window_core/menus_toolbars.py": 2,
    "ui/main_window_core/modeling_tasks.py": 5,
    "ui/main_window_core/project_io_actions.py": 1,
    "ui/main_window_core/selection_props.py": 4,
    "ui/main_window_core/tools_catalog.py": 5,
    "ui/material_dialog.py": 2,
    "ui/panels/assoc_panel.py": 4,
    "ui/panels/joints_panel.py": 6,
    "ui/panels/properties_joint_views.py": 3,
    "ui/panels/properties_panel.py": 5,
    "ui/viewcube.py": 1,
    "ui/viewport_core/keyboard_events.py": 1,
    "ui/viewport_core/mouse_press_move.py": 4,
}

# Циклы импортов (включая ленивые) полностью устранены во всех слоях (строгий DAG).
KNOWN_LAZY_IMPORT_CYCLES: tuple[frozenset[str], ...] = ()


def _iter_layer_files() -> list[tuple[str, Path]]:
    """Возвращает пары (слой, путь) для всех Python-файлов шести корневых слоёв."""
    result: list[tuple[str, Path]] = []
    for layer in KNOWN_LAYERS:
        layer_dir = ROOT_DIR / layer
        assert layer_dir.is_dir(), f"Ожидался корневой пакет слоя '{layer}/'"
        for py_file in sorted(layer_dir.rglob("*.py")):
            result.append((layer, py_file))
    return result


def _module_name(py_file: Path) -> str:
    rel = py_file.relative_to(ROOT_DIR).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _extract_imports(tree: ast.Module, *, skip_type_checking: bool = False) -> list[tuple[int, str, bool]]:
    """Извлекает все импорты модуля: (номер_строки, имя_модуля, is_top_level)."""
    found: list[tuple[int, str, bool]] = []

    class _Visitor(ast.NodeVisitor):
        def __init__(self) -> None:
            self._func_depth = 0
            self._tc_depth = 0

        def visit_If(self, node: ast.If) -> None:
            is_tc = (
                isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING"
            ) or (
                isinstance(node.test, ast.Attribute) and node.test.attr == "TYPE_CHECKING"
            )
            if skip_type_checking and is_tc:
                self._tc_depth += 1
                self.generic_visit(node)
                self._tc_depth -= 1
            else:
                self.generic_visit(node)

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            self._func_depth += 1
            self.generic_visit(node)
            self._func_depth -= 1

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            self._func_depth += 1
            self.generic_visit(node)
            self._func_depth -= 1

        def visit_Import(self, node: ast.Import) -> None:
            if self._tc_depth > 0:
                return
            for alias in node.names:
                found.append((node.lineno, alias.name, self._func_depth == 0))

        def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
            if self._tc_depth > 0:
                return
            if node.level == 0 and node.module:
                found.append((node.lineno, node.module, self._func_depth == 0))

    _Visitor().visit(tree)
    return found


def test_legacy_core_directory_removed() -> None:
    """Исторический пакет `core/` расформирован и не должен возвращаться в корень проекта."""
    assert not (ROOT_DIR / "core").exists(), "Пакет core/ расформирован — используйте целевые слои"


def test_layer_import_boundaries() -> None:
    """Импорты между слоями (включая ленивые) строго соблюдают направленный граф зависимостей."""
    violations: list[str] = []
    reverse_counts: Counter[tuple[str, str]] = Counter()

    for layer, py_file in _iter_layer_files():
        rel = py_file.relative_to(ROOT_DIR).as_posix()
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
        allowed = ALLOWED_LAYER_IMPORTS[layer]

        for lineno, target_mod, is_top_level in _extract_imports(tree):
            target_layer = target_mod.split(".")[0]
            if target_layer == "core":
                violations.append(f"{rel}:{lineno}: устаревший импорт из удалённого core ('{target_mod}')")
                continue
            if target_layer not in KNOWN_LAYERS or target_layer == layer:
                continue
            if target_layer in allowed:
                continue

            key = (rel, target_layer)
            if key in LEGACY_REVERSE_IMPORT_BASELINE:
                reverse_counts[key] += 1
            else:
                kind = "top-level" if is_top_level else "lazy"
                violations.append(
                    f"{rel}:{lineno}: запрещённый {kind}-импорт '{target_mod}' "
                    f"(слой '{layer}' не может импортировать '{target_layer}')"
                )

    for key, limit in LEGACY_REVERSE_IMPORT_BASELINE.items():
        actual = reverse_counts.get(key, 0)
        if actual > limit:
            violations.append(
                f"{key[0]}: число обратных импортов в '{key[1]}' выросло ({actual} > {limit})"
            )
        elif actual == 0:
            violations.append(
                f"Устаревшая запись в LEGACY_REVERSE_IMPORT_BASELINE для {key}: "
                "обратных импортов больше нет — удалите запись"
            )

    assert not violations, "Нарушены границы слоёв архитектуры:\n  " + "\n  ".join(violations)


def test_no_forbidden_external_deps_in_pure_layers() -> None:
    """Чистые слои не зависят от запрещённых внешних библиотек (PyQt6, OpenGL, build123d)."""
    violations: list[str] = []

    for layer, py_file in _iter_layer_files():
        forbidden = FORBIDDEN_EXTERNALS_BY_LAYER.get(layer)
        if not forbidden:
            continue
        rel = py_file.relative_to(ROOT_DIR).as_posix()
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
        for lineno, target_mod, _is_top_level in _extract_imports(tree):
            root_pkg = target_mod.split(".")[0]
            if root_pkg in forbidden:
                violations.append(
                    f"{rel}:{lineno}: слой '{layer}' не должен импортировать '{target_mod}'"
                )

    assert not violations, "Запрещённые внешние зависимости в чистых слоях:\n  " + "\n  ".join(
        violations
    )


def test_no_top_level_import_cycles() -> None:
    """Граф верхнеуровневых импортов продакшен-модулей не содержит циклов."""
    edges: dict[str, set[str]] = defaultdict(set)
    all_mods: set[str] = set()

    for _layer, py_file in _iter_layer_files():
        mod = _module_name(py_file)
        all_mods.add(mod)
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for _lineno, target_mod, is_top_level in _extract_imports(tree):
            if not is_top_level:
                continue
            target_layer = target_mod.split(".")[0]
            if target_layer in KNOWN_LAYERS:
                edges[mod].add(target_mod)

    # 0 = не посещён, 1 = в текущем стеке DFS, 2 = полностью обработан
    state: dict[str, int] = {}
    stack: list[str] = []
    cycles: list[str] = []

    def _dfs(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for nxt in sorted(edges.get(node, ())):
            if nxt not in all_mods:
                continue
            st = state.get(nxt, 0)
            if st == 1:
                idx = stack.index(nxt)
                cycles.append(" -> ".join(stack[idx:] + [nxt]))
            elif st == 0:
                _dfs(nxt)
        stack.pop()
        state[node] = 2

    for mod in sorted(all_mods):
        if state.get(mod, 0) == 0:
            _dfs(mod)

    assert not cycles, "Найдены циклы верхнеуровневых импортов:\n  " + "\n  ".join(cycles)


def test_module_line_limits_and_ratchet() -> None:
    """Новые модули <= 900 строк; легаси-модули не превышают свой зафиксированный baseline."""
    errors: list[str] = []
    seen_files: dict[str, int] = {}

    for _layer, py_file in _iter_layer_files():
        rel = py_file.relative_to(ROOT_DIR).as_posix()
        line_count = len(py_file.read_text(encoding="utf-8").splitlines())
        seen_files[rel] = line_count

        limit = LEGACY_LINE_LIMIT_BASELINE.get(rel, MAX_MODULE_LINES)
        if line_count > limit:
            errors.append(
                f"{rel}: {line_count} строк превышает допустимый предел {limit} "
                "(разбейте модуль вместо его дальнейшего раздувания)"
            )

    for rel, limit in LEGACY_LINE_LIMIT_BASELINE.items():
        if rel not in seen_files:
            errors.append(
                f"Устаревшая запись в LEGACY_LINE_LIMIT_BASELINE: файл '{rel}' больше не существует"
            )
        elif seen_files[rel] <= MAX_MODULE_LINES:
            errors.append(
                f"Файл '{rel}' уже укладывается в лимит ({seen_files[rel]} <= {MAX_MODULE_LINES}): "
                "удалите его из LEGACY_LINE_LIMIT_BASELINE"
            )
        elif limit <= MAX_MODULE_LINES:
            errors.append(
                f"Некорректный baseline для '{rel}' ({limit} <= {MAX_MODULE_LINES}): удалите запись"
            )

    assert not errors, "Нарушения лимита размера модулей:\n  " + "\n  ".join(errors)


def test_no_dead_private_top_level_classes() -> None:
    """В продакшен-коде нет неиспользуемых приватных классов верхнего уровня (class _Foo)."""
    prod_files = [py_file for _layer, py_file in _iter_layer_files()]
    main_py = ROOT_DIR / "main.py"
    if main_py.is_file():
        prod_files.append(main_py)

    search_files = list(prod_files)
    tests_dir = ROOT_DIR / "tests"
    if tests_dir.is_dir():
        search_files.extend(sorted(tests_dir.rglob("*.py")))

    all_trees: dict[Path, ast.Module] = {}
    for fpath in search_files:
        all_trees[fpath] = ast.parse(fpath.read_text(encoding="utf-8"), filename=str(fpath))

    ref_counts: Counter[str] = Counter()
    for tree in all_trees.values():
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                ref_counts[node.id] += 1
            elif isinstance(node, ast.Attribute):
                ref_counts[node.attr] += 1

    dead_classes: list[str] = []
    for py_file in prod_files:
        tree = all_trees[py_file]
        rel = py_file.relative_to(ROOT_DIR).as_posix()
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name.startswith("_"):
                if ref_counts[node.name] == 0:
                    dead_classes.append(f"{rel}:{node.lineno}: неиспользуемый класс '{node.name}'")

    assert not dead_classes, "Обнаружены мёртвые приватные классы:\n  " + "\n  ".join(dead_classes)


def test_agents_md_documents_six_layer_architecture() -> None:
    """AGENTS.md закрепляет шестислойную архитектуру, лимит строк и автотесты архитектуры."""
    agents_path = ROOT_DIR / "AGENTS.md"
    assert agents_path.is_file(), "Отсутствует AGENTS.md в корне проекта"
    text = agents_path.read_text(encoding="utf-8")

    for token in ("models/", "cad/", "domain/", "infra/", "app/", "ui/", "900", "test_architecture.py"):
        assert token in text, f"В AGENTS.md отсутствует обязательное правило/упоминание '{token}'"


def test_lazy_internal_imports_ratchet() -> None:
    """Количество ленивых внутренних импортов не растёт сверх зафиксированного baseline."""
    actual_counts: Counter[str] = Counter()
    seen_files: set[str] = set()

    for _layer, py_file in _iter_layer_files():
        rel = py_file.relative_to(ROOT_DIR).as_posix()
        seen_files.add(rel)
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
        for _lineno, target_mod, is_top_level in _extract_imports(tree, skip_type_checking=True):
            if is_top_level:
                continue
            if target_mod.split(".")[0] in KNOWN_LAYERS:
                actual_counts[rel] += 1

    errors: list[str] = []
    for rel, cnt in sorted(actual_counts.items()):
        limit = LEGACY_LAZY_IMPORT_BASELINE.get(rel, 0)
        if cnt > limit:
            errors.append(
                f"{rel}: ленивых внутренних импортов {cnt} > допустимых {limit} "
                "(используйте верхнеуровневый импорт или инверсию зависимостей)"
            )

    for rel, limit in sorted(LEGACY_LAZY_IMPORT_BASELINE.items()):
        if rel not in seen_files:
            errors.append(f"Устаревшая запись в LEGACY_LAZY_IMPORT_BASELINE: '{rel}' не найден")
        elif actual_counts.get(rel, 0) == 0:
            errors.append(
                f"В '{rel}' больше нет ленивых внутренних импортов — удалите запись из LEGACY_LAZY_IMPORT_BASELINE"
            )
        elif limit <= 0:
            errors.append(f"Некорректный baseline {limit} для '{rel}'")

    assert not errors, "Нарушен храповик ленивых внутренних импортов:\n  " + "\n  ".join(errors)


def test_no_new_import_cycles_including_lazy() -> None:
    """Полный граф импортов (top-level + lazy) не содержит новых циклов сверх KNOWN_LAZY_IMPORT_CYCLES."""
    edges: dict[str, set[str]] = defaultdict(set)
    all_mods: set[str] = set()

    for _layer, py_file in _iter_layer_files():
        mod = _module_name(py_file)
        all_mods.add(mod)
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for _lineno, target_mod, _is_top_level in _extract_imports(tree, skip_type_checking=True):
            if target_mod.split(".")[0] in KNOWN_LAYERS:
                edges[mod].add(target_mod)

    # Алгоритм Тарьяна для компонент сильной связности
    idx_counter = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    sccs: list[frozenset[str]] = []

    def _strongconnect(node: str) -> None:
        nonlocal idx_counter
        indices[node] = lowlink[node] = idx_counter
        idx_counter += 1
        stack.append(node)
        on_stack.add(node)
        for nxt in sorted(edges.get(node, ())):
            if nxt not in all_mods:
                continue
            if nxt not in indices:
                _strongconnect(nxt)
                lowlink[node] = min(lowlink[node], lowlink[nxt])
            elif nxt in on_stack:
                lowlink[node] = min(lowlink[node], indices[nxt])
        if lowlink[node] == indices[node]:
            comp: list[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == node:
                    break
            if len(comp) > 1 or node in edges.get(node, ()):
                sccs.append(frozenset(comp))

    for mod in sorted(all_mods):
        if mod not in indices:
            _strongconnect(mod)

    known_set = set(KNOWN_LAZY_IMPORT_CYCLES)
    actual_set = set(sccs)
    unexpected = [sorted(c) for c in actual_set - known_set]
    resolved = [sorted(c) for c in known_set - actual_set]

    errors: list[str] = []
    if unexpected:
        errors.append(f"Новые циклы импортов (включая ленивые): {unexpected}")
    if resolved:
        errors.append(f"Устранённые циклы остались в KNOWN_LAZY_IMPORT_CYCLES: {resolved}")
    assert not errors, "\n".join(errors)
