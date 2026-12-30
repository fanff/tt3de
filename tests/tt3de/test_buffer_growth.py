# -*- coding: utf-8 -*-
"""Buffers grow when they are full, unless the render context was told not to."""

import pytest
from pyglm import glm

from tt3de.glm_camera import GLMCamera
from tt3de.prefab3d import Prefab3D
from tt3de.render_context_rust import RustRenderContext
from tt3de.tt3de import (
    GeometryBufferPy,
    MaterialBufferPy,
    PrimitiveBufferPy,
    TextureBufferPy,
    TransformPackPy,
    VertexBufferPy,
)
from tt3de.tt_2dnodes import TT2DNode, TT2DUnitSquare
from tt3de.tt_3dnodes import TT3DNode

WIDTH, HEIGHT = 40, 20
# Every buffer too small for the scene below.
TINY = dict(
    vertex_buffer_size=4,
    uv_buffer_size=2,
    vertex_2d_buffer_size=4,
    geometry_buffer_size=2,
    primitive_buffer_size=2,
    transform_buffer_size=2,
    texture_buffer_size=1,
    material_buffer_size=2,
)
LARGE = {name: 4096 for name in TINY}
BUFFERS = {name.removesuffix("_buffer_size") for name in TINY}


def make_context(**options):
    rc = RustRenderContext(WIDTH, HEIGHT, **options)
    camera = GLMCamera(glm.vec3(0, 0, -5), WIDTH, HEIGHT)
    camera.recalc_fov_h(WIDTH, HEIGHT)
    return rc, camera


def build_scene(rc):
    """Cubes and squares with their own textures and materials: every buffer is used."""
    rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)  # what empty cells show
    material_ids = []
    for index in range(6):
        shade = 40 * (index + 1)
        texture = rc.texture_buffer.add_texture(
            2, 2, [(shade, 255 - shade, 30 * index, 255)] * 4
        )
        material_ids.append(rc.material_buffer.add_textured(texture, 1))

    world = TT3DNode()
    for index, material_id in enumerate(material_ids):
        cube = Prefab3D.unitary_cube()
        cube.material_id = material_id
        cube.set_local_transform(
            glm.translate(glm.vec3(-3.0 + 1.2 * index, 0.5 * (index % 2), 0.0))
            * glm.rotate(0.4 + index, glm.vec3(0.3, 1.0, 0.2))
        )
        world.add_child(cube)
    rc.append_root(world)

    overlay = TT2DNode()
    for index, material_id in enumerate(material_ids):
        square = TT2DUnitSquare(
            transform=glm.translate(glm.vec3(-0.9 + 0.3 * index, -0.9, 0.0))
            * glm.scale(glm.vec3(0.2, 0.2, 1.0)),
            material_id=material_id,
        )
        overlay.add_child(square)
    rc.append_root(overlay)


def picture(rc, camera):
    rc.clear_canvas()
    rc.render(camera)
    return [
        tuple(sorted(rc.drawing_buffer.get_canvas_cell(row, col).items()))
        for row in range(rc.height)
        for col in range(rc.width)
    ]


def test_tiny_buffers_grow_and_draw_the_same_picture_as_large_ones():
    large, camera = make_context(**LARGE)
    build_scene(large)
    expected = picture(large, camera)
    assert len(set(expected)) > 4, "the scene must draw something to compare"

    tiny, camera = make_context(**TINY)
    assert tiny.auto_grow_buffers
    build_scene(tiny)
    assert picture(tiny, camera) == expected
    # a second frame, once the primitive buffer has its final size
    assert picture(tiny, camera) == expected


def test_buffer_stats_report_use_and_the_capacity_after_growth():
    rc, camera = make_context(**TINY)
    stats = rc.buffer_stats()
    assert set(stats) == BUFFERS
    for name, size in TINY.items():
        assert stats[name.removesuffix("_buffer_size")][1] == size

    build_scene(rc)
    picture(rc, camera)
    grown = rc.buffer_stats()
    for name, (used, capacity) in grown.items():
        assert used > 0, name
        if name == "uv":
            # the UV capacity is the starting size, which only limits a fixed buffer
            assert used > capacity == TINY["uv_buffer_size"]
            continue
        assert used <= capacity, name
        assert capacity > TINY[f"{name}_buffer_size"], name

    # the same numbers size a context that does not grow
    sizes = {f"{name}_buffer_size": used for name, (used, _) in grown.items()}
    fixed, camera = make_context(auto_grow_buffers=False, **sizes)
    build_scene(fixed)
    expected = picture(rc, camera)
    assert picture(fixed, camera) == expected
    assert fixed.buffer_stats() == {
        name: (used, used) for name, (used, _) in grown.items()
    }


@pytest.mark.parametrize(
    "buffer, error, message",
    [
        ("vertex", ValueError, "3D vertex buffer is full"),
        ("uv", ValueError, "UV buffer is full"),
        ("vertex_2d", ValueError, "2D vertex buffer is full"),
        ("geometry", RuntimeError, "geometry buffer is full"),
        ("transform", RuntimeError, "transform buffer is full"),
        ("texture", ValueError, "texture buffer is full"),
        ("material", ValueError, "material buffer is full"),
    ],
)
def test_a_fixed_buffer_that_is_too_small_raises(buffer, error, message):
    sizes = dict(LARGE)
    sizes[f"{buffer}_buffer_size"] = TINY[f"{buffer}_buffer_size"]
    rc, camera = make_context(auto_grow_buffers=False, **sizes)
    assert not rc.auto_grow_buffers
    with pytest.raises(error, match=message):
        build_scene(rc)
    used, capacity = rc.buffer_stats()[buffer]
    assert used <= capacity == TINY[f"{buffer}_buffer_size"]


def test_a_fixed_primitive_buffer_that_is_too_small_raises_when_rendering():
    sizes = dict(LARGE)
    sizes["primitive_buffer_size"] = 3
    rc, camera = make_context(auto_grow_buffers=False, **sizes)
    build_scene(rc)
    rc.clear_canvas()
    with pytest.raises(
        RuntimeError, match=r"primitive buffer is full \(3 primitives\): \d+ primitives"
    ):
        rc.render(camera)
    assert rc.primitive_buffer.dropped_count() > 0
    assert rc.buffer_stats()["primitive"] == (3, 3)


def test_low_level_buffers_grow_by_default():
    for buffer in (
        VertexBufferPy(4, 4, 4),
        GeometryBufferPy(2),
        PrimitiveBufferPy(2),
        TransformPackPy(2),
        TextureBufferPy(1),
        MaterialBufferPy(2),
    ):
        assert buffer.growable is True
    for buffer in (
        VertexBufferPy(4, 4, 4, growable=False),
        GeometryBufferPy(2, growable=False),
        PrimitiveBufferPy(2, growable=False),
        TransformPackPy(2, growable=False),
        TextureBufferPy(1, growable=False),
        MaterialBufferPy(2, growable=False),
    ):
        assert buffer.growable is False


def test_low_level_add_methods_raise_on_a_full_fixed_buffer():
    vertices = VertexBufferPy(1, 1, 1, growable=False)
    vertices.add_3d_vertex(0.0, 0.0, 0.0)
    with pytest.raises(ValueError, match="3D vertex buffer is full"):
        vertices.add_3d_vertex(0.0, 0.0, 0.0)
    vertices.add_2d_vertex(0.0, 0.0, 0.0)
    with pytest.raises(ValueError, match="2D vertex buffer is full"):
        vertices.add_2d_vertex(0.0, 0.0, 0.0)
    uv = glm.vec2(0.0, 0.0)
    vertices.add_uv(uv, uv, uv)
    with pytest.raises(ValueError, match="UV buffer is full"):
        vertices.add_uv(uv, uv, uv)
    # the triangle is refused before anything of it is stored
    with pytest.raises(ValueError, match="UV buffer is full"):
        vertices.add_triangles(
            [(0, 0, 0)], [((0, 0), (0, 0), (0, 0))], [(0.0, 0.0, 1.0)]
        )
    assert vertices.get_triangle_count() == 0

    geometries = GeometryBufferPy(1, growable=False)
    geometries.add_point_3d(0, 0, 0, 0)
    with pytest.raises(RuntimeError, match="geometry buffer is full"):
        geometries.add_point_3d(0, 0, 0, 0)

    transforms = TransformPackPy(1, growable=False)
    transforms.add_node_transform(glm.mat4(1.0))
    with pytest.raises(RuntimeError, match="transform buffer is full"):
        transforms.add_node_transform(glm.mat4(1.0))

    materials = MaterialBufferPy(1, growable=False)
    materials.add_static((0, 0, 0), (0, 0, 0), 0)
    for add in (
        lambda: materials.add_static((0, 0, 0), (0, 0, 0), 0),
        lambda: materials.add_textured(0, 0),
        lambda: materials.add_debug_uv(0),
        lambda: materials.add_debug_depth(0),
    ):
        with pytest.raises(
            ValueError, match=r"material buffer is full \(1 materials\)"
        ):
            add()
    assert materials.count() == 1
