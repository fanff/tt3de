# -*- coding: utf-8 -*-
"""The rules of ``demos/3d/cipher_cube.py``: turns, solver, and a full round."""

from __future__ import annotations

from random import Random

import pytest

from tests.tt3de.demo_harness import load_demo
from tests.tt3de.demo_harness import play as play_demo


@pytest.fixture(scope="module")
def demo():
    return load_demo("3d/cipher_cube")


@pytest.fixture
def play(demo, monkeypatch):
    return lambda scenario: play_demo(monkeypatch, demo.CipherCube, scenario)


def state(cube):
    at = [tuple(p) for p in cube.at]
    return at, [tuple(tuple(c) for c in m) for m in cube.rotation]


def test_500_turns_and_the_reverse_give_the_start_state(demo):
    rng, cube = Random(1), demo.Cube()
    start = state(cube)
    moves = [(rng.choice("RLUDFB"), rng.choice((1, -1, 2))) for _ in range(500)]
    for move in moves:
        cube.turn(move)
    assert not cube.solved()
    for face, turns in reversed(moves):
        cube.turn((face, -turns))
    assert state(cube) == start and cube.solved()


def test_the_pieces_move_like_a_real_cube(demo):
    """Four turns of a face, or six times R U R' U', change nothing."""
    cube = demo.Cube()
    for face in demo.FACES:
        for count in range(1, 5):
            cube.turn((face, 1))
            assert len(cube.layer(face)) == 9
            assert cube.solved() == (count == 4)
    for count in range(1, 7):
        for move in (("R", 1), ("U", 1), ("R", -1), ("U", -1)):
            cube.turn(move)
        assert cube.solved() == (count == 6)


def test_the_solution_is_short_and_solves(demo):
    assert demo.simplify([("U", 1), ("U", -1)]) == []
    assert demo.simplify([("U", 1)] * 3) == [("U", -1)]
    assert demo.simplify([("U", 1), ("D", 1), ("U", -1)]) == [("D", 1)]
    assert demo.simplify([("R", 1), ("U", 1), ("U", -1), ("R", 1)]) == [("R", 2)]
    rng = Random(2)
    for _ in range(50):
        moves = [(rng.choice("RLUDFB"), rng.choice((1, -1))) for _ in range(40)]
        solution = demo.solution(moves)
        assert len(solution) <= len(moves)
        cube = demo.Cube()
        for move in moves + solution:
            cube.turn(move)
        assert cube.solved()


def test_a_clockwise_turn_is_clockwise_on_the_screen(demo):
    """Front face: the piece at the top goes to the right."""
    cube = demo.Cube()
    top = cube.home.index((0, 1, -1))
    cube.turn(("F", 1))
    assert cube.at[top] == (1, 0, -1)


def test_letters_name_the_faces_as_seen(demo, play):
    async def scenario(pilot, view, step):
        assert {k: view.seen_face(k) for k in "UDLRFB"} == dict(zip(*["UDLRFB"] * 2))
        await pilot.press("1")
        step(2)
        # A quarter turn of the whole cube brings another side to the front.
        view.yaw_goal += demo.pi / 2
        seen = {k: view.seen_face(k) for k in "UDLRFB"}
        assert seen["U"] == "U" and seen["F"] != "F"
        assert sorted(seen.values()) == sorted("UDLRFB")
        # The layer called R is on the right of the screen.
        spin = demo.glm.mat3(view.orbit_matrix(view.yaw_goal, 0))
        layer = view.cube.layer(seen["R"])
        assert sum((spin * view.cube.at[i]).x for i in layer) / 9 > 0.5

    play(scenario)


def test_a_round_is_won_with_the_keys(demo, play):
    async def scenario(pilot, view, step):
        assert view.state == "attract"
        await pilot.press("2")
        assert view.state == "shuffling"
        step(3)
        assert view.state == "play" and not view.cube.solved()
        await pilot.press("r", "R", "z")  # a turn, its reverse, and undo it
        step(1)
        while view.state == "play":
            (face, turns), *_ = demo.solution(view.history)
            key = next(k for k in "udlrfb" if view.seen_face(k.upper()) == face)
            await pilot.press(*[key.upper() if turns < 0 else key] * abs(turns))
            step(0.5)
        assert view.state == "won" and view.cube.solved()
        assert view.best[1] == view.final_time > 0
        step(3)
        # Solved with help: no record.
        await pilot.press("1")
        step(1)
        await pilot.press("h", "x")
        step(3)
        assert view.state == "won" and view.best[0] is None

    play(scenario)


def test_undo_stops_at_the_shuffle(demo, play):
    async def scenario(pilot, view, step):
        await pilot.press("1")
        step(1)
        await pilot.press("z", "z", "z")
        step(1)
        assert view.turns == 0 and not view.cube.solved()

    play(scenario)


def test_attract_mode_solves_the_cube_again_and_again(demo, play):
    async def scenario(pilot, view, step):
        bursts = 0
        for _ in range(30 * 4):
            before = view.burst_at
            step(0.25)
            bursts += view.burst_at is not None and view.burst_at != before
        assert view.state == "attract" and bursts >= 2

    play(scenario)
