<p align="center">
  <b>Русский</b> · <a href="README.en.md">English</a>
</p>

<h1 align="center">NestCraft Studio</h1>

<p align="center">
  <b>Открытая параметрическая 3D-САПР для проектирования корпусной мебели.</b><br>
  Локальная работа без облака и подписок — на реальном твердотельном ядре <b>B-Rep (OpenCASCADE)</b>, <b>PyQt6</b> и <b>OpenGL 3.3 Core</b>.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-0.0.29-orange" alt="Version 0.0.29" height="20">
  <img src="https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+" height="20">
  <img src="https://img.shields.io/badge/UI-PyQt6%20%C2%B7%20OpenGL%203.3-2563EB" alt="PyQt6 OpenGL 3.3" height="20">
  <img src="https://img.shields.io/badge/kernel-build123d%20(B--Rep)-16A34A" alt="build123d B-Rep" height="20">
  <a href="https://github.com/gwdspecter-dot/NestCraftStudio/actions/workflows/tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/gwdspecter-dot/NestCraftStudio/tests.yml?label=tests" alt="Tests" height="20"></a>
  <img src="https://img.shields.io/badge/license-MIT-lightgrey" alt="MIT License" height="20">
</p>

<div align="center">

Текущая версия приложения: **`0.0.29`** · Версия формата проекта `.ncs`: **`0.0.18`**

</div>

<p align="center">
  <img src="docs/assets/demo.gif" alt="Демонстрация работы в NestCraft Studio" width="100%">
</p>

---

## Возможности

| Область | Что умеет NestCraft Studio |
|:---|:---|
| **Параметрическое моделирование** | Панели с произвольным поворотом (`rx/ry/rz`), блоки и корпуса с сохранением ручной присадки и кромок при пересборке (`rebuild()`), формулы и драйверы (`cw - 2*ct`), линейные массивы (`Ctrl+Shift+A`), зеркалирование (`Ctrl+M`), «резиновая нить» (`S`) и `Push-Pull`. |
| **Твердотельное ядро B-Rep** | Точная геометрия через `build123d` / OpenCASCADE: глухие и сквозные отверстия, пазы, скругления, фаски, вырезы и карманы (`Ctrl+Shift+E`). Асинхронная пересборка, живые 3D-коллизии (`Alt+C`) и единая панель «Проблемы». |
| **Фурнитура и присадка** | Конструктор параметрической фурнитуры (`Ctrl+H` — петли 90°/180°, конфирматы, эксцентриковые и двухсторонние стяжки, шканты, полкодержатели, уголки), ассоциативные отверстия (`Ctrl+Shift+H`) и автоматический пересчёт присадки при изменении размеров. |
| **3D-вьюпорт OpenGL 3.3** | ViewCube, режимы **Заливка / Каркас / X-Ray / Чертёж / Призраки (`I`)**, 3D-сечение со сплошной штриховкой среза (`Alt+S`), единая магнитная привязка, умная 3D-рулетка (`M`, «Система 32»), направляющие (`L`) и системная светлая/тёмная тема. |
| **Планировщик помещения** | 2D-редактор стен с углами и замерами неровностей, двери, окна и инженерные препятствия; 3D-расстановка нескольких изделий, привязка к стенам, отчёт по зазорам и автоскрытие передних стен. |
| **Спецификации и чертежи** | Деталировка ОТК (векторный PDF, Excel `.xlsx`, CSV), пильные размеры с учётом толщины кромок, сводная по материалам и крепежу, сборочные чертежи с HLR и ракурсом из 3D-вьюпорта. |
| **Каталог SQLite и `.ncs`** | Локальная база материалов, кромок и крепежа (`Ctrl+Shift+M`, предзаполнена Egger, Kronospan и др.), импорт XML из БАЗИСа, атомарное сохранение `.ncs`, автосохранение с изоляцией процессов и многоуровневый Undo/Redo. |

---

## Быстрый старт

**Требования:** Windows 10/11, macOS или Linux · **Python 3.11+** · видеокарта с поддержкой **OpenGL 3.3 Core**.

```bash
git clone https://github.com/gwdspecter-dot/NestCraftStudio.git
cd NestCraftStudio

python -m venv venv
```

Активируйте окружение:
- **Windows (PowerShell):** `.\venv\Scripts\Activate.ps1`
- **Windows (CMD):** `venv\Scripts\activate.bat`
- **Linux / macOS:** `source venv/bin/activate`

Установите зависимости и запустите приложение:

```bash
pip install --upgrade pip
pip install -r requirements.txt
python main.py
```

> Пакет `build123d>=0.9.0` ставит готовые бинарные сборки OpenCASCADE (`cadquery-ocp`), компиляция C++ не требуется. Для headless-сред Linux могут понадобиться системные пакеты `libegl1`, `libgl1`, `libxkbcommon0`, `libxcb-*` (см. [`.github/workflows/tests.yml`](.github/workflows/tests.yml)).

---

## Документация

| Документ | Содержание |
|:---|:---|
| [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md) | Руководство пользователя: проекты, 3D-вьюпорт, диагностика и логи |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Шестислойная DAG-архитектура, `AppContext`, конвейер B-Rep и OpenGL 3.3 |
| [`PROJECT_MAP.MD`](PROJECT_MAP.MD) | Детальная карта модулей проекта и их публичного API |
| [`docs/NCS_FORMAT.md`](docs/NCS_FORMAT.md) | Спецификация формата `.ncs`, цепочка миграций и автосохранение |
| [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) | Настройка окружения, тесты, линтеры и релизный чеклист |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | План развития и бэклог задач |
| [`CHANGELOG.md`](CHANGELOG.md) · [`RELEASE_NOTES.md`](RELEASE_NOTES.md) | Техническая история изменений и заметки к релизам |

---

<details>
<summary><b>Управление и горячие клавиши</b></summary>

### Проект и правка
| Сочетание / действие | Назначение |
|:---|:---|
| **Ctrl + N** / **Ctrl + O** / **Ctrl + W** | Создать модель / открыть проект (`.ncs`, `.json`) / закрыть вкладку |
| **Ctrl + S** / **Ctrl + Shift + S** | Сохранить / сохранить как… (`.ncs`) |
| **Ctrl + Z** / **Ctrl + Y** | Отменить / Повторить |
| **Ctrl + C** / **Ctrl + V** / **Ctrl + D** | Копировать с точкой привязки / вставить с магнитом / дублировать |
| **Ctrl + M** / **Ctrl + Shift + A** | Зеркальная копия / линейный массив деталей |
| **Delete** *(macOS: Backspace)* | Удалить выделенный элемент |

### Моделирование и каталог
| Сочетание / действие | Назначение |
|:---|:---|
| **Кнопки панелей (левая панель)** | Интерактивная постановка панели: «По 2 точкам», «В проём (1 клик)» (`[` / `]` — число панелей, `/3`, формулы) и «Штамп (1 клик)» (`Space` — сторона толщины, `Q`/`Tab` — якорь) |
| **G** | Перемещение от точки зацепа (`X`/`Y`/`Z` — фиксация оси, `Shift` — снять, `Esc` — отмена) |
| **S** | **Резиновая нить (Stretch)**: выделение рамкой → базовая точка → смещение со стыками и присадкой |
| **ЛКМ за 3D-хэндл торца/угла** | Прямое вытягивание грани или угла (`Push-Pull`) |
| **Стрелки, PageUp / PageDown** | Сдвиг выделенной детали по осям `X / Y / Z` на шаг сетки |
| **Ctrl (удержание)** | Временное включение магнитной привязки, если кнопка «Магнит» выключена |
| **Ctrl + H** | Крепёж по стыку и конструктор параметрической фурнитуры (`R` — смена стороны, `Tab`/`1`–`4` — раскладка) |
| **ЛКМ + тянуть за отверстие** | Перемещение одиночного крепежа вдоль оси стыка |
| **Ctrl + Shift + H** | Ассоциативное отверстие (`AssocRef`) |
| **Ctrl + Shift + E** | Конструктор обработок панели (скругления, фаски, пазы, вырезы, карманы) |
| **Ctrl + Shift + M** | Библиотека материалов, кромок и крепежа (SQLite) |
| **M** / **L** | Умная 3D-рулетка («Система 32») / вспомогательные направляющие |

### Навигация, виды и режимы вьюпорта
| Сочетание / действие | Назначение |
|:---|:---|
| **ЛКМ + тянуть** | В 3D — вращение камеры; в 2D — рамка выделения (слева направо — внутри, справа налево — секущая) |
| **ПКМ / СКМ + тянуть** | Панорамирование камеры |
| **Колесо мыши** (`Shift` / `Ctrl`) | Масштабирование к курсору (быстрее / точнее) |
| **Короткий клик СКМ** | Плавный фокус камеры на точку под курсором |
| **F** / **Двойной клик СКМ** | Показать всё / вписать выделение в экран |
| **F1**–**F5** / **ViewCube** | Спереди (`XY`), Сверху (`XZ`), Слева, Справа, 3D Изометрия / интерактивный куб видов |
| **I** / **Alt + H** | Призраки окружения (Isolate) / показать все скрытые детали |
| **Alt + S** / **Alt + колесо** | 3D-сечение (`GL_CLIP_DISTANCE0`) / сдвиг плоскости среза (`⇄` — инверсия, `▤` — штриховка) |
| **Alt + C** | Живая подсветка 3D-коллизий |
| **ПКМ по панели в 3D** | Скрыть выделенное/невыделенное, поворот текстуры на 90° и направление волокон |

</details>

<details>
<summary><b>Архитектура слоёв и проверка кода (для разработчиков)</b></summary>

Проект построен как строгий направленный ациклический граф (DAG) из шести слоёв (зависимости только сверху вниз, проверяются автоматически в `tests/test_architecture.py`):

```text
ui/      PyQt6, OpenGL 3.3 Core, вьюпорт, диалоги, доки, тема  → app, infra, domain, cad, models
app/     AppContext, SceneController, Undo/Redo, фоновые задачи → infra, domain, cad, models
infra/   проект .ncs, миграции, SQLite-каталог, PDF/Excel       → domain, cad, models
domain/  стыки, присадка, фурнитура, формулы, драйверы, issues  → cad, models
cad/     B-Rep ядро (build123d), 3D-математика, массивы, сетки  → models
models/  чистые структуры данных сцены (Panel, Block, Room*)    → stdlib (+ numpy)
```

Установка инструментов разработки и запуск проверок:

```bash
pip install -r requirements-dev.txt

# Быстрые unit-, интеграционные и архитектурные тесты
QT_QPA_PLATFORM=offscreen pytest -m "not slow and not gui"

# Тесты на реальном ядре build123d / OpenCASCADE
QT_QPA_PLATFORM=offscreen pytest -m slow

# Статический анализ и проверка типов
ruff check models cad domain infra app ui tests main.py
mypy
```

Сборка чистого архива исходников: `./scripts/pack_src.sh`.

</details>

<details>
<summary><b>Формат файла проекта (<code>.ncs</code>)</b></summary>

Файлы `.ncs` хранятся в кодировке UTF-8 в виде JSON (текущая версия формата **`0.0.18`**) с атомарной записью и цепочкой миграций `0.0.1 → 0.0.18`. Подробная спецификация — в [`docs/NCS_FORMAT.md`](docs/NCS_FORMAT.md).

```json
{
  "format": "NestCraft",
  "version": "0.0.18",
  "name": "Тумба",
  "order_number": "ЗАК-001",
  "bounding_frame": { "width": 600.0, "height": 720.0, "depth": 560.0 },
  "blocks": [
    {
      "type": "cabinet",
      "uid": "b1f2c3d4-...",
      "name": "Корпус 1",
      "joints": [],
      "assoc_refs": [],
      "panels": [
        {
          "uid": "a9e8d7c6-...",
          "name": "Боковина левая",
          "width": 16.0, "height": 720.0, "depth": 560.0,
          "thickness_axis": 0,
          "material_id": "mat_mist_vl_16",
          "edges": { "top": "", "bottom": "", "left": "", "right": "" },
          "grooves": [], "modifiers": [], "holes": [], "drivers": {}
        }
      ]
    }
  ]
}
```

</details>

---

## Лицензия

Распространяется под лицензией [MIT](LICENSE) — свободно для личного и коммерческого использования.
