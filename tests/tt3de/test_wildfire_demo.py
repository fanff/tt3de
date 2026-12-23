# -*- coding: utf-8 -*-
import pytest

from tests.tt3de.demo_harness import load_demo, picture, play
from tt3de.tt3de import find_glyph_indices_py

demo = load_demo("2d/wildfire")
W, H = 60, 24
CHARS = {find_glyph_indices_py(char): char for char in demo.STATES.values()}


def world(view) -> list[str]:
    """The map as text, without the last row."""
    glyphs = [cell["glyph"] for cell in picture(view)]
    return [
        "".join(CHARS[glyph] for glyph in glyphs[row * W : (row + 1) * W])
        for row in range(H - 1)
    ]


def count(view, chars: str) -> int:
    return sum(row.count(char) for row in world(view) for char in chars)


def paint(view, kind: str, *line: int) -> None:
    view.strokes.append((*line, demo.KINDS[kind]))


def full_forest(view, step, wind: float = 0.0) -> None:
    """Trees everywhere but in the river, that is moved out of the view."""
    view.next_bolt = 1e9
    view.wind_force = wind
    keep = view.set_uniforms

    def set_uniforms(**values):
        if "u_river" in values:
            values["u_river"] = 1000.0
        if values.get("u_reset"):
            values["u_random"] = 0.0
        keep(**values)

    view.set_uniforms = set_uniforms
    view.reset = True
    step()
    for row in range(0, H, 1):
        paint(view, "plant", 0, row, W, row)
        step()
    step(60.0)
    assert count(view, "♣") > 0.8 * W * (H - 1)


def test_a_forest_with_a_river(monkeypatch):
    async def scenario(pilot, view, step):
        view.next_bolt = 1e9
        trees = count(view, "♣")
        assert 0.35 * W * H < trees < 0.9 * W * H
        assert all("~" in row for row in world(view))
        step(1.0)
        assert all("~" in row for row in world(view))
        assert count(view, "▲^░") == 0

    play(monkeypatch, demo.Wildfire, scenario, (W, H))


def test_a_fire_spreads_and_leaves_ash(monkeypatch):
    async def scenario(pilot, view, step):
        full_forest(view, step)
        paint(view, "fire", 30, 12, 30, 12)
        step()
        assert count(view, "▲") >= 1
        step(5.0)
        burnt = [row for row, line in enumerate(world(view)) if "░" in line]
        assert len(burnt) > 3
        assert count(view, "░") > 20

    play(monkeypatch, demo.Wildfire, scenario, (W, H))


@pytest.mark.parametrize("key, sign", [("right", 1), ("left", -1)])
def test_the_wind_pushes_the_fire(monkeypatch, key, sign):
    async def scenario(pilot, view, step):
        full_forest(view, step, wind=0.8)
        await pilot.press(key)
        paint(view, "fire", 30, 2, 30, 20)
        step(1.2)
        burnt = [
            col - 30
            for line in world(view)
            for col, char in enumerate(line)
            if char in "▲^░"
        ]
        assert sign * sum(burnt) / len(burnt) > 1.0

    play(monkeypatch, demo.Wildfire, scenario, (W, H))


def test_a_firebreak_stops_the_fire(monkeypatch):
    async def scenario(pilot, view, step):
        full_forest(view, step)
        for _ in range(60):  # kept clean, as the forest grows back
            paint(view, "cut", 40, 0, 40, H)
            step(0.25)
            if not view.steps_lit:
                paint(view, "fire", 20, 2, 20, 20)
                view.steps_lit = True
        left = [line[:36] for line in world(view)]
        right = [line[45:] for line in world(view)]
        assert sum(line.count("♣") for line in left) < 0.6 * 36 * len(left)
        assert not any(set(line) & set("▲^░") for line in right)

    monkeypatch.setattr(demo.Wildfire, "steps_lit", False, raising=False)
    play(monkeypatch, demo.Wildfire, scenario, (W, H))


def test_mouse_and_tools(monkeypatch):
    async def scenario(pilot, view, step):
        full_forest(view, step)
        await pilot.mouse_down(view, offset=(10, 10), button=3)
        await pilot.hover(view, offset=(30, 10))
        await pilot.mouse_up(view, offset=(30, 10))
        for _ in range(4):
            step()
        assert not view.strokes
        assert set(world(view)[10][10:31]) <= {" ", ","}

        await pilot.press("p")
        assert view.tool == "plant"
        await pilot.mouse_down(view, offset=(20, 10))
        await pilot.mouse_up(view, offset=(20, 10))
        step()
        step()
        assert "," in world(view)[10][17:24]

    play(monkeypatch, demo.Wildfire, scenario, (W, H))


def test_lightning_lights_the_tree_it_hits(monkeypatch):
    async def scenario(pilot, view, step):
        full_forest(view, step)
        assert count(view, "▲") == 0
        await pilot.press("l")
        step()
        step()
        col, row, _ = view.bolt
        assert world(view)[row][col] in "▲^"
        # The bolt comes down to it, as a color.
        cell = picture(view)[row * W + col]
        assert min(cell["b_r"], cell["b_g"], cell["b_b"]) > 60

    play(monkeypatch, demo.Wildfire, scenario, (W, H))


def test_space_stops_the_forest(monkeypatch):
    async def scenario(pilot, view, step):
        step(3.0)
        await pilot.press("space")
        step()
        before = world(view)
        step(2.0)
        assert world(view) == before
        await pilot.press("space")
        step(2.0)
        assert world(view) != before

    play(monkeypatch, demo.Wildfire, scenario, (W, H))


def test_the_forest_never_dies_out_nor_fills_up(monkeypatch):
    async def scenario(pilot, view, step):
        parts = []
        for _ in range(60):
            step(10.0)
            parts.append(view.trees)
        assert min(parts) > 0.1
        assert min(parts) < 0.6 < max(parts) < 0.97
        assert all("~" in row for row in world(view))

    play(monkeypatch, demo.Wildfire, scenario, (W, H))


def test_a_new_forest_after_a_resize(monkeypatch):
    async def scenario(pilot, view, step):
        step(1.0)
        await pilot.resize_terminal(40, 18)
        step()
        step()
        glyphs = [CHARS.get(cell["glyph"]) for cell in picture(view)[: 40 * 17]]
        assert glyphs.count("♣") > 200
        assert glyphs.count("~") > 30

    play(monkeypatch, demo.Wildfire, scenario, (W, H))
