# -*- coding: utf-8 -*-
"""``demos/3d/glyph_well.py``: the rules of the game, the aim, and the attract mode."""

from __future__ import annotations

import pytest
from pyglm import glm

from tests.tt3de.demo_harness import load_demo, picture
from tests.tt3de.demo_harness import play as play_demo
from tt3de.tt3de import find_glyph_indices_py

DT = 1 / 24


@pytest.fixture(scope="module")
def demo():
    return load_demo("3d/glyph_well")


@pytest.fixture
def play(demo, monkeypatch):
    return lambda scenario, size=(120, 40): play_demo(
        monkeypatch, demo.GlyphWell, scenario, size
    )


@pytest.fixture
def game(demo):
    """A wave where nothing comes by itself."""
    game = demo.Game(seed=1)
    game.next_in = 1e9
    return game


def run(game, seconds):
    for _ in range(round(seconds / DT)):
        game.step(DT)


def enemy(demo, kind, lane, z):
    return demo.Enemy(kind, lane, z, lane)


def test_lane_gap_is_the_short_way(demo):
    assert demo.lane_gap(15, 1) == 2
    assert demo.lane_gap(1, 15) == -2
    assert demo.lane_gap(4, 7) == 3


@pytest.mark.parametrize("z", [0.0, 0.7, 5.0, 23.4, 43.0])
def test_a_shot_hits_its_lane_only(demo, game, z):
    game.enemies = [enemy(demo, demo.CLIMBER, lane, z) for lane in (11, 12)]
    game.enemies[0].wait = -9.0  # it stays in its lane
    game.safe = 9
    game.fire()
    run(game, 1.0)
    assert [e.lane for e in game.enemies] == [11]
    assert game.score == demo.POINTS[demo.CLIMBER]


def test_a_splitter_becomes_two_climbers(demo, game):
    game.enemies = [enemy(demo, demo.SPLITTER, 12, 20)]
    game.fire()
    run(game, 0.5)
    assert {(e.kind, e.lane) for e in game.enemies} == {
        (demo.CLIMBER, 11),
        (demo.CLIMBER, 13),
    }


def test_a_climber_walks_the_rim_and_takes_a_life(demo, game):
    game.enemies = [enemy(demo, demo.CLIMBER, 15, 2)]
    run(game, 1.0)
    assert game.lives == 3, "it needs time to walk"
    run(game, 4.0)
    assert game.lives == 2
    game.lives, game.safe = 1, 0.0
    game.enemies = [enemy(demo, demo.CLIMBER, 12, 1)]
    run(game, 1.0)
    assert game.over


def test_a_weaver_leaves_a_spike_that_only_hurts_in_the_dive(demo, game):
    game.enemies = [enemy(demo, demo.WEAVER, 12, demo.DEPTH)]
    run(game, 5.0)
    tip = game.spikes[12]
    assert tip < 16 and game.lives == 3
    game.enemies, game.to_come = [], 0
    game.fire()
    run(game, 0.4)
    assert game.spikes[12] > tip, "a shot makes it shorter"
    for lane, lives in ((12, 2), (5, 2)):
        game.start_wave(1)
        game.next_in = 1e9
        game.spikes[12], game.to_come, game.lane = 20.0, 0, lane
        run(game, demo.DIVE_TIME + 0.2)
        assert game.lives == lives and game.wave == 2


def test_chain_and_zapper(demo, game):
    def hit():
        before = game.score
        game.enemies = [enemy(demo, demo.CLIMBER, 12, 5)]
        game.fire()
        run(game, 0.2)
        return (game.score - before) // demo.POINTS[demo.CLIMBER]

    assert [hit() for _ in range(10)] == [1, 2, 3, 4, 5, 6, 7, 8, 8, 8]
    run(game, demo.CHAIN_TIME + 0.1)
    assert hit() == 1
    game.enemies = [enemy(demo, demo.CLIMBER, i, 30) for i in range(9)]
    assert game.zap() and not game.enemies
    assert not game.zap(), "once per wave"


def test_the_autopilot_plays_a_game_of_a_fair_length(demo, play):
    """The well is not hopeless, and not endless."""

    async def scenario(pilot, view, step):
        waves = {}
        for _ in range(150):
            step(1)
            waves[id(view.game)] = max(waves.get(id(view.game), 0), view.game.wave)
        assert view.auto and max(waves.values()) >= 5

    play(scenario, (40, 14))


def test_every_enemy_and_the_ship_are_seen(demo, play):
    async def scenario(pilot, view, step):
        await pilot.press("space")
        view.game.next_in = 1e9
        for z in (2.0, 15.0, demo.DEPTH - 2):
            view.game.enemies = [enemy(demo, demo.CLIMBER, 4, z)]
            step()
            red = [c for c in picture(view) if c["f_r"] > 150 and c["f_g"] < 90]
            assert red, z
        plate = find_glyph_indices_py("=")
        view.game.enemies, view.game.safe = [], 0.0
        for lane in range(demo.LANES):
            view.game.lane = lane
            step(1)
            ship = [c for c in picture(view) if c["glyph"] == plate and c["b_g"] > 100]
            assert len(ship) >= 12, lane

    play(scenario)


@pytest.mark.parametrize("size", [(80, 24), (120, 40), (60, 40)])
def test_the_mouse_aims_at_every_lane(demo, play, size):
    async def scenario(pilot, view, step):
        await pilot.press("space")
        view.game.next_in = 1e9
        for lane in range(demo.LANES):
            x, y = view.cell_of(view.place(lane, 0.0, 1.5))
            await pilot.hover(demo.GlyphWell, offset=(int(x), int(y)))
            assert view.game.lane == lane
            step(0.6)

    play(scenario, size)


def test_keys_pause_and_attract_mode(demo, play):
    async def scenario(pilot, view, step):
        assert view.auto
        await pilot.press("left")
        assert not view.auto and view.game.lane == 12, "the first key only starts"
        await pilot.press("left", "left", "right")
        assert view.game.lane == 11
        await pilot.press("p")
        view.game.enemies = [enemy(demo, demo.CLIMBER, 3, 30)]
        step(2)
        await pilot.press("left", "space")
        assert view.game.enemies[0].z == 30 and view.game.lane == 11
        await pilot.press("p")
        step(0.5)
        assert view.game.enemies[0].z < 30
        view.game.lives = 1
        view.game.lose_life()
        step(1.5)
        await pilot.press("space")
        assert not view.game.over and view.game.wave == 1
        step(demo.IDLE + 1)
        assert view.auto

    play(scenario)


def test_the_ship_blinks_while_it_is_safe(demo, play):
    async def scenario(pilot, view, step):
        plate = find_glyph_indices_py("=")

        def shades():
            seen = set()
            for _ in range(12):
                step()
                cells = [c for c in picture(view) if c["glyph"] == plate]
                seen.add(max(c["b_g"] for c in cells))
            return seen

        await pilot.press("space")
        view.game.next_in = 1e9
        assert max(shades()) - min(shades()) < 10
        view.game.safe = 9.0
        assert max(shades()) - min(shades()) > 60

    play(scenario)


def test_places_are_inside_the_tube(demo, play):
    async def scenario(pilot, view, step):
        for lane in range(demo.LANES):
            place = view.place(lane, 3.0)
            assert glm.length(place.xy) < demo.RADIUS

    play(scenario)
