# -*- coding: utf-8 -*-
import pytest
from pyglm import glm

from tests.tt3de.demo_harness import load_demo, picture, play
from tt3de.tt3de import find_glyph_indices_py

demo = load_demo("2d/orrery")
QUADRANTS = [find_glyph_indices_py(c) for c in demo.QUADRANTS]
STAR = find_glyph_indices_py(".")
SPACE = find_glyph_indices_py(" ")


def luma(cell, side: str) -> float:
    return sum(cell[f"{side}_{c}"] for c in "rgb") / 3.0


def dots(cell) -> list[float]:
    """Brightness of the four quarters of a cell."""
    front, back = luma(cell, "f"), luma(cell, "b")
    mask = 0 if cell["glyph"] == STAR else QUADRANTS.index(cell["glyph"])
    return [front if mask >> bit & 1 else back for bit in range(4)]


def test_the_table_has_the_sixteen_groups_in_order():
    assert len(set(QUADRANTS)) == 16
    # Adding a quarter to a group gives the glyph with both.
    table = demo.QUADRANTS
    assert [table[1], table[2], table[4], table[8]] == list("▘▝▖▗")
    assert [table[3], table[5], table[10], table[12]] == list("▀▌▐▄")
    assert table[15] == "█"


def test_moons_turn_around_their_planet():
    for days in (0.0, 33.0, 512.0):
        places = demo.Orrery.places(days)
        assert places[0] == glm.vec2(0.0, 0.0)
        for body, place in zip(demo.BODIES[1:], places[1:]):
            gap = glm.length(place - places[body.around])
            assert gap == pytest.approx(body.orbit, abs=1e-3)


def test_circles_have_four_dots_per_cell_right_of_the_divider(monkeypatch):
    async def scenario(pilot, view, step):
        step(1.0)
        cells = picture(view)
        divider = round(view.split * 100)
        glyphs = {True: set(), False: set()}
        for row in range(2, 35):
            for col in range(100):
                if abs(col - divider) > 1:
                    glyph = cells[row * 100 + col]["glyph"]
                    glyphs[col > divider].add(glyph)
        assert glyphs[False] <= {SPACE, STAR}
        assert len(glyphs[True] & set(QUADRANTS)) >= 12

    play(monkeypatch, demo.Orrery, scenario)


def test_every_dot_of_an_orbit_is_at_its_distance(monkeypatch):
    async def scenario(pilot, view, step):
        view.split = 0.0
        step(0.5)
        cells = picture(view)
        radius = demo.PLANETS[-1].orbit * view.scale()
        lit = 0
        for row in range(3, 34):
            for col in range(1, 100):
                for i, light in enumerate(dots(cells[row * 100 + col])):
                    x = col + 0.25 + 0.5 * (i % 2) - 50.0
                    y = row * 2.0 + 0.5 + 1.0 * (i // 2) - 36.0
                    gap = abs(glm.length(glm.vec2(x, y)) - radius)
                    # Bodies, and what turns around them, may hide the orbit.
                    near = min(
                        glm.length(view.to_view(p) - glm.vec2(x + 50, y + 36))
                        for p in view.places(view.days)
                    )
                    if near > 9.0 and gap < 0.45:
                        assert light > 30, (row, col, i)
                        lit += 1
                    if near > 9.0 and 0.6 < gap < 1.5 and light > 30:
                        # Only an arm of the clockwork can be here.
                        assert gap < radius
        assert lit > 100

    play(monkeypatch, demo.Orrery, scenario)


def test_a_planet_is_lit_on_the_side_of_the_sun(monkeypatch):
    async def scenario(pilot, view, step):
        view.split = 0.0
        view.followed = 5
        view.zoom_wanted = 5.0
        view.stopped = True
        step(3.0)
        cells = picture(view)
        middle = view.to_view(view.places(view.days)[5])
        to_sun = glm.normalize(view.to_view(glm.vec2(0.0, 0.0)) - middle)
        size = view.size_of(demo.BODIES[5])

        def light(way: float) -> float:
            at = middle + to_sun * size * way
            return luma(cells[int(at.y / 2) * 100 + int(at.x)], "b")

        assert light(0.6) > 3.0 * light(-0.6) > 0.0

    play(monkeypatch, demo.Orrery, scenario)


def test_click_follows_drag_moves_the_divider(monkeypatch):
    async def scenario(pilot, view, step):
        view.stopped = True
        step(0.5)
        at = view.to_view(view.places(view.days)[6])
        spot = (int(at.x), int(at.y / 2.0))
        await pilot.mouse_down(view, offset=spot)
        await pilot.mouse_up(view, offset=spot)
        assert view.followed == 6
        step(3.0)
        now = view.to_view(view.places(view.days)[6])
        assert glm.length(now - glm.vec2(50.0, 36.0)) < 1.0
        assert view.zoom == pytest.approx(demo.ZOOM_CLICK, rel=0.01)

        await pilot.mouse_down(view, offset=(40, 20))
        await pilot.hover(view, offset=(70, 20))
        await pilot.mouse_up(view, offset=(70, 20))
        assert view.split == pytest.approx(70 / 99)
        assert view.followed == 6  # a drag is not a click

        await pilot.mouse_down(view, offset=(2, 34))
        await pilot.mouse_up(view, offset=(2, 34))
        assert view.followed is None

    play(monkeypatch, demo.Orrery, scenario)


def test_zoom_keeps_the_point_under_the_cursor(monkeypatch):
    async def scenario(pilot, view, step):
        for _ in range(6):
            before = view.to_scene(80, 10)
            view.zoom_at(80, 10, demo.ZOOM_STEP)
            step(3.0)
            assert glm.length(view.to_scene(80, 10) - before) < 0.05
        for _ in range(12):
            view.zoom_at(10, 30, 1 / demo.ZOOM_STEP)
        assert view.aim_wanted == glm.vec2(0.0, 0.0)
        assert view.zoom_wanted == demo.ZOOM_MIN

    play(monkeypatch, demo.Orrery, scenario)


def test_clock_keys(monkeypatch):
    async def scenario(pilot, view, step):
        day = view.days
        step(1.0)
        assert view.days - day == pytest.approx(demo.DAYS, rel=0.05)
        await pilot.press("right_square_bracket", "space")
        assert demo.SPEEDS[view.speed] == 2.0
        day = view.days
        step(1.0)
        assert view.days == day
        await pilot.press("space")
        step(1.0)
        assert view.days - day == pytest.approx(2 * demo.DAYS, rel=0.05)

    play(monkeypatch, demo.Orrery, scenario)
