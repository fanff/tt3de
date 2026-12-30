# -*- coding: utf-8 -*-
"""A text sprite that is partly outside of the view shows the right characters."""

import unittest

from pyglm import glm

from tt3de.glm_camera import GLMCamera, ViewportScaleMode
from tt3de.render_context_rust import RustRenderContext
from tt3de.tt3de import find_glyph_indices_py, get_glyph_set, materials, toglyphmethod
from tt3de.tt_2dnodes import TT2DUnitSquare

WIDTH, HEIGHT = 30, 10
SPRITE = ["ABCDEFGHI", "abcdefghi", "123456789"]
WIDE_SPRITE = [
    "".join(chr(ord("A") + (row * 7 + col) % 26) for col in range(WIDTH + 7))
    for row in range(HEIGHT + 3)
]
GLYPHS = get_glyph_set()
BACKGROUND = "."


class Test_SpriteEdgeClip(unittest.TestCase):
    def setUp(self):
        self.rc = RustRenderContext(WIDTH, HEIGHT)
        self.camera = GLMCamera(glm.vec3(0, 0, 0), WIDTH, HEIGHT)
        self.camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
        self.camera.set_zoom_2D(2.0)
        self.camera.set_character_factor(1.0)  # one world unit is one cell
        self.rc.material_buffer.add_static(
            (0, 0, 0), (0, 0, 0), find_glyph_indices_py(BACKGROUND)
        )

    def add_sprite(self, lines: list[str]) -> TT2DUnitSquare:
        texture = self.rc.texture_buffer.add_text_texture(lines)
        material = self.rc.material_buffer.add_base_texture(
            materials.BaseTexturePy(
                albedo_texture_idx=texture,
                glyph_texture_idx=texture,
                back=False,
                glyph_method=toglyphmethod.ToGlyphMethodPyFromAlpha(),
                blend_mode="alpha_blend",
                glyph_policy="replace_from_shader",
            )
        )
        sprite = TT2DUnitSquare(material_id=material)
        sprite.transparent = True
        self.rc.append_root(sprite)
        return sprite

    def wrong_cells(
        self, sprite: TT2DUnitSquare, lines: list[str], col: int, row: int
    ) -> list[tuple]:
        """Draws the sprite with its top left cell at (col, row) and compares the view."""
        width, height = len(lines[0]), len(lines)
        # y grows upwards; the negative height puts the first line on top
        sprite.set_local_transform(
            glm.translate(glm.vec3(col - WIDTH / 2, HEIGHT / 2 - row, 0.5))
            * glm.scale(glm.vec3(width, -height, 1))
        )
        self.rc.clear_canvas()
        self.rc.render(self.camera)
        wrong = []
        for r in range(HEIGHT):
            for c in range(WIDTH):
                inside = 0 <= r - row < height and 0 <= c - col < width
                expected = lines[r - row][c - col] if inside else BACKGROUND
                cell = self.rc.drawing_buffer.get_canvas_cell(r, c)
                drawn = GLYPHS[cell["glyph"]]
                if drawn != expected:
                    wrong.append((r, c, expected, drawn))
        return wrong

    def check(self, lines: list[str], cols, rows):
        sprite = self.add_sprite(lines)
        failures = {}
        for row in rows:
            for col in cols:
                wrong = self.wrong_cells(sprite, lines, col, row)
                if wrong:
                    failures[(col, row)] = wrong
        first = next(iter(failures.items()), None)
        self.assertEqual(
            len(failures),
            0,
            f"first bad (col, row): (row, col, expected, drawn) {first}",
        )

    def test_inside(self):
        self.check(SPRITE, range(0, WIDTH - 9 + 1), range(0, HEIGHT - 3 + 1))

    def test_left_edge(self):
        self.check(SPRITE, range(-9, 0), range(0, HEIGHT - 3 + 1))

    def test_right_edge(self):
        self.check(SPRITE, range(WIDTH - 8, WIDTH + 1), range(0, HEIGHT - 3 + 1))

    def test_top_edge(self):
        self.check(SPRITE, range(0, WIDTH - 9 + 1), range(-3, 0))

    def test_bottom_edge(self):
        self.check(SPRITE, range(0, WIDTH - 9 + 1), range(HEIGHT - 2, HEIGHT + 1))

    def test_corners(self):
        cols = [*range(-9, 0), *range(WIDTH - 8, WIDTH + 1)]
        rows = [*range(-3, 0), *range(HEIGHT - 2, HEIGHT + 1)]
        self.check(SPRITE, cols, rows)

    def test_sprite_larger_than_the_view(self):
        self.check(WIDE_SPRITE, range(-9, 3), range(-5, 3))


if __name__ == "__main__":
    unittest.main()
