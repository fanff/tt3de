# -*- coding: utf-8 -*-
"""``demos/3d/cryptex.py``: the rules, how a ring turns, and letters one can read."""

from __future__ import annotations

import pytest

from tests.tt3de.demo_harness import load_demo, picture
from tests.tt3de.demo_harness import play as play_demo


@pytest.fixture(scope="module")
def demo():
    return load_demo("3d/cryptex")


@pytest.fixture
def play(demo, monkeypatch):
    return lambda scenario, size=(120, 40): play_demo(
        monkeypatch, demo.Cryptex, scenario, size
    )


def start(view, answer):
    view.wake()
    view.new_word(answer)


# --- Rules ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("guess", "answer", "expected"),
    [
        # G: right place, Y: elsewhere, -: not in the word, or no copy left.
        ("ALLOY", "LLAMA", "YGY--"),
        ("LLAMA", "ALLOY", "YGY--"),
        ("GLYPH", "GLYPH", "GGGGG"),
        ("SPEED", "ERASE", "Y-YY-"),
        ("EERIE", "SPEED", "YY---"),
        ("GEESE", "THESE", "--GGG"),
        ("LEVEL", "HOTEL", "---GG"),
        ("TRAIN", "MOUSE", "-----"),
    ],
)
def test_marks_with_repeated_letters(demo, guess, answer, expected):
    signs = {demo.RIGHT: "G", demo.ELSEWHERE: "Y", demo.ABSENT: "-"}
    assert "".join(signs[m] for m in demo.marks(guess, answer)) == expected


def test_words(demo):
    assert len(demo.WORDS) > 200 and len(set(demo.WORDS)) == len(demo.WORDS)
    assert all(len(w) == 5 and set(w) <= set(demo.ALPHABET) for w in demo.WORDS)
    assert len(demo.FONT) == 26 and len({tuple(f) for f in demo.FONT.values()}) == 26


def test_what_the_rings_remember(demo):
    puzzle = demo.Puzzle("LLAMA")
    for ring, (letter, mark) in enumerate(zip("ALLOY", puzzle.submit("ALLOY"))):
        puzzle.learn(ring, letter, mark)
    assert puzzle.state(1, "L") == demo.RIGHT
    assert puzzle.state(0, "A") == puzzle.state(2, "L") == demo.ELSEWHERE
    assert puzzle.state(4, "A") == demo.PRESENT, "in the word, not tried here"
    assert all(puzzle.state(ring, "O") == demo.ABSENT for ring in range(5))
    assert puzzle.state(3, "B") == demo.UNKNOWN
    assert puzzle.possible() == [
        w for w in demo.WORDS if demo.marks("ALLOY", w) == demo.marks("ALLOY", "LLAMA")
    ]


def test_a_letter_with_no_copy_left_is_not_absent_everywhere(demo):
    puzzle = demo.Puzzle("THESE")
    for ring, (letter, mark) in enumerate(zip("GEESE", puzzle.submit("GEESE"))):
        puzzle.learn(ring, letter, mark)
    assert puzzle.state(1, "E") == demo.ABSENT
    assert puzzle.state(0, "E") == demo.PRESENT


def test_hints_cost_a_try_and_never_the_last_one(demo):
    puzzle = demo.Puzzle("GLYPH")
    for ring in range(5):
        assert puzzle.hint() == ring
        puzzle.learn(ring, "GLYPH"[ring], demo.RIGHT)
        assert not puzzle.won and not puzzle.lost
    assert puzzle.hint() is None and len(puzzle.tries) == demo.TRIES - 1


# --- Rings ---------------------------------------------------------------------------


def turn(ring, seconds, fps=24):
    path = []
    for _ in range(round(seconds * fps)):
        ring.step(1 / fps)
        path.append(ring.position)
    return path


def test_a_ring_takes_the_shortest_way(demo):
    for first, last, way in (
        ("Z", "A", 1),
        ("A", "Z", -1),
        ("C", "F", 3),
        ("X", "C", 5),
    ):
        ring = demo.Ring(demo.ALPHABET.index(first) + 5 * demo.N)
        before = ring.position
        ring.go(last)
        path = turn(ring, 2)
        assert ring.position - before == pytest.approx(way, abs=0.02)
        assert ring.letter == last and ring.still
        assert max(abs(p - before) for p in path) < abs(way) + 1


def test_a_typed_letter_makes_a_full_turn(demo):
    for letter, way in (("C", 28), ("Y", -28), ("A", 26)):
        ring = demo.Ring()
        ring.go(letter, turns=1)
        turn(ring, 0.8)
        assert ring.letter == letter
        assert ring.position == pytest.approx(way, abs=0.1)


@pytest.mark.parametrize("fps", [10, 24, 60])
def test_a_thrown_ring_slows_down_and_clicks_into_place(demo, fps):
    ring = demo.Ring()
    ring.throw(25.0)
    path = turn(ring, 5, fps)
    assert ring.still and ring.position == pytest.approx(round(ring.position), abs=0.02)
    assert 10 < ring.position < 20
    assert all(a <= b + 0.3 for a, b in zip(path, path[1:])), "it never jumps back"


# --- View ----------------------------------------------------------------------------


@pytest.mark.parametrize("size", [(80, 24), (120, 40), (200, 56)])
def test_the_word_is_drawn_with_its_own_letters(demo, play, size):
    async def scenario(pilot, view, step):
        start(view, "TRAIN")
        await pilot.press(*"house")
        assert view.word == "HOUSE"
        step(2)
        cells, w = picture(view), size[0]
        zoom = int(view.zoom)
        assert zoom >= size[0] // 80
        middle = view.arrow_row
        for char in "HOUSE":
            glyph = demo.find_glyph_indices_py(char)
            found = {
                (r, c)
                for r in range(middle - 3 * zoom, middle + 3 * zoom + 1)
                for c in range(w)
                if cells[r * w + c]["glyph"] == glyph
            }
            # Every point of the font is exactly 2 x 1 cells, times the zoom.
            points = sum(line.bit_count() for line in demo.FONT[char])
            assert len(found) == points * 2 * zoom * zoom, char
            rows = sorted({r for r, _ in found})
            assert rows == list(range(rows[0], rows[0] + 5 * zoom))

    play(scenario, size)


def test_typing_and_a_try_ring_by_ring(demo, play):
    async def scenario(pilot, view, step):
        start(view, "LLAMA")
        await pilot.press(*"allpy", "backspace", "o", "Y")
        assert view.word == "ALLOY" and view.picked == 4
        await pilot.press("enter")
        assert view.phase == "reveal"
        shown = []
        for _ in range(24 * 3):
            step()
            shown.append(view.shown)
        assert shown[0] == 0 and set(shown) == {0, 1, 2, 3, 4, 5}, "one at a time"
        assert view.phase == "play" and view.picked == 0 and view.word == "ALLOY"
        step(1)
        green, yellow = (view.tints[11 * 5 + ring] for ring in (1, 2))
        assert green[:3] == demo.METALS[demo.RIGHT][0]
        assert yellow[:3] == demo.METALS[demo.ELSEWHERE][0]
        # Typing at once does not wait for the end of the turns.
        await pilot.press("enter", "l")
        assert view.phase == "play" and view.word[0] == "L"
        assert len(view.puzzle.tries) == 2

    play(scenario)


def test_the_cylinder_opens(demo, play):
    async def scenario(pilot, view, step):
        start(view, "GLYPH")
        await pilot.press(*"glyph", "enter")
        step(5)
        assert view.phase == "won" and view.streak == 1 and view.open > 0.9
        cells, w = picture(view), view.size.width
        light = sum(c["b_r"] > 120 and c["b_g"] > 90 and c["b_b"] < 120 for c in cells)
        assert light > 40
        # The word stays whole on the screen.
        row = cells[view.arrow_row * w : (view.arrow_row + 1) * w]
        glyphs = {c["glyph"] for c in row}
        assert {demo.find_glyph_indices_py(c) for c in "GLYPH"} <= glyphs
        await pilot.press("enter")
        step(2)
        assert view.phase == "play" and view.open < 0.05 and not view.puzzle.tries
        assert not view.flying

    play(scenario)


def test_the_answer_is_shown_at_the_end(demo, play):
    async def scenario(pilot, view, step):
        start(view, "GLYPH")
        view.streak = 3
        await pilot.press(*"zebra")
        for _ in range(demo.TRIES):
            assert view.phase == "play"
            await pilot.press("enter")
            step(3)
        assert view.phase == "lost" and view.streak == 0
        step(3)
        assert view.word == "GLYPH" and all(ring.still for ring in view.rings)
        await pilot.press("a", "tab", "up")
        assert view.word == "GLYPH", "the game is over"
        await pilot.press("enter")
        assert view.phase == "play" and not view.puzzle.tries

    play(scenario)


def test_hint_key(demo, play):
    async def scenario(pilot, view, step):
        start(view, "GLYPH")
        await pilot.press("tab")
        step(2)
        assert view.word[0] == "G" and len(view.puzzle.tries) == 1
        assert view.puzzle.state(0, "G") == demo.RIGHT
        assert view.has_focus

    play(scenario)


@pytest.mark.parametrize("size", [(80, 24), (120, 40)])
def test_the_mouse_turns_the_ring_below_it(demo, play, size):
    async def scenario(pilot, view, step):
        start(view, "GLYPH")
        step(2)
        w, h = size
        x = round(w / 2 + view.pitch_columns)
        before = [ring.position for ring in view.rings]
        await pilot.mouse_down(demo.Cryptex, offset=(x, h // 2))
        assert view.picked == 3
        await pilot.hover(demo.Cryptex, offset=(x, h // 2 + 5))
        step()
        moved = before[3] - view.rings[3].position
        wanted = 5 / view.rows_per_letter
        assert 0 < moved < 0.4 * wanted, "a heavy ring starts slowly"
        step(1)
        assert before[3] - view.rings[3].position == pytest.approx(wanted, abs=0.05)
        await pilot.hover(demo.Cryptex, offset=(x, h // 2 - 4))
        step(0.1)
        await pilot.mouse_up(demo.Cryptex, offset=(x, h // 2 - 4))
        assert view.rings[3].speed > 5, "it keeps turning"
        step(4)
        assert view.rings[3].still
        others = [ring.position for i, ring in enumerate(view.rings) if i != 3]
        assert others == before[:3] + before[4:]

    play(scenario, size)


def test_arrows(demo, play):
    async def scenario(pilot, view, step):
        start(view, "GLYPH")
        word = view.word
        await pilot.press("left")
        assert view.picked == 4
        await pilot.press("up", "up", "down", "up")
        assert view.word[:4] == word[:4]
        a, b = (demo.ALPHABET.index(w[4]) for w in (word, view.word))
        assert (b - a) % 26 == 2

    play(scenario)


def test_attract_mode(demo, play):
    async def scenario(pilot, view, step):
        step(9)
        assert view.auto and view.phase == "won", "it opens in the first ten seconds"
        words = {view.puzzle.answer}
        for _ in range(100):
            step(0.5)
            words.add(view.puzzle.answer)
        assert view.auto and len(words) >= 3
        await pilot.press("k")
        assert not view.auto and view.word[0] == "K" and not view.puzzle.tries
        step(demo.IDLE - 1)
        assert not view.auto
        step(2)
        assert view.auto

    play(scenario)


def test_the_player_who_knows_the_list_wins(demo):
    rng = demo.Random(1)
    for answer in rng.sample(demo.WORDS, 25):
        puzzle = demo.Puzzle(answer)
        while not puzzle.won and not puzzle.lost:
            puzzle.submit(rng.choice(puzzle.possible()))
        assert puzzle.won
