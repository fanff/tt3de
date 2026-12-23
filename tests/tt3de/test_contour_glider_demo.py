# -*- coding: utf-8 -*-
"""``demos/3d/contour_glider.py``: a map without borders, the flight, and the mail."""

from __future__ import annotations

from math import cos, hypot, pi, sin

import pytest

from tests.tt3de.demo_harness import load_demo, picture
from tests.tt3de.demo_harness import play as play_demo

LINES = "─│╱╲"


@pytest.fixture(scope="module")
def demo():
    return load_demo("3d/contour_glider")


@pytest.fixture
def play(demo, monkeypatch):
    return lambda scenario, size=(120, 40): play_demo(
        monkeypatch, demo.ContourGlider, scenario, size
    )


def glider(demo, x, z, above=9.0, heading=0.0):
    return demo.Glider(demo.glm.vec3(x, demo.ground(x, z) + above, z), heading)


def fly(plane, seconds, right=0.0, up=0.0):
    """Fly until the end of the time, or until the ground."""
    for k in range(round(seconds * 24)):
        plane.step(1 / 24, right, up)
        if plane.clearance < 0.15:
            return k / 24
    return seconds


def count(demo, view, chars):
    wanted = {demo.find_glyph_indices_py(char) for char in chars}
    return sum(cell["glyph"] in wanted for cell in picture(view))


# --- The world -----------------------------------------------------------------------


def test_the_map_repeats_itself(demo):
    for k in range(50):
        x, z = k * 7.3, k * 3.1
        for a, b in ((demo.SIZE, 0), (0, demo.SIZE), (-demo.SIZE, demo.SIZE)):
            assert demo.relief(x + a, z + b) == pytest.approx(demo.relief(x, z))


def test_the_mesh_is_the_ground(demo):
    tiles = demo.terrain_tiles()
    assert len(tiles) == demo.TILES**2
    assert sum(len(t.triangles) for t in tiles.values()) == 2 * demo.CELLS**2
    edges = {}
    for tile in tiles.values():
        for triangle, uvs in zip(tile.triangles, tile.uvmap):
            for index, uv in zip(triangle, uvs):
                p = tile.vertex_list[index]
                assert p.y == pytest.approx(uv.x * demo.TOP, abs=1e-4)
                edges[round(p.x) % 96, round(p.z) % 96] = p.y
    assert len(edges) == demo.CELLS**2, "opposite sides are the same points"


def test_places(demo):
    assert len(demo.VILLAGES) == 9
    for k, village in enumerate(demo.VILLAGES):
        assert demo.relief(village.x, village.z) > demo.SEA
        assert hypot(*demo.slope(village.x, village.z)) < 0.25, "flat enough"
        for other in demo.VILLAGES[:k]:
            assert demo.away(village, other) > 20


@pytest.mark.parametrize("size", [(80, 24), (120, 40), (200, 56), (260, 40)])
@pytest.mark.parametrize("camera", ["behind", "map"])
def test_no_border_can_be_seen(demo, play, size, camera):
    """Whatever the place and the heading, the tiles cover all that the fog leaves."""

    async def scenario(pilot, view, step):
        view.wake()
        view.point_of_view = demo.CAMERAS.index(camera)
        width = demo.SIZE / demo.TILES
        rng = demo.Random(3)
        for _ in range(60):
            view.glider = glider(
                demo, rng.uniform(0, 96), rng.uniform(0, 96), 8, rng.uniform(0, 2 * pi)
            )
            view.look = view.glider.heading
            view.place_camera(0.0)
            view.place_tiles()
            covered = {
                (round(a + at[0] / width), round(b + at[1] / width))
                for (a, b), at in view.tile_at.items()
            }
            assert len(covered) == demo.TILES**2
            for k in range(21):
                x, y = k / 10 - 1, -1.0
                if camera == "map":
                    # Where the ray of the lowest and the highest line meets the sea.
                    points = []
                    for y in (-1.0, 1.0):
                        at = view.unclip * demo.glm.vec4(x, y, 0.5, 1)
                        ray = demo.glm.vec3(at.xyz) / at.w - view.eye
                        points.append(view.eye + ray * (view.eye.y / -ray.y))
                else:
                    side = x * view.half.x
                    far = demo.FOG[1] / hypot(1, side)
                    ahead = view.forward
                    right = demo.glm.vec3(ahead.z, 0, -ahead.x)
                    points = [view.eye + (ahead + right * side) * far]
                for p in points:
                    assert (p.x // width, p.z // width) in covered

    play(scenario, size)


@pytest.mark.parametrize("camera", range(3))
def test_nothing_jumps_when_the_plane_crosses_the_edge_of_the_map(
    demo, play, camera, monkeypatch
):
    async def scenario(pilot, view, step):
        view.wake()
        view.point_of_view = camera
        monkeypatch.setattr(view, "fly", lambda dt: None)
        monkeypatch.setattr(view, "time_since_start", lambda: 5.0)

        def seen(x, z):
            view.glider = demo.Glider(demo.glm.vec3(x, 12, z), 1.2)
            view.look = 1.2
            step()
            return picture(view)

        for before, after in (
            (seen(95.9995, 30), seen(0.0005, 30)),
            (seen(20, 0.0005), seen(20, 95.9995)),
        ):
            changed = sum(
                a["glyph"] != b["glyph"] or any(abs(a[k] - b[k]) > 8 for k in a)
                for a, b in zip(before, after)
            )
            assert changed < 0.01 * len(before)

    play(scenario)


# --- The flight ----------------------------------------------------------------------


def test_speed_and_height_are_the_same_money(demo):
    x, z = 70.0, 8.0
    dive, climb = glider(demo, x, z, 14), glider(demo, x, z, 14)
    fly(dive, 1.5, up=-1)
    fly(climb, 1.5, up=1)
    assert dive.speed > demo.CRUISE + 1 and climb.speed < demo.CRUISE - 1
    assert dive.at.y < climb.at.y - 3


def test_one_cannot_climb_forever(demo):
    plane = glider(demo, 70, 8, 14)
    assert fly(plane, 60, up=1) < 60


def test_bank_turns_and_the_plane_levels_alone(demo):
    plane = glider(demo, 70, 8, 14)
    fly(plane, 2, right=1)
    assert plane.heading > 1 and plane.bank > 0.7
    fly(plane, 3)
    heading = plane.heading
    fly(plane, 1)
    assert abs(plane.bank) < 0.01 and plane.heading == pytest.approx(heading, abs=0.02)


def test_warm_air_lifts_a_plane_that_turns_in_it(demo):
    column = demo.COLUMNS[0]
    plane = demo.Glider(column + demo.glm.vec3(-6, 4, 0), 0.0)
    start = plane.at.y
    assert fly(plane, 15, right=0.8) == 15
    assert plane.at.y > start + 5


def test_the_wind_lifts_on_one_side_of_a_slope(demo):
    ups = {True: [], False: []}
    for x in range(0, 96, 4):
        for z in range(0, 96, 4):
            if min(demo.away(demo.glm.vec3(x, 0, z), c) for c in demo.COLUMNS) > 14:
                a, b = demo.slope(x, z)
                up = demo.lift(demo.glm.vec3(x, demo.ground(x, z) + 1, z))
                ups[a * demo.WIND.x + b * demo.WIND.z > 0.05].append(up)
    assert min(ups[True]) > 0 and max(ups[False]) < 0.12


def test_a_first_flight_lasts_more_than_a_minute(demo, play):
    """Without touching anything after the first key."""

    async def scenario(pilot, view, step):
        view.wake()
        view.start()
        for _ in range(62):
            view.last_input = view.time_since_start()
            step(1)
            assert not view.down
        assert view.flown > 60

    play(scenario, (80, 24))


# --- The mail ------------------------------------------------------------------------


def test_the_mark_shows_where_a_letter_lands(demo):
    at, velocity = demo.glm.vec3(63, 9, 50), demo.glm.vec3(1, 0.3, 6)
    spot = demo.landing(at, velocity)
    letter = demo.Letter(at, velocity)
    while not letter.down:
        letter.step(1 / 24)
    assert demo.away(spot, letter.at) < 0.5
    assert letter.at.y == pytest.approx(demo.ground(letter.at.x, letter.at.z))


def test_delivery(demo, play):
    async def scenario(pilot, view, step):
        view.wake()
        village = demo.VILLAGES[2]
        for far, stars in ((8, 0), (2.8, 1), (1.6, 2), (0.5, 3), (2.8, 3)):
            letter = demo.Letter(village + demo.glm.vec3(far, 0, 0), demo.glm.vec3(0))
            view.boost = 0
            before = view.stars[2]
            view.deliver(letter)
            assert view.stars[2] == stars, far
            assert (view.boost > 0) == (before == 0 and stars > 0)
        assert sum(map(bool, view.stars)) == 1
        # Around the edge of the map too.
        first = demo.VILLAGES[0]
        view.deliver(demo.Letter(first + demo.glm.vec3(-96, 0, 96), demo.glm.vec3(0)))
        assert view.stars[0] == 3

    play(scenario)


def test_a_village_throws_the_plane_again_but_not_the_sea(demo, play):
    async def scenario(pilot, view, step):
        view.wake()
        view.boost = 0
        village = demo.VILLAGES[1]
        view.glider.at = village + demo.glm.vec3(0.5, 0.05, 0)
        view.glider.climb = -0.3
        view.touch()
        assert not view.down
        step(2)
        assert view.glider.clearance > 4
        view.boost = 0
        view.glider.at = demo.glm.vec3(14, 0.05, 32)
        assert demo.relief(14, 32) == 0
        view.touch()
        assert view.down == "wet paper"
        place = demo.glm.vec3(view.glider.at)
        step(1)
        assert view.glider.at == place
        await pilot.press("space")
        assert not view.down and view.glider.at.y == 13 and not view.letters

    play(scenario)


# --- View ----------------------------------------------------------------------------


def test_lines_slopes_sea_and_trees(demo, play):
    async def scenario(pilot, view, step):
        step(1)
        for name, chars, least in (
            ("lines", LINES, 250),
            ("slopes", "/\\", 400),
            ("sea", "~", 30),
            ("trees", "♣", 15),
        ):
            assert count(demo, view, chars) > least, name
        await pilot.press("c", "c")
        step(1)
        # From above there are lines in all directions, and no sky.
        assert all(count(demo, view, char) > 25 for char in LINES)

    play(scenario)


def test_the_sky_is_there_for_every_heading(demo, play):
    async def scenario(pilot, view, step):
        view.wake()
        w = view.size.width
        for k in range(24):
            view.glider = glider(demo, 70, 8, 14, k * pi / 12)
            view.look = view.glider.heading
            step()
            row = picture(view)[3 * w : 4 * w]
            assert sum(c["b_r"] + c["b_g"] + c["b_b"] > 60 for c in row) > 0.9 * w

    play(scenario)


def test_keys_are_eased_and_let_go(demo, play):
    async def scenario(pilot, view, step):
        await pilot.press("right")
        assert not view.auto
        step()
        assert 0 < view.stick.x < 0.5
        step(0.4)
        assert view.stick.x > 0.7
        step(1.5)
        assert abs(view.stick.x) < 0.05, "the plane levels when nothing is pressed"
        await pilot.press("down", "left")
        step(0.4)
        assert view.stick.x < -0.7 and view.stick.y > 0.7

    play(scenario)


def test_the_mouse_steers_while_a_button_is_down(demo, play):
    async def scenario(pilot, view, step):
        await pilot.hover(demo.ContourGlider, offset=(100, 10))
        assert view.auto, "a mouse that passes does not take the stick"
        await pilot.mouse_down(demo.ContourGlider, offset=(110, 5))
        step(0.6)
        assert view.stick.x > 0.8 and view.stick.y > 0.8
        await pilot.hover(demo.ContourGlider, offset=(5, 35))
        step(0.8)
        assert view.stick.x < -0.8 and view.stick.y < -0.8
        await pilot.mouse_up(demo.ContourGlider, offset=(5, 35))
        step(1)
        assert abs(view.stick.x) < 0.05

    play(scenario)


def test_time_of_day_and_cameras(demo, play):
    async def scenario(pilot, view, step):
        def light():
            w, h = view.size
            cells = picture(view)[2 * w : (h - 2) * w]
            return sum(c["b_r"] + c["b_g"] + c["b_b"] for c in cells) / len(cells)

        step(1)
        sunset = light()
        await pilot.press("t")
        assert view.auto, "it can be used while the demo plays alone"
        step(4)
        assert light() < 0.4 * sunset
        await pilot.press("t", "t")
        step(4)
        assert light() > sunset
        eyes = []
        for _ in range(3):
            step()
            eyes.append(view.eye.y - view.glider.at.y)
            await pilot.press("c")
        assert eyes[1] < eyes[0] < eyes[2] and view.point_of_view == 0

    play(scenario)


def test_the_demo_that_plays_alone_brings_the_mail(demo, play):
    async def scenario(pilot, view, step):
        delivered = 0
        for _ in range(140):
            step(1)
            assert view.auto and not view.down
            assert view.glider.clearance > 1.0
            delivered = max(delivered, sum(map(bool, view.stars)))
        assert delivered >= 5
        await pilot.press("left")
        assert not view.auto and not any(view.stars)
        height = view.glider.clearance
        step(3)
        assert view.glider.clearance > height + 1.5, "some height to begin with"
        step(demo.IDLE)
        assert view.auto

    play(scenario, (80, 24))


def test_drop_key_and_messages(demo, play):
    async def scenario(pilot, view, step):
        view.wake()
        await pilot.press("space", "space")
        assert len(view.letters) == 1, "one at a time"
        assert view.letters[0].at == view.glider.at
        step(8)
        assert view.letters[0].down
        view.stars = [1] * 8 + [0]
        view.deliver(demo.Letter(demo.VILLAGES[8], demo.glm.vec3(0)))
        assert "all the mail" in view.message and sum(view.stars) == 11
        step(1)
        assert view.nearest() is None

    play(scenario)


def test_landing_mark_direction(demo):
    """A letter keeps the way of the plane."""
    plane = glider(demo, 70, 8, 8, 0.7)
    spot = demo.landing(plane.at, plane.velocity)
    x, z = demo.around(plane.at.x, spot.x), demo.around(plane.at.z, spot.z)
    assert x * sin(0.7) + z * cos(0.7) > 3
    assert abs(x * cos(0.7) - z * sin(0.7)) < 0.2
