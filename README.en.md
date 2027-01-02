<p align="center">
  <a href="README.md">Русский</a> · <b>English</b>
</p>

<h1 align="center">NestCraft Studio</h1>

<p align="center">
  <b>Open-source parametric 3D CAD for cabinet &amp; furniture engineering.</b><br>
  Local-first, no cloud or subscriptions — built on a real <b>B-Rep kernel (OpenCASCADE)</b>, <b>PyQt6</b>, and <b>OpenGL 3.3 Core</b>.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-0.0.29-orange" alt="Version 0.0.29" height="20">
  <img src="https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+" height="20">
  <img src="https://img.shields.io/badge/UI-PyQt6%20%C2%B7%20OpenGL%203.3-2563EB" alt="PyQt6 OpenGL 3.3" height="20">
  <img src="https://img.shields.io/badge/kernel-build123d%20(B--Rep)-16A34A" alt="build123d B-Rep" height="20">
  <a href="https://github.com/gwdspecter-dot/NestCraftStudio/actions/workflows/tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/gwdspecter-dot/NestCraftStudio/tests.yml?label=tests" alt="Tests" height="20"></a>
  <img src="https://img.shields.io/badge/license-MIT-lightgrey" alt="MIT License" height="20">
</p>

<p align="center">
  App version: <b><code>0.0.29</code></b> · Project format <code>.ncs</code>: <b><code>0.0.18</code></b>
</p>

<p align="center">
  <img src="docs/assets/demo.gif" alt="NestCraft Studio workflow demo" width="100%">
</p>

---

## Key Features

| Area | Capabilities |
|:---|:---|
| **Parametric Modeling** | Arbitrary 3D-rotated panels (`rx/ry/rz`), blocks &amp; parametric cabinets preserving manual drilling and edge banding on `rebuild()`, formula &amp; driver expressions (`cw - 2*ct`), linear arrays (`Ctrl+Shift+A`), mirroring (`Ctrl+M`), Stretch (`S`), and `Push-Pull`. |
| **True B-Rep Kernel** | Exact solid geometry powered by `build123d` / OpenCASCADE: blind &amp; through holes, grooves, fillets, chamfers, cutouts, and pockets (`Ctrl+Shift+E`). Asynchronous mesh rebuilds, live 3D collision detection (`Alt+C`), and a unified Issues panel. |
| **Hardware &amp; Joinery** | Parametric hardware constructor (`Ctrl+H` — 90°/180° hinges, confirmat screws, cam locks / double minifix, dowels, shelf pins, corner brackets), associative holes (`Ctrl+Shift+H`), and automatic drilling recalculation on resize. |
| **OpenGL 3.3 Viewport** | Interactive ViewCube, **Solid / Wireframe / X-Ray / Blueprint / Isolate (`I`)** modes, 3D section planes with solid cross-hatch caps (`Alt+S`), unified magnetic snapping, smart 3D tape measure (`M`, System 32 detection), guide lines (`L`), and light/dark system themes. |
| **Room Planner (2D + 3D)** | 2D wall contour editor with angle editing &amp; wall-unevenness interpolation, doors, windows, and obstacles; 3D multi-product placement, wall snapping, clearance reports, and automatic front-wall hiding. |
| **BOM &amp; Drawings** | Cut lists &amp; QC part specs (vector PDF, Excel `.xlsx`, CSV), saw dimensions accounting for edge-band thickness, material &amp; hardware summaries, and HLR vector assembly drawings with custom 3D camera angles. |
| **SQLite Catalog &amp; `.ncs`** | Local material, edge-band &amp; fastener library (`Ctrl+Shift+M`, pre-seeded with Egger, Kronospan, etc.), BAZIS XML import, atomic `.ncs` JSON storage, PID-isolated autosave, and multi-level Undo/Redo. |

---

## Quick Start

**Requirements:** Windows 10/11, macOS, or Linux · **Python 3.11+** · GPU with **OpenGL 3.3 Core** support.

```bash
git clone https://github.com/gwdspecter-dot/NestCraftStudio.git
cd NestCraftStudio

python -m venv venv
```

Activate the virtual environment:
- **Windows (PowerShell):** `.\venv\Scripts\Activate.ps1`
- **Windows (CMD):** `venv\Scripts\activate.bat`
- **Linux / macOS:** `source venv/bin/activate`

Install dependencies and launch:

```bash
pip install --upgrade pip
pip install -r requirements.txt
python main.py
```

> `build123d>=0.9.0` bundles prebuilt OpenCASCADE binaries (`cadquery-ocp`), so no C++ build toolchain is required. On headless Linux environments, you may need `libegl1`, `libgl1`, `libxkbcommon0`, and `libxcb-*` (see [`.github/workflows/tests.yml`](.github/workflows/tests.yml)).

---

## Documentation

> Note: Detailed technical documentation is currently maintained in Russian.

| Document | Description |
|:---|:---|
| [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md) | User guide: projects, 3D viewport, diagnostics, and logs |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Six-layer DAG architecture, `AppContext`, B-Rep pipeline, and OpenGL 3.3 |
| [`PROJECT_MAP.MD`](PROJECT_MAP.MD) | Detailed module map and public API overview |
| [`docs/NCS_FORMAT.md`](docs/NCS_FORMAT.md) | `.ncs` format specification, migrations, and autosave |
| [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) | Dev setup, testing, linters, and release checklist |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | Project roadmap and backlog |
| [`CHANGELOG.md`](CHANGELOG.md) · [`RELEASE_NOTES.md`](RELEASE_NOTES.md) | Changelog and release notes |

---

<details>
<summary><b>Controls &amp; Keyboard Shortcuts</b></summary>

### Project &amp; Editing
| Shortcut / Action | Description |
|:---|:---|
| **Ctrl + N** / **Ctrl + O** / **Ctrl + W** | New model / open project (`.ncs`, `.json`) / close tab |
| **Ctrl + S** / **Ctrl + Shift + S** | Save / Save As… (`.ncs`) |
| **Ctrl + Z** / **Ctrl + Y** | Undo / Redo |
| **Ctrl + C** / **Ctrl + V** / **Ctrl + D** | Copy with anchor point / paste with snap / duplicate |
| **Ctrl + M** / **Ctrl + Shift + A** | Mirror panel / linear array |
| **Delete** *(macOS: Backspace)* | Delete selected element |

### Modeling &amp; Catalog
| Shortcut / Action | Description |
|:---|:---|
| **Panel buttons (left toolbar)** | Interactive panel placement: 2-Point, Opening Fill (1-click, `[` / `]` count, `/3`, formulas), and Stamp (`Space` — thickness side, `Q`/`Tab` — anchor) |
| **G** | Move from pick point (`X`/`Y`/`Z` axis lock, `Shift` to unlock, `Esc` to cancel) |
| **S** | **Stretch**: box-select region → base point → offset (preserves joints &amp; drilling) |
| **LMB drag on 3D face/corner handle** | Direct `Push-Pull` resizing |
| **Arrow keys, PageUp / PageDown** | Nudge selected panel along `X / Y / Z` by grid step |
| **Hold Ctrl** | Temporarily enable magnetic snapping when Snap is toggled off |
| **Ctrl + H** | Joint fasteners &amp; parametric hardware constructor (`R` — flip side, `Tab`/`1`–`4` — layout) |
| **LMB drag on single fastener hole** | Slide fastener along joint axis |
| **Ctrl + Shift + H** | Associative hole (`AssocRef`) |
| **Ctrl + Shift + E** | Panel machining constructor (fillets, chamfers, grooves, cutouts, pockets) |
| **Ctrl + Shift + M** | Material, edge-band &amp; fastener library (SQLite) |
| **M** / **L** | Smart 3D tape measure (System 32) / construction guide lines |

### Navigation &amp; Viewport Modes
| Shortcut / Action | Description |
|:---|:---|
| **LMB + drag** | 3D: orbit camera; 2D: selection box (L→R inside, R→L crossing) |
| **RMB / MMB + drag** | Pan camera |
| **Mouse wheel** (`Shift` / `Ctrl`) | Zoom toward cursor (faster / finer) |
| **Short MMB click** | Smoothly focus camera on point under cursor |
| **F** / **Double MMB click** | Fit all / fit selection to view |
| **F1**–**F5** / **ViewCube** | Front (`XY`), Top (`XZ`), Left, Right, 3D Isometric / interactive ViewCube |
| **I** / **Alt + H** | Isolate (ghost surrounding parts) / unhide all hidden panels |
| **Alt + S** / **Alt + wheel** | 3D section plane (`GL_CLIP_DISTANCE0`) / offset slice (`⇄` invert, `▤` hatch) |
| **Alt + C** | Toggle live 3D collision highlighting |
| **RMB on panel in 3D** | Hide selected/unselected, rotate texture 90°, set grain direction |

</details>

<details>
<summary><b>Architecture &amp; Testing (for Contributors)</b></summary>

The codebase enforces a strict 6-layer Directed Acyclic Graph (DAG), verified automatically by `tests/test_architecture.py`:

```text
ui/      PyQt6, OpenGL 3.3 Core, viewport, dialogs, docks, theme → app, infra, domain, cad, models
app/     AppContext, SceneController, Undo/Redo, background jobs → infra, domain, cad, models
infra/   .ncs I/O, migrations, SQLite catalog, PDF/Excel         → domain, cad, models
domain/  joints, drilling, hardware, formulas, drivers, issues   → cad, models
cad/     B-Rep kernel (build123d), 3D math, arrays, room meshes  → models
models/  pure scene data models (Panel, Block, Room*)            → stdlib (+ numpy)
```

Install dev dependencies and run checks:

```bash
pip install -r requirements-dev.txt

# Fast unit, integration, and architecture tests
QT_QPA_PLATFORM=offscreen pytest -m "not slow and not gui"

# Real build123d / OpenCASCADE kernel tests
QT_QPA_PLATFORM=offscreen pytest -m slow

# Linting and type checking
ruff check models cad domain infra app ui tests main.py
mypy
```

</details>

---

## License

Released under the [MIT License](LICENSE) — free for personal and commercial use.
