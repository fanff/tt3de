# -*- coding: utf-8 -*-
"""The game of ``demos/3d/glyph_lens.py``: hidden letters, input, and a full round."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path

import pytest
from textual.app import App

import tt3de.textual_standalone as standalone

PATH = Path(__file__).resolve().parents[2] / "demos" / "3d" / "glyph_lens.py"
DT = 1 / 24
W, H = 100, 36


@pytest.fixture(scope="module")
def demo():
    spec = importlib.util.spec_from_file_location("glyph_lens_under_test", PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    yield module
    del sys.modules[spec.name]


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def play(demo, monkeypatch):
    """Run ``scenario(pilot, view, step)`` on a mounted view with a simulated clock."""
    clock = Clock()
    monkeypatch.setattr(standalone, "time", clock)

    def run(scenario):
        async def main():
            class Host(App):
                def compose(self):
                    yield demo.GlyphLens()

            app = Host()
            async with app.run_test(size=(W, H)) as pilot:
                view = app.query_one(demo.GlyphLens)
                view.focus()

                def step(seconds: float = DT) -> None:
                    for _ in range(max(1, round(seconds / DT))):
                        clock.now += DT
                        view.update_frame()
                        view.last_frame_time = clock.now

                step()
                await scenario(pilot, view, step)

        asyncio.run(main())

    return run


def picture(view) -> list:
    buffer = view.rc.drawing_buffer
    return [buffer.get_canvas_cell(r, c) for r in range(H) for c in range(W)]


def test_a_letter_shows_in_its_style_only(demo, play):
    async def scenario(pilot, view, step):
        await pilot.press("left")
        step(3)
        textures = view.rc.texture_buffer
        blank = demo.mask_pixels("GLYPH", [-1] * 5)
        for number in range(len(demo.OBJECTS)):
            view.object = number
            for hidden in range(len(demo.STYLES)):
                view.outer = view.inner = hidden
                shown = {}
                for style in (None, *range(len(demo.STYLES))):
                    pixels = blank
                    if style is not None:
                        pixels = demo.mask_pixels("GLYPH", [style] * 5)
                    textures.update_texture(view.mask, pixels)
                    # The same frame again: nothing moves without time.
                    view.update_step(0.0)
                    view.before_render_step()
                    view.rc.clear_canvas()
                    view.rc.render(view.camera)
                    shown[style] = picture(view)
                for style in range(len(demo.STYLES)):
                    same = shown[style] == shown[None]
                    assert same == (style != hidden), (number, hidden, style)

    play(scenario)


def test_a_guess_takes_the_letters_and_not_the_shortcuts(demo, play):
    async def scenario(pilot, view, step):
        assert view.state == "attract"
        await pilot.press("space")
        assert view.state == "play"
        before = (view.object, view.outer, view.inner)

        ends_at = view.ends_at
        wrong = "OOOOO"
        await pilot.press("enter", "space", "tab", *wrong.lower(), "o", "enter")
        assert (view.object, view.outer, view.inner) == before
        assert view.ends_at == ends_at - demo.PENALTY
        assert view.guess is None and view.state == "play"

        # Too short: cancelled, at no cost.
        await pilot.press("enter", "a", "b", "backspace", "enter")
        assert view.guess is None and view.ends_at == ends_at - demo.PENALTY

        for number in range(demo.ROUNDS):
            assert view.round == number and view.state == "play"
            await pilot.press("enter", *view.word.lower(), "enter")
            step(3)
        assert view.state == "over" and view.score > 0

        await pilot.press("o")
        assert view.state == "play" and view.round == 0

    play(scenario)


def test_the_clock_and_the_idle_time_end_a_game(demo, play):
    async def scenario(pilot, view, step):
        await pilot.press("space")
        view.ends_at = view.time_since_start() + 1
        step(2)
        assert view.state == "over" and view.score == 0
        step(demo.IDLE)
        assert view.state == "attract"

    play(scenario)


def test_the_footer_keeps_its_clicks(demo, play):
    async def scenario(pilot, view, step):
        await pilot.click(demo.GlyphLens, offset=(20, 10))
        assert view.state == "play"
        view.start_attract()
        mouse = view.mouse
        empty = (W - 3, 0)  # right of the last key
        await pilot.hover(demo.GameFooter, offset=empty)
        await pilot.click(demo.GameFooter, offset=empty)
        assert view.state == "attract" and view.mouse == mouse
        # On a key, the click runs its action.
        inner = view.inner
        await pilot.click(demo.GameFooter, offset=(3, 0))
        assert view.state == "play" and view.inner != inner and view.mouse == mouse

    play(scenario)


def test_a_word_is_solved_with_the_lens_in_less_than_two_minutes(demo, play):
    """A simple player: aim at a letter that faces the camera and try every style."""

    async def scenario(pilot, view, step):
        for number in range(len(demo.OBJECTS)):
            view.start_attract()
            await pilot.press("left")
            view.object = number
            start = view.time_since_start()
            while view.state == "play":
                assert view.time_since_start() - start < 120, demo.OBJECTS[number][0]
                view.last_input = view.time_since_start()
                cells = [view.letter_cell(i) for i in range(5) if not view.found[i]]
                cell = next((c for c in cells if c is not None), None)
                if cell is not None:
                    view.mouse = (round(cell.x), round(cell.y))
                view.action_lens_style()
                step(0.6)
            assert view.state == "solved"

    play(scenario)


def test_the_ring_is_a_closed_line_around_the_cells_of_the_lens(demo):
    for rows in range(demo.LENS_MIN, demo.LENS_MAX + 1):
        ring = {
            (row, col + k): c
            for row, col, text in demo.ring_text(rows)
            for k, c in enumerate(text)
        }
        top = -(rows - 1) / 2
        inside = {
            (r, c)
            for r in range(rows)
            for c in range(-2 * rows, 2 * rows + 1)
            if c * c / 4 + (top + r) ** 2 < demo.lens_radius2(rows)
        }
        assert not inside & set(ring)
        # Every side neighbour of an inside cell is inside or on the ring.
        for r, c in inside:
            for cell in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
                assert cell in inside or cell in ring, (rows, cell)
