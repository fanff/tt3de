# Development utilities

Manual, runnable helpers for local development. They stay in this repo under `scripts/`; they are **not** packaged into `pip install tt3de` (only [`python/tt3de/`](../python/tt3de/) is shipped via maturin, and [`pyproject.toml`](../pyproject.toml) should not register these as `[project.scripts]`).

## Opcode regeneration

After edits to [`python/tt3de/ttsl/ttisa/low_level_def.py`](../python/tt3de/ttsl/ttisa/low_level_def.py):

```bash
bash scripts/gen_opcodes.sh
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts/gen_opcodes.ps1
```

Equivalent: **`make gen-opcodes`** (runs `bash scripts/gen_opcodes.sh`).

## Pure Rust core tests

The helpers under [`scripts/cargo_test.sh`](cargo_test.sh) and
[`scripts/cargo_test.ps1`](cargo_test.ps1) default to
`cargo test -p tt3de-core`. The core crate has no PyO3 dependency, so these
commands need no Python interpreter, `uv`, or `PYO3_PYTHON` setup.

```bash
bash scripts/cargo_test.sh
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts/cargo_test.ps1
```

Arguments are forwarded to Cargo, for example
`bash scripts/cargo_test.sh --lib`. Use
`cargo check --workspace --all-targets` to check the complete workspace.
Build the extension with `uv run maturin develop --uv`, then run its import and
binding tests with `PYTHONPATH=. uv run pytest`.

## `dev_demo_bench.py`

Headless per-frame benchmark for **one demo**, meant for whoever is writing or tuning that demo. Nothing is displayed: the demo is mounted in a Textual `run_test` terminal of a chosen size and its frames are driven back to back.

```text
uv run python scripts/dev_demo_bench.py demos/3d/lantern_lake.py
uv run python scripts/dev_demo_bench.py 3d/lantern_lake --seconds 30
uv run python scripts/dev_demo_bench.py 3d/city_02 --size 80x24 --size 200x56
uv run python scripts/dev_demo_bench.py 3d/dust --frames 500 --json artifacts/dust.json
```

The demo file follows the same convention as [`demos/all.py`](../demos/all.py): exactly one `TT3DViewStandAlone` subclass, or a `build_demo_widget()` factory. Use `--view ClassName` when a file defines several views.

Full guide: [`source/demo_benchmark.md`](../source/demo_benchmark.md).

The report gives the frame count, wall time, mean / std / min / quartiles / p95 / p99 / max per phase, the share of each phase, a timeline, the slowest frames, and the scene size (vertices, nodes, primitives drawn per frame).

| Phase | What it covers |
|-------|----------------|
| `update_step`, `before_render`, `post_render` | The demo's own Python hooks |
| `clear` | `rc.clear_canvas()` |
| `render` | `rc.render(camera)`, split into `scene_sync` (node tree walk), `primitives`, `raster_*` and `shade_*` for the opaque and transparent passes |
| `to_textual` | Canvas to Textual strips |

Things to know:

- **Time is simulated.** Frame *N* is always at scene time `N × dt` (`--dt`, default the view's target frame time), so runs are comparable and a slow frame maps to a moment of the animation. This covers `self.time_since_start()` and `from time import time`; a demo calling `time.time()` through the module still sees the real clock.
- **Textual's compositor and the terminal write are not measured**; a real run costs more than the `frame` row.
- `--size` is the terminal size. Repeat it to see how the cost scales with the number of cells.
- `--warmup` frames (default 10) run first and are not counted.

## `dev_demo_video.py`

Records **one demo** as a compressed video and a GIF, without displaying it. The picture is the view alone: no window frame, no header.

```text
uv run python scripts/dev_demo_video.py demos/3d/ttsl_planet.py
uv run python scripts/dev_demo_video.py 3d/neon_drive --seconds 12 --resolution 200x85
uv run python scripts/dev_demo_video.py 2d/lava_lamp --press space --press 4:g
uv run python scripts/dev_demo_video.py 3d/cryptex --overlays --out-dir source/_static/videos
```

It writes `artifacts/<category>_<demo>.mp4` (H.264, same size and frame rate as the recording) and `artifacts/<category>_<demo>.gif`. The demo file follows the same convention as for `dev_demo_bench.py`, whose loader it reuses.

Full guide: [`source/demo_video.md`](../source/demo_video.md).

Things to know:

- **`ffmpeg` is required** (with `libx264`), and a monospace font on the system (`--font` to choose it). No Python dependency is added: the frames are drawn with Pillow.
- **20 FPS, simulated time**: frame *N* is at scene time `N / fps`, so the clip plays at the right speed however long a frame takes to render.
- **The picture is `--resolution` cells of `--cell` pixels** (default `120x40` columns x rows of `8x16` pixels, so 960x640; `--resolution 200x85` gives 1600x1360). Nothing is scaled.
- **Widgets a view lays over its picture** (footer, rendering switch) are hidden; `--overlays` keeps them.
- A lossless master (`artifacts/<name>.master.mkv`) is written first and both files are made from it; `--keep-master` keeps it.
- The GIF is much larger than the MP4 (a few MB against a few hundred KB for 10 seconds). `--gif-fps 10` and `--gif-width 640` reduce it.

## `dev_tt3de_screenshot.py`

Headless SVG snapshot using Textual’s **`run_test`** / **`export_screenshot`**.

**Default behavior:** a **single SVG** that shows **two** TT3DE-style panels in one terminal: taxi car model | city block (`screenshot_apps.dual_panel:DualPanelDemoApp`). Default `--width` 200, `--height` 56.

```text
uv run python scripts/dev_tt3de_screenshot.py -o artifacts/dual_panel.svg --height 30
```

To check a demo without a terminal, capture it at a chosen moment of its animation with `--time` (guide: [`source/demo_preview.md`](../source/demo_preview.md)):

```text
uv run python scripts/dev_tt3de_screenshot.py -o artifacts/planet.svg --app demos/3d/ttsl_planet.py:PlanetApp --width 120 --height 40 --time 9
```

Committed SVG shown in Sphinx lives at [`source/_static/screenshots/dual_panel.svg`](../source/_static/screenshots/dual_panel.svg); refresh whenever you edit `dual_panel` or related widgets.

**Recommended shortcuts** (skip `uv sync` / maturin reinstall churn):

```text
make regen-doc-screenshot
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts/regen_doc_screenshot.ps1
```

```bash
bash scripts/regen_doc_screenshot.sh
```

Equivalent one-liner (repo root):

```text
uv run --no-sync python scripts/dev_tt3de_screenshot.py ^
  -o source/_static/screenshots/dual_panel.svg --width 200 --height 56
```

Optional: `uv run --no-sync python scripts/dev_regen_doc_screenshot.py` runs the same capture with `COLORTERM` set for truecolor-friendly exports.

### Packaged examples (`screenshot_apps/`)

Custom `TT3DViewStandAlone` scenes should call **`screenshot_apps.canvas_bg.seed_material0_void`** (or equivalently define **material slot 0** as a black / space glyph) before adding visible materials. The engine ties cleared depth samples to **`material_id == 0`**; otherwise the **first** `add_static` (often red **`R`**) floods the canvas.

Individual apps (use with `--app` when you want **one** scene per run):

| `--app` | Description |
|---------|-------------|
| `screenshot_apps.dual_panel:DualPanelDemoApp` | **Default** — two side-by-side columns (taxi + city block) |
| `screenshot_apps.red_triangle:TexturedCubeDemoApp` | Textured cube (OBJ + BMP) |
| `screenshot_apps.multi_triangle:TaxiModelDemoApp` | Taxi car 3D model |
| `screenshot_apps.city_scene:CityBlockDemoApp` | City block, top-down |
| `screenshot_apps.with_header:CubeHeaderDemoApp` | Textured cube + `Header` |

### Choosing any App: `--app`

Format: **`LEFT:CLASS`** (`rpartition(":")` — safe for absolute Windows paths to `.py` files).

1. **Dotted module:** `screenshot_apps.red_triangle:TexturedCubeDemoApp`
   The directory [`scripts/`](.) is placed on `sys.path` automatically so **`screenshot_apps`** imports.

2. **Python file path:** `demos/3d/triangle_test.py:Demo3dView`
   Resolved relative to current working directory after **`--chdir`**. Many demos need **`models/*.bmp`** and repo-root **`--chdir`**.

### `--delay`

Extra wait in seconds after paint stabilization before **`export_screenshot`**.

### Other flags

- **`--title`**: title string passed to `export_screenshot` (default `tt3de_dev_screenshot`).
- **`--width` / `--height`**: synthetic terminal size (defaults **200 × 56** for the dual-panel app).

### Release artifact check

Build with `uv build`, open the `.whl` as a ZIP, read `*.dist-info/RECORD`: only installable `tt3de` paths should appear (no `scripts/` payload for end users).
