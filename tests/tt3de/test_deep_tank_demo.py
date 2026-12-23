# -*- coding: utf-8 -*-
"""``demos/3d/deep_tank.py``: sprites stay sharp, fish come for food, photos count."""

from __future__ import annotations

import pytest

from tests.tt3de.demo_harness import load_demo
from tests.tt3de.demo_harness import play as play_demo
from tt3de.tt3de import find_glyph_indices_py


@pytest.fixture(scope="module")
def demo():
    return load_demo("3d/deep_tank")


@pytest.fixture
def play(demo, monkeypatch):
    return lambda scenario: play_demo(monkeypatch, demo.DeepTank, scenario, (120, 40))


def alone(view, demo, *kept):
    """Hide everything but some fish."""
    for shape in [s for f in view.fish for s in f.shapes] + view.bubbles + view.pellets:
        shape.set_local_transform(demo.AWAY)
    for fish in kept:
        view.show_fish(fish, view.time_since_start())


def glyphs(view, column, row, width, height):
    view.before_render_step()
    view.rc.clear_canvas()
    view.rc.render(view.camera)
    cell = view.rc.drawing_buffer.get_canvas_cell
    return [
        [cell(row + r, column + c)["glyph"] for c in range(width)]
        for r in range(height)
    ]


def art(fish, demo, frame):
    lines = fish.species.lines[frame]
    lines = demo.mirrored(lines) if fish.side < 0 else lines
    return [[find_glyph_indices_py(c) for c in line] for line in lines]


def test_mirrored_art():
    demo = load_demo("3d/deep_tank")
    assert demo.mirrored(["><(((o>"]) == ["<o)))><"]
    for species in demo.SPECIES:
        for frame in species.lines:
            assert demo.mirrored(demo.mirrored(frame)) == frame


def test_every_sprite_is_its_art_at_every_depth(demo, play):
    async def scenario(pilot, view, step):
        space = find_glyph_indices_py(" ")
        water = {space, *(find_glyph_indices_py(c) for c in "~.*")}
        for kind in range(demo.WEEDS):
            fish = next(f for f in view.fish if f.kind == kind)
            for z in (0.0, 1.7, 5.0, 10.0, 16.0):
                for side in (1, -1)[: 1 + fish.species.turns]:
                    fish.x, fish.y, fish.z, fish.side = 0.37, 0.5, z, side
                    fish.turned_at = -9
                    alone(view, demo, fish)
                    seen = glyphs(view, *view.box(fish))
                    t = view.time_since_start()
                    lines = fish.species.lines
                    frame = int(t / fish.species.seconds) % len(lines)
                    for got, want in zip(seen, art(fish, demo, frame)):
                        for g, w in zip(got, want):
                            assert g == w if w != space else g in water

    play(scenario)


def test_a_fish_behind_the_shark_shows_through_the_gaps(demo, play):
    async def scenario(pilot, view, step):
        shark = next(f for f in view.fish if f.kind == demo.SHARKS)
        small = next(f for f in view.fish if f.kind == demo.SMALL)
        shark.x = small.x = 0.0
        shark.y, shark.z, shark.side, shark.turned_at = 0.5, 2.0, 1, -9
        small.z, small.side, small.turned_at = 10.0, 1, -9
        space = find_glyph_indices_py(" ")
        through = 0
        for line in range(-3, 4):
            small.y = 0.5 + line / 40
            alone(view, demo, shark)
            front = glyphs(view, *view.box(small))[0]
            alone(view, demo, small)
            back = glyphs(view, *view.box(small))[0]
            alone(view, demo, shark, small)
            both = glyphs(view, *view.box(small))[0]
            assert both == [f if f != space else b for f, b in zip(front, back)]
            through += both != front
        assert through > 0

    play(scenario)


def test_food_changes_the_scene_in_two_seconds(demo, play):
    async def scenario(pilot, view, step):
        await pilot.press("space")
        view.food.clear()
        step(1)
        view.cursor = demo.glm.vec2(60, 14)
        await pilot.press("f")
        assert len(view.food) == 6
        step(0.5)
        coming = [f for f in view.fish if f.mood == "feed"]
        assert len(coming) >= 6
        gap = [abs(f.x - view.food[0][0]) for f in coming]
        step(1.5)
        closer = [abs(f.x) < g for f, g in zip(coming, gap)]
        assert sum(closer) > len(coming) / 2

    play(scenario)


def test_a_photo_is_worth_what_it_shows(demo, play):
    async def scenario(pilot, view, step):
        view.cursor = demo.glm.vec2(60, 20)
        for fish in view.fish:
            fish.x = 900.0
        assert view.rate() == (0, "only water")
        turtle = next(f for f in view.fish if f.kind == demo.TURTLES)
        turtle.x, turtle.y = view.pan, 0.5
        centered, caption = view.rate()
        assert caption == "turtle" and centered > 150
        turtle.x += 1.0
        assert 0 < view.rate()[0] < centered
        small = next(f for f in view.fish if f.kind == demo.SMALL)
        turtle.x, small.x, small.y = view.pan, view.pan, 0.5
        both, caption = view.rate()
        assert caption == "turtle + minnow x1.5" and both > centered * 1.5

    play(scenario)


def test_a_roll_of_twelve_ends_in_the_album(demo, play):
    async def scenario(pilot, view, step):
        await pilot.press("space")
        assert view.state == "play" and view.film == demo.ROLL
        for left in range(demo.ROLL - 1, -1, -1):
            await pilot.click(demo.DeepTank, offset=(20 + left * 7, 18))
            assert view.film == left
            step(0.3)
        assert view.state == "album" and len(view.photos) == demo.ROLL
        assert view.score == sum(p.score for p in view.photos) > 0
        assert view.photos[0].score == max(p.score for p in view.photos)
        await pilot.press("space")
        assert view.state == "play" and view.film == demo.ROLL and not view.photos
        step(demo.IDLE + 1)
        assert view.state == "attract"

    play(scenario)


def test_the_lamp_scares_the_shy_fish(demo, play):
    async def scenario(pilot, view, step):
        await pilot.press("space", "l")
        step(4)
        for fish in view.fish:
            if fish.species.shy:
                assert fish.mood == "flee" and fish.z > 12

    play(scenario)
