"""Жизненный цикл VAO/VBO, инициализация OpenGL 3.3 Core, освещение и батчер линий."""

from __future__ import annotations

import ctypes
import numpy as np
from OpenGL.GL import (
    GL_ALIASED_LINE_WIDTH_RANGE,
    GL_ARRAY_BUFFER,
    GL_DEPTH_STENCIL_ATTACHMENT,
    GL_DEPTH_TEST,
    GL_DRAW_FRAMEBUFFER,
    GL_DRAW_FRAMEBUFFER_BINDING,
    GL_DYNAMIC_DRAW,
    GL_ELEMENT_ARRAY_BUFFER,
    GL_FALSE,
    GL_FLOAT,
    GL_FRAMEBUFFER_ATTACHMENT_OBJECT_TYPE,
    GL_FRAMEBUFFER_ATTACHMENT_STENCIL_SIZE,
    GL_LESS,
    GL_LINES,
    GL_MULTISAMPLE,
    GL_NONE,
    GL_POLYGON_OFFSET_FILL,
    GL_PROGRAM_POINT_SIZE,
    GL_RENDERER,
    GL_STATIC_DRAW,
    GL_STENCIL,
    GL_STENCIL_ATTACHMENT,
    GL_TEXTURE0,
    GL_TEXTURE_2D,
    GL_TRIANGLES,
    GL_TRUE,
    GL_UNSIGNED_INT,
    GL_VENDOR,
    GL_VERSION,
    glActiveTexture,
    glBindBuffer,
    glBindTexture,
    glBindVertexArray,
    glBufferData,
    glClearColor,
    glDeleteBuffers,
    glDeleteVertexArrays,
    glDepthFunc,
    glDisable,
    glDrawArrays,
    glDrawElements,
    glEnable,
    glEnableVertexAttribArray,
    glGenBuffers,
    glGenVertexArrays,
    glGetFloatv,
    glGetFramebufferAttachmentParameteriv,
    glGetIntegerv,
    glGetString,
    glGetUniformLocation,
    glLineWidth,
    glPolygonOffset,
    glUniform1f,
    glUniform1i,
    glUniform2f,
    glUniform3f,
    glUniformMatrix4fv,
    glUseProgram,
    glVertexAttribPointer,
    glViewport,
)
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QMessageBox
from cad.cad_kernel import CADKernel
from infra.logging_setup import get_logger
from models.panel import Panel
from ui import gl_render_params
from ui.gl_diagnostics import (
    decode_gl_string,
    format_opengl_init_error,
    is_opengl_version_supported,
)
from ui.viewport_core.gl_line_cache import (
    StaticLineBatchCache,
    build_panel_edges_cache_key,
    normalize_line_color,
)
from ui.viewport_core.gl_textures import (
    GLTextureCache,
    compute_panel_texture_basis,
    resolve_panel_material_texture,
)
from ui.viewport_core.shaders import (
    _GL_ARRAYS_SEQ,
    _GPU_ID_SEQ,
    _LINE_FS,
    _LINE_VS,
    _SECTION_CAP_FS,
    _SECTION_CAP_VS,
    _SECTION_MASK_FS,
    _SECTION_MASK_VS,
    _SOLID_FS,
    _SOLID_VS,
    _link_program,
    release_viewport_shared_gl_resources,
)

_log = get_logger("viewport")


class ViewportGpuMixin:
    """Жизненный цикл VAO/VBO, инициализация OpenGL 3.3 Core, освещение и батчер линий."""

    @staticmethod
    def _panel_gpu_key(panel) -> int:
        """Стабильный ключ GPU-кэша (не id(), который переиспользуется GC)."""
        global _GPU_ID_SEQ
        gid = getattr(panel, "_gpu_id", None)
        if gid is None:
            gid = _GPU_ID_SEQ
            _GPU_ID_SEQ += 1
            try:
                panel._gpu_id = gid
            except Exception as exc:
                _log.debug("Не удалось сохранить _gpu_id на объекте панели: %s", exc)
        return int(gid)

    def _queue_gl_delete(self, entry: dict) -> None:
        """Кладёт VAO/VBO/EBO в очередь; реальное glDelete — в paintGL с контекстом."""
        if not entry:
            return
        self._gpu_delete_queue.append({
            "vao": entry.get("vao") or 0,
            "vbo": entry.get("vbo") or 0,
            "ebo": entry.get("ebo") or 0,
        })

    def _flush_gpu_deletes(self) -> None:
        """Удаляет накопленные GL-буферы. Вызывать только при текущем GL-контексте."""
        if not self._gpu_delete_queue:
            return
        queue = self._gpu_delete_queue
        self._gpu_delete_queue = []
        for entry in queue:
            try:
                vao = int(entry.get("vao") or 0)
                vbo = int(entry.get("vbo") or 0)
                ebo = int(entry.get("ebo") or 0)
                if vao:
                    glDeleteVertexArrays(1, [vao])
                if vbo:
                    glDeleteBuffers(1, [vbo])
                if ebo:
                    glDeleteBuffers(1, [ebo])
            except Exception:
                _log.exception("glDelete of panel GPU buffers failed")

    def _free_panel_gpu(self, p_or_id) -> None:
        """Снимает запись из кэша и ставит буферы в очередь на удаление."""
        if isinstance(p_or_id, int):
            key = p_or_id
        else:
            key = self._panel_gpu_key(p_or_id)
        entry = self._panel_gpu.pop(key, None)
        if entry is not None:
            self._queue_gl_delete(entry)

    def _free_all_panel_gpu(self, *, release_shared: bool = False) -> None:
        """Освобождает все панельные GPU-ресурсы (и шейдеры/VAO при release_shared=True)."""
        for key in list(self._panel_gpu.keys()):
            entry = self._panel_gpu.pop(key, None)
            if entry is not None:
                self._queue_gl_delete(entry)
        line_cache = getattr(self, "_static_line_cache", None)
        if line_cache is not None:
            for entry in line_cache.drain_gl_entries():
                self._queue_gl_delete(entry)
        self._gpu_reconcile_dirty = True
        # Попробуем удалить сразу, если контекст уже есть
        if self._gl_ready:
            made_current = False
            try:
                self.makeCurrent()
                made_current = True
                self._flush_gpu_deletes()
                tex_cache = getattr(self, "_gl_texture_cache", None)
                if tex_cache is not None:
                    tex_cache.clear_gl()
                if release_shared:
                    release_viewport_shared_gl_resources(self)
                    self._gl_ready = False
            except Exception as exc:
                _log.debug("Контекст GL недоступен при немедленном освобождении GPU-буферов: %s", exc)
            finally:
                if made_current:
                    self.doneCurrent()

    def _compute_scene_blocks_token(self) -> tuple:
        blocks = getattr(self, "blocks", None) or ()
        return tuple(
            (
                id(b),
                tuple(id(p) for p in (getattr(b, "panels", None) or ())),
            )
            for b in blocks
        )

    def _rebuild_scene_gpu_ids(self) -> set[int]:
        """Обновляет множество _gpu_id всех панелей сцены."""
        live: set[int] = set()
        for block in getattr(self, "blocks", None) or ():
            for p in getattr(block, "panels", None) or ():
                live.add(self._panel_gpu_key(p))
        self._scene_gpu_ids = live
        self._scene_gpu_ids_token = self._compute_scene_blocks_token()
        self._gpu_reconcile_dirty = True
        return live

    def _reconcile_panel_gpu(self, *, force: bool = False) -> None:
        """Удаляет GPU-записи панелей, которых больше нет в сцене (undo add и т.п.)."""
        if not force and not getattr(self, "_gpu_reconcile_dirty", True):
            return
        live = self._rebuild_scene_gpu_ids()
        for key in list(self._panel_gpu.keys()):
            if key not in live:
                entry = self._panel_gpu.pop(key, None)
                if entry is not None:
                    self._queue_gl_delete(entry)
        self._gpu_reconcile_dirty = False

    def _panel_belongs_here(self, panel) -> bool:
        if panel is None:
            return False
        key = self._panel_gpu_key(panel)
        if not hasattr(self, "_scene_gpu_ids"):
            self._rebuild_scene_gpu_ids()
        if key in self._scene_gpu_ids:
            # Быстрая O(1) проверка; если структура блоков менялась без сигнала — сверим токен
            if getattr(self, "_scene_gpu_ids_token", None) == self._compute_scene_blocks_token():
                return True
            return key in self._rebuild_scene_gpu_ids()
        if getattr(self, "_scene_gpu_ids_token", None) != self._compute_scene_blocks_token():
            self._rebuild_scene_gpu_ids()
            return key in self._scene_gpu_ids
        return False

    def _on_panel_geometry_updated(self, panel: Panel):
        """Точная сетка готова — пометить GPU-запись на бесшовное обновление VBO/EBO и перерисовать.

        GeometryService — синглтон: реагируем только на панели своей сцены.
        Не вызываем _free_panel_gpu(), чтобы сохранить действующий VAO/VBO/EBO
        до загрузки нового меша в _upload_panel_gpu() без моргания детали в AABB.
        """
        if panel is None or not self._panel_belongs_here(panel):
            return
        if hasattr(panel, "invalidate_spatial_caches"):
            panel.invalidate_spatial_caches()
        key = self._panel_gpu_key(panel)
        entry = self._panel_gpu.get(key)
        if entry is not None:
            entry["dirty"] = True
        if hasattr(panel, "_gl_arrays") and not getattr(panel, "geometry_pending", False):
            panel._gl_arrays = None
        self.update()

    # ------------------------------------------------------------------ OpenGL
    @staticmethod
    def _read_gl_string(pname: int) -> str:
        """Безопасно читает строку OpenGL (GL_VERSION / GL_RENDERER / GL_VENDOR)."""
        try:
            return decode_gl_string(glGetString(pname))
        except Exception as exc:
            # Граница OpenGL-драйвера: запрос метаданных не должен прерывать диагностику
            _log.debug("Не удалось прочитать строку OpenGL (pname=%s): %s", pname, exc)
            return ""

    def _notify_opengl_init_error(self, message: str) -> None:
        """Однократно показывает пользователю диалог об ошибке инициализации OpenGL 3.3."""
        if getattr(self, "_gl_error_notified", False):
            return
        self._gl_error_notified = True
        QTimer.singleShot(
            0,
            lambda msg=message: QMessageBox.critical(
                self,
                "NestCraft Studio — ошибка OpenGL 3.3",
                msg,
            ),
        )

    def initializeGL(self):
        self._gl_ready = False
        self._gl_init_error = None
        self._panel_gpu.clear()
        self._gpu_delete_queue.clear()
        if hasattr(self, "_uniform_cache"):
            self._uniform_cache.clear()
        else:
            self._uniform_cache = {}
        self._gpu_reconcile_dirty = True
        self._solid_pass_active = False
        line_cache = getattr(self, "_static_line_cache", None)
        if line_cache is not None:
            line_cache.reset_without_gl()
        else:
            self._static_line_cache = StaticLineBatchCache()

        gl_version = self._read_gl_string(GL_VERSION)
        gl_renderer = self._read_gl_string(GL_RENDERER)
        gl_vendor = self._read_gl_string(GL_VENDOR)
        _log.info(
            "Инициализация OpenGL: version=%s, renderer=%s, vendor=%s",
            gl_version or "?",
            gl_renderer or "?",
            gl_vendor or "?",
        )

        if is_opengl_version_supported(gl_version) is False:
            _log.error(
                "Неподдерживаемая версия OpenGL (требуется >= 3.3 Core): GL_VERSION=%s, GL_RENDERER=%s",
                gl_version or "?",
                gl_renderer or "?",
            )
            msg = format_opengl_init_error(
                gl_version=gl_version,
                gl_renderer=gl_renderer,
                gl_vendor=gl_vendor,
            )
            self._gl_init_error = msg
            self._notify_opengl_init_error(msg)
            return

        try:
            glClearColor(1.0, 1.0, 1.0, 1.0)
            glEnable(GL_DEPTH_TEST)
            glDepthFunc(GL_LESS)
            glEnable(GL_PROGRAM_POINT_SIZE)
            # MSAA если есть
            glEnable(GL_MULTISAMPLE)

            release_viewport_shared_gl_resources(self)
            self._prog_solid = _link_program(_SOLID_VS, _SOLID_FS)
            self._prog_line = _link_program(_LINE_VS, _LINE_FS)
            self._prog_section_mask = _link_program(_SECTION_MASK_VS, _SECTION_MASK_FS)
            self._prog_section_cap = _link_program(_SECTION_CAP_VS, _SECTION_CAP_FS)

            # В OpenGL 3.3 Core GL_STENCIL_BITS удалён (GL_INVALID_ENUM), а внутренний FBO
            # QOpenGLWidget привязывается в paintGL — проверяем через GL_FRAMEBUFFER_ATTACHMENT_STENCIL_SIZE
            self._stencil_checked_fbo = -1
            self._detect_stencil_buffer()
            old_tex_cache = getattr(self, "_gl_texture_cache", None)
            if old_tex_cache is not None:
                old_tex_cache.clear_gl()
            self._gl_texture_cache = GLTextureCache()

            # В Core Profile wide lines не обязательны — обычно [1, 1]
            try:
                rng = glGetFloatv(GL_ALIASED_LINE_WIDTH_RANGE)
                lo = float(rng[0]) if rng is not None else 1.0
                hi = float(rng[1]) if rng is not None else 1.0
                if hi < lo:
                    lo, hi = 1.0, 1.0
                self._line_width_range = (max(1.0, lo), max(1.0, hi))
            except Exception as exc:
                _log.debug("Не удалось запросить GL_ALIASED_LINE_WIDTH_RANGE: %s", exc)
                self._line_width_range = (1.0, 1.0)

            # Динамический буфер линий (оси, сетка, контуры, цилиндры, превью)
            self._line_vao = glGenVertexArrays(1)
            self._line_vbo = glGenBuffers(1)
            glBindVertexArray(self._line_vao)
            glBindBuffer(GL_ARRAY_BUFFER, self._line_vbo)
            glBufferData(GL_ARRAY_BUFFER, 4 * 3 * 4096, None, GL_DYNAMIC_DRAW)
            glEnableVertexAttribArray(0)
            glVertexAttribPointer(0, 3, GL_FLOAT, GL_FALSE, 0, None)
            glBindVertexArray(0)

            # Динамический квад заглушки сечения (6 вершин × vec3)
            self._cap_vao = glGenVertexArrays(1)
            self._cap_vbo = glGenBuffers(1)
            glBindVertexArray(self._cap_vao)
            glBindBuffer(GL_ARRAY_BUFFER, self._cap_vbo)
            glBufferData(GL_ARRAY_BUFFER, 4 * 3 * 6, None, GL_DYNAMIC_DRAW)
            glEnableVertexAttribArray(0)
            glVertexAttribPointer(0, 3, GL_FLOAT, GL_FALSE, 0, None)
            glBindVertexArray(0)

            # Динамический меш-буфер для геометрии помещения (позиция + нормаль)
            self._room_vao = glGenVertexArrays(1)
            self._room_vbo = glGenBuffers(1)
            self._room_ebo = glGenBuffers(1)
            glBindVertexArray(self._room_vao)
            glBindBuffer(GL_ARRAY_BUFFER, self._room_vbo)
            glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, self._room_ebo)
            glEnableVertexAttribArray(0)
            glVertexAttribPointer(0, 3, GL_FLOAT, GL_FALSE, 24, ctypes.c_void_p(0))
            glEnableVertexAttribArray(1)
            glVertexAttribPointer(1, 3, GL_FLOAT, GL_FALSE, 24, ctypes.c_void_p(12))
            glBindVertexArray(0)
        except Exception as exc:
            # Граница OpenGL 3.3 Core: при сбое компиляции шейдеров / создания буферов
            # (старый драйвер, RDP, виртуальная машина) показываем понятную ошибку
            self._gl_ready = False
            _log.exception(
                "Ошибка инициализации OpenGL 3.3 Core (GL_VERSION=%s, GL_RENDERER=%s)",
                gl_version or "?",
                gl_renderer or "?",
            )
            msg = format_opengl_init_error(
                gl_version=gl_version,
                gl_renderer=gl_renderer,
                gl_vendor=gl_vendor,
                exc=exc,
            )
            self._gl_init_error = msg
            self._notify_opengl_init_error(msg)
            return

        self._gl_ready = True

    def _detect_stencil_buffer(self) -> bool:
        """Определяет наличие аппаратного stencil-буфера в текущем FBO (OpenGL 3.3 Core).

        В Core 3.3 старый `glGetIntegerv(GL_STENCIL_BITS)` удалён и вызывает `GL_INVALID_ENUM`.
        Кроме того, `QOpenGLWidget` рендерит в собственный FBO, который создаётся/меняется при
        перерисовке и ресайзе — поэтому результат кэшируется по `GL_DRAW_FRAMEBUFFER_BINDING`.
        """
        def _as_int(raw) -> int:
            return int(raw[0]) if hasattr(raw, "__len__") else int(raw)

        def _query_fbo_attachment(attachment: int, pname: int) -> int:
            buf = (ctypes.c_int * 1)(0)
            try:
                res = glGetFramebufferAttachmentParameteriv(
                    GL_DRAW_FRAMEBUFFER, attachment, pname, buf
                )
            except TypeError:
                res = glGetFramebufferAttachmentParameteriv(
                    GL_DRAW_FRAMEBUFFER, attachment, pname
                )
                return _as_int(res)
            val = int(buf[0])
            if val == 0 and res is not None and res is not buf:
                try:
                    val = _as_int(res)
                except (TypeError, ValueError, IndexError) as exc:
                    _log.debug("Не удалось распаковать ответ glGetFramebufferAttachmentParameteriv: %s", exc)
            return val

        def _attachment_stencil_bits(attachment: int) -> int:
            obj_type = _query_fbo_attachment(attachment, GL_FRAMEBUFFER_ATTACHMENT_OBJECT_TYPE)
            if obj_type == int(GL_NONE):
                return 0
            return _query_fbo_attachment(attachment, GL_FRAMEBUFFER_ATTACHMENT_STENCIL_SIZE)

        fbo = -1
        try:
            fbo = _as_int(glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING))
        except Exception as exc:
            _log.debug("Не удалось запросить GL_DRAW_FRAMEBUFFER_BINDING: %s", exc)

        if fbo >= 0 and fbo == self._stencil_checked_fbo:
            return self._has_stencil_buffer

        sbits = 0
        queried_ok = False
        try:
            if fbo > 0:
                sbits = _attachment_stencil_bits(GL_STENCIL_ATTACHMENT)
                queried_ok = True
                if sbits <= 0:
                    try:
                        sbits = _attachment_stencil_bits(GL_DEPTH_STENCIL_ATTACHMENT)
                    except Exception as exc:
                        _log.debug("Запрос GL_DEPTH_STENCIL_ATTACHMENT FBO=%s отклонён: %s", fbo, exc)
            elif fbo == 0:
                sbits = _attachment_stencil_bits(GL_STENCIL)
                queried_ok = True
        except Exception as exc:
            _log.debug("Не удалось запросить размер stencil-буфера FBO=%s: %s", fbo, exc)

        if sbits <= 0 and not queried_ok:
            # Резервная проверка формата Qt-контекста (если драйвер отклонил запрос FBO)
            try:
                ctx = self.context()
                if ctx is not None and ctx.format().stencilBufferSize() > 0:
                    sbits = int(ctx.format().stencilBufferSize())
                elif self.format().stencilBufferSize() > 0:
                    sbits = int(self.format().stencilBufferSize())
            except Exception as exc:
                _log.debug("Не удалось прочитать stencilBufferSize из QSurfaceFormat: %s", exc)

        self._has_stencil_buffer = sbits > 0
        if fbo >= 0:
            self._stencil_checked_fbo = fbo
        _log.debug(
            "Определение stencil-буфера: FBO=%s, stencil_bits=%s, enabled=%s",
            fbo,
            sbits,
            self._has_stencil_buffer,
        )
        return self._has_stencil_buffer

    def resizeGL(self, w, h):
        if not getattr(self, "_gl_ready", False):
            return
        glViewport(0, 0, w, max(1, h))
        self._rebuild_matrices(w, max(1, h))

    def _ensure_panel_gl_arrays(self, p: Panel):
        """CPU float32 pos/nrm + uint32 indices (сброс в rebuild_geometry)."""
        global _GL_ARRAYS_SEQ
        cache = getattr(p, "_gl_arrays", None)
        if cache is not None and len(cache) == 3 and cache[0] is not None:
            return cache
        if p.mesh_data is None:
            p.rebuild_geometry()
        mesh = p.mesh_data
        if (
            mesh is None
            or len(mesh) < 2
            or mesh[0] is None
            or len(mesh[0]) == 0
            or mesh[1] is None
            or len(mesh[1]) == 0
        ):
            mesh = CADKernel.make_aabb_mesh(
                p.x, p.y, p.z, p.width, p.height, p.depth,
                float(getattr(p, "rx", 0.0)),
                float(getattr(p, "ry", 0.0)),
                float(getattr(p, "rz", 0.0)),
            )
            p.mesh_data = mesh
        if mesh is None or len(mesh) < 2:
            return (None, None, None)
        if len(mesh) == 3:
            verts, tris, normals = mesh
        else:
            verts, tris = mesh
            normals = None
        if verts is None or len(verts) == 0 or tris is None or len(tris) == 0:
            return (None, None, None)
        pos = np.ascontiguousarray(verts, dtype=np.float32)
        tris_arr = np.asarray(tris, dtype=np.int64)
        if normals is not None and len(normals) == len(verts):
            nrm = np.ascontiguousarray(normals, dtype=np.float32)
        else:
            nrm = np.zeros_like(pos)
            if len(tris_arr) > 0:
                v0 = pos[tris_arr[:, 0]]
                v1 = pos[tris_arr[:, 1]]
                v2 = pos[tris_arr[:, 2]]
                fn = np.cross(v1 - v0, v2 - v0)
                fl = np.linalg.norm(fn, axis=1, keepdims=True)
                fn = np.divide(fn, np.maximum(fl, 1e-12))
                np.add.at(nrm, tris_arr[:, 0], fn)
                np.add.at(nrm, tris_arr[:, 1], fn)
                np.add.at(nrm, tris_arr[:, 2], fn)
            lengths = np.linalg.norm(nrm, axis=1, keepdims=True)
            lengths = np.maximum(lengths, 1e-12)
            nrm = np.ascontiguousarray(nrm / lengths, dtype=np.float32)
        idx = np.ascontiguousarray(tris_arr.ravel(), dtype=np.uint32)
        p._gl_arrays = (pos, nrm, idx)
        p._gl_arrays_seq = _GL_ARRAYS_SEQ
        _GL_ARRAYS_SEQ += 1
        return p._gl_arrays

    def _upload_panel_gpu(self, p: Panel):
        """Создаёт/обновляет VAO+VBO+EBO панели. Вершины уже в мировых координатах."""
        key = self._panel_gpu_key(p)
        entry = self._panel_gpu.get(key)
        pending = bool(getattr(p, "geometry_pending", False))
        pose = p.pose_key() if hasattr(p, "pose_key") else None

        # Если идёт пересборка на той же позе и в GPU уже есть готовый меш —
        # удерживаем предыдущий VAO/VBO без мигания в AABB до прихода нового B-Rep меша
        if (
            pending
            and entry is not None
            and entry.get("count", 0) > 0
            and pose is not None
            and entry.get("pose") == pose
        ):
            return entry

        pos, nrm, idx = self._ensure_panel_gl_arrays(p)
        if pos is None or idx is None or len(idx) == 0:
            return entry if (entry is not None and entry.get("count", 0) > 0) else None
        seq = int(getattr(p, "_gl_arrays_seq", 0))
        gen = int(getattr(p, "geometry_generation", 0))
        count = int(idx.size)
        if (
            entry is not None
            and not entry.get("dirty", False)
            and entry.get("seq") == seq
            and entry.get("gen") == gen
            and entry.get("pending") == pending
            and entry.get("count") == count
        ):
            return entry

        # interleaved pos+normal
        interleaved = np.empty((len(pos), 6), dtype=np.float32)
        interleaved[:, 0:3] = pos
        interleaved[:, 3:6] = nrm
        flat = np.ascontiguousarray(interleaved.ravel())

        if entry is None:
            vao = int(glGenVertexArrays(1))
            vbo = int(glGenBuffers(1))
            ebo = int(glGenBuffers(1))
        else:
            vao, vbo, ebo = entry["vao"], entry["vbo"], entry["ebo"]

        glBindVertexArray(vao)
        glBindBuffer(GL_ARRAY_BUFFER, vbo)
        glBufferData(GL_ARRAY_BUFFER, flat.nbytes, flat, GL_STATIC_DRAW)
        glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, ebo)
        glBufferData(GL_ELEMENT_ARRAY_BUFFER, idx.nbytes, idx, GL_STATIC_DRAW)
        stride = 6 * 4
        glEnableVertexAttribArray(0)
        glVertexAttribPointer(0, 3, GL_FLOAT, GL_FALSE, stride, ctypes.c_void_p(0))
        glEnableVertexAttribArray(1)
        glVertexAttribPointer(1, 3, GL_FLOAT, GL_FALSE, stride, ctypes.c_void_p(12))
        glBindBuffer(GL_ARRAY_BUFFER, 0)
        glBindVertexArray(0)

        entry = {
            "vao": vao, "vbo": vbo, "ebo": ebo,
            "count": count, "token": seq, "seq": seq,
            "gen": gen, "pending": pending,
            "pose": pose, "dirty": False,
        }
        self._panel_gpu[key] = entry
        return entry

    def _uniform_loc(self, prog: int, name: str) -> int:
        """Возвращает кэшированную позицию uniform-переменной для пары (prog, name)."""
        cache = getattr(self, "_uniform_cache", None)
        if cache is None:
            cache = {}
            self._uniform_cache = cache
        key = (int(prog), name)
        loc = cache.get(key)
        if loc is None:
            loc = int(glGetUniformLocation(prog, name))
            cache[key] = loc
        return loc

    def _begin_solid_pass(self) -> None:
        """Включает общий контекст заливки панелей (шейдер, MVP, свет, сечение) один раз на проход."""
        glEnable(GL_POLYGON_OFFSET_FILL)
        glPolygonOffset(1.5, 2.0)
        glUseProgram(self._prog_solid)
        glUniformMatrix4fv(self._uniform_loc(self._prog_solid, "uMVP"), 1, GL_TRUE, self._mvp)
        self._apply_studio_light_uniforms(self._prog_solid)
        self._apply_clip_plane_uniform(self._prog_solid)
        loc = self._uniform_loc(self._prog_solid, "uFlatShading")
        if loc >= 0:
            is_flat = gl_render_params.is_drawing_display_mode(
                getattr(self, "display_mode", "solid"), wireframe_only=bool(getattr(self, "wireframe_only", False))
            )
            glUniform1i(loc, 1 if is_flat else 0)
        self._solid_pass_active = True

    def _end_solid_pass(self) -> None:
        """Завершает общий проход заливки панелей и сбрасывает GL-состояние."""
        self._solid_pass_active = False
        glBindVertexArray(0)
        glUseProgram(0)
        glDisable(GL_POLYGON_OFFSET_FILL)

    def _draw_panel_solid(
        self,
        p: Panel,
        is_selected: bool = False,
        alpha: float = 1.0,
        is_hovered: bool = False,
    ):
        """Заливка панели (VBO). alpha < 1 — полупрозрачность (X-Ray)."""
        if p.mesh_data is None:
            p.rebuild_geometry()
        gpu = self._upload_panel_gpu(p)
        if gpu is None:
            return
        batched = bool(getattr(self, "_solid_pass_active", False))
        if not batched:
            self._begin_solid_pass()
        is_colliding = self.live_collision_mode and (p in self._live_colliding_panels)
        col = gl_render_params.compute_panel_fill_color(
            tuple(p.color), display_mode=getattr(self, "display_mode", "solid"),
            wireframe_only=bool(getattr(self, "wireframe_only", False)),
            is_selected=is_selected, is_hovered=is_hovered, is_colliding=is_colliding,
            geometry_pending=bool(getattr(p, "geometry_pending", False)),
        )
        glUniform3f(self._uniform_loc(self._prog_solid, "uColor"), *col)
        aloc = self._uniform_loc(self._prog_solid, "uAlpha")
        if aloc >= 0:
            glUniform1f(aloc, float(alpha))
        tex_bound = self._bind_panel_texture_uniforms(
            p, is_selected=is_selected, is_hovered=is_hovered, is_colliding=is_colliding
        )
        glBindVertexArray(gpu["vao"])
        glDrawElements(GL_TRIANGLES, gpu["count"], GL_UNSIGNED_INT, None)
        glBindVertexArray(0)
        if tex_bound:
            glBindTexture(GL_TEXTURE_2D, 0)
        if not batched:
            self._end_solid_pass()

    def _bind_panel_texture_uniforms(
        self,
        panel: Panel,
        *,
        is_selected: bool,
        is_hovered: bool,
        is_colliding: bool,
    ) -> bool:
        """Настраивает uniform-переменные текстуры панели и возвращает True, если текстура привязана."""
        use_loc = self._uniform_loc(self._prog_solid, "uUseTex")
        if use_loc < 0:
            return False

        tex_cache = getattr(self, "_gl_texture_cache", None)
        is_drawing = gl_render_params.is_drawing_display_mode(
            getattr(self, "display_mode", "solid"), wireframe_only=bool(getattr(self, "wireframe_only", False))
        )
        if is_drawing or not getattr(self, "textures_enabled", True) or tex_cache is None:
            glUniform1i(use_loc, 0)
            return False

        ctx = getattr(self, "app_context", None)
        catalog = getattr(ctx, "catalog", None) if ctx is not None else None
        tex_path, grain_dir = resolve_panel_material_texture(panel, catalog)
        tex_info = tex_cache.get_or_load_info(tex_path) if tex_path else None
        if tex_info is None or tex_info.tex_id <= 0:
            glUniform1i(use_loc, 0)
            return False

        glActiveTexture(GL_TEXTURE0)
        glBindTexture(GL_TEXTURE_2D, tex_info.tex_id)
        glUniform1i(use_loc, 1)
        t_loc = self._uniform_loc(self._prog_solid, "uTex")
        if t_loc >= 0:
            glUniform1i(t_loc, 0)
        swap_loc = self._uniform_loc(self._prog_solid, "uTexSwap")
        if swap_loc >= 0:
            glUniform1i(swap_loc, int(tex_info.swap_uv))

        tint = 0.0
        if is_colliding:
            tint = 0.50
        elif is_selected:
            tint = 0.45
        elif is_hovered:
            tint = 0.35
        elif getattr(panel, "geometry_pending", False):
            tint = 0.25

        tint_loc = self._uniform_loc(self._prog_solid, "uTexTint")
        if tint_loc >= 0:
            glUniform1f(tint_loc, tint)

        center, u_ax, v_ax, n_ax = compute_panel_texture_basis(panel, grain_dir)
        for name, vec in (
            ("uPanelCenter", center),
            ("uTexAxisU", u_ax),
            ("uTexAxisV", v_ax),
            ("uTexAxisN", n_ax),
        ):
            loc = self._uniform_loc(self._prog_solid, name)
            if loc >= 0:
                glUniform3f(loc, vec[0], vec[1], vec[2])

        scale_loc = self._uniform_loc(self._prog_solid, "uTexScale")
        if scale_loc >= 0:
            glUniform2f(scale_loc, float(tex_info.tile_x_mm), float(tex_info.tile_y_mm))
        return True

    def _apply_studio_light_uniforms(self, prog: int):
        """Передаёт в шейдер привязанный к камере студийный свет (Key + Fill + View)."""
        glUniform3f(
            self._uniform_loc(prog, "uLightDir"),
            float(self._light_dir[0]),
            float(self._light_dir[1]),
            float(self._light_dir[2]),
        )
        key_dir, fill_dir, view_dir = gl_render_params.compute_camera_studio_lights(
            self.rot_x, self.rot_y
        )
        kloc = self._uniform_loc(prog, "uKeyDir")
        if kloc >= 0:
            glUniform3f(kloc, *key_dir)
        floc = self._uniform_loc(prog, "uFillDir")
        if floc >= 0:
            glUniform3f(floc, *fill_dir)
        vloc = self._uniform_loc(prog, "uViewDir")
        if vloc >= 0:
            glUniform3f(vloc, *view_dir)

    def _set_line_color(self, r, g, b, a: float = 1.0):
        loc = self._uniform_loc(self._prog_line, "uColor")
        glUniform3f(loc, float(r), float(g), float(b))
        aloc = self._uniform_loc(self._prog_line, "uAlpha")
        if aloc >= 0:
            glUniform1f(aloc, float(a))

    def _draw_cached_panel_edges(
        self,
        slot_name: str,
        items: list[tuple[Panel, tuple[float, ...], bool]],
    ) -> None:
        """Рисует рёбра и каркас отверстий панелей через статический VBO-кэш."""
        if not items:
            return
        cache = getattr(self, "_static_line_cache", None)
        if cache is None:
            cache = StaticLineBatchCache()
            self._static_line_cache = cache
        cache_key = build_panel_edges_cache_key(items, self._panel_gpu_key)
        if not cache.has_valid_slot(slot_name, cache_key):
            self._begin_line_batch()
            try:
                for p, col, inc in items:
                    self._draw_panel_edges(p, col, include_features=inc)
                batches = self._line_batches
            finally:
                self._line_batch_active = False
                self._line_batches = {}
            cache.update_slot(slot_name, cache_key, batches)

        glUseProgram(self._prog_line)
        glUniformMatrix4fv(self._uniform_loc(self._prog_line, "uMVP"), 1, GL_TRUE, self._mvp)
        self._apply_clip_plane_uniform(self._prog_line)
        try:
            glLineWidth(1.0)
        except Exception as exc:
            _log.debug("Вызов glLineWidth(1.0) отклонён драйвером GL: %s", exc)
        cache.draw_slot(slot_name, self._set_line_color)
        glUseProgram(0)

    def _begin_line_batch(self) -> None:
        """Включает накопление сегментов GL_LINES по цвету для пакетной отрисовки."""
        self._line_batch_active = True
        self._line_batches = {}

    def _flush_line_batch(self) -> None:
        """Отправляет накопленные линии в GPU одним вызовом glBufferData+glDrawArrays на цвет."""
        batches = getattr(self, "_line_batches", None)
        self._line_batch_active = False
        self._line_batches = {}
        if not batches:
            return
        for color_key, chunks in batches.items():
            if not chunks:
                continue
            merged = chunks[0] if len(chunks) == 1 else np.concatenate(chunks, axis=0)
            self._draw_lines_immediate(merged, color_key)

    def _draw_lines_immediate(self, arr: np.ndarray, color) -> None:
        """Непосредственная отрисовка массива сегментов GL_LINES (N, 3) float32."""
        if arr is None or len(arr) < 2:
            return
        arr = np.ascontiguousarray(arr, dtype=np.float32)
        glUseProgram(self._prog_line)
        glUniformMatrix4fv(self._uniform_loc(self._prog_line, "uMVP"), 1, GL_TRUE, self._mvp)  # row-major upload
        self._apply_clip_plane_uniform(self._prog_line)
        self._set_line_color(*color)
        # Единственное гарантированное значение в Core Profile
        try:
            glLineWidth(1.0)
        except Exception as exc:
            # На некоторых драйверах Core Profile glLineWidth может генерировать ошибку
            _log.debug("Вызов glLineWidth(1.0) отклонён драйвером GL: %s", exc)
        glBindVertexArray(self._line_vao)
        glBindBuffer(GL_ARRAY_BUFFER, self._line_vbo)
        glBufferData(GL_ARRAY_BUFFER, arr.nbytes, arr, GL_DYNAMIC_DRAW)
        glEnableVertexAttribArray(0)
        glVertexAttribPointer(0, 3, GL_FLOAT, GL_FALSE, 0, ctypes.c_void_p(0))
        glDrawArrays(GL_LINES, 0, len(arr))
        glBindBuffer(GL_ARRAY_BUFFER, 0)
        glBindVertexArray(0)
        glUseProgram(0)

    def _draw_lines(self, pts: np.ndarray, color, width: float = 1.0):
        """pts: (N,3) float32, N чётное для GL_LINES.

        При активном батчинге складывает сегменты в буфер по цвету;
        иначе рисует немедленно.
        """
        if pts is None or len(pts) < 2:
            return
        arr = np.ascontiguousarray(pts, dtype=np.float32).reshape(-1, 3)
        if getattr(self, "_line_batch_active", False):
            ckey = normalize_line_color(color)
            self._line_batches.setdefault(ckey, []).append(arr)
            return
        self._draw_lines_immediate(arr, color)
