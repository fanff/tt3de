# -*- coding: utf-8 -*-
"""A cutout material hides nothing where it draws nothing."""

import unittest
from textwrap import dedent

from pyglm import glm

from tt3de.glm_camera import GLMCamera, ViewportScaleMode
from tt3de.prefab3d import Prefab3D
from tt3de.render_context_rust import RustRenderContext
from tt3de.tt3de import (
    find_glyph_indices_py,
    get_glyph_set,
    materials,
    raster_all_py,
    toglyphmethod,
)
from tt3de.tt_2dnodes import TT2DUnitSquare
from tt3de.ttsl.compiler import all_passes_compilation

GLYPHS = get_glyph_set()


class Test_CutoutTextSprites(unittest.TestCase):
    """Two text sprites, one in front of the other, drawn without a shader."""

    WIDTH, HEIGHT = 12, 4
    NEAR = ["A A A", "A   A"]
    FAR = ["BBBBBBB"]

    def render(self, cutout: bool, transparent: bool) -> list[str]:
        rc = RustRenderContext(self.WIDTH, self.HEIGHT)
        camera = GLMCamera(glm.vec3(0, 0, 0), self.WIDTH, self.HEIGHT)
        camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
        camera.set_zoom_2D(2.0)
        camera.set_character_factor(1.0)  # one world unit is one cell
        rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), find_glyph_indices_py("."))

        def add(lines: list[str], col: int, row: int, depth: float) -> None:
            texture = rc.texture_buffer.add_text_texture(lines)
            material = rc.material_buffer.add_base_texture(
                materials.BaseTexturePy(
                    albedo_texture_idx=texture,
                    glyph_texture_idx=texture,
                    back=False,
                    glyph_method=toglyphmethod.ToGlyphMethodPyFromAlpha(),
                    blend_mode="alpha_blend",
                    glyph_policy="replace_from_shader",
                    cutout=cutout,
                )
            )
            sprite = TT2DUnitSquare(material_id=material)
            sprite.transparent = transparent
            # y grows upwards; the negative height puts the first line on top
            sprite.set_local_transform(
                glm.translate(
                    glm.vec3(col - self.WIDTH / 2, self.HEIGHT / 2 - row, depth)
                )
                * glm.scale(glm.vec3(len(lines[0]), -len(lines), 1))
            )
            rc.append_root(sprite)

        # the far sprite is added last: the order of the nodes does not matter
        add(self.NEAR, 1, 1, 0.2)
        add(self.FAR, 3, 1, 0.6)
        rc.clear_canvas()
        rc.render(camera)
        return [
            "".join(
                GLYPHS[rc.drawing_buffer.get_canvas_cell(row, col)["glyph"]]
                for col in range(self.WIDTH)
            )
            for row in range(self.HEIGHT)
        ]

    def test_the_spaces_of_a_cutout_sprite_show_the_sprite_behind(self):
        for transparent in (True, False):
            with self.subTest(transparent=transparent):
                self.assertEqual(
                    self.render(cutout=True, transparent=transparent),
                    [
                        "............",
                        ".A.ABABBBB..",
                        ".A...A......",
                        "............",
                    ],
                )

    def test_without_cutout_the_spaces_hide_the_sprite_behind(self):
        # one transparent surface per cell: the space of the near sprite takes it
        self.assertEqual(self.render(cutout=False, transparent=True)[1], ".A.A.ABBBB..")


SPRITE_SRC = dedent(
    """
    def sprite(tt_TexCoord0: vec2, tt_TexCoord1: vec2) -> tuple[vec4, vec4, int]:
        top: vec4 = tt_texture(u_tex, tt_TexCoord0)
        low: vec4 = tt_texture(u_tex, tt_TexCoord1)
        front: vec4 = vec4(0.0, 0.0, 0.0, 0.0)
        back: vec4 = vec4(0.0, 0.0, 0.0, 0.0)
        if top.w > 0.5:
            front = vec4(top.x, top.y, top.z, u_alpha)
        if low.w > 0.5:
            back = vec4(low.x, low.y, low.z, u_alpha)
        return (front, back, 0)
    """
)


class RingScene:
    """Two rings on 3D quads, one in front of the other: the far one shows in the hole.

    The tests are the same for every kind of material that can be a cutout.
    """

    WIDTH, HEIGHT = 24, 12

    def setUp(self):
        self.rc = RustRenderContext(self.WIDTH, self.HEIGHT)
        self.camera = GLMCamera(glm.vec3(0, 0, -3), self.WIDTH, self.HEIGHT)
        self.rc.material_buffer.add_static(
            (0, 0, 0), (0, 0, 0), find_glyph_indices_py(" ")
        )

    def add_material(self, texture: int, cutout: bool) -> int:
        raise NotImplementedError

    def add_ring(
        self, rgb, x: float, z: float, cutout: bool, transparent: bool = True
    ) -> int:
        """A quad with a 4 by 4 texture whose 4 middle texels are empty."""
        pixels = [
            (*rgb, 0 if col in (1, 2) and row in (1, 2) else 255)
            for row in range(4)
            for col in range(4)
        ]
        texture = self.rc.texture_buffer.add_texture(
            4, 4, pixels, False, False, "nearest"
        )
        material = self.add_material(texture, cutout)
        quad = Prefab3D.unitary_square()
        quad.material_id = material
        quad.transparent = transparent
        quad.set_local_transform(
            glm.translate(glm.vec3(x, 0, z)) * glm.scale(glm.vec3(2.0))
        )
        self.rc.append_root(quad)
        return material

    def picture(self) -> list[str]:
        """``R`` and ``G`` where the upper half of a cell is red or green."""
        self.rc.clear_canvas()
        self.rc.render(self.camera)

        def letter(row: int, col: int) -> str:
            cell = self.rc.drawing_buffer.get_canvas_cell(row, col)
            if cell["f_r"] > 128:
                return "R"
            return "G" if cell["f_g"] > 128 else "."

        return [
            "".join(letter(row, col) for col in range(self.WIDTH))
            for row in range(self.HEIGHT)
        ]

    # The row where the hole of the near ring ends in the middle of the cells.
    HOLE_END = ".......RRR....RRR......."

    @property
    def HIDDEN(self) -> list[str]:
        return [
            ".......RRRRRRRRRR.......",
            ".......RRRRRRRRRR.......",
            ".......RRR....RRR.......",
            ".......RRR....RRR.......",
            self.HOLE_END,
            ".......RRRRRRRRRR.......",
        ]

    @property
    def SHOWN(self) -> list[str]:
        return [
            ".......RRRRRRRRRR.......",
            ".......RRRRRRRRRR.......",
            ".......RRRGGGGRRR.......",
            ".......RRRGG..RRR.......",
            self.HOLE_END,
            ".......RRRRRRRRRR.......",
        ]

    def add_two_rings(self, cutout: bool, transparent: bool = True) -> tuple[int, int]:
        near = self.add_ring((255, 0, 0), -1.0, 0.0, cutout, transparent)
        far = self.add_ring((0, 255, 0), -0.6, 1.0, cutout, transparent)
        return near, far

    def test_the_hole_of_a_cutout_quad_shows_the_quad_behind(self):
        for transparent in (True, False):
            with self.subTest(transparent=transparent):
                self.setUp()
                self.add_two_rings(cutout=True, transparent=transparent)
                self.assertEqual(self.picture()[:6], self.SHOWN)

    def test_without_cutout_the_hole_hides_the_quad_behind(self):
        self.add_two_rings(cutout=False)
        self.assertEqual(self.picture()[:6], self.HIDDEN)

    def test_cutout_is_changed_on_a_material_of_the_buffer(self):
        near, far = self.add_two_rings(cutout=False)
        buffer = self.rc.material_buffer
        self.assertFalse(buffer.is_cutout(near))
        self.assertEqual(self.picture()[:6], self.HIDDEN)

        buffer.set_cutout(near, True)
        self.assertTrue(buffer.is_cutout(near))
        self.assertFalse(buffer.is_cutout(far))
        self.assertEqual(self.picture()[:6], self.SHOWN)

        buffer.set_cutout(near, False)
        self.assertEqual(self.picture()[:6], self.HIDDEN)


class Test_CutoutImageSprites(RingScene, unittest.TestCase):
    """The rings are pictures with empty texels, drawn without a shader."""

    # A base texture colors the whole cell when only its lower half is drawn.
    HOLE_END = ".......RRRRRRRRRR......."

    def add_material(self, texture: int, cutout: bool) -> int:
        return self.rc.material_buffer.add_base_texture(
            materials.BaseTexturePy(
                albedo_texture_idx=texture,
                # the upper half of the cell from one sample, the lower from the other
                front_uv_0=True,
                back_uv_0=False,
                glyph_method=toglyphmethod.ToGlyphMethodPyStatic(
                    find_glyph_indices_py("▀")
                ),
                blend_mode="alpha_blend",
                glyph_policy="replace_from_shader",
                cutout=cutout,
            )
        )


class Test_CutoutShaderSprites(RingScene, unittest.TestCase):
    """The rings are drawn by a TTSL shader, which gives alpha 0 to the empty texels."""

    def setUp(self):
        super().setUp()
        self.compiled = all_passes_compilation(
            SPRITE_SRC, "sprite", {"u_tex": int, "u_alpha": float}
        )

    def add_material(self, texture: int, cutout: bool) -> int:
        bytecode, template = self.compiled
        registers = template.fork()
        registers.set_variable("u_tex", texture)
        registers.set_variable("u_alpha", 1.0)
        return self.rc.material_buffer.add_shader(
            materials.ShaderPy(
                bytecode,
                default_glyph=find_glyph_indices_py("▀"),
                register_seed=registers.get_register_list(),
                ssa_json=registers.ssa_json(),
                blend_mode="alpha_blend",
                glyph_policy="replace_from_shader",
                cutout=cutout,
            )
        )

    def test_a_uniform_changed_between_two_frames_is_used_by_the_cutout(self):
        near, _ = self.add_two_rings(cutout=True)
        self.assertEqual(self.picture()[:6], self.SHOWN)

        # alpha 0 everywhere: the near ring draws nothing, the far one is whole
        self.rc.material_buffer.set_shader_uniform(near, "u_alpha", 0.0)
        picture = self.picture()
        self.assertNotIn("R", "".join(picture))
        self.assertEqual(picture[2], "..........GGGGGGG.......")

        self.rc.material_buffer.set_shader_uniform(near, "u_alpha", 1.0)
        self.assertEqual(self.picture()[:6], self.SHOWN)


class Test_CutoutApi(unittest.TestCase):
    def test_the_flag_of_the_material_classes(self):
        texture = materials.BaseTexturePy(albedo_texture_idx=0)
        self.assertFalse(texture.cutout)
        texture.cutout = True
        self.assertTrue(texture.cutout)
        self.assertTrue(
            materials.BaseTexturePy(albedo_texture_idx=0, cutout=True).cutout
        )

        shader = materials.ShaderPy(b"")
        self.assertFalse(shader.cutout)
        self.assertTrue(materials.ShaderPy(b"", cutout=True).cutout)

    def test_only_shader_and_texture_materials_can_be_cutouts(self):
        rc = RustRenderContext(4, 4)
        static = rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        self.assertFalse(rc.material_buffer.is_cutout(static))
        with self.assertRaises(ValueError):
            rc.material_buffer.set_cutout(static, True)
        with self.assertRaises(ValueError):
            rc.material_buffer.set_cutout(static + 1, True)
        with self.assertRaises(ValueError):
            rc.material_buffer.is_cutout(static + 1)

    def test_the_rasterizer_needs_the_materials_and_the_textures_together(self):
        rc = RustRenderContext(4, 4)
        with self.assertRaises(ValueError):
            raster_all_py(
                rc.primitive_buffer,
                rc.vertex_buffer,
                rc.drawing_buffer,
                material_buffer=rc.material_buffer,
            )
        # without them, as before: every material is a full shape
        raster_all_py(rc.primitive_buffer, rc.vertex_buffer, rc.drawing_buffer)


if __name__ == "__main__":
    unittest.main()
