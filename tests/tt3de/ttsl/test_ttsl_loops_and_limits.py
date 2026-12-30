# -*- coding: utf-8 -*-
"""``for`` loops, uniform arrays and long shaders, run in a rendered scene."""

import contextlib
import io
import unittest
from textwrap import dedent, indent

from pyglm import glm

from tt3de.glm_camera import GLMCamera, ViewportScaleMode
from tt3de.render_context_rust import RustRenderContext
from tt3de.tt3de import materials
from tt3de.tt_2dnodes import TT2DUnitSquare
from tt3de.ttsl.compiler import (
    MAX_LOOP_STEPS,
    CompileError,
    all_passes_compilation,
    all_passes_compilation_with_state,
)

WIDTH, HEIGHT = 8, 4


def shader(body: str) -> str:
    return (
        "def shade(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:\n"
        "    white: vec4 = vec4(1.0, 1.0, 1.0, 1.0)\n" + indent(dedent(body), "    ")
    )


def compile_body(body: str, types: dict | None = None):
    return all_passes_compilation(shader(body), "shade", types or {})


def render_full_view(body: str, types: dict, values: dict):
    """Render one shader over a whole ``WIDTH`` x ``HEIGHT`` view."""
    rc = RustRenderContext(WIDTH, HEIGHT)
    camera = GLMCamera(glm.vec3(0, 0, 0), WIDTH, HEIGHT)
    camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
    camera.set_zoom_2D(2.0)
    rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 1)
    bytecode, registers = compile_body(body, types)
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
    return rc, camera, material


def draw(rc, camera) -> dict:
    rc.clear_canvas()
    rc.render(camera)
    return rc.drawing_buffer.get_canvas_cell(1, 2)


def run(body: str, types: dict | None = None, **values) -> dict:
    """Run ``body`` with ``values`` as uniforms; return one drawn cell."""
    types = types or {name: type(value) for name, value in values.items()}
    rc, camera, _ = render_full_view(body, types, values)
    return draw(rc, camera)


def glyph(body: str, types: dict | None = None, **values) -> int:
    return run(body, types, **values)["glyph"]


class Test_Limits(unittest.TestCase):
    def test_many_early_returns(self):
        """Jump addresses above 255 used to fail with ``bytes must be in range``."""
        step = """
        x = x + u * 1.5 - 0.5
        x = x * 2.0 - x + 0.25 - 0.25
        if x > {limit}.5:
            return (white, white, {limit})
        """
        body = "x: float = 0.0\n" + "".join(
            dedent(step.format(limit=limit)) for limit in range(40)
        )
        body += "return (white, white, 99)\n"
        # x grows by 1 per step when u is 1, and goes down when u is 0
        self.assertEqual(glyph(body, u=1.0), 0)
        self.assertEqual(glyph(body, u=0.0), 99)

    def test_large_shader_still_makes_a_bytecode_dump(self):
        body = """
        n: int = 0
        for i in range(60):
            if u > float(i):
                n = n + 1
        return (white, white, n)
        """
        result = all_passes_compilation_with_state(shader(body), "shade", {"u": float})
        self.assertTrue(result.ok, result.traceback_text)
        numbers = [n for word in result.final_byte_code for n in word]
        self.assertGreater(max(numbers), 255)
        self.assertEqual(result.byte_array, bytes(min(n, 255) for n in numbers))

    def test_long_code_without_branches(self):
        """300 products and sums used to fail with ``No free registers``."""
        lines = ["x: float = 0.0"]
        lines += [f"d{i}: float = u * {i}.0\nx = x + d{i}" for i in range(300)]
        lines += ["return (white, white, int(x / 1000.0 + 0.5))"]
        self.assertEqual(glyph("\n".join(lines), u=1.0), 45)  # 44850 / 1000

    def test_long_code_keeps_uniforms_and_registers_apart(self):
        body = """
        x: float = 0.0
        for i in range(300):
            x = x + u * v - u * v + 0.5
        return (white, white, int(x + u + v))
        """
        self.assertEqual(glyph(body, u=3.0, v=7.0), 160)

    def test_too_many_uniforms(self):
        with self.assertRaises(RuntimeError) as ctx:
            compile_body("return (white, white, 0)", {"u": (float, 300)})
        self.assertIn("Too many uniforms", str(ctx.exception))


class Test_Branches(unittest.TestCase):
    def test_return_nested_in_a_branch_that_has_an_else(self):
        body = """
        g: int = 0
        if u > 0.5:
            g = 11
            if u > 2.0:
                return (white, white, 33)
        else:
            g = 22
        return (white, white, g)
        """
        self.assertEqual([glyph(body, u=u) for u in (0.0, 1.0, 3.0)], [22, 11, 33])

    def test_early_returns_print_nothing(self):
        body = """
        for i in range(4):
            if u > float(i):
                return (white, white, i)
        return (white, white, 9)
        """
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            compile_body(body, {"u": float})
        self.assertEqual(printed.getvalue(), "")


class Test_ForLoops(unittest.TestCase):
    def test_range_forms(self):
        body = """
        n: int = 0
        for i in {}:
            n = n * 3 + i
        return (white, white, n + 50)
        """
        for args in ((4,), (1, 4), (0, 5, 2), (3, 0, -1), (-1, 3), (0,)):
            text = f"range({', '.join(map(str, args))})"
            expected = 0
            for i in range(*args):
                expected = expected * 3 + i
            with self.subTest(range=text):
                self.assertEqual(glyph(body.format(text)), expected + 50)

    def test_200_steps(self):
        body = """
        x: float = 0.0
        for i in range(200):
            d: float = float(i) * u
            x = x + d
        return (white, white, int(x / 100.0))
        """
        self.assertEqual(glyph(body, u=1.0), 199)

    def test_vector_accumulator_reaches_the_color(self):
        body = """
        c: vec3 = vec3(0.0, 0.0, 0.0)
        for i in range(10):
            c = c + step * float(i)
        front: vec4 = vec4(c.x, c.y, c.z, 1.0)
        return (front, white, 0)
        """
        step = glm.vec3(45.5, 90.5, 0.0) / 45.0 / 255.0
        cell = run(body, step=step)
        self.assertEqual((cell["f_r"], cell["f_g"], cell["f_b"]), (45, 90, 0))

    def test_branches_in_the_body(self):
        body = """
        n: int = 0
        last: int = 0
        for i in range(60):
            if u > float(i):
                n = n + 1
                last = i
            elif i == 59:
                n = n + 100
        return (white, white, n + last)
        """
        self.assertEqual(glyph(body, u=20.5), 21 + 20 + 100)
        self.assertEqual(glyph(body, u=99.0), 60 + 59)

    def test_return_from_a_loop(self):
        body = """
        for i in range(10):
            if u < float(i):
                return (white, white, i)
        return (white, white, 77)
        """
        self.assertEqual(glyph(body, u=3.5), 4)
        self.assertEqual(glyph(body, u=30.0), 77)

    def test_loop_inside_branches(self):
        body = """
        n: int = 0
        if u > 0.5:
            for i in range(5):
                n = n + i
        else:
            for i in range(3):
                n = n - i
            n = n + 50
        return (white, white, n)
        """
        self.assertEqual(glyph(body, u=1.0), 10)
        self.assertEqual(glyph(body, u=0.0), 47)

    def test_nested_loops(self):
        body = """
        n: int = 0
        for i in range(4):
            for j in range(i, 6):
                if j > i:
                    n = n + i * j
        return (white, white, n)
        """
        expected = sum(i * j for i in range(4) for j in range(i, 6) if j > i)
        self.assertEqual(glyph(body), expected)


class Test_UniformArrays(unittest.TestCase):
    SUM = """
    n: float = 0.0
    for i in range(4):
        n = n + u_points[i].x * u_points[i].y * u_weights[i]
    return (white, white, int(n + 0.5))
    """
    TYPES = {"u_points": (glm.vec2, 4), "u_weights": (float, 4)}
    POINTS = [glm.vec2(1, 2), glm.vec2(3, 4), glm.vec2(5, 6), glm.vec2(7, 8)]
    WEIGHTS = [1.0, 2.0, 0.5, 0.25]

    def test_values_set_before_creation(self):
        drawn = glyph(
            self.SUM, self.TYPES, u_points=self.POINTS, u_weights=self.WEIGHTS
        )
        self.assertEqual(drawn, 2 + 24 + 15 + 14)

    def test_every_element_type(self):
        cases = {
            "u[1]": (int, [1, 2, 3], 2),
            "int(u[1])": (float, [1.0, 2.0, 3.0], 2),
            "int(u[1].y)": (glm.vec2, [glm.vec2(k, k + 10) for k in range(3)], 11),
            "int(u[1].z)": (glm.vec3, [glm.vec3(k, 0, k + 10) for k in range(3)], 11),
            "int(u[1].w)": (
                glm.vec4,
                [glm.vec4(0, 0, 0, k + 10) for k in range(3)],
                11,
            ),
        }
        for expr, (element, values, expected) in cases.items():
            with self.subTest(expr=expr):
                body = f"return (white, white, {expr})"
                self.assertEqual(glyph(body, {"u": (element, 3)}, u=values), expected)

    def test_index_arithmetic(self):
        body = """
        n: int = 0
        for i in range(4):
            if i > 0:
                n = n + (u[i] - u[i - 1]) * u[2 * 1 + 1]
        return (white, white, n)
        """
        self.assertEqual(glyph(body, {"u": (int, 4)}, u=[1, 4, 6, 9]), 72)

    def test_values_changed_at_run_time(self):
        rc, camera, material = render_full_view(
            self.SUM,
            self.TYPES,
            {"u_points": self.POINTS, "u_weights": self.WEIGHTS},
        )
        buffer = rc.material_buffer
        self.assertEqual(draw(rc, camera)["glyph"], 55)

        buffer.set_shader_uniform(material, "u_weights[1]", 0.0)
        self.assertEqual(draw(rc, camera)["glyph"], 31)
        self.assertEqual(buffer.get_shader_uniform(material, "u_weights[1]"), 0.0)

        buffer.set_shader_uniform(material, "u_weights", [0.0, 0.0, 0.0, 1])
        self.assertEqual(draw(rc, camera)["glyph"], 56)
        buffer.set_shader_uniform(
            material, "u_points", [glm.vec2(k, 3) for k in range(4)]
        )
        self.assertEqual(draw(rc, camera)["glyph"], 9)

        with self.assertRaises(ValueError):
            buffer.set_shader_uniform(material, "u_weights", [1.0, 2.0, 3.0])
        with self.assertRaises(TypeError):
            buffer.set_shader_uniform(material, "u_points", self.WEIGHTS)
        with self.assertRaises(KeyError):
            buffer.set_shader_uniform(material, "u_weights[4]", 1.0)

    def test_set_variable_checks_the_length(self):
        _, registers = compile_body(self.SUM, self.TYPES)
        with self.assertRaises(ValueError):
            registers.set_variable("u_weights", [1.0])


class Test_Errors(unittest.TestCase):
    def assert_refused(self, body: str, message: str, **types):
        body = dedent(body) + "\nreturn (white, white, 0)\n"
        with self.subTest(body=body), self.assertRaises(CompileError) as ctx:
            compile_body(body, types)
        self.assertIn(message, str(ctx.exception))

    def test_loops(self):
        loop = "for {} in {}:\n    white = white"
        for target, iterable, message in (
            ("i", "range(int(u))", "must be int literals"),
            ("i", "range(2.0)", "must be int literals"),
            ("i", "range(0, 4, 0)", "must not be 0"),
            ("i", "u", "must go over range"),
            ("i", "range()", "must go over range"),
            ("a, b", "range(3)", "one variable"),
            ("u", "range(3)", "already the name of a variable"),
            ("i", f"range({MAX_LOOP_STEPS + 1})", "steps"),
        ):
            self.assert_refused(loop.format(target, iterable), message, u=float)
        self.assert_refused("for i in range(3):\n    break", "'break'")
        self.assert_refused("for i in range(3):\n    continue", "'continue'")
        self.assert_refused("for i in range(3):\n    i = 2", "cannot be assigned")
        self.assert_refused(
            "for i in range(3):\n    for i in range(2):\n        white = white",
            "cannot be assigned",
        )
        self.assert_refused(
            "for i in range(3):\n    white = white\nelse:\n    white = white", "'else'"
        )
        self.assert_refused(
            "for i in range(3):\n    white = white\nn: int = i", "Unknown variable 'i'"
        )

    def test_arrays(self):
        array = (float, 3)
        self.assert_refused("x: float = u[3]", "out of range", u=array)
        self.assert_refused("x: float = u[-1]", "out of range", u=array)
        self.assert_refused("x: float = u[k]", "known when compiling", u=array, k=int)
        self.assert_refused("x: float = u", "is a uniform array", u=array)
        self.assert_refused("u[0] = 1.0", "cannot be assigned", u=array)
        self.assert_refused("x: float = white[0]", "Only a uniform array")

    def test_array_declarations(self):
        for bad in ((float, 0), (float, 2.0), (float,), (float, 2, 3)):
            self.assert_refused("x: float = 1.0", "(type, length)", u=bad)
        self.assert_refused("x: float = 1.0", "Unsupported global", u=(str, 2))


if __name__ == "__main__":
    unittest.main()
