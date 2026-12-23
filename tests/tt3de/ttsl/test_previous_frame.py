# -*- coding: utf-8 -*-
"""``tt_previousFront``, ``tt_previousBack``, ``tt_previousGlyph``: the previous frame."""

import unittest
from textwrap import dedent

from pyglm import glm

from tt3de.glm_camera import GLMCamera, ViewportScaleMode
from tt3de.render_context_rust import RustRenderContext
from tt3de.tt3de import glyph_indices, materials
from tt3de.tt_2dnodes import TT2DUnitSquare
from tt3de.ttsl.compiler import CompileError, all_passes_compilation

WIDTH, HEIGHT = 12, 7
SPACE = glyph_indices(" ")[0]


class FullView:
    """One shader over a whole view, rendered frame by frame as the widgets do."""

    def __init__(self, src: str, entry: str, globals_dict=None, threads=8):
        self.rc = RustRenderContext(WIDTH, HEIGHT, material_parallel_threads=threads)
        self.camera = GLMCamera(glm.vec3(0, 0, 0), WIDTH, HEIGHT)
        self.camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
        self.camera.set_zoom_2D(2.0)
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 1)
        bytecode, registers = all_passes_compilation(
            dedent(src), entry, globals_dict or {}
        )
        self.material = self.rc.material_buffer.add_shader(
            materials.ShaderPy(
                bytecode,
                register_seed=registers.get_register_list(),
                ssa_json=registers.ssa_json(),
            )
        )
        self.rc.append_root(
            TT2DUnitSquare(
                transform=glm.translate(glm.vec3(0, 0, 0.5))
                * glm.scale(glm.vec3(WIDTH * 4, HEIGHT * 8, 1)),
                material_id=self.material,
                centered=True,
            )
        )

    def frame(self, count: int = 1) -> None:
        for _ in range(count):
            self.rc.clear_canvas()
            self.rc.render(self.camera)

    def set_uniform(self, name: str, value) -> None:
        self.rc.material_buffer.set_shader_uniform(self.material, name, value)

    def cell(self, row: int, col: int) -> dict:
        return self.rc.drawing_buffer.get_canvas_cell(row, col)

    def channel(self, name: str) -> list[list[int]]:
        return [[self.cell(r, c)[name] for c in range(WIDTH)] for r in range(HEIGHT)]


UV = (
    "vec2((tt_FragCoord.x + 0.5) / tt_Resolution.x, "
    "(tt_FragCoord.y + 0.5) / tt_Resolution.y)"
)
RESOLUTION = {"tt_Resolution": glm.vec2}

COUNTER = f"""
def counter(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    before: vec4 = tt_previousFront({UV})
    c: vec4 = vec4(before.x + 1.0 / 256.0, 0.0, 0.0, 1.0)
    return (c, c, 1)
"""


class Test_PreviousFrame(unittest.TestCase):
    def test_counter_adds_one_per_frame(self):
        for threads in (None, 8):
            view = FullView(COUNTER, "counter", RESOLUTION, threads)
            for expected in range(1, 21):
                view.frame()
                self.assertEqual(
                    view.channel("f_r"), [[expected] * WIDTH] * HEIGHT, f"{threads=}"
                )

    def test_every_channel_value_is_kept_exactly(self):
        # returning what was read gives back the same bytes
        src = """
        def keep(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
            return (tt_previousFrontAt(tt_FragCoord), tt_previousBackAt(tt_FragCoord), tt_previousGlyphAt(tt_FragCoord))
        """
        view = FullView(src, "keep")
        view.frame()
        values = [(3 * i + 1, 255 - 3 * i, i) for i in range(WIDTH * HEIGHT)]
        for i, (front, back, glyph) in enumerate(values):
            view.rc.drawing_buffer.set_canvas_cell(
                i // WIDTH, i % WIDTH, (front, 0, 255, 255), (0, back, 1, 255), glyph
            )
        view.frame(3)
        for i, (front, back, glyph) in enumerate(values):
            c = view.cell(i // WIDTH, i % WIDTH)
            self.assertEqual((c["f_r"], c["f_g"], c["f_b"]), (front, 0, 255))
            self.assertEqual((c["b_r"], c["b_g"], c["b_b"]), (0, back, 1))
            self.assertEqual(c["glyph"], glyph)

    def test_first_frame_reads_zeros_and_a_space(self):
        src = f"""
        def first(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
            uv: vec2 = {UV}
            f: vec4 = tt_previousFront(uv)
            b: vec4 = tt_previousBack(uv)
            return (vec4(f.x, f.y, f.z + f.w, 1.0), vec4(b.x, b.y, b.z + b.w, 1.0), tt_previousGlyph(uv))
        """
        view = FullView(src, "first", RESOLUTION)
        view.frame()
        for row in range(HEIGHT):
            for col in range(WIDTH):
                c = view.cell(row, col)
                self.assertEqual(c.pop("glyph"), SPACE)
                self.assertEqual(set(c.values()), {0})

    def test_resize_starts_again_from_zero(self):
        view = FullView(COUNTER, "counter", RESOLUTION)
        view.frame(5)
        view.rc.update_wh(WIDTH + 2, HEIGHT)
        view.rc.update_wh(WIDTH, HEIGHT)
        view.frame()
        self.assertEqual(view.cell(3, 3)["f_r"], 1)

    def test_clearing_twice_keeps_the_previous_frame(self):
        view = FullView(COUNTER, "counter", RESOLUTION)
        view.frame(2)
        view.rc.clear_canvas()
        view.frame()
        self.assertEqual(view.cell(3, 3)["f_r"], 3)

    def test_trail_fades_behind_a_moving_dot(self):
        src = """
        def trail(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
            old: vec4 = tt_previousFrontAt(tt_FragCoord)
            level: float = old.x * 0.5
            if abs(tt_FragCoord.x - u_x) < 0.5:
                level = 1.0
            c: vec4 = vec4(level, level, level, 1.0)
            return (c, c, 1)
        """
        view = FullView(src, "trail", {"u_x": float})
        for x in range(4):
            view.set_uniform("u_x", float(x))
            view.frame()
        levels = view.channel("f_r")[2]
        # a byte b is read as b / 256: 255 * 0.5 = 127.5 -> 127, then 63, then 31
        self.assertEqual(levels[:5], [31, 63, 127, 255, 0])
        view.set_uniform("u_x", -10.0)
        view.frame(10)
        self.assertEqual(view.channel("f_r"), [[0] * WIDTH] * HEIGHT)

    def test_a_fade_factor_close_to_one_still_reaches_zero(self):
        src = """
        def fade(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
            level: float = tt_previousFrontAt(tt_FragCoord).x * 0.999
            if u_on > 0.5:
                level = 1.0
            c: vec4 = vec4(level, level, level, 1.0)
            return (c, c, 1)
        """
        view = FullView(src, "fade", {"u_on": float})
        view.set_uniform("u_on", 1.0)
        view.frame()
        self.assertEqual(view.cell(0, 0)["f_r"], 255)
        view.set_uniform("u_on", 0.0)
        view.frame()
        self.assertEqual(view.cell(0, 0)["f_r"], 254)  # one step lost per frame
        view.frame(254)
        self.assertEqual(view.channel("f_r"), [[0] * WIDTH] * HEIGHT)

    def test_glyphs_move_one_cell_to_the_right(self):
        src = """
        def shift(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
            c: vec4 = vec4(1.0, 1.0, 1.0, 1.0)
            if tt_FragCoord.x < 0.5:
                return (c, c, 1)
            left: vec2 = vec2((tt_FragCoord.x - 0.5) / tt_Resolution.x, (tt_FragCoord.y + 0.5) / tt_Resolution.y)
            return (c, c, tt_previousGlyph(left))
        """
        view = FullView(src, "shift", RESOLUTION)
        view.frame()
        # text drawn after the render belongs to the finished frame
        view.rc.draw_text(4, 0, "Hey")
        view.frame(5)
        rows = view.channel("glyph")
        self.assertEqual(rows[4], glyph_indices("     Hey".ljust(WIDTH)))
        self.assertEqual(rows[3], [SPACE] * WIDTH)

    def test_reads_are_clamped_at_the_edges(self):
        src = """
        def edges(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
            c: vec4 = vec4(1.0, 1.0, 1.0, 1.0)
            if tt_FragCoord.y < 0.5:
                return (c, c, tt_previousGlyph(vec2(-3.0, -3.0)))
            if tt_FragCoord.y < 1.5:
                return (c, c, tt_previousGlyph(vec2(1.0, 1.0)))
            if tt_FragCoord.y < 2.5:
                return (c, c, tt_previousGlyphAt(vec2(-5.0, 99.0)))
            return (c, c, 1)
        """
        view = FullView(src, "edges")
        view.frame()
        top_left, bottom_right, bottom_left = glyph_indices("ABC")
        view.rc.draw_text(0, 0, "A")
        view.rc.draw_text(HEIGHT - 1, WIDTH - 1, "B")
        view.rc.draw_text(HEIGHT - 1, 0, "C")
        view.frame()
        column = [row[5] for row in view.channel("glyph")]
        self.assertEqual(column[:3], [top_left, bottom_right, bottom_left])


def life_source() -> str:
    """Conway's Life; a cell is alive when its front color is red."""
    neighbours = "\n".join(
        f"    n = n + tt_previousFrontAt(vec2(x + {dx:.1f}, y + {dy:.1f})).x"
        for dx in (-1, 0, 1)
        for dy in (-1, 0, 1)
        if (dx, dy) != (0, 0)
    )
    return f"""
def life(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    x: float = tt_FragCoord.x
    y: float = tt_FragCoord.y
    n: float = 0.0
{neighbours}
    alive: float = 0.0
    if n > 2.5 and n < 3.5:
        alive = 1.0
    if n > 1.5 and n < 2.5:
        alive = tt_previousFrontAt(tt_FragCoord).x
    c: vec4 = vec4(alive, 0.0, 0.0, 1.0)
    return (c, c, 1)
"""


class Test_Life(unittest.TestCase):
    def test_blinker_turns_and_comes_back(self):
        view = FullView(life_source(), "life")
        view.frame()
        for col in (4, 5, 6):
            view.rc.drawing_buffer.set_canvas_cell(
                3, col, (255, 0, 0, 255), (0, 0, 0, 255), 1
            )

        def alive():
            return {
                (r, c)
                for r, row in enumerate(view.channel("f_r"))
                for c, value in enumerate(row)
                if value == 255
            }

        view.frame()
        self.assertEqual(alive(), {(2, 5), (3, 5), (4, 5)})
        view.frame()
        self.assertEqual(alive(), {(3, 4), (3, 5), (3, 6)})


class Test_PreviousFrameErrors(unittest.TestCase):
    def check(self, call: str, message: str):
        src = (
            "def bad(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:\n"
            f"    c: vec4 = {call}\n"
            "    return (c, c, 1)\n"
        )
        with self.assertRaises(CompileError) as ctx:
            all_passes_compilation(src, "bad", {})
        self.assertIn(message, str(ctx.exception))

    def test_wrong_arguments_are_refused(self):
        self.check("tt_previousFront(0.5)", "tt_previousFront argument must be vec2")
        self.check(
            "tt_previousBack(0.5, 0.5)", "tt_previousBack expects 1 argument (vec2)"
        )


if __name__ == "__main__":
    unittest.main()
