# Архитектура NestCraft Studio

## 1. Шестислойный направленный ациклический граф (DAG)

Код разделён на шесть корневых пакетов со строгим направлением зависимостей **только сверху вниз** (проверяется автоматически в `tests/test_architecture.py`):

```text
ui/       PyQt6, OpenGL 3.3 Core, диалоги, доки, тема  → app, infra, domain, cad, models
app/      AppContext, SceneController, undo, clipboard, → infra, domain, cad, models
          BackgroundTaskManager, GeometryService
infra/    project_io / serializer / migrations, каталог → domain, cad, models
          SQLite, recent_files, логи, версии, _qt_compat
domain/   стыки, присадка, схемы крепежа, ассоциации,   → cad, models
          формулы, драйверы, валидация, issues, рулетка
cad/      build123d / OpenCASCADE B-Rep, 3D-математика, → models
          триангуляция помещения, массивы и зеркало
models/   чистые структуры данных (Panel, Block,        → только stdlib (+ numpy для OBB)
          ParametricCabinet, BoundingFrame, Room*)
```

### Основные правила границ
- Исторический пакет `core/` расформирован и запрещён к повторному созданию.
- Нижние слои (`models/`, `domain/`) взаимодействуют с верхними только через инверсию зависимостей: `models/hooks.py` и `domain/ports.py`.
- Ленивые импорты внутри функций допускаются только для тяжёлых или платформенных библиотек (`build123d`, `PyQt6`, `OpenGL`, `winreg`/WinAPI), но не для обхода циклов между модулями проекта.
- Лимит размера модуля: ориентир — до 600 строк, жёсткий предел — 900 строк.

Подробная карта всех модулей и их публичного API поддерживается в [`../PROJECT_MAP.MD`](../PROJECT_MAP.MD).

---

## 2. Композиция сервисов (`AppContext`)

Точка композиции находится в `app/context.py`:
- **`AppContext.create_default()`** — рабочий режим приложения (связывает `CatalogService`, `GeometryService`, `SceneController` и `BackgroundTaskManager`). При ошибке инициализации на старте `main.py` показывает критический диалог с путём к лог-файлу и завершает процесс.
- **`AppContext.create_isolated(db_path)`** — изолированный контекст с отдельной временной БД SQLite для тестов (через `with AppContext.create_isolated(...):`), не трогающий глобальные синглтоны.

---

## 3. Конвейер B-Rep геометрии (`CADKernel` и `GeometryService`)

1. При изменении размеров или позы панели `Panel` пересчитывается через `GeometryService.request_rebuild`:
   - если габариты/поза изменились или меша ещё нет — сразу строится лёгкое OBB/AABB-превью (`CADKernel.make_aabb_mesh`), чтобы не блокировать сцену;
   - если меняются только вырезы на прежней позе — удерживается предыдущий меш и GPU-буфер до завершения пересборки.
2. Построение точной B-Rep сетки (`cad/cad_kernel.py`) сериализуется глобальным `OCC_LOCK`:
   - **пустые плиты без вырезов** уходят в фоновый однопоточный `QThreadPool` (`RebuildRunnable`);
   - **панели с пазами или отверстиями** перестраиваются синхронно в вызывающем потоке (см. заметку о будущем измерении/оптимизации в [`ROADMAP.md`](ROADMAP.md)).
3. Порядок поворотов в `build123d`: `Extrinsic.XYZ`, углы в градусах вокруг центра детали.
4. Глухие отверстия и сквозной распил: вылет режущего цилиндра (`0.5 мм`) применяется только на открытых торцах входа, чтобы слепые отверстия не пробивали панель насквозь.

---

## 4. 3D-вьюпорт (OpenGL 3.3 Core)

- В `main.py` до создания `QApplication` запрашивается `QSurfaceFormat` версии **3.3 Core Profile** (depth 24, stencil 8, MSAA 4x).
- Шейдеры (`ui/viewport_core/shaders.py`) и управление VAO/VBO/EBO (`ui/viewport_core/gl_resources.py`) работают только при активном GL-контексте (`initializeGL` / `paintGL` / `makeCurrent`–`doneCurrent`).
- При отсутствии OpenGL 3.3 или ошибке компиляции шейдеров `initializeGL` логирует `GL_VERSION`, `GL_RENDERER` и `GL_VENDOR`, переводит вьюпорт в безопасное неактивное состояние (`_gl_ready = False`) и один раз выводит диагностическое сообщение (`ui/gl_diagnostics.py`).
- Отложенное удаление GL-буферов складывается в очередь `_gpu_delete_queue` и выполняется в `paintGL` (где контекст гарантированно активен).
