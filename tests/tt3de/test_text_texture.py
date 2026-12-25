# -*- coding: utf-8 -*-
"""Text textures, in-place texture updates, and glyphs read from the alpha of a texture."""

import unittest

from pyglm import glm

from tt3de.glm_camera import GLMCamera, ViewportScaleMode
from tt3de.render_context_rust import RustRenderContext
from tt3de.tt3de import (
    TextureBufferPy,
    find_glyph_indices_py,
    get_glyph_set,
    glyph_indices,
    materials,
    toglyphmethod,
)
from tt3de.tt_2dnodes import TT2DUnitSquare

WIDTH, HEIGHT = 24, 6
GLYPHS = get_glyph_set()


def texel(buffer: TextureBufferPy, idx: int, col: int, row: int):
    width, height = buffer.get_wh_of(idx)
    return buffer.get_rgba_at(idx, (col + 0.5) / width, (row + 0.5) / height)


def text_of(buffer: TextureBufferPy, idx: int) -> list[str]:
    width, height = buffer.get_wh_of(idx)
    return [
        "".join(GLYPHS[texel(buffer, idx, col, row)[3]] for col in range(width))
        for row in range(height)
    ]


class Test_AddTextTexture(unittest.TestCase):
    def setUp(self):
        self.buffer = TextureBufferPy(4)

    def test_size_order_and_padding(self):
        idx = self.buffer.add_text_texture(["ab", "╭──╮", ""], color=(1, 2, 3))
        self.assertEqual(self.buffer.get_wh_of(idx), (4, 3))
        self.assertEqual(text_of(self.buffer, idx), ["ab  ", "╭──╮", "    "])
        self.assertEqual(
            texel(self.buffer, idx, 0, 0), (1, 2, 3, find_glyph_indices_py("a"))
        )

    def test_default_color_and_one_color_per_line(self):
        idx = self.buffer.add_text_texture(["a"])
        self.assertEqual(texel(self.buffer, idx, 0, 0)[:3], (255, 255, 255))
        idx = self.buffer.add_text_texture(["a", "b"], colors=[(9, 0, 0), (0, 8, 0)])
        self.assertEqual(texel(self.buffer, idx, 0, 0)[:3], (9, 0, 0))
        self.assertEqual(texel(self.buffer, idx, 0, 1)[:3], (0, 8, 0))

    def test_glyphs_are_not_interpolated(self):
        idx = self.buffer.add_text_texture(["a~"])
        self.assertEqual(
            self.buffer.get_rgba_at(idx, 0.4, 0.5)[3], find_glyph_indices_py("a")
        )

    def test_repeat(self):
        idx = self.buffer.add_text_texture(["ab"], repeat_width=True)
        self.assertEqual(
            self.buffer.get_rgba_at(idx, 1.25, 0.5)[3], find_glyph_indices_py("a")
        )

    def test_bad_text_is_refused(self):
        with self.assertRaises(ValueError) as ctx:
            self.buffer.add_text_texture(["abc", "dé"])
        self.assertIn("é", str(ctx.exception))
        for lines in ([], [""], ["", ""]):
            with self.assertRaises(ValueError):
                self.buffer.add_text_texture(lines)
        with self.assertRaises(ValueError):
            self.buffer.add_text_texture(["a", "b"], colors=[(0, 0, 0)])
        self.assertEqual(self.buffer.size(), 0)


class Test_FullBuffer(unittest.TestCase):
    def test_one_texture_too_many_is_a_value_error(self):
        buffer = TextureBufferPy(32, growable=False)
        pixels = [(1, 2, 3, 4)]
        for _ in range(32):
            idx = buffer.add_texture(1, 1, pixels)
        for add in (
            lambda: buffer.add_texture(1, 1, pixels),
            lambda: buffer.add_text_texture(["a"]),
            lambda: buffer.add_atlas_texture_from_iter(1, 1, pixels, 1, 1),
            lambda: buffer.add_noise_texture(1, 0),
        ):
            with self.assertRaises(ValueError) as ctx:
                add()
            self.assertEqual(str(ctx.exception), "texture buffer is full (32 slots)")
        self.assertEqual(buffer.size(), 32)
        buffer.update_texture(idx, [(5, 6, 7, 8)])
        self.assertEqual(buffer.get_rgba_at(idx, 0.5, 0.5), (5, 6, 7, 8))


class Test_UpdateTexture(unittest.TestCase):
    PIXELS = [(1, 2, 3, 4), (5, 6, 7, 8), (9, 10, 11, 12), (13, 14, 15, 16)]
    RAW = bytes(range(1, 17))

    def setUp(self):
        self.buffer = TextureBufferPy(4)

    def texels(self, idx: int) -> list:
        width, height = self.buffer.get_wh_of(idx)
        return [
            texel(self.buffer, idx, col, row)
            for row in range(height)
            for col in range(width)
        ]

    def test_add_texture_accepts_bytes(self):
        for pixels in (self.PIXELS, self.RAW, bytearray(self.RAW)):
            idx = self.buffer.add_texture(2, 2, pixels, filter_mode="nearest")
            self.assertEqual(self.texels(idx), self.PIXELS)

    def test_add_texture_refuses_a_wrong_size(self):
        for pixels in (self.PIXELS[:3], self.RAW[:12], self.RAW[:15]):
            with self.assertRaises(ValueError):
                self.buffer.add_texture(2, 2, pixels)
        with self.assertRaises(TypeError):
            self.buffer.add_texture(2, 2, "abcd")

    def test_update_in_place(self):
        idx = self.buffer.add_texture(2, 2, bytes(16), filter_mode="nearest")
        for pixels in (self.PIXELS, self.RAW, bytearray(self.RAW)):
            self.buffer.update_texture(idx, bytes(16))
            self.assertEqual(self.texels(idx), [(0, 0, 0, 0)] * 4)
            self.buffer.update_texture(idx, pixels)
            self.assertEqual(self.texels(idx), self.PIXELS)
        self.assertEqual(self.buffer.size(), 1)

    def test_update_of_a_full_size_texture(self):
        idx = self.buffer.add_texture(256, 256, bytes(256 * 256 * 4))
        self.buffer.update_texture(idx, bytes([7, 8, 9, 10]) * (256 * 256))
        self.assertEqual(self.buffer.get_rgba_at(idx, 0.5, 0.5), (7, 8, 9, 10))

    def test_update_errors(self):
        idx = self.buffer.add_texture(2, 2, self.PIXELS, filter_mode="nearest")
        for pixels in (self.PIXELS[:3], self.RAW + self.RAW, self.RAW[:15]):
            with self.assertRaises(ValueError):
                self.buffer.update_texture(idx, pixels)
        with self.assertRaises(ValueError):
            self.buffer.update_texture(idx + 1, self.PIXELS)
        noise = self.buffer.add_noise_texture(1, 0)
        with self.assertRaises(ValueError) as ctx:
            self.buffer.update_texture(noise, self.PIXELS)
        self.assertIn("noise", str(ctx.exception))
        atlas = self.buffer.add_atlas_texture_from_iter(2, 2, self.PIXELS, 1, 1)
        with self.assertRaises(ValueError):
            self.buffer.update_texture(atlas, self.PIXELS)
        self.assertEqual(self.texels(idx), self.PIXELS)

    def test_update_text(self):
        idx = self.buffer.add_text_texture(["abcd", "efgh", "ijkl"])
        self.buffer.update_text_texture(idx, ["", " ★"], colors=[(1, 1, 1), (2, 2, 2)])
        self.assertEqual(text_of(self.buffer, idx), ["    ", " ★  ", "    "])
        self.assertEqual(texel(self.buffer, idx, 1, 1)[:3], (2, 2, 2))
        self.buffer.update_text_texture(idx, [])
        self.assertEqual(text_of(self.buffer, idx), ["    "] * 3)

    def test_update_text_errors(self):
        idx = self.buffer.add_text_texture(["abcd", "efgh"])
        for lines in (["abcde"], ["a", "b", "c"], ["é"]):
            with self.assertRaises(ValueError):
                self.buffer.update_text_texture(idx, lines)
        self.assertEqual(text_of(self.buffer, idx), ["abcd", "efgh"])
        with self.assertRaises(ValueError):
            self.buffer.update_text_texture(idx + 1, ["a"])
        bilinear = self.buffer.add_texture(2, 2, self.PIXELS)
        with self.assertRaises(ValueError) as ctx:
            self.buffer.update_text_texture(bilinear, ["a"])
        self.assertIn("nearest", str(ctx.exception))


class Test_GlyphFromAlpha(unittest.TestCase):
    LINES = [
        "no shader needed!",
        " ╭────╮ ♫ ★ ░▒▓█▀",
        " │ <o> │",
        " ╰────╯",
        "",
        "                   last",
    ]

    def setUp(self):
        self.rc = RustRenderContext(WIDTH, HEIGHT)
        self.camera = GLMCamera(glm.vec3(0, 0, 0), WIDTH, HEIGHT)
        self.camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
        self.camera.set_zoom_2D(2.0)
        self.rc.material_buffer.add_static(
            (0, 0, 0), (10, 20, 30), find_glyph_indices_py(".")
        )
        self.lines = [line.ljust(WIDTH) for line in self.LINES]
        self.texture = self.rc.texture_buffer.add_text_texture(
            self.lines, color=(200, 100, 50)
        )

    def add_text(self, transparent: bool):
        """A square over the whole view, one texel per cell, first line on top."""
        material = self.rc.material_buffer.add_base_texture(
            materials.BaseTexturePy(
                albedo_texture_idx=self.texture,
                glyph_texture_idx=self.texture,
                back=False,
                glyph_method=toglyphmethod.ToGlyphMethodPyFromAlpha(),
                blend_mode="alpha_blend",
                glyph_policy="replace_from_shader",
            )
        )
        size = glm.vec3(WIDTH, -HEIGHT * self.camera.character_factor, 1)
        square = TT2DUnitSquare(
            transform=glm.translate(glm.vec3(0, 0, 0.5)) * glm.scale(size),
            material_id=material,
            centered=True,
        )
        square.transparent = transparent
        self.rc.append_root(square)

    def render(self) -> list[list[dict]]:
        self.rc.clear_canvas()
        self.rc.render(self.camera)
        return [
            [self.rc.drawing_buffer.get_canvas_cell(row, col) for col in range(WIDTH)]
            for row in range(HEIGHT)
        ]

    def test_opaque_square_draws_the_text(self):
        self.add_text(transparent=False)
        for line, cells in zip(self.lines, self.render()):
            for index, c in zip(glyph_indices(line), cells):
                front = (c["f_r"], c["f_g"], c["f_b"])
                if index == find_glyph_indices_py(" "):
                    # untouched: the cleared canvas
                    self.assertEqual(c["glyph"], 0)
                    self.assertEqual(front, (0, 0, 0))
                else:
                    self.assertEqual(c["glyph"], index)
                    self.assertEqual(front, (200, 100, 50))

    def assert_text_over_background(self, lines: list[str]):
        cells = self.render()
        drawn = ["".join(GLYPHS[c["glyph"]] for c in row) for row in cells]
        self.assertEqual(drawn, [line.replace(" ", ".") for line in lines])
        for row in cells:
            for c in row:
                self.assertEqual((c["b_r"], c["b_g"], c["b_b"]), (10, 20, 30))

    def test_transparent_square_keeps_what_is_behind_the_spaces(self):
        self.add_text(transparent=True)
        self.assert_text_over_background(self.lines)

    def test_updated_text_is_drawn_on_the_next_frame(self):
        self.add_text(transparent=True)
        self.render()
        self.rc.texture_buffer.update_text_texture(self.texture, ["", " bye"])
        lines = ["", " bye", "", "", "", ""]
        self.assert_text_over_background([line.ljust(WIDTH) for line in lines])


if __name__ == "__main__":
    unittest.main()
