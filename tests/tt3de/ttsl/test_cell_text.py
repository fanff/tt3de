# -*- coding: utf-8 -*-
"""``int(x)``, ``tt_FragCoord`` and ``tt_Resolution`` in a rendered scene."""

import unittest
from textwrap import dedent

from pyglm import glm

from tt3de.glm_camera import GLMCamera, ViewportScaleMode
from tt3de.render_context_rust import RustRenderContext
from tt3de.tt3de import get_glyph_set, glyph_indices, materials
from tt3de.tt_2dnodes import TT2DUnitSquare
from tt3de.ttsl.compiler import CompileError, all_passes_compilation

WIDTH, HEIGHT = 24, 6


def render_full_view(src: str, entry: str, globals_dict: dict, values: dict):
    """Render one shader over a whole ``WIDTH`` x ``HEIGHT`` view; return ``(rc, glyph rows)``."""
    rc = RustRenderContext(WIDTH, HEIGHT)
    camera = GLMCamera(glm.vec3(0, 0, 0), WIDTH, HEIGHT)
    camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
    camera.set_zoom_2D(2.0)
    rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 1)
    values = dict(values)
    texture = values.pop("texture", None)
    if texture is not None:
        values["u_tex"] = rc.texture_buffer.add_texture(
            WIDTH, HEIGHT, texture, False, False, "nearest"
        )
    bytecode, registers = all_passes_compilation(src, entry, globals_dict)
    for name, value in values.items():
        registers.set_variable(name, value)
    material = rc.material_buffer.add_shader(
        materials.ShaderPy(
            bytecode,
            register_seed=registers.get_register_list(),
            ssa_json=registers.ssa_json(),
        )
    )
    rc.append_root(
        TT2DUnitSquare(
            transform=glm.translate(glm.vec3(0, 0, 0.5))
            * glm.scale(glm.vec3(WIDTH * 4, HEIGHT * 8, 1)),
            material_id=material,
            centered=True,
        )
    )
    rc.clear_canvas()
    rc.render(camera)
    return rc


def cell(rc, row: int, col: int) -> dict:
    return rc.drawing_buffer.get_canvas_cell(row, col)


class Test_IntConversion(unittest.TestCase):
    def test_text_stored_in_a_texture_is_drawn_exactly(self):
        # alpha of a texel = index of the glyph to draw in that cell
        lines = ["int(x) reads a glyph", " ╭────╮ ♫ ★ ░▒▓█", " │ <o> │", " ╰────╯", "", ""]
        lines = [line.ljust(WIDTH) for line in lines]
        texture = [
            (255, 255, 255, index) for line in lines for index in glyph_indices(line)
        ]
        src = dedent(
            """
            def text(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
                uv: vec2 = vec2((tt_FragCoord.x + 0.5) / tt_Resolution.x, (tt_FragCoord.y + 0.5) / tt_Resolution.y)
                s: vec4 = tt_texture(u_tex, uv)
                c: vec4 = vec4(s.x, s.y, s.z, 1.0)
                return (c, c, int(s.w * 255.0 + 0.5))
            """
        )
        rc = render_full_view(
            src, "text", {"tt_Resolution": glm.vec2, "u_tex": int}, {"texture": texture}
        )
        glyphs = get_glyph_set()
        drawn = [
            "".join(glyphs[cell(rc, row, col)["glyph"]] for col in range(WIDTH))
            for row in range(HEIGHT)
        ]
        self.assertEqual(drawn, lines)

    def test_int_goes_toward_zero(self):
        src = dedent(
            """
            def trunc(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
                c: vec4 = vec4(1.0, 1.0, 1.0, 1.0)
                return (c, c, int(u_value))
            """
        )
        for value, expected in ((41.99, 41), (230.0, 230), (7.01, 7)):
            rc = render_full_view(src, "trunc", {"u_value": float}, {"u_value": value})
            self.assertEqual(cell(rc, 2, 3)["glyph"], expected)

    def test_int_of_an_int_is_kept(self):
        src = dedent(
            """
            def same(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
                c: vec4 = vec4(1.0, 1.0, 1.0, 1.0)
                return (c, c, int(u_glyph))
            """
        )
        rc = render_full_view(src, "same", {"u_glyph": int}, {"u_glyph": 42})
        self.assertEqual(cell(rc, 0, 0)["glyph"], 42)

    def test_int_of_a_vector_is_refused(self):
        src = dedent(
            """
            def bad(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
                c: vec4 = vec4(1.0, 1.0, 1.0, 1.0)
                return (c, c, int(tt_TexCoord0))
            """
        )
        with self.assertRaises(CompileError) as ctx:
            all_passes_compilation(src, "bad", {})
        self.assertIn("int expects a float or an int", str(ctx.exception))


class Test_FragCoordAndResolution(unittest.TestCase):
    SRC = dedent(
        """
        def where(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
            front: vec4 = vec4(tt_FragCoord.x / 256.0, tt_FragCoord.y / 256.0, 0.0, 1.0)
            back: vec4 = vec4(tt_Resolution.x / 256.0, tt_Resolution.y / 256.0, 0.0, 1.0)
            return (front, back, 0)
        """
    )

    def test_every_cell_gets_its_column_and_row_and_the_view_size(self):
        rc = render_full_view(self.SRC, "where", {"tt_Resolution": glm.vec2}, {})
        for row in range(HEIGHT):  # row 0 is the top row
            for col in range(WIDTH):
                c = cell(rc, row, col)
                self.assertEqual((c["f_r"], c["f_g"]), (col, row))
                self.assertEqual((c["b_r"], c["b_g"]), (WIDTH, HEIGHT))


if __name__ == "__main__":
    unittest.main()
