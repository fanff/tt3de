# -*- coding: utf-8 -*-
"""``demos/2d/wind_map.py``: the dashes, the whirls and the leaves."""

from __future__ import annotations

import pytest

from tests.tt3de.demo_harness import load_demo, picture, play
from tt3de.tt3de import find_glyph_indices_py

W, H = 100, 36


@pytest.fixture(scope="module")
def demo():
    return load_demo("2d/wind_map")


def glyphs(view) -> list[list[int]]:
    cells = [cell["glyph"] for cell in picture(view)]
    return [cells[r * W : (r + 1) * W] for r in range(H)]


def test_the_dashes_slide_along_the_wind(demo, monkeypatch):
    async def scenario(pilot, view, step):
        view.whirls = lambda: []  # the drift alone, to the right
        for leaf in view.leaves:
            leaf[0] = -50.0
        for _ in range(8):  # all along the cycle of the dashes
            view.steps = 10**9  # the leaves stay away
            step()
            before = glyphs(view)
            step(0.2)
            after = glyphs(view)
            same = {
                shift: sum(
                    before[r][c] == after[r][c + shift]
                    for r in range(H)
                    for c in range(10, W - 10)
                )
                for shift in range(-4, 5)
            }
            assert max(same, key=same.get) in (1, 2), same

    play(monkeypatch, demo.WindMap, scenario, (W, H))


def test_whirls_are_pinned_and_removed(demo, monkeypatch):
    async def scenario(pilot, view, step):
        for i in range(demo.MAX_PINNED + 2):
            await pilot.click(demo.WindMap, offset=(10 + 10 * i, 20))
        step()
        # Only the last ones are kept, each with its mark in its cell.
        assert [round(w[0]) for w in view.pinned] == [30, 40, 50, 60, 70, 80]
        high = find_glyph_indices_py("H")
        assert all(glyphs(view)[20][round(w[0])] == high for w in view.pinned)
        await pilot.click(demo.WindMap, offset=(52, 21), button=3)
        await pilot.press("x")
        assert [round(w[0]) for w in view.pinned] == [30, 40, 70, 80]
        assert len(view.pinned_marks) == 4

    play(monkeypatch, demo.WindMap, scenario, (W, H))


def test_the_wheel_reverses_the_whirl_and_never_stops_it(demo, monkeypatch):
    async def scenario(pilot, view, step):
        spins = []
        for _ in range(20):
            view.change_spin(-demo.SPIN_STEP)
            spins.append(view.cursor_spin)
        assert 0.0 not in spins and spins[0] > 0 and spins[-1] == -demo.SPIN_MAX

    play(monkeypatch, demo.WindMap, scenario, (W, H))


def test_leaves_stay_on_the_map_and_space_holds_the_whirls(demo, monkeypatch):
    async def scenario(pilot, view, step):
        await pilot.press("space")
        held = [list(whirl) for whirl in view.free]
        step(3)
        assert view.free == held
        await pilot.press("space")
        step(30)
        assert view.free != held
        assert len(view.leaves) == demo.LEAVES
        inside = [0 <= x < W and 0 <= y < 2 * H for x, y, _ in view.leaves]
        assert sum(inside) > demo.LEAVES * 0.7

    play(monkeypatch, demo.WindMap, scenario, (W, H))


def test_g_changes_the_strokes(demo, monkeypatch):
    async def scenario(pilot, view, step):
        seen = []
        for _ in demo.CHARACTER_SETS:
            step()
            seen.append({g for row in glyphs(view) for g in row})
            await pilot.press("g")
        for (_, normal, _), used in zip(demo.CHARACTER_SETS, seen):
            assert all(find_glyph_indices_py(glyph) in used for glyph in set(normal))

    play(monkeypatch, demo.WindMap, scenario, (W, H))
