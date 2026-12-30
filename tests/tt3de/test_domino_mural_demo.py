# -*- coding: utf-8 -*-
"""``demos/3d/domino_mural.py``: the wave, the levels, and a picture that stays hidden."""

from __future__ import annotations

import pytest

from tests.tt3de.demo_harness import load_demo, picture
from tests.tt3de.demo_harness import play as play_demo


@pytest.fixture(scope="module")
def demo():
    return load_demo("3d/domino_mural")


@pytest.fixture
def play(demo, monkeypatch):
    return lambda scenario, size=(120, 40): play_demo(
        monkeypatch, demo.DominoMural, scenario, size
    )


def row(demo, text, **options):
    pieces = {(i, 0): char for i, char in enumerate(text) if char != " "}
    return demo.Dominoes(pieces, **{"all_ways": False, **options})


def run(dominoes, seconds, fps=24):
    for _ in range(round(seconds * fps)):
        dominoes.step(1 / fps)
    return dominoes


def attempt(demo, level, spares, pushes, fps=24):
    """Play a level: spare dominoes, then pushes with their moment."""
    left, top = demo.level_corner(level)
    pieces, gaps = demo.level_pieces(level)
    for c, r in spares:
        assert (left + c, top + r) in gaps
        pieces[left + c, top + r] = demo.NORMAL
    dominoes = demo.Dominoes(pieces, all_ways=False)
    for moment, (c, r) in sorted(pushes):
        run(dominoes, moment - dominoes.time, fps)
        assert dominoes.push((left + c, top + r)), "it is already on the ground"
    return run(dominoes, 12, fps)


# --- Rules ---------------------------------------------------------------------------


@pytest.mark.parametrize("number", range(10))
def test_every_level_is_solved_by_its_answer(demo, number):
    level = demo.LEVELS[number]
    spares, pushes = level.answer
    assert len(demo.LEVELS) == 10
    assert len(spares) <= level.spares and len(pushes) <= level.pushes
    for fps in (10, 24, 60):
        dominoes = attempt(demo, level, spares, pushes, fps)
        assert dominoes.fallen == len(dominoes.pieces)
    # Nothing is given for free: each push and each spare domino is needed.
    for k in range(len(spares)):
        less = attempt(demo, level, spares[:k] + spares[k + 1 :], pushes)
        assert less.fallen < len(less.pieces)
    for k in range(len(pushes)):
        less = attempt(demo, level, spares, pushes[:k] + pushes[k + 1 :])
        assert less.fallen < len(less.pieces)


@pytest.mark.parametrize("number", [8, 9])
def test_the_last_levels_need_the_right_moment(demo, number):
    level = demo.LEVELS[number]
    spares, pushes = level.answer
    at_once = attempt(demo, level, spares, [(0, cell) for _, cell in pushes])
    assert at_once.fallen < len(at_once.pieces)


def test_levels_fit_on_the_table(demo):
    for level in demo.LEVELS:
        pieces, gaps = demo.level_pieces(level)
        assert all(0 <= i < demo.COLS and 0 <= j < demo.ROWS for i, j in pieces)
        assert set(pieces.values()) <= set(".X#~")
        assert len(gaps) >= level.spares


def test_a_gap_stops_the_wave_and_a_slow_one_takes_twice_the_time(demo):
    broken = row(demo, "... ...")
    broken.push((0, 0))
    assert run(broken, 5).fallen == 3 and not broken.waiting and not broken.done

    def last(text):
        dominoes = row(demo, text)
        dominoes.push((0, 0))
        return run(dominoes, 5).began[len(text) - 1, 0]

    assert last("~~~~.") == pytest.approx(2 * last("....."))


def test_a_heavy_one_needs_two_pushes_close_together(demo):
    for wait, falls in ((0.5, True), (1.5, False)):
        dominoes = row(demo, "#")
        dominoes.push((0, 0))
        assert run(dominoes, wait).fallen == 0
        dominoes.push((0, 0))
        assert dominoes.fallen == falls
    # The late push counts as a new first one.
    dominoes.push((0, 0))
    assert dominoes.fallen == 1


def test_a_splitter_starts_the_row_in_front(demo):
    for kind, fallen in ((demo.SPLITTER, 4), (demo.NORMAL, 2)):
        pieces = {(0, 0): kind, (1, 0): ".", (0, 1): ".", (1, 1): "."}
        dominoes = demo.Dominoes(pieces, all_ways=False)
        dominoes.push((0, 0))
        assert run(dominoes, 3).fallen == fallen


def test_the_wave_does_not_depend_on_the_frame_rate(demo):
    began = []
    for fps in (7, 24, 60):
        cells = {(i, j): "." for i in range(demo.COLS) for j in range(demo.ROWS)}
        dominoes = demo.Dominoes(cells)
        dominoes.push((3, 7))
        began.append(run(dominoes, 6, fps).began)
        assert dominoes.fallen == 180
    for other in began[1:]:
        assert other == pytest.approx(began[0])


# --- Pictures ------------------------------------------------------------------------


def test_every_letter_and_digit_can_be_written(demo):
    assert set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789") <= set(demo.FONT)
    for word in ("I", "TT3DE", "WWWWWW"):
        art = demo.word_picture(word)
        assert len(art) == demo.ART_W * demo.ART_H
        assert set(word) <= {char for char, _ in art}


def test_nobody_sees_the_picture_before_the_wave(demo, play):
    async def scenario(pilot, view, step):
        view.wake()

        def screen():
            return [(c["f_r"], c["b_r"], c["b_b"], c["glyph"]) for c in picture(view)]

        view.show_picture(0)
        step(3)
        standing = screen()
        for number in range(1, len(demo.PICTURES)):
            view.show_picture(number)
            step(3)
            assert screen() == standing
        view.show_picture(0, "SECRET")
        step(3)
        assert screen() == standing
        view.push((0, 0))
        step(8)
        assert screen() != standing

    play(scenario)


@pytest.mark.parametrize("size", [(80, 24), (120, 40), (200, 56)])
def test_the_fallen_dominoes_show_the_picture(demo, play, size):
    async def scenario(pilot, view, step):
        view.wake()
        view.show_picture(0)
        view.push((0, 0))
        step(9)
        assert view.dominoes.done
        cells = picture(view)
        heart = demo.find_glyph_indices_py("♥")
        w, h = size
        places = [(k % w, k // w) for k, c in enumerate(cells) if c["glyph"] == heart]
        assert len(places) > 0.08 * w * h
        middle = sum(x for x, _ in places) / len(places)
        assert abs(middle - w / 2) < 0.06 * w
        # Wide at the top, and a point at the bottom: it is not upside down.
        rows = sorted({y for _, y in places})
        wide = [sum(y == line for _, y in places) for line in rows]
        assert wide[len(wide) // 4] > 2 * wide[-1]

    play(scenario, size)


# --- View ----------------------------------------------------------------------------


@pytest.mark.parametrize("size", [(80, 24), (120, 40), (200, 56)])
def test_a_click_pushes_the_domino_under_the_mouse(demo, play, size):
    async def scenario(pilot, view, step):
        view.wake()
        for cell in ((10, 8), (2, 6), (17, 3)):
            view.show_picture(0)
            step(3)
            face = demo.place(cell) + demo.glm.vec3(0, demo.HEIGHT * 0.5, 0)
            await pilot.click(demo.DominoMural, offset=view.cell_of(face))
            assert list(view.dominoes.began) == [cell]

    play(scenario, size)


def test_a_level_is_played_with_the_mouse(demo, play):
    async def scenario(pilot, view, step):
        await pilot.press("g", "n")
        level = view.puzzle
        assert level is demo.LEVELS[1]
        step(2)
        left, top = demo.level_corner(level)
        (spare,), ((_, start),) = level.answer
        assert not view.shapes[left + spare[0], top].local_transform[3].z > -100

        async def click(cell, height):
            point = demo.place((left + cell[0], top + cell[1]))
            offset = view.cell_of(point + demo.glm.vec3(0, height, 0))
            await pilot.click(demo.DominoMural, offset=offset)
            step()

        await click(spare, 0.1)
        assert view.spares == 0 and view.pushes == 1 and not view.gaps
        assert view.shapes[left + spare[0], top].local_transform[3].z > -100
        await click(start, 0.7)
        assert view.pushes == 0
        await click((8, 0), 0.7)
        assert list(view.dominoes.began)[0] == (left, top), "no push left"
        step(6)
        assert view.dominoes.done and view.solved == {1}

    play(scenario)


def test_a_word_is_typed(demo, play):
    async def scenario(pilot, view, step):
        await pilot.press("w")
        # Letters that are also bindings, a space that is not allowed, too many of them.
        await pilot.press(*"gnsrxx", "space", "backspace", "backspace", *"3dtoolong")
        assert view.typing == "GNSR3D" and not view.puzzle and not view.slow
        await pilot.press("enter")
        assert view.typing is None and view.title == '"GNSR3D"'
        assert view.picture == demo.texels(demo.word_picture("GNSR3D"))
        await pilot.press("space")
        step(8)
        assert view.dominoes.done
        await pilot.press("w", "enter")
        assert view.typing is None and view.title == '"GNSR3D"'

    play(scenario)


def test_only_the_dominoes_that_move_are_updated(demo, play, monkeypatch):
    async def scenario(pilot, view, step):
        view.wake()
        updates = []
        original = type(view.shapes[0, 0]).set_local_transform

        def counted(shape, *args):
            updates.append(shape)
            return original(shape, *args)

        view.push((0, 0))
        monkeypatch.setattr(type(view.shapes[0, 0]), "set_local_transform", counted)
        most = 0
        for _ in range(24 * 8):
            updates.clear()
            step()
            most = max(most, len(updates))
        assert view.dominoes.done and not updates
        assert 5 < most < 90

    play(scenario)


def test_time_runs_backwards(demo, play):
    async def scenario(pilot, view, step):
        view.wake()
        view.push((5, 5))
        step(1.2)
        fallen = view.dominoes.fallen
        assert 20 < fallen < 180
        await pilot.press("r")
        step(0.2)
        assert view.backwards and sum(map(view.dominoes.angle, view.shapes)) > 0
        step(2)
        assert not view.backwards and not view.dominoes.began
        for cell, shape in view.shapes.items():
            standing = demo.glm.translate(demo.place(cell))
            assert shape.local_transform == standing

    play(scenario)


def test_slow_motion(demo, play):
    async def scenario(pilot, view, step):
        view.wake()
        step()
        time = view.dominoes.time
        await pilot.press("s")
        step(4)
        assert view.dominoes.time - time == pytest.approx(1, abs=0.05)
        assert view.slow and not view.auto

    play(scenario)


def test_attract_mode(demo, play):
    async def scenario(pilot, view, step):
        step(4)
        assert view.auto and view.dominoes.fallen > 60, "the wave comes at once"
        for _ in range(60):
            step(0.5)
            if view.shown == 2:
                break
        assert view.shown == 2 and view.auto
        await pilot.press("space")
        assert not view.auto and view.dominoes.fallen == 1
        step(demo.IDLE - 2)
        assert not view.auto and view.dominoes.done
        step(3)
        assert view.auto

    play(scenario)
