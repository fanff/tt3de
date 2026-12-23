# -*- coding: utf-8 -*-
"""Canvas export used by the Textual widgets: merged segments and pre-rendered rows."""

import random
import unittest

from rich.console import Console
from textual.geometry import Region
from textual.strip import Strip

from tt3de.render_context_rust import RustRenderContext
from tt3de.textual.prerendered_strip import (
    PRERENDER_SUPPORTED,
    PrerenderedStrip,
    console_is_truecolor,
    segments_from_ansi,
)
from tt3de.tt3de import DrawingBufferPy

TRUECOLOR = Console(color_system="truecolor", force_terminal=True)

REGIONS = (
    Region(0, 0, 30, 12),  # the whole canvas
    Region(5, 3, 40, 20),  # larger than the canvas on both axes
    Region(28, 11, 4, 3),  # mostly outside
)


def cells_of_segments(rows):
    """(glyph, front rgb, back rgb) per cell, for rows of segments."""
    out = []
    for row in rows:
        cells = []
        for text, style, _ in row:
            for char in text:
                cells.append(
                    (char, tuple(style.color.triplet), tuple(style.bgcolor.triplet))
                )
        out.append(cells)
    return out


def random_canvas(bits_front: int, bits_back: int, seed: int = 1) -> RustRenderContext:
    rng = random.Random(seed)
    rc = RustRenderContext(30, 12)
    db = rc.drawing_buffer
    db.set_bit_size_front(bits_front, bits_front, bits_front)
    db.set_bit_size_back(bits_back, 8, bits_back)
    for r in range(12):
        for c in range(30):
            if rng.random() < 0.5:
                front = (rng.randrange(256),) * 3 + (255,)
                back = (rng.randrange(4) * 60, 9, 200, 255)
                db.set_canvas_cell(r, c, front, back, rng.randrange(256))
    return rc


class TestMergedSegments(unittest.TestCase):
    def test_same_cells_as_to_textual_2(self):
        for bits in (1, 4, 7, 8):
            db = random_canvas(bits, bits).drawing_buffer
            for reg in REGIONS:
                box = (reg.x, reg.x + reg.width, reg.y, reg.y + reg.height)
                merged = db.to_textual_strips(*box)
                self.assertEqual(
                    cells_of_segments(merged),
                    cells_of_segments(db.to_textual_2(*box)),
                    (bits, reg),
                )

    def test_runs_are_merged(self):
        db = DrawingBufferPy(max_row=2, max_col=6)
        db.hard_clear(1.0)
        red, blue, black = (255, 0, 0, 255), (0, 0, 255, 255), (0, 0, 0, 255)
        for c, glyph in enumerate((0, 1, 2)):
            db.set_canvas_cell(0, c, red, black, glyph)
        for c in (3, 4, 5):
            db.set_canvas_cell(0, c, blue, black, 3)
        rows = db.to_textual_strips(0, 6, 0, 2)
        self.assertEqual([seg.text for seg in rows[0]], ["! '", "###"])
        self.assertEqual(len(rows[1]), 1)
        self.assertEqual(len(rows[1][0].text), 6)

    def test_setting_the_same_depth_keeps_the_styles(self):
        db = random_canvas(7, 7).drawing_buffer
        db.to_textual_strips(0, 30, 0, 12)
        count = db.get_style_cache_size()
        self.assertGreater(count, 0)
        db.set_bit_size_front(7, 7, 7)
        db.set_bit_size_back(7, 8, 7)
        self.assertEqual(db.get_style_cache_size(), count)
        db.set_bit_size_front(6, 7, 7)
        self.assertEqual(db.get_style_cache_size(), 0)

    def test_style_cache_is_bounded(self):
        db = DrawingBufferPy(max_row=1, max_col=256)
        db.hard_clear(1.0)
        db.set_bit_size_front(8, 8, 8)
        db.set_bit_size_back(8, 8, 8)
        for g in range(160):
            for c in range(256):
                db.set_canvas_cell(0, c, (c, g, 0, 255), (0, 0, 0, 255), 0)
            row = db.to_textual_strips(0, 256, 0, 1)[0]
            self.assertEqual(len(row), 256)
        # 40960 distinct styles went through, two generations of 16384 at most stay
        self.assertLessEqual(db.get_style_cache_size(), 2 * 16384)


class TestPrerenderedRows(unittest.TestCase):
    def test_text_is_what_textual_renders(self):
        for bits in (1, 4, 7, 8):
            db = random_canvas(bits, bits).drawing_buffer
            for reg in REGIONS:
                box = (reg.x, reg.x + reg.width, reg.y, reg.y + reg.height)
                texts = db.to_textual_ansi(*box)
                rows = db.to_textual_strips(*box)
                self.assertEqual(len(texts), reg.height)
                for text, row in zip(texts, rows):
                    self.assertEqual(text, Strip(row).render(TRUECOLOR), (bits, reg))

    def test_segments_from_ansi_round_trip(self):
        db = random_canvas(7, 5).drawing_buffer
        texts = db.to_textual_ansi(0, 34, 0, 14)
        rows = db.to_textual_strips(0, 34, 0, 14)
        for text, row in zip(texts, rows):
            self.assertEqual(segments_from_ansi(text), list(row))

    def test_m_glyph_is_not_taken_for_the_end_of_the_codes(self):
        db = DrawingBufferPy(max_row=1, max_col=3)
        db.hard_clear(1.0)
        from tt3de.tt3de import find_glyph_indices_py

        m = find_glyph_indices_py("m")
        for c in range(3):
            db.set_canvas_cell(0, c, (255, 0, 0, 255), (0, 0, 0, 255), m)
        (text,) = db.to_textual_ansi(0, 3, 0, 1)
        (segment,) = segments_from_ansi(text)
        self.assertEqual(segment.text, "mmm")


@unittest.skipUnless(PRERENDER_SUPPORTED, "this Textual has no Strip render cache")
class TestPrerenderedStrip(unittest.TestCase):
    def test_behaves_as_the_plain_strip(self):
        for bits in (4, 7):
            rc = random_canvas(bits, bits)
            for reg in REGIONS:
                pre = rc.to_textual_2(reg, prerender=True)
                plain = rc.to_textual_2(reg)
                self.assertEqual(len(pre), reg.height)
                w = reg.width
                for a, b in zip(pre, plain):
                    self.assertIs(type(a), PrerenderedStrip)
                    self.assertIs(type(b), Strip)
                    # what Textual does to draw a row that nothing overlaps
                    self.assertEqual(a.cell_length, w)
                    self.assertIs(a.divide([w])[0], a)
                    self.assertEqual(a.render(TRUECOLOR), b.render(TRUECOLOR))
                    self.assertEqual(a.cell_count, b.cell_count)
                    self.assertFalse(a.segments_built)
                    # what it does when the row is cut, cropped, joined, compared
                    cuts = [1, w // 2, w]
                    self.assertEqual(
                        [s.render(TRUECOLOR) for s in a.divide(cuts)],
                        [s.render(TRUECOLOR) for s in b.divide(cuts)],
                    )
                    self.assertTrue(a.segments_built)
                    self.assertEqual(a.crop(1, w - 1), b.crop(1, w - 1))
                    self.assertEqual(list(a), list(b))
                    self.assertEqual(a, b)
                    self.assertEqual(a.text, b.text)
                    self.assertEqual(
                        Strip.join([a, a]).render(TRUECOLOR),
                        Strip.join([b, b]).render(TRUECOLOR),
                    )

    def test_default_export_has_plain_strips(self):
        rc = random_canvas(4, 4)
        for strip in rc.to_textual_2(Region(0, 0, 30, 12)):
            self.assertIs(type(strip), Strip)
            self.assertEqual(strip.cell_length, 30)

    def test_console_is_truecolor(self):
        self.assertTrue(console_is_truecolor(TRUECOLOR))
        self.assertFalse(
            console_is_truecolor(Console(color_system="256", force_terminal=True))
        )
        self.assertFalse(
            console_is_truecolor(Console(color_system="standard", force_terminal=True))
        )


if __name__ == "__main__":
    unittest.main()
