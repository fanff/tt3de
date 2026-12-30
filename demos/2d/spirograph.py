# -*- coding: utf-8 -*-
"""Spirograph: a pen on a small wheel rolling inside a big one draws rosettes.

- **left / right**: number of lobes (the ratio of the two wheels);
- **up / down**: move the pen towards the rim or the hub of the wheel;
- **space**: clear the sheet; **scroll**: zoom;
- left alone, it draws one figure after the other, each over the last two.

A figure is one ``TT2DLines`` poly-line with a vertex in every cell it crosses. Its
UVs carry data for the shader: ``u`` is the progress along the curve, ``v`` tells
which halves of the cell to light. With ``u`` the shader hides what the pen has not
reached and fades the ink behind it, so no vertex moves while a figure is drawn;
with ``v`` lines one cell thick get twice the vertical detail.

Run:
    uv run python demos/2d/spirograph.py
"""

from dataclasses import dataclass
from math import cos, floor, gcd, hypot, pi, sin

from pyglm import glm
from textual import events
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.points import Point2D, Point3D
from tt3de.textual_standalone import TT3DViewStandAlone
from tt3de.tt3de import (  # type: ignore[reportMissingImports]
    GeometryBufferPy,
    PrimitiveBufferPy,
    TransformPackPy,
    VertexBufferPy,
    find_glyph_indices_py,
    materials,
)
from tt3de.tt_2dnodes import TT2DLines, TT2DPoints, TT2DUnitSquare
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

DEMO_TAGS = ("scene", "interactive", "ttsl", "half-block", "transparency")

RING = 0.94  # radius of the big wheel; 1.0 touches the edge of the view
LOBES_MIN, LOBES_MAX = 3, 12
PEN_MIN, PEN_MAX = 2, 10  # pen offset, in tenths of the small wheel radius
# (lobes, pen) of the figures drawn while nobody touches the keys.
SHOW = [(7, 8), (5, 10), (12, 7), (8, 9), (3, 6), (11, 10), (9, 5), (4, 10)]
# Fresh, middle and old ink. There are more palettes than figures on the
# sheet, so that two of them never share a material.
PALETTES = [
    ((1.0, 0.85, 0.35), (1.0, 0.35, 0.45), (0.60, 0.25, 0.95)),
    ((0.55, 1.0, 0.85), (0.15, 0.75, 1.0), (0.30, 0.35, 1.0)),
    ((1.0, 0.70, 0.85), (0.95, 0.30, 0.85), (0.35, 0.40, 1.0)),
    ((0.90, 1.0, 0.45), (0.25, 0.90, 0.50), (0.05, 0.60, 0.75)),
]
KEPT = 2  # finished figures left on the sheet under the new one
HOLD, HOLD_USER = 2.5, 8.0  # seconds before the next figure; longer after a key
SETTLED = 1.2  # figure clock once the bright head has faded out; see INK_SRC
ZOOM_MIN, ZOOM_MAX = 0.4, 4.0
# Depths: a smaller one is in front.
Z_SHEET, Z_RING, Z_OLD, Z_WHEEL, Z_INK, Z_PEN = 0.9, 0.8, 0.6, 0.4, 0.2, 0.1
# Values of ``v``: the halves of the cell the line crosses, or a dot.
TOP, BOTTOM, BOTH, DOT = 1, 2, 3, 4

PAPER = (14, 16, 32)
PAPER_VEC = "vec3({:.4f}, {:.4f}, {:.4f})".format(*(c / 255 for c in PAPER))

SHEET_SRC = f"""
def paper(tt_FragPos: vec2) -> tuple[vec4, vec4, int]:
    # Graph paper: one faint mark every 8 columns and 4 rows.
    # 0.25 keeps the center of a cell away from the integers, where floor() flickers.
    cell: vec2 = floor(vec2(tt_FragPos.x * tt_Resolution.x, tt_FragPos.y * tt_Resolution.y) * 0.5 + vec2(0.25, 0.25))
    rgb: vec3 = {PAPER_VEC}
    back: vec4 = vec4(rgb.x, rgb.y, rgb.z, 1.0)
    if mod(cell.x, 8.0) < 0.5 and mod(cell.y, 4.0) < 0.5:
        return (vec4(0.13, 0.16, 0.28, 1.0), back, 0)
    return (back, back, 0)
"""

# tt_Time is not the scene time here but the clock of one figure: 0 to 1 while the
# pen draws, SETTLED when done, then one more for each figure drawn over it.
INK_SRC = f"""
def ink(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    u: float = tt_TexCoord0.x
    if u > tt_Time:
        return (vec4(0.0, 0.0, 0.0, 0.0), vec4(0.0, 0.0, 0.0, 0.0), 0)
    age: float = clamp(tt_Time, 0.0, {SETTLED}) - u
    rgb: vec3 = u_fresh + (u_middle - u_fresh) * clamp(age * 2.0, 0.0, 1.0)
    rgb = rgb + (u_old - rgb) * clamp(age * 2.0 - 1.0, 0.0, 1.0)
    rgb = rgb + (vec3(1.0, 1.0, 1.0) - rgb) * clamp(1.0 - age * 12.0, 0.0, 1.0)
    over: float = tt_Time - {SETTLED}
    shade: float = 1.0 - 0.65 * clamp(over, 0.0, 1.0) - 0.17 * clamp(over - 1.0, 0.0, 1.0)
    rgb = {PAPER_VEC} * (1.0 - shade) + rgb * shade
    front: vec4 = vec4(rgb.x, rgb.y, rgb.z, 1.0)
    # In the transparent pass, alpha 0 lets older ink show in the other half.
    paper: vec3 = {PAPER_VEC}
    empty: vec4 = vec4(paper.x, paper.y, paper.z, 0.0)
    halves: float = tt_TexCoord0.y
    if halves < 1.5:
        return (front, empty, u_top)
    if halves < 2.5:
        return (front, empty, u_bottom)
    if halves < 3.5:
        return (front, front, u_top)
    return (front, empty, u_dot)
"""


def glyph(char: str) -> int:
    return find_glyph_indices_py(char)


@dataclass
class Figure:
    """A hypotrochoid: a wheel of radius ``turns / lobes`` rolling inside 1."""

    lobes: int
    pen: int
    number: int  # chooses the palette
    start: float
    drawn: float = 1.0  # part of the curve on the sheet when the pen left it

    @property
    def turns(self) -> int:
        """Trips around the ring before the curve closes: coprime with the lobes."""
        coprime = [n for n in range(1, self.lobes) if gcd(n, self.lobes) == 1]
        return min(coprime, key=lambda n: abs(n - 0.4 * self.lobes))

    @property
    def wheel(self) -> float:
        return RING * self.turns / self.lobes

    @property
    def duration(self) -> float:
        return 3.0 + 1.6 * self.turns

    def pose(self, u: float) -> tuple[float, float, float]:
        """Center of the wheel and angle of the pen arm, at progress ``u``."""
        around = 2 * pi * self.turns * u
        spin = -around * (self.lobes - self.turns) / self.turns
        reach = RING - self.wheel
        return reach * sin(around), reach * cos(around), pi / 2 - spin

    def point(self, u: float) -> tuple[float, float]:
        x, y, angle = self.pose(u)
        arm = self.wheel * self.pen / 10
        return x + arm * cos(angle), y + arm * sin(angle)

    def length(self) -> float:
        """Length of the curve, close enough to choose a number of segments."""
        spin = (self.lobes - self.turns) / self.turns * self.wheel * self.pen / 10
        return 2 * pi * self.turns * hypot(RING - self.wheel, spin)


class Spirograph(TT3DViewStandAlone):
    def initialize(self) -> None:
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static(PAPER, PAPER, glyph(" "))
        self.sheet_mat = self.add_shader(SHEET_SRC, "paper")
        self.inks = [self.add_ink(*colors) for colors in PALETTES]
        self.ring_mat = self.add_ink(*[(0.17, 0.21, 0.36)] * 3)
        self.wheel_mat = self.add_ink(*[(0.42, 0.48, 0.66)] * 3)
        for mat in (self.ring_mat, self.wheel_mat):
            self.rc.material_buffer.set_shader_time(mat, SETTLED)
        # Over the ink: write the front color and the glyph, keep the background.
        self.pen_mat = self.rc.material_buffer.add_static_color(
            materials.StaticColorPy(
                *(True, False, True, (255, 255, 255, 255), (0, 0, 0, 0), glyph("•")),
                *("alpha_blend", "replace_from_shader"),
            )
        )
        self.show_step = 0
        self.hold = HOLD
        self.kept: list[Figure] = []  # newest first
        self.covered_at = 0.0  # when the last figure was started over the others
        self.figure = Figure(*SHOW[0], number=0, start=0.0)
        self.rebuild()

    # --- Materials ----------------------------------------------------------

    def add_ink(self, fresh, middle, old) -> int:
        return self.add_shader(
            *(INK_SRC, "ink"),
            u_fresh=glm.vec3(fresh),
            u_middle=glm.vec3(middle),
            u_old=glm.vec3(old),
            u_top=glyph("▀"),
            u_bottom=glyph("▄"),
            u_dot=glyph("•"),
        )

    def add_shader(self, src: str, entry: str, **uniforms) -> int:
        engine = {GLOBAL_VAR_TT_TIME: float, "tt_Resolution": glm.vec2}
        types = {name: kind for name, kind in engine.items() if name in src}
        types.update({name: type(value) for name, value in uniforms.items()})
        bytecode, regs = all_passes_compilation(src, entry, types)
        for name, value in uniforms.items():
            regs.set_variable(name, value)

        def register(name: str) -> int | None:
            return regs.var_name_to_registers[name][1] if name in types else None

        shader = materials.ShaderPy(
            bytecode,
            default_glyph=glyph("▀"),
            time_f32_reg=register(GLOBAL_VAR_TT_TIME),
            resolution_v2_reg=register("tt_Resolution"),
            register_seed=regs.get_register_list(),
            ssa_json=regs.ssa_json(),
            blend_mode="alpha_blend",
            glyph_policy="replace_from_shader",
        )
        return self.rc.material_buffer.add_shader(shader)

    # --- Geometry -----------------------------------------------------------

    def rebuild(self) -> None:
        """Put the whole sheet in fresh buffers.

        Every line follows the cells, so a resize, a zoom step or a new figure changes
        all of them: the scene is built again. Its size goes with the size of the view
        and the zoom (from a few hundred to thousands of vertices), so the buffers are
        made for it each time. To change a few nodes of a scene, remove them instead
        (``node.remove()``): their place in the buffers is used again.
        """
        self.stale = False
        rc = self.rc
        rc.material_buffer.set_shader_resolution(self.sheet_mat, rc.width, rc.height)
        # Columns and rows per unit of the scene.
        view = self.camera.view_matrix_2D
        self.grid = glm.vec2(view[0].x * rc.width / 2, view[1].y * rc.height / 2)

        sheet = TT2DUnitSquare(material_id=self.sheet_mat, centered=True)
        # Large enough to cover the view at the smallest zoom, on any screen shape.
        sheet.local_transform = glm.translate(glm.vec3(0, 0, Z_SHEET)) * glm.scale(
            glm.vec3(100, 100, 1)
        )
        ink = self.curve(self.figure, Z_INK)
        # Only the transparent pass honors the alpha 0 of what is not drawn yet.
        ink.transparent = True
        self.wheel = self.circle(self.figure.wheel, Z_WHEEL, self.wheel_mat)

        reach = self.figure.wheel * self.figure.pen / 10
        # Dots, as the arm turns: they look the same at any angle. One segment per
        # cell, since rounding can shift the last cell of a longer one by a row.
        dots = int(reach * max(self.grid)) + 1
        self.arm = TT2DLines(
            point_list=[Point3D(reach * i / dots, 0, Z_WHEEL) for i in range(dots + 1)],
            segment_uv=[(Point2D(0, DOT), Point2D(0, DOT))] * dots,
            material_id=self.wheel_mat,
        )
        pen = TT2DPoints(
            point_list=[Point3D(reach, 0, Z_PEN)], material_id=self.pen_mat
        )
        pen.transparent = True
        self.arm.add_child(pen)

        lines = [self.circle(RING, Z_RING, self.ring_mat, clamp=True)]
        lines += [self.curve(old, Z_OLD + 0.08 * i) for i, old in enumerate(self.kept)]
        lines += [ink, self.wheel, self.arm]
        # The buffers do not grow, so give them the size of this sheet. The margin
        # is for the square and the pen.
        size = sum(len(line.point_list) for line in lines) + 16
        rc.vertex_buffer = VertexBufferPy(16, size, size)
        rc.primitive_buffer = PrimitiveBufferPy(size)
        rc.geometry_buffer = GeometryBufferPy(16)
        rc.geometry_buffer.add_point_3d(0, 0, node_id=0, material_id=0)  # never drawn
        rc.transform_buffer = TransformPackPy(16)
        rc.roots_nodes.clear()
        for node in (sheet, *lines):
            rc.append_root(node)

    def circle(self, radius: float, z: float, material: int, clamp=False) -> TT2DLines:
        def point(u: float) -> tuple[float, float]:
            return radius * cos(2 * pi * u), radius * sin(2 * pi * u)

        return self.stroke(point, 2 * pi * radius, 1.0, z, material, clamp)

    def curve(self, figure: Figure, z: float) -> TT2DLines:
        ink = self.inks[figure.number % len(self.inks)]
        return self.stroke(figure.point, figure.length(), figure.drawn, z, ink, True)

    def stroke(self, point, length, end, z, material, clamp) -> TT2DLines:
        """Poly-line along ``point(u)`` for ``u`` from 0 to ``end``.

        The engine draws whole cells. To get half cells, the curve is walked here
        on a grid of half cells, then grouped into one vertex per cell. ``clamp``
        folds what is outside of the view onto its border, which keeps the number
        of vertices low when zoomed in.
        """
        left, up = self.rc.width / 2, self.rc.height / 2
        grid = self.grid
        path: list[tuple[int, int, float]] = []  # column, half row, progress
        count = max(48, int(length * end * grid.x / 2))  # a sample every 2 cells
        for i in range(count + 1):
            u = end * i / count
            x, y = point(u)
            col, half = floor(left + x * grid.x), floor(2 * (up - y * grid.y))
            if clamp:
                col = min(self.rc.width + 2, max(-2, col))
                half = min(2 * self.rc.height + 4, max(-4, half))
            if not path:
                path.append((col, half, u))
                continue
            col0, half0, u0 = path[-1]
            steps = max(abs(col - col0), abs(half - half0))
            for k in range(1, steps + 1):
                t = k / steps
                spot = (
                    round(col0 + (col - col0) * t),
                    round(half0 + (half - half0) * t),
                    u0 + (u - u0) * t,
                )
                # Cut the corner of an L, or the line looks twice as thick there.
                if len(path) > 1:
                    before = path[-2]
                    if abs(before[0] - spot[0]) == 1 == abs(before[1] - spot[1]):
                        path.pop()
                path.append(spot)

        cells: list[list] = []  # column, row, halves, progress
        for col, half, u in path:
            side = BOTTOM if half % 2 else TOP
            if cells and cells[-1][:2] == [col, half // 2]:
                cells[-1][2] |= side
            else:
                cells.append([col, half // 2, side, u])
        if len(cells) == 1:  # a line needs two points
            cells *= 2
        uvs = [Point2D(u, halves) for _, _, halves, u in cells]
        return TT2DLines(
            # The start of the curve is in front: there is one transparent layer, so
            # the hidden part must never cover ink where the curve crosses itself.
            point_list=[
                Point3D((col - left) / grid.x, (up - row) / grid.y, z + 0.05 * u)
                for col, row, _, u in cells
            ],
            segment_uv=list(zip(uvs, uvs[1:])),
            material_id=material,
        )

    # --- Figures ------------------------------------------------------------

    def next_figure(self, lobes: int, pen: int, now: float) -> None:
        """Start a figure over the current one."""
        last = self.figure
        last.drawn = min(1.0, (now - last.start) / last.duration)
        number = last.number
        # A figure just begun leaves no scrap: keys are often pressed in a row.
        if last.drawn > 0.5:
            self.kept = [last, *self.kept][:KEPT]
            self.covered_at = now
            number += 1
        self.figure = Figure(lobes, pen, number, now)
        self.stale = True

    def clear_sheet(self) -> None:
        self.kept = []
        self.figure.start = self.time_since_start()
        self.stale = True

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.Resize):
            self.stale = True  # the lines are cut along the cells
        elif isinstance(event, events.MouseScrollUp):
            self.zoom_by(1.15)
        elif isinstance(event, events.MouseScrollDown):
            self.zoom_by(1 / 1.15)
        elif isinstance(event, events.Key):
            if event.key == "space":
                self.clear_sheet()
                self.hold = HOLD_USER
            elif event.key in ("left", "right", "up", "down"):
                lobes = (
                    self.figure.lobes + (event.key == "right") - (event.key == "left")
                )
                pen = self.figure.pen + (event.key == "up") - (event.key == "down")
                lobes = min(LOBES_MAX, max(LOBES_MIN, lobes))
                pen = min(PEN_MAX, max(PEN_MIN, pen))
                self.hold = HOLD_USER
                if (lobes, pen) != (self.figure.lobes, self.figure.pen):
                    self.next_figure(lobes, pen, self.time_since_start())
                    self.show_status()

    def zoom_by(self, factor: float) -> None:
        zoom = min(ZOOM_MAX, max(ZOOM_MIN, self.camera.zoom_2D * factor))
        self.camera.set_zoom_2D(zoom)
        self.stale = True

    def on_mount(self) -> None:
        super().on_mount()
        self.show_status()

    def show_status(self) -> None:
        shape = self.figure
        self.app.sub_title = (
            f"←→ {shape.turns}:{shape.lobes} · ↑↓ pen {shape.pen * 10}%"
            " · space clear · scroll zoom"
        )

    # --- Frame --------------------------------------------------------------

    def update_step(self, delta_time: float) -> None:
        now = self.time_since_start()
        # Chained from the end of the last figure, not from now, so that a given
        # time always shows the same picture.
        while now >= (end := self.figure.start + self.figure.duration + self.hold):
            self.hold = HOLD
            self.show_step += 1
            self.next_figure(*SHOW[self.show_step % len(SHOW)], end)
            self.show_status()
        if self.stale:  # once a frame, however many keys and scroll steps came
            self.rebuild()

        set_clock = self.rc.material_buffer.set_shader_time
        clock = max(0.0, now - self.figure.start) / self.figure.duration
        set_clock(self.inks[self.figure.number % len(self.inks)], min(clock, SETTLED))
        for depth, old in enumerate(self.kept):
            covered = depth + min(1.0, now - self.covered_at)
            set_clock(self.inks[old.number % len(self.inks)], SETTLED + covered)

        x, y, angle = self.figure.pose(min(clock, 1.0))
        grid = self.grid
        # By whole cells: the halves its line lights were chosen for that.
        cells = glm.vec3(round(x * grid.x) / grid.x, round(y * grid.y) / grid.y, 0)
        self.wheel.set_local_transform(glm.translate(cells))
        # Vertices go to the nearest cell corner, hence the half cell.
        hub = glm.vec3(x - 0.5 / grid.x, y + 0.5 / grid.y, 0)
        self.arm.set_local_transform(
            glm.translate(hub) * glm.rotate(angle, glm.vec3(0, 0, 1))
        )

    def before_render_step(self) -> None:
        # 5 bits per channel: smoother dark tones than the default 4.
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(5, 5, 5)
        self.rc.drawing_buffer.set_bit_size_back(5, 5, 5)

    def post_render_step(self) -> None:
        pass


class SpirographApp(App):
    TITLE = "Spirograph"

    def compose(self) -> ComposeResult:
        yield Header()
        yield Spirograph()


if __name__ == "__main__":
    app = SpirographApp()
    app._disable_tooltips = True
    app.run()
