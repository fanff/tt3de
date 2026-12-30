# -*- coding: utf-8 -*-
"""``or`` in an ``if`` test, alone and mixed with ``and``."""

import unittest
from itertools import product
from textwrap import dedent, indent

from pyglm import glm

from tt3de.glm_camera import GLMCamera, ViewportScaleMode
from tt3de.render_context_rust import RustRenderContext
from tt3de.tt3de import materials
from tt3de.tt_2dnodes import TT2DUnitSquare
from tt3de.ttsl.compiler import all_passes_compilation

WIDTH, HEIGHT = 4, 2
KEPT, THEN, ELSE = 64, 192, 128  # 0.25, 0.75 and 0.5 as stored bytes


def red_of(body: str, a: bool, b: bool, c: bool) -> int:
    """Run ``body`` with ``r = 0.25`` before it; return the stored red byte."""
    src = (
        "def f(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:\n"
        "    r: float = 0.25\n"
        + indent(dedent(body).strip("\n"), "    ")
        + "\n    col: vec4 = vec4(r, 0.0, 0.0, 1.0)\n"
        "    return (col, col, 0)\n"
    )
    rc = RustRenderContext(WIDTH, HEIGHT)
    camera = GLMCamera(glm.vec3(0, 0, 0), WIDTH, HEIGHT)
    camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
    camera.set_zoom_2D(2.0)
    rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 1)
    bytecode, registers = all_passes_compilation(
        src, "f", {"u_a": float, "u_b": float, "u_c": float}
    )
    for name, value in (("u_a", a), ("u_b", b), ("u_c", c)):
        registers.set_variable(name, 1.0 if value else 0.0)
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
    return rc.drawing_buffer.get_canvas_cell(0, 0)["f_r"]


class Test_IfOr(unittest.TestCase):
    def check(self, body: str, truth, when_false: int = KEPT):
        for a, b, c in product((False, True), repeat=3):
            with self.subTest(a=a, b=b, c=c):
                expected = THEN if truth(a, b, c) else when_false
                self.assertEqual(red_of(body, a, b, c), expected)

    def test_a_variable_keeps_its_value_when_both_tests_are_false(self):
        self.check(
            """
            if u_a > 0.5 or u_b > 0.5:
                r = 0.75
            """,
            lambda a, b, c: a or b,
        )

    def test_or_with_else(self):
        self.check(
            """
            if u_a > 0.5 or u_b > 0.5:
                r = 0.75
            else:
                r = 0.5
            """,
            lambda a, b, c: a or b,
            when_false=ELSE,
        )

    def test_three_operands(self):
        self.check(
            """
            if u_a > 0.5 or u_b > 0.5 or u_c > 0.5:
                r = 0.75
            """,
            lambda a, b, c: a or b or c,
        )

    def test_or_with_an_early_return(self):
        self.check(
            """
            if u_a > 0.5 or u_b > 0.5:
                early: vec4 = vec4(0.75, 0.0, 0.0, 1.0)
                return (early, early, 0)
            """,
            lambda a, b, c: a or b,
        )

    def test_and_inside_or(self):
        self.check(
            """
            if u_a > 0.5 or (u_b > 0.5 and u_c > 0.5):
                r = 0.75
            """,
            lambda a, b, c: a or (b and c),
        )

    def test_or_inside_and(self):
        self.check(
            """
            if u_c > 0.5 and (u_a > 0.5 or u_b > 0.5):
                r = 0.75
            else:
                r = 0.5
            """,
            lambda a, b, c: c and (a or b),
            when_false=ELSE,
        )

    def test_or_inside_a_loop(self):
        # each step adds 0.125 when one of the tests is true: 0.25 + 4 * 0.125
        self.check(
            """
            for i in range(4):
                if u_a > 0.5 or u_b > 0.5:
                    r = r + 0.125
            """,
            lambda a, b, c: a or b,
        )


if __name__ == "__main__":
    unittest.main()
