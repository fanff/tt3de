# Previewing a demo without a terminal

`scripts/dev_tt3de_screenshot.py` runs a Textual app in a headless terminal and
saves what it would display as an SVG file. Use it when you cannot look at a
real terminal: over SSH, in CI, or when a script or an AI agent has to check
its own result. It is also the quickest way to compare two versions of a scene
at exactly the same moment.

The script is a development helper. It lives under `scripts/` and is not part
of the published wheel.

## Capturing one frame

From the repository root:

```bash
uv run python scripts/dev_tt3de_screenshot.py -o artifacts/planet.svg \
    --app demos/3d/ttsl_planet.py:PlanetApp --width 120 --height 40 --time 9
```

`--app` takes `path/to/file.py:AppClass` (or `module:AppClass`). The class is
the Textual `App` of the demo, not the view.

| Option | Meaning |
|--------|---------|
| `-o PATH` | SVG file to write (required). |
| `--app REF` | App to capture, as `file.py:Class` or `module:Class`. |
| `--width N`, `--height N` | Size of the headless terminal, in columns and rows (default `200` x `56`). |
| `--time S` | Freeze the scene clock at `S` seconds. |
| `--delay S` | Real seconds to wait before the capture (default `0`). |
| `--press KEY` | Key to press before the capture; repeat it for several. `--press m` shows the single rendering of a demo with a rendering switch. |
| `--title TEXT` | Title drawn in the window frame of the SVG. |

## Where to put the files: `artifacts/`

Write captures, converted images and any other temporary file to the
`artifacts/` folder at the repository root, as the examples on this page do.
Git ignores that folder: nothing in it is committed, and you can delete it at
any time. The script creates it when it is missing.

This is the place to iterate on a scene: capture, look, change the code,
capture again, and keep the earlier files next to the new ones to compare.

## Choosing the moment: `--time`

Without `--time` the capture shows the first frames of the animation.

With `--time 9`, `time_since_start()` returns `9.0` for every frame, so the
scene is drawn as it looks 9 seconds in. Two captures with the same `--time`
and size give the same file, which makes before/after comparisons reliable.

This works for scenes that read time through `self.time_since_start()`. A demo
that calls `time.time()` itself, or that accumulates `delta_time` in
`update_step`, is not frozen: use `--delay` to let it run for a while instead.

To check an animation, capture several moments:

```bash
for t in 0 4 9 20; do
    uv run python scripts/dev_tt3de_screenshot.py -o artifacts/planet_$t.svg \
        --app demos/3d/ttsl_planet.py:PlanetApp --width 120 --height 40 --time $t
done
```

## Looking at the result

An SVG opens in any web browser. To get a PNG, for a tool that only reads
bitmaps, convert it with whatever is installed:

```bash
qlmanage -t -s 1600 -o artifacts artifacts/planet.svg   # macOS, writes planet.svg.png
rsvg-convert -w 1600 artifacts/planet.svg -o artifacts/planet.png
inkscape artifacts/planet.svg --export-type=png
```

## What to look for

- **The capture stops with `WaitForScreenTimeout`**: the scene failed while
  drawing its first frame, most often because it has more nodes than
  `transform_buffer_size` (see *Buffer sizes* in
  [High Level API](high_level_api.rst)).
- **Glyph points sit in black boxes**: see *Glyph points over a shaded
  background* in [High Level API](high_level_api.rst).
- **Nothing drawn, or parts missing**: check the camera position and
  `dist_min`, then the buffer sizes (see *Buffer sizes* in
  [High Level API](high_level_api.rst)); two of the buffers drop content
  without an error.
- **A mesh is invisible from one side**: triangles are one-sided (see
  *Culling, winding, and normals* in [High Level API](high_level_api.rst)).
- **The lit side is the wrong one**: negate `tt_Normal` in the shader.
- **Colors look banded**: the capture is forced to 24-bit color; a real
  terminal may have fewer colors.

The capture does not measure speed. For frame times, use
[the benchmark](demo_benchmark.md).

For a clip instead of one frame, as an MP4 and a GIF, use
[the recorder](demo_video.md).
