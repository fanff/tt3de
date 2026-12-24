# Recording a demo as a video and a GIF

`scripts/dev_demo_video.py` runs one demo without displaying it and writes two
files:

- an **MP4 video** (H.264), small and readable by every browser and player;
- a **GIF**, for pages that cannot show a video (a README, an issue, a chat).

The picture is the view alone: no window frame, no title bar, no header. Use it
to show a demo in the documentation or on a web page.

The script is a development helper. It lives under `scripts/` and is not part
of the published wheel.

## What you need

- [`ffmpeg`](https://ffmpeg.org/) on `PATH`, built with `libx264` (the builds
  from `brew`, `apt` and `winget` have it).
- A monospace font on the system. The script takes the first one it finds among
  JetBrains Mono, Menlo, DejaVu Sans Mono, Consolas, Liberation Mono and
  Courier New; `--font` chooses another.
- Pillow, which is already a development dependency.

## Running it

From the repository root:

```bash
uv run python scripts/dev_demo_video.py demos/3d/ttsl_planet.py
uv run python scripts/dev_demo_video.py 3d/neon_drive --seconds 12 --resolution 200x85
uv run python scripts/dev_demo_video.py 2d/lava_lamp --press space --press 4:g
uv run python scripts/dev_demo_video.py 3d/cryptex --overlays --out-dir source/_static/videos
```

The demo can be given as `demos/3d/name.py`, `3d/name.py` or `3d/name`. It is
loaded the same way the `demos/all.py` launcher and
[the benchmark](demo_benchmark.md) do: the file defines exactly one
`TT3DViewStandAlone` subclass, or a `build_demo_widget()` function.

The first example writes `artifacts/3d_ttsl_planet.mp4` and
`artifacts/3d_ttsl_planet.gif`, and prints their size.

| Option | Meaning |
|--------|---------|
| `--out-dir DIR` | Folder for the two files (default `artifacts/`). |
| `--name NAME` | File name without extension (default: folder and name of the demo, as in `3d_ttsl_planet`). |
| `--resolution COLSxROWS` | Resolution the demo is rendered at: columns x rows of the headless terminal, as in `200x85` (default `120x40`). `--size` is the same option. |
| `--cell WxH` | Pixels of one cell (default `8x16`). |
| `--fps N` | Frames per second (default `20`). |
| `--seconds S` | Length of the recording, in seconds of scene time (default `10`). |
| `--start S` | Scene time at which the recording begins (default `0`). |
| `--press [S:]KEY` | Key to press, at scene time `S` or at the first recorded frame; repeat it for several. |
| `--overlays` | Keep the widgets a view lays over its picture (see below). |
| `--view ClassName` | View class to run when the file defines several. |
| `--font FONT` | Font file: a path, or a file name in a system font folder. |
| `--crf N` | Quality of the MP4, `0` to `51`; higher is smaller (default `20`). |
| `--gif-fps N` | Frame rate of the GIF (default: the same as the video). |
| `--gif-width PX` | Width of the GIF, the height follows (default: the same as the video). |
| `--gif-colors N` | Colors of the GIF palette, `2` to `256` (default `256`). |
| `--gif-dither MODE` | `none` (default), `bayer`, `sierra2_4a` or `floyd_steinberg`. |
| `--keep-master` | Keep the lossless master video (see below). |

## How it works

1. **Recording.** The demo is mounted alone in a headless Textual terminal of
   `--resolution` cells. The script calls the hooks of the view and the render
   context directly, one frame after the other, then asks Textual for the
   content of the screen and draws it as a picture: each cell is a rectangle of
   `--cell` pixels with its two colors and its character.
2. **Master.** The pictures are sent to `ffmpeg`, which stores them without any
   loss in `artifacts/<name>.master.mkv` (FFV1 codec).
3. **MP4.** The master is compressed with H.264 at the same size and frame
   rate. The settings (High profile, 4:2:0 pixels, no audio, index at the start
   of the file) are the ones every browser, phone and player decodes.
4. **GIF.** The master is converted to a GIF that loops forever, with one
   palette of 256 colors computed for the whole clip.

The master is deleted at the end unless you pass `--keep-master`. Keep it to
try other settings with `ffmpeg` without recording the demo again.

## Size of the picture

The picture is `columns x cell width` by `rows x cell height` pixels: the
defaults give 120 x 8 = 960 by 40 x 16 = 640 pixels. Nothing is scaled, so the
edges of the cells stay sharp.

- For a larger or smaller picture of the same scene, change `--cell` (`10x20`,
  `6x12`). Keep the height at twice the width, which is the shape of a cell in
  most terminals.
- For more or less detail in the scene, change `--resolution`: `200x85` gives
  200 columns and 85 rows, so 1600 by 1360 pixels with the default cell.

H.264 needs an even width and height. If `columns x cell width` or
`rows x cell height` is odd, the MP4 gets one black line of padding on that
side; the GIF does not.

## Time is simulated

Frame *N* is always at scene time `N / fps`, as in
[the benchmark](demo_benchmark.md). The video plays at the right speed even
when the demo renders slower than `--fps`, and two runs give the same pictures
for a scene that depends only on its clock.

This covers `self.time_since_start()`, the `delta_time` given to `update_step`
and clock functions the demo imported by name (`from time import time`). A demo
that calls `time.time()` through the module still sees the real clock.

`--start 5` begins the recording 5 seconds into the scene. The first 5 seconds
are still computed, frame by frame, because many scenes build their state as
they run; they are just not drawn.

## Keys

`--press` sends a key to the view, with the key names of Textual (`space`,
`left`, `g`, `tab`...):

```bash
uv run python scripts/dev_demo_video.py 2d/pipes --press g --press 3:p
```

`--press g` presses `g` at the first recorded frame; `--press 3:p` presses `p`
at scene time 3 seconds. The mouse cannot be simulated: a scene that follows
the pointer is recorded as if nobody touched it.

## Widgets over the picture

Some views lay Textual widgets over their picture: a footer with the keys, or
the switch between single and double rendering of a `DualRenderingView`. They
are hidden by default, so the files show the scene and nothing else. Pass
`--overlays` to keep them, for example for a game whose footer explains the
keys.

Widgets that are *next to* the view, in a demo built by `build_demo_widget()`,
are always recorded.

## Making the files smaller

The MP4 is small: 0.2 to 1 MB for 10 seconds of most demos at the default
size, 2 MB when every cell changes at every frame. Raise `--crf` to make it
smaller; around `28` the characters start to blur.

A GIF is much larger, because it compresses each frame on its own, poorly: 2
to 5 MB for 10 seconds of most demos, and more than 25 MB when every cell
changes at every frame (`2d/glyph_rain.py`). In order of effect:

- record fewer seconds;
- `--gif-fps 10` halves the number of frames (a GIF counts time in hundredths
  of a second, so `10`, `20`, `25` and `50` are exact, other rates are
  rounded);
- `--gif-width 640` reduces the picture, at the cost of softer cell edges;
- `--gif-colors 64` helps a little for a scene with few colors.

`--gif-dither none` gives each cell the nearest color of the palette: cells
stay flat, as in a terminal, and the file is the smallest. The other modes mix
two colors inside a cell to follow a gradient more closely.

## Where to put the files

The default folder is `artifacts/`, which Git ignores: use it while you choose
the moment, the length and the size. For a file that the documentation shows,
pass `--out-dir` with a folder under `source/_static/` and commit the result.

## What to look for

- **`ffmpeg not found`**, or an error naming `libx264`: install a complete
  `ffmpeg` build.
- **`No monospace font found`**: pass `--font` with the path of a `.ttf`,
  `.otf` or `.ttc` file.
- **A character is drawn as an empty box**: none of the fonts the script found
  has it. Pass `--font` with a font that does.
- **The colors of the MP4 are slightly different**: H.264 stores color at half
  the resolution, so a thin colored character on a dark cell loses a little
  saturation. The GIF and the master keep the exact colors (the GIF within its
  256).
- **Bold, italic and underline are not drawn** in the text of Textual widgets.
  The picture of a view is not affected: its cells have no such attribute.
- **The scene does not move**: it reads the real clock through `time.time()`.
  See *Time is simulated* above.

To look at one moment instead of a clip, use
[the screenshot tool](demo_preview.md); for frame times,
[the benchmark](demo_benchmark.md).
