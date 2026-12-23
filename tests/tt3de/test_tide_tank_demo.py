# -*- coding: utf-8 -*-
from itertools import pairwise

import pytest

from tests.tt3de.demo_harness import load_demo, picture, play
from tt3de.tt3de import find_glyph_indices_py

demo = load_demo("2d/tide_tank")
SPACE = find_glyph_indices_py(" ")
BLOCKS = [find_glyph_indices_py(c) for c in "▁▂▃▄▅▆▇"]


def calm(view) -> None:
    """No stone falls by itself, and nothing hides the surface."""
    view.quiet = -1000.0
    view.stones, view.drops = [], []
    view.water = demo.Water(view.w)


def test_the_eight_blocks_follow_each_other_in_the_glyph_table():
    assert BLOCKS == list(range(BLOCKS[0], BLOCKS[0] + 7))


def test_bar():
    assert demo.bar(0.0, 4) == "    "
    assert demo.bar(1.0, 4) == "████"
    assert demo.bar(0.5 + 3 / 32, 4) == "██▍ "


@pytest.mark.parametrize("name", ["BOAT", "BOAT_CLIMBS", "BOAT_DIVES"])
def test_boat_drawings_have_one_size(name):
    assert {len(row) for row in getattr(demo, name)} == {11}
    assert len(getattr(demo, name)) == len(demo.BOAT)


def test_a_wave_reaches_both_walls_and_comes_back():
    water = demo.Water(120)
    water.hit(60.0, 6.0)
    lowest = {0: [], 60: [], 119: []}  # one list per place, 48 values per second
    for _ in range(4 * 48):
        water.step(1 / 48)
        for x, values in lowest.items():
            values.append(water.at(x))

    def low(x: int, seconds: float) -> float:
        middle = round(seconds * 48)
        return min(lowest[x][middle - 8 : middle + 8])

    there = 60 / demo.WAVE_SPEED
    # The hole is split in two halves, each of them doubled against its wall.
    assert low(0, there / 2) > -0.1 and low(119, there / 2) > -0.1
    assert low(0, there) < -2.0 and low(119, there) < -2.0
    assert low(60, there) > -0.1
    assert low(60, there * 2) < -1.5
    assert sum(water.height) == pytest.approx(0.0, abs=1e-6)
    energy = water.energy()
    for _ in range(20 * 48):
        water.step(1 / 48)
    assert water.energy() < 0.1 * energy


def test_the_surface_is_drawn_by_eighths(monkeypatch):
    async def scenario(pilot, view, step):
        calm(view)
        view.boat_x = 6.0
        view.water.hit(60.0, 5.0)
        step(0.4)
        cells = picture(view)
        seen = set()
        for x in range(20, view.w):
            level = view.level(x)
            row = view.h - 2 - int(level)
            glyph = cells[row * view.w + x]["glyph"]
            eighths = int(level % 1.0 * 8.0)
            if 0.03 < level * 8.0 % 1.0 < 0.97:  # not on the edge of two glyphs
                assert glyph == (BLOCKS[eighths - 1] if eighths else SPACE)
                seen.add(eighths)
            # Below, water of one color.
            assert cells[(row + 1) * view.w + x]["glyph"] == SPACE
        assert len(seen) > 5

    play(monkeypatch, demo.TideTank, scenario)


def test_full_blocks_only(monkeypatch):
    async def scenario(pilot, view, step):
        calm(view)
        view.water.hit(60.0, 5.0)
        await pilot.press("b")
        step(0.4)
        glyphs = {cell["glyph"] for cell in picture(view)[: view.w * (view.h - 1)]}
        assert not glyphs & set(BLOCKS)

    play(monkeypatch, demo.TideTank, scenario)


def test_a_click_drops_a_stone_and_a_higher_one_hits_harder(monkeypatch):
    async def scenario(pilot, view, step):
        depths = []
        for row in (12, 2):
            calm(view)
            await pilot.mouse_down(view, offset=(70, row))
            await pilot.mouse_up(view, offset=(70, row))
            assert len(view.stones) == 1
            view.quiet = -1000.0
            low = 0.0
            for _ in range(36):
                step()
                low = min(low, *view.water.height)
            assert view.stones[0][3] == 1.0
            depths.append(low)
        assert depths[1] < depths[0] < -0.5

    play(monkeypatch, demo.TideTank, scenario, size=(100, 50))


def test_drag_stirs_the_water(monkeypatch):
    async def scenario(pilot, view, step):
        calm(view)
        row = round(view.surface_row(50)) + 3
        await pilot.mouse_down(view, offset=(50, row))
        for x in (52, 55, 58):
            await pilot.hover(view, offset=(x, row))
        assert not view.stones
        step(0.2)
        assert max(view.water.height) > 0.3
        await pilot.mouse_up(view, offset=(58, row))
        assert view.stir_from is None

    play(monkeypatch, demo.TideTank, scenario)


def test_wind_makes_waves_and_pushes_the_boat(monkeypatch):
    async def scenario(pilot, view, step):
        calm(view)
        start = view.boat_x
        await pilot.press("w")
        step(6.0)
        assert view.boat_x > start + 3
        assert max(view.water.height) > 0.3
        step(20.0)
        assert max(map(abs, view.water.height)) < view.h / 3
        assert 0 <= view.boat_x < view.w

    play(monkeypatch, demo.TideTank, scenario)


def test_space_stops_the_time_and_tide_moves_the_level(monkeypatch):
    async def scenario(pilot, view, step):
        await pilot.press("space")
        before = (view.time, list(view.water.height))
        step(1.0)
        assert (view.time, view.water.height) == before
        await pilot.press("space", "t")
        levels = []
        for _ in range(int(demo.TIDE_TIME)):
            step(1.0)
            levels.append(view.mean())
        assert max(levels) - min(levels) > view.h * 0.15
        assert max(abs(b - a) for a, b in pairwise(levels)) < 1.5

    play(monkeypatch, demo.TideTank, scenario)


def test_resize_keeps_the_waves(monkeypatch):
    async def scenario(pilot, view, step):
        calm(view)
        view.water.hit(50.0, 5.0)
        await pilot.resize_terminal(60, 24)
        step()
        assert view.water.width == view.w == 60
        assert min(view.water.height) < -1.0
        step(1.0)

    play(monkeypatch, demo.TideTank, scenario)
