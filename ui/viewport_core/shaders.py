"""Шейдеры OpenGL 3.3 Core, компиляция программ и счётчики GPU-ключей для Viewport3D."""

from __future__ import annotations

from OpenGL.GL import (
    GL_COMPILE_STATUS,
    GL_FRAGMENT_SHADER,
    GL_LINK_STATUS,
    GL_VERTEX_SHADER,
    glAttachShader,
    glCompileShader,
    glCreateProgram,
    glCreateShader,
    glDeleteBuffers,
    glDeleteProgram,
    glDeleteShader,
    glDeleteVertexArrays,
    glGetProgramInfoLog,
    glGetProgramiv,
    glGetShaderInfoLog,
    glGetShaderiv,
    glLinkProgram,
    glShaderSource,
)
from infra.logging_setup import get_logger

_log = get_logger("viewport")

# --- GLSL 330 Core ---
_SOLID_VS = """
#version 330 core
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec3 aNormal;
uniform mat4 uMVP;
uniform vec4 uClipPlane;
out vec3 vNormal;
out vec3 vPos;
void main() {
    vPos = aPos;
    vNormal = aNormal;
    gl_Position = uMVP * vec4(aPos, 1.0);
    gl_ClipDistance[0] = dot(vec4(aPos, 1.0), uClipPlane);
}
"""

_SOLID_FS = """
#version 330 core
in vec3 vNormal;
in vec3 vPos;
uniform vec3 uColor;
uniform vec3 uLightDir;
uniform vec3 uKeyDir;
uniform vec3 uFillDir;
uniform vec3 uViewDir;
uniform vec4 uClipPlane;
uniform float uAlpha;
uniform sampler2D uTex;
uniform int uUseTex;
uniform int uTexSwap;
uniform float uTexTint;
uniform int uFlatShading;
uniform vec3 uPanelCenter;
uniform vec3 uTexAxisU;
uniform vec3 uTexAxisV;
uniform vec3 uTexAxisN;
uniform vec2 uTexScale;
out vec4 fragColor;
void main() {
    // Стабилизация плоских граней через аналитическую производную (dFdx/dFdy),
    // чтобы исключить артефакты интерполяции нормалей на острых 90° рёбрах панелей
    vec3 geomN = cross(dFdx(vPos), dFdy(vPos));
    vec3 n = normalize(vNormal);
    if (dot(geomN, geomN) > 1e-8) {
        vec3 gn = normalize(geomN);
        // Для плоских граней (где вершинная нормаль близка к геометрической) фиксируем плоскую нормаль,
        // сохраняя гладкий шейдинг на цилиндрах отверстий
        if (abs(dot(n, gn)) > 0.96) {
            n = (dot(n, gn) >= 0.0) ? gn : -gn;
        }
    }

    vec3 baseColor = uColor;
    if (uFlatShading == 1) {
        if (dot(uClipPlane.xyz, uClipPlane.xyz) > 1e-6 && !gl_FrontFacing) {
            baseColor = mix(baseColor, vec3(0.86, 0.86, 0.86), 0.5);
        }
        fragColor = vec4(clamp(baseColor, 0.0, 1.0), uAlpha);
        return;
    }
    if (uUseTex == 1) {
        vec3 rel = vPos - uPanelCenter;
        vec3 ln = vec3(dot(n, uTexAxisU), dot(n, uTexAxisV), dot(n, uTexAxisN));
        vec3 aln = abs(ln);
        // rawUV.y — продольное направление волокон (uTexAxisU), rawUV.x — поперечное
        vec2 rawUV;
        if (aln.z >= aln.x && aln.z >= aln.y) {
            rawUV = vec2(dot(rel, uTexAxisV), dot(rel, uTexAxisU));
        } else if (aln.x >= aln.y) {
            rawUV = vec2(dot(rel, uTexAxisN), dot(rel, uTexAxisV));
        } else {
            rawUV = vec2(dot(rel, uTexAxisN), dot(rel, uTexAxisU));
        }
        vec2 uv = (uTexSwap == 1) ? rawUV : rawUV.yx;
        vec2 scale = max(uTexScale, vec2(1.0));
        vec3 texColor = texture(uTex, uv / scale).rgb;
        baseColor = mix(texColor, uColor, clamp(uTexTint, 0.0, 1.0));
    }

    // При активном сечении подсвечиваем внутренние стенки распила (!gl_FrontFacing) тёплым древесным тоном
    if (dot(uClipPlane.xyz, uClipPlane.xyz) > 1e-6 && !gl_FrontFacing) {
        baseColor = mix(baseColor, vec3(0.92, 0.68, 0.36), 0.42);
        n = -n;
    }

    // Двухточечный асимметричный студийный риг (Key + Fill), привязанный к камере:
    // гарантирует, что любые 3 взаимно перпендикулярные грани детали всегда имеют разный тон
    vec3 keyL = (dot(uKeyDir, uKeyDir) > 1e-4) ? normalize(uKeyDir) : normalize(uLightDir);
    vec3 fillL = (dot(uFillDir, uFillDir) > 1e-4) ? normalize(uFillDir) : normalize(vec3(-uLightDir.x, uLightDir.y * 0.5, -uLightDir.z));
    vec3 viewV = (dot(uViewDir, uViewDir) > 1e-4) ? normalize(uViewDir) : keyL;

    float keyDiff = max(dot(n, keyL), 0.0) + 0.14 * max(dot(-n, keyL), 0.0);
    float fillDiff = max(dot(n, fillL), 0.0) + 0.10 * max(dot(-n, fillL), 0.0);

    vec3 ambient = 0.28 * baseColor;
    vec3 diffuse = (0.62 * keyDiff + 0.16 * fillDiff) * baseColor;

    vec3 halfV = normalize(keyL + viewV);
    float ndh = max(dot(n, halfV), 0.0);
    float spec = pow(ndh, 28.0) * 0.09;

    fragColor = vec4(clamp(ambient + diffuse + vec3(spec), 0.0, 1.0), uAlpha);
}
"""

_LINE_VS = """
#version 330 core
layout(location = 0) in vec3 aPos;
uniform mat4 uMVP;
uniform vec4 uClipPlane;
void main() {
    gl_Position = uMVP * vec4(aPos, 1.0);
    gl_ClipDistance[0] = dot(vec4(aPos, 1.0), uClipPlane);
}
"""

_LINE_FS = """
#version 330 core
uniform vec3 uColor;
uniform float uAlpha;
out vec4 fragColor;
void main() {
    fragColor = vec4(uColor, uAlpha);
}
"""

_SECTION_MASK_VS = """
#version 330 core
layout(location = 0) in vec3 aPos;
uniform mat4 uMVP;
uniform vec4 uClipPlane;
void main() {
    gl_Position = uMVP * vec4(aPos, 1.0);
    gl_ClipDistance[0] = dot(vec4(aPos, 1.0), uClipPlane);
}
"""

_SECTION_MASK_FS = """
#version 330 core
out vec4 FragColor;
void main() {
    FragColor = vec4(0.0);
}
"""

_SECTION_CAP_VS = """
#version 330 core
layout(location = 0) in vec3 aPos;
uniform mat4 uMVP;
out vec3 vPos;
void main() {
    vPos = aPos;
    gl_Position = uMVP * vec4(aPos, 1.0);
}
"""

_SECTION_CAP_FS = """
#version 330 core
in vec3 vPos;
uniform vec3 uCapColor;
uniform vec3 uHatchColor;
uniform vec3 uCapNormal;
uniform vec3 uHatchAxisU;
uniform vec3 uHatchAxisV;
uniform vec2 uHatchDir;
uniform float uHatchSpacing;
uniform vec3 uKeyDir;
uniform vec3 uFillDir;
out vec4 fragColor;
void main() {
    // Мировые 2D-координаты на плоскости сечения (мм)
    vec2 uv = vec2(dot(vPos, uHatchAxisU), dot(vPos, uHatchAxisV));
    float spacing = max(uHatchSpacing, 1.0);
    float coord = dot(uv, uHatchDir) / spacing;

    // Аналитический градиент (Евклидов, точнее Manhattan fwidth на диагоналях) + адаптивная октава при отдалении
    float fw = max(length(vec2(dFdx(coord), dFdy(coord))), 1e-4);
    if (fw > 0.38) {
        coord *= 0.5;
        fw *= 0.5;
    }
    float phase = abs(fract(coord) - 0.5);
    float halfWidth = clamp(max(0.16, fw * 0.75), 0.16, 0.34);
    float aa = max(fw * 0.85, 0.015);
    float lineMask = 1.0 - smoothstep(halfWidth - aa, halfWidth + aa, phase);
    float antiMoire = 1.0 - smoothstep(0.45, 0.85, fw);
    float hatch = lineMask * antiMoire;

    vec3 baseColor = mix(uCapColor, uHatchColor, hatch * 0.92);

    // Мягкое студийное освещение среза, согласованное с _SOLID_FS
    vec3 n = normalize(uCapNormal);
    vec3 keyL = (dot(uKeyDir, uKeyDir) > 1e-4) ? normalize(uKeyDir) : normalize(vec3(0.4, 0.9, 0.6));
    vec3 fillL = (dot(uFillDir, uFillDir) > 1e-4) ? normalize(uFillDir) : normalize(vec3(-0.4, 0.3, -0.6));
    float keyDiff = max(dot(n, keyL), 0.0) + 0.18 * max(dot(-n, keyL), 0.0);
    float fillDiff = max(dot(n, fillL), 0.0) + 0.12 * max(dot(-n, fillL), 0.0);
    float shade = 0.42 + 0.46 * keyDiff + 0.14 * fillDiff;

    fragColor = vec4(clamp(baseColor * shade, 0.0, 1.0), 1.0);
}
"""


def _compile_shader(src: str, stype: int) -> int:
    sid = glCreateShader(stype)
    glShaderSource(sid, src)
    glCompileShader(sid)
    if not glGetShaderiv(sid, GL_COMPILE_STATUS):
        log = glGetShaderInfoLog(sid)
        glDeleteShader(sid)
        raise RuntimeError(f"Shader compile error: {log}")
    return sid


def _link_program(vs_src: str, fs_src: str) -> int:
    vs = _compile_shader(vs_src, GL_VERTEX_SHADER)
    fs: int | None = None
    try:
        fs = _compile_shader(fs_src, GL_FRAGMENT_SHADER)
        prog = glCreateProgram()
        glAttachShader(prog, vs)
        glAttachShader(prog, fs)
        glLinkProgram(prog)
    finally:
        glDeleteShader(vs)
        if fs is not None:
            glDeleteShader(fs)
    if not glGetProgramiv(prog, GL_LINK_STATUS):
        log = glGetProgramInfoLog(prog)
        glDeleteProgram(prog)
        raise RuntimeError(f"Program link error: {log}")
    return prog


def release_viewport_shared_gl_resources(vp) -> None:
    """Освобождает шейдерные программы и служебные VAO/VBO вьюпорта при активном GL-контексте."""
    for attr in ("_prog_solid", "_prog_line", "_prog_section_mask", "_prog_section_cap"):
        prog = getattr(vp, attr, 0)
        if prog:
            try:
                glDeleteProgram(prog)
            except Exception as exc:
                # Граница OpenGL: при разрушении контекста драйвер может отклонить glDeleteProgram
                _log.debug("glDeleteProgram(%s) пропущен: %s", attr, exc)
            setattr(vp, attr, 0)

    for attr in ("_line_vao", "_cap_vao", "_room_vao"):
        vao = getattr(vp, attr, 0)
        if vao:
            try:
                glDeleteVertexArrays(1, [vao])
            except Exception as exc:
                # Граница OpenGL: при разрушении контекста драйвер может отклонить glDeleteVertexArrays
                _log.debug("glDeleteVertexArrays(%s) пропущен: %s", attr, exc)
            setattr(vp, attr, 0)

    for attr in ("_line_vbo", "_cap_vbo", "_room_vbo", "_room_ebo"):
        buf = getattr(vp, attr, 0)
        if buf:
            try:
                glDeleteBuffers(1, [buf])
            except Exception as exc:
                # Граница OpenGL: при разрушении контекста драйвер может отклонить glDeleteBuffers
                _log.debug("glDeleteBuffers(%s) пропущен: %s", attr, exc)
            setattr(vp, attr, 0)

    ulocs = getattr(vp, "_uniform_locs", None)
    if isinstance(ulocs, dict):
        ulocs.clear()


_GPU_ID_SEQ = 1
_GL_ARRAYS_SEQ = 1

__all__ = [
    "_SOLID_VS",
    "_SOLID_FS",
    "_LINE_VS",
    "_LINE_FS",
    "_SECTION_MASK_VS",
    "_SECTION_MASK_FS",
    "_SECTION_CAP_VS",
    "_SECTION_CAP_FS",
    "_compile_shader",
    "_link_program",
    "release_viewport_shared_gl_resources",
    "_GPU_ID_SEQ",
    "_GL_ARRAYS_SEQ",
]
