# -*- coding: utf-8 -*-
"""``demos/2d/glyph_rain.py``: the pages, the cycle, the lens and the families."""

from __future__ import annotations

import pytest

from tests.tt3de.demo_harness import load_demo, picture, play
from tt3de.tt3de import get_glyph_set, glyph_indices

W, H = 100, 36
GLYPHS = get_glyph_set()


@pytest.fixture(scope="module")
def demo():
    return load_demo("2d/glyph_rain")


def rows(view) -> list[str]:
    cells = "".join(GLYPHS[cell["glyph"]] for cell in picture(view))
    return [cells[r * W : (r + 1) * W] for r in range(H)]


def go_to(demo, view, page: int, age: float) -> None:
    """Show a page at a moment of its cycle."""
    view.skipped = page * demo.CYCLE + age - view.time_since_start()
    view.update_frame()


def text_box(demo, view) -> list[str]:
    left, top = (W - len(demo.TEXT[0])) // 2, (H - len(demo.TEXT)) // 2
    lines = rows(view)[top : top + len(demo.TEXT)]
    return [line[left : left + len(demo.TEXT[0])] for line in lines]


def test_the_text_is_decoded_then_washed_away(demo, monkeypatch):
    async def scenario(pilot, view, step):
        right = {}
        for age in (demo.RAIN / 2, demo.RAIN + demo.DEVELOP * 0.6, demo.CYCLE - 0.01):
            go_to(demo, view, 1, age)
            letters = [
                shown == wanted
                for line, source in zip(text_box(demo, view), demo.TEXT)
                for shown, wanted in zip(line, source)
                if wanted != " "
            ]
            right[age] = sum(letters) / len(letters)
        only_rain, half, washed = right.values()
        assert only_rain < 0.1 and 0.2 < half < 0.95 and washed < 0.1
        for age in (demo.RAIN + demo.DEVELOP, demo.RAIN + demo.DEVELOP + demo.HOLD):
            go_to(demo, view, 1, age)
            assert text_box(demo, view) == demo.TEXT

    play(monkeypatch, demo.GlyphRain, scenario, (W, H))


def test_a_picture_uses_the_ramp(demo, monkeypatch):
    async def scenario(pilot, view, step):
        for ramp in demo.RAMPS:
            go_to(demo, view, 0, demo.RAIN + demo.DEVELOP + 1.0)
            middle = rows(view)[H // 2][W // 2 - 20 : W // 2 + 20]
            assert set(middle) <= set(ramp) and len(set(middle)) > 2, middle
            await pilot.press("m")

    play(monkeypatch, demo.GlyphRain, scenario, (W, H))


def test_the_lens_shows_the_page_through_the_rain(demo, monkeypatch):
    async def scenario(pilot, view, step):
        view.lens = 30
        await pilot.hover(demo.GlyphRain, offset=(W // 2, H // 2))
        go_to(demo, view, 1, 0.1)
        assert text_box(demo, view) == demo.TEXT
        view.lens = 0
        view.update_frame()
        assert text_box(demo, view) != demo.TEXT

    play(monkeypatch, demo.GlyphRain, scenario, (W, H))


def test_the_rain_uses_the_glyphs_of_its_families_only(demo, monkeypatch):
    async def scenario(pilot, view, step):
        for families in demo.FAMILY_SETS:
            go_to(demo, view, 0, 0.5)
            used = {glyph for line in rows(view) for glyph in line}
            assert used <= set("".join(families)) and len(used) > 10
            await pilot.press("c")

    play(monkeypatch, demo.GlyphRain, scenario, (W, H))


def test_space_goes_to_the_next_page(demo, monkeypatch):
    async def scenario(pilot, view, step):
        await pilot.press("space")  # during the first rain: the page to come
        assert view.page_clock() == pytest.approx(demo.RAIN, abs=1e-3)
        step(3.0)
        for page in range(1, 6):
            await pilot.press("space")
            number, age = divmod(view.page_clock() + 1e-6, demo.CYCLE)
            assert (number, age) == (page, pytest.approx(demo.RAIN, abs=1e-3))
            step(3.0)

    play(monkeypatch, demo.GlyphRain, scenario, (W, H))


def test_families_are_side_by_side_in_the_glyph_table(demo):
    for family in {family for families in demo.FAMILY_SETS for family in families}:
        first, *_ = indices = glyph_indices(family)
        assert indices == list(range(first, first + len(family)))
