# -*- coding: utf-8 -*-
"""Billboard nodes and ``TT3DSprite``: a picture on one quad that faces the camera."""

import math
import unittest

from pyglm import glm

from tt3de.glm_camera import GLMCamera
from tt3de.prefab3d import Prefab3D
from tt3de.render_context_rust import RustRenderContext
from tt3de.tt3de import find_glyph_indices_py
from tt3de.tt_3dnodes import TT3DSprite

WIDTH, HEIGHT = 40, 20
RED, GREEN, BLUE, WHITE = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)
LETTERS = {RED: "R", GREEN: "G", BLUE: "B", WHITE: "W"}


class Scene:
    """A render context, a camera that looks at the origin, and pictures as letters."""

    def __init__(self, distance: float = 4.0):
        self.rc = RustRenderContext(WIDTH, HEIGHT)
        self.rc.material_buffer.add_static(
            (0, 0, 0), (0, 0, 0), find_glyph_indices_py(" ")
        )
        self.camera = GLMCamera(glm.vec3(0, 0, -distance), WIDTH, HEIGHT)
        self.distance = distance

    def texture(self, rows: list[list[tuple]]) -> int:
        """A texture from rows of colors, the first row first; ``None`` is empty."""
        pixels = [
            (*color, 255) if color is not None else (0, 0, 0, 0)
            for row in rows
            for color in row
        ]
        return self.rc.texture_buffer.add_texture(
            len(rows[0]), len(rows), pixels, False, False, "nearest"
        )

    def sprite(self, rows: list[list[tuple]], **options) -> TT3DSprite:
        material = TT3DSprite.texture_material(self.rc, self.texture(rows))
        sprite = TT3DSprite(material_id=material, **options)
        self.rc.append_root(sprite)
        return sprite

    def orbit(self, yaw: float, pitch: float = 0.0) -> None:
        """Put the camera on a sphere around the origin, looking at it."""
        self.camera.move_at(
            glm.vec3(
                -math.sin(yaw) * math.cos(pitch),
                math.sin(pitch),
                -math.cos(yaw) * math.cos(pitch),
            )
            * self.distance
        )
        self.camera.point_at(glm.vec3(0, 0, 0))

    def picture(self) -> list[str]:
        """One letter per cell, from the color of its upper half; ``.`` for the rest."""
        self.rc.clear_canvas()
        self.rc.render(self.camera)

        def letter(row: int, col: int) -> str:
            cell = self.rc.drawing_buffer.get_canvas_cell(row, col)
            return LETTERS.get((cell["f_r"], cell["f_g"], cell["f_b"]), ".")

        return [
            "".join(letter(row, col) for col in range(WIDTH)) for row in range(HEIGHT)
        ]


def box(picture: list[str]) -> tuple[int, int, int, int]:
    """First and last column, first and last row of the cells that are drawn."""
    cells = [
        (row, col)
        for row, line in enumerate(picture)
        for col, char in enumerate(line)
        if char != "."
    ]
    rows = [row for row, _ in cells]
    cols = [col for _, col in cells]
    return min(cols), max(cols), min(rows), max(rows)


def width(picture: list[str]) -> int:
    left, right, _, _ = box(picture)
    return right - left + 1


def height(picture: list[str]) -> int:
    _, _, top, bottom = box(picture)
    return bottom - top + 1


QUARTERS = [[RED, GREEN], [BLUE, WHITE]]  # first row: red then green


class Test_SpritePicture(unittest.TestCase):
    def test_the_first_row_of_the_texture_is_the_top_and_its_first_texel_the_left(self):
        scene = Scene()
        scene.sprite(QUARTERS, size=(2.0, 2.0), anchor=(0.5, 0.5))
        picture = scene.picture()
        left, right, top, bottom = box(picture)
        self.assertEqual(picture[top][left], "R")
        self.assertEqual(picture[top][right], "G")
        self.assertEqual(picture[bottom][left], "B")
        self.assertEqual(picture[bottom][right], "W")

    def test_the_anchor_is_the_point_of_the_picture_at_the_position(self):
        scene = Scene()
        sprite = scene.sprite([[RED]], size=(2.0, 2.0))  # stands on its position
        middle = HEIGHT // 2
        left, right, top, bottom = box(scene.picture())
        self.assertEqual(left + right, WIDTH - 1, "centered on the position")
        self.assertEqual(bottom, middle - 1, "the feet are at the height of the eye")

        sprite.remove()
        scene.sprite([[RED]], size=(2.0, 2.0), anchor=(0.0, 1.0))  # hangs by a corner
        left, right, top, bottom = box(scene.picture())
        self.assertEqual((left, top), (WIDTH // 2, middle))

    def test_position_and_size_move_and_scale_the_sprite(self):
        scene = Scene()
        sprite = scene.sprite([[RED]], size=(1.0, 1.0), anchor=(0.5, 0.5))
        small = scene.picture()

        sprite.size = (2.0, 3.0)
        self.assertEqual(sprite.size, glm.vec2(2.0, 3.0))
        large = scene.picture()
        # twice as wide and three times as high, to the nearest cells
        self.assertAlmostEqual(width(large), 2 * width(small), delta=2)
        self.assertAlmostEqual(height(large), 3 * height(small), delta=2)
        self.assertGreater(height(large), 2 * height(small))

        sprite.position = glm.vec3(1.0, 0.0, 0.0)
        self.assertEqual(sprite.position, glm.vec3(1.0, 0.0, 0.0))
        moved = scene.picture()
        self.assertGreater(box(moved)[0], box(large)[0])
        self.assertEqual(width(moved), width(large))


class Test_SpriteFrames(unittest.TestCase):
    # a sheet of 3 columns and 2 rows, one color per frame, and an empty frame
    SHEET = [[RED, GREEN, BLUE], [WHITE, None, RED]]

    def setUp(self):
        self.scene = Scene()
        self.sprite = self.scene.sprite(
            self.SHEET, size=(2.0, 2.0), anchor=(0.5, 0.5), frames=(3, 2)
        )

    def shown(self) -> set[str]:
        return set("".join(self.scene.picture())) - {"."}

    def test_a_frame_is_one_picture_of_the_sheet_counted_row_by_row(self):
        self.assertEqual(self.shown(), {"R"})
        whole = self.scene.picture()
        for frame, letter in ((1, "G"), (2, "B"), (3, "W"), (5, "R"), (0, "R")):
            self.sprite.frame = frame
            self.assertEqual(self.sprite.frame, frame)
            self.assertEqual(self.shown(), {letter}, frame)
            # the quad is the same, only the picture changes
            self.assertEqual(box(self.scene.picture()), box(whole))

    def test_an_empty_frame_draws_nothing(self):
        self.sprite.frame = 4
        self.assertEqual(self.shown(), set())

    def test_a_frame_out_of_the_sheet_is_refused(self):
        for frame in (6, -1):
            with self.assertRaises(ValueError):
                self.sprite.frame = frame
        self.assertEqual(self.sprite.frame, 0)
        with self.assertRaises(ValueError):
            TT3DSprite(frames=(2, 2), frame=4)
        with self.assertRaises(ValueError):
            TT3DSprite(frames=(0, 1))

    def test_the_frame_can_be_chosen_before_the_sprite_is_in_the_context(self):
        scene = Scene()
        material = TT3DSprite.texture_material(scene.rc, scene.texture(self.SHEET))
        sprite = TT3DSprite(material_id=material, frames=(3, 2), frame=1)
        sprite.frame = 2
        scene.rc.append_root(sprite)
        self.assertEqual(set("".join(scene.picture())) - {"."}, {"B"})

    def test_the_frame_is_kept_when_the_sprite_is_removed_and_added_again(self):
        self.sprite.frame = 1
        self.sprite.remove()
        self.assertEqual(self.shown(), set())
        self.sprite.frame = 2  # while it is out of the context
        self.scene.rc.append_root(self.sprite)
        self.assertEqual(self.shown(), {"B"})

    def test_flip_x_mirrors_the_picture(self):
        scene = Scene()
        sprite = scene.sprite(QUARTERS, size=(2.0, 2.0), anchor=(0.5, 0.5))
        plain = scene.picture()
        sprite.flip_x = True
        self.assertEqual(scene.picture(), [line[::-1] for line in plain])
        sprite.flip_x = False
        self.assertEqual(scene.picture(), plain)


class Test_Billboard(unittest.TestCase):
    def test_a_sprite_faces_the_camera_from_every_side(self):
        scene = Scene()
        scene.sprite(QUARTERS, size=(2.0, 2.0), anchor=(0.5, 0.5))
        front = scene.picture()
        for yaw in (0.6, 1.5, math.pi, -2.2):
            scene.orbit(yaw)
            # seen from the side or from behind: the same picture, not a thin or
            # mirrored one
            self.assertEqual(scene.picture(), front, yaw)

    def test_a_plain_quad_does_not(self):
        scene = Scene()
        sprite = scene.sprite(
            QUARTERS, size=(2.0, 2.0), anchor=(0.5, 0.5), billboard=None
        )
        self.assertIsNone(sprite.billboard)
        front = scene.picture()
        scene.orbit(1.2)
        self.assertLess(width(scene.picture()), width(front) * 0.6)
        scene.orbit(math.pi)  # from behind: a triangle is one-sided
        self.assertEqual(set("".join(scene.picture())), {"."})

    def test_upright_stays_vertical_and_screen_follows_the_camera(self):
        heights = {}
        for mode in ("upright", "screen"):
            scene = Scene()
            scene.sprite([[RED]], size=(2.0, 2.0), anchor=(0.5, 0.5), billboard=mode)
            level = height(scene.picture())
            scene.orbit(0.0, pitch=1.0)  # the camera looks down from above
            heights[mode] = height(scene.picture()) / level
        # seen from above, a standing picture looks shorter; a screen one does not
        self.assertAlmostEqual(heights["screen"], 1.0, delta=0.12)
        self.assertLess(heights["upright"], 0.75)

    def test_the_billboard_is_changed_on_a_node_of_the_scene(self):
        scene = Scene()
        sprite = scene.sprite(QUARTERS, size=(2.0, 2.0), anchor=(0.5, 0.5))
        scene.orbit(1.2)
        facing = width(scene.picture())
        sprite.billboard = None
        self.assertLess(width(scene.picture()), facing * 0.6)
        sprite.billboard = "screen"
        self.assertEqual(width(scene.picture()), facing)
        with self.assertRaises(ValueError):
            sprite.billboard = "sideways"
        self.assertEqual(sprite.billboard, "screen")

    def test_any_3d_node_can_be_a_billboard(self):
        scene = Scene()
        material = scene.rc.material_buffer.add_static(
            RED, RED, find_glyph_indices_py("▀")
        )
        quad = Prefab3D.unitary_square()
        quad.material_id = material
        quad.billboard = "upright"  # before the node is in the context
        quad.set_local_transform(glm.scale(glm.vec3(2.0, 2.0, 1.0)))
        scene.rc.append_root(quad)
        front = scene.picture()
        self.assertIn("R", "".join(front))
        scene.orbit(2.0)
        self.assertEqual(width(scene.picture()), width(front))

    def test_the_billboard_of_a_removed_node_is_not_kept_for_the_next_one(self):
        scene = Scene()
        sprite = scene.sprite([[RED]], size=(2.0, 2.0), anchor=(0.5, 0.5))
        node_id = sprite.node_id
        sprite.remove()

        plain = scene.sprite(
            [[GREEN]], size=(2.0, 2.0), anchor=(0.5, 0.5), billboard=None
        )
        self.assertEqual(plain.node_id, node_id)
        self.assertIsNone(scene.rc.transform_buffer.get_node_billboard(node_id))
        front = width(scene.picture())
        scene.orbit(1.2)
        self.assertLess(width(scene.picture()), front * 0.6)

    def test_the_transform_buffer_checks_the_mode_and_the_node(self):
        transforms = RustRenderContext(4, 4).transform_buffer
        node = transforms.add_node_transform(glm.mat4(1.0))
        transforms.set_node_billboard(node, "upright")
        self.assertEqual(transforms.get_node_billboard(node), "upright")
        transforms.set_node_billboard(node, None)
        self.assertIsNone(transforms.get_node_billboard(node))
        with self.assertRaises(ValueError):
            transforms.set_node_billboard(node, "sideways")
        with self.assertRaises(ValueError):
            transforms.set_node_billboard(node + 1, "screen")


class Test_SpritesHideNothingWhereTheyAreEmpty(unittest.TestCase):
    def test_a_sprite_behind_shows_in_the_empty_texels_of_the_one_in_front(self):
        scene = Scene()
        ring = [[RED, RED, RED], [RED, None, RED], [RED, RED, RED]]
        scene.sprite(ring, size=(3.0, 3.0), anchor=(0.5, 0.5))
        behind = scene.sprite([[GREEN]], size=(3.0, 3.0), anchor=(0.5, 0.5))
        behind.position = glm.vec3(0.0, 0.0, 2.0)
        picture = scene.picture()
        self.assertEqual(picture[HEIGHT // 2][WIDTH // 2], "G")
        self.assertIn("R", picture[HEIGHT // 2])


class Test_SetUvs(unittest.TestCase):
    def test_uv_triplets_are_replaced_in_place(self):
        vertices = RustRenderContext(4, 4).vertex_buffer
        start = vertices.add_uvs([((0, 0), (1, 0), (1, 1)), ((0, 0), (1, 1), (0, 1))])
        vertices.set_uvs(start + 1, [((0.5, 0.5), (0.25, 0.75), (0.0, 1.0))])
        self.assertEqual(vertices.get_uv(start), ((0, 0), (1, 0), (1, 1)))
        self.assertEqual(
            vertices.get_uv(start + 1), ((0.5, 0.5), (0.25, 0.75), (0.0, 1.0))
        )
        with self.assertRaises(ValueError):
            vertices.set_uvs(start + 1, [((0, 0), (0, 0), (0, 0))] * 2)


if __name__ == "__main__":
    unittest.main()
