# -*- coding: utf-8 -*-
"""``demos/3d/sprite_wood.py``: the cutout switch, and the walk."""

from __future__ import annotations

import pytest
from pyglm import glm

from tests.tt3de.demo_harness import load_demo, picture
from tests.tt3de.demo_harness import play as play_demo

W, H = 100, 36


@pytest.fixture(scope="module")
def demo():
    return load_demo("3d/sprite_wood")


@pytest.fixture
def play(demo, monkeypatch):
    return lambda scenario: play_demo(monkeypatch, demo.SpriteWood, scenario, (W, H))


def same_frame_again(view) -> list:
    """The picture of the current moment: nothing moves without time."""
    view.update_step(0.0)
    view.before_render_step()
    view.rc.clear_canvas()
    view.rc.render(view.camera)
    return picture(view)


def test_every_drawing_is_a_rectangle_of_known_colors(demo):
    for drawing in (demo.PINE, demo.BIRCH, demo.BARE, demo.FERN, demo.MOON):
        width, height, pixels = demo.texels(drawing)
        assert len(pixels) == width * height
        empty = [pixel for pixel in pixels if pixel[3] == 0]
        assert 0 < len(empty) < len(pixels), "a sprite has a drawing and a hole"


def test_c_turns_the_cutout_of_every_sprite_off_and_on(demo, play):
    async def scenario(pilot, view, step):
        step(4)
        materials = view.rc.material_buffer
        assert view.cutout
        assert all(materials.is_cutout(m) for m in view.sprite_materials)
        assert not materials.is_cutout(view.ground_material)
        with_cutout = same_frame_again(view)

        await pilot.press("c")
        assert not view.cutout
        assert not any(materials.is_cutout(m) for m in view.sprite_materials)
        without = same_frame_again(view)

        await pilot.press("c")
        assert view.cutout
        assert same_frame_again(view) == with_cutout

        # Without the cutout, the empty part of the nearest sprite hides the
        # sprites behind: the sky or the ground shows there instead.
        hidden = [
            index for index, cell in enumerate(without) if cell != with_cutout[index]
        ]
        assert len(hidden) > 100, len(hidden)
        night = [round(channel * 255) for channel in demo.NIGHT]
        sky_instead = [index for index in hidden if is_color(without[index], night)]
        assert sky_instead, "the night sky shows where a sprite was"

    play(scenario)


def is_color(cell: dict, color: list[int], tolerance: int = 6) -> bool:
    """Both halves of ``cell`` have this color."""
    halves = (
        [cell["f_r"], cell["f_g"], cell["f_b"]],
        [cell["b_r"], cell["b_g"], cell["b_b"]],
    )
    return all(
        abs(channel - expected) <= tolerance
        for half in halves
        for channel, expected in zip(half, color)
    )


def test_the_walk_only_depends_on_the_time(demo, play):
    async def scenario(pilot, view, step):
        step(3)
        walked = glm.length(view.walked)
        # a wandering path is a little longer than the distance it covers
        assert 0.85 * demo.SPEED * 3 < walked <= demo.SPEED * 3.1, walked

        await pilot.press("space")
        place = glm.vec2(view.walked)
        step(1)
        assert view.walked == place, "space stops the walker"

        await pilot.press("space")
        step(1)
        assert view.walked != place

    play(scenario)


def test_the_arrows_turn_the_walker(play):
    async def scenario(pilot, view, step):
        step(1)
        assert view.heading == 0.0
        await pilot.press("right")
        step(0.5)
        right = view.heading
        assert right > 0.0
        await pilot.press("left")
        step(0.5)
        assert view.heading < right

    play(scenario)


def test_no_tree_stands_on_the_walker(demo, play):
    async def scenario(pilot, view, step):
        for _ in range(20):
            step(1)
            for quad, *_ in view.trees:
                # the quad is moved back by half its width, around its place
                place = quad.local_transform * glm.vec4(0.5, 0.0, 0.0, 1.0)
                assert glm.length(glm.vec2(place.x, place.z)) >= demo.ROOM - 1e-3

    play(scenario)
