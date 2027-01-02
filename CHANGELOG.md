# Changelog

Все значимые изменения проекта NestCraft Studio фиксируются в этом файле.

Формат основан на [Keep a Changelog](https://keepachangelog.com/ru/1.1.0/), версии — [Semantic Versioning](https://semver.org/lang/ru/).

## [Unreleased]

### Added
- **Модуль спецификаций и векторных сборочных чертежей** (`models/cabinet.py`, `cad/drawing_projection.py`, `domain/spec_models.py`, `domain/spec_builder.py`, `domain/spec_materials.py`, `domain/drawing_callouts.py`, `infra/docs_profiles.py`, `infra/docs_excel.py`, `infra/docs_pdf_primitives.py`, `infra/docs_pdf.py`, `infra/docs_export.py`, `infra/project_migrations.py`, `infra/project_serializer.py`, `infra/version.py`, `ui/docs/*`, `ui/icons/docs_*.svg`, `ui/main_window_core/menus_toolbars.py`, `ui/main_window_core/tools_catalog.py`, `requirements.txt`):
  - добавлена правая вертикальная панель инструментов **«Спецификации и чертежи»** (и подменю **«Изделие → Спецификации и чертежи»**) с быстрым доступом к Центру спецификаций, предпросмотру деталировки ОТК, сборочным чертежам и настройкам профилей;
  - реализовано немодальное окно **«Центр спецификаций и чертежей»** с поддержкой активной вкладки и объединения нескольких открытых вкладок, деревом сборок с чекбоксами, живым векторным предпросмотром и сохраняемыми профилями настроек («Конструктор», «Цех / ОТК», «Закупка», экспорт/импорт JSON);
  - добавлен расчёт **спецификации деталей (деталировки)** с пильными размерами через `Panel.get_saw_dimensions()`, графическими метками кромок, направлением текстуры, векторными пиктограммами операций в 6-слотовой сетке (спиральное сверло в пласть А/Б и торец, сечение плиты с П-образным пазом, концевая фреза по криволинейному вырезу, пильный диск упила) и компактной полосой-легендой внизу листа, графой ОТК, переключаемой группировкой идентичных деталей и экспортом в векторный PDF (разбивка по материалам с нового листа), Excel (`.xlsx`) и CSV для программ раскроя;
  - добавлен расчёт **сводной спецификации материалов, кромок и крепежа** (через `domain.joint.get_joint_fastener_items` / `get_single_fastener_info`) с настраиваемыми коэффициентами запаса, опцией округления до целых листов/упаковок, подсветкой позиций с нулевой ценой или отсутствующих в каталоге и экспортом в `.xlsx` (с формулами `=ROUND(...)` / `=SUM(...)`, зависимость `openpyxl>=3.1.0`) и PDF;
  - добавлен **векторный 2D-проектор с удалением невидимых линий (HLR)** и автоматической расстановкой выносок позиций без наложений для многолистовых **сборочных чертежей** (Общая схема сборки → Блоки → Вложенные подблоки с цветовым выделением подсборок, габаритными размерами Ш×В×Г, минималистичным штампом NestCraft и кнопкой «Взять ракурс из 3D-вьюпорта»);
  - формат проекта `.ncs` обновлён до **`0.0.18`** с миграцией `0.0.17 → 0.0.18` для сохранения индивидуальных ракурсов чертежей (`Block.drawing_view_angles`) и вложенности подблоков (`Block.parent_uid`).

### Fixed
- **Проверка близости отверстий к краю для стяжек с выходом чашки на кромку (VB20 и аналоги)** (`domain/issues.py`, `tests/test_eccentric_constructor.py`):
  - `check_hole_edge_distance_in_blocks()` больше не выдаёт ложное предупреждение `hole_near_edge` («остаток −0.5 мм < 4 мм») для штатной чашки эксцентриковой стяжки, когда диаметр `D2` и отступ `X` от торца стыка заданы в параметрах стыка (например, VB20: `D2=20`, `X=9.5`); ручные отверстия и приближение к продольному краю детали по-прежнему проверяются.
- **Доработка оставшихся замечаний 9-го аудита (`NC-04`, `NC-07`, `NC-08`, `NC-13`, `NC-17`, `NC-18`, `NC-21`)** (`app/clipboard.py`, `app/undo_panel_cmds.py`, `app/undo_stretch_cmd.py`, `cad/array_mirror.py`, `domain/joint_geom.py`, `infra/project_serializer.py`, `infra/project_migrations.py`, `infra/version.py`, `infra/workspace.py`, `models/panel_core.py`, `ui/viewport_core/shaders.py`, `tests/test_audit_carbon_fixes.py`):
  - при копировании и вставке выделенных панелей (`app/clipboard.py`) сохраняются и перенацеливаются ассоциативные связи `AssocRef` и теги `a:<uid>`;
  - сдвиг `ParametricCabinet` по `x`/`y`/`z` через `EditPropertyCommand` пересчитывает межблочные стыки и ассоциации всей сцены; `ResizePanelCommand` и `StretchPanelsCommand` растягивают legacy-пазы `panel.grooves` и снимают конфликтующие формулы `panel.drivers` с точным восстановлением при Undo;
  - формат проекта `.ncs` обновлён до **`0.0.17`** с миграцией `0.0.16 → 0.0.17`: состояние видимости деталей `Panel.visible` сохраняется и восстанавливается при открытии файла;
  - `_enrich_presets_from_catalog()` пропускает обращение к SQLite-каталогу в фоновых потоках (`QThreadPool`), исключая `sqlite3.ProgrammingError` при фоновой миграции;
  - в `_SECTION_MASK_FS` добавлен явный `out vec4 FragColor`, из `_mirror_panel_modifiers` удалены неиспользуемые ключи `start_offset_mm`/`end_offset_mm`, а в `switch_workspace_dir` добавлена запасная лексическая проверка вложенности через `os.path.abspath` при `OSError` в `Path.resolve()`.

## [0.0.29] - 2026-12-29

### Added
- **Инструмент «Резиновая нить» (Stretch)** (`domain/stretch.py`, `app/undo_stretch_cmd.py`, `app/undo.py`, `ui/icons/tool_stretch.svg`, `ui/viewport_core/stretch_mode.py`, `ui/viewport.py`, `ui/viewport_core/mouse_press_move.py`, `ui/viewport_core/mouse_release_pick.py`, `ui/viewport_core/keyboard_events.py`, `ui/viewport_core/drag_paste.py`, `ui/main_window_core/menus_toolbars.py`, `ui/main_window_core/tools_catalog.py`, `ui/main_window_core/home_product.py`, `ui/shortcuts.py`, `tests/test_stretch_and_visibility.py`):
  - добавлен инструмент **«Резиновая нить»** (меню «Правка → Резиновая нить (Stretch)», кнопка на левой панели инструментов и горячая клавиша **`S`**): выделение рамкой части изделия и сдвиг (мышью по базовой точке с привязками и блокировкой осей `X`/`Y`/`Z` или прямым числовым вводом смещения в мм + `Enter`);
  - панели, полностью попавшие в рамку, переносятся целиком, а пересечённые рамкой — растягиваются/сжимаются по соответствующим торцам с сохранением толщины материала (`thickness_axis`), переездом ручных отверстий у растягиваемого края, поддержкой повёрнутых панелей и атомарным Undo/Redo (`StretchPanelsCommand`) с единым пересчётом стыков и присадки.
- **Скрытие панелей через ПКМ («Скрыть выделенное» / «Скрыть невыделенное»)** (`domain/visibility.py`, `models/panel_core.py`, `ui/viewport_core/visibility_menu.py`, `ui/viewport_core/scene_render.py`, `ui/viewport_core/snapping.py`, `ui/viewport_core/mouse_release_pick.py`, `ui/panels/structure_panel.py`, `ui/main_window.py`, `ui/main_window_core/menus_toolbars.py`, `ui/main_window_core/room_view_controls.py`, `ui/shortcuts.py`, `tests/test_stretch_and_visibility.py`):
  - добавлено поле видимости `Panel.visible` (по умолчанию `True`); скрытые панели пропускаются при рендере (Solid/Drawing/Wireframe/X-Ray), выборе лучом/рамкой, магнитной привязке и «Резиновой нити», а в дереве «Структура модели» отображаются приглушённым курсивом с пометкой `(скрыта)`;
  - в контекстное меню ПКМ в 3D-вьюпорте (по панели и по пустому пространству), в ПКМ-меню дерева структуры и в меню **«Вид»** добавлены команды **«Скрыть выделенное»**, **«Скрыть невыделенное»** и **«Показать все скрытые»** (**`Alt+H`**).
- **Групповое перемещение нескольких выделенных деталей и блоков** (`app/undo_panel_cmds.py`, `app/undo.py`, `ui/viewport.py`, `ui/viewport_core/drag_paste.py`, `ui/viewport_core/snapping.py`, `ui/viewport_core/mouse_press_move.py`, `ui/viewport_core/mouse_release_pick.py`, `ui/viewport_core/keyboard_events.py`, `ui/viewport_core/camera.py`, `ui/viewport_core/section_collision.py`, `ui/main_window_core/tools_catalog.py`, `ui/main_window_core/selection_props.py`, `tests/test_multi_panel_move.py`):
  - добавлена команда `MovePanelsCommand` с поддержкой единого шага Undo/Redo, объединения последовательных сдвигов (`merge=True`), однократного пересчёта стыков после сдвига группы (внутренние стыки между совместно перемещёнными панелями не рвутся) и синхронного сдвига `x`/`y`/`z` целых `ParametricCabinet`;
  - режим перемещения **`G`** (и кнопка инструмента «Переместить») теперь перемещает все выделенные панели (Shift+клик, рамка выделения) и/или выделенные целиком блоки из дерева структуры (аналогично `Ctrl+C`), с выбором базовой точки на любой детали группы, полупрозрачным 3D-превью всей группы и исключением перетаскиваемых панелей из магнитной привязки к самим себе;
  - сдвиг стрелками (`←`/`→`/`↑`/`↓`/`PgUp`/`PgDn`) и ввод координат/смещений (`+= 50`) в верхней панели также перемещают всю выделенную группу целиком.
- **Кнопка активного материала в статус-баре и выезжающее окно избранных материалов** (`infra/favorite_materials.py`, `app/undo_base.py`, `app/undo.py`, `ui/favorite_materials_popup.py`, `ui/catalog_browser.py`, `ui/catalog_browser_actions.py`, `ui/main_window_core/status_docks.py`, `ui/main_window_core/home_product.py`, `ui/main_window_core/modeling_tasks.py`, `ui/main_window_core/project_io_actions.py`, `ui/main_window_core/tools_catalog.py`, `ui/dialogs.py`, `ui/main_window.py`, `tests/test_favorite_materials.py`):
  - в центре нижней строки состояния (`CenteredMaterialStatusBar`) добавлена кнопка с миниатюрой текстуры/цвета и названием активного материала построения, синхронизированная с интерактивной постановкой панелей (`PanelPlacementConfig`) и диалогом создания панели;
  - при клике по кнопке над ней открывается всплывающее окно быстрого доступа с виртуальной авто-группой **«В проекте»** (все материалы открытой модели), пользовательскими группами (стартовая — **«Площадные»**, создание / переименование по `F2` / удаление), быстрым фильтром поиска, выбором материала для построения по двойному клику и кнопкой **«Применить к выделенным»** с пакетным Undo/Redo (`CompositeCommand`);
  - добавлен режим массового добавления материалов из основной базы (`CatalogBrowserDialog` с `favorite_group_name`): двойной клик добавляет материал в активную группу без дублей и не закрывает окно до нажатия «Готово» или `Esc`;
  - группы избранного и активный материал сохраняются атомарно в `<Рабочая папка>/Библиотеки/favorite_materials.json` и перезагружаются при смене рабочей папки; удалённые из основной БД материалы отображаются серым с пометкой «не найден в базе».
- **Режим отображения «Чертёж (Ч/Б контур)»** (`ui/icons/view_drawing.svg`, `ui/gl_render_params.py`, `ui/viewport_core/shaders.py`, `ui/viewport_core/gl_resources.py`, `ui/viewport_core/scene_render.py`, `ui/viewport_core/room_render.py`, `cad/room_mesh.py`, `ui/main_window_core/menus_toolbars.py`, `ui/main_window_core/room_view_controls.py`, `ui/main_window_core/home_product.py`, `tests/test_drawing_display_mode.py`):
  - добавлен новый режим отображения `display_mode="drawing"` — белая матовая заливка без теней и текстур (`uFlatShading` в шейдере `_SOLID_FS`) с чёткими чёрными B-Rep рёбрами;
  - добавлены кнопка на верхней панели инструментов (с тематической SVG-иконкой `view_drawing.svg`) и пункт **«Вид → Чертёж (Ч/Б контур)»**, взаимоисключающие с режимами «Каркас» и «X-Ray», а также синхронизация состояния при переключении вкладок и поддержка режима для объектов помещения `RoomWorkspace`.
- **Смена пласти установки чашки для эксцентриковых стяжек** (`domain/joint_drilling.py`, `domain/joint_records.py`, `domain/joint.py`, `domain/auto_fastener.py`, `ui/viewport_core/fastener_mode.py`, `ui/viewport_core/fastener_placement.py`, `ui/viewport_core/auto_fastener_mode.py`, `ui/viewport_core/keyboard_events.py`, `ui/viewport_core/mouse_press_move.py`, `ui/panels/auto_fastener_panel.py`, `ui/panels/properties_joint_views.py`, `tests/test_auto_fastener.py`):
  - в `make_joint_eccentric_cam_hole` и 3D-превью добавлен параметр `cam_side` (`-1` — базовая пласть `0`, `+1` — противоположная пласть `t − H2`), сохраняемый в `JointRecord.params["cam_side"]` без изменения формата `.ncs`;
  - клавиша **`R`** переворачивает чашку на противоположную пласть панели для обычной и двухсторонней эксцентриковых стяжек (при одиночной установке, установке схемы по `Ctrl+H` и в режиме авторасстановки);
  - добавлен выбор **«Пласть чашки»** (`Базовая (−)` / `Противоположная (+)`) в панели «Свойства» для режима авторасстановки и для уже установленных стыков со стяжками (с поддержкой Undo/Redo).

### Changed
- **Читаемость скрытых панелей в режиме X-Ray поверх координатной сетки** (`ui/gl_render_params.py`, `ui/viewport_core/scene_render.py`, `ui/viewport_core/room_render.py`, `tests/test_xray_visibility.py`):
  - скрытые рёбра деталей (проходящие за передними панелями) теперь рисуются сплошным средне-серым цветом, а координатная сетка в режиме X-Ray приглушается — благодаря этому скрытые панели чётко читаются поверх сетки на ортогональных видах и сохраняют объём в 3D-изометрии.
- **Оптимизация 3D-рендера OpenGL и отклика при клике по панели** (`ui/viewport.py`, `ui/viewport_core/gl_line_cache.py`, `ui/viewport_core/gl_resources.py`, `ui/viewport_core/scene_render.py`, `ui/viewport_core/section_collision.py`, `ui/panels/properties_panel.py`, `infra/catalog/catalog_service.py`, `tests/test_gl_render_optimizations.py`):
  - добавлено кэширование позиций uniform-переменных (`_uniform_loc`) по `(prog, name)` и пакетный проход заливки (`_begin_solid_pass` / `_end_solid_pass`) с однократной настройкой шейдера, `uMVP`, студийного света и плоскости сечения на проход;
  - добавлен кэш статических VBO линий рёбер и каркаса отверстий (`StaticLineBatchCache`) с разделением базового слоя сцены (`solid`, `xray_hidden`, `xray_visible`) и слоя выделенных/наведённых деталей (`*_active`), чтобы вращение камеры и смена выделения не пересобирали геометрию линий всей сцены;
  - сверка осиротевших GPU-записей `_reconcile_panel_gpu()` выполняется только при изменении структуры сцены (флаг `_gpu_reconcile_dirty`);
  - в `CatalogService` добавлен счётчик ревизии `revision`, а `PropertiesDock` кэширует списки материалов/кромок и переиспользует таблицу и комбобоксы при переключении между панелями вместо повторных запросов к SQLite и пересоздания виджетов.
- **Батчевое булево вычитание пазов и отверстий в B-Rep ядре и нагрузочный B-Rep-бенчмарк** (`cad/cad_kernel.py`, `tests/test_brep_benchmark_slow.py`, `tests/test_due_diligence_fixes.py`):
  - в `CADKernel.build_panel_solid_data` пазы и цилиндры отверстий вычитаются одной батчевой операцией `solid.cut(*cutters)` вместо последовательного вычитания в цикле (с логированием и автоматическим откатом на поштучное вычитание при сбое OpenCASCADE), что ускорило пересборку сцены из 10 шкафов (80 панелей, 680 отверстий, 30 пазов) на ~30% по суммарному времени воркера и на ~37% по p95 на панель;
  - добавлен `@pytest.mark.slow` нагрузочный бенчмарк `tests/test_brep_benchmark_slow.py` на реальном `build123d` с замером `apply_joints`, `UI-thread dispatch`, `worker B-Rep` и `find_scene_collisions`.
- **Потокобезопасный LRU-кэш локальных B-Rep сеток и рёбер** (`cad/mesh_cache.py`, `app/geometry_service.py`, `tests/test_mesh_cache.py`):
  - в `GeometryService` добавлен `LocalMeshCache` (до 256 уникальных локальных форм по габаритам, `thickness_axis`, пазам, отверстиям без `joint_uid` и модификаторам); при попадании в кэш (одинаковые детали в разных корпусах, перемещение или поворот панели) OpenCASCADE не вызывается — к локальному мешу и рёбрам применяется векторная трансформация `numpy` (`Extrinsic.XYZ`).

### Fixed
- **Асинхронная B-Rep пересборка панелей с отверстиями, пазами и обработками** (`app/geometry_service.py`, `tests/test_due_diligence_fixes.py`):
  - убрано принудительное выполнение B-Rep в UI-потоке для панелей с отверстиями, пазами и модификаторами (`has_features`) — теперь все панели пересобираются асинхронно в однопоточном `QThreadPool` под `OCC_LOCK` с удержанием предыдущего меша, без блокировки интерфейса при массовой присадке (`apply_joints`), изменении размеров и зеркалировании.
- **Поддержка знаковых осей отверстий в B-Rep ядре и валидация габаритов панели** (`cad/cad_kernel.py`, `cad/array_mirror.py`, `models/panel_core.py`, `tests/test_due_diligence_fixes.py`):
  - добавлен разбор знаковых осей отверстий (`parse_hole_axis` → `('X'|'Y'|'Z', ±1)`) в `CADKernel.build_panel_solid_data`: знаковые оси (`+X`/`-X`/`+Y`/`-Y`, в том числе после зеркалирования `build_mirror_panel`) больше не проваливаются в ветку `Z` и корректно сверлятся в нужном направлении;
  - добавлена валидация конечных и строго положительных габаритов (`width`, `height`, `depth > 0`) на границе создания `Panel` и в `CADKernel.build_panel_solid_data` до вызова OpenCASCADE `Box`.
- **Защита данных в Undo/Redo, автосохранении и загрузке пустого корпуса** (`app/undo_base.py`, `infra/project_io.py`, `ui/main_window_core/project_io_actions.py`, `infra/project_serializer.py`, `tests/test_data_safety_fixes.py`):
  - в `UndoStack.push` при вытеснении самой старой команды по лимиту истории точка сохранения сбрасывается в недостижимую (`mark_dirty`), если она была на пустом стеке или совпала с вытесненной командой — документ больше не считается «чистым» после >50 правок и полного отката;
  - в `UndoStack.undo()` и `redo()` при исключении внутри команды она возвращается в исходный стек вместо потери;
  - повреждённый файл автосохранения при ошибке восстановления переименовывается в `.broken` (`quarantine_autosave`) вместо удаления;
  - пустой `ParametricCabinet` с явно сохранённым `panels: []` после загрузки проекта больше не пересоздаёт 7 панелей по умолчанию.
- **Геометрия, присадка, драйверы и контроль технологичности отверстий** (`app/undo_panel_cmds.py`, `domain/issue_holes.py`, `domain/issues.py`, `domain/drivers.py`, `cad/array_mirror.py`, `domain/joint_geom.py`, `domain/joint_records.py`, `tests/test_geometry_and_tech_fixes.py`):
  - `ResizePanelCommand` теперь пересчитывает ручные отверстия относительно краёв при изменении габаритов панели и точно восстанавливает исходные отверстия при Undo;
  - добавлена проверка `check_hole_bounds_and_depth_in_blocks` в реестр `ISSUE_CHECKS`: фиксирует выход отверстий за пределы панели (`hole_out_of_bounds`), глубину сверления больше толщины/габарита (`hole_depth_exceeds_panel`) и превышение лимитов материала из каталога `max_drill_depth_face` / `max_drill_depth_edge` (`hole_depth_exceeds_material_limit`);
  - в `domain/drivers.py` запрещены прямые самоссылки в персистентных драйверах (`width = w + 10`, `cur`) — повторный пересчёт больше не накапливает смещение;
  - в `cad/array_mirror.py` зеркалирование поворота `rx`/`ry`/`rz` выполняется через матричное отражение `R' = M @ R @ M` с извлечением `Extrinsic.XYZ`, корректно сохраняя геометрию составных поворотов;
  - в `domain/joint_geom.py:_find_joint_obb` добавлены 9 перекрёстных осей (полный 15-осевой SAT) для исключения ложных контактов повёрнутых OBB;
  - в `JointRecord` неизвестный `preset_id` логируется и отмечается флагом `unknown_preset` с выводом предупреждения `joint_unknown_preset` в панель «Проблемы».
- **Согласование отражения кромок с осями панели и стабилизация CI** (`cad/array_mirror.py`, `pyproject.toml`, `tests/test_high_priority_batch3.py`, `tests/test_render_engine_v019.py`, `tests/test_geometry_and_tech_fixes.py`):
  - `_mirror_panel_edges` учитывает оси длины и ширины панели (`Panel.get_saw_dimensions()`), поэтому при зеркале вдоль оси толщины (например, по `X` для боковины `16×720×560`) кромки не переворачиваются, а при зеркале по `Z` корректно меняются `top ↔ bottom`;
  - исправлен GUI-тест `test_tab_switch_syncs_view_actions_and_disconnects_previous_viewport` (переведён с устаревшего `render_mode` на `display_mode`) и добавлено `ui.favorite_materials_popup` в `[[tool.mypy.overrides]]` для совместимости с `mypy 2.5+` в CI.
- **Точность пильных размеров, знаковых осей, владения отверстиями и буфера обмена** (`models/panel_core.py`, `models/cabinet.py`, `cad/cad_kernel.py`, `cad/array_mirror.py`, `domain/issues.py`, `domain/issue_holes.py`, `domain/hole_utils.py`, `app/clipboard.py`, `tests/test_audit_pass1_fixes.py`):
  - `Panel.get_saw_dimensions()` и `_mirror_panel_edges()` используют единую функцию `panel_length_width_axes()`, исключающую `thickness_axis` до сортировки осей — на узких планках (например, `16×10×500`) кромка больше не уменьшает толщину плиты;
  - единый разбор знаковых осей `parse_hole_axis()` вынесен в `models/panel_core.py` и подключён во всех проверках (`check_hole_groove_collision`, `_hole_segment_and_aabb`, `check_hole_edge_distance_in_blocks`, `_remap_holes`);
  - в `check_hole_bounds_and_depth_in_blocks` добавлена проверка частичного выхода сверления за плиту вдоль оси сверления;
  - в `ParametricCabinet._remap_holes` допуск определения сквозного отверстия сужен с `1.5` мм до `0.25` мм (глухое отверстие `99/100` больше не становится сквозным при растяжении);
  - в `extract_manual_holes` помеченные `joint_uid` отверстия вычитаются из legacy-карты `joint_hole_map`, чтобы совпавшее по координатам ручное отверстие не исчезало при пересчёте;
  - при копировании и вставке целого блока (`app/clipboard.py`) ассоциативные ссылки `AssocRef` перенацеливаются на новые `uid` панелей и пересчитываются;
  - в slow-тестах восстановление `sys.modules["cad.cad_kernel"]` синхронизировано с атрибутом пакета `cad.cad_kernel`, устраняя зависимость от порядка запуска в общем процессе `pytest`.
- **Граф зависимостей драйверов, атомарность `EditPropertyCommand` и версионирование фоновых задач** (`domain/drivers.py`, `app/undo_panel_cmds.py`, `app/background_tasks.py`, `ui/main_window_core/modeling_tasks.py`, `tests/test_audit_pass2_fixes.py`):
  - в `domain/drivers.py` добавлены обнаружение взаимных циклов (`find_driver_cycle`, `validate_driver`) и топологический порядок пересчёта `apply_panel_drivers` — циклы вида `width = h + 1, height = w + 1` отклоняются, а ациклические цепочки пересчитываются идемпотентно;
  - в `EditPropertyCommand.redo` формула драйвера валидируется до записи нового значения свойства, исключая частичное изменение модели при отказе команды;
  - в `BackgroundTaskManager.submit_autosave` запись автосохранения сериализована по пути с проверкой ревизии снимка — задержанный старый снимок больше не перезаписывает более новый;
  - в `_on_collision_result_ready` перед применением результатов фонового анализа коллизий проверяется актуальная `scene_sig` сцены — устаревшие пересечения после перемещения деталей отбрасываются.
- **Защита кэша кромок, целостности B-Rep, глубокого копирования снимков и очистки ресурсов** (`models/panel_core.py`, `cad/array_mirror.py`, `cad/cad_kernel.py`, `domain/joint_records.py`, `app/undo_panel_cmds.py`, `ui/viewport_core/shaders.py`, `infra/project_io.py`, `ui/main_window_core/project_io_actions.py`, `tests/test_audit_tails_fixes.py`):
  - `Panel.clone()` и `build_mirror_panel()` переносят и симметрично переставляют кэш толщин кромок `edge_thicknesses` вместе с ID кромок;
  - `CADKernel.build_panel_solid_data` проверяет число объёмных тел после вырезов и фиксирует предупреждение, если деталь стала пустой или распалась на несколько несвязных частей;
  - `JointRecord.to_dict()` и `clone()` выполняют `copy.deepcopy(self.params)` для изоляции вложенных словарей в фоновых снимках автосохранения;
  - `DeleteItemsCommand.capture()` учитывает `partition_panel_uid` при удалении перегородки со стыками `double_minifix`;
  - `_link_program()` освобождает вершинный шейдер в блоке `finally` при ошибке компиляции фрагментного шейдера;
  - добавлена `quarantine_broken_autosaves()` для переноса файлов автосохранения с повреждённым JSON в `.broken` при старте (не затрагивая файлы живых процессов).
- **Устранение дефектов присадки, ассоциаций, драйверов, SAT, массива и XML-импорта** (`domain/assoc.py`, `cad/cad_kernel.py`, `domain/drivers.py`, `infra/catalog/seed.py`, `domain/joint_geom.py`, `domain/issues.py`, `domain/machining_geom.py`, `ui/viewport_core/scene_render.py`, `cad/array_mirror.py`, `domain/joint_corner_bracket.py`, `cad/math3d.py`, `domain/joint_drilling.py`, `app/clipboard.py`, `app/geometry_service.py`, `app/undo_base.py`, `infra/catalog/bazis_xml_import.py`, `tests/test_audit_carbon_fixes.py`):
  - в `domain/assoc.py:compute_face_hole` направление оси теперь учитывает знак внешней нормали грани-источника (`-X`/`-Y`/`-Z`), а `inset > 0` смещает точку внутрь панели-мишени вместо источника;
  - в `CADKernel.build_panel_solid_data` добавлена валидация размеров пазов/отверстий и индивидуальный перехват ошибок OpenCASCADE в последовательном fallback-цикле;
  - в `domain/drivers.py:extract_driver_deps` добавлена нормализация `; → ,` и regex-fallback при `SyntaxError`, закрывающие обход проверки циклов и самоссылок через точку с запятой;
  - во встроенном каталоге `infra/catalog/seed.py` исправлены ошибочные лимиты торцевого сверления `max_drill_depth_edge` (`45` мм для плит 16 мм и `50` мм для плит 18–19 мм вместо `12`/`14` мм) и добавлена миграция БД каталога `v2 → v3` в `infra/catalog/db.py` для автоматического обновления существующих баз;
  - на `parse_hole_axis` переведены 4 оставшиеся подсистемы (`_hole_local_to_world_cylinder`, `_draw_panel_hole_wire`, `_is_intentional_joint_hole_pair`, `check_hole_against_modifier`);
  - `compute_mirror_plane_coord` использует `panel.world_aabb()` для повёрнутых панелей; `compute_linear_array_offsets` (`divide_span`) отклоняет проём меньше суммы толщин деталей;
  - `_resolve_corner_frame` переводит мировую ось стыка в локальную ось повёрнутой панели; `_obb_sat_overlaps` расширен до 15-осевого SAT; `_avoid_grooves` учитывает параметрические пазы `PanelModifier(kind='groove')`;
  - добавлена синхронизация `_panel_refs_lock` в `GeometryService`, очистка `assoc_hole_map` при копировании свободных панелей в `app/clipboard.py`, компенсационный rollback в `CompositeCommand`, освобождение шейдерных программ и служебных VAO/VBO при закрытии вкладки 3D-вьюпорта (`ui/viewport_core/shaders.py`, `gl_resources.py`, `keyboard_events.py`) и полная проверка DTD/ENTITY (включая UTF-16 и >4 КБ) в `parse_bazis_xml_items`.

## [0.0.28] - 2026-12-24

### Added
- **Авторасстановка крепежа по стыкам выделенных панелей** (`domain/auto_fastener.py`, `app/undo_joint_cmds.py`, `app/undo.py`, `ui/icons/tool_auto_fastener.svg`, `ui/panels/auto_fastener_panel.py`, `ui/panels/properties_panel.py`, `ui/viewport_core/auto_fastener_mode.py`, `ui/viewport.py`, `ui/main_window.py`, `ui/main_window_core/menus_toolbars.py`, `ui/main_window_core/tools_catalog.py`, `ui/main_window_core/home_product.py`, `ui/main_window_core/selection_props.py`, `tests/test_auto_fastener.py`):
  - при выделении одной или нескольких панелей на левой панели инструментов (и в меню «Инструменты») появляется компактная иконка **«Авторасстановка крепежа»**;
  - при активации режима в 3D-вьюпорте подсвечиваются все свободные стыки с участием выделенных панелей (стыки, где крепёж уже стоит, пропускаются) с живым 3D-превью текущей схемы крепежа; клик ЛКМ по стыку или его маркеру временно отключает или возвращает стык;
  - в панели **«Свойства»** открывается блок управления авторасстановкой: выбор схемы стыка, регулировка отступа от края (мм), кратность шага основного крепежа (мм) и кнопки **«Установить»** (ставит схему на активные стыки, после чего отключённые становятся активными для выбора другой схемы), **«Закончить»** (ставит оставшиеся активные стыки, объединяет всю сессию в один шаг Undo/Redo `BatchPlaceJointsCommand` и закрывает режим) и **«Отменить»** / `Esc` (полностью откатывает всю сессию авторасстановки).
- **Меню «Параметры», переключение темы, настройка горячих клавиш и Backup настроек** (`domain/ports.py`, `infra/workspace.py`, `infra/app_settings.py`, `ui/theme.py`, `ui/shortcuts.py`, `ui/preferences_dialog.py`, `ui/main_window_core/params_menu.py`, `ui/main_window_core/menus_toolbars.py`, `main.py`, `tests/test_app_settings.py`):
  - справа от меню **«Помещение»** добавлено меню **«Параметры»** с подменю **«Тема интерфейса»** (`Системная (по умолчанию)`, `Светлая`, `Тёмная`); при старте приложения восстанавливается сохранённый режим, а отслеживание схемы ОС не перебивает вручную выбранную светлую или тёмную тему;
  - добавлен раздел `Backup` в единой рабочей папке (`WORKSPACE_SUBDIRS["backup"]`) и команды **«Сохранить настройки в Backup…»** / **«Восстановить настройки из Backup…»** для атомарного экспорта и импорта JSON-файла настроек (`nestcraft_settings.json`); по умолчанию при восстановлении локальный путь рабочей папки (`workspace_dir`) не перезаписывается;
  - добавлено окно **«Параметры…»** в стиле вкладки «Стыки» Конструктора фурнитуры (слева поиск и список вкладок, справа содержимое выбранной вкладки) и реестр настраиваемых горячих клавиш (29 команд по разделам «Файл», «Правка», «Вид», «Инструменты») с поиском, `QKeySequenceEdit`, очисткой/сбросом и проверкой конфликтов сочетаний.
- **Многовкладочный режим работы с проектами** (`ui/document_state.py`, `ui/viewport.py`, `ui/icons/plus.svg`, `ui/main_window.py`, `ui/main_window_core/home_product.py`, `ui/main_window_core/menus_toolbars.py`, `ui/main_window_core/project_io_actions.py`, `infra/project_io.py`, `tests/test_multi_tab_projects.py`):
  - состояние документа (`project_path`, `project_name`, `order_number`, `is_modified`, `_loaded_from_newer_version`, `_editing_room_context`, кэш коллизий) перенесено на вкладку (`DocumentState` на каждом `Viewport3D`) с прокси-свойствами на `MainWindow`;
  - создание модели (**«Файл → Создать модель…»**, `Ctrl+N`, кнопка **`+`** сразу справа от последней вкладки в стиле крестика закрытия) и открытие файла (**«Файл → Открыть…»**, `Ctrl+O`, недавние, drag-and-drop) открывают проекты в новых вкладках; повторное открытие уже открытого файла переключает на его вкладку;
  - добавлено закрытие любой вкладки (**`Ctrl+W`**, кнопка `×`, контекстное меню вкладки: закрыть / закрыть другие / закрыть все / открыть папку файла) с проверкой несохранённых изменений и возвратом на Домашнюю страницу при закрытии последней вкладки; `closeEvent` проверяет все изменённые вкладки;
  - автосохранение изолировано по `tab_id` (`autosave_recovery_<pid>_<tab_id>.ncs`), чтобы сохранение или закрытие одной вкладки не удаляло резервные копии остальных.
- На прозрачных видах (**X-Ray** и **Каркас**) реализован выбор деталей по ближайшему ребру в экранных координатах (`cad/math3d.py`, `ui/viewport_core/mouse_release_pick.py`): можно выделять полки и внутренние панели сквозь фасад или боковину (как в БАЗИСе), с учётом плоскости сечения, видимости деталей, режима «Призраки окружения» и глубины при совпадении рёбер.

### Changed
- **Производительность и UX (`cad/cad_kernel.py`, `app/geometry_service.py`, `domain/auto_fastener.py`, `domain/guides.py`, `ui/shortcuts.py`, `ui/main_window_core/menus_toolbars.py`):**
  - оптимизирована фильтрация шовных и дублирующихся рёбер в `CADKernel.get_edge_segments()` с `O(E²)` до `O(E)` через хеш-корзины `HashCode` + `IsSame` с дедупликацией рёбер внутри каждой грани;
  - `RebuildRunnable.run()` пропускает устаревшие поколения пересборки до захвата `_OCC_LOCK`;
  - добавлены настраиваемые горячие клавиши переключения вкладок **`Ctrl+Tab`** («Следующая вкладка») и **`Ctrl+Shift+Tab`** («Предыдущая вкладка»);
  - `AutoFastenerSession.set_scheme()` доискивает новые совместимые пары среди выделенных панелей при переключении типа схемы (например, на петли с зазором 2 мм) без перезапуска режима;
  - `compute_divide_span_guides()` фильтрует параллельные рёбра по перекрытию проекций с позицией курсора; в `GuideManager` добавлен публичный API `plane_visibility_map()` / `load_plane_visibility()`.
- Пункты **«Открыть рабочую папку…»** и **«Настройки рабочей папки…»** перенесены из меню **«Файл»** в новое меню **«Параметры»**.
- Из меню **«Файл»** удалён пункт **«Новый пустой проект»** — вместо него используется **«Создать модель…»** (`Ctrl+N`), открывающий диалог создания изделия или помещения в новой вкладке.
- Обновлён экран загрузки приложения (`ui/splash.py`): однотонный тёмный фон, трёхцветный заголовок **NestCraft Studio**, описание, бейджи стека и лицензии, векторная эмблема `logo.svg` и скруглённый оранжево-синий прогресс-бар с кэшированием статичного фона.
- **Потокобезопасный LRU-кэш коллизий** (`cad/cad_kernel.py`, `tests/test_collision_cache_lru.py`): `CADKernel._COLLISION_CACHE` переведён на `OrderedDict` под `threading.Lock`; при переполнении вытесняются только самые старые записи (`popitem(last=False)`) вместо сброса всего кэша целиком.
- **Декомпозиция крупных модулей и сокращение ленивых импортов** (`ui/viewcube.py`, `ui/viewcube_geometry.py`, `ui/main_window_core/menus_toolbars.py`, `ui/main_window_core/status_docks.py`, `app/undo.py`, `app/undo_panel_cmds.py`, `app/undo_joint_cmds.py`, `tests/test_architecture.py`):
  - `ui/viewcube.py` разделён на чистую 3D-геометрию и hit-test (`ui/viewcube_geometry.py`) и QPainter-рендер с фасадом (`ui/viewcube.py`);
  - из `ui/main_window_core/menus_toolbars.py` вынесен миксин `MainWindowStatusDocksMixin` (`ui/main_window_core/status_docks.py`) для док-панелей, строки состояния и окон справки;
  - из `app/undo.py`, `app/undo_panel_cmds.py`, `app/undo_joint_cmds.py`, `ui/viewcube.py` и `ui/main_window_core/menus_toolbars.py` устранены 40 ленивых внутренних импортов, обновлён `LEGACY_LAZY_IMPORT_BASELINE`.
- **Расширены статический анализ и тестовое покрытие** (`pyproject.toml`, `.github/workflows/tests.yml`, `tests/test_brep_extended_slow.py`, `tests/test_large_scene_benchmark.py`):
  - в `ruff` включены правила `B` (bugbear), `T20` (запрет `print()` в рабочем коде) и `RUF012`, исправлены все замечания в кодовой базе;
  - в `[tool.mypy]` и CI добавлены 39 проверенных модулей `ui/` (всего 132 файла под контролем `mypy`);
  - добавлены 9 интеграционных `@pytest.mark.slow` B-Rep тестов (глухие/сквозные отверстия по `X`/`Y`/`Z`, пазы и отверстия при повороте `Extrinsic.XYZ`, касающиеся и повёрнутые панели, модификатор `rect_cutout`) и нагрузочный тест на 30 шкафов (180+ панелей).

### Fixed
- Луч выбора и пересечения с панелью (`_intersect_ray_panel` в `ui/viewport_core/mouse_release_pick.py`, `ray_intersect_mesh` в `cad/math3d.py`) теперь уточняет попадание по B-Rep треугольникам (`mesh_data`) для деталей с вырезами, пазами или отверстиями, благодаря чему клик сквозь вырез или L-вырез выбирает деталь позади.
- Привязка к сетке в 2D ортографическом виде (`ui/viewport_core/panel_placement.py`, `ui/viewport_core/snapping.py`) больше не отключается, когда курсор попадает на плоскую поверхность панели при включённом «Магните»: по экранным осям точка привязывается к узлам сетки (координата по оси глубины поверхности сохраняется). Для свободного попадания в поверхность без сетки в 2D-виде можно удерживать `Ctrl` или отключить сетку.
- Контур (рёбра) панелей с пазами, отверстиями и параметрическими обработками (`cad/cad_kernel.py`, `app/geometry_service.py`, `models/panel_core.py`, `ui/viewport_core/scene_render.py`) теперь строится по точным B-Rep рёбрам из `build123d` (`CADKernel.get_edge_segments`) вместо нетронутого габаритного параллелепипеда и отдельной коробки паза; шовные рёбра цилиндров (`seam edges`) отфильтровываются.
- В импорте XML БАЗИС-Мебельщика (`infra/catalog/bazis_xml_import.py`) очищаются буквы дисков Windows и двоеточия в путях текстур и добавлена проверка вложенности `is_relative_to`, чтобы файлы не копировались за пределы папки `Текстуры`.
- Исправлена отрисовка маркера магнитной привязки в 2D-оверлее постановки панелей (`ui/viewport_core/panel_placement_draw.py`): в `QPainter.drawPolygon` передаётся `QPolygon(poly)` вместо `list[QPoint]`.
- В `HoleDialog` (`ui/dialogs.py`) поле глубины переименовано в `depth_spin`, чтобы не перекрывать унаследованный метод `QPaintDevice.depth()`; в `ui/catalog_browser.py` и `ui/catalog_browser_actions.py` добавлено логирование стектрейсов (`_log.exception`) при ошибках операций каталога; в `infra/project_io.py` устранено дублирование инициализации WinAPI `kernel32` (единая точка `_ensure_win_k32`).

## [0.0.27] - 2026-12-21

### Added
- **Импорт базы материалов и текстур из XML БАЗИС-Мебельщика + 3D-текстурирование панелей** (`models/panel_core.py`, `infra/catalog/bazis_xml_import.py`, `infra/catalog/catalog_service.py`, `infra/project_migrations.py`, `infra/version.py`, `app/undo_panel_cmds.py`, `ui/bazis_import_dialog.py`, `ui/texture_picker.py`, `ui/catalog_browser.py`, `ui/catalog_browser_actions.py`, `ui/material_dialog.py`, `ui/edge_dialog.py`, `ui/panels/properties_panel.py`, `ui/viewport_core/gl_textures.py`, `ui/viewport_core/shaders.py`, `ui/viewport_core/gl_resources.py`, `ui/viewport_core/mouse_release_pick.py`, `ui/viewport.py`, `ui/main_window_core/menus_toolbars.py`, `ui/main_window_core/room_view_controls.py`, `ui/main_window_core/selection_props.py`, `tests/test_bazis_xml_and_textures.py`):
  - добавлен парсер и импортёр XML БАЗИС-Мебельщика (в справочнике кнопка **«Импорт XML (Базис)…»**): корректное разделение материалов и кромок с приоритетом `Type_Group_Material` и префикса группы (столешницы в `м.п.` определяются как листовые материалы), размещение импортированных групп в корневом разделе **«Импорт»**, дедупликация по `(артикул, название, толщина [, ширина])`, перенос текстур в `Текстуры/` без учёта регистра;
  - в дереве групп каталога добавлены перетаскивание (Drag & Drop), пункт контекстного меню **«Переместить в группу…»** и подменю **«Назначить тип группы»** с переносом позиций между таблицами `materials` и `edge_bands`;
  - в диалогах материала и кромки и в карточке свойств справочника добавлены выбор файла текстуры и миниатюра предпросмотра;
  - в 3D-вьюпорт OpenGL 3.3 Core добавлены кэш текстур `GLTextureCache` с учётом пропорций изображения (`swap_uv` и масштаб по длинной стороне `1000 мм`), трипланарная проекция в локальной СК панели (вертикальные и фронтальные панели по умолчанию с вертикальными волокнами, горизонтальные — вдоль `X`), подсветка выделения/коллизий поверх текстуры и переключатель **«Вид → Текстуры материалов»**;
  - на `Panel` добавлено поле `texture_direction` (`auto` / `along` / `across`) с поддержкой Undo/Redo, выбором в панели **«Свойства»**, быстрым поворотом на `90°` по ПКМ на панели в 3D и миграцией формата `.ncs` **`0.0.15 → 0.0.16`**.
- **Единая рабочая папка пользователя (модель «как в Базисе»)** (`domain/ports.py`, `infra/workspace.py`, `infra/catalog/db.py`, `infra/catalog/catalog_service.py`, `infra/project_serializer.py`, `app/context.py`, `ui/settings_dialog.py`, `ui/main_window_core/menus_toolbars.py`, `ui/main_window_core/project_io_actions.py`, `main.py`, `tests/test_workspace.py`):
  - системный профиль (`AppData\Local\NestCraft` — `settings.json`, логи, PID-автосохранения, `recent_files.json`) отделён от единой рабочей папки пользователя (по умолчанию `Документы\NestCraft`);
  - в рабочей папке автоматически создаётся структура разделов: `База данных` (`nestcraft_catalog.db`), `Текстуры`, `Фурнитура` (`fastener_constructor*.json`, `joint_schemes.json`), `Библиотеки` (`machining_constructor_rows.json`), `Проекты` и `Документы`;
  - добавлена безопасная миграция существующих пользовательских данных (БД каталога и JSON-файлов конструкторов) из старого каталога `AppData` без перезаписи уже существующих файлов и с сохранением исходных копий;
  - добавлен диалог **«Файл → Настройки рабочей папки…»** и пункт **«Файл → Открыть рабочую папку…»** с выбором пути, сбросом по умолчанию и двумя режимами переключения (перенос данных с закрытием/переоткрытием SQLite или подключение существующей папки), а диалоги открытия/сохранения нового проекта по умолчанию открываются в разделе `Проекты`;
  - добавлены хелперы относительных путей текстур (`to_workspace_texture_path`, `resolve_texture_path`) относительно раздела `Текстуры`.
- **Вспомогательные направляющие (Guide Lines) и движок привязок (Snap Engine)** (`models/guide.py`, `cad/guide_math.py`, `domain/guides.py`, `domain/snap_engine.py`, `app/undo_guide_cmds.py`, `infra/project_migrations.py`, `ui/viewport_core/guide_tool.py`, `ui/viewport_core/guide_draw.py`, `tests/test_guides_snap.py`):
  - добавлен инструмент **«Вспомогательная линия»** (`L`, кнопка на левой панели инструментов и в меню «Инструменты»), а также переключатель видимости направляющих и кнопка очистки направляющих текущей плоскости;
  - поддерживаются параллельные бесконечные направляющие от рёбер панелей, габаритной рамки и существующих линий с inline-вводом с клавиатуры (числа, формулы через безопасный AST-вычислитель `domain/formula.py`, деление проёма `/N` одной записью в `UndoStack`) и построение направляющей по 2 точкам (с притягиванием углов `0°/45°/90°/135°/180° ±0.5°`);
  - добавлен движок привязок `SnapEngine` с кэшем геометрии сцены `SceneSnapCache` (без вызовов OpenCASCADE в `mouseMoveEvent`), screen-space приоритизацией (`INTERSECTION`, `VERTEX`, `MIDPOINT`, `PERPENDICULAR`, `GUIDE_EDGE`, `GRID`), гистерезисом, 2D-маркерами и интеграцией в постановку, перетаскивание и вставку панелей;
  - применён санитайзер координат `snap_round` в `SnapEngine`, ручках изменения размера (`ui/viewport_core/resize_handles.py`) и панели «Свойства»;
  - версия формата `.ncs` увеличена до **`0.0.15`** с автоматической миграцией `0.0.14 → 0.0.15` и сохранением направляющих и видимости плоскостей в проекте и автосохранении.
- **Конструктор обработок панели (скругления, фаски, пазы и вырезы)** (`models/panel_modifiers.py`, `cad/panel_modifiers_brep.py`, `domain/machining_params.py`, `domain/machining_constructor.py`, `domain/machining_geom.py`, `domain/issues.py`, `infra/project_migrations.py`, `app/undo_panel_cmds.py`, `ui/machining_constructor_dialog.py`, `ui/machining_preview3d.py`, `ui/viewport_core/machining_mode.py`, `ui/viewport_core/machining_draw.py`, `ui/panels/panel_modifiers_widget.py`, `tests/test_panel_modifiers.py`):
  - добавлен отдельный инструмент **«Обработки панели…»** (`Ctrl+Shift+E`, кнопка в левой панели и пункт меню «Инструменты») по образцу Конструктора фурнитуры: 6 типов обработок (`Скругление угла`, `Скос / фаска`, `Паз`, `Прямоугольный вырез / карман`, `Круглый вырез / отверстие`, `Угловой L-вырез`), CAD-схемы, таблица пресетов с формулами (`fx` от толщины плиты `t`), сохранение пользовательских пресетов в JSON и интерактивный 3D-предпросмотр;
  - после нажатия **OK** активируется 2-шаговая интерактивная постановка в 3D-вьюпорте (Шаг 1 — выбор пласти или торца детали, Шаг 2 — нанесение по углу/точке или траектории с 3D-фантомом, привязками к центру/кромкам/орто, прямым клавиатурным вводом размеров и серийной постановкой до `Backspace` / `Esc`); пазы и вырезы поддерживаются как на пласти, так и на торцах панели;
  - добавлена поддержка параметрических модификаторов в B-Rep ядре (`build123d`), Undo/Redo (`SetPanelModifiersCommand`), пересборке `ParametricCabinet.rebuild()`, зеркальном копировании (`Ctrl+M`), буфере обмена (`Ctrl+C`/`Ctrl+V`), панели «Свойства» (включение/отключение и удаление) и дереве «Структура модели»;
  - расширена диагностика в панели «Проблемы» (`modifier_brep_failed`, `modifier_conflict`, `modifier_out_of_bounds`, `curved_edge_band_radius`, `hole_in_cutout`, `hole_near_cutout_edge`, `joint_clipped_by_modifier`, а также проверка попадания отверстий в пазы-модификаторы);
  - версия формата файла проекта `.ncs` увеличена до **`0.0.14`** с автоматической миграцией `0.0.13 → 0.0.14` и обратной совместимостью со старыми файлами.

### Fixed
- Усилена надёжность парсера XML БАЗИСа, каталога, настроек и фоновых задач (`infra/catalog/bazis_xml_import.py`, `infra/catalog/material_repo.py`, `infra/workspace.py`, `app/background_tasks.py`, `app/undo_joint_cmds.py`, `models/panel_core.py`, `models/cabinet.py`, `cad/array_mirror.py`, `domain/auto_fastener.py`, `ui/viewport_core/guide_tool.py`, `ui/main_window_core/modeling_tasks.py`): парсер XML отклоняет DTD/ENTITY, поддерживает `cp1251` и пробелы/неконечные числа; `MaterialRepository.list`/`list_edges(group_ids=[])` возвращают `[]`; повреждённый `settings.json` копируется в `.corrupt.*.bak` перед перезаписью; `Panel.clone()` сохраняет отсутствующий `material_id` и поддерживает `rebuild=False` (устранена двойная сборка B-Rep в зеркале и массиве); `ParametricCabinet.rebuild()` определяет `thickness_axis` по роли панели; `BatchPlaceJointsCommand` глубоко копирует `params`; `AutoFastenerSession` сохраняет процентный отступ схемы до ручной правки; `BackgroundTaskRunnable` защищает `.emit()` при закрытии, а пакетный Drag&Drop крупных файлов (`≥ 256 КБ`) открывает все перетащенные проекты.
- Исправлены ошибки авторасстановки крепежа (`domain/auto_fastener.py`, `ui/viewport_core/`): межблочные стыки при отсутствии корневого блока теперь добавляются в исходный список блоков сцены (без поломки Undo/Redo), переключение на несовместимую схему отключает несовместимых кандидатов, а в режиме `auto_fastener_mode` заблокированы случайный ресайз/пикинг отверстий/рамка выделения и гарантируется отмена сессии при Undo/Redo, удалении и запуске других инструментов.
- Исправлены ошибки каталога, импорта XML БАЗИСа и рабочей папки (`infra/catalog/catalog_service.py`, `infra/catalog/bazis_xml_import.py`, `infra/workspace.py`): добавлен `CatalogService.rollback()` с очисткой кэшей при сбое `import_bazis_xml()` и `convert_group_scope()`, устранена ошибка `IntegrityError` при повторном импорте XML после смены `scope` группы на `"all"`, `delete_group()` очищает `_edge_cache` и `_fst_cache`, а `switch_workspace_dir(mode="move")` отклоняет перенос внутрь подпапки текущей рабочей папки.
- Исправлены ошибки направляющих и `SnapEngine` (`ui/viewport_core/guide_draw.py`, `ui/viewport_core/guide_tool.py`, `cad/guide_math.py`, `domain/snap_engine.py`): направляющие учитывают габариты `RoomWorkspace` и не обрезаются за `AABB + 300 мм`, `intersect_ray_workplane()` отбрасывает пересечения позади камеры (`t < 0`), отрицательный inline-отступ в `DRAG_PARALLEL` строится в противоположную сторону, а гистерезис `SnapEngine` больше не «залипает» на старой точке поверх `INTERSECTION` и учитывает глубину `wz`.
- Исправлены ошибки B-Rep, пересборки корпуса и зеркалирования (`app/geometry_service.py`, `models/cabinet.py`, `cad/array_mirror.py`): `GeometryService` использует монотонные токены вместо `id(panel)` и всегда сбрасывает устаревшую сетку в AABB с уведомлением `rebuild_failed` при пустом B-Rep или ошибке сборки; `ParametricCabinet.rebuild()` пересчитывает `assoc_refs` даже без `joints`; зеркалирование `corner_notch` и `groove` в режиме `edge` корректно инвертирует `face_side` (`"+"`/`"-"`) и `align` (`"left"`/`"right"`).
- Исправлены ошибки многовкладочного UI, шорткатов и освобождения ресурсов (`ui/viewport.py`, `ui/viewport_core/keyboard_events.py`, `ui/viewport_core/gl_resources.py`, `ui/main_window_core/home_product.py`, `ui/main_window_core/modeling_tasks.py`): `close_tab()` планирует удаление `Viewport3D` (`deleteLater()`) и останавливает таймер анимации, `doneCurrent()` перенесён в `finally`, асинхронный анализ коллизий записывает результаты во вкладку-инициатор, при смене вкладки синхронизируются все кнопки вида/сечения и отключаются сигналы старого вьюпорта, а в окне `MainWindow` хардкод-клавиши вьюпорта не обходят настраиваемые шорткаты.
- Исправлена изоляция автосохранения между параллельными экземплярами и вкладками (`infra/project_io.py`, `ui/main_window_core/project_io_actions.py`): для собственного PID записывается реальное время старта процесса из ОС, восстановление после сбоя обрабатывает все осиротевшие вкладки пофайлово, `clear_autosave(tab_id=...)` при пустом идентификаторе не удаляет чужие копии, а при штатном закрытии не затрагиваются чужие осиротевшие файлы.
- В режиме редактирования изделия внутри помещения (`_enter_room_product_edit` / `_return_to_room_workspace`) автосохранение и `Ctrl+S` теперь сохраняют полный проект помещения вместе с направляющими комнаты, а направляющие помещения изолируются от редактора изделия и восстанавливаются при возврате.
- Добавлен метод `UndoStack.mark_dirty()` (`app/undo_base.py`): отмена правок (`Ctrl+Z`) до пустого стека в восстановленном из автосохранения проекте или после возврата из редактора изделия в помещение больше не сбрасывает флаг `is_modified` и не удаляет автосохранение.
- Исправлено искажение шрифтов в 2D-оверлейных подсказках `QPainter` поверх 3D-вьюпорта: загрузка текстур в `GLTextureCache` (`ui/viewport_core/gl_textures.py`) теперь восстанавливает `GL_UNPACK_ALIGNMENT` и отвязывает `GL_TEXTURE_2D`, а `paintGL()` (`ui/viewport_core/scene_render.py`) гарантирует чистое состояние OpenGL перед отрисовкой `QPainter`.
- Исправлен вход в редактирование изделия из режима помещения (`_enter_room_product_edit`): корректно передаются снимок проекта `ProjectDataSnapshot` и актуальная версия формата, а клавиша `Delete` в режиме помещения удаляет выделенное изделие.
- Исправлена ложная ошибка `joint_broken` для сквозной двухсторонней стяжки (`double_minifix`) через перегородку в `check_broken_joints_in_blocks`.
- При дублировании панели (`Ctrl+D`) копия больше не наследует теги стыков/ассоциаций оригинала (сохраняет отверстия как ручные и переносит `drivers`), а команды `AddPanelCommand` / `DeleteItemsCommand` / `AddMultiplePanelsCommand` и завершение live Push-Pull пересчитывают стыки и ассоциативные ссылки сцены.
- Исправлено определение петли в дополнительной фурнитуре схемы стыка (`aux_fastener`), автоматическое выключение режима обработок при запуске перемещения, копирования, вставки или схемы, а также сохранение дробных размеров `ParametricCabinet` и формул с запятой (`max(120, 250)`) в панели «Свойства».
- При запуске с путём проекта проверка автосохранения выполняется до открытия файла, чтобы не терять несохранённую копию после сбоя; в `scripts/pack_src.sh` добавлено исключение `venv/` и `.venv/`, а в `infra/project_io.py` — реэкспорт `_migrate_to_0_0_14`.
- Монохромные SVG-иконки режимов отображения и инструментов (`view_wireframe.svg`, `view_xray.svg`, `view_isolate.svg`, `view_section.svg`, `view_collisions.svg`, `tool_measure.svg`, `tool_move.svg`, `tool_duplicate.svg`, `tool_clear_dims.svg`) переведены на `currentColor` и подключены к `render_svg_icon()` и `_refresh_ui_icons()` в `ui/main_window_core/menus_toolbars.py`, чтобы сохранять контрастность в светлой теме и перекрашиваться при переключении темы.
- Сохранение поверх файла, созданного более новой версией программы, больше не уничтожает исходные данные: перед перезаписью создаётся резервная копия `*.vX.Y.Z.bak`, а в интерфейсе выводится предупреждение с выбором «Сохранить с резервной копией», «Сохранить как…» или «Отмена».
- При отсутствии поддержки OpenGL 3.3 Core или ошибке компиляции шейдеров 3D-вьюпорт записывает `GL_VERSION` и `GL_RENDERER` в лог и показывает понятное сообщение пользователю вместо необработанного исключения.
- При сбое инициализации `AppContext` / каталога на старте программа показывает критическое сообщение с путём к лог-файлу и корректно завершается вместо повторного падения в конструкторе окна.

## [0.0.26] - 2026-12-08

### Added
- **Двухсторонняя стяжка в Конструкторе параметрической фурнитуры, схемах стыков и 3D-присадке** (`domain/fastener_double_minifix.py`, `domain/joint_double_minifix.py`, `domain/fastener_formulas.py`, `domain/fastener_params.py`, `domain/fastener_constructor.py`, `domain/joint_geom.py`, `domain/joint_schemes_models.py`, `domain/joint_schemes_eval.py`, `domain/joint_drilling.py`, `domain/joint_records.py`, `domain/joint.py`, `app/undo_joint_cmds.py`, `app/clipboard.py`, `ui/fastener_preview3d_double.py`, `ui/fastener_preview3d.py`, `ui/fastener_constructor_table.py`, `ui/fastener_constructor_dialog.py`, `ui/joint_schemes_pickers.py`, `ui/viewport_core/fastener_mode.py`, `ui/viewport_core/fastener_placement.py`, `ui/viewport_core/keyboard_events.py`, `ui/viewport_core/hole_nav.py`, `ui/viewport_core/mouse_press_move.py`, `ui/icons/fasteners/double_minifix_scheme1.svg`, `tests/test_double_minifix_constructor.py`):
  - вместо заглушки в Конструкторе фурнитуры активирована вкладка **«Двухсторонняя стяжка»** с таблицей параметров (`№`, `Наименование`, `D`, `H`, `H2`, `D1`, `H1`, `X`, `Y`, `A`), встроенными пресетами `FORZA FIX Эксцентрик для плит` (`D=8, H=56, H2=28, D1=15, H1=12.5, X=34, Y=8, A=68`) и `Стяжка двухсторонняя Rastex 15 (сквозь перегородку)` (`D=8, H=88, H2=36, D1=15, H1=12.5, X=34, Y=8, A=84`), поддержкой формул (`fx` с переменной `t`), инженерными предупреждениями и сохранением в `fastener_constructor_double_minifix_rows.json`;
  - отрисована CAD-схема разреза двухсторонней стяжки сквозь перегородку (`double_minifix_scheme1.svg`) в теме NestCraft (`ui/theme.py`) и добавлен интерактивный 3D-предпросмотр с переключателем режимов **«Торец-торец»** / **«Сквозь перегородку»**;
  - реализована 3D-присадка, 3D-превью, схемы стыков, Undo/Redo (включая отверстия в перегородке) и перенацеливание `partition_panel_uid` при копировании/вставке для обоих способов крепления — **торец-торец** и **сквозь перегородку** (с автопоиском противоположной полки при выборе полки и перегородки и переключением стороны чашек клавишей `R`).
- **Уголок в Конструкторе параметрической фурнитуры, схемах стыков и 3D-присадке** (`domain/fastener_corner_bracket.py`, `domain/joint_corner_bracket.py`, `domain/fastener_formulas.py`, `domain/fastener_params.py`, `domain/fastener_constructor.py`, `domain/joint_schemes_models.py`, `domain/joint_schemes_eval.py`, `domain/joint_drilling.py`, `domain/joint_records.py`, `domain/joint.py`, `ui/fastener_constructor_dialog.py`, `ui/fastener_constructor_table.py`, `ui/fastener_preview3d.py`, `ui/joint_schemes_pickers.py`, `ui/viewport_core/fastener_mode.py`, `ui/viewport_core/fastener_placement.py`, `ui/viewport_core/keyboard_events.py`, `ui/viewport_core/mouse_press_move.py`, `ui/icons/fasteners/corner_bracket_scheme1.svg`, `ui/icons/fasteners/corner_bracket_scheme2.svg`, `tests/test_corner_bracket_constructor.py`):
  - вместо заглушки в Конструкторе фурнитуры активирована вкладка **«Уголок»** с единой таблицей параметров для двух независимых крыльев (`№`, `Наименование`, `D1`, `H1`, `X1`, `A1`, `N1`, `B1`, `D2`, `H2`, `X2`, `A2`, `N2`, `B2`), поддержкой 0/1/2/3+ отверстий в ряду и опционального 2-го ряда `B1`/`B2` (для усиленных уголков 2×2), встроенными пресетами (`Уголок мебельный 20×20 (1+1)`, `Уголок мебельный под евровинт 5×12 (2+2)`, `Уголок усиленный 40×40 (2×2 + 2×2)`), формулами (`fx` с переменной `t` и связями между крыльями `=D1`, `=X1+16`), инженерными предупреждениями и сохранением в `fastener_constructor_corner_bracket_rows.json`;
  - отрисованы две CAD-схемы уголка (`corner_bracket_scheme1.svg` — разрез внутреннего угла 90°, `corner_bracket_scheme2.svg` — сетка отверстий крыла вдоль стыка) в теме NestCraft (`ui/theme.py`) и добавлен интерактивный 3D-предпросмотр в Конструкторе;
  - реализована 3D-присадка, 3D-превью и поддержка схем стыков для уголка с автоопределением внутренней стороны стыка и переключением стороны/обменом крыльев клавишей `R` в 3D-вьюпорте.
- **Полкодержатель в Конструкторе параметрической фурнитуры, схемах стыков и 3D-присадке** (`domain/fastener_shelf_pin.py`, `domain/fastener_formulas.py`, `domain/fastener_params.py`, `domain/fastener_constructor.py`, `domain/joint_schemes_models.py`, `domain/joint_schemes_eval.py`, `domain/joint_drilling.py`, `domain/joint_records.py`, `domain/joint.py`, `ui/fastener_constructor_dialog.py`, `ui/fastener_constructor_table.py`, `ui/fastener_preview3d.py`, `ui/joint_schemes_pickers.py`, `ui/viewport_core/fastener_placement.py`, `ui/viewport_core/mouse_press_move.py`, `ui/icons/fasteners/shelf_pin_scheme1.svg`, `tests/test_shelf_pin_constructor.py`):
  - вместо заглушки в Конструкторе фурнитуры активирована вкладка **«Полкодержатель»** с таблицей параметров (`№`, `Наименование`, `D`, `H`, `Y`), встроенными пресетами `Стеклодержатель` (`D=2, H=2, Y=-3`) и `Полкодержатель для деревянных полок, оцинкованный` (`D=5, H=8, Y=2.5`), поддержкой формул (`fx` с переменной толщины плиты `t`), отрицательного/нулевого смещения `Y`, инженерными предупреждениями и сохранением в `fastener_constructor_shelf_pin_rows.json`;
  - отрисована CAD-схема стандартного цилиндрического полкодержателя с центральным буртиком (`shelf_pin_scheme1.svg`) с перекраской под светлую и тёмную тему (`ui/theme.py`) и добавлен 3D-предпросмотр в Конструкторе;
  - реализована 3D-присадка и 3D-превью полкодержателя (глухое отверстие `ØD×H` только в пласть боковины со смещением оси `Y` от нижней пласти полки, без сверления полки, с поддержкой зазора, схем стыков и перетаскивания в 3D-вьюпорте).
- **Интерактивная постановка панелей в 3D-вьюпорте (Этап 1)** (`domain/panel_placement.py`, `ui/viewport_core/panel_placement.py`, `ui/panels/panel_placement_panel.py`, `ui/panels/properties_panel.py`, `ui/viewport.py`, `ui/main_window.py`, `ui/main_window_core/menus_toolbars.py`, `ui/main_window_core/modeling_tasks.py`, `ui/main_window_core/home_product.py`, `tests/test_panel_placement.py`):
  - кнопки построения вертикальной, горизонтальной и фронтальной панелей запускают интерактивный режим во вьюпорте с полупрозрачным 3D-фантомом, магнитной привязкой к панелям/габаритной рамке/помещению/сетке, 2D-выноской габаритов, серийной постановкой и переключением стороны толщины клавишей `Space` (`+` / по центру / `−`);
  - добавлен режим **«Штамп (1 клик)»** с фиксированными размерами и циклической сменой точки привязки по `Tab` (`Угол min` / `Центр` / `Угол max`), а также автоматическая подстановка глубины по умолчанию при построении в 2D ортографическом виде;
  - в панели **«Свойства»** добавлена встроенная панель параметров инструмента с выбором материала из каталога, типа панели, способа постановки, размеров и паза под ХДФ, а классический диалог сохранён в меню **Инструменты → Панель по координатам…** и по кнопке «По координатам…».
- **Умное заполнение проёмов/ниш в 1 клик (Этап 2)** (`domain/panel_niche.py`, `domain/panel_placement.py`, `ui/viewport_core/panel_placement.py`, `ui/viewport_core/panel_placement_draw.py`, `ui/panels/panel_placement_panel.py`, `ui/viewport.py`, `ui/viewport_core/keyboard_events.py`, `ui/main_window_core/modeling_tasks.py`, `tests/test_panel_niche.py`):
  - добавлен способ постановки **«В проём (1 клик)»** для горизонтальных (полки), вертикальных (перегородки) и фронтальных (фасады / задние стенки) панелей с автоматическим определением проёма по лучу камеры даже в открытом корпусе без задней стенки и с опорой на `BoundingFrame` при нехватке стенок;
  - добавлены живые 3D- и 2D-выноски просветов (сверху/снизу, слева/справа, проём X/Y), автоматическая привязка к середине проёма (`ЦЕНТР`, равные просветы), привязка к шагу сетки по `Ctrl`, настройки зазора по краям и отступов спереди/сзади, а также выбор положения фронтальной панели по Z (`Внутри спереди` / `Спереди внакладку` / `Внутри сзади` / `По центру`, `Tab`).
- **Прямой ввод с клавиатуры и равное деление проёма на N панелей (Этап 3)** (`domain/panel_placement_input.py`, `domain/panel_placement.py`, `domain/panel_niche.py`, `ui/viewport_core/panel_placement.py`, `ui/viewport_core/panel_placement_draw.py`, `ui/viewport_core/keyboard_events.py`, `ui/viewport.py`, `ui/panels/panel_placement_panel.py`, `ui/main_window_core/modeling_tasks.py`, `tests/test_panel_placement_stage3.py`):
  - во время интерактивной постановки во вьюпорте работает пошаговый прямой ввод цифр и арифметических формул через `Enter` с живой перестройкой 3D-фантома и нижней HUD-панелью в едином стиле NestCraft: в режиме «По 2 точкам» (`1-й клик → размер 1 → Enter → размер 2 → Enter → панель ставится`), в режиме «Штамп» (`размер 1 → Enter → размер 2 → Enter → клик ЛКМ для постановки`), а также быстрый ввод парой (`720x560`, `600-32`) и ввод в проём (`300`, `-250`, `/3`, `2`);
  - в режиме «Штамп» расширено переключение точки привязки на все 4 угла и центр плоскости (`Q` / `Tab`, `Shift` — назад) в сочетании со сторонами толщины (`Space`), а отображение 3D-фантома и выносок просветов адаптировано для режимов «X-Ray» и «Каркас» с сохранением стиля оверлеев NestCraft (`ui/theme.py`);
  - добавлено равное деление проёма на `N` (`1..20`) полок или перегородок с `N + 1` одинаковыми просветами — управляется спинбоксом в панели «Свойства», клавишами `[` / `]` или вводом `/N`, отображает все `N` 3D-фантомов одновременно и создаёт всю серию за один шаг Undo (`AddMultiplePanelsCommand`).

### Changed
- **Переход на строгую 6-слойную DAG-архитектуру и удаление `core/`** (`models/`, `cad/`, `domain/`, `infra/`, `app/`, `ui/`, `tests/test_architecture.py`, `PROJECT_MAP.MD`):
  - исторический пакет `core/` полностью расформирован и запрещён к повторному созданию; все модули распределены по 6 слоям (`models` → `cad` → `domain` → `infra` → `app` → `ui`) без обратных и циклических импортов;
  - введены порты инверсии зависимостей (`models/hooks.py`, `domain/ports.py`, `domain/relations.py`), отделяющие чистые структуры данных и предметную логику от I/O, БД и Qt/OpenGL.
- **Декомпозиция крупных модулей под лимит 900 строк** (`cad/`, `domain/`, `infra/`, `app/`, `ui/viewport_core/`, `ui/main_window_core/`, `ui/panels/`):
  - `ui/viewport.py` разделён на фасад и 15 специализированных миксинов и шейдеров в `ui/viewport_core/`;
  - `ui/main_window.py` разделён на фасад и 7 функциональных миксинов в `ui/main_window_core/`;
  - крупные модули стыков, ассоциаций, конструктора фурнитуры, планировщика помещения, сериализации проектов и стека Undo разбиты на сфокусированные подмодули с обнулением всех легаси-исключений в `tests/test_architecture.py`;
  - добавлена компактная архитектурная карта проекта `PROJECT_MAP.MD`.
- **Единая точка композиции сервисов `AppContext`** (`app/context.py`, `main.py`, `app/scene_controller.py`, `ui/main_window.py`, `ui/viewport.py`, `ui/panels/properties_panel.py`, `ui/catalog_browser.py`, `tests/test_stage6_app_context.py`):
  - жизненный цикл `CatalogService`, `GeometryService`, `SceneController` и `BackgroundTaskManager` объединен в `AppContext` (`create_default`, `create_isolated`, `shutdown`) с передачей через зависимости в UI;
  - `APP_VERSION` → **0.0.26** (формат проекта `.ncs` / `.b3d` без изменений — **0.0.13**).

### Fixed
- **Орбитальная камера 3D-вьюпорта вокруг 3D-точки вместо мирового нуля `(0, 0, 0)`** (`cad/camera_math.py`, `ui/viewport.py`, `ui/viewport_core/camera.py`, `ui/viewport_core/mouse_press_move.py`, `ui/viewport_core/mouse_release_pick.py`, `tests/test_camera_orbit.py`):
  - матрица вида переведена на честную орбитальную модель `(camera_target, camera_distance)` с сохранением совместимости `pan_x`/`pan_y`/`zoom`; детали на любом удалении от начала координат не улетают за камеру при повороте;
  - вращение ЛКМ выполняет орбиту вокруг центра выделенных панелей, точки попадания луча под курсором или текущей цели без скачка на старте, с ограничением угла наклона `[-89.9°, 89.9°]` и порогом 3 px против случайного сдвига при клике;
  - панорамирование ПКМ/СКМ, перетаскивание ViewCube и анимации стандартных видов синхронизированы с `camera_target` и `camera_distance`.
- **Быстрый аналитический зум к курсору и рейкаст геометрии помещения** (`cad/camera_math.py`, `ui/viewport_core/camera.py`, `ui/viewport_core/mouse_press_move.py`, `ui/viewport_core/room_render.py`, `tests/test_camera_zoom.py`):
  - `wheelEvent` переведён на аналитический расчёт зума за один рейкаст без `makeCurrent()` и без повторного опроса геометрии, с поддержкой тачпада (`pixelDelta`), защитой от всплесков прокрутки и модификаторами `Shift + колесо` (ускоренный шаг) / `Ctrl + колесо` (точный шаг);
  - в перспективе шаг приближения привязан к реальной глубине поверхности под курсором (без «залипания» после близкого осмотра и без пробития детали), в ортографии точка под курсором фиксируется без дрейфа на пределах дистанции;
  - в режиме «Помещение» рейкаст для зума и выбора 3D-pivot орбиты учитывает размещённые изделия, препятствия, видимые стены и пол.
- **Команда «Показать всё / вписать выделение» с сохранением ракурса (`F` и двойной клик СКМ)** (`cad/camera_math.py`, `ui/viewport_core/camera.py`, `ui/viewport_core/room_render.py`, `ui/viewport_core/mouse_release_pick.py`, `ui/viewport_core/keyboard_events.py`, `ui/main_window_core/menus_toolbars.py`, `ui/main_window_core/room_view_controls.py`, `tests/test_camera_fit_view.py`):
  - добавлен точный расчёт вписывания 8 вершин габаритного бокса с запасом в перспективе и ортографии без сброса текущих углов камеры и режима проекции;
  - в режиме изделия команда вписывает выделенные панели или всю сцену, в режиме помещения — выбранный объект помещения (изделие, препятствие, стену) или всё помещение;
  - добавлен пункт меню **Вид → Показать всё / вписать выделение (`F`)** и привязка на двойной клик СКМ (двойной клик ЛКМ оставлен без изменений).
- **Жёсткая привязка подписей граней ViewCube к плоскостям куба** (`ui/viewcube.py`, `tests/test_viewcube.py`):
  - подписи граней (`СПЕРЕДИ`, `СВЕРХУ`, `СПРАВА` и др.) переводятся из плоского экранного текста в векторный контур (`QPainterPath`) с аффинной проекцией (`QTransform`) на 4 угла грани, оптическим центрированием и отсечением по контуру грани — надписи поворачиваются и сжимаются строго вместе с плоскостью куба и не выходят за пределы граней.
- Исправлено автоматическое переоткрытие `CatalogService.instance()` при закрытом соединении и восстановление глобального состояния в тестах `AppContext`.
- Очищены дублирующие локальные импорты в `ui/main_window_core/tools_catalog.py` и `ui/panels/properties_panel.py`.

## [0.0.25] - 2026-12-04

### Added
- **Собственный формат файлов проекта `.ncs`, фирменная иконка для ОС и обратная совместимость с `.b3d`** (`core/project_io.py`, `core/file_association.py`, `core/background_tasks.py`, `main.py`, `ui/main_window.py`, `ui/home_page.py`, `ui/viewport.py`, `ui/icons/ncs_file.svg`, `ui/icons/ncs_file.png`, `ui/icons/ncs_file.ico`, `tests/test_ncs_format_and_icon.py`):
  - основным расширением проектов NestCraft Studio стало `.ncs` (для исключения путаницы с форматом `.b3d` БАЗИС-Мебельщика); диалог «Сохранить как…» по умолчанию сохраняет в `.ncs`, а диалог «Открыть…» и drag-and-drop в главное окно принимают как `.ncs`, так и устаревшие `.b3d` и `.json` без изменения структуры схемы (`FORMAT_VERSION = 0.0.13`);
  - автосохранение записывается в `autosave_recovery_<pid>.ncs`, при этом восстановление после сбоя и очистка поддерживают и старые файлы `autosave_recovery*.b3d`;
  - создана фирменная иконка расширения `.ncs` на базе `ui/icons/logo.svg` и палитры `splash.svg`: векторный `ui/icons/ncs_file.svg`, растровый `ui/icons/ncs_file.png` (`256×256`) и мультиразмерный Windows `ui/icons/ncs_file.ico` (`16`, `24`, `32`, `48`, `64`, `128`, `256` px);
  - добавлен модуль `core/file_association.py`, пункт меню **Файл → Ассоциировать файлы .ncs в ОС…** (и CLI `python -m core.file_association`) для регистрации `.ncs` и иконки в Windows (`HKCU\Software\Classes` + `SHChangeNotify`) и Linux (XDG MIME + hicolor + `.desktop`), а также открытие переданного в аргументах командной строки файла `.ncs`/`.b3d` при запуске `main.py`.
- **Одиночный крепёж по стыку по умолчанию, двухкликовый выбор панелей и перетаскивание по стыку** (`core/joint.py`, `core/hole_nav.py`, `ui/viewport.py`, `ui/main_window.py`, `ui/panels/structure_panel.py`, `ui/panels/properties_panel.py`, `ui/panels/joints_panel.py`, `tests/test_single_fastener_joint.py`):
  - из Конструктора фурнитуры (`Ctrl+H`) по умолчанию устанавливается одиночный крепёж (`single_fastener`, 1 шт.), скользящий вдоль продольной оси стыка с фиксацией по центру ширины стыка;
  - реализован выбор панелей двумя кликами мыши без `Shift` с подсветкой детали при наведении;
  - после клика постановки одиночного крепежа режим остаётся на том же стыке, позволяя поставить 2-й/3-й крепёж в других точках до нажатия `Esc` (переключение на массив доступно по `Tab` или `2`/`3`/`4`);
  - уже установленный одиночный крепёж можно двигать мышкой напрямую за отверстие вдоль стыка с поддержкой `Undo/Redo` (`EditJointCommand`);
  - в «Структуре модели» одиночные крепежи отображаются отдельными листовыми элементами фурнитуры (без обёртки «Стык: …») и не попадают в список стыков, а в панели «Свойства» для них выводятся неизменяемые поля **«Имя»**, **«Артикул»** и мировые координаты **«Положение X/Y/Z, мм»** (с обновлением при перетаскивании и удалением по `Delete` или ПКМ).
- **Модель параметрических схем стыков (в стиле БАЗИС-Мебельщика)** (`core/joint_schemes.py`, `core/joint.py`, `core/hole_nav.py`, `ui/panels/joints_panel.py`, `ui/panels/structure_panel.py`, `tests/test_joint_schemes.py`):
  - добавлены структуры `JointSchemeGroup`, `JointScheme`, `FastenerRef`, `LengthCountRule` и библиотека `JointSchemeLibrary` с деревом групп/подгрупп, валидацией и атомарным сохранением в `joint_schemes.json`;
  - поддержаны параметры схемы: основная и дополнительная фурнитура (например, конфирмат + шкант со смещением к центру стыка и режимом 1–2 симметрично), типы схем («Симметричная», «Равномерная», «От начала стыка», «От конца стыка»), отступ от краёв в мм или %, фиксация отступа, минимальная длина и ширина стыка и таблица «Количество основной фурнитуры на длину стыка»;
  - `JointRecord.from_scheme`, `compute_joint_record_placements` и `apply_joints_in_blocks` рассчитывают и сверлят одновременно основную и дополнительную фурнитуру стыка с сохранением в `.b3d` без смены версии формата.
- **Вкладка «Стыки» в Конструкторе фурнитуры** (`ui/joint_schemes_tab.py`, `ui/fastener_constructor_dialog.py`, `ui/main_window.py`, `ui/icons/struct_joint_scheme.svg`, `ui/icons/action_subgroup.svg`, `tests/test_joint_schemes_ui.py`):
  - в Конструктор фурнитуры добавлена вкладка **«Стыки»** с деревом групп, подгрупп и пресетов стыков слева (поиск, создание групп/подгрупп/схем, дублирование, переименование, перемещение в группу и удаление через кнопки и контекстное меню);
  - справа размещён редактор параметров схемы стыка в стиле БАЗИС-Мебельщика: выбор основной и дополнительной фурнитуры (`FastenerPickerDialog`), динамический блок смещения дополнительной фурнитуры, тип схемы, отступ от краёв в мм или %, фиксация отступа, минимальные длина/ширина стыка, редактируемая таблица «Количество основной фурнитуры на длину стыка» и расчёт числа крепежа на типовых длинах;
  - нарисованы 2 тематические SVG-иконки (`struct_joint_scheme.svg`, `action_subgroup.svg`) с перекраской под светлую и тёмную тему через `ui/theme.py`.
- **Интерактивная расстановка схем стыков на панелях** (`core/joint.py`, `ui/viewport.py`, `ui/main_window.py`, `tests/test_joint_schemes_placement.py`):
  - после выбора пресета на вкладке **«Стыки»** и нажатия **«OK»** запускается режим расстановки схемы: выбор первой и второй панели двумя кликами мыши без `Shift` (с подсветкой при наведении) → автоматический поиск стыка и 3D-превью основной (оранжевой) и дополнительной (голубой) фурнитуры с возможностью вращать/зумить сцену → подтверждение третьим кликом (или `Enter`) с поддержкой `Undo/Redo`;
  - после установки стыка режим остаётся активным и переходит к выбору следующей пары панелей до нажатия `Esc` (`Backspace` отменяет текущее превью для выбора другой пары).
- **Кратность шага основной фурнитуры и независимые смещения крепежа внутри стыка** (`core/joint_schemes.py`, `core/joint.py`, `tests/test_stage2_step_multiple_and_slot_offsets.py`):
  - в `JointScheme` добавлено поле `step_multiple_mm` («Кратность шага основной фурнитуры», мм) с округлением шага вниз без нарушения минимального отступа от краёв и обратной совместимостью при чтении старых схем;
  - каждому крепежу внутри стыка присвоен стабильный `slot_key` (`main:1..N`, `aux:{main_idx}:{sub_idx}`) с поддержкой независимого смещения (`params["fastener_offsets"]`) с сохранением в `.b3d`, защитой от наезда на соседние отверстия (`update_joint_fastener_slot_state`), поиском слота по 3D-отверстию (`find_joint_placement_for_hole`) и чистыми функциями локальной правки параметров стыка (`build_joint_scheme_update_state`, `build_joint_property_update_state`).
- **Свойства стыка в стиле БАЗИС внутри панели «Свойства»** (`ui/panels/properties_panel.py`, `ui/panels/structure_panel.py`, `ui/joint_schemes_tab.py`, `ui/main_window.py`, `tests/test_stage3_basis_joint_properties.py`):
  - вместо встроенной панели списка стыков (`JointsPanelWidget`) при клике по стыку в «Структуре модели» или по его 3D-отверстию открывается компактная таблица из 6 строк в стиле БАЗИС: сводка `N шт.` с названием схемы и кнопкой `...` для замены схемы (`JointSchemePickerDialog`, без кнопки `×`), локальная смена основной (`...`) и дополнительной (`...` / `×`) фурнитуры из Конструктора без изменения пресета в библиотеке, минимальный отступ от краёв, кратность шага основной фурнитуры и смещение дополнительной фурнитуры;
  - в редактор вкладки «Стыки» Конструктора фурнитуры добавлено поле «Кратность шага основной фурнитуры, мм»;
  - клик по дочернему крепежу внутри стыка в «Структуре модели» открывает его неизменяемые свойства (имя, роль, артикул, мировые координаты X/Y/Z).
- **Независимое перетаскивание крепежа внутри стыка в 3D-вьюпорте** (`core/joint.py`, `core/hole_nav.py`, `ui/viewport.py`, `tests/test_stage4_joint_fastener_drag.py`):
  - любой крепёж внутри стыка (основной или дополнительный в схеме стыка, элемент массива или одиночный крепёж, включая межблочные стыки) можно захватить ЛКМ за его 3D-отверстие и перетащить вдоль центральной линии стыка независимо от остальных крепежей стыка;
  - добавлена общая функция ограничения позиции `clamp_joint_slot_position` (отступы от краёв стыка и защита от наезда на соседние отверстия), используемая одновременно в живом 3D-превью (оранжевый цилиндр для основного крепежа, голубой — для дополнительного) и при фиксации перемещения одной командой `EditJointCommand` с поддержкой `Undo/Redo` и отменой по `Esc`.
- **Эксцентриковая стяжка в Конструкторе параметрической фурнитуры** (`core/fastener_constructor.py`, `core/joint_schemes.py`, `core/joint.py`, `core/issues.py`, `ui/fastener_constructor_dialog.py`, `ui/joint_schemes_tab.py`, `ui/viewport.py`, `ui/icons/fasteners/minifix_scheme1.svg`, `ui/icons/fasteners/minifix_scheme2.svg`, `tests/test_eccentric_constructor.py`):
  - вместо заглушки в Конструкторе фурнитуры активирована вкладка **«Эксцентриковая стяжка»** с тем же функционалом, что и у «Конфирмата»: таблица параметров (`№`, `Наименование`, `D1`, `H1`, `D`, `H`, `D2`, `H2`, `X`, `Y`, `A`, встроенные пресеты `Стяжка Rastex (Twister)` и `Стяжка Rastex (Rapid S)`), формулы с переменной толщины плиты `t` (`fx`), добавление/копирование/удаление, индикатор несохранённых изменений `*`, инженерные предупреждения и сохранение в `fastener_constructor_eccentric_rows.json`;
  - отрисованы 2 векторные CAD-схемы (`minifix_scheme1.svg`, `minifix_scheme2.svg`) с размерными линиями и адаптацией под светлую/тёмную тему (`ui/theme.py`), а также интерактивный 3D-предпросмотр стяжки (стойка, полка, шпилька `D1×H1`, шток `D×H` и цилиндр эксцентрика `D2×H2` на расстоянии `X`);
  - в таблицах Конструктора разрешён ввод `0` для отключения любого отдельного отверстия (например, для стяжки VB20 с `D=0, H=0, X=9.5, D2=20` торцевое отверстие не рисуется и не сверлится, а чашка сохраняет точный отступ `X=9.5` мм);
  - 3D-превью расстановки и перетаскивания крепежа во вьюпорте (`build_fastener_preview_cylinders`, `_draw_fastener_preview_parts`) переведено со сплошного цилиндра на реальную многокомпонентную геометрию устанавливаемой фурнитуры (ступенчатый конфирмат, шпилька + шток + чашка стяжки, VB20 без штока);
  - проверка пересечений отверстий (`core/issues.py`) не считает ошибкой штатную ортогональную пару отверстий одного крепежа (`joint_uid`, перпендикулярные оси, совпадение по продольной оси стыка в пределах 1 мм), сохраняя предупреждения для параллельных, смещённых, межстыковых и ручных коллизий.
- **Шкант в Конструкторе параметрической фурнитуры** (`core/fastener_constructor.py`, `core/joint_schemes.py`, `core/joint.py`, `ui/fastener_constructor_dialog.py`, `ui/joint_schemes_tab.py`, `ui/viewport.py`, `ui/icons/fasteners/dowel_scheme1.svg`, `ui/icons/fasteners/dowel_scheme2.svg`, `tests/test_dowel_constructor.py`):
  - вместо заглушки в Конструкторе фурнитуры активирована вкладка **«Шкант»** с тем же функционалом, что и у «Конфирмата» и «Эксцентриковой стяжки»: таблица параметров (`№`, `Наименование`, `D`, `H`, `H1`, `H2`, `Y`, встроенные пресеты `Шкант 8×35 (S=16)` и `Шкант 10×35 (S=16)`), формулы с переменной толщины плиты `t` (`fx`), ввод `0` для отключения отдельного отверстия, добавление/копирование/удаление, индикатор `*`, инженерные предупреждения и сохранение в `fastener_constructor_dowel_rows.json`;
  - отрисованы 2 векторные CAD-схемы (`dowel_scheme1.svg` для Т-стыка пласть+торец и `dowel_scheme2.svg` для стыка торец-торец `0,5 H`) с адаптацией под светлую/тёмную тему (`ui/theme.py`), а также интерактивный 3D-предпросмотр шканта между панелями;
  - реализована 3D-присадка и 3D-превью шканта как для Т-стыка (`ØD×H1` в пласть и `ØD×H2` в торец), так и для стыка торец-торец (`ØD×0,5 H` в оба торца через `drill_butt_depth`), включая использование шканта на вкладке «Стыки» в качестве основной или дополнительной фурнитуры.
- **Петли (90° обычные и 180° терминальные для фальш-панелей) в Конструкторе фурнитуры, схемах стыков и 3D-сцене** (`core/fastener_constructor.py`, `core/joint_schemes.py`, `core/joint.py`, `core/issues.py`, `ui/fastener_constructor_dialog.py`, `ui/joint_schemes_tab.py`, `ui/viewport.py`, `ui/main_window.py`, `ui/icons/fasteners/hinge_scheme1.svg`, `ui/icons/fasteners/hinge_scheme2.svg`, `tests/test_hinge_constructor.py`):
  - вместо заглушки в Конструкторе фурнитуры активирована вкладка **«Петля»** с таблицей из 17 колонок (`№`, `Наименование`, `D`, `H`, `Y`, `D1`, `H1`, `Y1`, `A1`, `D2`, `H2`, `A2`, `X1`, `X2`, `X3`, `D3`, `H3` — все поля кроме «Цвет», отсортированные по аналогии с конфирматом), 5 встроенными пресетами `MAKMART Corso` (вкладная, накладная, полунакладная и две терминальных под шуруп и евровинт), формулами (`fx` с переменной толщины плиты `t`), отключением отверстий через `0`, предупреждениями и сохранением в `fastener_constructor_hinge_rows.json`;
  - отрисованы 2 векторные CAD-схемы (`hinge_scheme1.svg` для обычной петли 90° и `hinge_scheme2.svg` для терминальной петли 180° на фальш-панель) с адаптацией под светлую и тёмную тему (`ui/theme.py`), а также интерактивный 3D-предпросмотр с переключателем режимов `90° обычная / 180° фальш-панель`;
  - реализован расширенный детектор петлевого стыка (`find_hinge_joint`, допуск зазора до `6 мм`) с автоопределением режима 90°/180° по нормалям панелей, сверлением чашки `D×H`, винтов чашки `D1×H1` и линейной/крестовой ответной планки (`X1/X2/X3`, `A2`, `D3×H3`), фиксацией ассоциативных граней (`hinge_assoc`) и проверкой их дрейфа (`hinge_face_drift`);
  - поддержаны одиночная постановка, схемы стыков (2/3/4+ петель по высоте фасада), перетаскивание всей петли за любое её отверстие вдоль кромки и переключение стороны фасада клавишей `R` в 3D-вьюпорте;
  - в проверках технологичности (`core/issues.py`) для чашки петли `Ø35` учтён порог остатка кромки `3.0 мм` и исключены ложные предупреждения пересечений между собственными отверстиями одной петли.

### Changed
- **Отвязка схем стыков от Библиотеки материалов и выделение только стыка** (`core/fastener_constructor.py`, `core/joint_schemes.py`, `core/joint.py`, `ui/joint_schemes_tab.py`, `ui/fastener_constructor_dialog.py`, `ui/main_window.py`, `ui/viewport.py`, `tests/test_stage1_constructor_only_and_joint_selection.py`):
  - схемы стыков и диалог выбора фурнитуры (`FastenerPickerDialog`) отвязаны от Библиотеки материалов (`CatalogService`) и работают с параметрической фурнитурой Конструктора (`list_constructor_fasteners` / `find_constructor_fastener`); встроенные пресеты пересобраны вокруг параметрических конфирматов Конструктора;
  - клик по стыку в «Структуре модели» или по его 3D-отверстию выделяет только сам стык (не выделяя соединённые панели), а нажатие `Delete` удаляет только выбранный стык с поддержкой `Undo/Redo`, оставляя панели нетронутыми.
- `APP_VERSION` → **0.0.25** (формат файла `.b3d` остаётся **0.0.13**, обратная совместимость сохранена).

### Fixed
- **Тёмная тема, иконки фурнитуры и горячая клавиша `Ctrl+H`** (`ui/fastener_constructor_dialog.py`, `ui/theme.py`, `ui/joint_schemes_tab.py`, `ui/main_window.py`):
  - иконки типов фурнитуры в Конструкторе на тёмной теме перекрашивались цепочкой замен, и часть цветов получалась неверной или не менялась; теперь перекраска выполняется за один проход;
  - цвет рамки полей ввода вынесен в токен темы `ThemeColors.input_border`; во вкладке «Стыки» убран захардкоженный цвет;
  - пункт меню и кнопка левой панели «Крепёж по стыку» используют один общий `QAction`, поэтому `Ctrl+H` больше не конфликтует сам с собой;
  - во вкладке «Стыки» возвращены полные подписи «Смещение дополнительной фурнитуры от основной», «Минимальная длина/ширина стыка для установки»;
  - окно «Библиотека материалов и крепежа» и диалоги присадки, зеркала и массива берут цвета подписей, подсказок и выделения из темы; окно библиотеки обновляет оформление при смене темы.

## [0.0.24] - 2026-11-26

### Added
- **Режим «Габаритная рамка помещения» и планировщик помещения (`.b3d` v`0.0.13`)** (`models/room_frame.py`, `core/room_geometry.py`, `ui/room_layout_dialog.py`, `ui/product_dialogs.py`, `ui/viewport.py`, `ui/main_window.py`, `ui/panels/structure_panel.py`, `ui/panels/properties_panel.py`, `core/undo.py`, `core/project_io.py`, `core/version.py`, `ui/icons/room_*.svg`, `tests/test_room_frame.py`):
  - вторая вкладка диалога «Создать модель» переименована в **«Габаритная рамка помещения»** с полями **«Наименование»**, **«Номер заказа»**, кнопкой **«Планировка помещения»** и индикатором **«Планировка закончена»** после нажатия **«Закончить планировку»**;
  - добавлен отдельный редактор планировки помещения `RoomLayoutDialog` с интерактивным 2D-планом (`RoomPlan2DCanvas`): произвольный замкнутый или незамкнутый контур стен (непрямые углы, непараллельные стены, удаление отдельной стены `delete_wall`), редактирование углов кликом по вершине (`set_vertex_angle` без искажения остальных углов контура), применение размеров и параметров по `Enter`, добавление ниш/выступов, точки замеров неровностей стен (2D-интерполяция отклонений), проёмы (двери с направлением и дугой открывания, окна с подоконником, проходы) и инженерные препятствия с зонами обслуживания;
  - реализована 3D/2D-отрисовка помещения в `Viewport3D` с вырезанными проёмами, смещёнными неровными стенами, дугами открывания дверей, переключением 2D/3D, управлением видимостью (стены, полупрозрачные стены, скрытие выбранной стены, пол, потолок, проёмы, препятствия, мебель) и автоматическим скрытием стен перед камерой (`auto_hide_front_walls` с прохождением кликов сквозь скрытые стены к мебели);
  - сохранена возможность конструировать панели, блоки, стыки и ассоциации с нуля непосредственно внутри габаритной рамки помещения (выделение кликом в 3D, ветка **«Конструкция в помещении»** в структуре модели, сохранение и автосохранение вместе с помещением);
  - поддержано размещение нескольких независимых изделий мебели (`PlacedProduct`) в помещении с сохранением локальной СК и габаритной рамки каждого изделия, двойной клик для перехода в редактор изделия и возврат в помещение по кнопке **«← Вернуться в помещение»**, привязка к стене под произвольным углом (`SnapProductToWallDialog`) и многоточечный анализ зазоров до неровных стен (`WallGapReportDialog`);
  - в режимах **«Каркас»** и **«X-Ray»** стены и элементы помещения работают по той же логике, что и панели: в «Каркасе» отображаются только контуры без заливки, а в «X-Ray» выполняется единый `depth-prepass` панелей и помещения с тёмными видимыми рёбрами и светло-серыми скрытыми рёбрами;
  - в панель «Проблемы» интегрированы проверки коллизий со стенами, проёмами, зонами открывания дверей, препятствиями/зонами обслуживания, соседней мебелью и выходом за контур помещения с учётом допуска касания;
  - нарисовано 17 векторных SVG-иконок (`ui/icons/room_*.svg`) в едином стиле NestCraft Studio с адаптацией под светлую и тёмную тему;
  - версия формата `.b3d` повышена до **`0.0.13`** с миграцией `0.0.12 → 0.0.13`, сохранением/восстановлением и обратимостью изменений через `EditRoomWorkspaceCommand`.
- **Явное создание блоков через контекстное меню структуры модели** (`models/panel.py`, `core/undo.py`, `ui/product_dialogs.py`, `ui/panels/structure_panel.py`, `ui/panels/properties_panel.py`, `ui/main_window.py`, `core/project_io.py`, `core/version.py`):
  - добавлен диалог `CreateBlockDialog` (**ПКМ в «Структуре модели» → «Создать блок…»**) с полем **«Название блока»**, галочкой **«Сборочная единица»** (управляет расстановкой позиций блока и его деталей) и кнопками **«ОК» / «Отмена»**;
  - добавлена обратимая команда `CreateBlockCommand` в `UndoStack`, поддержка редактирования признака `is_assembly` в панели «Свойства» и миграция формата `.b3d` **`0.0.11 → 0.0.12`** с сохранением полей `is_assembly` и `is_root`.
- **Стыки, одиночная фурнитура и ассоциации в «Структуре модели» + 5 векторных SVG-иконок** (`ui/icons/struct_*.svg`, `ui/panels/structure_panel.py`, `ui/panels/properties_panel.py`, `ui/panels/joints_panel.py`, `ui/panels/assoc_panel.py`, `core/joint.py`, `tests/test_structure_blocks_joints.py`):
  - нарисованы 5 тематических SVG-иконок в едином стиле NestCraft Studio (`struct_block.svg`, `struct_panel.svg`, `struct_joint.svg`, `struct_fastener.svg`, `struct_assoc.svg`) с адаптацией под светлую и тёмную тему;
  - стыки отображаются в «Структуре модели» как узлы-контейнеры (без позиций) с дочерними элементами одиночной фурнитуры (`get_joint_fastener_items`), а ассоциативные отверстия — как листовые элементы (без позиций);
  - панели **«Стыки»** (`JointsPanelWidget`) и **«Ассоциации»** (`AssocPanelWidget`) перенесены внутрь док-панели **«Свойства»** (`PropertiesDock`) и автоматически открываются при клике на соответствующий элемент в структуре модели или на 3D-отверстие.

### Changed
- **Замена всех эмодзи и псевдоиконок на единый набор тематических SVG-иконок** (`ui/icon_utils.py`, `ui/icons/action_*.svg`, `ui/icons/status_*.svg`, `ui/icons/view_*.svg`, `ui/icons/tool_*.svg`, `ui/icons/section_*.svg`, `ui/main_window.py`, `ui/viewport.py`, `ui/catalog_browser.py`, `ui/dialogs.py`, `ui/assoc_dialog.py`, `ui/panels/`, `core/issues.py`, `core/cad_kernel.py`, `core/background_tasks.py`, `core/dimension.py`, `tests/test_svg_icons_no_emojis.py`):
  - нарисовано 36 векторных SVG-иконок в линейном CAD-стиле NestCraft Studio (`currentColor`, автоматическая перекраска под светлую и тёмную тему через `ui/icon_utils.py`);
  - в главном окне, тулбарах, меню, каталоге, диалогах, док-панелях и строке состояния (`QStatusBar`) убраны все эмодзи и юникод-пиктограммы — вместо них отображаются векторные SVG-иконки, обновляемые при переключении темы;
  - в модулях `core/` (`issues.py`, `cad_kernel.py`, `background_tasks.py`, `dimension.py`) убраны эмодзи из диагностических и статусных текстов с сохранением строгого разделения слоёв без импортов `ui/`.
- **Плоская структура модели по умолчанию**: вновь созданные и вставленные (`Ctrl+C` / `Ctrl+V`) панели добавляются напрямую в корень модели без автоматического создания обёрток-блоков («Корпус 1», «Копия» и т.п.).
- Убраны отдельные док-панели «Стыки» и «Ассоциации» из правой колонки главного окна — освобождено рабочее пространство 3D-сцены.
- `APP_VERSION` → **0.0.24**; формат файла `.b3d` → **0.0.13** (автоматические миграции `0.0.11 → 0.0.12 → 0.0.13`).

### Fixed
- **Обрезка стен помещения при добавлении панели, падения `EditRoomWorkspaceCommand` и `SimpleMesh.add_quad`** (`ui/viewport.py`, `ui/main_window.py`, `tests/test_room_frame.py`):
  - габариты `room_workspace` (стены, препятствия и размещённая мебель) включены в расчёт адаптивных плоскостей отсечения `_scene_view_depth_bounds` (`z_near` / `z_far`), устранена диагональная обрезка стен при появлении панелей в сцене помещения;
  - исправлено падение `TypeError: EditRoomWorkspaceCommand.__init__() got an unexpected keyword argument 'old_ws'` при сохранении изменений планировки и неровностей стен (передаются `old_workspace` / `new_workspace`);
  - исправлено падение `TypeError: SimpleMesh.add_quad() takes 5 positional arguments but 6 were given` в `Viewport3D._build_oriented_box_mesh()` при отображении препятствий (радиаторов, труб, колонн) и размещённых изделий в 3D-сцене помещения.
- **Межблочные стыки и ассоциации** (`core/joint.py`, `core/assoc.py`, `core/issues.py`, `core/hole_nav.py`, `core/clipboard.py`, `core/undo.py`, `ui/viewport.py`, `ui/assoc_dialog.py`):
  - исправлена ошибка `«Стык ссылается на удалённую деталь»` и отсутствие крепежа при соединении панелей после `Ctrl+C` / `Ctrl+V` или панелей из разных блоков: расчёт стыков (`apply_joints_in_blocks`), ассоциаций (`apply_assoc_refs_in_blocks`), проверки проблем (`check_broken_joints_in_blocks`, `check_broken_assocs_in_blocks`), 3D-подсветка отверстий и диалог ассоциаций теперь резолвят детали по всей сцене.

## [0.0.23] - 2026-11-25

### Added
- **Домашняя страница при запуске приложения** (`ui/home_page.py`, `ui/main_window.py`, `ui/viewport.py`, `core/project_io.py`, `ui/icons/home_*.svg`, `tests/test_home_page.py`):
  - добавлен стартовый экран `HomePage`, открывающийся первым при запуске программы, в единой системной светлой/тёмной теме (`ui/theme.py`) с переключением обратно через пункт меню **Файл → Домашняя страница**;
  - левая колонка **«Запуск»**: «Создать модель» (открывает окно настроек изделия и габаритной рамки), «Открыть модель» (диалог выбора файла `.b3d`/`.json` с переходом в 3D-редактор), «Создать фурнитуру» (заглушка) и «Создать модуль» (заглушка) с временными векторными иконками (`home_new_model.svg`, `home_open_model.svg`, `home_new_fastener.svg`, `home_new_module.svg`);
  - правая колонка **«Последние файлы»**: список недавно открытых проектов в порядке открытия (`RecentFileEntry`, `build_recent_file_entries`, иконка `home_recent_file.svg`), открытие кликом или `Enter`, удаление отдельной записи через контекстное меню и очистка списка.
- **Создание модели изделия и габаритная рамка изделия (`.b3d` v`0.0.11`)** (`models/bounding_frame.py`, `ui/product_dialogs.py`, `ui/dialogs.py`, `ui/viewport.py`, `ui/main_window.py`, `ui/panels/structure_panel.py`, `core/undo.py`, `core/project_io.py`, `core/version.py`, `tests/test_bounding_frame.py`):
  - добавлен самостоятельный объект модели `BoundingFrame` (система координат NestCraft Studio: `X` — ширина, `Y` — высота, `Z` — глубина) с валидацией габаритов, расчётом стартовой геометрии новых панелей, 12 рёбрами для 3D-отрисовки и 26 точками привязки (углы, середины рёбер, центры граней); рамка не входит в `Block.panels` и исключена из производственных расчётов и коллизий;
  - кнопка **«Создать модель»** на домашней странице открывает диалог `CreateModelDialog` с выбором режима (**«Габаритная рамка»** по умолчанию и **«Планировка помещения»** как заглушка), полями **«Наименование»**, **«Номер заказа»** и размерами габаритной рамки (**Ширина / Высота / Глубина**); по «ОК» создаётся пустая модель с рамкой и автофокусом камеры, по «Отмена» — возврат на стартовый экран;
  - в меню **«Изделие»** добавлены пункты **«Параметры изделия…»** (`ProductParamsDialog` с обратимым редактированием через `EditProductParamsCommand` в `UndoStack`) и переключатель **«Показать габаритную рамку»** (дублируется в меню **«Вид»**): изменение размеров рамки обновляет только саму рамку и стартовые размеры вновь создаваемых панелей (`CreatePanelDialog`), не затрагивая уже созданные детали;
  - в `Viewport3D` добавлена отрисовка тонкого контура габаритной рамки, учёт рамки в автофокусе и адаптивных плоскостях `z_near / z_far`, а также магнитная и измерительная привязка к углам, рёбрам и граням видимой рамки без перехвата кликов выделения панелей;
  - версия формата `.b3d` повышена до **`0.0.11`** (`core/version.py`), добавлена миграция `0.0.10 → 0.0.11` (`_migrate_to_0_0_11`), сохранение/восстановление `order_number` и `bounding_frame` в файлах проекта и автосохранении; старые файлы без рамки открываются без ошибок.

### Changed
- `APP_VERSION` → **0.0.23**; формат файла `.b3d` → **0.0.11** (автоматическая миграция `0.0.10 → 0.0.11`).

### Fixed
- **Контрастность полей ввода в тёмной теме** (`ui/theme.py`, `ui/home_page.py`, `ui/product_dialogs.py`, `tests/test_theme.py`):
  - затемнён фон полей ввода и списков (`DARK.bg_input` → `#141416`) и выделены границы (`DARK.border` → `#4a4a50`), чтобы поля `QLineEdit`, `QSpinBox`, `QDoubleSpinBox` и `QComboBox` не сливались с панелями и диалогами;
  - фон контейнера вкладок `QTabWidget::pane` и активной вкладки `QTabBar::tab:selected` переведён с `bg_input` на `bg_panel` (`#2d2d2d` / `#f7f8fa`), добавлена подсветка рамок полей при наведении и фокусе, а hover кнопок сохранён контрастным.

## [0.0.22] - 2026-11-20

### Added
- **Формулы и статус несохранённых изменений (`*`) в конструкторе фурнитуры** (`core/fastener_constructor.py`, `ui/fastener_constructor_dialog.py`, `ui/main_window.py`, `tests/test_fastener_constructor_v019.py`):
  - в полях `D1`, `D2`, `H`, `H1` модели `ConfirmatParams` поддержаны персистентные формулы с переменными `D1`, `D2`, `H`, `H1`, толщиной плиты `t` и функциями `min/max/round/abs/sqrt` (например `=H - t + 4`, `D1 - 3`), а также разовые приращения `+=/-=/*=/=/`; реализованы топологический пересчёт зависимых полей, обнаружение циклов и транзакционный откат при ошибке;
  - в `FastenerConstructorDialog` добавлены делегат редактирования исходных формул (`_FormulaCellDelegate`), строка формулы `fx`, переключатель толщины плиты `t` для живого пересчёта и 3D-предпросмотра (при открытии подхватывает толщину выделенной панели), а также отображение ошибок и инженерных предупреждений (`validate_confirmat_row`);
  - добавлено отслеживание несохранённых изменений (`compute_rows_dirty_state`): статус `*` в заголовке окна, пометка изменённых строк в колонке `№` (`1*`), явная кнопка **«Сохранить»** (`Ctrl+S`) и безопасная **«Отмена»** без перезаписи `fastener_constructor_rows.json` до подтверждения.
- **Навигация от 3D-отверстия к стыку / ассоциации и двусторонняя 3D-подсветка группы отверстий** (`core/hole_nav.py`, `ui/viewport.py`, `ui/main_window.py`, `tests/test_hole_navigation.py`):
  - добавлен независимый от PyQt6 модуль `core/hole_nav.py` (`pick_hole_at_ray`, `hole_world_segment`, `ray_segment_closest`, `classify_hole_owner`, `collect_owner_holes`, `describe_hole_hit`) для точного выбора 3D-отверстий с учётом поворота панели (OBB), экранного ореола, плоскости сечения и перекрытия передними панелями (в режимах X-Ray и Wireframe выбор работает сквозь детали);
  - при наведении на отверстие во вьюпорте подсвечивается вся группа отверстий породившего стыка (янтарный) или ассоциации (голубой) и отображается компактная 2D-подсказка с типом владельца и размерами `Ø×глубина`;
  - переход к владельцу работает тремя способами: **двойной клик ЛКМ**, **`Alt + клик ЛКМ`** или **короткий ПКМ** (контекстное меню «Перейти к стыку / ассоциации», «Правка ассоциации…», «Сфокусировать камеру на отверстии» без конфликта с панорамированием при перетаскивании ПКМ);
  - `MainWindow.navigate_to_hole_owner` автоматически открывает/поднимает нужный док («Стыки», «Ассоциации» или «Свойства») и выделяет запись; обратная связь также синхронизирована — выбор стыка или ассоциации в док-панели подсвечивает все их отверстия в 3D (`set_active_hole_owner`).
- **Сплошная («мясистая») заглушка 3D-сечения по буферу трафарета (Stencil Cap) с процедурной штриховкой** (`main.py`, `core/glmath.py`, `ui/viewport.py`, `ui/main_window.py`):
  - в `QSurfaceFormat` при запуске и во вьюпорте выделен 8-битный stencil-буфер (`setStencilBufferSize(8)`); наличие stencil в текущем FBO `QOpenGLWidget` проверяется совместимым с OpenGL 3.3 Core вызовом `glGetFramebufferAttachmentParameteriv(..., GL_FRAMEBUFFER_ATTACHMENT_STENCIL_SIZE)` (без удалённого `GL_STENCIL_BITS`) с безопасным fallback на подсветку внутренних стенок (`!gl_FrontFacing`);
  - в `Viewport3D._draw_section_caps` реализован двухпроходный stencil-рендеринг на каждую разрезанную панель (шейдеры `_SECTION_MASK_VS/_FS` и `_SECTION_CAP_VS/_FS`, явный сброс `glFrontFace(GL_CCW)` / `glClearStencil(0)` после `QPainter`, `GL_INCR_WRAP` / `GL_DECR_WRAP` и `GL_NOTEQUAL` с записью глубины среза в Z-буфер — сквозные/глухие отверстия и пазы остаются открытыми, а скрытые рёбра за материалом корректно перекрываются);
  - добавлены функции `panel_intersects_section_plane`, `compute_section_cap_quad` (правый базис `(u_axis, v_axis, cap_normal)` и CCW-ориентация под `GL_CULL_FACE`) и `compute_section_cap_style` (встречные углы штриховки по `thickness_axis`, шаг штриховки для ХДФ 4.5 мм / ЛДСП 8.0 мм / толстых плит 12.0 мм, повышенный контраст и инверсия на тёмных декорах, акцентные цвета для выделения и коллизий, Евклидов градиент `dFdx/dFdy` с автоматическим удвоением октавы и подавлением муара при отдалении);
  - на панель инструментов сечения добавлена кнопка **`▤`** (`toggle_section_cap`) для переключения сплошной заглушки и полого контура;
  - тесты: `tests/test_section_cap.py`.
- **ViewCube в правом верхнем углу вьюпорта** (`ui/viewcube.py`, `ui/viewport.py`):
  - монолитная фасочная геометрия (6 граней с русскими подписями, 12 фасок рёбер под 45°, 8 треугольных фасок углов), кнопка «⌂ Домой» (изометрия + автофокус по сцене) и 3D-триада осей `X/Y/Z`;
  - вращение камеры перетаскиванием самого ViewCube вокруг 3D-опорной точки (`pan_for_pivot`, `pivot_from_pan`);
  - плавный перелёт камеры (~150 мс) между видами и при фокусе с однородным смешиванием матриц `Perspective ↔ Ortho` (`blend_projection_matrices`, `ORTHO_HALF_TAN`) без скачка масштаба; стандартные виды с панели инструментов тоже анимируются;
  - **СКМ-клик (без драга)** — плавный фокус на точку под курсором (`_cursor_focus_point`);
  - тесты: `tests/test_viewcube.py`.
- **Зафиксированы реализованные компоненты, ранее не отражённые в журнале изменений**:
  - **Параметрические стыки и док-панель «Стыки»** (`core/joint.py`, `ui/panels/joints_panel.py`, `core/undo.py`, `core/project_io.py`): класс `JointRecord`, пересчёт присадки `apply_joints` и миграция `.b3d` `0.0.6 → 0.0.7`, панель `JointsDock` (выбор пресета раскладки, шага, отступа, числа точек, индикация разорванных стыков `⚠`), а также обратимые команды `AddJointCommand`, `EditJointCommand`, `DeleteJointCommand` и `PlaceJointFastenerCommand` (тесты: `tests/test_parametric_joints_3_1.py`, `tests/test_broken_joints_1_3.py`, `tests/test_joint_uid_holes_1_2.py`, `tests/test_manual_holes_with_joints_1_1.py`);
  - **Док-панели «Структура модели» и «Обозреватель файлов» и базовые команды Undo/Redo** (`ui/panels/structure_panel.py`, `ui/panels/browser_panel.py`, `core/undo.py`): дерево блоков и панелей (`StructureDock`), библиотека параметрических заготовок кухонных модулей (`BrowserDock`) и команды `AddPanelCommand`, `DeleteItemsCommand`, `ReplaceBlocksCommand`, `SetHolesCommand`.

### Changed
- **Ассоциативные привязки `AssocRef` по паттерну face-attachments: якоря, дрейф грани, режим `Fixed` и диагностика** (`core/assoc.py`, `core/issues.py`, `ui/panels/assoc_panel.py`, `ui/assoc_dialog.py`, `ui/main_window.py`, `tests/test_assoc_refs.py`, `tests/test_issues_2_2.py`):
  - в `AssocRef` добавлены обратно совместимые поля `anchor` (центр и 4 угла грани `min_min` / `max_min` / `min_max` / `max_max` — отступ от угла не сдвигается при изменении размеров `source`), `face_hint` (снимок мировой нормали грани для обнаружения поворота/дрейфа `face_drifted`) и режим заморозки `fixed` (`fixed_local`, `fixed_axis`) без повышения `FORMAT_VERSION` (`0.0.10`);
  - добавлена типизированная диагностика `AssocAttachmentStatus` (`evaluate_assoc_ref`, `suggest_rebind_face`, `freeze_assoc_ref_state`, `unfreeze_assoc_ref_state`, `rebind_assoc_ref_state`, `resolve_assoc_world_point`), отличающая исправную привязку (`ok`), заморозку (`fixed`), предупреждения (`out_of_source_face`, `out_of_target`, `face_drifted`) и ошибки (`broken_missing_panel`, `broken_same_panel`, `broken_invalid_params`);
  - в реестр проверок модели `ISSUE_CHECKS` (`core/issues.py`) добавлена проверка `check_broken_assocs_in_blocks` — проблемные ассоциации автоматически попадают в окно «Проблемы» с выделением целевой детали;
  - в док-панель «Ассоциации» (`AssocDock`) и диалог `AssocRefDialog` добавлены выбор якоря грани, индикация статуса/счётчик проблем в заголовке (`⚠ N`), цветной баннер диагностики с рекомендацией и кнопки восстановления «📌 Зафиксировать / 🔗 Привязать» и «🧭 Подобрать грань» (с полной поддержкой Undo/Redo через `EditAssocRefCommand`).
- **Фрустум-адаптивные плоскости отсечения `z_near / z_far` по реальной глубине сцены** (`core/glmath.py`, `ui/viewport.py`, `tests/test_render_engine_v019.py`):
  - добавлена функция `compute_scene_view_depth_bounds` (точная O(1) проекция AABB и 8 углов OBB повёрнутых панелей на ось взгляда камеры + учёт 3D-осей, 2D-сетки и активных фантомов перемещения/вставки);
  - `compute_adaptive_clip_planes` обжимает `z_near` и `z_far` по фактическому интервалу глубин `[d_min, d_max]` с контролем `max_depth_ratio` при влёте камеры внутрь шкафа, повышая точность 24-битного Z-буфера в 10–30 раз (уменьшая z-fighting на тонких 4 мм задниках, кромках, отверстиях и заглушках сечения) при сохранении обратной совместимости 3-аргументного вызова.
- **Единая магнитная привязка `🧲 Магнит` вместо старого режима «Грань↔грань»** (`ui/viewport.py`, `ui/main_window.py`):
  кнопка на верхней панели управляет магнитной привязкой к точкам, рёбрам и граням соседних деталей одновременно при перемещении (`[G]`), вставке (`Ctrl+V`) и вытягивании торцов/углов (`Push-Pull`); при выключенной кнопке удержание `[Ctrl]` временно включает магнит.
- **Вытягивание за угол и перемещение в 2D-видах** (`core/glmath.py`, `ui/viewport.py`):
  растягивание за угол приведено к механике `Push-Pull` (противоположный угол неподвижен, поддержка наведения на магнит `🧲`), а при перемещении детали в ортографических 2D-видах проекция луча на рабочую плоскость (`project_ray_to_drag_plane`, `constrain_drag_delta_to_view`) сохраняет координату глубины вдоль оси взгляда неизменной.
- **Унификация 2D-оверлеев и подсказок в 3D-вьюпорте в стиле системной темы** (`ui/viewport.py`, `core/hole_nav.py`, `tests/test_hole_navigation.py`):
  - подсказка при наведении на 3D-отверстие (`_draw_hole_hover_overlay`, `describe_hole_hit`) сделана компактнее, очищена от эмодзи и лишних пояснений и переведена на палитру `current_theme()` (`bg_panel`, `border`, `text`, тонкая акцентная полоса слева, скругление `3 px`);
  - удалены всплывающие 2D-плашки живых коллизий (`_draw_live_collisions_overlay` — пересечения достаточно читаются за счёт 3D-подсветки), верхние плавающие HUD-баннеры и курсорная карточка в режимах перемещения (`[G]`, `_draw_drag_overlay`) и 3D-рулетки (`_draw_dimensions_overlay`, оставлены только геометрические маркеры и строка состояния);
  - 2D-бейджи размеров, углов и цели рулетки приведены к единому стилю темы программы (`_overlay_palette`).
- `APP_VERSION` → **0.0.22**; формат файла без изменений (**0.0.10**).

### Fixed
- **Полная адаптация конструктора фурнитуры к светлой теме и живому переключению темы ОС** (`ui/fastener_constructor_dialog.py`, `ui/theme.py`, `ui/icons/chevron_up.svg`, `ui/icons/chevron_down.svg`):
  - добавлено динамическое обновление палитры `_apply_theme` / `refresh_theme` (`showEvent`, `changeEvent`, вызов из `ui.theme.apply_theme` и передача `Qt.ColorScheme` напрямую в обработчик `colorSchemeChanged`) для левой панели иконок, 3D-предпросмотра (`ConfirmatPreview3D`), SVG-схем (`_SchemeWidget`), поля формулы `fx`, спинбокса толщины `Плита t`, подписей и таблицы;
  - снято жёсткое запекание цвета текста на обычных числовых ячейках таблицы (`ForegroundRole = None`), чтобы текст всегда сохранял контраст на светлом и тёмном фоне;
  - улучшена светлая палитра SVG-схем (`group.svg` / `group2.svg` — тёмно-графитовые контуры и контрастный янтарный цвет подписи `H1`), иконок типов крепежа и стрелок спинбокса; сокращена нижняя подсказка 3D-предпросмотра, чтобы она не обрезалась по правому краю.
- **Плоскости отсечения в анимации перехода `Perspective ↔ Ortho` и расчёт `_scene_bounding_radius`** (`ui/viewport.py`):
  исправлена передача отрицательного `z_near` из ортографического режима в `glmath.perspective(...)` на промежуточных кадрах перехода (`0 < _ortho_blend < 1`), а в `_scene_bounding_radius` опорная точка камеры теперь переводится из view-space в мировые координаты через `R^T` с учётом `world_aabb()` повёрнутых панелей.
- **Вызов функций с несколькими аргументами в формулах** (`core/formula.py`, `tests/test_formula.py`):
  исправлена нормализация десятичной запятой в `eval_math_expression`, которая ранее заменяла разделители аргументов в `min(...)`, `max(...)` и `round(x, n)` на точку и приводила к ошибке синтаксиса или неверному результату (поддерживаются `max(1, 2)`, `max(1,2)`, `round(10,556, 2)`, `round(10,556;2)`).

## [0.0.21] - 2026-11-12

### Added
- **Персистентные формулы (drivers)** (`core/drivers.py`, `core/formula.py`):
  выражение вроде `cw - 2*ct` или `w - 32` сохраняется на панели в `drivers[attr]` и
  пересчитывается при смене размеров панели или родительского корпуса.
  Переменные корпуса: `cw/ch/cd/ct` (и `cabinet_w` …). Относительные `+=`/`-=` не сохраняются.
- **Формат проекта 0.0.10**: поле `drivers` у панелей, миграция `0.0.9 → 0.0.10`.
- **Свойства / Undo** (`ui/panels/properties_panel.py`, `core/undo.py`): ввод формулы в таблице
  свойств записывает driver; голое число снимает; `EditPropertyCommand` откатывает driver;
  после изменения габаритов корпуса вызывается `apply_block_drivers`.
- Тесты: `tests/test_drivers.py`.

### Changed
- `APP_VERSION` → **0.0.21**; `FORMAT_VERSION` → **0.0.10**.

## [0.0.20] - 2026-11-12

### Added
- **Ассоциативные отверстия (`AssocRef`, kind=`face_hole`)** (`core/assoc.py`):
  отверстие на панели-target считается от грани панели-source (`X+`…`Z-`) + смещения `u`/`v`/`inset`,
  диаметр и глубина. При сдвиге/resize source или rebuild блока позиция пересчитывается (`apply_assoc_refs`).
- **Хранение на блоке** (`models/panel.py`): `block.assoc_refs`, `panel.assoc_hole_map`; отверстия
  помечаются тегом `a:<uid>` (7-е поле), ручные и стыковые отверстия не затрагиваются.
- **Формат проекта 0.0.9** (`core/project_io.py`, `core/version.py`):
  сериализация `assoc_refs` / `assoc_hole_map`, миграция `0.0.8 → 0.0.9`.
- **Совместимость со стыками** (`core/joint.py`): `apply_joints` сохраняет assoc-отверстия и
  в конце вызывает `apply_assoc_refs`.
- **Undo/Redo** (`core/undo.py`): `AddAssocRefCommand`, `EditAssocRefCommand`, `DeleteAssocRefCommand`;
  `MovePanelCommand` / `ResizePanelCommand` пересчитывают assoc при отсутствии joints.
- **Диалог создания и правки** (`ui/assoc_dialog.py`): target/source, грань, u/v, inset, Ø, глубина, ось;
  live-превью точки в 3D; режим правки по существующей ссылке.
- **Док «Ассоциации»** (`ui/panels/assoc_panel.py`): список ссылок, добавить / правка / удалить,
  быстрые поля параметров с merge в undo-стеке.
- **Интеграция в главное окно** (`ui/main_window.py`): меню «Инструменты → Ассоциативное отверстие…»
  (`Ctrl+Shift+H`), док справа под «Стыки», выделение target/source и превью при выборе в списке.
- **Превью в viewport** (`ui/viewport.py`): синий крест в мировой точке ассоциации
  (`set_assoc_preview_point` / `_draw_assoc_preview`).
- Тесты: `tests/test_assoc_refs.py`, `tests/test_assoc_undo.py` (smoke, миграция, undo/redo, сдвиг source).

### Changed
- `APP_VERSION` → **0.0.20**; `FORMAT_VERSION` остаётся **0.0.9** (введён в этой линии для assoc).

## [0.0.19] - 2026-11-08

### Added
- **Конструктор параметрической фурнитуры** (`ui/fastener_constructor_dialog.py`, `core/fastener_constructor.py`):
  при «Крепёж по стыку» открывается окно с вкладками Параметрическая / Пользовательская,
  левой панелью типов (иконки SVG), схемами размеров, таблицей параметров (D1/D2/H/H1)
  и 3D-предпросмотром конфирмата. Реализован тип «Конфирмат»; остальные кнопки — заглушки.
  Кнопки «Добавить / Удалить / Создать копию» управляют строками таблицы.
- **Персистентность строк конструктора крепежа** (`core/fastener_constructor.py`):
  пользовательские строки и выбранный вариант сохраняются между вызовами диалога
  в `fastener_constructor_rows.json` (в каталоге данных пользователя) и в памяти сессии.
- **Сквозная передача параметров `D1` / `D2` / `H` / `H1` в сверление и `JointRecord`** (`core/joint.py`, `ui/viewport.py`):
  выбранные в конструкторе диаметр в пласть (`D1`), диаметр в торец (`D2`) и глубина в торец (`H` / `H1`)
  применяются в `make_joint_holes` / `_hole_dims_for_fastener` и сохраняются в `JointRecord.params`
  при сериализации и пересчёте `apply_joints`.
- Иконки типов фурнитуры: `ui/icons/fasteners/*.svg` (петля, конфирмат, минификс, шкант…).
- **Копирование / вставка (Ctrl+C / Ctrl+V)** с точкой привязки:
  выделение → Ctrl+C → клик якоря → Ctrl+V → превью → клик размещения.
  Клон блоков и панелей с новыми `uid`, перепись `JointRecord`, Undo (`PasteBlocksCommand`).
  После вставки обновляется «Структура модели» (`scene_structure_changed`).
- **Пункты «Копировать (Ctrl+C)» и «Вставить (Ctrl+V)» в меню «Правка»** (`ui/main_window.py`):
  глобальные горячие клавиши окна с корректным пробросом текстового копирования/вставки, если фокус в поле ввода.
- **OBB-каркас повёрнутых панелей в предпросмотре вставки** (`core/clipboard.py`, `ui/viewport.py`):
  `panel_dict_preview_corners` и `_draw_oriented_box_wireframe` корректно рисуют фантом повёрнутых (`rx/ry/rz`) деталей.
- **Умная 3D-линейка / Контекстные измерения в 3D** (`core/dimension.py`, `ui/viewport.py`):
  единый инструмент измерения (`M`) автоматически распознаёт тип геометрии под курсором без переключения режимов:
  две параллельные грани панелей → чистое перпендикулярное расстояние **«В свету»** (или толщина детали);
  две непараллельные грани → **угол между гранями**;
  наведение на отверстие → паспорт `Ø × глубина` и отступы до кромок;
  два отверстия → **межцентровый шаг** с автоопределением кратности **«Системе 32»** (`N×32`);
  отверстие + грань → точный перпендикулярный отступ от центра отверстия до плоскости грани;
  ребро → длина ребра `L`.
- **Пакет 1 улучшений 3D-движка — «Качество картинки и читаемость 3D»** (`core/glmath.py`, `ui/viewport.py`):
  двухточечный асимметричный студийный свет (`Key + Fill + Ambient`), привязанный к камере (`compute_camera_studio_lights`),
  гарантирует, что любые три взаимно перпендикулярные грани детали всегда имеют разный тон;
  стабилизация плоских граней через аналитическую производную `cross(dFdx(vPos), dFdy(vPos))` в `_SOLID_FS`
  устраняет «подушкообразное» размытие на острых 90° кромках при сохранении гладких цилиндров отверстий;
  адаптивные плоскости отсечения `z_near` / `z_far` (`compute_adaptive_clip_planes`, `_scene_bounding_radius`)
  повышают точность буфера глубины в 10–15 раз при макро-осмотре крепежа и исключают Z-fighting контуров (`glPolygonOffset`).
- **Пакет 3 улучшений 3D-движка — «Скорость 3D-пикинга и бесшовный ребилд»** (`models/panel.py`, `core/geometry_service.py`, `ui/viewport.py`):
  кэширование мировых углов и точек привязки панели (`pose_key`, `snap_cache_token`, `_collect_panel_snap_points`)
  с автоматической инвалидацией при `rebuild_geometry()`;
  быстрое экранное отсечение по 8 углам бокса (`_panel_within_screen_radius` / Screen-Space BBox Cull) перед проверкой
  отверстий, рёбер и пересечения луча с гранями в режимах Рулетки (`M`), Перемещения (`G`) и Вставки (`Ctrl+V`);
  удержание предыдущего меша и GPU-буфера (`VAO/VBO/EBO`) детали при пересборке отверстий/пазов на той же позе
  без мигания детали в сплошной AABB-параллелепипед.
- **Пакет 2 улучшений 3D-движка — «Сечение 3D-вида (`GL_CLIP_DISTANCE0`) + Режим Призраков окружения (`Isolate / Ghost Others`)»** (`core/glmath.py`, `ui/viewport.py`, `ui/main_window.py`):
  аппаратное 3D-сечение сцены на уровне вершинного шейдера (`GL_CLIP_DISTANCE0`, `uClipPlane`) с выбором оси (`X / Y / Z`),
  реверсом направления (`⇄`), ползунком глубины (`0..100%` габарита изделия или `Alt + Колесо мыши`), янтарной рамкой секущей плоскости
  и подсветкой внутренних стенок распила (`!gl_FrontFacing`);
  фильтрация точек привязки и 3D-луча выбора (`point_passes_clip_plane`) по активной плоскости сечения — отсечённые фасад или боковина
  пропускают клик и рулетку прямо к внутренним полкам и каналам сверления;
  режим **«Призраки окружения» (`I`)**: двухпроходная отрисовка, при которой невыделенные детали становятся полупрозрачными (`alpha=0.18`,
  `glDepthMask(GL_FALSE)`) и пропускают луч выбора сквозь внешние стенки корпуса.
- **Умные поля ввода с формулами + «Тянуть грань в 3D» (Direct Face Push-Pull)** (`core/formula.py`, `ui/panels/properties_panel.py`, `ui/dialogs.py`, `ui/main_window.py`, `ui/viewport.py`):
  безопасный AST-вычислитель выражений (`eval_math_expression`, `SmartDoubleSpinBox`) во всех числовых полях инспектора свойств,
  верхней панели координат `X / Y / Z` и диалогов создания панели и сверления: поддержка формул (`600 - 32`, `720 / 3`, `(800 - 3*16)/2`),
  относительных приращений (`+= 50`, `-= 32`, `*= 2`, `/= 2`) и переменных текущей детали (`w`, `h`, `d`, `t`, `x`, `y`, `z`, `cur`);
  в режиме масштабирования (`S`) на рабочих торцах детали отображаются круглые 3D-хэндлы **«Тянуть грань»** (`+X`, `-X`, `+Y`, `-Y`, `+Z`, `-Z`)
  с подсветкой контура грани, 3D-стрелкой нормали и магнитным прилипанием (`Snap`) к боковинам/полкам соседних деталей при неподвижной противоположной грани.
- **Живая подсветка коллизий в 3D + Зеркальная копия / Линейный массив деталей** (`core/array_mirror.py`, `core/glmath.py`, `core/undo.py`, `ui/dialogs.py`, `ui/main_window.py`, `ui/viewport.py`):
  быстрый детектор пересечений в реальном времени (`find_live_panel_collisions`, `compute_aabb_intersection_box`, `Alt+C`) с кэшированием по `pose_key()`
  мгновенно подсвечивает врезающиеся друг в друга панели алым оттенком, рисует 3D-каркас объёма врезания с диагоналями и выводит бейдж `⚡ Врезание ... мм` прямо во время перетаскивания (`G`), растяжения грани (`S`) или правки координат;
  **Зеркальная копия (`Ctrl+M`, `MirrorPanelDialog`)** отражает деталь по оси `X / Y / Z` относительно центра корпуса, собственного торца или произвольной координаты с автоматическим зеркалированием кромок (`left ↔ right`, `top ↔ bottom`), пазов и отверстий сверловки;
  **Линейный массив (`Ctrl+Shift+A`, `LinearArrayDialog`, `AddMultiplePanelsCommand`)** размножает полки и перегородки вдоль оси `X / Y / Z` в 3 режимах: фиксированный шаг от торца до торца, чистый просвет «в свету» между деталями или автоматическое деление внутреннего проёма шкафа на `N+1` равных ниш (с поддержкой формул в `SmartDoubleSpinBox` и единым шагом `Undo/Redo`).
- **Системная тема UI** (`ui/theme.py`): светлая и тёмная в духе VS Code,
  переключение по схеме ОС (`colorSchemeChanged`), палитра + stylesheet.
- **Справка → Что нового…**: список версий слева, текст изменений справа
  из `CHANGELOG.md` (`core/changelog.py`, `ui/whats_new_dialog.py`).
- Иконки инструментов левой панели (крепёж, дублировать, переместить, рулетка…);
  подписи убраны, остались tooltip.
- Детальная иконка **«Крепёж по стыку»** (`ui/icons/tool_fastener.svg`) на левой панели и в меню «Инструменты».
- Современные шевроны для `QComboBox` / `QSpinBox` и крестик закрытия вкладки.

### Changed
- Светлая тема: разные фоны зон (окно / тулбары / доки / контент) и более
  заметные границы — панели не сливаются в один белый фон.
- «О программе»: убран путь к лог-файлу (есть **Справка → Открыть папку логов…**).

### Fixed
- **Единый ремаппинг `joint_uid` при `Ctrl+C` / `Ctrl+V`** (`core/clipboard.py`):
  предварительное резервирование новых UID стыков (`_prepopulate_joint_uids`) синхронизирует `JointRecord.uid`,
  ключи и элементы `panel.joint_hole_map` и 7-е поле `hole_joint_uid` в `panel.holes`, исключая дублирование отверстий
  при повторном `apply_joints`; при копировании одиночной просверленной панели без ответной детали осиротевшие
  стыковые отверстия переводятся в ручные (6 полей).
- **Учёт `center_offset` в `compute_joint_record_points`** (`core/joint.py`) и маркировка `tag_joint_hole` в `Viewport3D._place_fastener_at_preview`.
- **Чистота кода и тестов ревизии 0.0.19**: удалены неиспользуемые импорты, заменены тихие `except Exception: pass`
  на `_log.debug(...)` в `core/changelog.py` и `ui/theme.py`, расширен `numpy`-стаб в `tests/conftest.py`.
- B-Rep с пазами/отверстиями: синхронная сборка на UI-потоке, в заливке
  видны реальные вырезы (не только контур AABB).
- OCC/mesh: в UI передаётся только копия mesh, без solid из worker-потока.

## \[0.0.18\] - 2026-10-31


### Fixed — ревизия 4 §1.7 caplog / get_logger
- `get_logger`: явно `propagate=True` (записи доходят до file handler и caplog).
- `test_get_controller_1_5`: проверка имени `nestcraft.panel` + сообщения об ошибке.


### Fixed — ревизия 4 §1.6 гигиена архива
- `scripts/pack_src.sh`: zip без `__pycache__`, `.pyc`, `.pytest_cache`, `.ruff_cache`, `*.log`, DB каталога.
- `.gitignore`: `.ruff_cache/`, `.mypy_cache/`.


### Fixed — ревизия 4 §1.5 линтер ui/
- E702: разбиты строки с `;` в wireframe отверстий.
- F841: удалены мёртвые переменные палитры snap.
- F403/F405: `from OpenGL.GL import *` → явный список имён в `viewport.py`.
- per-file-ignores для ui: только BLE001.


### Added — ревизия 4 §1.4 реальный probe PID + Windows CI
- `test_probe_does_not_kill_live_process`: subprocess.sleep, assert poll is None.
- CI job `windows-pid` на `windows-latest` для test_pid_alive / test_pid_start.


### Fixed — ревизия 4 §1.3 WinAPI types + process_start
- `OpenProcess`/`GetExitCodeProcess`/`CloseHandle`/`GetProcessTimes`: argtypes/restype.
- `autosave_meta.process_start` + `is_same_process` против переиспользования PID.
- Без зависимости от psutil (WinAPI / Linux `/proc`).


### Fixed — ревизия 4 §1.2 без _Dummy в issues
- Удалены `_is_dummy_solid` и ветка AABB-fallback по имени `_Dummy` в `check_collisions_in_blocks`.
- Коллизии только через `CADKernel.find_scene_collisions` (как в UI).
- Тест: нет `_Dummy` в core/models/ui.


### Fixed — ревизия 4 §1.1 ручные отверстия + стыки
- При наличии `JointRecord` ручные отверстия **ремапятся** под новые габариты (`_remap_holes`),
  а не остаются на старых координатах; стыковые пересчитывает `apply_joints`.


### Fixed — ревизия 3 §1.6 линтер и mypy
- BLE001 активен для `models/` и `core/joint.py`; границы помечены `# noqa: BLE001`.
- per-file-ignores сужены до интеграции (OpenGL/Qt/SQLite/IO).
- CI: `mypy core models` с `continue-on-error: true`.


### Fixed — ревизия 3 §1.5 Panel._get_controller
- `ImportError` → тихий None (headless).
- Прочие исключения → `log.exception`, затем None (не маскируем сбой каталога).


### Fixed — ревизия 3 §1.4 тестовый код вне продакшена
- Удалена ветка `_Dummy` из `CADKernel.check_collision`.
- Stub в `conftest.py`: AABB-пересечение через `__and__` / `volume`.
- Headless Qt: единый `core/_qt_compat.py` (geometry_service, background_tasks).


### Added — ревизия 3 §1.7 CI slow + build123d matrix
- Job `slow` в `.github/workflows/tests.yml`: матрица `build123d==0.9.0` и `latest`.
- Проверка `Extrinsic.XYZ` перед `pytest -m slow`.
- Основной job по-прежнему `not slow and not gui`.


### Fixed — ревизия 3 §1.3 разорванный стык в «Проблемах»
- `check_broken_joints_in_blocks`: `joint_broken` (не касаются) и `joint_panel_missing`.
- Панель «Стыки»: разорванные записи помечаются ⚠ и красным.


### Fixed — ревизия 3 §1.2 joint_uid на отверстиях стыка
- Отверстия стыка: 7-й элемент кортежа = `joint_uid` (формат **0.0.8**).
- `extract_manual_holes` сначала смотрит метку, затем legacy `joint_hole_map`.
- Миграция `0.0.7 → 0.0.8` проставляет метки по карте.
- CADKernel по-прежнему берёт `hole[:6]`.


### Fixed — ревизия 3 §1.1 is_pid_running на Windows
- `_pid_alive_native`: на `win32` — `OpenProcess` + `GetExitCodeProcess` (STILL_ACTIVE),
  без `os.kill` (который на Windows завершает процесс).
- Linux/macOS по-прежнему `os.kill(pid, 0)`.
- Тесты: `tests/test_pid_alive_1_1.py`.

### Added & Improved — Единый механизм фоновых операций и снимков (ревизия 2, п. 2.4 и 1.11)
- **`core/background_tasks.py`, `core/project_io.py`, `core/cad_kernel.py`, `ui/main_window.py`**:
  - Введён единый менеджер фоновых задач `BackgroundTaskManager` на базе `QThreadPool` и `BackgroundTaskRunnable` с общими сигналами `task_started`, `task_progress`, `task_finished`, `task_failed` и отображением прогресса в строке состояния главного окна.
  - **Фоновый анализ коллизий по снимкам (`CollisionPanelSnapshot`)**: воркер больше не обращается к живым объектам `Panel` и их `solid` из другого потока, а строит B-Rep тела из неизменяемых снимков (`uid`, габариты, координаты, поворот, пазы, отверстия) с последующим сопоставлением результатов по `uid`.
  - **Фоновое автосохранение с изоляцией по PID**: снимок словаря сцены формируется на UI-потоке (`create_autosave_snapshot`), а сериализация JSON и атомарная запись на диск выполняются в `QRunnable` (`write_autosave_snapshot`). В имя файла автосохранения добавлен PID процесса (`autosave_recovery_<pid>.b3d`) с проверкой активности процесса (`is_pid_running`), благодаря чему параллельно запущенные экземпляры не перезаписывают и не удаляют файлы друг друга.
  - **Фоновая загрузка больших файлов (`ProjectDataSnapshot`)**: чтение файла, разбор JSON и прогон цепочки миграций вынесены в `QRunnable` (`read_project_snapshot`), а материализация блоков и панелей выполняется по сигналу завершения (`materialize_project_snapshot`).
  - Покрыто модульными тестами в `tests/test_background_tasks_2_4.py`.

### Added & Improved — Единое окно «Проблемы» и реестр проверок модели (ревизия 2, п. 2.2 и 3.8)
- **`core/issues.py`, `ui/panels/history_panel.py`, `ui/main_window.py`, `core/undo.py`**:
  - Введён единый класс замечания `Issue(severity, panel_uid, code, message)` и реестр проверок `ISSUE_CHECKS` (`check(blocks) -> list[Issue]`, `check_scene_issues(blocks)`).
  - Реализованы и объединены в общий список проверки модели и технологичности: отсутствующий материал (`missing_material`) и деталь без материала (`no_material`), отсутствующая кромка (`missing_edge`), ширина кромки меньше толщины детали (`edge_width_too_small`), несовместимость толщины детали с крепежом (`fastener_thickness_min` / `fastener_thickness_max`), отверстие ближе минимального отступа от края (`hole_near_edge`), попадание отверстия в паз (`hole_in_groove`), пересечение отверстий между собой (`holes_intersect`), превышение размера стандартного листа (`oversized_panel`), 3D-пересечение деталей (`panel_collision`) и сбой проверки пересечений (`collision_check_failed`).
  - Разрозненные предупреждения при открытии/восстановлении файла, правке свойств, установке присадки и анализе коллизий сведены в док-панель «Проблемы» (`AnalysisDock`); двойной клик по замечанию выделяет соответствующую деталь в сцене по её `uid` (`select_panel_by_uid`).
  - Покрыто модульными тестами в `tests/test_issues_2_2.py`.

### Refactored — Разделение модели `Panel` и сервисов через `SceneController` (ревизия 2, п. 2.1)
- **`models/panel.py`, `core/scene_controller.py`, `core/geometry_service.py`, `core/project_io.py`, `core/undo.py`, `tests/conftest.py`**:
  - Класс `Panel` переведён на `@dataclass(eq=False)` без прямых импортов `CatalogService`, `GeometryService` и `CADKernel`.
  - Создан менеджер сцены `SceneController` (`core/scene_controller.py`), связывающий чистую модель `Panel` с `CatalogService` (разрешение и назначение материалов, толщина плиты, кромки и контроль удалённых ссылок) и `GeometryService` (пересборка геометрии панелей и блоков).
  - В `GeometryService` добавлен безопасный headless-режим без `PyQt6`, благодаря чему `tests/conftest.py` больше не подменяет `core.geometry_service` и `core.cad_kernel` в `sys.modules`.
  - Покрыто модульными тестами в `tests/test_scene_controller_2_1.py`.

### Added & Improved — Качество кода: линтер, типизация и очистка импортов (ревизия 2, п. 2.3)
- **`pyproject.toml`, `.pre-commit-config.yaml`, `requirements-dev.txt`, `core/`, `models/`, `ui/`**:
  - Настроены `ruff` (`E`, `F`, `S110`, `BLE001`) и `mypy` (статическая проверка типов для пакетов `core/` и `models/`) в `pyproject.toml`, а также хуки `.pre-commit-config.yaml`.
  - Вычищены все неиспользуемые импорты в `core/`, `models/` и `ui/`.
  - Добавлен модульный тест `tests/test_code_quality_2_3.py`, контролирующий отсутствие мёртвых импортов и наличие конфигураций качества кода.

### Fixed & Improved — Тесты, CI и очистка архива от кэш-артефактов (ревизия 2, п. 1.9)
- **`.gitignore`, `.github/workflows/tests.yml`, `tests/test_performance_2_5.py`, `tests/test_cad_kernel_real_b123d.py`, `tests/conftest.py`**:
  - Из дерева проекта и архивов поставки исключены `.pytest_cache/`, `__pycache__/`, `*.pyc`, `*.log`, `build/`, `dist/`.
  - В `test_scene_gpu_ids_and_line_batching()` (`tests/test_performance_2_5.py`) добавлен `pytest.importorskip("PyQt6")`, чтобы тест корректно пропускался в headless-окружениях без `PyQt6`.
  - Добавлен модуль `tests/test_cad_kernel_real_b123d.py` с маркером `@pytest.mark.slow` для проверки реальных булевых операций `CADKernel` на `build123d` (вычитание отверстий и пазов, проверка пересечений `check_collision`).
  - Настроен CI-воркфлоу `.github/workflows/tests.yml` (Python 3.12, `pip install -r requirements-dev.txt`, `ruff check`, `pytest -m "not slow and not gui"` с `QT_QPA_PLATFORM: offscreen`).

### Fixed — Устранение глухих `except Exception: pass` и настройка линтера (ревизия 2, п. 1.10)
- **`core/`, `models/`, `ui/`, `pyproject.toml`, `tests/test_no_silent_except_1_10.py`**:
  - Во всех модулях `core/` (`core/catalog/db.py`, `core/joint.py`, `core/project_io.py`, `core/undo.py`, `core/issues.py`, `core/logging_setup.py`), `models/panel.py` и `ui/` (`ui/viewport.py`, `ui/main_window.py`, `ui/panels/properties_panel.py`, `ui/catalog_browser.py`, `ui/dialogs.py`) устранены глухие перехваты `except ...: pass`: непредвиденные сбои записываются через `_log.exception(...)`, а ожидаемые граничные состояния (отключение ещё не привязанных сигналов Qt, очистка временных файлов, ограничения драйвера GL Core Profile) логируются через `_log.debug(...)` с поясняющими комментариями.
  - Добавлен `pyproject.toml` с конфигурацией `ruff` (`S110` `try-except-pass`, `BLE001` `blind-except`) и AST-тест `tests/test_no_silent_except_1_10.py`, предотвращающий появление новых глухих обработчиков исключений.

### Fixed — Сбор и отображение несовместимости крепежа с толщиной детали в списке «Проблемы» (ревизия 2, п. 1.8)
- **`core/issues.py`, `core/joint.py`, `ui/viewport.py`, `ui/panels/history_panel.py`, `ui/main_window.py`**: добавлен класс `Issue(severity, panel_uid, code, message)` и реестр проверок `check_scene_issues(blocks)`. При нарушении ограничений `min_panel_thickness` / `max_panel_thickness` крепежа замечание не только пишется в `nestcraft.log`, но и сохраняется как `Issue`, выводится в строке состояния при установке крепежа и попадает в панель «Проблемы и анализ модели» (`AnalysisDock`) с переходом к детали по двойному клику (`select_panel_by_uid`). Покрыто тестом `test_fastener_thickness_incompatibility_collected_as_issue`.

### Fixed — Определение толщины детали в стыках через `panel.get_thickness()` вместо `min(width, height, depth)` (ревизия 2, п. 1.7)
- **`is_face_drilling`, `_hole_dims_for_fastener` (`core/joint.py`) и `Panel` (`models/panel.py`)**: в функциях расчёта присадки стыков и пазов вместо `min(width, height, depth)` используется `panel.get_thickness()` с учётом `thickness_axis`. У узких планок/царг (например, `16×10×500` мм из плиты 16 мм) сверление в пласть и глубина отверстий определяются по реальной толщине плиты (16 мм), а не по узкому габариту (10 мм). Покрыто модульным тестом `test_narrow_strip_16x10x500_uses_get_thickness`.

### Fixed — Исключение ошибочного кэширования сбоев при проверке коллизий (ревизия 2, п. 1.6)
- **`CADKernel.check_collision`, `CADKernel.find_scene_collisions` (`core/cad_kernel.py`), `MainWindow` (`ui/main_window.py`)**: при исключении во время построения `solid` или булева пересечения `solid_a & solid_b` ошибка логируется через `get_logger("cad_kernel").exception("collision failed")`, а результат `0.0` больше не записывается в `CADKernel._COLLISION_CACHE`. В пакетном анализе пересечений такие пары возвращаются с `vol=None` и отображаются в панели «Анализ пересечений» как `«⚠️ Не удалось проверить: …»` без заморозки кэша сцены.

### Fixed — Прямой импорт `build123d` без молчаливой подмены на `None` (ревизия 2, п. 1.5)
- **`core/cad_kernel.py`, `main.py`, `requirements.txt`, `core/version.py`**: из продакшен-кода `core/cad_kernel.py` убран блок `try/except ImportError: Box = Cylinder = ... = None` (заглушка `build123d` оставлена только в `tests/conftest.py`). В `main.py` при отсутствии или несовместимой версии `build123d` перехватывается `ImportError` с выводом понятного сообщения `«Установите build123d версии >= 0.9.0…»`; минимальная версия в `requirements.txt` поднята до `build123d>=0.9.0`.

### Fixed — Реальный прогрев ядра B-Rep на splash-экране (ревизия 2, п. 1.4)
- **`CADKernel.warmup()` (`core/cad_kernel.py`, `main.py`)**: на этапе «Прогрев ядра B-Rep (build123d)» вместо чисто питоновского `make_aabb_mesh` выполняется реальная сборка твердотельной детали с булевым вычитанием отверстия (`build_panel_solid_data(0, 0, 0, 16, 100, 100, holes=[(8, 50, 50, 3.5, 16, 'X')])`) и её триангуляция (`get_render_mesh`), что прогревает конвейер OpenCASCADE/build123d до создания главного окна.

### Fixed — Валидация параметров корпуса внутри `EditPropertyCommand` (ревизия 2, п. 1.3)
- **`EditPropertyCommand._apply_value` (`core/undo.py`) и `ValidationError` (`core/validation.py`)**: перед изменением структурных параметров `ParametricCabinet` (`width`, `height`, `depth`, `thickness`, `shelves_count`) вызывается `validate_cabinet_params(**cabinet_params_from_obj(obj, {attr: value}))`. При нарушении ограничений (например, `width=30`) команда выбрасывает `ValidationError` без модификации корпуса и его деталей и без записи шага в стек отмены; `MainWindow._on_property_applied` отображает причину отклонения в строке состояния.

### Fixed — Пропорциональное растягивание рядов присадки при изменении габаритов корпуса (ревизия 2, п. 1.2)
- **`ParametricCabinet._remap_holes` (`models/panel.py`)**: отверстия группируются по одной линии сверления `(drill_axis, поперечные координаты)`; для групп из $\ge 2$ отверстий вдоль изменившегося габарита координаты растягиваются между крайними точками (`_stretch_coord`) с сохранением отступов от краёв (средние отверстия остаются равноудалёнными, а не залипают у левого/нижнего ребра). Одиночные отверстия по-прежнему привязываются к ближайшему ребру (`_remap_local_coord`).

### Fixed — Индикатор несохранённых изменений после слияния команд (ревизия 2, п. 1.1)
- **`UndoStack.push` (`core/undo.py`)**: команда с `merge=True` (сдвиг детали стрелками или мышью, растягивание за ручку, быстрое редактирование свойства) больше не сливается в команду, являющуюся точкой сохранения (`self._clean_top`). Сдвиг после `Ctrl+S` теперь гарантированно переводит `is_clean()` в `False` (появляется `*` в заголовке окна, срабатывает защита при закрытии), а `Ctrl+Z` отменяет только изменения, сделанные после сохранения.

### Added & Improved — Устойчивость проекта и данных (п. 2.8 плана)
- **Автосохранение и восстановление после сбоя (`core/project_io.py`, `ui/main_window.py`)**:
  - Автоматическая запись несохранённых изменений во временный файл `AppDataLocation/autosave/autosave_recovery.b3d` (по таймеру и при модификации сцены).
  - При штатном сохранении, закрытии, создании нового или открытии другого проекта временный файл очищается (`clear_autosave`).
  - При запуске после нештатного завершения программа обнаруживает резервную копию и предлагает восстановить проект со всеми деталями, именем и исходным путём сохранения.
- **Список недавних файлов (`core/project_io.py`, `ui/main_window.py`)**:
  - Хранение до 10 недавних проектов в `AppDataLocation/recent_files.json` (`add_recent_file`, `load_recent_files`, `remove_recent_file`, `clear_recent_files`).
  - Подменю **«Файл → Недавние файлы»** для быстрого открытия проектов и очистки списка.
- **Цепочка миграций формата `.b3d` (`core/project_io.py`)**:
  - Последовательная миграция словаря проекта через цепочку шагов `v0.0.1 → v0.0.2 → v0.0.3 → v0.0.4 → v0.0.5 → v0.0.6` (`MIGRATION_STEPS`, `migrate_project_dict`) с автоматическим выводом `thickness_axis`, `role`, `edges`, `rx/ry/rz` и генерацией `uid`.
- **Контроль удалённых кромок при загрузке (`models/panel.py`, `core/project_io.py`, `ui/panels/properties_panel.py`)**:
  - При открытии `.b3d` проверяются ссылки на кромки всех 4 торцов (`top`, `bottom`, `left`, `right`) в каталоге; отсутствующие кромки сохраняются в `panel.missing_edges` (не теряются при пересохранении), выводятся в предупреждении при загрузке (`collect_missing_edges`) и помечаются в списке свойств детали как `⚠ Не найдена в каталоге (...)`.

### Fixed & Improved — Полная поддержка поворота деталей через OBB (п. 1.5 плана)
- **Модель панели (`models/panel.py`)**:
  - Добавлен метод `Panel.obb() -> (center, axes, half_extents)` (мировой центр, 3 ортонормированные оси в мировых координатах, полуразмеры).
  - Добавлены `Panel.world_to_local`, `Panel.rotate_vector`, `Panel.unrotate_vector`, `Panel.world_center`.
- **Стыки и присадка (`core/joint.py`)**:
  - `find_joint` поддерживает повёрнутые панели (`rx`, `ry`, `rz`) через OBB (проекции на нормали граней и касательную плоскость стыка).
  - `world_to_local_hole` и `make_joint_holes` переводят мировые координаты и направление сверления в локальную систему координат детали (кэш отверстий и пазы проверяются в локальных осях каждой панели).
- **3D-вьюпорт (`ui/viewport.py`)**:
  - Точки привязки (`_collect_panel_snap_points`) и пересечение луча с деталью (`_intersect_ray_panel`) работают в OBB через `local_to_world` / `world_to_local`.
  - Контуры отверстий (`_draw_panel_hole_wire`, `_draw_cylinder_wire`, `_draw_hole_marker`, `_draw_joint_and_preview`) ориентируются по повернутым осям детали и вектору сверления.
  - Фантом перетаскивания (`_draw_ghost_panel`) рисует повернутый каркас детали, пазов и отверстий.
  - Рамка выделения (`_select_panels_in_rect`) проверяет `p.world_corners()`.
  - Ручки масштабирования (`_panel_corners`, `_apply_corner_resize`) отображаются в реальных мировых углах детали и растягивают панель вдоль её локальных осей относительно фиксированного противоположного мирового угла.
  - Прилипание гранью к грани (`_face_to_face_snap`) учитывает `world_aabb()` и коллинеарные нормали OBB-граней.

### Improved — Производительность (п. 2.5 плана)
- **Меш (`CADKernel.get_render_mesh`, `Viewport3D._ensure_panel_gl_arrays`)**: полная векторизация разворачивания треугольников и расчёта нормалей на `numpy` без питоновских циклов `for tri in tris:`.
- **Батчинг линий (`Viewport3D`)**: контуры панелей, пазов и отверстий собираются по цветам (`_begin_line_batch` / `_flush_line_batch`) и рисуются одним вызовом `glBufferData` + `glDrawArrays(GL_LINES, ...)` на цвет в обычном режиме и в X-Ray.
- **Коллизии (`CADKernel` и `MainWindow`)**:
  - Broad-phase отсечение переведено на `world_aabb()` (корректно учитывает повернутые панели `rx`/`ry`/`rz`).
  - Результаты `CADKernel.check_collision` кэшируются по паре `(uid, geometry_generation, world_aabb)`.
  - Расчёт пересечений вынесен из UI-потока в фоновый `QRunnable` (`_CollisionWorker` в `QThreadPool`).
  - Если у деталей `geometry_pending == True`, выводится явный статус `«⏳ Геометрия ещё строится…»`.
- **Принадлежность панели сцене (`Viewport3D._panel_belongs_here`)**: $O(1)$ проверка через множество `_scene_gpu_ids` вместо обхода всех блоков и панелей на каждый сигнал `panel_geometry_updated`.

### Fixed — Восстановление удалённых панелей при Undo rebuild корпуса (п. 1.8)
- `EditPropertyCommand` сохраняет снимки структурных панелей корпуса перед `rebuild()` и при `undo()` передаёт их в `ParametricCabinet.rebuild(restore_by_role=...)` — возвращаются `uid`, имя, кромка, материал, цвет, поворот и присадка удалённых полок/фасадов/задней стенки.

### Fixed — Права доступа файла при сохранении проекта (п. 1.9)
- `save_project` в `core/project_io.py` сохраняет права существующего файла (`shutil.copymode`) или выставляет `0o666 & ~umask` для нового файла вместо `0600` от `NamedTemporaryFile`.

### Fixed — Консистентность версий и мелкие правки (п. 1.10)
- Единый источник версий `core/version.py` (`APP_VERSION`, `FORMAT_VERSION`, `MIN_SUPPORTED_VERSION`).
- Реальный прогрев B-Rep меша на сплэше вместо холостого шага.
- Убран магический сдвиг `self.x % 600` в `Panel.add_back_groove`.
- Дефолтная вкладка названа `«Новый проект»`; удаление по `Backspace` ограничено macOS (`sys.platform == "darwin"`).

### Added — Splash / экран загрузки
- Adobe-style splash при старте (`ui/splash.py` + макет `ui/icons/splash.svg`).
- Прогресс-бар (белый трек, оранжевая заливка), статус загрузки и актуальная версия `v0.0.18`.
- Этапы: OpenGL → CAD-ядро → каталог → CNC toolpaths → главное окно.
- Бесрамочное окно по центру экрана; после готовности splash закрывается и активируется MainWindow.

### Fixed — Undo / rebuild модулей (пункт 1 разбора v0.0.13)

- `EditPropertyCommand` больше **не вызывает** `rebuild()` / `rebuild_geometry()` для метаданных (`name`, `pos_num`, `code`).
- Переименование модуля или панели не уничтожает присадку, кромку, материалы и ручные сдвиги.
- Смена позиции корпуса (`x`/`y`/`z`) **сдвигает существующие панели**, а не пересоздаёт их через `panels.clear()`.
- Полный `ParametricCabinet.rebuild()` вызывается только при изменении структурных параметров: габариты, толщина, число полок, фасад, `has_groove`.
- Для обычной `Panel` геометрия пересобирается только при изменении размеров / координат / поворота / материала.

### Fixed — умный diff-rebuild корпуса

- У `Panel` появилось поле `role` (`left` / `right` / `bottom` / `top` / `shelf_N` / `facade` / …).
- `ParametricCabinet.rebuild()` больше не делает `panels.clear()`: сопоставляет панели по `role`, обновляет геометрию и структурные пазы, **сохраняет** holes, edges, material, color, rx/ry/rz, selected и пользовательское имя.
- Лишние роли (например, полки при уменьшении `shelves_count`) удаляются; ручные панели без role остаются в блоке.
- Для старых проектов без `role` — эвристика по имени детали.
- `role` сохраняется/загружается в `.b3d`.
- При смене габаритов корпуса отверстия **пересчитываются с привязкой к ближайшему ребру** (стыковая присадка на дне/полке едет вместе с боковинами, а не залипает на старых координатах).


### Fixed — крепёж / стыки (пункт 2 разбора v0.0.13)
- `_overlap_1d`: стык только при **строго положительной** длине перекрытия (ребро/угол больше не стык).
- `make_joint_holes`: парный расчёт; сдвиг от паза применяется к **обеим** панелям в мировых координатах (соосность сохраняется).
- Защита от паза работает по всем осям, с повторной проверкой.
- `CADKernel`: overshoot цилиндра отверстия **с обоих концов** (устраняет копланарность на выходе сквозной пласти).


### Fixed — поворот (пункт 3 приоритетов / баг 6 разбора)
- Поворот B-Rep вокруг **геометрического центра** панели (не min-corner).
- `Panel.local_to_world` / `world_corners` / `world_aabb` / `has_rotation`.
- Пикинг луча использует world-AABB (оболочка OBB).
- Контур и пазы рисуются по повёрнутым углам (`_draw_oriented_box_wireframe`).
- AABB-превью (`make_aabb_mesh`) учитывает rx/ry/rz.
- `check_collision` prefilter — по world-AABB.
- `find_joint` для повёрнутых панелей пока возвращает `None` (OBB-стык — отдельно).


### Fixed — надёжность файлов (пункт 4 приоритетов)
- Флаг `is_modified` + `*` в заголовке; вопрос при «Новый» / «Открыть» / закрытии окна.
- Атомарное сохранение: temp + `os.replace` (нет битого `.b3d` при сбое).
- Проверка версии файла при открытии (предупреждение о будущей/слишком старой).
- Предупреждение о материалах, отсутствующих в каталоге.
- «Открыть» больше не кладёт сцену в undo (Ctrl+Z не подменяет файл под новым путём).


### Fixed — GPU-ресурсы viewport (пункт 5 приоритетов)
- Удаление VAO/VBO только при текущем GL-контексте: очередь `_gpu_delete_queue` + flush в `paintGL`.
- Стабильный `panel._gpu_id` вместо `id(panel)` (нет коллизий после GC).
- `_reconcile_panel_gpu`: сироты после Undo добавления / ReplaceBlocks.
- `_free_all_panel_gpu` при открытии проекта, очистке сцены, закрытии вкладки.
- `GeometryService.panel_geometry_updated` обрабатывается только для панелей **своей** сцены.


### Fixed — дублирование Ctrl+D (пункт 6 / баг 5 разбора)
- Копия получает **rx/ry/rz**, **edges**, thickness_axis, material, holes, grooves.
- Имена: «Стол (Копия)», «Стол (Копия 2)» — без «(Копия) (Копия)…».
- Уникальный `pos_num` внутри блока.
- `Panel.clone()` — единый метод полной копии (role сбрасывается).


### Fixed — валидация ввода (пункт 7 / баг 10 разбора)
- Панель свойств: отклоняются `nan`/`inf`, нулевые и отрицательные габариты, пустые числа.
- Диапазоны: размеры 1…10000 мм, координаты ±50000, углы ±360°, полки 0…50.
- Невалидный ввод откатывает ячейку к прежнему значению (модель не меняется).
- Верхние поля X/Y/Z — та же проверка.
- `EditPropertyCommand` — финальный барьер sanitize перед `setattr`.


### Fixed — клавиша Delete (пункт 8 / баг 11 разбора)
- QAction «Удалить» с `WindowShortcut` — работает, даже если фокус не во viewport.
- Delete/Backspace не сносят деталь, пока фокус в поле ввода (свойства, координаты, таблица).
- После удаления фокус возвращается во viewport.


### Fixed — thickness_axis в .b3d (баг 8 разбора)
- `thickness_axis` пишется и читается в проекте (формат **0.0.5**).
- Старые файлы без поля: ось по-прежнему выводится из минимального габарита.


### Fixed — 1.1 missing material + 1.2 dirty/clean (план v0.0.18)
- При загрузке неизвестный `material_id` сохраняется в `panel.missing_material_id`; предупреждение и запись в .b3d работают.
- `UndoStack.mark_clean()` / `is_clean()`: «Новый» / «Открыть» / «Сохранить» не оставляют `*` из-за `clear()`; Undo до clean снимает dirty.


### Fixed — 1.3 валидация корпуса (план v0.0.18)
- `core/validation.py`: минимумы ширины (2t+50), высоты (3t+50), глубины (140), толщина 1…100, полки vs высота.
- Панель свойств отклоняет недопустимые габариты корпуса, откатывает ячейку, пишет причину в statusBar.
- Толщина плиты у обычной панели по-прежнему только из материала (не редактируется).


### Fixed — 1.6 overshoot только на гранях (план v0.0.18)
- Цилиндр отверстия удлиняется на 0.5 мм лишь у конца, лежащего на грани панели.
- Сквозные: вылет с обоих концов (анти-копланарность OCC).
- Глухие: вылет только у входа — глубина сверления соответствует заданной.


### Fixed — 1.4 порядок углов Extrinsic.XYZ (план v0.0.18)
- B-Rep: `Rotation(rx,ry,rz, ordering=Extrinsic.XYZ)` вместо `Rot()` (Intrinsic.XYZ).
- Согласовано с `Panel.rotation_matrix` (Rz@Ry@Rx): превью, контур, пикинг и solid совпадают при нескольких углах.


### Fixed — 1.8 сохранение данных удалённых панелей при Undo (план v0.0.18)
- `EditPropertyCommand` перед структурным `ParametricCabinet.rebuild()` сохраняет словари удаляемых панелей (`_panel_to_dict` по `role`), включая склейку шагов `merge_with`.
- `ParametricCabinet.rebuild(restore_by_role=...)` восстанавливает ранее удалённые панели (полки, фасад, царги) со всей их присадкой, кромкой, материалом, цветом, `uid` и пользовательским именем.
- Исправлена проверка авто-имени в `_update_panel_from_spec`: пользовательские имена вида «Полка средняя кастом» больше не затираются при пересборке.


### Fixed — 1.9 права файла после сохранения (план v0.0.18)
- `save_project` больше не оставляет права `0600` от `tempfile.mkstemp`: для нового файла выставляется `0o666 & ~umask`, а для существующего копируются прежние права через `shutil.copymode`.


### Fixed — 1.10 мелочи и консистентность (план v0.0.18)
- Создан единый модуль `core/version.py` (`APP_VERSION`, `FORMAT_VERSION`, `MIN_SUPPORTED_VERSION`), подключён в `main.py`, `ui/splash.py`, `ui/main_window.py` (окно «О программе») и `core/project_io.py`.
- Фиктивный этап splash-экрана `Loading CNC toolpaths…` заменён реальным прогревом ядра B-Rep (`CADKernel`).
- Из `Panel.add_back_groove` убран хак `self.x % 600`; сторона паза передаётся явно (`right`/`left`/`top`/`bottom`).
- Заглушки `UFA004KUH2026` в `main_window.py`, `properties_panel.py` и `viewport.py` заменены на «Новый проект».
- Удаление клавишей `Backspace` ограничено macOS (на Windows/Linux работает только `Delete`); удалена недостижимая ветка в `_focus_is_text_input`.
- Обновлена структура проекта и версия `.b3d` в `README.md`.


### Added — 2.1 логирование (план v0.0.18)
- `core/logging_setup.py`: RotatingFileHandler в AppData/logs, stderr для WARNING+.
- `sys.excepthook`: трассировка в лог + диалог с путём к файлу.
- `log.exception` в каталоге, GeometryService, project_io, GPU-delete, open/save.


### Added — 2.2 автотесты (план v0.0.18)
- `tests/` + `pytest.ini` + `requirements-dev.txt`.
- `conftest.py`: stub build123d / GeometryService до импорта models.
- Покрыто: saw_dimensions, find_joint/holes/array, Panel.clone, .b3d round-trip,
  EditPropertyCommand, cabinet rebuild (role), validation, undo clean-point.
- Запуск: `pytest` из корня проекта (19 tests).


### Added — 2.7 стабильные uid (план v0.0.18)
- `Panel.uid` / `Block.uid` (uuid4); формат .b3d **0.0.6**.
- Старые файлы без uid получают новый при загрузке.
- `Panel.clone()` всегда с новым uid (не делит id с оригиналом).


### Fixed — 2.4 сверление из каталога (план v0.0.18)
- `make_joint_holes(..., fastener_id=)` / `_hole_dims_for_fastener` берут
  `drill_face_*`, `drill_edge_*`, `drill_through` из `Fastener`.
- min/max_panel_thickness → warning в лог.
- Пресеты — только раскладка; диаметры/глубины больше не угадываются по `≈7.0`.
- Fallback legacy, если каталог недоступен.


### Changed — 2.3 каталог в AppData (план v0.0.18)
- Рабочая БД: `AppDataLocation/catalog/nestcraft_catalog.db` (не Program Files).
- Встроенный `data/catalog/nestcraft_catalog.db` — seed, копируется при первом запуске.
- Перед миграцией схемы — `.bak` (хранятся последние 5).


### Fixed — 2.6 API каталога (план v0.0.18)
- `insert_material` / `update_material` / `delete_material` с инвалидацией кэша.
- `insert_fastener` / `update_fastener` / `delete_fastener`.
- `_edge_cache` создаётся в `__init__` (без `hasattr`).
- UI `catalog_browser` больше не трогает `_materials` / `_mat_cache`.

## \[0.0.17\] - 2026-10-30

### Added — дерево групп в библиотеке материалов

- Слева в **Инструменты → Библиотека…** — панель групп (как структура модели).
- Разделы: **Листовые материалы**, **Кромочные материалы**, **Фурнитура** + подгруппы.
- Кнопки: **+ Группа**, **+ Подгруппа**, **Переименовать**, **Удалить**.
- Схема БД v2 (`catalog_groups`, `group_id`); миграция + автопривязка seed-материалов.
- Сетка / привязка 2D, viewport и main_window из 0.0.13 **не откатывались**.

## \[0.0.13\] - 2026-10-28

### Changed

- Сетка только в 2D-видах (спереди, сверху, сбоку). В изометрии её нет.
- Кнопка «Сетка» включает и выключает сетку. Шаг сетки: 1 / 10 / 16 / 32 / 50 / 100 мм.
- При включённой сетке перенос панели (G и стрелки) привязывается к узлам сетки в плоскости текущего вида. Стык «грань к грани» приоритетнее сетки.

## \[0.0.12\] - 2026-10-27

### Fixed

- **Устранение копланарных артефактов булевых операций в B-Rep ядре (**`core/cad_kernel.py`**)**:
  - Добавлен гарантированный вылет (overshoot = 0.5 мм) цилиндров отверстий за пределы наружных граней детали.
  - Предотвращено появление микроплёнок и сбоев OpenCASCADE при вычитании сквозных и торцевых отверстий, копланарных граням панели.
- **Технологическая защита от пробития паза задней стенки (ХДФ)**:
  - Метод `Panel.check_hole_groove_collision` выполняет прецизионную проверку пересечения цилиндров присадки с пазами детали.
  - В `core/joint.py` алгоритм расстановки крепежа автоматически сдвигает отверстия из опасной зоны паза в безопасную зону с гарантированным отступом.

### Added

- **Полноценная система кромкооблицовки (Edge Banding) и расчёт пильных размеров**:
  - В класс `Panel` добавлена структура `edges` для всех 4 торцов (`top`, `bottom`, `left`, `right`).
  - Методы `Panel.set_edge(side, edge_id)`, `Panel.get_edge_thickness(side)` с интеграцией с SQLite каталогом кромок.
  - Метод `Panel.get_saw_dimensions()`: автоматический расчёт технологических размеров под раскрой ($L\_{\\text{saw}} = L - T\_{\\text{left}} - T\_{\\text{right}}$) по ГОСТ и стандартам Базис-Мебельщик.
  - В панель свойств `PropertiesDock` добавлены 4 интерактивных выпадающих списка с кромками из каталога и отображение расчётного пильного размера детали.
  - Добавлен специализированный диалог `EdgeBandEditDialog` (`ui/edge_dialog.py`) для создания и редактирования кромочных лент с выбором цвета/декора, толщины, ширины и цены.
  - В библиотеку каталога (`ui/catalog_browser.py`) добавлены фильтры по толщине кромок, CRUD операции (+ Новая, ✎ Изменить, ✕ Удалить) с фиксацией в SQLite и кнопки быстрого нанесения кромки на все 4 стороны или выбранный торец детали.
  - В `core/undo.py` команды `EditPropertyCommand` поддерживают независимую отмену/повтор нанесения кромки на отдельный торец (`edge_<side>`) или на все стороны сразу (`edges_all`).
- **Поддержка пространственной ориентации детали (Rotation Rx, Ry, Rz)**:
  - В класс `Panel`, `CADKernel` и фоновый сервис `GeometryService` добавлена поддержка углов поворота `(rx, ry, rz)`.
  - Возможность редактирования углов в панели свойств и сохранение ориентации в формат проекта.
- **Обновление формата проекта** `.b3d` **v0.0.4**:
  - Сохранение и загрузка углов поворота `rx, ry, rz` и структуры кромкооблицовки `edges` с полной обратной совместимостью для старых версий файлов.

## \[0.0.11\] - 2026-10-27

### Added

- **Каталог материалов и крепежа (SQLite)**:
  - Полноценная БД `data/catalog/nestcraft_catalog.db` с версионированной схемой и миграциями.
  - Модуль `core/catalog/`: models, db, material_repo, fastener_repo, catalog_service, seed.
  - Сущности: материалы (ЛДСП/МДФ/ХДФ), кромка, крепёж, типы крепежа, категории, поставщики.
  - Правила сверления крепежа (пласт / торец, диаметры, глубины) хранятся в БД.
  - Стартовый набор: 11 материалов, 6 кромок, 6 позиций крепежа (конфирмат, шкант, минификс, полкодержатель).
  - `CatalogService` — синглтон с кэшем, поиском и удобным API.
  - Задел на будущее: цены, поставщики, пользовательские материалы, миграции схемы.
- **Привязка панелей к каталогу**:
  - `Panel.material_id` — каноническая ссылка на запись в БД; `material` — display name.
  - Авторезолв цвета и имени из каталога при создании панели.
  - `Panel.apply_material(id)` для смены материала с обновлением цвета.
  - Формат `.b3d` v0.0.3: сохраняется `material_id` + `material`.
  - Обратная совместимость: старые проекты без `material_id` подбирают материал по имени.
  - Правка «Материал» в свойствах ищет в каталоге и обновляет id/цвет (с Undo).
- **Выпадающий список материалов в панели свойств**:
  - Для выделенной панели поле «Материал» — `QComboBox` из каталога.
  - Подписи вида `ЛДСП · Дуб Сонома 16 мм`, сортировка по типу и толщине.
  - Смена материала обновляет `material_id`, display name и цвет (с полной поддержкой Undo).
- **Присадка из каталога крепежа**:
  - `HoleDialog` загружает шаблоны из `CatalogService` (диаметры/глубины пласть и торец).
  - Показ правил сверления: пласть / торец / рекомендуемый шаг.
  - Пресеты стыка (`Ctrl+H` / Tab) берут Ø и глубину из каталога через `get_fastener_preset()`.
  - Связь пресетов с `fastener_id` (fst_conf_7x50, fst_dowel_8x30, …).
- **Библиотека материалов и крепежа** (`ui/catalog_browser.py`):
  - Окно с вкладками: Материалы / Кромка / Крепёж.
  - Поиск, фильтры по типу и толщине, цветовые превью в таблице.
  - Карточка свойств выбранной позиции (сверление, цены, артикулы).
  - Меню: Инструменты → Библиотека материалов и крепежа… (`Ctrl+Shift+M`).
  - Кнопка **«Назначить на выделенную панель»** и двойной клик по материалу — применяют материал к панели в сцене (с Undo и обновлением цвета).
  - Кнопка **«+ Новый материал»** и форма (`ui/material_dialog.py`): название, тип, толщина, цвет (пипетка), цена, сверление; сохранение в локальный каталог (`is_builtin=False`).
  - Кнопки **«Изменить»** и **«Удалить»** для выбранного материала (с подтверждением; встроенные тоже можно удалить из локальной БД).

## \[0.0.10\] - 2026-10-27

### Added

- Иконки для кнопок построения панелей на левой панели инструментов:
  - Вертикальная панель (`ui/icons/vertical_panel.svg`)
  - Горизонтальная панель (`ui/icons/horizontal_panel.svg`)
  - Фронтальная панель (`ui/icons/frontal_panel.svg`)
- Кнопки отображаются как иконки 32×32 с подсказками при наведении.

## \[0.0.9\] - 2026-10-26

### Added

- **Универсальное глобальное примагничивание по** `[Ctrl]` **(Global Always-On Magnetic Snapping)**:
  - **Работает всегда в 3D пространстве**: при зажатии `Ctrl` в любом режиме (включая стандартный режим моделирования без рулетки) курсор мгновенно примагничивается к характерным геометрическим точкам сцены.
  - **Без предварительного выделения детали**: кандидаты привязки автоматически ищутся по абсолютно всем деталям и блокам сцены.
  - **Силовой эластичный луч притяжения (Rubber-Band Tether Line)**: при наведении курсора рядом с характерной точкой отображается динамическая нить магнитного притяжения, наглядно соединяющая физический курсор с примагниченной 3D-точкой на экране.
  - **Усиленный захват по клавише** `Ctrl`:
    - Увеличение радиуса захвата более чем в 2 раза (до 54px).
    - Приоритетное притягивание к точным углам (вершинам) и серединам рёбер.
    - Динамический HUD-бейдж `🧲 {dist}px` прямо на середине луча притяжения.
    - Ореол силового поля притяжения (внешнее кольцо захвата 16px с заливкой и внутреннее кольцо фиксации).
    - Верхний HUD-баннер: `🧲 [Ctrl] МАГНИТНЫЙ ЗАХВАТ: {точка} | ЛКМ — выделить деталь`.
  - **Быстрое выделение детали по магнитному клику**: клик ЛКМ с зажатым `Ctrl` по примагниченной точке моментально делает соответствующую деталь активной и обновляет координаты в статус-панели и инспекторе.
  - **Лаконичная визуальная индикация привязки (чистый экран без назойливых плашек)**:
    - **Оранжевый ромбик без заливки**: при наведении и нажатии `Ctrl` точка привязки отмечается аккуратным контурным оранжевым ромбиком (hollow orange diamond, без глухой заливки), не перекрывающим детали мебели и рёбра.
    - **Удалены загромождающие экран текстовые карточки**: убраны назойливые всплывающие плашки вида `левая боковина: левый нижний угол`, которые перекрывали обзор и мешали работе.
    - **Тонкая эластичная нить магнита**: мягкий оранжевый пунктирный луч от курсора к примагниченной точке наглядно показывает вектор зацепа.
  - **Мгновенная реакция клавиатуры**: отслеживание нажатия и отпускания `Ctrl` через `keyPressEvent` / `keyReleaseEvent` с моментальной перерисовкой экрана без необходимости шевелить мышь.
- **Перемещение детали кликом мыши по базовой точке (G → Клик точки зацепа → Следование за курсором → Клик фиксации)**:
  - **Чёткий и удобный порядок перемещения**:
    1. **Выделили деталь и нажали** `G` (или кнопку «🎯 Переместить (G)» на панели): включается режим выбора точки зацепа. На детали подсвечиваются углы, середины рёбер, торцы и центр.
    2. **Однократный клик ЛКМ по точке, за которую будете тащить панель**: один клик ЛКМ фиксирует точку зацепа $P\_{\\text{base}}$.
    3. **Панель сразу начинает следовать за курсором (без зажатия ЛКМ!)**: пользователь свободно водит мышью без нажатия кнопок (активен `setMouseTracking(True)`). Деталь следует за курсором именно выбранным местом в виде 3D фантома, соединяясь вектором смещения и показывая бейдж $\\Delta X, \\Delta Y, \\Delta Z$ и $L$.
    4. **Магнитный захват по \[Ctrl\]**: при удержании `Ctrl` радиус притяжения к углам, рёбрам и отверстиям других деталей увеличивается до 54px со световым лучом `🧲 {dist}px`.
    5. **Второй однократный клик ЛКМ**: надёжно фиксирует деталь в целевом месте тем местом, которое выбрали ($P\_{\\text{dest}} = P\_{\\text{target}}$).
    6. **Отмена**: клавиша `Esc` или клик правой кнопкой мыши (`ПКМ`) мгновенно возвращает деталь на исходные координаты.
  - Полная поддержка истории изменений `Undo / Redo (Ctrl+Z / Ctrl+Y)` через `MovePanelCommand`.
- **Инструмент «Рулетка / Размерные линии и углы» (Tape Measure & Angle Dimension)**:
  - Горячая клавиша `M` (или кнопка на верхней и левой панелях инструментов).
  - **Вычисление углов по 3 точкам (2 отрезкам)**: при клике 3 точек рулетка вычисляет угол в градусах $\\theta \\in \[0^\\circ, 180^\\circ\]$ между лучами $P_1-P_2$ и $P_3-P_2$ в вершине $P_2$.
  - **Отрисовка 3D дуги угла**: адаптивная дуга в плоскости двух отрезков, а для прямых углов 90° ($|\\theta - 90^\\circ| &lt; 0.35^\\circ$) — классический архитектурный квадратный маркер прямого угла.
  - **Информационный бейдж угла**: золотисто-янтарный бейдж `∠ = θ°` (с пометкой `[Прямой]` при 90°), длинами обоих плеч $L_1$ и $L_2$, позиционируемый по направлению биссектрисы угла.
  - Умная привязка (Smart Snapping, до 24px) к характерным точкам деталей: 8 углов AABB, 12 середин ребер, геометрический центр панели, центры отверстий существующей присадки, а также поверхности деталей и плоскость пола (Y=0).
  - 3D размерные линии с засечками (45° архитектурные штрихи) и вспомогательными ортогональными проекционными направляющими по осям X/Y/Z.
  - Высокочеткие векторные 2D HUD-бейджи поверх 3D сцены: отображение реальной длины (`L = ... мм`) и проекций (`ΔX, ΔY, ΔZ`).
  - Фиксация произвольного числа линейных и угловых размеров на сцене и кнопка «Очистить размерные линии».
  - Подсказка курсора при наведении (ромбовидный маркер и бейдж привязки: «Угол детали», «Середина ребра», «Отверстие» и т.д.).

### Fixed

- **Утечка видеопамяти (VRAM)**: реализовано корректное удаление старых VAO/VBO/EBO буферов через `glDeleteVertexArrays` и `glDeleteBuffers` при перестройке геометрии и удалении деталей.
- **Дублирование панели (Ctrl+D)**: исправлена потеря присадки (holes) и кода детали при создании копии.
- **Присадка пласть / торец**: функция `make_joint_holes` теперь математически различает сверление в пласть (сквозное Ø7 под конфирмат / глухое 12 мм под шкант) и в торец (глухое Ø5×38 мм под резьбу конфирмата / 24 мм под шкант) в соответствии со стандартами мебельного крепежа.
- **Паз под заднюю стенку (ХДФ)**: метод `add_back_groove` больше не зависит от абсолютной мировой координаты `x <= 1.0`, корректно позиционируя паз на внутренней стороне боковины и дна.
- **Освещение и нормали B-Rep**: в `CADKernel.get_render_mesh` устранены грязные темные градиенты на прямых углах ЛДСП за счет раздельных нормалей граней.
- **Синхронизация дерева модели**: при нажатии Delete во вьюпорте отправляется сигнал `scene_structure_changed`, дерево модели сразу удаляет узел детали.
- **Отмена правок в свойствах (Undo/Redo)**: изменение параметров в `PropertiesDock` теперь оборачивается в `EditPropertyCommand` и поддерживает откат через Ctrl+Z.
- **Склейка шагов сдвига (Command merging)**: последовательные перемещения детали стрелками клавиатуры объединяются в один шаг UndoStack, предотвращая переполнение стека истории.
- **Лишние фоновые перестройки при открытии .b3d**: `_block_from_dict` больше не пересоздает дефолтные панели корпусов перед загрузкой реальных панелей из файла.

## \[0.0.8\] - 2026-10-26

### Added

- Асинхронный B-Rep rebuild: `GeometryService` + `QThreadPool` / `QRunnable`
- Сразу low-poly AABB-превью (`CADKernel.make_aabb_mesh`), точная сетка в фоне
- `generation_id` отбрасывает устаревшие результаты при быстрых правках
- Сигнал `panel_geometry_updated` → обновление VBO во viewport; pending-панели чуть бледнее

## \[0.0.7\] - 2026-10-25

### Changed

- Переход viewport на **OpenGL 3.3 Core Profile**: убраны `glMatrixMode` / `gluPerspective` / `glLight*` / `glBegin` / display lists / client-state
- Шейдеры GLSL 330: Phong для заливки панелей, простой color для линий
- Панели: VBO + VAO + EBO; сетка: статический VBO; контуры/крепеж: dynamic line VBO
- Матрицы и unproject/project в `core/glmath.py` (numpy); `QSurfaceFormat` Core 3.3 в `main.py`

## \[0.0.6\] - 2026-10-25

### Changed

- Отрисовка заливки панелей: вместо immediate mode (`glBegin`/`glVertex` на каждый треугольник) — client-side vertex arrays + `glDrawElements` (один draw call на панель)
- Сетка пола: OpenGL display list (компиляция один раз в `initializeGL`)
- Кэш `_gl_arrays` (float32 pos/nrm, uint32 indices) на `Panel`, сброс при `rebuild_geometry`

## \[0.0.5\] - 2026-10-25

### Changed

- Крепёж и отверстия присадки рисуются каркасными цилиндрами по диаметру отверстия (как шкант), а не крестом/линиями
- Превью крепежа на стыке — полный цилиндр, уходящий в обе панели

## \[0.0.4\] - 2026-10-25

### Added

- Крепёж по стыку двух панелей: Shift+ЛКМ выбрать вторую → Ctrl+H → превью вдоль стыка → ЛКМ поставить
- Превью ограничено пределами стыка; Esc — выход из режима
- Оранжевые маркеры существующих отверстий присадки

## \[0.0.3\] - 2026-10-25

### Added

- Сохранение / открытие проекта в формате `.b3d` (JSON): панели, пазы, присадка, корпуса
- Диалог присадки (Ctrl+H): шаблоны евровинт, шкант, минификс; вычитание отверстия в B-Rep
- Маркеры осей отверстий в 3D

## \[0.0.2\] - 2026-10-25

### Added

- Освещение OpenGL (LIGHT0) и вершинные нормали из B-Rep mesh
- Стек Undo/Redo (Ctrl+Z / Ctrl+Y): сдвиг, удаление, добавление, дублирование, очистка, модули
- Док «История» показывает стек отмены

### Fixed

- (ранее) зелёная рамка выделения справа налево

## \[0.0.1\] - 2026-10-25

### Added

- Прототип CAD для корпусной мебели (PyQt6 + OpenGL + build123d/OpenCASCADE)
- Параметрический корпус (`ParametricCabinet`): боковины, дно, крышка/царги, полки, фасад
- Пазы под ХДФ, проверка пересечений B-Rep
- 3D-вьюпорт, структура модели, свойства, шаблоны кухонных модулей

### Fixed

- Рамковое выделение: направление жеста (слева направо / справа налево)
- Сигналы 3D-вьюпорта при смене и создании вкладок
- Дубликат `mouseMoveEvent` в `viewport.py`
- Опечатка `panel_queries_emit` при удалении
- Мусор Google Docs в `ui/__init__.py` и `ui/panels/__init__.py`
- Пазы от реальной толщины панели (не хардкод 16 мм)
- Коллизии используют кэш `panel.solid`
- Дублирование панели в тот же блок, где оригинал
- Синхронизация выделения дерево ↔ 3D (`highlight_object`)
- Откат неверного значения в панели свойств