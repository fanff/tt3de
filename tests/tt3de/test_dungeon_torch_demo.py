# -*- coding: utf-8 -*-
"""The game of ``demos/2d/dungeon_torch.py``: maps, light, doors and the hero."""

from __future__ import annotations

import pytest

from tests.tt3de.demo_harness import load_demo, play
from tt3de.tt3de import find_glyph_indices_py

W, H = 100, 36
SPACE = find_glyph_indices_py(" ")


@pytest.fixture(scope="module")
def demo():
    return load_demo("2d/dungeon_torch")


def glyph(view, x: int, y: int) -> int:
    """The glyph drawn for a cell of the map."""
    row, col = y - round(view.scroll[1]), x - round(view.scroll[0])
    return view.rc.drawing_buffer.get_canvas_cell(row, col)["glyph"]


def test_everything_on_a_map_can_be_reached(demo):
    for seed in range(demo.MAPS):
        level = demo.Level(seed)
        reach = level.distances(level.hero)
        assert len(level.things) == demo.GEMS + demo.OILS
        assert all(cell in reach for cell in level.things)
        assert any(level.tiles[y][x] == demo.STAIRS for x, y in reach)
        assert level.crystal in reach


def test_the_shader_and_the_rules_light_the_same_cells(demo, monkeypatch):
    async def scenario(pilot, view, step):
        await pilot.press("t", "t")  # the purist look: every lit tile has a glyph
        lit = view.level.lit_from(view.x, view.y, view.radius)
        lit |= view.level.lit_from(*view.level.crystal, demo.CRYSTAL_RADIUS)
        view.look_around()
        view.update_frame()
        sx, sy = round(view.scroll[0]), round(view.scroll[1])
        for y in range(sy + 1, sy + H):  # the first row is the status line
            for x in range(sx, sx + W):
                assert (glyph(view, x, y) != SPACE) == ((x, y) in lit), (x, y)

    play(monkeypatch, demo.DungeonTorch, scenario, (W, H))


def test_a_key_takes_over_and_walls_block(demo, monkeypatch):
    async def scenario(pilot, view, step):
        start = (view.x, view.y)
        step(2)
        assert view.alone and (view.x, view.y) != start
        await pilot.press("left")
        assert not view.alone
        for _ in range(demo.MAP_W):
            view.walk(-1, 0)
        await pilot.press("h")
        x, y = view.x, view.y
        assert view.level.tiles[y][x - 1] == demo.WALL
        step(2)
        assert (view.x, view.y) == (x, y)
        assert glyph(view, x, y) == find_glyph_indices_py("@")

    play(monkeypatch, demo.DungeonTorch, scenario, (W, H))


def test_a_door_stops_the_light_until_it_is_pushed(demo, monkeypatch):
    async def scenario(pilot, view, step):
        view.alone = False
        tiles = view.level.tiles
        x, y = next(
            (x, y)
            for y, row in enumerate(tiles)
            for x, tile in enumerate(row)
            if tile == demo.DOOR and demo.WALL not in (row[x - 1], row[x + 1])
        )
        view.x, view.y = x - 1, y
        assert (x + 1, y) not in view.level.lit_from(x - 1, y, 20.0)
        view.walk(1, 0)
        assert (view.x, view.y) == (x - 1, y) and tiles[y][x] == demo.OPEN_DOOR
        assert (x + 1, y) in view.level.lit_from(x - 1, y, 20.0)
        view.walk(1, 0)
        assert (view.x, view.y) == (x, y)

    play(monkeypatch, demo.DungeonTorch, scenario, (W, H))


def test_the_torch_burns_and_oil_feeds_it(demo, monkeypatch):
    async def scenario(pilot, view, step):
        view.alone = False
        step(6)
        assert view.fuel == pytest.approx(1.0 - 6 * demo.BURN, abs=0.01)
        view.fuel = 0.2
        x, y = view.x, view.y
        view.level.things = {(x + 1, y): "♥", (x + 2, y): "♦"}
        view.look_around()
        assert len(view.thing_nodes) == 2
        view.walk(1, 0)
        assert view.fuel == pytest.approx(0.2 + demo.OIL)
        view.walk(1, 0)
        assert view.gems == 1 and not view.thing_nodes

    play(monkeypatch, demo.DungeonTorch, scenario, (W, H))


def test_a_click_moves_the_crystal_and_the_stairs_change_the_map(demo, monkeypatch):
    async def scenario(pilot, view, step):
        view.alone = False
        step()
        at = (view.x - round(view.scroll[0]), view.y - round(view.scroll[1]))
        await pilot.click(demo.DungeonTorch, offset=at)
        assert view.level.crystal == (view.x, view.y)
        for number in (1, 2, 3, 4, 5, 0):
            await pilot.press("r")
            assert view.number == number
        view.level.tiles[view.y][view.x + 1] = demo.STAIRS
        view.walk(1, 0)
        assert view.number == 1

    play(monkeypatch, demo.DungeonTorch, scenario, (W, H))
