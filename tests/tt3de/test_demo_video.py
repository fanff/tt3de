# -*- coding: utf-8 -*-
"""``scripts/dev_demo_video.py``: cells drawn as pixels, then the MP4 and the GIF."""

from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

import pytest
from rich.color import Color
from rich.segment import Segment
from rich.style import Style
from textual.strip import Strip

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "scripts"

RED, BLUE = (255, 0, 0), (0, 0, 255)


@pytest.fixture(scope="module")
def video():
    """The script, imported as a module (it imports its neighbor ``dev_demo_bench``)."""
    pytest.importorskip("PIL")
    name = "dev_demo_video"
    if name in sys.modules:
        return sys.modules[name]
    sys.path.insert(0, str(SCRIPTS))
    try:
        spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(SCRIPTS))
    return module


@pytest.fixture(scope="module")
def atlas(video):
    try:
        return video.GlyphAtlas(8, 16)
    except SystemExit as error:
        pytest.skip(str(error))


def _pixels(mask) -> list[list[int]]:
    w, h = mask.size
    data = mask.tobytes()
    return [list(data[row * w : (row + 1) * w]) for row in range(h)]


def test_block_elements_are_exact_rectangles(video):
    upper = _pixels(video.block_element_mask(ord("▀"), 8, 16))
    assert all(value == 255 for row in upper[:8] for value in row)
    assert all(value == 0 for row in upper[8:] for value in row)

    full = _pixels(video.block_element_mask(ord("█"), 8, 16))
    assert all(value == 255 for row in full for value in row)

    # "▙": every quadrant but the upper right one.
    corner = _pixels(video.block_element_mask(ord("▙"), 8, 16))
    assert corner[0][0] == corner[15][0] == corner[15][7] == 255
    assert corner[0][7] == corner[7][4] == 0

    eighth = _pixels(video.block_element_mask(ord("▁"), 8, 16))
    assert [row[0] for row in eighth] == [0] * 14 + [255] * 2

    left = _pixels(video.block_element_mask(ord("▎"), 8, 16))
    assert left[0] == [255, 255, 0, 0, 0, 0, 0, 0]

    assert video.block_element_mask(ord("A"), 8, 16) is None


def test_a_wide_character_covers_two_cells(atlas):
    assert atlas.mask("A").size == (8, 16)
    assert atlas.mask("界", 2).size == (16, 16)
    assert atlas.mask("A").getbbox() is not None


def test_paint_draws_each_cell_with_its_two_colors(video, atlas):
    painter = video.FramePainter(3, 2, atlas)
    assert painter.size == (24, 32)
    style = Style(color=Color.from_rgb(*RED), bgcolor=Color.from_rgb(*BLUE))
    strips = [
        Strip([Segment("▀ ", style), Segment("█", style)], 3),
        # Shorter than the screen, and reversed: padded with the default back color.
        Strip([Segment("█", style + Style(reverse=True))], 1),
    ]
    frame = painter.paint(strips)
    assert len(frame) == 24 * 32 * 3

    def pixel(x: int, y: int) -> tuple[int, ...]:
        start = (y * 24 + x) * 3
        return tuple(frame[start : start + 3])

    assert pixel(0, 0) == pixel(7, 7) == RED  # upper half of "▀"
    assert pixel(0, 8) == pixel(7, 15) == BLUE  # its lower half
    assert pixel(8, 0) == pixel(15, 15) == BLUE  # the space
    assert pixel(16, 0) == pixel(23, 15) == RED  # "█"
    assert pixel(0, 16) == pixel(7, 31) == BLUE  # reversed "█"
    assert pixel(8, 16) == pixel(23, 31) == video.DEFAULT_BACK
    # The same content again is not drawn twice.
    assert painter.paint(strips) is frame


def test_parse_press(video):
    assert video.parse_press("space") == video.KeyPress(-1.0, "space")
    assert video.parse_press("2.5:g") == video.KeyPress(2.5, "g")
    with pytest.raises(Exception):
        video.parse_press("soon:g")


def test_records_a_demo_as_mp4_and_gif(video, atlas, tmp_path, monkeypatch, capsys):
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not installed")
    # main() moves to the repository root and forces truecolor: undo both after.
    monkeypatch.chdir(REPO_ROOT)
    monkeypatch.setenv("COLORTERM", "truecolor")
    monkeypatch.delenv("NO_COLOR", raising=False)

    args = ["2d/anim_points", "--out-dir", str(tmp_path), "--name", "clip"]
    args += ["--resolution", "40x12", "--seconds", "0.5", "--start", "0.25"]
    args += ["--press", "0.3:space"]
    assert video.main(args) == 0

    mp4, gif = tmp_path / "clip.mp4", tmp_path / "clip.gif"
    assert mp4.read_bytes()[4:8] == b"ftyp"
    assert gif.read_bytes()[:6] == b"GIF89a"
    # 40x12 cells of 8x16 pixels.
    assert int.from_bytes(gif.read_bytes()[6:8], "little") == 320
    assert int.from_bytes(gif.read_bytes()[8:10], "little") == 192
    assert not (REPO_ROOT / "artifacts" / "clip.master.mkv").exists()
    assert "recorded 10 frames at 20 FPS" in capsys.readouterr().out
