# -*- coding: utf-8 -*-
"""``draw_text``: text written on the canvas after the render."""

import unittest

from pyglm import glm
from textual.geometry import Region

from tt3de.glm_camera import GLMCamera
from tt3de.render_context_rust import RustRenderContext
from tt3de.tt3de import DrawingBufferPy, find_glyph_indices_py, get_glyph_set

ROWS, COLS = 3, 5
OLD_FRONT = (9, 8, 7)
OLD_BACK = (40, 50, 60)


def make_buffer() -> DrawingBufferPy:
    """A canvas full of ``.`` in the old colors."""
    buffer = DrawingBufferPy(ROWS, COLS)
    dot = find_glyph_indices_py(".")
    for row in range(ROWS):
        for col in range(COLS):
            buffer.set_canvas_cell(row, col, (*OLD_FRONT, 255), (*OLD_BACK, 255), dot)
    return buffer


def drawn(buffer: DrawingBufferPy) -> list[str]:
    glyphs = get_glyph_set()
    return [
        "".join(
            glyphs[buffer.get_canvas_cell(row, col)["glyph"]] for col in range(COLS)
        )
        for row in range(ROWS)
    ]


def front(buffer: DrawingBufferPy, row: int, col: int) -> tuple[int, int, int]:
    cell = buffer.get_canvas_cell(row, col)
    return (cell["f_r"], cell["f_g"], cell["f_b"])


def back(buffer: DrawingBufferPy, row: int, col: int) -> tuple[int, int, int]:
    cell = buffer.get_canvas_cell(row, col)
    return (cell["b_r"], cell["b_g"], cell["b_b"])


class Test_DrawText(unittest.TestCase):
    def test_plain_write_is_white_and_keeps_the_back(self):
        buffer = make_buffer()
        self.assertEqual(buffer.draw_text(1, 2, "a╰"), 2)
        self.assertEqual(drawn(buffer), [".....", "..a╰.", "....."])
        self.assertEqual(front(buffer, 1, 2), (255, 255, 255))
        self.assertEqual(back(buffer, 1, 2), OLD_BACK)
        self.assertEqual(front(buffer, 1, 1), OLD_FRONT)

    def test_colors(self):
        buffer = make_buffer()
        buffer.draw_text(0, 0, "a", front=(1, 2, 3), back=(4, 5, 6))
        self.assertEqual(front(buffer, 0, 0), (1, 2, 3))
        self.assertEqual(back(buffer, 0, 0), (4, 5, 6))
        self.assertEqual(back(buffer, 0, 1), OLD_BACK)
        # rgba, as in set_canvas_cell
        buffer.draw_text(0, 0, "a", (10, 20, 30, 255), (70, 80, 90, 255))
        self.assertEqual(front(buffer, 0, 0), (10, 20, 30))
        self.assertEqual(back(buffer, 0, 0), (70, 80, 90))
        with self.assertRaises(ValueError):
            buffer.draw_text(0, 0, "a", front=(1, 2))

    def test_clipped_left_and_right(self):
        buffer = make_buffer()
        self.assertEqual(buffer.draw_text(1, -1, "abcdefgh"), 5)
        self.assertEqual(drawn(buffer), [".....", "bcdef", "....."])
        self.assertEqual(buffer.draw_text(0, COLS, "x"), 0)
        self.assertEqual(buffer.draw_text(0, -1, "x"), 0)

    def test_clipped_top_and_bottom(self):
        buffer = make_buffer()
        self.assertEqual(buffer.draw_text(-1, 0, "a\nb"), 1)
        self.assertEqual(buffer.draw_text(ROWS - 1, 0, "c\nd"), 1)
        self.assertEqual(drawn(buffer), ["b....", ".....", "c...."])

    def test_newline_returns_to_the_start_column(self):
        buffer = make_buffer()
        self.assertEqual(buffer.draw_text(0, 1, "ab\n\nc"), 3)
        self.assertEqual(drawn(buffer), [".ab..", ".....", ".c..."])

    def test_skip_spaces(self):
        buffer = make_buffer()
        self.assertEqual(buffer.draw_text(0, 0, "a b"), 3)
        self.assertEqual(
            buffer.draw_text(1, 0, "a b", back=(0, 0, 0), skip_spaces=True), 2
        )
        self.assertEqual(drawn(buffer), ["a b..", "a.b..", "....."])
        self.assertEqual(front(buffer, 1, 1), OLD_FRONT)
        self.assertEqual(back(buffer, 1, 1), OLD_BACK)

    def test_unknown_character_leaves_the_canvas_unchanged(self):
        buffer = make_buffer()
        with self.assertRaises(ValueError) as ctx:
            buffer.draw_text(0, 0, "abé")
        self.assertIn("é", str(ctx.exception))
        self.assertEqual(drawn(buffer), ["....."] * ROWS)
        self.assertEqual(front(buffer, 0, 0), OLD_FRONT)

    def test_text_written_after_the_render_is_exported(self):
        rc = RustRenderContext(12, 3)
        rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 1)
        rc.clear_canvas()
        rc.render(GLMCamera(glm.vec3(0, 0, 0), 12, 3))
        self.assertEqual(rc.draw_text(2, 1, "hint: q"), 7)
        strips = rc.to_textual_2(Region(0, 0, 12, 3))
        self.assertEqual(strips[2].text[1:8], "hint: q")


if __name__ == "__main__":
    unittest.main()
