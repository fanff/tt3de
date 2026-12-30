# -*- coding: utf-8 -*-
"""Contour island: the survey map of an island that you sculpt with the mouse.

- **left button**, held: raise the ground; **right button**, held: dig;
- **scroll**: number of contour lines;
- **t**: tide in, or out; **g**: line characters (rounded, square, ASCII);
- **r**: another island.

Nothing draws the lines. For each cell, the TTSL shader works out the height of the
ground at the four corners, and finds which of them are above the next contour level. The
four answers make a number from 0 to 15, and a table gives the line that passes between
the high corners and the low ones. Two neighbor cells share two corners, so their lines
always join. This is the *marching squares* method.

The ground is a sum of smooth hills, the same in the shader and in Python, where it
gives the height of the summits and guides the walker ``@``: it goes round the island on
a path of constant height, which is what a contour line is. No asset.

Run:
    uv run python demos/2d/contour_island.py
"""

from collections import deque
from math import cos, hypot, sin, tau
from random import Random

from pyglm import glm
from textual import events
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.glm_camera import ViewportScaleMode
from tt3de.textual_standalone import TT3DViewStandAlone
from tt3de.tt3de import (  # type: ignore[reportMissingImports]
    find_glyph_indices_py,
    materials,
)
from tt3de.tt_2dnodes import TT2DUnitSquare
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

DEMO_TAGS = ("scene", "interactive", "ttsl", "glyphs", "textures", "text")

# Glyph for each group of high corners: top left 1, top right 2, bottom left 4, right 8.
# Two rows per set: the lines, then the coast.
LINE_SETS = [
    (" ╯╰─╮│╳╭╭╳│╮─╰╯ ", " ┛┗━┓┃╋┏┏╋┃┓━┗┛ "),
    (" ┘└─┐│┼┌┌┼│┐─└┘ ", " ┛┗━┓┃╋┏┏╋┃┓━┗┛ "),
    (" /\\-\\|X//X|\\-\\/ ", " /\\=\\HX//XH\\=\\/ "),
]

HILLS = 12
SEA_BED = -0.34  # height of the ground where there is no hill
METERS = 640  # for a height of 1
VIEW = 36.0  # the island fits in this radius; a unit is a column, or half a row
LEVELS, LEVELS_MIN, LEVELS_MAX = 5, 2, 8  # contour lines for a height of 1

HIGH_TIDE = 0.17
TIDE_TIME, RISE_TIME = 5.0, 2.5  # seconds
SCULPT_SPEED = 0.55  # height per second
BRUSH = 13.0  # radius of a new hill
HEIGHT_MAX = 1.7

WALK_SPEED = 7.0  # units per second
TRACK = 46  # points of the track behind the walker
STEP = 1.0 / 24.0
MAX_STEPS = 2000

MAP_SRC = f"""
def island(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    # Height of the ground at the four corners of the cell.
    h: vec4 = vec4(0.0, 0.0, 0.0, 0.0)
    for s in range(4):
        p: vec2 = vec2(tt_FragCoord.x, tt_FragCoord.y * 2.0) + u_corner[s] - u_middle
        p = p / u_unit
        q: vec2 = vec2(
            p.x + 3.2 * sin(p.y * 0.13 + u_seed) + 1.5 * sin(p.y * 0.31 + u_seed * 2.0),
            p.y + 3.2 * sin(p.x * 0.11 + u_seed * 3.0) + 1.5 * sin(p.x * 0.29 + u_seed),
        )
        sum: float = 0.0
        for i in range({HILLS}):
            d: vec2 = q - vec2(u_hill[i].x, u_hill[i].y)
            t: float = max(0.0, 1.0 - dot(d, d) * u_hill[i].z)
            sum = sum + u_hill[i].w * t * t
        if s == 0:
            h = vec4(sum, h.y, h.z, h.w)
        if s == 1:
            h = vec4(h.x, sum, h.z, h.w)
        if s == 2:
            h = vec4(h.x, h.y, sum, h.w)
        if s == 3:
            h = vec4(h.x, h.y, h.z, sum)
    h = h + vec4({SEA_BED}, {SEA_BED}, {SEA_BED}, {SEA_BED})
    high: float = max(max(h.x, h.y), max(h.z, h.w))
    low: float = min(min(h.x, h.y), min(h.z, h.w))
    mean: float = (h.x + h.y + h.z + h.w) * 0.25
    # The light comes from the top left.
    slope: float = (h.y + h.w - h.x - h.z) + (h.z + h.w - h.x - h.y) * 0.5
    light: float = clamp(1.0 + slope * 6.0 * u_unit, 0.68, 1.6)

    # The line in this cell: the coast, or the next contour level above the low corner.
    coast: int = 0
    level: float = (floor(low * u_levels) + 1.0) / u_levels
    if low <= u_tide and high > u_tide:
        coast = 1
        level = u_tide
    mask: int = 0
    if h.x > level:
        mask = mask + 1
    if h.y > level:
        mask = mask + 2
    if h.z > level:
        mask = mask + 4
    if h.w > level:
        mask = mask + 8
    glyph: int = int(tt_texel(u_table, mask, u_set * 2 + coast).w * 255.0 + 0.5)

    if mean <= u_tide and coast == 0:
        # Water: pale near the coast, with small waves that come and go.
        deep: float = clamp((u_tide - mean) * 3.4, 0.0, 1.0)
        water: vec3 = mix(vec3(0.10, 0.36, 0.46), vec3(0.03, 0.10, 0.22), deep)
        ink: vec3 = water * 1.55
        if mask == 0 or mask == 15:
            cx: float = mod(tt_FragCoord.x, 89.0)
            r: float = fract(sin(floor(cx * 0.5) * 12.99 + tt_FragCoord.y * 78.23) * 437.58)
            if r > 0.86 and sin(tt_Time * 1.3 + r * 700.0) > 0.35:
                glyph = u_wave
                ink = water * 1.9
        return (vec4(ink.x, ink.y, ink.z, 1.0), vec4(water.x, water.y, water.z, 1.0), glyph)

    # Land: one color per contour level.
    step: float = (floor(max(mean, 0.0) * u_levels) + 0.5) / u_levels
    land: vec3 = mix(vec3(0.72, 0.64, 0.40), vec3(0.34, 0.56, 0.28), clamp(step * 5.0, 0.0, 1.0))
    land = mix(land, vec3(0.24, 0.42, 0.24), clamp(step * 3.0 - 0.8, 0.0, 1.0))
    land = mix(land, vec3(0.52, 0.40, 0.28), clamp(step * 3.0 - 1.7, 0.0, 1.0))
    land = mix(land, vec3(0.92, 0.94, 0.98), clamp(step * 3.0 - 3.0, 0.0, 1.0))
    ink: vec3 = land * 1.25 + vec3(0.10, 0.10, 0.08)
    fill: vec3 = land * 0.42 * light
    if coast == 1:
        ink = vec3(1.0, 0.93, 0.70)
        fill = mix(land * 0.42, vec3(0.10, 0.36, 0.46), 0.5)
    return (vec4(ink.x, ink.y, ink.z, 1.0), vec4(fill.x, fill.y, fill.z, 1.0), glyph)
"""


class Ground:
    """A sum of smooth hills: ``[x, y, radius, height]``."""

    def __init__(self, seed: int) -> None:
        rng = Random(seed)
        self.seed = rng.uniform(0.0, tau)
        self.rise = 1.0  # from 0 to 1, when the island comes out of the sea
        # Two wide ones for the land, then the summits and some bays on them.
        self.hills = [
            [rng.uniform(-14, -4), rng.uniform(-6, 6), rng.uniform(36, 42), 0.50],
            [rng.uniform(6, 18), rng.uniform(-6, 6), rng.uniform(28, 38), 0.42],
        ]
        for _ in range(5):
            x, y = rng.uniform(-28, 30), rng.uniform(-16, 16)
            size = rng.uniform(11, 20)
            self.hills.append([x, y, size, rng.uniform(0.35, 0.85)])
        for _ in range(2):
            turn = rng.uniform(0.0, tau)
            x, y = 30 * cos(turn), 20 * sin(turn)
            self.hills.append([x, y, rng.uniform(10, 16), -0.45])

    def warp(self, x: float, y: float) -> tuple[float, float]:
        """Bend the plane, so that the hills are not circles. Same as the shader."""
        s = self.seed
        return (
            x + 3.2 * sin(y * 0.13 + s) + 1.5 * sin(y * 0.31 + s * 2.0),
            y + 3.2 * sin(x * 0.11 + s * 3.0) + 1.5 * sin(x * 0.29 + s),
        )

    def height(self, x: float, y: float) -> float:
        x, y = self.warp(x, y)
        total = SEA_BED
        for hx, hy, size, high in self.hills:
            t = 1.0 - ((x - hx) ** 2 + (y - hy) ** 2) / (size * size)
            if t > 0.0:
                total += high * self.rise * t * t
        return total

    def slope(self, x: float, y: float) -> tuple[float, float]:
        e = 0.5
        across = self.height(x + e, y) - self.height(x - e, y)
        down = self.height(x, y + e) - self.height(x, y - e)
        return across / (2 * e), down / (2 * e)

    def sculpt(self, x: float, y: float, amount: float) -> None:
        """Change the hill under a point, or add one there."""
        if amount * (self.height(x, y) - (HEIGHT_MAX if amount > 0 else SEA_BED)) >= 0:
            return
        x, y = self.warp(x, y)
        # Only a hill of about the size of the brush, and close to it.
        near = [h for h in self.hills if hypot(h[0] - x, h[1] - y) < 5.0 and h[2] < 21]
        if near:
            hill = min(near, key=lambda h: hypot(h[0] - x, h[1] - y))
        else:
            if len(self.hills) == HILLS:  # the flattest one makes room
                self.hills.remove(min(self.hills, key=lambda h: abs(h[3]) * h[2]))
            hill = [x, y, BRUSH, 0.0]
            self.hills.append(hill)
        hill[3] += amount

    def summits(self) -> list[tuple[float, float, float]]:
        """The tops: ``(x, y, height)``, found by walking up from each hill."""
        found: list[tuple[float, float, float]] = []
        for hx, hy, _, high in self.hills:
            if high <= 0.0:
                continue
            x, y = hx, hy
            best = self.height(x, y)
            for stride in (4.0, 1.0):
                climbing = True
                while climbing:
                    climbing = False
                    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                        a, b = x + dx * stride, y + dy * stride
                        h = self.height(a, b)
                        if h > best + 1e-6:
                            x, y, best, climbing = a, b, h, True
            if all(hypot(x - a, y - b) > 5.0 for a, b, _ in found):
                found.append((x, y, best))
        return found


class ContourIsland(TT3DViewStandAlone):
    def initialize(self) -> None:
        # One world unit is one cell; the square is larger than any terminal.
        self.camera.set_character_factor(1.0)
        self.camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
        self.camera.set_zoom_2D(2.0)

        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        self.map_mat = self.add_map_shader()
        self.rc.append_root(
            TT2DUnitSquare(
                transform=glm.scale(glm.vec3(4000.0, 4000.0, 1.0)),
                material_id=self.map_mat,
                centered=True,
            )
        )
        self.levels = LEVELS
        self.line_set = 0
        self.tide = 0.0
        self.tide_in = False
        self.steps = 0
        self.pointer = (0, 0)
        self.digging = 0  # 1 raises, -1 digs
        self.island = 0
        self.new_island()

    def add_map_shader(self) -> int:
        table = [row for pair in LINE_SETS for row in pair]
        values = {
            "u_table": self.rc.texture_buffer.add_text_texture(table),
            "u_wave": find_glyph_indices_py("~"),
        }
        types = {name: int for name in values}
        types |= {"u_set": int, "u_levels": float, "u_tide": float, "u_seed": float}
        types |= {"u_unit": float, "u_middle": glm.vec2, GLOBAL_VAR_TT_TIME: float}
        types |= {"u_hill": (glm.vec4, HILLS), "u_corner": (glm.vec2, 4)}
        bytecode, regs = all_passes_compilation(MAP_SRC, "island", types)
        for name, value in values.items():
            regs.set_variable(name, value)
        corners = [(0.0, 0.0), (1.0, 0.0), (0.0, 2.0), (1.0, 2.0)]
        regs.set_variable("u_corner", [glm.vec2(*corner) for corner in corners])
        return self.rc.material_buffer.add_shader(
            materials.ShaderPy(
                bytecode,
                register_seed=regs.get_register_list(),
                ssa_json=regs.ssa_json(),
            )
        )

    def new_island(self) -> None:
        self.island += 1
        self.ground = Ground(self.island)
        self.ground.rise = 0.0
        self.summits: list[tuple[float, float, float]] = []
        self.walker = (0.0, 0.0)
        self.path_height = 0.0  # what the walker keeps
        self.track: deque[tuple[float, float]] = deque(maxlen=TRACK)

    def unit(self) -> float:
        """Columns of the view for one unit of the map."""
        return min(self.rc.width / 2.0, float(self.rc.height)) / VIEW

    def to_map(self, col: float, row: float) -> tuple[float, float]:
        unit = self.unit()
        x = (col + 0.5 - self.rc.width / 2.0) / unit
        return x, (row * 2.0 + 1.0 - self.rc.height) / unit

    def to_cell(self, x: float, y: float) -> tuple[int, int]:
        """Row and column of a point of the map."""
        unit = self.unit()
        row = int((y * unit + self.rc.height) // 2)
        return row, int(x * unit + self.rc.width / 2.0)

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseDown):
            self.pointer = (event.x, event.y)
            self.digging = -1 if event.button == 3 else 1
        elif isinstance(event, events.MouseMove):
            self.pointer = (event.x, event.y)
        elif isinstance(event, (events.MouseUp, events.Leave)):
            self.digging = 0
        elif isinstance(event, events.MouseScrollUp):
            self.levels = min(LEVELS_MAX, self.levels + 1)
        elif isinstance(event, events.MouseScrollDown):
            self.levels = max(LEVELS_MIN, self.levels - 1)
        elif isinstance(event, events.Key):
            if event.key == "t":
                self.tide_in = not self.tide_in
            elif event.key == "g":
                self.line_set = (self.line_set + 1) % len(LINE_SETS)
            elif event.key == "r":
                self.new_island()

    def advance(self) -> None:
        """One fixed step of everything."""
        gap = HIGH_TIDE * self.tide_in - self.tide
        most = HIGH_TIDE / TIDE_TIME * STEP
        self.tide += max(-most, min(most, gap))

        if self.ground.rise < 1.0:
            self.ground.rise = min(1.0, self.ground.rise + STEP / RISE_TIME)
            if self.ground.rise == 1.0:
                self.land_walker()
        if self.digging:
            amount = SCULPT_SPEED * STEP * self.digging
            self.ground.sculpt(*self.to_map(*self.pointer), amount)
        if self.track:
            self.walk()

    def land_walker(self) -> None:
        """Put the walker at the foot of the highest summit."""
        self.summits = self.ground.summits()
        x, y, high = max(self.summits, key=lambda s: s[2])
        self.path_height = max(HIGH_TIDE + 0.06, high * 0.45)
        while self.ground.height(x, y) > self.path_height:
            x += 0.5
        self.walker = (x, y)
        self.track.append(self.walker)

    def walk(self) -> None:
        x, y = self.walker
        height = self.ground.height(x, y)
        across, down = self.ground.slope(x, y)
        steep = hypot(across, down)
        # The path goes up when the sea takes it, and starts again from here when the
        # ground was changed under it.
        wanted = max(self.path_height, self.tide + 0.04)
        if abs(height - wanted) > 0.12:
            wanted = self.path_height = max(height, self.tide + 0.04)
        if steep < 1e-4:
            return
        # Along the slope, neither up nor down, and back to the right height.
        back = max(-1.0, min(1.0, (wanted - height) / steep))
        dx = -down / steep + back * across / steep
        dy = across / steep + back * down / steep
        stride = WALK_SPEED * STEP / hypot(dx, dy)
        self.walker = (x + dx * stride, y + dy * stride)
        ax, ay = self.track[-1]
        if hypot(self.walker[0] - ax, self.walker[1] - ay) > 2.0:
            self.track.append(self.walker)

    def update_step(self, delta_time: float) -> None:
        wanted = int(self.time_since_start() / STEP)
        self.steps = max(self.steps, wanted - MAX_STEPS)
        while self.steps < wanted:
            self.steps += 1
            self.advance()
        if self.digging and self.track:
            self.summits = self.ground.summits()

    def before_render_step(self) -> None:
        # 6 bits per channel: a map has few colors, plus some shade.
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(6, 6, 6)
        self.rc.drawing_buffer.set_bit_size_back(6, 6, 6)
        hills = [
            glm.vec4(x, y, 1.0 / (size * size), high * self.ground.rise)
            for x, y, size, high in self.ground.hills
        ]
        hills += [glm.vec4(0.0, 0.0, 1.0, 0.0)] * (HILLS - len(hills))
        values = {
            GLOBAL_VAR_TT_TIME: self.time_since_start() % 3600.0,
            "u_set": self.line_set,
            "u_levels": float(self.levels),
            "u_tide": self.tide,
            "u_seed": self.ground.seed,
            "u_unit": self.unit(),
            "u_middle": glm.vec2(self.rc.width / 2.0, float(self.rc.height)),
            "u_hill": hills,
        }
        for name, value in values.items():
            self.rc.material_buffer.set_shader_uniform(self.map_mat, name, value)

    def post_render_step(self) -> None:
        """The names and marks of the map, over the finished picture."""
        text = self.rc.drawing_buffer.draw_text
        for x, y in list(self.track)[:-1]:
            text(*self.to_cell(x, y), ".", (255, 120, 90), None)
        for x, y, high in self.summits:
            if high > self.tide + 0.03:
                row, col = self.to_cell(x, y)
                text(row, col, f"▲ {round(high * METERS)}", (255, 255, 255), None, True)
        if self.track:
            text(*self.to_cell(*self.walker), "@", (255, 70, 60), (60, 16, 16))

        width, height = self.rc.width, self.rc.height
        for r, line in enumerate(["  N  ", "  ▲  ", "W-+-E", "  |  ", "  S  "]):
            text(1 + r, width - 8, line, (190, 206, 214), None, True)
        line = f" lines every {round(METERS / self.levels)} m   sea "
        line += f"{round(self.tide * METERS):+d} m "
        if self.track:
            line += f"  @ {round(self.ground.height(*self.walker) * METERS)} m "
        text(height - 1, 1, line, (214, 222, 226), (10, 22, 36))


class ContourIslandApp(App):
    TITLE = "tt3de contour island"
    SUB_TITLE = "left: raise · right: dig · scroll: lines · t: tide · g: set · r: new"

    def compose(self) -> ComposeResult:
        yield Header()
        yield ContourIsland()


if __name__ == "__main__":
    app = ContourIslandApp()
    app._disable_tooltips = True
    app.run()
