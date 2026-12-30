# -*- coding: utf-8 -*-
"""
Dev-only helper: record one demo as a compressed video and a GIF, without displaying it.

The demo is loaded the same way ``demos/all.py`` does (exactly one
``TT3DViewStandAlone`` subclass in the file, or a ``build_demo_widget``
factory) and mounted alone in a headless Textual terminal: no header, no window
frame, and by default none of the widgets a view lays over its picture. It is
then driven frame by frame with a simulated clock, and each frame of the
terminal is drawn as a picture, one rectangle of pixels per cell.

Three steps, the last two done by ``ffmpeg``:

1. the frames are stored in a lossless master video (in ``artifacts/``);
2. the master is compressed to an H.264 ``.mp4`` (same size and frame rate),
   which every browser and player can read;
3. the master is converted to a ``.gif`` for pages that cannot show a video.

Examples (repo root):

    uv run python scripts/dev_demo_video.py demos/3d/ttsl_planet.py
    uv run python scripts/dev_demo_video.py 3d/neon_drive --seconds 12 --resolution 200x85
    uv run python scripts/dev_demo_video.py 2d/lava_lamp --press space --press 4:g
    uv run python scripts/dev_demo_video.py 3d/cryptex --overlays --out-dir source/_static/videos

Needs ``ffmpeg`` (with ``libx264``) on ``PATH`` and Pillow (a dev dependency).

This file lives under scripts/ — it is NOT installed via the published wheel.
"""

from __future__ import annotations

import argparse
import asyncio
import math
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from PIL import Image, ImageDraw, ImageFont
from rich.cells import cell_len
from rich.style import Style
from textual.strip import Strip

# Demo loading and the simulated clock are shared with the benchmark.
from dev_demo_bench import (
    REPO_ROOT,
    BenchHostApp,
    LoadedDemo,
    SimClock,
    load_demo,
    parse_size,
    resolve_demo_path,
    simulated_time,
)
from tt3de.textual_standalone import TT3DViewStandAlone


RGB = tuple[int, int, int]

# Colors of a cell whose style gives none (Textual normally sets both).
DEFAULT_FRONT: RGB = (224, 224, 224)
DEFAULT_BACK: RGB = (0, 0, 0)

# Monospace fonts tried in order when --font is not given. Pillow looks for
# these file names in the font folders of the system.
MONOSPACE_FONTS = (
    "JetBrainsMono-Regular.ttf",
    "Menlo.ttc",
    "DejaVuSansMono.ttf",
    "consola.ttf",
    "LiberationMono-Regular.ttf",
    "cour.ttf",
)
# Tried, after the monospace fonts, for a character the main font does not have.
SYMBOL_FONTS = (
    "Apple Symbols.ttf",
    "seguisym.ttf",
    "DejaVuSans.ttf",
    "Arial Unicode.ttf",
)
# Characters are drawn this many times larger, then reduced to the cell.
SUPERSAMPLING = 4


# --------------------------------------------------------------------------
# Glyphs: one mask per character, the size of a cell
# --------------------------------------------------------------------------

# Quadrants set by U+2596..U+259F, as (upper left, upper right, lower left, lower right).
_QUADRANTS = {
    0x2596: (0, 0, 1, 0),
    0x2597: (0, 0, 0, 1),
    0x2598: (1, 0, 0, 0),
    0x2599: (1, 0, 1, 1),
    0x259A: (1, 0, 0, 1),
    0x259B: (1, 1, 1, 0),
    0x259C: (1, 1, 0, 1),
    0x259D: (0, 1, 0, 0),
    0x259E: (0, 1, 1, 0),
    0x259F: (0, 1, 1, 1),
}
_SHADES = {0x2591: 64, 0x2592: 128, 0x2593: 191}


def block_element_mask(code: int, w: int, h: int) -> Image.Image | None:
    """
    Mask of a block element (U+2580..U+259F), or None for another character.

    These are drawn as exact rectangles instead of read from the font: two
    cells then meet without a seam, which a ``▀`` picture depends on.
    """
    if not 0x2580 <= code <= 0x259F:
        return None
    mask = Image.new("L", (w, h), 0)
    if code in _SHADES:
        mask.paste(_SHADES[code], (0, 0, w, h))
        return mask
    half_w, half_h = w // 2, h // 2
    boxes: list[tuple[int, int, int, int]] = []
    if code == 0x2580:  # upper half
        boxes.append((0, 0, w, half_h))
    elif 0x2581 <= code <= 0x2588:  # lower 1/8 .. 8/8
        boxes.append((0, h - round(h * (code - 0x2580) / 8), w, h))
    elif 0x2589 <= code <= 0x258F:  # left 7/8 .. 1/8
        boxes.append((0, 0, round(w * (0x2590 - code) / 8), h))
    elif code == 0x2590:  # right half
        boxes.append((half_w, 0, w, h))
    elif code == 0x2594:  # upper 1/8
        boxes.append((0, 0, w, max(1, round(h / 8))))
    elif code == 0x2595:  # right 1/8
        boxes.append((w - max(1, round(w / 8)), 0, w, h))
    else:
        ul, ur, ll, lr = _QUADRANTS[code]
        if ul:
            boxes.append((0, 0, half_w, half_h))
        if ur:
            boxes.append((half_w, 0, w, half_h))
        if ll:
            boxes.append((0, half_h, half_w, h))
        if lr:
            boxes.append((half_w, half_h, w, h))
    for box in boxes:
        if box[2] > box[0] and box[3] > box[1]:
            mask.paste(255, box)
    return mask


class _Face:
    """One font, loaded at the size where its line height is the (enlarged) cell."""

    def __init__(self, path: str, line_height: int) -> None:
        probe = ImageFont.truetype(path, 100)
        ascent, descent = probe.getmetrics()
        self.font = ImageFont.truetype(path, 100 * line_height / (ascent + descent))
        self.height = sum(self.font.getmetrics())
        self.path = str(getattr(self.font, "path", path))
        # What the font draws for a character it does not have.
        self._missing = self.draw("\U0010ffff").tobytes()

    def draw(self, char: str) -> Image.Image:
        width = max(1, round(self.font.getlength(char)))
        image = Image.new("L", (width, self.height), 0)
        ImageDraw.Draw(image).text((0, 0), char, font=self.font, fill=255)
        return image

    def glyph(self, char: str) -> Image.Image | None:
        image = self.draw(char)
        return None if image.tobytes() == self._missing else image


class GlyphAtlas:
    """Masks of the characters, ``cell_w`` x ``cell_h`` pixels, built on demand."""

    def __init__(self, cell_w: int, cell_h: int, font: str | None = None) -> None:
        self.cell_w = cell_w
        self.cell_h = cell_h
        line_height = cell_h * SUPERSAMPLING
        self.faces: list[_Face] = []
        names = ((font,) if font else MONOSPACE_FONTS) + SYMBOL_FONTS
        for name in names:
            try:
                self.faces.append(_Face(name, line_height))
            except OSError:
                if name == font:
                    raise SystemExit(f"--font: cannot load {font!r}") from None
        if not self.faces or (not font and self.faces[0].path.endswith(SYMBOL_FONTS)):
            raise SystemExit(
                "No monospace font found (tried "
                + ", ".join(MONOSPACE_FONTS)
                + "). Give one with --font PATH."
            )
        self._masks: dict[tuple[str, int], Image.Image] = {}

    @property
    def font_path(self) -> str:
        return self.faces[0].path

    def mask(self, char: str, span: int = 1) -> Image.Image:
        """Mask of ``char`` over ``span`` cells (2 for a wide character)."""
        key = (char, span)
        mask = self._masks.get(key)
        if mask is None:
            mask = self._masks[key] = self._build(char, span)
        return mask

    def _build(self, char: str, span: int) -> Image.Image:
        size = (self.cell_w * span, self.cell_h)
        if span == 1 and len(char) == 1:
            block = block_element_mask(ord(char), *size)
            if block is not None:
                return block
        for face in self.faces:
            glyph = face.glyph(char)
            if glyph is not None:
                break
        else:
            glyph = self.faces[0].draw(char)
        # The box "advance x line height" of the font becomes the cell, so
        # box-drawing characters reach the edges of the cell as the font intends.
        return glyph.resize(size, Image.Resampling.LANCZOS)


# --------------------------------------------------------------------------
# Painting one frame of the terminal
# --------------------------------------------------------------------------


class FramePainter:
    """Draws the strips of a Textual screen as an RGB picture."""

    MAX_ROW_MASKS = 2048

    def __init__(self, cols: int, rows: int, atlas: GlyphAtlas) -> None:
        self.cols = cols
        self.rows = rows
        self.atlas = atlas
        self.size = (cols * atlas.cell_w, rows * atlas.cell_h)
        self._colors: dict[Style, tuple[bytes, bytes]] = {}
        # Row of characters -> its mask. Rows repeat a lot (a "▀" picture has
        # one single row of characters), so this saves most of the drawing.
        self._row_masks: dict[str, Image.Image] = {}
        self._blank_row = Image.new("L", (self.size[0], atlas.cell_h), 0)
        self._last_key: tuple | None = None
        self._last_frame = b""

    def _style_colors(self, style: Style | None) -> tuple[bytes, bytes]:
        front, back = DEFAULT_FRONT, DEFAULT_BACK
        if style is not None:
            if style.color is not None and not style.color.is_default:
                front = tuple(style.color.get_truecolor())
            if style.bgcolor is not None and not style.bgcolor.is_default:
                back = tuple(style.bgcolor.get_truecolor(foreground=False))
            if style.reverse:
                front, back = back, front
            if style.dim:
                front = tuple((f + b) // 2 for f, b in zip(front, back))
        return bytes(front), bytes(back)

    def _row_mask(self, text: str) -> Image.Image:
        if not text.strip(" "):
            return self._blank_row
        mask = self._row_masks.get(text)
        if mask is not None:
            return mask
        atlas = self.atlas
        mask = self._blank_row.copy()
        col = 0
        for char in text:
            span = 1 if char.isascii() else cell_len(char)
            if span and char != " " and col < self.cols:
                mask.paste(atlas.mask(char, span), (col * atlas.cell_w, 0))
            col += span
        if len(self._row_masks) >= self.MAX_ROW_MASKS:
            self._row_masks.clear()
        self._row_masks[text] = mask
        return mask

    def paint(self, strips: list[Strip]) -> bytes:
        """RGB24 bytes of the frame, ``self.size`` pixels."""
        cols, rows = self.cols, self.rows
        get_colors = self._colors.get
        fronts: list[bytes] = []
        backs: list[bytes] = []
        texts: list[str] = []
        row_bytes = cols * 3
        for strip in strips[:rows]:
            front_row: list[bytes] = []
            back_row: list[bytes] = []
            text_row: list[str] = []
            for text, style, control in strip:
                if control or not text:
                    continue
                colors = get_colors(style)
                if colors is None:
                    if len(self._colors) >= 65536:
                        self._colors.clear()
                    colors = self._colors[style] = self._style_colors(style)
                width = len(text) if text.isascii() else cell_len(text)
                front_row.append(colors[0] * width)
                back_row.append(colors[1] * width)
                text_row.append(text)
            # A row shorter or longer than the screen is padded or cut.
            pad = bytes(DEFAULT_BACK) * cols
            fronts.append((b"".join(front_row) + pad)[:row_bytes])
            backs.append((b"".join(back_row) + pad)[:row_bytes])
            texts.append("".join(text_row))
        for _ in range(rows - len(texts)):
            fronts.append(bytes(DEFAULT_BACK) * cols)
            backs.append(bytes(DEFAULT_BACK) * cols)
            texts.append("")

        front_bytes, back_bytes = b"".join(fronts), b"".join(backs)
        key = (front_bytes, back_bytes, texts)
        if key == self._last_key:
            return self._last_frame

        nearest = Image.Resampling.NEAREST
        grid = (cols, rows)
        front = Image.frombytes("RGB", grid, front_bytes).resize(self.size, nearest)
        back = Image.frombytes("RGB", grid, back_bytes).resize(self.size, nearest)
        mask = Image.new("L", self.size, 0)
        cell_h = self.atlas.cell_h
        for row, text in enumerate(texts):
            row_mask = self._row_mask(text)
            if row_mask is not self._blank_row:
                mask.paste(row_mask, (0, row * cell_h))
        frame = Image.composite(front, back, mask).tobytes()
        self._last_key, self._last_frame = key, frame
        return frame


# --------------------------------------------------------------------------
# ffmpeg: master, compressed video, GIF
# --------------------------------------------------------------------------


def find_ffmpeg() -> str:
    path = shutil.which("ffmpeg")
    if path is None:
        raise SystemExit(
            "ffmpeg not found on PATH. Install it (brew install ffmpeg, "
            "apt install ffmpeg, winget install ffmpeg) and run again."
        )
    return path


def run_ffmpeg(ffmpeg: str, args: list[str], what: str) -> None:
    done = subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *args],
        stdin=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    if done.returncode != 0:
        raise SystemExit(f"ffmpeg failed while writing {what}:\n{done.stderr.strip()}")


class MasterWriter:
    """Lossless master video (FFV1 in Matroska), fed with raw RGB frames."""

    def __init__(self, ffmpeg: str, path: Path, size: tuple[int, int], fps: int):
        self.path = path
        self._errors = tempfile.TemporaryFile()
        command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
        command += ["-f", "rawvideo", "-pix_fmt", "rgb24"]
        command += ["-video_size", f"{size[0]}x{size[1]}", "-framerate", str(fps)]
        command += ["-i", "pipe:0", "-an", "-c:v", "ffv1", "-level", "3"]
        command += ["-pix_fmt", "bgr0", str(path)]
        self._process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stderr=self._errors
        )

    def _fail(self) -> None:
        self._process.wait()
        self._errors.seek(0)
        message = self._errors.read().decode(errors="replace").strip()
        raise SystemExit(f"ffmpeg failed while writing the master video:\n{message}")

    def write(self, frame: bytes) -> None:
        assert self._process.stdin is not None
        try:
            self._process.stdin.write(frame)
        except (BrokenPipeError, OSError):
            self._fail()

    def close(self) -> None:
        assert self._process.stdin is not None
        try:
            self._process.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        if self._process.wait() != 0:
            self._fail()
        self._errors.close()

    def abort(self) -> None:
        if self._process.poll() is None:
            self._process.kill()
            self._process.wait()
        self._errors.close()


def write_mp4(ffmpeg: str, master: Path, output: Path, crf: int) -> None:
    """
    H.264 video of the same size and frame rate as the master.

    High profile, 4:2:0, no audio, index at the start of the file: the settings
    every browser, phone and player decodes. H.264 needs even sides, so an odd
    one gets a line of padding.
    """
    filters = (
        "pad=ceil(iw/2)*2:ceil(ih/2)*2,"
        "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p"
    )
    args = ["-i", str(master), "-an", "-vf", filters]
    args += ["-c:v", "libx264", "-preset", "veryslow", "-crf", str(crf)]
    args += ["-profile:v", "high", "-pix_fmt", "yuv420p"]
    args += ["-colorspace", "bt709", "-color_primaries", "bt709"]
    args += ["-color_trc", "bt709", "-color_range", "tv"]
    args += ["-movflags", "+faststart", str(output)]
    run_ffmpeg(ffmpeg, args, str(output))


def write_gif(
    ffmpeg: str,
    master: Path,
    output: Path,
    fps: int | None,
    width: int | None,
    colors: int,
    dither: str,
) -> None:
    """GIF that loops forever, with one palette computed for the whole clip."""
    steps = []
    if fps is not None:
        steps.append(f"fps={fps}")
    if width is not None:
        steps.append(f"scale={width}:-1:flags=lanczos")
    steps.append("split[a][b]")
    chain = ",".join(steps)
    # "none" keeps a cell one flat color, as in a terminal, and gives the
    # smallest file; the others trade that for smoother gradients.
    use = "paletteuse=diff_mode=rectangle:dither=" + (
        "bayer:bayer_scale=5" if dither == "bayer" else dither
    )
    graph = f"{chain};[a]palettegen=max_colors={colors}:stats_mode=diff[p];[b][p]{use}"
    args = ["-i", str(master), "-filter_complex", graph, "-loop", "0", str(output)]
    run_ffmpeg(ffmpeg, args, str(output))


# --------------------------------------------------------------------------
# Recording
# --------------------------------------------------------------------------


@dataclass
class KeyPress:
    time: float
    key: str


def parse_press(text: str) -> KeyPress:
    """``KEY`` (pressed at the first recorded frame) or ``SECONDS:KEY``."""
    moment, sep, key = text.partition(":")
    if not sep:
        return KeyPress(-1.0, text)
    try:
        return KeyPress(float(moment), key)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"expected KEY or SECONDS:KEY, got {text!r}"
        ) from None


@dataclass
class Recording:
    views: list[str]
    frames: int
    fps: int
    pixel_size: tuple[int, int]
    wall_seconds: float


def step_view(view: TT3DViewStandAlone, dt: float) -> None:
    """One frame of a view, as ``TT3DViewStandAlone.update_frame`` runs it."""
    view.update_step(dt)
    view.before_render_step()
    view.rc.clear_canvas()
    view.rc.render(view.camera)
    view.post_render_step()
    view.frame_idx += 1


async def record(
    demo: LoadedDemo,
    size: tuple[int, int],
    fps: int,
    start: float,
    seconds: float,
    presses: list[KeyPress],
    overlays: bool,
    atlas: GlyphAtlas,
    writer: MasterWriter,
    progress: bool,
) -> Recording:
    app = BenchHostApp(demo.factory)
    painter = FramePainter(size[0], size[1], atlas)
    async with app.run_test(size=size, tooltips=False) as pilot:
        # Composite demos mount their views from on_mount, so give it a few turns.
        views: list[TT3DViewStandAlone] = []
        for _ in range(20):
            await pilot.pause()
            views = [
                view
                for view in app.query(TT3DViewStandAlone)
                if view.size.width > 1 and view.size.height > 1
            ]
            if views:
                break
        if not views:
            raise SystemExit(
                f"{demo.label}: no laid-out TT3DViewStandAlone found at {size[0]}x{size[1]}."
            )
        for view in views:
            # The recorder draws the frames itself: stop the timer, and tell
            # render_lines (which compares with the real clock) to only export.
            view.auto_refresh = None
            view.last_frame_time = math.inf
            if not overlays:
                for child in view.children:
                    child.display = False
        views[0].focus()
        await pilot.pause()

        dt = 1.0 / fps
        skipped = round(start * fps)
        count = max(1, round(seconds * fps))
        pending = sorted(
            (KeyPress(start if p.time < 0 else p.time, p.key) for p in presses),
            key=lambda p: p.time,
        )
        clock = SimClock()
        t0 = perf_counter()
        with ExitStack() as stack:
            for view in views:
                stack.enter_context(simulated_time(demo.module, view, clock))
            for i in range(skipped + count):
                clock.t = i * dt
                while pending and pending[0].time <= clock.t + 1e-9:
                    await pilot.press(pending.pop(0).key)
                for view in views:
                    step_view(view, dt)
                # Let Textual handle what the frame posted (messages, the
                # refresh of a footer or a label), as between two real frames.
                await pilot.pause()
                if i < skipped:
                    continue
                writer.write(painter.paint(app.screen._compositor.render_strips()))
                if progress and (i % 10 == 0 or i == skipped + count - 1):
                    print(
                        f"\r  frame {i - skipped + 1}/{count}",
                        end="",
                        file=sys.stderr,
                        flush=True,
                    )
        if progress:
            print("\r" + " " * 30 + "\r", end="", file=sys.stderr, flush=True)
        if pending:
            late = ", ".join(f"{p.time:g}:{p.key}" for p in pending)
            print(f"warning: never pressed, after the end: {late}", file=sys.stderr)
        return Recording(
            views=[type(view).__name__ for view in views],
            frames=count,
            fps=fps,
            pixel_size=painter.size,
            wall_seconds=perf_counter() - t0,
        )


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def parse_cell(text: str) -> tuple[int, int]:
    try:
        w, h = (int(part) for part in text.lower().split("x"))
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected WxH, got {text!r}") from None
    if w < 2 or h < 4:
        raise argparse.ArgumentTypeError("a cell must be at least 2x4 pixels")
    return w, h


def human_size(path: Path) -> str:
    size = path.stat().st_size
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / 1024 / 1024:.1f} MB"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Record a TT3DE demo, headless, as an MP4 and a GIF. Dev-only tool.",
    )
    parser.add_argument(
        "demo",
        help="Demo file: demos/3d/lantern_lake.py, 3d/lantern_lake.py or 3d/lantern_lake.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=REPO_ROOT / "artifacts",
        help="Folder for the two files (default: artifacts/ at the repo root).",
    )
    parser.add_argument(
        "--name",
        help="File name without extension (default: the demo's, as in 3d_lantern_lake).",
    )
    parser.add_argument(
        "--resolution",
        "--size",
        dest="size",
        type=parse_size,
        default=(120, 40),
        metavar="COLSxROWS",
        help="Resolution the demo is rendered at: columns x rows of the headless "
        "terminal, as in 200x85 (default 120x40). --size is the same option.",
    )
    parser.add_argument(
        "--cell",
        type=parse_cell,
        default=(8, 16),
        metavar="WxH",
        help="Pixels of one cell (default 8x16, so 120x40 cells give 960x640).",
    )
    parser.add_argument(
        "--fps", type=int, default=20, help="Frames per second (default 20)."
    )
    parser.add_argument(
        "--seconds",
        type=float,
        default=10.0,
        help="Length of the recording, in seconds of scene time (default 10).",
    )
    parser.add_argument(
        "--start",
        type=float,
        default=0.0,
        help="Scene time at which the recording begins; the scene runs up to "
        "there without being recorded (default 0).",
    )
    parser.add_argument(
        "--press",
        type=parse_press,
        action="append",
        default=[],
        metavar="[SECONDS:]KEY",
        help="Key to press (Textual key name), at this scene time or at the "
        "first recorded frame; repeat for several.",
    )
    parser.add_argument(
        "--view",
        help="TT3DViewStandAlone class to run when the file defines several.",
    )
    parser.add_argument(
        "--overlays",
        action="store_true",
        help="Keep the widgets a view lays over its picture (footer, rendering "
        "switch); they are hidden by default.",
    )
    parser.add_argument(
        "--font",
        help="Font file (path, or file name in a system font folder). "
        "Default: the first monospace font found.",
    )
    parser.add_argument(
        "--crf",
        type=int,
        default=20,
        help="H.264 quality, 0 (lossless) to 51; higher is smaller (default 20).",
    )
    parser.add_argument(
        "--gif-fps",
        type=int,
        help="Frame rate of the GIF (default: the same as the video).",
    )
    parser.add_argument(
        "--gif-width",
        type=int,
        help="Width of the GIF in pixels, height in proportion (default: the same as the video).",
    )
    parser.add_argument(
        "--gif-colors",
        type=int,
        default=256,
        help="Colors of the GIF palette, 2 to 256 (default 256).",
    )
    parser.add_argument(
        "--gif-dither",
        choices=("none", "bayer", "sierra2_4a", "floyd_steinberg"),
        default="none",
        help="How the GIF approximates colors missing from its palette "
        "(default none: the nearest color, cells stay flat).",
    )
    parser.add_argument(
        "--keep-master",
        action="store_true",
        help="Keep the lossless master (artifacts/NAME.master.mkv) instead of deleting it.",
    )
    ns = parser.parse_args(argv)
    if ns.fps < 1:
        parser.error("--fps must be at least 1")
    if ns.seconds <= 0:
        parser.error("--seconds must be positive")
    if ns.start < 0:
        parser.error("--start cannot be negative")
    if not 0 <= ns.crf <= 51:
        parser.error("--crf must be between 0 and 51")
    if not 2 <= ns.gif_colors <= 256:
        parser.error("--gif-colors must be between 2 and 256")
    if ns.gif_fps is not None and ns.gif_fps < 1:
        parser.error("--gif-fps must be at least 1")
    if ns.gif_width is not None and ns.gif_width < 16:
        parser.error("--gif-width must be at least 16")

    ffmpeg = find_ffmpeg()
    demo_path = resolve_demo_path(ns.demo)
    out_dir = ns.out_dir.resolve()
    font = ns.font
    if font and Path(font).is_file():
        font = str(Path(font).resolve())
    os.chdir(REPO_ROOT)  # demos load models/ and other assets relative to the repo root
    # As on a truecolor terminal, however this script is started.
    os.environ["COLORTERM"] = "truecolor"
    os.environ.pop("NO_COLOR", None)

    atlas = GlyphAtlas(ns.cell[0], ns.cell[1], font)
    demo = load_demo(demo_path, ns.view)
    name = ns.name or f"{demo_path.parent.name}_{demo_path.stem}"
    out_dir.mkdir(parents=True, exist_ok=True)
    mp4, gif = out_dir / f"{name}.mp4", out_dir / f"{name}.gif"

    # The master is a scratch file: it goes to artifacts/ whatever --out-dir is.
    scratch = REPO_ROOT / "artifacts"
    scratch.mkdir(parents=True, exist_ok=True)
    master = scratch / f"{name}.master.mkv"
    pixel_size = (ns.size[0] * ns.cell[0], ns.size[1] * ns.cell[1])
    writer = MasterWriter(ffmpeg, master, pixel_size, ns.fps)
    try:
        try:
            recording = asyncio.run(
                record(
                    demo,
                    ns.size,
                    ns.fps,
                    ns.start,
                    ns.seconds,
                    ns.press,
                    ns.overlays,
                    atlas,
                    writer,
                    progress=sys.stderr.isatty(),
                )
            )
        except BaseException:
            writer.abort()
            raise
        writer.close()
        write_mp4(ffmpeg, master, mp4, ns.crf)
        write_gif(
            ffmpeg, master, gif, ns.gif_fps, ns.gif_width, ns.gif_colors, ns.gif_dither
        )
        master_note = f"{master} ({human_size(master)})" if ns.keep_master else None
    finally:
        if not ns.keep_master:
            master.unlink(missing_ok=True)

    w, h = recording.pixel_size
    print(
        f"{demo.label} · {', '.join(recording.views)} · {ns.size[0]}x{ns.size[1]} cells "
        f"of {ns.cell[0]}x{ns.cell[1]} px = {w}x{h} px"
    )
    print(
        f"recorded {recording.frames} frames at {recording.fps} FPS "
        f"({recording.frames / recording.fps:.1f} s, from scene time {ns.start:g} s) "
        f"in {recording.wall_seconds:.1f} s · font {Path(atlas.font_path).name}"
    )
    print(f"video   {mp4} ({human_size(mp4)})")
    print(f"gif     {gif} ({human_size(gif)})")
    if master_note:
        print(f"master  {master_note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
