# -*- coding: utf-8 -*-
"""``demos/3d/storm_keeper.py``: what looks lit is lit, captains who see turn."""

from __future__ import annotations

from math import hypot, pi

import pytest
from pyglm import glm

from tests.tt3de.demo_harness import load_demo, picture
from tests.tt3de.demo_harness import play as play_demo
from tt3de.tt3de import find_glyph_indices_py

DT = 1 / 24


@pytest.fixture(scope="module")
def demo():
    return load_demo("3d/storm_keeper")


@pytest.fixture
def play(demo, monkeypatch):
    return lambda scenario, size=(120, 40): play_demo(
        monkeypatch, demo.StormKeeper, scenario, size
    )


@pytest.fixture
def night(demo):
    """An empty sea with one rock."""
    return empty_night(demo)


def empty_night(demo):
    night = demo.Night(seed=1)
    night.to_come, night.next_flash = 1, 1e9
    night.next_ship = 1e9
    night.rocks = [(15.0, 20.0, 1.5)]
    night.dangers = [*night.rocks, (demo.TOWER.x, demo.TOWER.y, demo.ISLE)]
    return night


def run(night, seconds, keeper=False):
    for _ in range(round(seconds / DT)):
        if keeper:
            night.keep()
        night.step(DT)


@pytest.mark.parametrize("focus", [False, True])
@pytest.mark.parametrize("angle", [0.3, 1.2, 2.9, 4.0, -0.7])
def test_what_looks_lit_is_lit(demo, play, focus, angle):
    async def scenario(pilot, view, step):
        await pilot.press("r")
        night = view.night = empty_night(demo)
        for rock in view.rocks:
            rock.set_local_transform(demo.AWAY)
        night.angle = night.goal = angle
        night.focus = focus

        def light(reach):
            """The sea as it is drawn, with this reach of the beam."""
            view.set_uniforms(view.sea, u_reach=reach, u_glare=0.0)
            view.before_render_step()
            view.rc.clear_canvas()
            view.rc.render(view.camera)
            return [c["b_r"] for c in picture(view)]

        view.show_light()
        reach = night.beam[3]
        shown = [a - b for a, b in zip(light(reach), light(-1.0))]
        width, height = view.view_size
        lit = 0
        for row in range(view.horizon_row + 2, height - 5):
            for column in range(0, width, 3):
                place = view.sea_under(column + 0.5, row + 0.5)
                if abs(place.x) < 3 and 12 < place.y < 40:
                    continue  # behind the tower
                got = shown[row * width + column]
                # One cell of tolerance: the engine samples the corner of a cell.
                near = {
                    (dx, dy): night.light(view.sea_under(column + dx, row + dy))
                    for dx in (-1, 0, 1, 2)
                    for dy in (-1, 0, 1, 2)
                }
                if min(near[dx, dy] for dx in (0, 1) for dy in (0, 1)) > 0.3:
                    lit += 1
                    assert got > 8, (row, column)
                if max(near.values()) == 0:
                    assert got == 0, (row, column)
        assert lit > 10

    # Small cells: far away, one row of a normal terminal is wider than the beam.
    play(scenario, (280, 120))


def test_a_captain_turns_when_the_light_finds_the_ship(demo, night):
    def sail(lit):
        ship = demo.Ship(demo.BOAT, 15.0, 32.0, -pi / 2, speed=2.4)
        night.ships, night.saved, night.lost = [ship], 0, 0
        for _ in range(round(25 / DT)):
            if lit:
                night.aim(ship.place)
            else:
                night.angle = night.goal = pi
            night.step(DT)
        return night.saved, night.lost

    assert sail(lit=False) == (0, 1)
    assert sail(lit=True) == (1, 0)


@pytest.mark.parametrize("number", [1, 2, 3])
def test_rocks_leave_a_way(demo, number):
    for seed in range(20):
        night = demo.Night(seed, number)
        for i, (x, z, r) in enumerate(night.rocks):
            for a, b, c in night.rocks[:i]:
                assert hypot(x - a, z - b) - r - c > 2.5


def test_the_first_night_is_fair_and_nights_get_harder(demo):
    def lost(number, keeper):
        total = 0
        for seed in range(12):
            night = demo.Night(seed, number)
            run(night, 100, keeper)
            total += min(3, night.lost)
        return total / 12

    assert lost(1, keeper=True) < 0.7
    assert lost(1, keeper=False) > 1.8
    assert lost(1, keeper=True) < lost(4, keeper=True)


def test_focus_burns_oil_and_the_horn_stops_ships(demo, night):
    night.toggle_focus()
    run(night, 3)
    assert night.focus and night.oil < 0.7
    run(night, 5)
    assert not night.focus, "no oil left"
    run(night, 19)
    assert night.oil == 1.0
    ship = demo.Ship(demo.LINER, -20.0, 50.0, -pi / 2, speed=4.0)
    night.ships = [ship]
    assert night.blow_horn() and not night.blow_horn()
    run(night, 1.5)
    z = ship.z
    run(night, 1)
    assert z - ship.z < 0.2
    run(night, 3)
    assert z - ship.z > 4


@pytest.mark.parametrize("size", [(80, 24), (120, 40), (200, 56)])
def test_the_mouse_lights_what_it_points_at(demo, play, size):
    async def scenario(pilot, view, step):
        await pilot.press("r")
        view.night = empty_night(demo)
        for x, z in ((-12, 5), (12, 30), (-15, 28), (9, 1)):
            column, row, _ = view.project(glm.vec3(x, 0, z))
            await pilot.hover(demo.StormKeeper, offset=(int(column), int(row)))
            step(1.2)
            assert view.night.light(glm.vec2(x, z)) > 0.5

    play(scenario, size)


def test_ships_are_drawn_whole_and_hidden_by_the_tower(demo, play):
    async def scenario(pilot, view, step):
        await pilot.press("r")
        night = view.night = empty_night(demo)
        for kind in range(3):
            for z in (0.0, 12.0, 30.0, 50.0):
                night.ships = [demo.Ship(kind, 11.0, z, 0.0)]
                step()
                hull = find_glyph_indices_py("\\")
                assert any(c["glyph"] == hull for c in picture(view)), (kind, z)
        column, row, depth = view.project(glm.vec3(0, 4, 40))
        before = picture(view)[int(row) * 120 + int(column)]["glyph"]
        view.put(int(row), int(column), "Z", (255, 255, 255), depth)
        assert picture(view)[int(row) * 120 + int(column)]["glyph"] == before

    play(scenario)


def test_rain_never_falls_in_line(demo, play):
    async def scenario(pilot, view, step):
        drop = find_glyph_indices_py("/")
        for _ in range(60):
            step(0.5)
            cells = picture(view)[: 120 * 10]
            rows = [cells[i : i + 120] for i in range(0, len(cells), 120)]
            assert max(sum(c["glyph"] == drop for c in row) for row in rows) < 45

    play(scenario)


def test_attract_mode_and_the_end_of_a_night(demo, play):
    async def scenario(pilot, view, step):
        assert view.auto and view.night.ships
        await pilot.press("space")
        assert not view.auto and not view.night.focus and view.night.number == 1
        await pilot.press("space")
        assert view.night.focus
        goal = view.night.goal
        await pilot.press("left")
        assert view.night.goal > goal
        view.night.to_come, view.night.ships = 0, []
        view.night.score = 4
        step(4)
        assert view.night.number == 2 and view.night.score == 4
        view.night.lost = 3
        step(1)
        assert view.best == 4
        await pilot.press("space")
        assert view.night.number == 1
        step(demo.IDLE + 1)
        assert view.auto

    play(scenario)
