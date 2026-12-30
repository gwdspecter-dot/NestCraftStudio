# Формат файлов проекта `.ncs` / `.b3d` и надёжность I/O

Актуальные константы версий задаются в едином файле `infra/version.py`:
- **`FORMAT_VERSION`**: `0.0.18`
- **`MIN_SUPPORTED_VERSION`**: `0.0.1`

---

## 1. Структура и модули

Логика сериализации, миграций и автосохранения сосредоточена в слое `infra/`:
- `infra/project_serializer.py` — `scene_to_dict`, `scene_from_dict`, `read_project_snapshot`, `materialize_project_snapshot`, `load_project`, `save_project`.
- `infra/project_migrations.py` — `version_cmp` и пошаговая цепочка миграций `0.0.1 → ... → 0.0.18`.
- `infra/project_io.py` — фасад I/O, список недавних файлов и автосохранение с PID-изоляцией.

Файлы `.ncs` (основной формат) и `.b3d` (устаревшее расширение, поддерживается на чтение и миграцию) представляют собой JSON в кодировке UTF-8.

---

## 2. Ключевые поля схемы `0.0.18`

- **Корень проекта:** `format` (`"NestCraft"`), `version`, `name`, `order_number`, `workspace_mode` (`"product"` | `"room"`), `bounding_frame`, `room_workspace`, `guides` (`GuideLine`), `guide_plane_visibility`, `blocks`.
- **Блок / корпус (`blocks[]`):** `type` (`"block"` | `"cabinet"`), `uid`, `name`, `pos_num`, `code`, `is_assembly`, `is_root`, `parent_uid`, `drawing_view_angles` (`None` или `[rot_x, rot_y]`), `params` (для `ParametricCabinet`), `joints` (`JointRecord`), `assoc_refs` (`AssocRef`), `panels`.
- **Панель (`panels[]`):** `uid`, `name`, `pos_num`, `code`, `role`, `x/y/z`, `rx/ry/rz`, `width/height/depth`, `thickness_axis`, `visible`, `material_id`, `missing_material_id`, `material`, `color`, `texture_direction` (`"auto"` | `"along"` | `"across"`), `edges`, `missing_edges`, `grooves`, `modifiers` (`PanelModifier`), `holes` (6 геометрических полей + опциональный 7-й тег `joint_uid` или `a:<uid>`), `joint_hole_map`, `assoc_hole_map`, `drivers`.

Отсутствующие в локальном каталоге материалы и кромки **не подменяются молча при сохранении**: исходные идентификаторы удерживаются в `missing_material_id` и `missing_edges`, а пользователю выводятся предупреждения в панели «Проблемы».

---

## 3. Атомарная запись и защита файлов более новой версии

1. **Атомарная запись (`_atomic_write_text`):**
   - данные сначала записываются во временный файл `.tmp` в той же директории с `flush()` + `os.fsync()`;
   - сохраняются права существующего файла (для нового файла выставляется `0o666 & ~umask`, а не `0o600` от `mkstemp`);
   - целевой файл заменяется атомарным `os.replace`.
2. **Открытие файла с `version > FORMAT_VERSION`:**
   - файл открывается без падения с предупреждением в панели «Проблемы»;
   - в главном окне запоминается `self._loaded_from_newer_version`.
3. **Сохранение поверх файла более новой версии:**
   - в UI (`save_project_action`) перед перезаписью выводится предупреждение с выбором: **«Сохранить с резервной копией»**, **«Сохранить как…»** или **«Отмена»**;
   - на уровне `infra/project_serializer.py::save_project` (`_backup_if_newer_version`) перед записью автоматически создаётся копия `<имя>.v<версия>.bak` (при повторном сохранении добавляется `.1`, `.2`, … без затирания прошлого бэкапа);
   - если создать резервную копию не удалось (`OSError`), сохранение прерывается исключением, чтобы не потерять данные нового формата.

---

## 4. Автосохранение и изоляция процессов

- Снимки автосохранения записываются в фоне (`QThreadPool`) при наличии несохранённых изменений и периодически по таймеру (раз в 60 секунд).
- Имя файла восстановления привязано к PID и времени старта процесса (`GetProcessTimes` через WinAPI на Windows, `/proc` / системные проверки на Unix), чтобы параллельно открытые окна NestCraft Studio не затирали и не удаляли автосохранения друг друга.
- При старте после аварийного завершения `MainWindow` предлагает восстановить проект и удаляет устаревшие снимки.
