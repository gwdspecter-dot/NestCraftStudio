# Руководство разработчика

## 1. Настройка окружения

Требования: **Python 3.11+**, поддержка **OpenGL 3.3 Core** (для запуска GUI и 3D-вьюпорта).

```bash
cd nestcraft_studio
python3 -m venv venv
source venv/bin/activate        # Windows PowerShell: .\venv\Scripts\Activate.ps1

pip install --upgrade pip
pip install -r requirements-dev.txt
```

В безголовом окружении Linux для PyQt6 требуются системные библиотеки (список совпадает с `.github/workflows/tests.yml`): `libegl1`, `libgl1`, `libxkbcommon0`, `libdbus-1-3`, `libxcb-cursor0`, `libxcb-icccm4`, `libxcb-image0`, `libxcb-keysyms1`, `libxcb-render-util0`, `libxcb-shape0`, `libxcb-xinerama0`, `libxcb-xfixes0`, `libx11-xcb1`.

### Pre-commit хуки

В `.pre-commit-config.yaml` подключены `ruff` (`--fix`) и `mypy` по слоям `models cad domain infra app`. Хук `ruff-format` отключён намеренно, чтобы избегать массового переформатирования репозитория.

```bash
pre-commit install
```

---

## 2. Проверки и тесты

Перед коммитом и PR в CI (`.github/workflows/tests.yml`) выполняются:

```bash
# 1. Линтер (включая main.py)
ruff check models cad domain infra app ui tests main.py

# 2. Проверка типов (блокирующая в CI)
mypy models cad domain infra app

# 3. Быстрые unit-, интеграционные и архитектурные тесты
QT_QPA_PLATFORM=offscreen pytest -m "not slow and not gui"

# 4. GUI-тесты (PyQt6 offscreen)
QT_QPA_PLATFORM=offscreen pytest -m gui

# 5. Архитектурные границы слоёв и лимиты размера модулей
pytest tests/test_architecture.py

# 6. Тесты на реальном ядре build123d / OpenCASCADE (при правках cad/, сверления, поворотов)
QT_QPA_PLATFORM=offscreen pytest -m slow --ignore=tests/test_theme.py
```

---

## 3. Что не проверяется автоматически в headless-CI

- Живой рендер **OpenGL 3.3 Core** (`initializeGL`, шейдеры, `GL_CLIP_DISTANCE0`, `stencil`-заглушки сечения, прозрачность) — нужно проверять вручную на реальных видеокартах (Intel и AMD).
- Нативный реестр Windows и ассоциации `.ncs` проверяются частично (в CI выделена отдельная job `windows-pid` для `test_pid_alive_1_1.py` и `test_pid_start_1_3.py`).

---

## 4. Сборка архива исходников

Для упаковки чистой поставки без `__pycache__`, кэшей тестов/линтеров, логов и рабочих `.db`:

```bash
./scripts/pack_src.sh
```

Гигиена исключений в `pack_src.sh` и `.gitignore` автоматически контролируется в `tests/test_pack_hygiene_1_6.py`.

---

## 5. Чеклист перед релизом новой версии

1. Обновить `APP_VERSION` (и при необходимости `FORMAT_VERSION` с миграцией) в `infra/version.py`.
2. Синхронизировать версию в `pyproject.toml`, `README.md`, `scripts/pack_src.sh`.
3. Перенести изменения из `## [Unreleased]` в `CHANGELOG.md` под заголовком новой версии и обновить `RELEASE_NOTES.md` (для окна «Что нового», без технических путей `.py` и `tests/` — проверяется в `tests/test_changelog.py`).
4. Убедиться, что все проверки из раздела 2 зелёные.
