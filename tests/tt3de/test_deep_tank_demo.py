# -*- coding: utf-8 -*-
"""``demos/3d/deep_tank.py``: drawings keep their characters at every size, in a real 3D
scene, and the photos count what the eye sees."""

from __future__ import annotations

from math import hypot, pi

import pytest

from tests.tt3de.demo_harness import DT, load_demo
from tests.tt3de.demo_harness import play as play_demo
from tt3de.tt3de import find_glyph_indices_py


@pytest.fixture(scope="module")
def demo():
    return load_demo("3d/deep_tank")


@pytest.fixture
def play(demo, monkeypatch):
    return lambda scenario: play_demo(monkeypatch, demo.DeepTank, scenario, (120, 40))


def stage(view, demo, eye=(0.0, -5.0, -32.0), yaw=0.0):
    """Stop the world, empty it, and put the submarine in open water, level."""
    view.state, view.last_input = "play", 1e12
    view.drive = view.move_guide = view.move_fish = lambda *_: None
    view.eye, view.yaw, view.pitch = demo.glm.vec3(*eye), yaw, 0.0
    view.lean, view.velocity = demo.glm.vec2(0), demo.glm.vec3(0)
    view.cursor = demo.glm.vec2(0, 999)  # the viewfinder in a corner
    for fish in view.fish:
        fish.x, fish.y, fish.z = 0.0, -300.0, 0.0
    for point in view.plankton + view.bubbles:
        point.set_local_transform(demo.AWAY)
    view.place_points = lambda: None
    view.look()


def put(view, fish, ahead, right=0.0, up=0.0, heading=pi / 2):
    """Place an animal from the eye of the submarine. It looks along +z at first."""
    at = view.eye + view.forward * ahead + view.right * right + view.up * up
    fish.x, fish.y, fish.z = at
    fish.heading = heading
    fish.guide.out = True
    fish.level = 3  # the size changes a little late: start from the smallest


def shot(view, demo, step, fish):
    """Score and caption of a photo with an animal in the middle of the viewfinder."""
    step()
    column, row, width, height = fish.box
    view.cursor = demo.glm.vec2(column + width // 2, row + height // 2)
    step()
    return view.rate()


def first(view, kind):
    return next(f for f in view.fish if f.kind == kind)


def glyphs(view, column, row, width, height):
    cell = view.rc.drawing_buffer.get_canvas_cell
    return [
        [cell(row + r, column + c)["glyph"] for c in range(width)]
        for r in range(height)
    ]


def drawn(view, fish) -> bool:
    """Are the characters of an animal on the canvas, where it should be?"""
    space = find_glyph_indices_py(" ")
    got = glyphs(view, *fish.box)
    for frame in fish.drawing.frames:
        art = [[find_glyph_indices_py(c) for c in line] for line in frame]
        if all(
            glyph == art[r][c]
            for r, row in enumerate(got)
            for c, glyph in enumerate(row)
            if art[r][c] != space or fish.drawing.inside[r][c]
        ):
            return True
    return False


def test_mirrored_art(demo):
    assert demo.mirrored(["><(((o>"]) == ["<o)))><"]
    for drawing in demo.all_drawings().values():
        for frame in drawing.frames:
            assert demo.mirrored(demo.mirrored(frame)) == frame


def test_every_species_is_drawn_at_four_sizes_from_every_side(demo):
    drawings = demo.all_drawings()
    for kind, species in enumerate(demo.SPECIES):
        sides = (demo.RIGHT, demo.LEFT, demo.FRONT, demo.BACK)
        widths = []
        for level in range(4):
            for side in sides if species.turns else (demo.RIGHT,):
                drawing = drawings[kind, level, side]
                assert len(drawing.frames) == 2
                assert drawing.width <= demo.STRIDE
                for frame in drawing.frames:
                    assert len(frame) == drawing.height
                    assert {len(line) for line in frame} == {drawing.width}
                    for char in "".join(frame):
                        find_glyph_indices_py(char)  # raises for an unknown one
            widths.append(drawings[kind, level, demo.RIGHT].width)
        assert widths == sorted(widths, reverse=True) and widths[0] > widths[-1]
    # A large drawing has an inside, a line of text has none.
    assert drawings[demo.SHARKS, 0, demo.RIGHT].solid
    assert not drawings[demo.MINNOWS, 1, demo.RIGHT].solid


def test_a_sprite_is_its_art_at_every_size_and_side(demo, play):
    async def scenario(pilot, view, step):
        stage(view, demo)
        seen = set()
        for kind, species in enumerate(demo.SPECIES):
            fish = first(view, kind)
            for level in range(4):
                # Where the animal looks as wide as this drawing.
                width = view.widths[kind][level]
                ahead = species.length * view.p00 * view.w / (2 * width)
                if not 3.0 < ahead < demo.FOG[1] - 2:
                    continue
                for heading in (pi / 2, -pi / 2, pi, 0.0)[: 4 if species.turns else 1]:
                    put(view, fish, min(ahead, 30.0), right=0.37, heading=heading)
                    step()
                    drawing = fish.drawing
                    assert drawing is view.drawings[kind, fish.level, fish.side]
                    assert fish.level == level
                    seen.add((kind, level, fish.side))
                    assert drawn(view, fish), (species.name, level, fish.side)
                fish.y = -300.0
        sides = {side for _, _, side in seen}
        assert sides == {demo.RIGHT, demo.LEFT, demo.FRONT, demo.BACK}
        assert len(seen) > 40

    play(scenario)


def test_nearer_is_larger_and_the_water_hides_what_is_far(demo, play):
    async def scenario(pilot, view, step):
        stage(view, demo)
        shark = first(view, demo.SHARKS)
        sizes = []
        for ahead in (40.0, 34.0, 26.0, 18.0, 12.0, 7.0):
            put(view, shark, ahead)
            step()
            assert shark.box is not None
            sizes.append(shark.box[2] * shark.box[3])
        assert sizes == sorted(sizes) and sizes[0] < sizes[-1]
        for ahead in (demo.FOG[1] + 1, -5.0):
            put(view, shark, ahead)
            step()
            assert shark.box is None and shark.shape is None
        # Twice as far, half as far from the middle of the view: this is perspective.
        put(view, shark, 10.0, right=4.0)
        step()
        near = shark.box[0] + shark.box[2] / 2 - view.w / 2
        put(view, shark, 20.0, right=4.0)
        step()
        far = shark.box[0] + shark.box[2] / 2 - view.w / 2
        assert near > 0 and abs(far - near / 2) <= 1.5

    play(scenario)


def test_an_animal_shows_the_side_that_faces_the_eye(demo, play):
    async def scenario(pilot, view, step):
        stage(view, demo)
        turtle = first(view, demo.TURTLES)
        for heading, side in (
            (pi / 2, demo.RIGHT),
            (-pi / 2, demo.LEFT),
            (pi, demo.FRONT),
            (0.0, demo.BACK),
            (pi / 4, demo.RIGHT),
        ):
            put(view, turtle, 8.0, heading=heading)
            step()
            assert turtle.side == side
        # The same turtle that swims to the right, seen from the other side.
        put(view, turtle, 8.0, heading=pi / 2)
        view.eye.z += 16.0
        view.yaw = pi
        step()
        assert turtle.side == demo.LEFT

    play(scenario)


def test_a_rock_hides_the_fish_behind_it(demo, play):
    async def scenario(pilot, view, step):
        x, z, radius, high = demo.ROCKS[0]
        y = demo.ground(x, z) + high * 0.3
        stage(view, demo, eye=(x, y, z + 20.0), yaw=pi)  # from the deep side
        minnow = first(view, demo.MINNOWS)
        put(view, minnow, 13.0)
        assert shot(view, demo, step, minnow)[1] == "new! minnow"
        view.cursor = demo.glm.vec2(0, 999)
        step()
        assert drawn(view, minnow)
        # Behind the rock, at the same place of the view: still there, but not seen.
        put(view, minnow, 20.0 + radius + 2.0)
        step()
        assert minnow.box is not None and not drawn(view, minnow)
        view.cursor = demo.glm.vec2(view.w / 2, view.h / 2)
        step()
        assert view.rate() == (0, "nothing alive")
        # Beside the rock, at the same distance: seen again.
        put(view, minnow, 20.0 + radius + 2.0, right=radius + 4.0)
        view.cursor = demo.glm.vec2(0, 999)
        step()
        assert drawn(view, minnow)

    play(scenario)


def test_food_brings_the_small_fish_then_the_shark(demo, play):
    async def scenario(pilot, view, step):
        await pilot.press("space")
        view.food.clear()
        view.eye = demo.glm.vec3(0.0, -10.0, -14.0)
        for guide in view.guides:
            if guide.kind in (demo.MINNOWS, demo.TETRAS):
                guide.x, guide.z = guide.x * 0.3, guide.z * 0.3 - 8.0
        step(0.2)
        await pilot.press("f")
        assert len(view.food) == 6
        # Thrown ahead, in the water.
        for x, y, z, _ in view.food:
            assert 4.0 < hypot(x - view.eye.x, y - view.eye.y, z - view.eye.z) < 8.0
            assert demo.ground(x, z) < y < 0.0
        step(1.0)
        coming = [f for f in view.fish if f.mood == "feed"]
        assert len(coming) >= demo.FULL
        pellet = view.food[0]
        gap = [hypot(f.x - pellet[0], f.z - pellet[2]) for f in coming]
        step(1.5)
        closer = [
            hypot(f.x - pellet[0], f.z - pellet[2]) < g for f, g in zip(coming, gap)
        ]
        assert sum(closer) > len(coming) / 2
        assert view.shark.mood == "feed"

    play(scenario)


def test_a_photo_is_worth_what_it_shows(demo, play):
    async def scenario(pilot, view, step):
        stage(view, demo)
        step()
        assert view.rate() == (0, "nothing alive")
        turtle = first(view, demo.TURTLES)
        put(view, turtle, 9.0)
        centered, caption = shot(view, demo, step, turtle)
        assert caption == "new! turtle" and centered > 300
        view.cursor.x += 8
        step()
        assert 0 < view.rate()[0] < centered
        put(view, turtle, 36.0)
        assert 0 < shot(view, demo, step, turtle)[0] < centered / 2
        # Head-on is the best pose, the tail the worst.
        put(view, turtle, 9.0, heading=pi)
        face, caption = shot(view, demo, step, turtle)
        assert caption == "new! turtle head-on"
        put(view, turtle, 9.0, heading=0.0)
        assert shot(view, demo, step, turtle)[0] < face
        # Two species in the same photo.
        minnow = first(view, demo.MINNOWS)
        put(view, turtle, 9.0)
        put(view, minnow, 6.0, up=-0.3)
        both, caption = shot(view, demo, step, turtle)
        assert caption == "new! turtle + minnow x1.5" and both > centered * 1.5
        # A species that is in the album is not new any more.
        minnow.y = -300.0
        view.found.add(demo.TURTLES)
        assert shot(view, demo, step, turtle) == (round(centered / 2), "turtle")
        # In the dark, less; with the lamp on it, more again.
        view.night_on = True
        step(2.0)
        dark = view.rate()[0]
        assert 0 < dark < centered / 4
        view.lamp_on = True
        step(1.0)
        assert view.rate()[0] > dark * 1.5

    play(scenario)


def test_a_roll_of_twelve_ends_in_the_album(demo, play):
    async def scenario(pilot, view, step):
        assert view.state == "attract"
        await pilot.press("space")
        assert view.state == "play" and view.film == demo.ROLL
        for left in range(demo.ROLL - 1, -1, -1):
            await pilot.click(demo.DeepTank, offset=(20 + left * 7, 18))
            assert view.film == left
            step(0.3)
        assert view.state == "album" and len(view.photos) == demo.ROLL
        assert view.score == sum(p.score for p in view.photos)
        assert view.photos[0].score == max(p.score for p in view.photos)
        # The album stops the dive.
        clock, eye = view.clock, demo.glm.vec3(view.eye)
        step(1.0)
        assert view.clock == clock and view.eye == eye
        await pilot.press("space")
        assert view.state == "play" and view.film == demo.ROLL and not view.photos
        step(demo.IDLE + 1)
        assert view.state == "attract"

    play(scenario)


def test_the_lamp_scares_the_shy_fish(demo, play):
    async def scenario(pilot, view, step):
        await pilot.press("space")
        angels = [f for f in view.fish if f.kind == demo.ANGELS]
        near = min(angels, key=lambda f: hypot(f.x + 15, f.z - 2))
        view.eye = demo.glm.vec3(near.x, near.y, near.z - 6.0)
        step(0.2)
        gap = hypot(near.x - view.eye.x, near.z - view.eye.z)
        assert near.mood == "cruise"
        await pilot.press("l")
        step(3.0)
        assert near.mood == "flee"
        assert hypot(near.x - view.eye.x, near.z - view.eye.z) > gap + 3.0

    play(scenario)


def test_the_submarine_swims_and_stays_in_the_water(demo, play):
    async def scenario(pilot, view, step):
        await pilot.press("up")
        start = demo.glm.vec3(view.eye)
        step(0.3)
        ahead = view.eye - start
        assert ahead.z > 0.1 and abs(ahead.x) < 0.05  # it looks along +z at first
        step(3.0)
        assert demo.glm.length(view.velocity) < 0.2  # the key is up: it stops
        # Half a minute of keys held at random: down, into the rocks, to the cliffs.
        turn = 1
        for frame in range(24 * 40):
            view.action_drive(0, 1)
            if frame % 96 < 60:
                view.action_drive(1, turn)
            else:
                turn = -turn if frame % 96 == 60 else turn
            view.action_drive(2, -1 if frame % 300 < 220 else 1)
            step(DT)
            eye = view.eye
            assert demo.ground(eye.x, eye.z) + 1.5 < eye.y < -1.0
            assert hypot(eye.x, eye.z) <= demo.RIM + 1e-3
            for x, z, radius, top in demo.OBSTACLES:
                assert eye.y > top or hypot(eye.x - x, eye.z - z) > radius + 1.0
        assert demo.glm.length(view.eye - start) > 5.0

    play(scenario)


def test_left_alone_the_submarine_tours_the_crater(demo, play):
    async def scenario(pilot, view, step):
        places = []
        for _ in range(12):
            step(5.0)
            places.append((view.eye.x, view.eye.z))
            assert view.state == "attract"
        path = sum(hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(places, places[1:]))
        assert path > 100.0
        assert max(hypot(x, z) for x, z in places) < demo.RIM
        # The sea dragon came out of its pit in the first minute.
        assert view.guides[-1].kind == demo.DRAGONS and view.clock > 55
        drawn = {key for key, drawing in view.drawings.items() if drawing.free}
        assert len({kind for kind, _, _ in drawn}) >= 5

    play(scenario)
