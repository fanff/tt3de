# -*- coding: utf-8 -*-
"""``min``, ``cos``, ``mix`` and ``int`` values, run in a rendered scene."""

import math
import unittest
from textwrap import dedent, indent

from pyglm import glm

from tt3de.glm_camera import GLMCamera, ViewportScaleMode
from tt3de.render_context_rust import RustRenderContext
from tt3de.tt3de import materials
from tt3de.tt_2dnodes import TT2DUnitSquare
from tt3de.ttsl.compiler import CompileError, all_passes_compilation

WIDTH, HEIGHT = 8, 4

VECTORS = {"vec2": glm.vec2, "vec3": glm.vec3, "vec4": glm.vec4}


def render_full_view(src: str, entry: str, globals_dict: dict, values: dict):
    """Render one shader over a whole ``WIDTH`` x ``HEIGHT`` view."""
    rc = RustRenderContext(WIDTH, HEIGHT)
    camera = GLMCamera(glm.vec3(0, 0, 0), WIDTH, HEIGHT)
    camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
    camera.set_zoom_2D(2.0)
    rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 1)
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


def shader(body: str) -> str:
    return (
        "def shade(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:\n"
        "    white: vec4 = vec4(1.0, 1.0, 1.0, 1.0)\n" + indent(dedent(body), "    ")
    )


def compile_body(body: str, values: dict):
    types = {name: type(value) for name, value in values.items()}
    return all_passes_compilation(shader(body), "shade", types)


def run(body: str, **values) -> dict:
    """Run ``body`` with ``values`` as uniforms; return one drawn cell."""
    types = {name: type(value) for name, value in values.items()}
    rc = render_full_view(shader(body), "shade", types, values)
    return rc.drawing_buffer.get_canvas_cell(1, 2)


def glyph(body: str, **values) -> int:
    return run(body, **values)["glyph"]


def lanes(expr: str, type_name: str, **values) -> list:
    """Value of ``expr``, one number per component, rounded to one decimal.

    A component ``x`` is drawn as the color byte ``round(10 * x) + 100``.
    """
    count = 1 if type_name == "float" else int(type_name[-1])
    names = ["r"] if count == 1 else [f"r.{axis}" for axis in "xyzw"[:count]]
    encoded = [f"({name} * 10.0 + 100.5) / 256.0" for name in names]
    encoded += ["0.0"] * (4 - count)
    cell = run(
        f"""
        r: {type_name} = {expr}
        front: vec4 = vec4({encoded[0]}, {encoded[1]}, {encoded[2]}, 1.0)
        back: vec4 = vec4({encoded[3]}, 0.0, 0.0, 1.0)
        return (front, back, 0)
        """,
        **values,
    )
    drawn = [cell["f_r"], cell["f_g"], cell["f_b"], cell["b_r"]][:count]
    return [(byte - 100) / 10 for byte in drawn]


class Test_MathFunctions(unittest.TestCase):
    A = (1.0, -2.0, 0.5, 4.0)
    B = (3.0, -4.0, 0.5, -8.0)

    def check(self, call: str, expected, **extra):
        """Compare ``call`` with ``expected(a, b)`` on every type, with and without
        ``glm.``."""
        for prefix in ("", "glm."):
            for a, b in zip(self.A, self.B):
                with self.subTest(prefix=prefix, a=a, b=b):
                    got = lanes(prefix + call, "float", a=a, b=b, **extra)
                    self.assertEqual(got, [round(expected(a, b), 1)])
            for name, vec in VECTORS.items():
                size = int(name[-1])
                a, b = self.A[:size], self.B[:size]
                with self.subTest(prefix=prefix, type=name):
                    got = lanes(prefix + call, name, a=vec(*a), b=vec(*b), **extra)
                    self.assertEqual(
                        got, [round(expected(x, y), 1) for x, y in zip(a, b)]
                    )

    def test_min(self):
        self.check("min(a, b)", min)

    def test_max_is_unchanged(self):
        self.check("max(a, b)", max)

    def test_cos(self):
        self.check("cos(a)", lambda a, _b: math.cos(a))

    def test_mix(self):
        for t in (0.0, 0.25, 1.0):
            self.check("mix(a, b, t)", lambda a, b, t=t: a + (b - a) * t, t=t)


class Test_IntValues(unittest.TestCase):
    def test_local_variable(self):
        body = """
        g: int = int(u)
        return (white, white, g)
        """
        self.assertEqual(glyph(body, u=41.9), 41)

    def test_local_variable_assigned_in_branches(self):
        body = """
        g: int = 7
        if u > 0.5:
            g = base + 1
        return (white, white, g)
        """
        self.assertEqual(glyph(body, u=1.0, base=30), 31)
        self.assertEqual(glyph(body, u=0.0, base=30), 7)

    def test_arithmetic(self):
        body = """
        g: int = 10
        return (white, white, {})
        """
        for expr, expected in (
            ("int(u) + 1", 6),
            ("g * 2 + base", 60),
            ("base - g", 30),
            ("-g + base", 30),
            ("(g - base) * -1", 30),
        ):
            with self.subTest(expr=expr):
                self.assertEqual(glyph(body.format(expr), u=5.5, base=40), expected)

    def test_comparisons(self):
        operators = {
            "<": lambda i, j: i < j,
            "<=": lambda i, j: i <= j,
            ">": lambda i, j: i > j,
            ">=": lambda i, j: i >= j,
            "==": lambda i, j: i == j,
            "!=": lambda i, j: i != j,
        }
        for op, expected in operators.items():
            body = f"""
            if i {op} j:
                return (white, white, 11)
            return (white, white, 22)
            """
            for i, j in ((-1, 2), (2, -1), (3, 3)):
                with self.subTest(op=op, i=i, j=j):
                    self.assertEqual(
                        glyph(body, i=i, j=j), 11 if expected(i, j) else 22
                    )

    def test_comparison_with_a_literal_and_and(self):
        body = """
        g: int = int(u)
        if g >= 3 and g < 5:
            return (white, white, 11)
        return (white, white, 22)
        """
        drawn = [glyph(body, u=u) for u in (2.9, 3.0, 4.9, 5.0)]
        self.assertEqual(drawn, [22, 11, 11, 22])

    def test_float_of_an_int(self):
        self.assertEqual(lanes("float(i) / 2.0", "float", i=7), [3.5])
        self.assertEqual(lanes("float(i)", "float", i=-3), [-3.0])
        self.assertEqual(lanes("float(u)", "float", u=2.5), [2.5])


class Test_Errors(unittest.TestCase):
    def assert_refused(self, expr: str, type_name: str, message: str, **values):
        body = f"""
        r: {type_name} = {expr}
        return (white, white, 0)
        """
        with self.subTest(expr=expr), self.assertRaises(CompileError) as ctx:
            compile_body(body, values)
        self.assertIn(message, str(ctx.exception))

    def test_int_and_float_do_not_mix(self):
        message = "int and float do not mix"
        self.assert_refused("u + i", "float", message, u=1.0, i=1)
        self.assert_refused("u * 2", "float", message, u=1.0)
        self.assert_refused("v * 2", "vec3", message, v=glm.vec3(1.0))
        with self.assertRaises(CompileError) as ctx:
            compile_body(
                "if i < 0.5:\n    white = white\nreturn (white, white, 0)", {"i": 1}
            )
        self.assertIn(message, str(ctx.exception))

    def test_int_division(self):
        self.assert_refused("i / 2", "int", "Division of two int", i=4)

    def test_float_equality_is_still_refused(self):
        with self.assertRaises(NotImplementedError):
            compile_body(
                "if u == 0.5:\n    white = white\nreturn (white, white, 0)", {"u": 1.0}
            )

    def test_wrong_arguments(self):
        v2, v3 = glm.vec2(1.0), glm.vec3(1.0)
        for prefix in ("", "glm."):
            self.assert_refused(
                f"{prefix}mix(v, w, 0.5)", "vec3", "same type", v=v3, w=v2
            )
            self.assert_refused(
                f"{prefix}mix(v, v, v)", "vec3", "float as third argument", v=v3
            )
            self.assert_refused(f"{prefix}mix(u, u)", "float", "3 arguments", u=1.0)
            self.assert_refused(
                f"{prefix}min(v, 0.0)", "vec3", "must have the same type", v=v3
            )
            self.assert_refused(
                f"{prefix}min(i, 3)", "int", "float or vector arguments", i=1
            )
        self.assert_refused("float(v)", "float", "a float or an int", v=v3)


if __name__ == "__main__":
    unittest.main()
