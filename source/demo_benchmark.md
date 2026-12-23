# Benchmarking a demo

`scripts/dev_demo_bench.py` measures how long one demo takes to produce each
frame, without displaying anything. It is meant for whoever writes or tunes a
scene: it tells you how fast the scene is, which part of the frame is
expensive, and at which moment of the animation it gets slow.

The script is a development helper. It lives under `scripts/` and is not part
of the published wheel.

## Running it

From the repository root:

```bash
uv run python scripts/dev_demo_bench.py demos/3d/lantern_lake.py
uv run python scripts/dev_demo_bench.py 3d/lantern_lake --seconds 30
uv run python scripts/dev_demo_bench.py 3d/city_02 --size 80x24 --size 200x56
uv run python scripts/dev_demo_bench.py 3d/dust --frames 500 --json artifacts/dust.json
```

The demo can be given as `demos/3d/name.py`, `3d/name.py` or `3d/name`.

| Option | Meaning |
|--------|---------|
| `--size COLSxROWS` | Size of the headless terminal (default `120x40`). Repeat it to compare sizes. |
| `--frames N` | Number of measured frames. |
| `--seconds S` | Scene time to cover instead of a frame count (default 10 simulated seconds). |
| `--dt S` | Simulated seconds between two frames (default: the view's target frame time). |
| `--warmup N` | Frames run before measuring, not counted (default 10). |
| `--view ClassName` | View class to run when the file defines several. |
| `--single` | Measure single rendering, for a demo with a rendering switch (default: double). |
| `--top N` | How many of the slowest frames to list (default 5). |
| `--json PATH` | Also write the statistics and the raw per-frame samples to a JSON file. |

## What a demo must look like

The benchmark loads a demo the same way the `demos/all.py` launcher does. The
file must define either:

- exactly one `TT3DViewStandAlone` subclass, or
- a `build_demo_widget()` function returning a widget that contains the view.

No change to the demo is needed. The view is mounted in a headless Textual
terminal of the requested size, and the benchmark then calls its hooks and the
render context directly, one frame after the other.

## Reading the report

The report starts with the scene size (vertices, geometries, nodes, materials,
textures, lights, primitives drawn per frame) and the frame time summary:
median, mean, p99 and max, with the equivalent FPS, and how many frames exceed
the view's target FPS budget.

Then comes one row per phase, with its share of the total time and the mean,
standard deviation, minimum, quartiles (p25, p50, p75), p95, p99 and maximum in
milliseconds:

| Phase | What it covers |
|-------|----------------|
| `update_step` | The demo's `update_step` |
| `before_render` | The demo's `before_render_step` |
| `clear` | Clearing the canvas |
| `render` | The engine render, split into the stages below |
| `scene_sync` | Python walk of the node tree, pushing changed transforms |
| `primitives` | Vertex transform, clipping and primitive build |
| `raster_opaque`, `raster_transp` | Rasterization of the opaque and transparent passes |
| `shade_opaque`, `shade_transp` | Materials and shaders of the opaque and transparent passes |
| `render_other` | Camera matrices and light update |
| `post_render` | The demo's `post_render_step` |
| `to_textual` | Conversion of the canvas to Textual strips |
| `frame` | Sum of the phases above |

The report ends with:

- a **timeline**: frame time over scene time, to spot the heavy moments of the
  animation;
- the **slowest frames**, each with its scene time, the number of primitives
  drawn and its heaviest phase;
- **where the time goes**: the top phases, each with a short hint on what
  drives its cost;
- a **size comparison** when `--size` is given several times, to see how the
  cost grows with the number of cells.

As a rule of thumb, `primitives` grows with the triangle count, `raster_*` and
`shade_*` grow with the covered cells, and `clear` and `to_textual` grow with
the view size. `to_textual` also grows with the number of color changes along
the rows, and a higher `set_bit_size` color depth makes more of them. It is
measured as on a truecolor terminal, where each row is handed to Textual already
rendered. The transparent
shading pass runs on a single thread, unlike the opaque one.

## Limits

- **Time is simulated.** Frame *N* is always at scene time `N × dt`, so two
  runs show the same animation and a slow frame maps to a precise moment. This
  covers `self.time_since_start()` and clock functions imported by name
  (`from time import time`). A demo that calls `time.time()` through the module
  still reads the real clock.
- **Textual's compositor and the terminal write are not measured.** A real run
  costs more than the `frame` row; use the numbers to compare versions of a
  scene, not to predict the exact FPS in a terminal.
- **There is no user input.** Scenes that depend on mouse or keyboard events
  are measured in their initial state.
- Timings depend on the machine and on the build profile of the extension.
  Compare runs made on the same machine, ideally with
  `uv run maturin develop --uv --profile release`.
