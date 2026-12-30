# -*- coding: utf-8 -*-
"""``tt_texel(texture, col, row)``: exact texel reads in a rendered scene."""

import unittest

from pyglm import glm

from tt3de.glm_camera import GLMCamera, ViewportScaleMode
from tt3de.render_context_rust import RustRenderContext
from tt3de.tt3de import get_glyph_set, materials
from tt3de.tt_2dnodes import TT2DUnitSquare
from tt3de.ttsl.compiler import CompileError, all_passes_compilation

WIDTH, HEIGHT = 24, 6
TEX_W, TEX_H = 3, 2
# red = column, green = row, blue = 7, alpha = 10 * row + col
PIXELS = [
    (col, row, 7, 10 * row + col) for row in range(TEX_H) for col in range(TEX_W)
]


def shader(texel: str) -> str:
    return (
        "def entry(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:\n"
        "    col: int = int(tt_FragCoord.x)\n"
        "    row: int = int(tt_FragCoord.y)\n"
        f"    s: vec4 = {texel}\n"
        "    c: vec4 = vec4(s.x, s.y, s.z, 1.0)\n"
        "    return (c, c, int(s.w * 255.0 + 0.5))\n"
    )


def render_full_view(texel: str, add_texture):
    """Render ``texel`` over the whole view; ``add_texture(buffer)`` gives ``u_tex``."""
    rc = RustRenderContext(WIDTH, HEIGHT)
    camera = GLMCamera(glm.vec3(0, 0, 0), WIDTH, HEIGHT)
    camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
    camera.set_zoom_2D(2.0)
    rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 1)
    bytecode, registers = all_passes_compilation(
        shader(texel), "entry", {"u_tex": int}
    )
    registers.set_variable("u_tex", add_texture(rc.texture_buffer))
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


def clamped(value: int, size: int) -> int:
    return max(0, min(value, size - 1))


def wrapped(value: int, size: int) -> int:
    return value % size


class Test_Texel(unittest.TestCase):
    def check(self, texel, position, repeat=(False, False), filter_mode="nearest"):
        """Each cell must show the texel at ``position(col, row)``."""
        rc = render_full_view(
            texel,
            lambda buffer: buffer.add_texture(
                TEX_W, TEX_H, PIXELS, *repeat, filter_mode
            ),
        )
        for row in range(HEIGHT):
            for col in range(WIDTH):
                x, y = position(col, row)
                c = rc.drawing_buffer.get_canvas_cell(row, col)
                got = (c["f_r"], c["f_g"], c["f_b"], c["glyph"])
                self.assertEqual(got, (x, y, 7, 10 * y + x), (col, row))

    def test_each_texel_exactly_whatever_the_filter(self):
        for filter_mode in ("nearest", "bilinear"):
            self.check(
                "tt_texel(u_tex, col, row)",
                lambda col, row: (clamped(col, TEX_W), clamped(row, TEX_H)),
                filter_mode=filter_mode,
            )

    def test_neighbour(self):
        self.check(
            "tt_texel(u_tex, col + 1, row)",
            lambda col, row: (clamped(col + 1, TEX_W), clamped(row, TEX_H)),
        )

    def test_out_of_range_follows_the_repeat_flag_of_each_axis(self):
        for repeat_x in (False, True):
            for repeat_y in (False, True):
                resolve_x = wrapped if repeat_x else clamped
                resolve_y = wrapped if repeat_y else clamped
                self.check(
                    "tt_texel(u_tex, col - 10, row - 3)",
                    lambda col, row: (
                        resolve_x(col - 10, TEX_W),
                        resolve_y(row - 3, TEX_H),
                    ),
                    repeat=(repeat_x, repeat_y),
                )

    def test_float_position_goes_toward_zero(self):
        self.check("tt_texel(u_tex, 1.9, 1.2)", lambda col, row: (1, 1))
        self.check(
            "tt_texel(u_tex, 0.0 - 0.9, 0)",
            lambda col, row: (0, 0),
            repeat=(True, True),
        )

    def test_glyphs_of_a_text_texture(self):
        lines = ["one texel per cell", " ╭────╮ ♫ ★ ░▒▓█", " │ <o> │", " ╰────╯", "", "."]
        lines = [line.ljust(WIDTH) for line in lines]
        rc = render_full_view(
            "tt_texel(u_tex, col, row)", lambda buffer: buffer.add_text_texture(lines)
        )
        glyphs = get_glyph_set()
        drawn = [
            "".join(
                glyphs[rc.drawing_buffer.get_canvas_cell(row, col)["glyph"]]
                for col in range(WIDTH)
            )
            for row in range(HEIGHT)
        ]
        self.assertEqual(drawn, lines)

    def test_a_slot_without_texels_is_opaque_black(self):
        def missing(buffer):
            return 5

        def noise(buffer):
            return buffer.add_noise_texture(1, 0)

        for add_texture in (missing, noise):
            rc = render_full_view("tt_texel(u_tex, col, row)", add_texture)
            c = rc.drawing_buffer.get_canvas_cell(2, 3)
            self.assertEqual(
                (c["f_r"], c["f_g"], c["f_b"], c["glyph"]), (0, 0, 0, 255)
            )

    def test_bad_arguments_are_refused(self):
        for texel, message in (
            ("tt_texel(u_tex, col)", "expects 3 arguments"),
            ("tt_texel(1.0, col, row)", "first argument must be int"),
            ("tt_texel(u_tex, tt_FragCoord, row)", "col must be"),
            ("tt_texel(u_tex, col, tt_FragCoord)", "row must be"),
        ):
            with self.assertRaises(CompileError) as ctx:
                all_passes_compilation(shader(texel), "entry", {"u_tex": int})
            self.assertIn(message, str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
