# -*- coding: utf-8 -*-
import pytest
from pyglm import glm

from tests.tt3de.demo_harness import load_demo, picture, play
from tt3de.tt3de import find_glyph_indices_py

demo = load_demo("3d/engraving")
W, H = 120, 40
STROKES = {find_glyph_indices_py(char) for char in demo.STROKES}
SHAPES = range(len(demo.SHAPES))


class Plate:
    """The picture without its frame: paper, shape, and outline cells."""

    def __init__(self, view) -> None:
        view.post_render_step = lambda: None
        self.view = view

    def look(self) -> None:
        _, paper, pen, line = demo.STYLES[self.view.style]
        self.cells = picture(self.view)
        blue = round(paper[2] * 256)
        self.depth = [cell["b_b"] - blue for cell in self.cells]
        line = [int(256 * c) for c in line]
        self.edges = {
            i
            for i, cell in enumerate(self.cells)
            if self.depth[i]
            and all(abs(cell[f"f_{c}"] - v) <= 1 for c, v in zip("rgb", line))
        }

    def neighbors(self, i: int) -> list[int]:
        return [i - 1, i + 1, i - W, i + W]


def set_up(view, step, shape: int, style: int = 1, width: int = 1) -> Plate:
    view.shape, view.style, view.width = shape, style, width
    view.tilt = demo.SHAPES[shape][4][1]
    view.turning = False
    plate = Plate(view)
    for _ in range(3):  # the outline comes from the previous frame
        step()
    plate.look()
    return plate


def test_strokes_go_across_the_normal():
    table = demo.strokes_texture()
    size = len(table)
    middle = size // 2
    assert table[middle][-1] == table[middle][0] == "|"
    assert table[0][middle] == table[-1][middle] == "-"
    # Rows of the table go with a normal that points up: up and right is "\".
    assert table[-1][-1] == table[0][0] == "\\"
    assert table[-1][0] == table[0][-1] == "/"


@pytest.mark.parametrize("shape", SHAPES)
def test_shapes_fit_and_their_normals_point_outside(shape):
    _, surface, cuts, _, _ = demo.SHAPES[shape]
    mesh, outside = demo.surface_mesh(surface, cuts)
    points = [glm.vec3(p.x, p.y, p.z) for p in mesh.vertex_list]
    assert max(map(glm.length, points)) < demo.RADIUS + 0.15
    volume = sum(
        glm.dot(points[a], glm.cross(points[b], points[c]))
        for a, b, c in mesh.triangles
    )
    assert volume < -1.0  # the winding that the engine shows
    texels = demo.normals_texture(surface, outside)
    assert len(texels) == demo.NORMALS_U * demo.NORMALS_V * 4
    # A step along the normal makes the surface larger: away from the middle of the tube.
    for i in (30, 90, 150, 200):
        ring = [surface(i / demo.NORMALS_U, j / 8) for j in range(8)]
        if demo.SHAPES[shape][0] == "Pawn":
            continue  # it has no tube
        center = sum(ring, glm.vec3(0)) / 8
        for j in (8, 24, 40):
            at = (j * demo.NORMALS_U + i) * 4
            normal = glm.vec3(*(b / 127.5 - 1.0 for b in texels[at : at + 3]))
            place = surface(i / demo.NORMALS_U, j / demo.NORMALS_V)
            assert glm.dot(normal, place - center) > 0.0


@pytest.mark.parametrize("shape", SHAPES)
def test_the_outline_is_closed(monkeypatch, shape):
    async def scenario(pilot, view, step):
        for yaw in (0.3, 1.9, 4.0):
            view.yaw = yaw
            plate = set_up(view, step, shape)
            solid = {i for i, depth in enumerate(plate.depth) if depth}
            assert len(solid) > 300
            border = {
                i for i in solid if any(n not in solid for n in plate.neighbors(i))
            }
            assert border <= plate.edges
            assert all(plate.cells[i]["glyph"] in STROKES for i in plate.edges)
            # The depth is hidden: the paper is only a little lighter.
            assert max(plate.depth) <= demo.DEPTHS

    play(monkeypatch, demo.Engraving, scenario, (W, H))


def test_a_part_in_front_of_another_has_an_edge(monkeypatch):
    async def scenario(pilot, view, step):
        plate = set_up(view, step, shape=1)
        inner = [
            i for i in plate.edges if all(plate.depth[n] for n in plate.neighbors(i))
        ]
        assert len(inner) > 20
        for i in inner:
            drop = plate.depth[i] - min(plate.depth[n] for n in plate.neighbors(i))
            assert drop > demo.JUMP

    play(monkeypatch, demo.Engraving, scenario, (W, H))


def test_the_light_comes_from_the_top_left(monkeypatch):
    async def scenario(pilot, view, step):
        plate = set_up(view, step, shape=0, style=0)
        dense = [find_glyph_indices_py(char) for char in demo.RAMP]
        sums = {"lit": [], "shade": []}
        for i, depth in enumerate(plate.depth):
            glyph = plate.cells[i]["glyph"]
            if depth and i not in plate.edges and glyph in dense:
                row, col = divmod(i, W)
                away = (col - W / 2) + 2.0 * (row - H / 2)
                sums["shade" if away > 0 else "lit"].append(dense.index(glyph))
        shade, lit = (sum(sums[k]) / len(sums[k]) for k in ("shade", "lit"))
        assert shade > lit

    play(monkeypatch, demo.Engraving, scenario, (W, H))


def test_width_and_styles(monkeypatch):
    async def scenario(pilot, view, step):
        counts = [len(set_up(view, step, 0, width=width).edges) for width in (0, 1, 2)]
        assert counts[0] == 0
        assert counts[2] > 1.5 * counts[1] > 60
        assert set_up(view, step, 0, style=2).edges
        tones = set_up(view, step, 0, style=demo.TONES_ONLY)
        assert not {c["glyph"] for c in tones.cells} & {find_glyph_indices_py("|")}

    play(monkeypatch, demo.Engraving, scenario, (W, H))


def test_controls(monkeypatch):
    async def scenario(pilot, view, step):
        yaw = view.yaw
        step(1.0)
        assert view.yaw == pytest.approx(yaw + demo.SPIN, rel=0.1)
        await pilot.press("space", "s", "o", "right_square_bracket")
        assert (view.style, view.shape, view.width) == (1, 1, 2)
        yaw, tilt = view.yaw, view.tilt
        step(1.0)
        assert view.yaw == yaw
        await pilot.mouse_down(view, offset=(40, 20))
        await pilot.hover(view, offset=(50, 22))
        await pilot.mouse_up(view, offset=(50, 22))
        assert view.yaw != yaw and view.tilt != tilt
        assert view.dragged is None
        # Tiny and large views.
        for size in ((30, 12), (180, 50)):
            await pilot.resize_terminal(*size)
            step()

    play(monkeypatch, demo.Engraving, scenario, (W, H))
