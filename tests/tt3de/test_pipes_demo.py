# -*- coding: utf-8 -*-
from random import Random

import pytest

from tests.tt3de.demo_harness import load_demo, picture, play
from tt3de.tt3de import find_glyph_indices_py

demo = load_demo("2d/pipes")


def expected_glyphs(view, table: str) -> list[int]:
    """The glyph of every cell, worked out from the layout in Python."""
    glyphs = []
    width, height = view.view
    for y in range(height):
        for x in range(width):
            joined = 0
            born, _, pipe = view.cells.get((x, y), (10**9, 0, 0))
            if born <= view.grown:
                for bit, (dx, dy) in enumerate(demo.SIDES):
                    when, _, other = view.cells.get((x + dx, y + dy), (10**9, 0, 0))
                    if (
                        other == pipe
                        and abs(when - born) == 1
                        and when <= int(view.grown)
                    ):
                        joined |= 1 << bit
            glyphs.append(find_glyph_indices_py(table[joined]))
    return glyphs


def test_tables_have_one_known_glyph_per_junction():
    for table in (row for pair in demo.SETS for row in pair):
        assert len(table) == 16
        assert table[0] == " "
        # An unknown character would give the index of another one.
        known = {find_glyph_indices_py(c) for c in set(table)}
        assert len(known) == len(set(table))


def test_a_pipe_is_one_path():
    cells, steps = demo.lay_pipes(Random(1), 60, 30)
    # A little less than FILLED when there is no room left for a new pipe.
    assert len(cells) > 0.75 * 60 * 30
    paths: dict[int, dict[int, tuple[int, int]]] = {}
    for at, (born, _, pipe) in cells.items():
        path = paths.setdefault(pipe, {})
        assert born not in path
        path[born] = at
    for path in paths.values():
        births = sorted(path)
        assert births == list(range(births[0], births[-1] + 1))
        for a, b in zip(births, births[1:]):
            assert sum(abs(p - q) for p, q in zip(path[a], path[b])) == 1
    assert max(born for born, _, _ in cells.values()) <= steps


@pytest.mark.parametrize("size", [(100, 36), (31, 12)])
def test_the_shader_joins_the_cells_like_python(monkeypatch, size):
    async def scenario(pilot, view, step):
        view.water = False
        for index in range(len(demo.SETS)):
            view.set = index
            step(3.0)
            drawn = [cell["glyph"] for cell in picture(view)]
            assert drawn == expected_glyphs(view, demo.SETS[index][0])

    play(monkeypatch, demo.Pipes, scenario, size)


def test_grow_then_start_again(monkeypatch):
    async def scenario(pilot, view, step):
        first = view.cells
        step(demo.GROWTH + 1.0)
        assert view.grown == view.length
        assert view.cells is first
        step(demo.HOLD + demo.FADE)
        assert view.cells is not first
        assert view.grown < view.length / 2

    play(monkeypatch, demo.Pipes, scenario)


def test_negative_speed_shrinks(monkeypatch):
    async def scenario(pilot, view, step):
        step(4.0)
        grown = view.grown
        view.speed = -1.0
        step(2.0)
        assert 0 < view.grown < grown
        step(4.0)
        assert view.grown == 0.0

    play(monkeypatch, demo.Pipes, scenario)


def test_keys(monkeypatch):
    async def scenario(pilot, view, step):
        step(2.0)
        first = view.cells
        await pilot.press("g", "p", "space")
        assert (view.set, view.water) == (1, False)
        assert view.cells is not first

    play(monkeypatch, demo.Pipes, scenario)
