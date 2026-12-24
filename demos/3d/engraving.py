# -*- coding: utf-8 -*-
"""Engraving: solid shapes drawn with a pen, an outline and some hatching.

- **drag**: turn the shape; **scroll**: closer, further;
- **s**: style (ink, hatching, blueprint, and only the tones to compare);
- **o**: next shape; **[** and **]**: thinner, thicker outline;
- **space**: stop the turning.

Drawing an outline needs the depth of the *neighbor* cells, and a shader only knows its
own. So each cell hides its depth in the paper: the back color is up to 16 steps out of
256 lighter, as if the light fell on it. In the next frame the TTSL shader reads the four neighbors with
``tt_previousBackAt``. Where one of them is much further, this cell is on an edge, of the
shape or of a part of it that passes in front of another.

The stroke follows the edge: the normal of the surface, turned to the camera, picks ``|``,
``/``, ``-`` or ``\\`` in a small table. The hatching uses the same table, so the strokes
go round the volumes. The normals come from a texture, so they are smooth. No asset.

Run:
    uv run python demos/3d/engraving.py
"""

from collections.abc import Callable
from math import atan, atan2, cos, exp, pi, sin, sqrt, tan, tau

from pyglm import glm
from textual import events
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.points import Point2D, Point3D
from tt3de.prefab3d import Prefab3D
from tt3de.textual_standalone import TT3DViewStandAlone
from tt3de.tt3de import (  # type: ignore[reportMissingImports]
    find_glyph_indices_py,
    materials,
)
from tt3de.tt_3dnodes import TT3DPolygon
from tt3de.ttsl.compiler import all_passes_compilation

DEMO_TAGS = ("scene", "interactive", "ttsl", "glyphs", "textures", "text")

# --- Shaders -------------------------------------------------------------------------

DEPTHS = 16  # steps of color; the paper is 0 and the shape goes from 4 to 16
DEPTH_MIN = 4
JUMP = 2.5  # an edge is where the depth changes by more steps than this

INK_SRC = f"""
def ink(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    # Normal of the surface, from the texture, then turned to the camera.
    q: vec4 = tt_texture(u_normals, tt_TexCoord0)
    m: vec3 = normalize(vec3(q.x * 2.0 - 1.0, q.y * 2.0 - 1.0, q.z * 2.0 - 1.0))
    n: vec3 = vec3(dot(m, u_right), dot(m, u_up), dot(m, u_ahead))

    # Depth, in steps of color: larger is closer. It is read back from the blue.
    near: float = (u_far - abs(tt_ViewPos.z)) * u_depth + {DEPTH_MIN}.0
    near = floor(clamp(near, {DEPTH_MIN}.0, {DEPTHS}.0) + 0.5)
    # The red and the green follow, to keep the hue of the paper.
    lift: float = near / 256.0
    paper: vec4 = vec4(u_paper.x + lift, u_paper.y + lift, u_paper.z + lift, 1.0)

    # On an edge, a neighbor of the previous frame was much further.
    edge: int = 0
    for i in range(8):
        if i < u_reach:
            there: float = tt_previousBackAt(tt_FragCoord + u_side[i]).z
            if near - (there - u_paper.z) * 256.0 > {JUMP}:
                edge = 1

    # The stroke that goes along the surface: across the normal seen on the screen.
    flat_: vec2 = vec2(n.x, n.y) / max(length(vec2(n.x, n.y)), 0.0001)
    across: int = int(flat_.x * 15.5 + 16.0)
    up: int = int(flat_.y * 15.5 + 16.0)
    stroke: int = int(tt_texel(u_strokes, across, up).w * 255.0 + 0.5)
    if edge == 1:
        return (vec4(u_line.x, u_line.y, u_line.z, 1.0), paper, stroke)

    light: float = clamp(dot(n, u_light) * 0.95 + 0.10, 0.0, 0.999)
    pen: vec4 = vec4(u_pen.x, u_pen.y, u_pen.z, 1.0)
    row: float = tt_FragCoord.y
    turn: float = mod(tt_FragCoord.x + row, 2.0)
    if u_style == 0:
        # Ink: the shadow is dense.
        return (pen, paper, int(tt_texel(u_ramp, int((0.999 - light) * 10.0), 0).w * 255.0 + 0.5))
    if u_style == 1:
        # Hatching: one stroke out of three, of two, all of them, then crossed.
        if light > 0.74:
            return (pen, paper, u_space)
        if light > 0.52:
            if mod(tt_FragCoord.x + row * 2.0, 3.0) < 0.5:
                return (pen, paper, stroke)
            return (pen, paper, u_space)
        if light > 0.30:
            if turn < 0.5:
                return (pen, paper, stroke)
            return (pen, paper, u_space)
        if light > 0.12:
            return (pen, paper, stroke)
        return (pen, paper, u_cross)
    if u_style == 2:
        # Blueprint: the lines of the mesh, and nothing else.
        g: vec2 = vec2(fract(tt_TexCoord0.x * u_grid.x), fract(tt_TexCoord0.y * u_grid.y))
        fade: float = 0.35 + 0.65 * abs(n.z)
        line: vec4 = vec4(
            mix(u_paper, u_pen, fade).x, mix(u_paper, u_pen, fade).y, mix(u_paper, u_pen, fade).z, 1.0
        )
        if g.x < 0.3 or g.y < 0.3:
            return (line, paper, u_dot)
        return (pen, paper, u_space)
    # Tones only: the light is dense, as on a black screen.
    return (pen, paper, int(tt_texel(u_ramp, int(light * 10.0), 0).w * 255.0 + 0.5))
"""

# The sheet of paper behind, with the shadow of the shape on the table.
SHEET_SRC = """
def sheet(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    paper: vec4 = vec4(u_paper.x, u_paper.y, u_paper.z, 1.0)
    pen: vec4 = vec4(u_pen.x, u_pen.y, u_pen.z, 1.0)
    d: vec2 = vec2((tt_FragCoord.x - u_shadow.x) / u_shadow.z, (tt_FragCoord.y - u_shadow.y) / u_shadow.w)
    # Lines of uneven length, as a hand makes them.
    side: float = 1.0
    if d.x < 0.0:
        side = 2.0
    uneven: float = 0.24 * fract(sin(tt_FragCoord.y * 12.9898 + side * 4.1) * 437.585)
    far: float = dot(d, d) + uneven
    if far < 0.42:
        return (pen, paper, u_double)
    if far < 1.0:
        return (pen, paper, u_single)
    return (pen, paper, u_space)
"""

RAMP = " .:-=+*#%@"
# Stroke for each direction of the normal, by steps of 1/8 of a turn: it goes across.
STROKES = "|\\-/"


def strokes_texture(size: int = 32) -> list[str]:
    """Lines of the table: the stroke for a normal that points to ``(column, row)``."""
    middle = (size - 1) / 2
    lines = []
    for j in range(size):
        line = ""
        for i in range(size):
            turn = atan2(j - middle, i - middle) % pi  # from 0, to the right
            line += STROKES[round(turn / (pi / 4)) % 4]
        lines.append(line)
    return lines


# --- Styles --------------------------------------------------------------------------

# Name, paper, pen of the tones, pen of the outline. The paper leaves room for the depth.
STYLES = [
    ("ink", (0.93, 0.89, 0.76), (0.30, 0.24, 0.22), (0.08, 0.05, 0.07)),
    ("hatching", (0.93, 0.90, 0.82), (0.46, 0.22, 0.13), (0.26, 0.09, 0.05)),
    ("blueprint", (0.05, 0.17, 0.38), (0.55, 0.74, 0.96), (0.95, 0.98, 1.00)),
    ("tones only", (0.03, 0.03, 0.04), (0.92, 0.90, 0.84), (0.92, 0.90, 0.84)),
]
TONES_ONLY = 3
LIGHT = glm.normalize(glm.vec3(-0.55, 0.65, -0.6))  # up, left, on the side of the eye

# --- Shapes --------------------------------------------------------------------------

Surface = Callable[[float, float], glm.vec3]


def torus(u: float, v: float) -> glm.vec3:
    ring = 1.62 + 0.66 * cos(v * tau)
    return glm.vec3(ring * cos(u * tau), 0.66 * sin(v * tau), ring * sin(u * tau))


def knot_line(t: float) -> glm.vec3:
    x, y = sin(t) + 2.0 * sin(2.0 * t), cos(t) - 2.0 * cos(2.0 * t)
    return glm.vec3(x, y, -1.25 * sin(3.0 * t)) * 0.62


def knot(u: float, v: float) -> glm.vec3:
    """A tube along a line that is tied in a knot."""
    t = u * tau
    ahead = glm.normalize(knot_line(t + 0.01) - knot_line(t - 0.01))
    side = glm.normalize(glm.cross(ahead, glm.vec3(0, 0, 1)))
    over = glm.cross(side, ahead)
    return knot_line(t) + (side * cos(v * tau) + over * sin(v * tau)) * 0.40


# Height and radius of the pawn, from the foot to the top.
PAWN = [
    *[(-2.05, 0.0), (-2.05, 0.9), (-2.05, 1.18), (-1.75, 1.22), (-1.55, 1.0)],
    *[(-1.35, 0.98), (-1.15, 0.78), (-0.6, 0.52), (0.1, 0.40), (0.45, 0.44)],
    *[(0.55, 0.78), (0.70, 0.80), (0.80, 0.46), (0.98, 0.56), (1.25, 0.72)],
    *[(1.55, 0.68), (1.82, 0.42), (1.92, 0.0)],
]


def pawn(u: float, v: float) -> glm.vec3:
    """A profile that turns around the vertical axis."""
    at = min(max(v, 0.0), 0.99999) * (len(PAWN) - 1)
    k = int(at)
    a, b, c, d = (
        glm.vec2(PAWN[min(max(i, 0), len(PAWN) - 1)]) for i in range(k - 1, k + 3)
    )
    s = at - k  # a smooth curve through the points
    p = b + (c - a) * (0.5 * s)
    p += (a * 2 - b * 5 + c * 4 - d) * (0.5 * s * s)
    p += (b * 3 - a - c * 3 + d) * (0.5 * s * s * s)
    ring = max(0.0, p.y)
    return glm.vec3(ring * cos(u * tau), p.x, ring * sin(u * tau))


def shell(u: float, v: float) -> glm.vec3:
    """A tube that grows as it winds, closed at its mouth."""
    turn = u * 2.6 * tau
    size = 1.12 * exp(0.165 * (turn - 2.6 * tau))
    mouth = max(0.0, (u - 0.96) / 0.04)
    tube = 0.80 * size * sqrt(max(0.0, 1.0 - mouth * mouth))
    ring = 1.42 * size + tube * cos(v * tau)
    out = 1.0 * size - 0.62 + tube * 1.1 * sin(v * tau)
    # The small end comes to the camera, and the mouth is at the bottom.
    return glm.vec3(ring * cos(turn + 2.2) - 0.30, ring * sin(turn + 2.2) + 0.12, out)


# Name, surface, cuts around and along, lines of the blueprint, first turn and tilt.
SHAPES = [
    ("Torus", torus, (48, 20), (20, 10), (0.5, -0.62)),
    ("Trefoil knot", knot, (128, 12), (44, 6), (0.4, -0.25)),
    ("Pawn", pawn, (32, 51), (12, 13), (0.0, -0.22)),
    ("Shell", shell, (110, 14), (32, 6), (-0.5, -0.2)),
]
NORMALS_U, NORMALS_V = 256, 64


def surface_mesh(surface: Surface, cuts: tuple[int, int]) -> tuple[TT3DPolygon, float]:
    """The mesh, and 1.0 or -1.0 for the side of the surface that is outside."""
    mesh = TT3DPolygon()
    m, n = cuts
    points = [surface(i / m, j / n) for i in range(m + 1) for j in range(n + 1)]
    mesh.vertex_list = [Point3D(*point) for point in points]
    volume = 0.0
    for i in range(m):
        for j in range(n):
            corners = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
            index = [a * (n + 1) + b for a, b in corners]
            uv = [Point2D(a / m, b / n) for a, b in corners]
            for a, b, c in ((0, 1, 2), (0, 2, 3)):
                p, q, r = points[index[a]], points[index[b]], points[index[c]]
                if glm.length(glm.cross(q - p, r - p)) < 1e-7:
                    continue  # nothing left of it at the poles
                volume += glm.dot(p, glm.cross(q, r))
                mesh.triangles.append((index[a], index[b], index[c]))
                mesh.uvmap.append((uv[a], uv[b], uv[c]))
    if volume > 0.0:  # the engine shows the triangles that turn the other way
        mesh.triangles = [(a, c, b) for a, b, c in mesh.triangles]
        mesh.uvmap = [(a, c, b) for a, b, c in mesh.uvmap]
    return mesh, 1.0 if volume > 0.0 else -1.0


def normals_texture(surface: Surface, outside: float) -> bytes:
    """Normals of the surface as colors. A bilinear texel ``k`` sits at ``k / size``."""
    texels = bytearray()
    e = 0.002
    for j in range(NORMALS_V):
        v = min(max(j / NORMALS_V, 2 * e), 1 - 2 * e)
        for i in range(NORMALS_U):
            u = min(i / NORMALS_U, 1 - 2 * e)
            along_u = surface(u + e, v) - surface(max(0.0, u - e), v)
            along_v = surface(u, v + e) - surface(u, v - e)
            normal = glm.cross(along_u, along_v) * outside
            normal = normal / max(glm.length(normal), 1e-12)
            texels += bytes(int((c * 0.5 + 0.5) * 255 + 0.5) for c in normal) + b"\xff"
    return bytes(texels)


# --- View ----------------------------------------------------------------------------

FOV = 0.72  # vertical angle that shows a whole shape
NEAR, START, AWAY = 4.4, 7.0, 13.0  # distances of the camera
RADIUS = 2.4  # every shape fits in it
FLOOR = 2.35  # below the middle of the shape
SPIN = 0.55  # radians per second
TURN = 0.035  # radians per cell of the mouse
CLEAR = glm.translate(glm.vec3(0.0, 0.0, -100.0))  # behind the camera


class Engraving(TT3DViewStandAlone):
    def __init__(self) -> None:
        super().__init__(
            vertex_buffer_size=8192, uv_buffer_size=16384, primitive_buffer_size=16384
        )

    def initialize(self) -> None:
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        textures = self.rc.texture_buffer
        glyphs = {
            "u_space": find_glyph_indices_py(" "),
            "u_cross": find_glyph_indices_py("╳"),
            "u_dot": find_glyph_indices_py("."),
        }
        tables = {
            "u_strokes": textures.add_text_texture(strokes_texture()),
            "u_ramp": textures.add_text_texture([RAMP]),
        }
        # The four neighbors, then those one cell further.
        near = [(-1, 0), (1, 0), (0, -1), (0, 1)]
        sides = [glm.vec2(*side) for side in near + [(2 * x, 2 * y) for x, y in near]]
        self.shapes: list[tuple[TT3DPolygon, int]] = []
        for _, surface, cuts, grid, _ in SHAPES:
            mesh, outside = surface_mesh(surface, cuts)
            normals = textures.add_texture(
                *(NORMALS_U, NORMALS_V, normals_texture(surface, outside)),
                *(False, False, "bilinear"),
            )
            material = self.add_shader(
                *(INK_SRC, "ink"),
                {
                    "u_right": glm.vec3,
                    "u_up": glm.vec3,
                    "u_ahead": glm.vec3,
                    "u_paper": glm.vec3,
                    "u_pen": glm.vec3,
                    "u_line": glm.vec3,
                    "u_far": float,
                    "u_depth": float,
                    "u_style": int,
                    "u_reach": int,
                    "u_side": (glm.vec2, 8),
                },
                u_normals=normals,
                u_light=LIGHT,
                u_grid=glm.vec2(*grid),
                **tables,
                **glyphs,
            )
            self.rc.material_buffer.set_shader_uniform(material, "u_side", sides)
            mesh.material_id = material
            mesh.local_transform = CLEAR
            self.rc.append_root(mesh)
            self.shapes.append((mesh, material))

        self.sheet = self.add_shader(
            *(SHEET_SRC, "sheet"),
            {"u_paper": glm.vec3, "u_pen": glm.vec3, "u_shadow": glm.vec4},
            u_space=glyphs["u_space"],
            u_single=find_glyph_indices_py("-"),
            u_double=find_glyph_indices_py("="),
        )
        paper = Prefab3D.unitary_square()
        paper.material_id = self.sheet
        size = glm.scale(glm.vec3(200.0, 120.0, 1.0))
        paper.local_transform = glm.translate(glm.vec3(-100.0, -60.0, 25.0)) * size
        self.rc.append_root(paper)

        self.style = self.shape = 0
        self.width = 1  # of the outline, in cells
        self.yaw, self.tilt = SHAPES[0][4]
        self.turning = True
        self.distance = self.distance_wanted = START
        self.dragged: tuple[int, int] | None = None

    def add_shader(self, src: str, entry: str, types: dict, **uniforms) -> int:
        types = types | {name: type(value) for name, value in uniforms.items()}
        bytecode, regs = all_passes_compilation(src, entry, types)
        for name, value in uniforms.items():
            regs.set_variable(name, value)
        shader = materials.ShaderPy(
            bytecode, register_seed=regs.get_register_list(), ssa_json=regs.ssa_json()
        )
        return self.rc.material_buffer.add_shader(shader)

    def set_uniforms(self, material: int, **uniforms) -> None:
        for name, value in uniforms.items():
            self.rc.material_buffer.set_shader_uniform(material, name, value)

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseDown):
            self.dragged = (event.x, event.y)
        elif isinstance(event, (events.MouseUp, events.Leave)):
            self.dragged = None
        elif isinstance(event, events.MouseMove) and self.dragged:
            x, y = self.dragged
            self.yaw -= (event.x - x) * TURN
            self.tilt = max(-1.5, min(1.5, self.tilt - (event.y - y) * TURN * 2.0))
            self.dragged = (event.x, event.y)
        elif isinstance(event, events.MouseScrollUp):
            self.distance_wanted = max(NEAR, self.distance_wanted * 0.9)
        elif isinstance(event, events.MouseScrollDown):
            self.distance_wanted = min(AWAY, self.distance_wanted / 0.9)
        elif isinstance(event, events.Key):
            if event.key == "s":
                self.style = (self.style + 1) % len(STYLES)
            elif event.key == "o":
                self.shape = (self.shape + 1) % len(SHAPES)
                self.yaw, self.tilt = SHAPES[self.shape][4]
            elif event.character == "[":
                self.width = max(0, self.width - 1)
            elif event.character == "]":
                self.width = min(2, self.width + 1)
            elif event.key == "space":
                self.turning = not self.turning

    def update_step(self, delta_time: float) -> None:
        if self.turning and not self.dragged:
            self.yaw += SPIN * delta_time
        slide = 1.0 - exp(-7.0 * delta_time)
        self.distance += (self.distance_wanted - self.distance) * slide

        self.camera.move_at(glm.vec3(0.0, 0.0, -self.distance))
        self.camera.point_at(glm.vec3(0.0, 0.0, 0.0))
        w, h = max(self.rc.width, 3), max(self.rc.height, 3)
        aspect = w / (h * self.camera.character_factor)
        # A whole shape in view, for any form of the terminal.
        self.slope = tan(FOV / 2) * max(1.0, 1.1 / aspect)
        # The camera divides its angle by the aspect ratio.
        self.camera.set_projectioninfo(
            fov_radians=2.0 * atan(self.slope) * aspect, dist_min=0.2, dist_max=60.0
        )
        upright = glm.rotate(self.tilt, glm.vec3(1, 0, 0))
        self.pose = upright * glm.rotate(self.yaw, glm.vec3(0, 1, 0))
        for i, (mesh, _) in enumerate(self.shapes):
            mesh.set_local_transform(self.pose if i == self.shape else CLEAR)

    def before_render_step(self) -> None:
        # All 8 bits of each channel, as the depth is in the lowest ones.
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(8, 8, 8)
        self.rc.drawing_buffer.set_bit_size_back(8, 8, 8)
        _, paper, pen, line = STYLES[self.style]
        # The canvas has 256 steps per channel: the blue of the paper is on one of them.
        paper = glm.vec3(*paper[:2], round(paper[2] * 256.0) / 256.0)
        axes = glm.transpose(glm.mat3(self.camera.view_matrix_3D() * self.pose))
        self.set_uniforms(
            self.shapes[self.shape][1],
            u_right=axes[0],
            u_up=axes[1],
            u_ahead=axes[2],
            u_paper=paper,
            u_pen=glm.vec3(*pen),
            u_line=glm.vec3(*line),
            u_far=self.distance + RADIUS,
            u_depth=(DEPTHS - DEPTH_MIN) / (2.0 * RADIUS),
            u_style=self.style,
            u_reach=0 if self.style == TONES_ONLY else 4 * self.width,
        )
        # The shadow lies on a table that is seen from a little above.
        half = self.rc.height / 2.0
        rows = half / (self.slope * self.distance)  # for a length of 1
        self.set_uniforms(
            self.sheet,
            u_paper=paper,
            u_pen=glm.mix(paper, glm.vec3(*pen), 0.75),
            u_shadow=glm.vec4(
                self.rc.width / 2.0 + rows * 0.8,
                half + rows * FLOOR,
                rows * 2.5 * self.camera.character_factor,
                rows * 0.42,
            ),
        )

    def post_render_step(self) -> None:
        """The frame of the plate and its title."""
        text = self.rc.drawing_buffer.draw_text
        width, height = self.rc.width, self.rc.height
        name, paper, pen, line = STYLES[self.style]
        ink = tuple(round(255 * c) for c in line)
        soft = tuple(round(255 * (0.45 * a + 0.55 * b)) for a, b in zip(paper, pen))
        bar = "─" * (width - 4)
        text(0, 1, f"┌{bar}┐", soft)
        for row in range(1, height - 1):
            text(row, 1, "│", soft)
            text(row, width - 2, "│", soft)
        text(height - 1, 1, f"└{bar}┘", soft)
        title = f" Fig. {self.shape + 1}.  {SHAPES[self.shape][0]} "
        text(height - 2, (width - len(title)) // 2, title, ink)
        count = len(self.shapes[self.shape][0].triangles)
        text(height - 1, 4, f" {name}, {count} triangles ", soft)


class EngravingApp(App):
    TITLE = "tt3de engraving"
    SUB_TITLE = (
        "drag: turn · scroll: distance · s: style · o: shape · [ ]: line · space"
    )

    def compose(self) -> ComposeResult:
        yield Header()
        yield Engraving()


if __name__ == "__main__":
    app = EngravingApp()
    app._disable_tooltips = True
    app.run()
