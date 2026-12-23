# -*- coding: utf-8 -*-
"""``demos/3d/cube_snake.py``: edges, rules, and a head that never leaves the screen."""

from __future__ import annotations

from collections import deque

import pytest
from pyglm import glm

from tests.tt3de.demo_harness import load_demo, picture
from tests.tt3de.demo_harness import play as play_demo


@pytest.fixture(scope="module")
def demo():
    return load_demo("3d/cube_snake")


@pytest.fixture
def play(demo, monkeypatch):
    return lambda scenario, size=(120, 40): play_demo(
        monkeypatch, demo.CubeSnake, scenario, size
    )


def bare(demo, seed=1, length=6):
    """A planet with nothing but a fruit that is out of the way."""
    planet = demo.Planet(seed, length)
    planet.tiles = {(5, 6, 6): demo.FRUIT}
    planet.twins = {}
    planet.fruit = (5, 6, 6)
    return planet


@pytest.mark.parametrize("face", range(6))
@pytest.mark.parametrize("axis", range(4))
def test_a_straight_walk_goes_around_the_planet(demo, face, axis):
    for line in range(demo.N):
        start = (face, line, 7) if axis % 2 else (face, 7, line)
        tile, way = start, demo.AXES[face][axis]
        seen = []
        for _ in range(4 * demo.N):
            before = demo.point_of(tile)
            assert way in demo.AXES[tile[0]]
            tile, way = demo.forward(tile, way)
            assert all(0 <= v < demo.N for v in tile[1:])
            step = sum(abs(a - b) for a, b in zip(before, demo.point_of(tile)))
            assert step == 2, "neighbours touch each other"
            seen.append(tile)
        assert tile == start and way == demo.AXES[face][axis]
        assert len(set(seen)) == 4 * demo.N and len({t[0] for t in seen}) == 4


def test_turns_are_seen_from_the_snake(demo):
    planet = bare(demo)
    for face in range(6):
        planet.head = (face, 5, 5)
        right, up, left, down = demo.AXES[face]
        planet.way = up
        assert planet.turned(1) == right and planet.turned(-1) == left
        planet.way = right
        assert planet.turned(1) == down


def test_two_quick_turns_are_both_kept(demo):
    planet = bare(demo)
    x, y = planet.head[1:]
    planet.turn(-1)
    planet.turn(-1)
    planet.step()
    planet.step()
    assert planet.head == (0, x - 1, y + 1)


def test_fruit_star_rock_and_body(demo):
    planet = bare(demo)
    for _ in range(6):
        planet.step()
    assert len(planet.body) == 6
    planet.tiles[demo.forward(planet.head, planet.way)[0]] = demo.FRUIT
    face = planet.head[0]
    planet.step()
    planet.step()
    assert len(planet.body) == 7 and planet.fruits == 1
    assert planet.fruit[0] != face
    planet.tiles[demo.forward(planet.head, planet.way)[0]] = demo.ROCK
    planet.star = 1.0
    planet.step()
    assert not planet.dead, "a star goes through rocks"
    planet.star = 0.0
    planet.tiles[demo.forward(planet.head, planet.way)[0]] = demo.ROCK
    planet.step()
    assert planet.dead

    planet = bare(demo, length=9)
    for _ in range(9):
        planet.step()
    for _ in range(4):
        planet.turn(1)
        planet.step()
    assert planet.dead, "it bites its body"


def test_the_way_through_a_hole(demo):
    planet = bare(demo)
    here = demo.forward(planet.head, planet.way)[0]
    there = (4, 3, 8)
    planet.tiles[here] = planet.tiles[there] = demo.HOLE
    planet.twins = {here: there, there: here}
    planet.step()
    assert planet.head[0] == 4
    touching = [demo.forward(there, way)[0] for way in demo.AXES[4]]
    assert planet.head in touching and planet.way in demo.AXES[4]


def test_dash_costs_a_segment_and_time_is_not_frames(demo):
    planet = bare(demo)
    for _ in range(6):
        planet.step()
    speed = planet.speed
    assert planet.start_dash() and len(planet.body) == 5 and planet.speed > 2 * speed
    assert not planet.start_dash()

    def walk(dt):
        planet = bare(demo)
        for _ in range(round(4.1 / dt)):
            planet.advance(dt)
        return planet.head

    assert walk(1 / 10) == walk(1 / 60)


def test_the_head_never_leaves_the_screen(demo, play):
    async def scenario(pilot, view, step):
        for far in (False, True):
            view.far = far
            hidden = 0
            for _ in range(24 * 25):
                step()
                view.planet.fruits = 60  # top speed
                x, y, seen = view.on_screen(view.planet.head)
                assert 3 < x < 117 and 1 < y < 38
                hidden = 0 if seen or view.planet.dead else hidden + 1
                assert hidden <= 5, "a fifth of a second at most, over an edge"

    play(scenario)


@pytest.mark.parametrize("size", [(80, 24), (120, 40), (200, 56)])
def test_the_head_and_the_fruit_are_drawn(demo, play, size):
    async def scenario(pilot, view, step):
        await pilot.press("r")
        view.planet = bare(demo)
        view.planet.tiles = {(0, 9, 8): demo.FRUIT}
        view.planet.fruit = (0, 9, 8)
        view.planet.wait = 1e9
        step(2)
        cells = picture(view)
        head = sum(
            c["f_r"] > 150 and c["f_b"] < 0.75 * c["f_r"] < c["f_g"] for c in cells
        )
        heart = sum(c["f_r"] > 170 and c["f_g"] < 90 and c["f_b"] < 120 for c in cells)
        assert head >= 4 and heart >= 2

    play(scenario, size)


def test_the_compass_points_to_the_fruit(demo, play):
    async def scenario(pilot, view, step):
        await pilot.press("r")
        planet = view.planet = bare(demo)
        planet.wait = 1e9
        planet.body = deque([((0, 5, 5), demo.RIGHTS[0])])
        planet.head = (0, 5, 5)
        for fruit, arrow in (
            ((0, 11, 5), "►"),
            ((0, 5, 11), "▲"),
            ((0, 0, 5), "◄"),
            ((0, 5, 0), "▼"),
        ):
            planet.fruit = fruit
            step(1)
            assert view.compass() == arrow

    play(scenario)


def test_the_autopilot_eats(demo):
    lengths = []
    for seed in range(6):
        planet = demo.Planet(seed)
        for _ in range(400):
            if not planet.dead:
                planet.think()
                planet.step()
        lengths.append(planet.fruits)
    assert min(lengths) >= 2 and sum(lengths) > 40


def test_keys_pause_and_attract_mode(demo, play):
    async def scenario(pilot, view, step):
        assert view.auto
        await pilot.press("left")
        assert not view.auto and not view.planet.turns, "the first key only starts"
        await pilot.press("p")
        head = view.planet.head
        step(2)
        await pilot.hover(demo.CubeSnake, offset=(100, 20))
        step()
        assert view.planet.head == head
        assert glm.length(view.free - glm.quat(1, 0, 0, 0)) > 0.3
        await pilot.press("p", "right")
        assert list(view.planet.turns) == [1]
        view.planet.dead = True
        step(demo.IDLE + 1)
        assert view.auto

    play(scenario)
