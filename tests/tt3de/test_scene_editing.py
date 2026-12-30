# -*- coding: utf-8 -*-
"""Full-view 2D shapes, shader uniforms set at run time, and removal of nodes."""

import math

import pytest
from pyglm import glm

from tt3de.glm_camera import GLMCamera, ViewportScaleMode
from tt3de.points import Point2D, Point3D
from tt3de.prefab3d import Prefab3D
from tt3de.render_context_rust import RustRenderContext
from tt3de.tt3de import materials
from tt3de.tt_2dnodes import (
    TT2DLines,
    TT2DNode,
    TT2DPoints,
    TT2DPolygon,
    TT2DRect,
    TT2DUnitSquare,
)
from tt3de.ttsl.compiler import all_passes_compilation

RED, GREEN = (200, 0, 0), (0, 200, 0)


def make_context(width=20, height=10, **buffer_sizes):
    rc = RustRenderContext(width, height, **buffer_sizes)
    # material 0 is what empty cells show
    rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
    camera = GLMCamera(glm.vec3(0, 0, -5), width, height)
    camera.recalc_fov_h(width, height)
    return rc, camera


def static(rc, rgb) -> int:
    return rc.material_buffer.add_static(rgb, rgb, 0)


def render(rc, camera):
    rc.clear_canvas()
    rc.render(camera)


def back_color(rc, row, col):
    cell = rc.drawing_buffer.get_canvas_cell(row, col)
    return (cell["b_r"], cell["b_g"], cell["b_b"])


def cells_with(rc, rgb):
    return {
        (row, col)
        for row in range(rc.height)
        for col in range(rc.width)
        if back_color(rc, row, col) == rgb
    }


def all_cells(rc):
    return {(row, col) for row in range(rc.height) for col in range(rc.width)}


def usage(rc):
    """How much of each buffer is in use."""
    return (
        rc.transform_buffer.node_count(),
        rc.geometry_buffer.geometry_count(),
        rc.vertex_buffer.get_2d_len(),
        rc.vertex_buffer.get_3d_len(),
        rc.vertex_buffer.get_uv_size(),
        rc.vertex_buffer.get_triangle_count(),
    )


# --- A shape as large as the view fills its last row and column -----------------


@pytest.mark.parametrize("size", [(20, 10), (7, 3), (80, 24), (33, 17)])
@pytest.mark.parametrize("mode", list(ViewportScaleMode))
def test_oversized_polygon_fills_every_cell(size, mode):
    rc, camera = make_context(*size)
    camera.set_viewport_scale_mode(mode)
    # large in every mode: with SCREEN_FILL one unit is about one cell
    square = TT2DUnitSquare(
        transform=glm.scale(glm.vec3(5000.0, 5000.0, 1.0)),
        material_id=static(rc, RED),
        centered=True,
    )
    rc.append_root(square)
    render(rc, camera)
    assert cells_with(rc, RED) == all_cells(rc)


@pytest.mark.parametrize("size", [(20, 10), (7, 3), (33, 17)])
def test_polygon_matching_the_view_exactly_fills_every_cell(size):
    rc, camera = make_context(*size)
    # the inverse of the view matrix turns the corners of the view into a transform
    square = TT2DUnitSquare(
        transform=glm.inverse(camera.view_matrix_2D)
        * glm.scale(glm.vec3(2.0, 2.0, 1.0)),
        material_id=static(rc, RED),
        centered=True,
    )
    rc.append_root(square)
    render(rc, camera)
    assert cells_with(rc, RED) == all_cells(rc)


@pytest.mark.parametrize("flip_x", [False, True])
@pytest.mark.parametrize("flip_y", [False, True])
def test_oversized_rect_fills_every_cell(flip_x, flip_y):
    rc, camera = make_context(20, 10)
    camera.set_flip_x_2d(flip_x)
    camera.set_flip_y_2d(flip_y)
    rect = TT2DRect(
        transform=glm.translate(glm.vec3(-40.0, -40.0, 0.0)),
        width=80.0,
        height=80.0,
        material_id=static(rc, RED),
    )
    rc.append_root(rect)
    render(rc, camera)
    assert cells_with(rc, RED) == all_cells(rc)


def test_half_view_polygon_stops_at_the_middle():
    """The fix for the last column must not make shapes one cell wider."""
    rc, camera = make_context(20, 10)
    camera.set_viewport_scale_mode(ViewportScaleMode.STRETCH)
    to_view = glm.inverse(camera.view_matrix_2D)
    # left half of the view: NDC x from -1 to 0
    square = TT2DUnitSquare(
        transform=to_view
        * glm.translate(glm.vec3(-1.0, -1.0, 0.0))
        * glm.scale(glm.vec3(1.0, 2.0, 1.0)),
        material_id=static(rc, RED),
    )
    rc.append_root(square)
    render(rc, camera)
    assert cells_with(rc, RED) == {(row, col) for row in range(10) for col in range(10)}


# --- Shader uniforms can change after the material is created --------------------

SHADER = """
def shade(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    c: vec3 = u_color * u_gain
    if u_swap:
        c = vec3(c.z, c.y, c.x)
    back: vec4 = vec4(c.x + u_shift.x, c.y + u_shift.y, c.z, u_tint.w)
    return (back, back, u_glyph)
"""
UNIFORMS = {
    "u_color": glm.vec3(1.0, 0.0, 0.0),
    "u_gain": 1.0,
    "u_swap": False,
    "u_shift": glm.vec2(0.0, 0.0),
    "u_tint": glm.vec4(0.0, 0.0, 0.0, 1.0),
    "u_glyph": 65,
}


def add_shader(rc) -> int:
    types = {name: type(value) for name, value in UNIFORMS.items()}
    bytecode, regs = all_passes_compilation(SHADER, "shade", types)
    for name, value in UNIFORMS.items():
        regs.set_variable(name, value)
    shader = materials.ShaderPy(
        bytecode, register_seed=regs.get_register_list(), ssa_json=regs.ssa_json()
    )
    return rc.material_buffer.add_shader(shader)


def shader_scene():
    rc, camera = make_context(8, 4)
    rc.drawing_buffer.set_bit_size_front(8, 8, 8)
    rc.drawing_buffer.set_bit_size_back(8, 8, 8)
    mat = add_shader(rc)
    rc.append_root(
        TT2DUnitSquare(
            transform=glm.scale(glm.vec3(50.0, 50.0, 1.0)),
            material_id=mat,
            centered=True,
        )
    )
    return rc, camera, mat


def test_set_shader_uniform_changes_the_next_render():
    rc, camera, mat = shader_scene()
    render(rc, camera)
    assert back_color(rc, 1, 1) == (255, 0, 0)
    assert rc.drawing_buffer.get_canvas_cell(1, 1)["glyph"] == 65

    buffer = rc.material_buffer
    buffer.set_shader_uniform(mat, "u_color", glm.vec3(0.0, 1.0, 0.0))
    render(rc, camera)
    assert cells_with(rc, (0, 255, 0)) == all_cells(rc)

    buffer.set_shader_uniform(mat, "u_gain", 0.5)
    buffer.set_shader_uniform(mat, "u_glyph", 66)
    render(rc, camera)
    assert back_color(rc, 2, 5) == (0, 128, 0)
    assert rc.drawing_buffer.get_canvas_cell(2, 5)["glyph"] == 66

    buffer.set_shader_uniform(mat, "u_swap", True)
    buffer.set_shader_uniform(mat, "u_color", (0.0, 0.0, 1.0))  # a tuple works too
    buffer.set_shader_uniform(mat, "u_gain", 1)  # an int for a float uniform
    buffer.set_shader_uniform(mat, "u_shift", glm.vec2(0.0, 0.5))
    render(rc, camera)
    assert back_color(rc, 0, 0) == (255, 128, 0)


def test_set_shader_uniform_on_one_material_leaves_the_others():
    rc, camera = make_context(8, 4)
    first, second = add_shader(rc), add_shader(rc)
    rc.material_buffer.set_shader_uniform(first, "u_gain", 0.25)
    assert rc.material_buffer.get_shader_uniform(first, "u_gain") == 0.25
    assert rc.material_buffer.get_shader_uniform(second, "u_gain") == 1.0


def test_shader_uniforms_can_be_read_and_listed():
    rc, camera, mat = shader_scene()
    buffer = rc.material_buffer
    listed = buffer.shader_uniforms(mat)
    for name, kind in [
        ("u_color", "vec3"),
        ("u_gain", "float"),
        ("u_swap", "bool"),
        ("u_shift", "vec2"),
        ("u_tint", "vec4"),
        ("u_glyph", "int"),
    ]:
        assert listed[name] == kind
    assert buffer.get_shader_uniform(mat, "u_color") == (1.0, 0.0, 0.0)
    assert buffer.get_shader_uniform(mat, "u_swap") is False
    assert buffer.get_shader_uniform(mat, "u_glyph") == 65
    buffer.set_shader_uniform(mat, "u_tint", glm.vec4(0.5, 0.25, 0.0, 1.0))
    assert buffer.get_shader_uniform(mat, "u_tint") == (0.5, 0.25, 0.0, 1.0)


def test_set_shader_uniform_refuses_bad_calls():
    rc, camera, mat = shader_scene()
    buffer = rc.material_buffer
    with pytest.raises(KeyError, match="u_colour.*u_color"):
        buffer.set_shader_uniform(mat, "u_colour", glm.vec3(1.0, 1.0, 1.0))
    with pytest.raises(TypeError, match="declared as vec3, got a float"):
        buffer.set_shader_uniform(mat, "u_color", 1.0)
    with pytest.raises(TypeError, match="declared as int, got a float"):
        buffer.set_shader_uniform(mat, "u_glyph", 1.5)
    with pytest.raises(TypeError, match="declared as bool, got a int"):
        buffer.set_shader_uniform(mat, "u_swap", 1)
    with pytest.raises(TypeError, match="must be a bool"):
        buffer.set_shader_uniform(mat, "u_color", "red")
    with pytest.raises(TypeError, match="must be a bool"):
        buffer.set_shader_uniform(mat, "u_color", (1.0, 2.0, 3.0, 4.0, 5.0))
    with pytest.raises(ValueError, match="not a Shader material"):
        buffer.set_shader_uniform(0, "u_color", glm.vec3(1.0, 1.0, 1.0))
    with pytest.raises(ValueError, match="out of range"):
        buffer.set_shader_uniform(99, "u_color", glm.vec3(1.0, 1.0, 1.0))
    with pytest.raises(KeyError):
        buffer.get_shader_uniform(mat, "u_missing")
    # nothing was changed by the refused calls
    render(rc, camera)
    assert back_color(rc, 1, 1) == (255, 0, 0)


# --- Nodes can be removed, and added to a scene that is already inserted ----------


def square(rc, rgb, x=0.0, size=0.5, depth=0.0):
    return TT2DUnitSquare(
        transform=glm.translate(glm.vec3(x, 0.0, depth))
        * glm.scale(glm.vec3(size, size, 1.0)),
        material_id=static(rc, rgb),
        centered=True,
    )


def test_removed_root_is_not_drawn_and_frees_its_buffers():
    rc, camera = make_context()
    empty = usage(rc)
    node = square(rc, RED)
    rc.append_root(node)
    render(rc, camera)
    assert cells_with(rc, RED)
    assert usage(rc) != empty

    rc.remove_root(node)
    assert node.node_id is None and node.geom_id is None and node.rc is None
    assert node not in rc.roots_nodes
    assert usage(rc) == empty
    render(rc, camera)
    assert not cells_with(rc, RED)


def test_removed_node_can_be_appended_again():
    rc, camera = make_context()
    node = square(rc, RED)
    rc.append_root(node)
    render(rc, camera)
    drawn = cells_with(rc, RED)
    node.remove()
    node.set_material_id(static(rc, GREEN))
    rc.append_root(node)
    render(rc, camera)
    assert cells_with(rc, GREEN) == drawn
    assert not cells_with(rc, RED)


def test_remove_takes_the_children_along():
    rc, camera = make_context()
    empty = usage(rc)
    root = TT2DNode()
    group = TT2DNode()
    group.add_child(square(rc, RED, x=-0.5))
    group.add_child(square(rc, GREEN, x=0.5))
    root.add_child(group)
    rc.append_root(root)
    render(rc, camera)
    assert cells_with(rc, RED) and cells_with(rc, GREEN)

    group.remove()
    assert group.parent is None and group not in root.elements
    assert all(child.node_id is None for child in group.elements)
    render(rc, camera)
    assert not cells_with(rc, RED) and not cells_with(rc, GREEN)

    rc.remove_root(root)
    assert usage(rc) == empty


def test_child_added_after_insertion_is_drawn_and_follows_its_parent():
    rc, camera = make_context()
    root = TT2DNode()
    rc.append_root(root)
    render(rc, camera)

    child = square(rc, RED)
    root.add_child(child)
    assert child.node_id is not None and child.rc is rc
    render(rc, camera)
    before = cells_with(rc, RED)
    assert before

    root.set_local_transform(glm.translate(glm.vec3(0.5, 0.0, 0.0)))
    render(rc, camera)
    after = cells_with(rc, RED)
    assert after and min(c for _, c in after) > min(c for _, c in before)

    root.remove_child(child)
    render(rc, camera)
    assert not cells_with(rc, RED)


def test_removing_one_node_leaves_the_others_as_they_were():
    rc, camera = make_context(40, 10)
    nodes = [square(rc, (50 * (i + 1), 0, 0), x=-1.2 + 0.6 * i) for i in range(5)]
    for node in nodes:
        rc.append_root(node)
    render(rc, camera)
    before = {i: cells_with(rc, (50 * (i + 1), 0, 0)) for i in range(5)}
    assert all(before.values())

    nodes[1].remove()
    nodes[3].remove()
    render(rc, camera)
    for i in (0, 2, 4):
        assert cells_with(rc, (50 * (i + 1), 0, 0)) == before[i]
    for i in (1, 3):
        assert not cells_with(rc, (50 * (i + 1), 0, 0))

    # a new node takes a freed slot and does not disturb the others either
    newcomer = square(rc, GREEN, x=-0.6)
    rc.append_root(newcomer)
    assert newcomer.geom_id == 2  # geometry 0 is reserved, the first node had 1
    render(rc, camera)
    assert cells_with(rc, GREEN) == before[1]
    for i in (0, 2, 4):
        assert cells_with(rc, (50 * (i + 1), 0, 0)) == before[i]


def every_kind_of_2d_node(rc, step):
    """One node of each 2D class, with a size that changes from call to call."""
    count = 3 + step % 5
    ring = [
        Point3D(math.cos(i * 6.28 / count) * 0.5, math.sin(i * 6.28 / count) * 0.5, 0.0)
        for i in range(count)
    ]
    polygon = TT2DPolygon(
        point_list=[Point3D(0.0, 0.0, 0.0)] + ring,
        triangles=[(0, i + 1, (i + 1) % count + 1) for i in range(count)],
        uvmap=[(Point2D(0, 0), Point2D(1, 0), Point2D(1, 1))] * count,
        material_id=static(rc, RED) if step == 0 else 1,
    )
    root = TT2DNode()
    root.add_child(TT2DPoints(point_list=ring, material_id=1))
    root.add_child(TT2DLines(point_list=ring, material_id=1))
    root.add_child(polygon)
    root.add_child(TT2DRect(width=0.2, height=0.2, material_id=1))
    return root


def test_adding_and_removing_many_times_does_not_fill_the_buffers():
    # Small buffers: without reuse, a few dozen rounds would overflow them. At most 4
    # trees are alive, which need 20 transforms, 16 geometries and 96 vertices; the
    # vertex buffer has some more, as holes of other sizes are left between the nodes.
    rc, camera = make_context(
        vertex_2d_buffer_size=192,
        geometry_buffer_size=24,
        transform_buffer_size=24,
    )
    live = []
    peak = (0,) * 6
    for step in range(600):
        node = every_kind_of_2d_node(rc, step)
        rc.append_root(node)
        live.append(node)
        if len(live) > 3:
            # not always the oldest: holes of several sizes appear in the middle
            live.pop(step % 3).remove()
        if step % 50 == 0:
            render(rc, camera)
        peak = tuple(max(a, b) for a, b in zip(peak, usage(rc)))
    assert peak[0] <= 24 and peak[1] <= 24 and peak[2] <= 192
    # the UV and triangle buffers grow on demand: they must stay small as well
    assert peak[4] <= 120 and peak[5] <= 60, peak
    render(rc, camera)
    for node in live:
        node.remove()
    assert usage(rc) == (0, 1, 0, 0, 0, 0)
    assert rc.roots_nodes == []


def test_full_buffers_raise_and_keep_nothing_of_the_refused_node():
    rc, camera = make_context(transform_buffer_size=4, auto_grow_buffers=False)
    for _ in range(3):
        rc.append_root(square(rc, RED))
    before = usage(rc)
    tree = TT2DNode()
    tree.add_child(square(rc, GREEN))
    tree.add_child(square(rc, GREEN))
    with pytest.raises(
        RuntimeError, match="transform buffer is full.*transform_buffer_size"
    ):
        rc.append_root(tree)
    assert usage(rc) == before
    assert tree not in rc.roots_nodes
    assert tree.node_id is None and tree.elements[0].node_id is None

    rc, camera = make_context(geometry_buffer_size=3, auto_grow_buffers=False)
    rc.append_root(square(rc, RED))
    rc.append_root(square(rc, RED))
    before = usage(rc)
    with pytest.raises(
        RuntimeError, match="geometry buffer is full.*geometry_buffer_size"
    ):
        rc.append_root(square(rc, GREEN))
    assert usage(rc) == before

    rc, camera = make_context(vertex_2d_buffer_size=6, auto_grow_buffers=False)
    rc.append_root(square(rc, RED))
    before = usage(rc)
    with pytest.raises(ValueError, match="2D vertex buffer is full"):
        rc.append_root(square(rc, GREEN))
    assert usage(rc) == before
    render(rc, camera)

    # the same refusal for a child added to a parent that is already inserted
    rc, camera = make_context(transform_buffer_size=2, auto_grow_buffers=False)
    root = TT2DNode()
    rc.append_root(root)
    root.add_child(square(rc, RED))
    extra = square(rc, GREEN)
    with pytest.raises(RuntimeError, match="transform buffer is full"):
        root.add_child(extra)
    assert extra not in root.elements and extra.parent is None


def test_a_node_cannot_be_inserted_twice():
    rc, camera = make_context()
    node = square(rc, RED)
    rc.append_root(node)
    before = usage(rc)
    with pytest.raises(ValueError, match="Already inserted"):
        rc.append_root(node)
    # the refused call must not release the node that was inserted the first time
    assert usage(rc) == before
    assert rc.roots_nodes == [node]
    render(rc, camera)
    assert cells_with(rc, RED)


def test_3d_nodes_can_be_removed_and_added_again():
    rc, camera = make_context(40, 20)
    camera.set_projectioninfo(dist_min=0.1, dist_max=100.0)
    camera.move_at(glm.vec3(0.0, 0.0, -3.0))
    camera.point_at(glm.vec3(0.0, 0.0, 0.0))
    empty = usage(rc)
    red = static(rc, RED)

    def cube():
        node = Prefab3D.unitary_cube()
        node.material_id = red
        return node

    first = cube()
    rc.append_root(first)
    one_cube = usage(rc)
    render(rc, camera)
    drawn = cells_with(rc, RED)
    assert drawn

    for _ in range(50):
        other = cube()
        rc.append_root(other)
        other.remove()
    assert usage(rc) == one_cube

    first.remove()
    assert usage(rc) == empty
    render(rc, camera)
    assert not cells_with(rc, RED)

    rc.append_root(first)
    render(rc, camera)
    assert cells_with(rc, RED) == drawn


def test_negative_triangle_indices_count_from_the_end():
    """Some model files index the last vertices with negative numbers."""
    rc, camera = make_context()
    corners = [
        Point3D(-0.5, -0.5, 0.0),
        Point3D(0.5, -0.5, 0.0),
        Point3D(0.5, 0.5, 0.0),
        Point3D(-0.5, 0.5, 0.0),
    ]
    uv = (Point2D(0, 0), Point2D(1, 0), Point2D(1, 1))

    def cells(triangles):
        node = TT2DPolygon(
            point_list=corners,
            triangles=triangles,
            uvmap=[uv] * 2,
            material_id=static(rc, RED),
        )
        rc.append_root(node)
        render(rc, camera)
        drawn = cells_with(rc, RED)
        node.remove()
        return drawn

    assert cells([(0, 1, -2), (-2, -1, 0)]) == cells([(0, 1, 2), (2, 3, 0)])
