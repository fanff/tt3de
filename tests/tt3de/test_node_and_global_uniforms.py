# -*- coding: utf-8 -*-
"""Uniforms of one node, uniforms of every shader, and the clock of the frame."""

import unittest
from textwrap import dedent

from pyglm import glm

from tests.tt3de.demo_harness import play
from tt3de.glm_camera import GLMCamera, ViewportScaleMode
from tt3de.prefab3d import Prefab3D
from tt3de.render_context_rust import RustRenderContext
from tt3de.textual_standalone import TT3DViewStandAlone
from tt3de.tt3de import find_glyph_indices_py, materials
from tt3de.tt_2dnodes import TT2DUnitSquare
from tt3de.ttsl.compiler import (
    GLOBAL_VAR_TT_DELTA_TIME,
    GLOBAL_VAR_TT_FAR,
    GLOBAL_VAR_TT_FRAME,
    GLOBAL_VAR_TT_NEAR,
    GLOBAL_VAR_TT_TIME,
    all_passes_compilation,
)

WIDTH, HEIGHT = 24, 8
RED, GREEN, BLUE = glm.vec3(1, 0, 0), glm.vec3(0, 1, 0), glm.vec3(0, 0, 1)

# The color is `u_color`, made brighter by `u_flash`; alpha is `u_alpha`.
COLOR_SRC = dedent(
    """
    def color(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
        c: vec4 = vec4(u_color.x + u_flash, u_color.y + u_flash, u_color.z + u_flash, u_alpha)
        return (c, c, 0)
    """
)
COLOR_UNIFORMS = {"u_color": glm.vec3, "u_flash": float, "u_alpha": float}

# Another shader that also declares `u_flash`: its color is gray.
GRAY_SRC = dedent(
    """
    def gray(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
        k: float = u_level + u_flash
        return (vec4(k, k, k, 1.0), vec4(k, k, k, 1.0), 0)
    """
)


class Scene:
    """Quads side by side in front of a camera, each one a node; colors read per quad."""

    def __init__(self):
        self.rc = RustRenderContext(WIDTH, HEIGHT)
        self.rc.material_buffer.add_static(
            (0, 0, 0), (0, 0, 0), find_glyph_indices_py(" ")
        )
        self.camera = GLMCamera(glm.vec3(0, 0, -4), WIDTH, HEIGHT)
        self.color_shader = all_passes_compilation(COLOR_SRC, "color", COLOR_UNIFORMS)
        self.gray_shader = all_passes_compilation(
            GRAY_SRC, "gray", {"u_level": float, "u_flash": float}
        )

    def add(self, compiled, **options) -> int:
        bytecode, template = compiled
        registers = template.fork()
        for name, value in options.pop("values", {}).items():
            registers.set_variable(name, value)
        return self.rc.material_buffer.add_shader(
            materials.ShaderPy(
                bytecode,
                default_glyph=find_glyph_indices_py("▀"),
                register_seed=registers.get_register_list(),
                ssa_json=registers.ssa_json(),
                **options,
            )
        )

    def color_material(self, color=RED, alpha: float = 1.0, **options) -> int:
        values = {"u_color": color, "u_flash": 0.0, "u_alpha": alpha}
        return self.add(self.color_shader, values=values, **options)

    def gray_material(self, level: float = 0.25) -> int:
        return self.add(self.gray_shader, values={"u_level": level, "u_flash": 0.0})

    def quad(self, material: int, slot: int, transparent: bool = False):
        """A quad of 2 units; ``slot`` -1, 0 or 1 is its place from left to right."""
        quad = Prefab3D.unitary_square()
        quad.material_id = material
        quad.transparent = transparent
        quad.set_local_transform(
            glm.translate(glm.vec3(slot * 2.5 - 1.0, -1.0, 0.0))
            * glm.scale(glm.vec3(2.0))
        )
        self.rc.append_root(quad)
        return quad

    def color_at(self, slot: int) -> tuple[int, int, int]:
        """Color of the upper half of the cell in the middle of the quad of ``slot``."""
        column = round(WIDTH / 2 + slot * 2.5 * self.columns_per_unit())
        cell = self.rc.drawing_buffer.get_canvas_cell(HEIGHT // 2, column)
        return cell["f_r"], cell["f_g"], cell["f_b"]

    def columns_per_unit(self) -> float:
        # found once from the picture: the width in cells of a quad of 2 units
        if not hasattr(self, "_columns_per_unit"):
            rc = RustRenderContext(WIDTH, HEIGHT)
            rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
            white = rc.material_buffer.add_static((255, 255, 255), (255, 255, 255), 0)
            quad = Prefab3D.unitary_square()
            quad.material_id = white
            quad.set_local_transform(
                glm.translate(glm.vec3(-1.0, -1.0, 0.0)) * glm.scale(glm.vec3(2.0))
            )
            rc.append_root(quad)
            rc.clear_canvas()
            rc.render(self.camera)
            lit = sum(
                rc.drawing_buffer.get_canvas_cell(HEIGHT // 2, col)["f_r"] == 255
                for col in range(WIDTH)
            )
            self._columns_per_unit = lit / 2.0
        return self._columns_per_unit

    def colors(self, *slots: int) -> list[tuple[int, int, int]]:
        self.rc.clear_canvas()
        self.rc.render(self.camera)
        return [self.color_at(slot) for slot in slots]


R, G, B, BLACK = (255, 0, 0), (0, 255, 0), (0, 0, 255), (0, 0, 0)


def close(colors, expected) -> bool:
    """The same colors, to one step of a channel (a float is rounded to a byte)."""
    return len(colors) == len(expected) and all(
        abs(a - b) <= 1
        for color, wanted in zip(colors, expected)
        for a, b in zip(color, wanted)
    )


class Test_NodeUniforms(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.material = self.scene.color_material(RED)
        self.left = self.scene.quad(self.material, -1)
        self.middle = self.scene.quad(self.material, 0)
        self.right = self.scene.quad(self.material, 1)

    def test_three_nodes_share_one_material(self):
        self.assertEqual(self.scene.colors(-1, 0, 1), [R, R, R])

    def test_a_uniform_of_a_node_changes_this_node_only(self):
        self.middle.set_uniform("u_color", GREEN)
        self.assertEqual(self.scene.colors(-1, 0, 1), [R, G, R])
        self.assertEqual(self.middle.get_uniform("u_color"), GREEN)
        self.assertIsNone(self.left.get_uniform("u_color"))

        self.right.set_uniform("u_color", BLUE)
        self.assertEqual(self.scene.colors(-1, 0, 1), [R, G, B])

        # the value of the material still reaches the node that has none of its own
        self.scene.rc.material_buffer.set_shader_uniform(self.material, "u_color", BLUE)
        self.assertEqual(self.scene.colors(-1, 0, 1), [B, G, B])

    def test_clear_uniform_gives_the_value_of_the_material_back(self):
        self.middle.set_uniform("u_color", GREEN)
        self.middle.set_uniform("u_flash", 1.0)
        self.assertEqual(self.scene.colors(0), [(255, 255, 255)])

        self.middle.clear_uniform("u_flash")
        self.assertEqual(self.scene.colors(0), [G])
        self.middle.clear_uniform()
        self.assertEqual(self.scene.colors(-1, 0, 1), [R, R, R])
        self.middle.clear_uniform("u_color")  # nothing left: not an error

    def test_one_enemy_flashes_when_it_is_hit(self):
        # the case of the game: a float added to the color, for one node, for a moment
        self.left.set_uniform("u_flash", 1.0)
        self.assertEqual(self.scene.colors(-1, 0), [(255, 255, 255), R])
        self.left.set_uniform("u_flash", 0.0)
        self.assertEqual(self.scene.colors(-1, 0), [R, R])

    def test_a_uniform_set_before_the_node_is_in_the_context(self):
        quad = Prefab3D.unitary_square()
        quad.material_id = self.material
        quad.set_uniform("u_color", GREEN)
        self.middle.remove()
        quad.set_local_transform(
            glm.translate(glm.vec3(-1.0, -1.0, 0.0)) * glm.scale(glm.vec3(2.0))
        )
        self.scene.rc.append_root(quad)
        self.assertEqual(self.scene.colors(-1, 0, 1), [R, G, R])

    def test_wrong_names_types_and_materials_are_refused(self):
        with self.assertRaises(KeyError):
            self.middle.set_uniform("u_missing", 1.0)
        with self.assertRaises(TypeError):
            self.middle.set_uniform("u_color", 1.0)
        self.assertIsNone(self.middle.get_uniform("u_color"))
        self.assertEqual(self.scene.colors(0), [R])

        static = self.scene.rc.material_buffer.add_static(B, B, 0)
        plain = self.scene.quad(static, 0)
        with self.assertRaises(ValueError):
            plain.set_uniform("u_color", GREEN)

        # set before the insertion: refused when the node is inserted, and nothing stays
        late = Prefab3D.unitary_square()
        late.material_id = self.material
        late.set_uniform("u_missing", 1.0)
        used = self.scene.rc.transform_buffer.used_count()
        with self.assertRaises(KeyError):
            self.scene.rc.append_root(late)
        self.assertEqual(self.scene.rc.transform_buffer.used_count(), used)
        self.assertIsNone(late.node_id)

    def test_a_removed_node_does_not_leave_its_values_to_the_next_one(self):
        self.middle.set_uniform("u_color", GREEN)
        node_id = self.middle.node_id
        self.middle.remove()

        again = self.scene.quad(self.material, 0)
        self.assertEqual(again.node_id, node_id, "the id is reused")
        self.assertEqual(self.scene.colors(0), [R])

        # the removed node kept its values, and gets them back with a new id
        again.remove()
        self.scene.rc.append_root(self.middle)
        self.assertEqual(self.scene.colors(0), [G])

    def test_the_uniforms_follow_the_node_to_another_material(self):
        blue = self.scene.color_material(BLUE)
        self.middle.set_uniform("u_flash", 1.0)
        self.middle.set_material_id(blue)
        self.assertEqual(self.scene.colors(-1, 0), [R, (255, 255, 255)])
        buffer = self.scene.rc.material_buffer
        self.assertIsNone(
            buffer.get_node_uniform(self.material, self.middle.node_id, "u_flash")
        )
        self.assertEqual(
            buffer.get_node_uniform(blue, self.middle.node_id, "u_flash"), 1.0
        )

        # a material that does not declare them is refused, and the node keeps its own
        gray = self.scene.gray_material()
        self.middle.set_uniform("u_color", GREEN)
        with self.assertRaises(KeyError):
            self.middle.set_material_id(gray)
        self.assertEqual(self.middle.material_id, blue)
        self.assertIsNone(buffer.get_node_uniform(gray, self.middle.node_id, "u_flash"))
        self.middle.clear_uniform("u_flash")
        self.assertEqual(self.scene.colors(0), [G])

    def test_a_node_uniform_decides_what_a_cutout_node_hides(self):
        # Two transparent cutout quads, one in front of the other, the same material.
        scene = Scene()
        material = scene.color_material(
            RED,
            blend_mode="alpha_blend",
            glyph_policy="replace_from_shader",
            cutout=True,
        )
        behind = scene.quad(material, 0, transparent=True)
        behind.set_uniform("u_color", GREEN)
        front = scene.quad(material, 0, transparent=True)
        front.set_local_transform(
            glm.translate(glm.vec3(-1.0, -1.0, -1.0)) * glm.scale(glm.vec3(2.0))
        )
        self.assertEqual(scene.colors(0), [R])

        # the front node becomes empty: the rasterizer drops it, the one behind shows
        front.set_uniform("u_alpha", 0.0)
        self.assertEqual(scene.colors(0), [G])
        front.clear_uniform("u_alpha")
        self.assertEqual(scene.colors(0), [R])


class Test_NodeUniforms2D(unittest.TestCase):
    def test_a_2d_node_has_its_own_values_too(self):
        rc = RustRenderContext(WIDTH, HEIGHT)
        camera = GLMCamera(glm.vec3(0, 0, 0), WIDTH, HEIGHT)
        camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
        camera.set_zoom_2D(2.0)
        camera.set_character_factor(1.0)  # one world unit is one cell
        rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), find_glyph_indices_py(" "))
        bytecode, registers = all_passes_compilation(COLOR_SRC, "color", COLOR_UNIFORMS)
        registers.set_variable("u_color", RED)
        registers.set_variable("u_alpha", 1.0)
        material = rc.material_buffer.add_shader(
            materials.ShaderPy(
                bytecode,
                register_seed=registers.get_register_list(),
                ssa_json=registers.ssa_json(),
            )
        )
        squares = []
        for x in (-8, 4):
            square = TT2DUnitSquare(material_id=material)
            square.set_local_transform(
                glm.translate(glm.vec3(x, -2, 0.5)) * glm.scale(glm.vec3(4, 4, 1))
            )
            rc.append_root(square)
            squares.append(square)
        squares[1].set_uniform("u_color", GREEN)
        rc.clear_canvas()
        rc.render(camera)

        def color(col: int) -> tuple[int, int, int]:
            cell = rc.drawing_buffer.get_canvas_cell(HEIGHT // 2, col)
            return cell["f_r"], cell["f_g"], cell["f_b"]

        self.assertEqual(color(WIDTH // 2 - 6), R)
        self.assertEqual(color(WIDTH // 2 + 6), G)


class Test_GlobalUniforms(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.red = self.scene.color_material(RED)
        self.gray = self.scene.gray_material(0.25)
        self.scene.quad(self.red, -1)
        self.scene.quad(self.gray, 1)
        self.rc = self.scene.rc

    def test_one_call_writes_every_shader_that_declares_the_uniform(self):
        self.assertEqual(self.scene.colors(-1, 1), [R, (64, 64, 64)])
        self.assertEqual(self.rc.set_global_uniform("u_flash", 0.5), 2)
        colors = self.scene.colors(-1, 1)
        self.assertTrue(close(colors, [(255, 128, 128), (191, 191, 191)]), colors)
        self.assertEqual(self.rc.set_global_uniform("u_flash", 0.0), 2)
        self.assertEqual(self.scene.colors(-1, 1), [R, (64, 64, 64)])

        # only one of the two shaders declares this one
        self.assertEqual(self.rc.set_global_uniform("u_level", 1.0), 1)
        self.assertEqual(self.scene.colors(-1, 1), [R, (255, 255, 255)])

    def test_a_shader_added_later_gets_the_value(self):
        self.rc.set_global_uniform("u_flash", 0.5)
        self.rc.set_global_uniform("u_fog", 14.0)  # no shader yet: kept for later
        later = self.scene.gray_material(0.0)  # compiled with u_flash = 0
        self.assertEqual(
            self.rc.material_buffer.get_shader_uniform(later, "u_flash"), 0.5
        )
        self.assertEqual(
            self.rc.material_buffer.global_uniforms(), {"u_flash": 0.5, "u_fog": 14.0}
        )
        self.assertEqual(self.rc.material_buffer.get_global_uniform("u_fog"), 14.0)
        with self.assertRaises(KeyError):
            self.rc.material_buffer.get_global_uniform("u_missing")

        self.assertTrue(self.rc.material_buffer.remove_global_uniform("u_flash"))
        self.assertFalse(self.rc.material_buffer.remove_global_uniform("u_flash"))
        after = self.scene.gray_material(0.0)
        self.assertEqual(
            self.rc.material_buffer.get_shader_uniform(after, "u_flash"), 0.0
        )

    def test_the_value_of_a_material_and_of_a_node_come_before_the_global_one(self):
        self.rc.set_global_uniform("u_flash", 0.5)
        self.rc.material_buffer.set_shader_uniform(self.gray, "u_flash", 0.0)
        self.assertEqual(self.scene.colors(-1, 1), [(255, 128, 128), (64, 64, 64)])

        # the next global value is for every material again
        self.rc.set_global_uniform("u_flash", 0.25)
        self.assertEqual(self.scene.colors(1), [(128, 128, 128)])

        node = self.scene.quad(self.gray, 0)
        node.set_uniform("u_flash", 0.75)
        self.rc.set_global_uniform("u_flash", 0.0)
        self.assertEqual(self.scene.colors(0, 1), [(255, 255, 255), (64, 64, 64)])

    def test_a_value_of_the_wrong_type_changes_nothing(self):
        with self.assertRaises(TypeError):
            self.rc.set_global_uniform("u_flash", glm.vec3(1, 1, 1))
        self.assertEqual(self.scene.colors(-1, 1), [R, (64, 64, 64)])
        self.assertEqual(self.rc.material_buffer.global_uniforms(), {})

    def test_a_shader_that_does_not_fit_a_global_uniform_is_refused(self):
        # the global value first, then a shader that declares the name as a float
        scene = Scene()
        scene.rc.set_global_uniform("u_level", glm.vec3(1, 1, 1))
        count = scene.rc.material_buffer.count()
        with self.assertRaises(TypeError) as raised:
            scene.gray_material()
        self.assertIn("u_level", str(raised.exception))
        self.assertEqual(scene.rc.material_buffer.count(), count)


# The color is the clock: red is the time, green the delta, blue the frame / 10.
CLOCK_SRC = dedent(
    """
    def clock(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
        c: vec4 = vec4(tt_Time, tt_DeltaTime, float(tt_Frame) / 10.0, 1.0)
        return (c, c, 0)
    """
)
CLOCK_GLOBALS = {
    GLOBAL_VAR_TT_TIME: float,
    GLOBAL_VAR_TT_DELTA_TIME: float,
    GLOBAL_VAR_TT_FRAME: int,
}


def clock_material(rc: RustRenderContext) -> int:
    bytecode, registers = all_passes_compilation(CLOCK_SRC, "clock", CLOCK_GLOBALS)
    # no register of the clock is given: the engine finds them by name
    return rc.material_buffer.add_shader(
        materials.ShaderPy(
            bytecode,
            register_seed=registers.get_register_list(),
            ssa_json=registers.ssa_json(),
        )
    )


class Test_Clock(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.rc = self.scene.rc
        self.material = clock_material(self.rc)
        self.scene.quad(self.material, 0)

    def color(self) -> tuple[int, int, int]:
        return self.scene.colors(0)[0]

    def test_every_shader_reads_the_clock_of_the_frame(self):
        self.rc.set_clock(0.5)
        self.assertEqual(self.color(), (128, 0, 0))  # first frame: no delta, frame 0
        self.rc.set_clock(0.75)
        self.assertTrue(close([self.color()], [(191, 64, 26)]))  # delta 0.25, frame 1
        self.rc.set_clock(1.0, delta_time=0.5, frame=10)
        self.assertEqual(self.color(), (255, 128, 255))
        self.rc.set_clock(0.25)  # the clock went back: the delta is not negative
        self.assertEqual(self.color()[:2], (64, 0))

    def test_a_material_added_later_reads_the_clock_from_the_next_frame(self):
        self.rc.set_clock(0.5)
        later = clock_material(self.rc)
        self.scene.quad(later, 1)
        self.rc.set_clock(1.0)
        colors = self.scene.colors(0, 1)
        self.assertTrue(close(colors, [(255, 128, 26)] * 2), colors)

    def test_a_material_added_in_a_frame_is_drawn_with_the_clock_of_that_frame(self):
        self.rc.set_clock(0.5)
        self.rc.set_clock(1.0)
        # an effect that starts now: no call of set_clock before it is drawn
        later = clock_material(self.rc)
        self.scene.quad(later, 1)
        colors = self.scene.colors(0, 1)
        self.assertTrue(close(colors, [(255, 128, 26)] * 2), colors)

    def test_a_material_can_keep_a_time_of_its_own(self):
        self.rc.material_buffer.set_shader_time(self.material, 0.25)
        self.rc.set_clock(1.0)
        red, _green, blue = self.color()
        self.assertEqual(red, 64, "the time given to this material is kept")
        self.assertEqual(blue, 0, "the frame still follows the clock")


def test_the_view_gives_the_clock_without_any_call(monkeypatch):
    seen = []

    class ClockView(TT3DViewStandAlone):
        def initialize(self):
            self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
            quad = Prefab3D.unitary_square()
            quad.material_id = clock_material(self.rc)
            quad.set_local_transform(
                glm.translate(glm.vec3(-4, -4, 0)) * glm.scale(glm.vec3(8.0))
            )
            self.rc.append_root(quad)
            self.camera.move_at(glm.vec3(0, 0, -3))
            self.camera.set_yaw_pitch(0.0, 0.0)

        def update_step(self, delta_time):
            pass

        def post_render_step(self):
            cell = self.rc.drawing_buffer.get_canvas_cell(
                self.size.height // 2, self.size.width // 2
            )
            seen.append((self.time_since_start(), cell["f_r"], cell["f_b"]))

    async def scenario(pilot, view, step):
        step(0.5)

    play(monkeypatch, ClockView, scenario, (30, 12))

    assert len(seen) > 5
    for time, red, _blue in seen:
        assert abs(red - min(time, 1.0) * 255) <= 2, (time, red)
    blues = [blue for _, _, blue in seen]
    assert blues == sorted(blues), "the frame counter goes up"
    assert blues[-1] > blues[0]


FOG_SRC = dedent(
    """
    def clip(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
        c: vec4 = vec4(tt_Near / 10.0, tt_Far / 100.0, 0.0, 1.0)
        return (c, c, 0)
    """
)


class Test_CameraClipDistances(unittest.TestCase):
    def test_near_and_far_come_from_the_camera_of_the_render(self):
        scene = Scene()
        bytecode, registers = all_passes_compilation(
            FOG_SRC, "clip", {GLOBAL_VAR_TT_NEAR: float, GLOBAL_VAR_TT_FAR: float}
        )

        def material() -> int:
            return scene.rc.material_buffer.add_shader(
                materials.ShaderPy(
                    bytecode,
                    register_seed=registers.get_register_list(),
                    ssa_json=registers.ssa_json(),
                )
            )

        follows, own = material(), material()
        scene.quad(follows, -1)
        scene.quad(own, 1)
        scene.rc.material_buffer.set_shader_far(own, 25.0)

        scene.camera.set_projectioninfo(dist_min=2.0, dist_max=50.0)
        red, green, _ = scene.colors(-1)[0]
        self.assertEqual((red, green), (51, 128))
        # the far distance given to a material is kept; its near one follows the camera
        red, green, _ = scene.color_at(1)
        self.assertEqual((red, green), (51, 64))


if __name__ == "__main__":
    unittest.main()
