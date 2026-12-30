# -*- coding: utf-8 -*-
import pytest
from pyglm import glm

from tests.tt3de.demo_harness import load_demo, picture, play
from tt3de.tt3de import find_glyph_indices_py

demo = load_demo("2d/contour_island")
W, H = 100, 36
# Sides of the cell that each group of high corners sends a line to:
# north 1, east 2, south 4, west 8.
SIDES = []
for group in range(16):
    nw, ne, sw, se = (group >> bit & 1 for bit in range(4))
    SIDES.append((nw != ne) + 2 * (ne != se) + 4 * (sw != se) + 8 * (nw != sw))


def glyphs(row: str) -> list[int]:
    return [find_glyph_indices_py(char) for char in row]


def bare(view) -> None:
    """Hide what is written over the map."""
    view.post_render_step = lambda: None


def expected(view, row: int, col: int) -> tuple[int, int] | None:
    """Table row and group of corners of a cell, worked out in Python.

    None where a corner is so close to a level that rounding decides.
    """
    unit = view.unit()
    heights = [
        view.ground.height((col + x - W / 2) / unit, ((row + y) * 2 - H) / unit)
        for y in (0, 1)
        for x in (0, 1)
    ]
    low = min(heights)
    coast = low <= view.tide < max(heights)
    level = (low * view.levels // 1 + 1) / view.levels
    edges = [view.tide, level, level - 1 / view.levels]
    if any(abs(h - edge) < 1e-4 for h in heights for edge in edges):
        return None
    if coast:
        level = view.tide
    group = sum((h > level) << bit for bit, h in enumerate(heights))
    return int(coast), group


def open_ends(view) -> list:
    """Coast cells whose line does not go on in the next cell."""
    coast = dict(zip(glyphs(demo.LINE_SETS[0][1]), SIDES))
    coast.pop(find_glyph_indices_py(" "))
    cells = [coast.get(cell["glyph"], 0) for cell in picture(view)]
    assert sum(map(bool, cells)) > 40
    found = []
    for i, sides in enumerate(cells):
        row, col = divmod(i, W)
        for bit, back, dy, dx in (
            (1, 4, -1, 0),
            (2, 8, 0, 1),
            (4, 1, 1, 0),
            (8, 2, 0, -1),
        ):
            y, x = row + dy, col + dx
            if sides & bit and 0 <= y < H and 0 <= x < W:
                if not cells[y * W + x] & back:
                    found.append((row, col))
    return found


@pytest.mark.parametrize("lines, coast", demo.LINE_SETS[:2], ids=["rounded", "square"])
def test_the_tables_send_lines_to_the_right_sides(lines, coast):
    names = {
        0: " ", 9: "╯┘┛", 3: "╰└┗", 10: "─━", 12: "╮┐┓", 5: "│┃", 6: "╭┌┏", 15: "╳┼╋"
    }  # fmt: skip
    for table in (lines, coast):
        for group, char in enumerate(table):
            assert char in names[SIDES[group]], (table, group)


@pytest.mark.parametrize("line_set", range(len(demo.LINE_SETS)))
def test_the_shader_and_python_have_the_same_ground(monkeypatch, line_set):
    async def scenario(pilot, view, step):
        bare(view)
        view.line_set = line_set
        step(demo.RISE_TIME + 0.5)
        tables = [glyphs(row) for row in demo.LINE_SETS[line_set]]
        space, wave = glyphs(" ~")
        cells = picture(view)
        sure = lines = 0
        for row in range(H):
            for col in range(W):
                wanted = expected(view, row, col)
                if wanted is None:
                    continue
                sure += 1
                glyph = tables[wanted[0]][wanted[1]]
                lines += glyph != space
                found = cells[row * W + col]["glyph"]
                assert found == glyph or (glyph == space and found == wave), (row, col)
        assert sure > W * H * 0.95
        assert lines > 200

    play(monkeypatch, demo.ContourIsland, scenario, (W, H))


def test_the_coast_is_closed_whatever_happens(monkeypatch):
    async def scenario(pilot, view, step):
        bare(view)
        step(demo.RISE_TIME + 0.5)
        assert open_ends(view) == []

        await pilot.press("t")
        step(demo.TIDE_TIME + 0.2)
        assert view.tide == pytest.approx(demo.HIGH_TIDE)
        assert open_ends(view) == []

        # A new hill in the sea.
        await pilot.mouse_down(view, offset=(14, 26))
        before = view.ground.height(*view.to_map(14, 26))
        step(1.5)
        await pilot.mouse_up(view, offset=(14, 26))
        assert view.digging == 0
        assert view.ground.height(*view.to_map(14, 26)) > before + 0.5
        assert open_ends(view) == []

    play(monkeypatch, demo.ContourIsland, scenario, (W, H))


def test_right_button_digs(monkeypatch):
    async def scenario(pilot, view, step):
        step(demo.RISE_TIME + 0.5)
        x, y, high = max(view.summits, key=lambda s: s[2])
        row, col = view.to_cell(x, y)
        await pilot.mouse_down(view, offset=(col, row), button=3)
        step(1.0)
        assert view.ground.height(x, y) < high - 0.2
        assert max(s[2] for s in view.summits) < high
        step(12.0)  # the ground has a floor, and hills stay in the shader's array
        assert view.ground.height(x, y) > demo.SEA_BED - 0.4
        assert len(view.ground.hills) <= demo.HILLS

    play(monkeypatch, demo.ContourIsland, scenario, (W, H))


def test_the_walker_stays_at_one_height_and_out_of_the_sea(monkeypatch):
    async def scenario(pilot, view, step):
        step(demo.RISE_TIME + 1.0)
        start = view.walker
        for _ in range(20):
            step(0.5)
            height = view.ground.height(*view.walker)
            assert height == pytest.approx(view.path_height, abs=0.05)
        assert glm.length(glm.vec2(*view.walker) - glm.vec2(*start)) > 1.0
        view.path_height = 0.02
        view.tide_in = True
        step(12.0)
        assert view.ground.height(*view.walker) > view.tide

    play(monkeypatch, demo.ContourIsland, scenario, (W, H))


@pytest.mark.parametrize("seed", range(1, 13))
def test_every_island_has_summits(seed):
    ground = demo.Ground(seed)
    assert len(ground.hills) <= demo.HILLS
    tops = ground.summits()
    assert max(top[2] for top in tops) > demo.HIGH_TIDE + 0.2
    # The sea goes all around.
    for turn in range(24):
        way = glm.vec2(glm.cos(turn), glm.sin(turn)) * 75.0
        assert ground.height(way.x, way.y) < 0.0


def test_keys_and_scroll(monkeypatch):
    async def scenario(pilot, view, step):
        step(demo.RISE_TIME + 0.5)
        first = view.ground
        await pilot.press("g", "r")
        assert view.line_set == 1
        assert view.ground is not first and not view.track
        step(demo.RISE_TIME + 0.5)
        assert view.track

    play(monkeypatch, demo.ContourIsland, scenario, (W, H))
