# -*- coding: utf-8 -*-
"""``demos/3d/popup_book.py``: cards unfold and stay sharp, every note can be found."""

from __future__ import annotations

import pytest
from pyglm import glm

from tests.tt3de.demo_harness import load_demo, picture
from tests.tt3de.demo_harness import play as play_demo
from tt3de.tt3de import find_glyph_indices_py


@pytest.fixture(scope="module")
def demo():
    return load_demo("3d/popup_book")


@pytest.fixture
def play(demo, monkeypatch):
    return lambda scenario, size=(120, 40): play_demo(
        monkeypatch, demo.PopupBook, scenario, size
    )


def open_at(view, step, leaf, look=0.0):
    """Hold the book at a page, seen from one side."""
    view.wake()
    view.leaf, view.leaf_goal = leaf, None
    view.look = glm.vec2(look, 0)
    step(3)


def rows(view):
    cells, width = picture(view), view.size.width
    return [
        [cell["glyph"] for cell in cells[i : i + width]]
        for i in range(0, len(cells), width)
    ]


def shows(view, text):
    wanted = [find_glyph_indices_py(c) for c in text]
    n = len(wanted)
    return any(
        row[i : i + n] == wanted for row in rows(view) for i in range(len(row) - n + 1)
    )


@pytest.mark.parametrize("size", [(80, 24), (120, 40), (200, 56)])
def test_cards_are_sharp_and_the_story_is_legible(demo, play, size):
    async def scenario(pilot, view, step):
        open_at(view, step, 0.0)
        for line in demo.FOX.strip("\n").split("\n")[1:]:
            assert shows(view, line.strip()), line
        for k, (_, story) in enumerate(demo.STORY[:-1]):
            open_at(view, step, float(k))
            step(2)
            for line in demo.wrap(story, min(size[0] - 4, 76)):
                assert shows(view, line), line

    play(scenario, size)


def test_only_the_open_spread_is_out_and_it_folds_with_the_page(demo, play):
    async def scenario(pilot, view, step):
        for leaf in (0.0, 1.0, 1.3, 1.8, 4.0):
            open_at(view, step, leaf)
            for k, shapes in enumerate(view.shapes):
                parked = {s.local_transform[3].z < -50 for _, s, _ in shapes}
                assert parked == {k != view.spread}
        lean = []  # height of the top of a card that stands on the page
        for leaf in (1.0, 0.8, 0.7, 0.6):
            open_at(view, step, leaf)
            top = view.shapes[1][1][1].local_transform * glm.vec4(0, 1, 0, 0)
            lean.append(top.y / glm.length(top))
        assert lean[0] > 0.999
        assert lean == sorted(lean, reverse=True) and lean[-1] < 0.5

    play(scenario)


def test_twelve_notes_make_the_dragon_sing(demo, play):
    async def scenario(pilot, view, step):
        open_at(view, step, 4.0)
        assert not view.singing
        for spread, notes in enumerate(demo.NOTES):
            for i, (how, side, _, _) in enumerate(notes):
                open_at(view, step, float(spread))
                view.tab_out = False
                step(2)
                assert view.note_place(i) is None, "hidden at first"
                if how == "side":
                    open_at(view, step, float(spread), look=0.95 * side)
                elif how == "tab":
                    await pilot.press("space")
                    step(2)
                else:
                    open_at(view, step, spread + 0.3)
                place = view.note_place(i)
                assert place is not None
                x, y = (int(v) for v in view.cell_of(place))
                near = [row[x - 1 : x + 2] for row in rows(view)[y - 1 : y + 2]]
                assert find_glyph_indices_py("♪") in sum(near, []), (spread, how)
                view.pick(x, y)
                assert view.found[spread][i]
        assert view.count_found() == demo.TOTAL_NOTES == 12
        open_at(view, step, 4.0)
        assert view.singing

    play(scenario)


def test_a_page_stays_where_the_hand_leaves_it(demo, play):
    async def scenario(pilot, view, step):
        await pilot.press("right")
        step(3)
        assert view.leaf == 1.0
        await pilot.mouse_down(demo.PopupBook, offset=(80, 20))
        for x in range(79, 49, -1):
            await pilot.hover(demo.PopupBook, offset=(x, 20))
        await pilot.mouse_up(demo.PopupBook, offset=(50, 20))
        step(2)
        assert 1.2 < view.leaf < 1.8
        held = view.leaf
        step(3)
        assert view.leaf == held
        await pilot.press("left")
        step(3)
        assert view.leaf == 1.0

    play(scenario)


def test_night_lights_the_windows(demo, play):
    def lit(view):
        lamp = find_glyph_indices_py("o")
        return sum(
            c["glyph"] == lamp and c["b_r"] > 90 > c["b_b"] for c in picture(view)
        )

    async def scenario(pilot, view, step):
        open_at(view, step, 3.0)
        assert lit(view) == 0
        await pilot.press("space")
        step(0.8)
        some = lit(view)
        step(3)
        assert 0 < some < lit(view)
        await pilot.press("space")
        step(4)
        assert lit(view) == 0
        await pilot.press("n")
        step(3)
        assert lit(view) > 10

    play(scenario)


def test_attract_mode_reads_the_whole_book(demo, play):
    async def scenario(pilot, view, step):
        seen = set()
        for _ in range(40):
            step(0.5)
            seen.add(view.spread)
        assert view.state == "attract" and seen == set(range(5))
        await pilot.press("n")
        assert view.state == "read"
        step(demo.IDLE + 1)
        assert view.state == "attract"

    play(scenario)
