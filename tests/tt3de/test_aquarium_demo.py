# -*- coding: utf-8 -*-
"""``demos/2d/aquarium.py``: the drawings stay exact, and the fish behave."""

from __future__ import annotations

import pytest

from tests.tt3de.demo_harness import load_demo, picture, play
from tt3de.tt3de import find_glyph_indices_py

W, H = 100, 36


@pytest.fixture(scope="module")
def demo():
    return load_demo("2d/aquarium")


def glyphs(view) -> list[list[int]]:
    cells = [cell["glyph"] for cell in picture(view)]
    return [cells[r * W : (r + 1) * W] for r in range(H)]


def drawn(demo, lines: list[str]) -> dict[tuple[int, int], int]:
    """Glyph of each character of a drawing that is not see-through."""
    water = demo.water_around(lines)
    return {
        (y, x): find_glyph_indices_py(glyph)
        for y, line in enumerate(lines)
        for x, glyph in enumerate(line)
        if (y, x) not in water
    }


def test_the_school_is_exact_with_overlaps_and_at_the_edges(demo, monkeypatch):
    async def scenario(pilot, view, step):
        view.next_shark = 1e9
        view.slots = list(range(5))  # all in front of the weeds
        cut = overlaps = 0
        for left in range(-12, W, 7):
            for i, fish in enumerate(view.fish[:5]):
                fish.species, fish.way, fish.rush = 1 + i, (-1) ** i, 0.0
                fish.x, fish.y = left + 5.0 * i, 12.0 + i
            for bubble in view.bubbles:
                bubble[2].remove()
            view.bubbles.clear()
            view.before_render_step()
            view.rc.clear_canvas()
            view.rc.render(view.camera)
            shown = glyphs(view)
            seen: set[tuple[int, int]] = set()
            for i, fish in enumerate(view.fish[:5]):  # from the nearest
                frames = demo.SPECIES[fish.species]
                if fish.way < 0:
                    frames = [demo.turn(frame) for frame in frames]
                cells = [drawn(demo, frame) for frame in frames]
                at = {
                    (y + round(fish.y), x + round(fish.x))
                    for frame in cells
                    for y, x in frame
                }
                free = {(r, c) for r, c in at - seen if 0 <= c < W and 0 <= r < H}
                cut += any(not 0 <= c < W for _, c in at)
                overlaps += bool(at & seen)
                seen |= at
                exact = [
                    all(
                        shown[r][c]
                        == frame.get(
                            (r - round(fish.y), c - round(fish.x)), shown[r][c]
                        )
                        for r, c in free
                    )
                    for frame in cells
                ]
                assert any(exact), (left, i)
        assert cut and overlaps

    play(monkeypatch, demo.Aquarium, scenario, (W, H))


def test_the_shark_is_exact_across_the_sides(demo, monkeypatch):
    async def scenario(pilot, view, step):
        view.fish.clear()
        await pilot.press("s")
        assert view.shark is not None
        lines = demo.SHARK if view.shark[2] > 0 else demo.turn(demo.SHARK)
        cells = drawn(demo, lines)
        for left in range(-len(lines[0]) + 1, W, 3):
            view.place_quad(view.shark_node, left, 10)
            view.rc.clear_canvas()
            view.rc.render(view.camera)
            shown = glyphs(view)
            for (y, x), glyph in cells.items():
                if 0 <= left + x < W:
                    assert shown[10 + y][left + x] == glyph, (left, y, x)
        step(20)
        assert view.shark is None

    play(monkeypatch, demo.Aquarium, scenario, (W, H))


def test_food_is_eaten_or_sinks(demo, monkeypatch):
    async def scenario(pilot, view, step):
        view.next_shark = 1e9
        nodes = len(view.scene.elements) - len(view.bubbles)
        fish = view.fish[0]
        fish.species, fish.x, fish.y, fish.way = 0, 30.0, 20.0, 1
        await pilot.click(demo.Aquarium, offset=(50, 20))
        assert len(view.food) == 3
        step(4)
        assert len(view.food) < 3
        step(30)
        assert not view.food
        assert len(view.scene.elements) - len(view.bubbles) == nodes
        assert len(view.bubbles) <= demo.MAX_BUBBLES

    play(monkeypatch, demo.Aquarium, scenario, (W, H))


def test_a_fish_on_the_hook_is_pulled_out(demo, monkeypatch):
    async def scenario(pilot, view, step):
        view.next_shark = 1e9
        await pilot.hover(demo.Aquarium, offset=(60, 5))
        await pilot.press("space")
        step(4)
        assert view.hook_x == 60 and view.hook_tip == pytest.approx(H * 0.6, abs=1)
        fish = view.fish[0]
        fish.x += 58.5 - fish.mouth[0]
        fish.y += view.hook_tip - fish.mouth[1]
        fish.level, fish.way, fish.pace = fish.y, 1, 5.0
        step(0.5)
        assert fish.hooked and view.hook_goal < 0
        step(5)
        assert fish not in view.fish and view.hook_tip < 0

    play(monkeypatch, demo.Aquarium, scenario, (W, H))


def test_the_shark_scares_the_fish(demo, monkeypatch):
    async def scenario(pilot, view, step):
        view.next_shark = 1e9
        view.shark = [30.0, 12.0, 1]
        fish = view.fish[0]
        fish.x, fish.y, fish.level, fish.way = 80.0, 14.0, 14.0, -1
        step()
        assert fish.way == 1 and fish.rush > 0

    play(monkeypatch, demo.Aquarium, scenario, (W, H))
