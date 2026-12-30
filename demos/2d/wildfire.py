# -*- coding: utf-8 -*-
"""Wildfire: a forest that burns and grows back. The screen is its only memory.

- **left button**: light a fire; **right button**, held: cut a firebreak;
- **f**, **c**, **p**: what the left button does (fire, cut, plant);
- **arrows**: direction of the wind, **scroll**: strength;
- **l**: lightning; **space**: stop the time; **n**: another forest.

There is no grid in Python. The state of each cell is the character that it shows:

=====  ========  =================================================================
``♣``  tree      catches fire, more easily when the wind blows from a burning cell
``▲``  fire      lights its neighbors, then dies down
``^``  embers    turn to ash
``░``  ash       turns to bare ground after a while
space  ground    a young tree grows now and then, sooner next to other trees
``,``  sapling   becomes a tree
``~``  water     stays
=====  ========  =================================================================

The TTSL shader reads the characters of the previous frame (``tt_previousGlyphAt``), of
the cell and of its eight neighbors, and gives the next one. The light of the fire is
kept the same way, in the back color: it spreads to the neighbors and fades. Text over
the map would destroy the forest under it, so the last row is kept for it. No asset.

Run:
    uv run python demos/2d/wildfire.py
"""

from collections import deque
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

DEMO_TAGS = ("scene", "interactive", "ttsl", "glyphs", "text")

STATES = {
    "u_tree": "♣",
    "u_fire": "▲",
    "u_embers": "^",
    "u_ash": "░",
    "u_ground": " ",
    "u_sapling": ",",
    "u_water": "~",
}
# The eight neighbors: column, row, weight. Rows are further away than columns.
NEIGHBORS = [
    (dx, dy, {(1, 0): 1.0, (0, 1): 0.62, (1, 1): 0.5}[abs(dx), abs(dy)])
    for dy in (-1, 0, 1)
    for dx in (-1, 0, 1)
    if dx or dy
]

STEP = 1.0 / 9.0  # seconds between two steps of the forest
LIGHTNING_EVERY = (3.0, 8.0)  # seconds
BOLT_TIME = 0.35
SAMPLE = 500  # cells looked at to count the trees
BARS = "▁▂▃▄▅▆▇"
TOOLS = {"f": "fire", "c": "cut", "p": "plant"}
KINDS = {"fire": 1, "cut": 2, "plant": 3}
WINDS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
ARROWS = {(-1, 0): "←", (1, 0): "→", (0, -1): "↑", (0, 1): "↓"}

FOREST_SRC = """
def forest(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    x: float = tt_FragCoord.x
    y: float = tt_FragCoord.y
    dark: vec4 = vec4(0.03, 0.035, 0.05, 1.0)
    if y > tt_Resolution.y - 1.5:
        return (dark, dark, u_ground)

    # One number per cell that never changes, and one that changes at each step.
    own: float = fract(sin(mod(x, 211.0) * 12.9898 + y * 78.233) * 437.585)
    luck: float = fract(sin(own * 91.7 + u_random * 6.2832 + y * 0.7) * 2917.3)

    me: int = tt_previousGlyphAt(tt_FragCoord)
    if u_reset == 1:
        bank: float = u_river + 9.0 * sin(y * 0.12 + u_seed) + 4.0 * sin(y * 0.29 + u_seed * 2.0)
        thick: float = sin(x * 0.085 + u_seed) * sin(y * 0.16 + u_seed * 3.0)
        thick = 0.66 + 0.26 * thick + 0.12 * sin(x * 0.23 + y * 0.31)
        me = u_ground
        if luck < thick:
            me = u_tree
        if abs(x - bank) < 1.7:
            me = u_water

    # What the neighbors do: their fire, their trees, and their light.
    heat: float = 0.0
    trees: float = 0.0
    light: float = 0.0
    for i in range(8):
        there: vec2 = vec2(x + u_near[i].x, y + u_near[i].y)
        glyph: int = tt_previousGlyphAt(there)
        light = light + tt_previousBackAt(there).x
        # Above zero when the wind blows from this neighbor to here.
        blown: float = 0.0 - u_near[i].x * u_wind.x - u_near[i].y * u_wind.y
        if glyph == u_fire:
            heat = heat + u_near[i].z * max(0.02, 0.17 + 0.42 * max(blown, 0.0) + 0.15 * min(blown, 0.0))
        if glyph == u_embers:
            heat = heat + u_near[i].z * max(0.0, 0.03 + 0.08 * blown)
        if glyph == u_tree:
            trees = trees + 0.125
    # A strong wind carries sparks over a firebreak.
    if tt_previousGlyphAt(vec2(floor(x - u_wind.x * 5.0 + 0.5), floor(y - u_wind.y * 3.0 + 0.5))) == u_fire:
        heat = heat + 0.05 * dot(u_wind, u_wind)

    next: int = me
    if u_step == 1 and u_reset == 0:
        if me == u_tree and luck < heat:
            next = u_fire
        if me == u_sapling and luck < heat * 0.5:
            next = u_fire
        if me == u_fire and luck < 0.40:
            next = u_embers
        if me == u_embers and luck < 0.22:
            next = u_ash
        if me == u_ash and luck < 0.010:
            next = u_ground
        if me == u_ground and luck < 0.0007 + 0.0075 * trees:
            next = u_sapling
        if me == u_sapling and luck > 0.985:
            next = u_tree

    # The brush goes from one place of the mouse to the next one.
    if u_kind > 0 and me != u_water:
        way: vec2 = vec2(u_brush.z - u_brush.x, u_brush.w - u_brush.y)
        from_: vec2 = vec2(x - u_brush.x, y - u_brush.y)
        along: float = clamp(dot(from_, way) / max(dot(way, way), 0.01), 0.0, 1.0)
        gap: vec2 = from_ - way * along
        far: float = length(vec2(gap.x, gap.y * 2.0))
        if u_kind == 1 and far < 1.2:
            if me == u_tree or me == u_sapling:
                next = u_fire
        if u_kind == 2 and far < 2.2:
            next = u_ground
        if u_kind == 3 and far < 3.5 and own < 0.8:
            if me == u_ground or me == u_ash:
                next = u_sapling

    # Lightning lights the tree it hits. The bolt is only a color.
    flash: float = 0.0
    if u_bolt.z > 0.0:
        if length(vec2(x - u_bolt.x, y - u_bolt.y)) < 1.1 and me == u_tree:
            next = u_fire
        zigzag: float = abs(mod(y - u_bolt.y + 60.0, 8.0) - 4.0) * 1.4
        if y <= u_bolt.y and abs(x - u_bolt.x - zigzag) < 0.8:
            flash = u_bolt.z

    # The light spreads and fades; it is kept in the red of the back color.
    glow: float = light * 0.110 - 0.012
    if next == u_fire:
        glow = 0.62 + 0.2 * luck
    if next == u_embers:
        glow = max(glow, 0.34)
    glow = clamp(glow, 0.0, 1.0)
    back: vec3 = vec3(glow, glow * glow * 0.62 + 0.022, 0.018 + glow * glow * 0.10)
    back = mix(back, vec3(0.95, 0.96, 1.0), flash)

    gust: float = 0.5 + 0.5 * sin((x * u_wind.x + y * 2.0 * u_wind.y) * 0.35 - tt_Time * 3.0 + own * 1.5)
    warm: vec3 = vec3(0.90, 0.42, 0.10) * glow
    ink: vec3 = vec3(0.10, 0.36 + 0.24 * own, 0.16) * (1.0 + 0.4 * gust * length(u_wind)) + warm
    if next == u_sapling:
        ink = vec3(0.45, 0.72, 0.28) + warm
    if next == u_fire:
        ink = mix(vec3(1.0, 0.60, 0.12), vec3(1.0, 0.96, 0.62), fract(own * 7.0 + tt_Time * 3.0))
    if next == u_embers:
        ink = vec3(1.0, 0.45, 0.10)
    if next == u_ash:
        # Ash keeps its color of the previous frame, and cools down.
        old: vec4 = mix(tt_previousFrontAt(tt_FragCoord), vec4(0.27, 0.27, 0.30, 1.0), 0.05)
        ink = vec3(old.x, old.y, old.z)
    if next == u_water:
        blue: float = 0.6 + 0.4 * sin(y * 0.9 - tt_Time * 2.0 + own * 3.0)
        ink = vec3(0.16, 0.42, 0.78) * blue + warm
        back = vec3(back.x, back.y + 0.05, back.z + 0.15)
    return (vec4(ink.x, ink.y, ink.z, 1.0), vec4(back.x, back.y, back.z, 1.0), next)
"""


class Wildfire(TT3DViewStandAlone):
    def initialize(self) -> None:
        # One world unit is one cell; the square is larger than any terminal.
        self.camera.set_character_factor(1.0)
        self.camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
        self.camera.set_zoom_2D(2.0)

        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        self.glyphs = {
            name: find_glyph_indices_py(char) for name, char in STATES.items()
        }
        self.forest_mat = self.add_forest_shader()
        self.rc.append_root(
            TT2DUnitSquare(
                transform=glm.scale(glm.vec3(4000.0, 4000.0, 1.0)),
                material_id=self.forest_mat,
                centered=True,
            )
        )
        self.random = Random(4)
        self.view = (0, 0)
        self.reset = True
        self.stopped = self.step_now = False
        self.to_step = 0.0  # seconds before the next step
        self.wind_way = (1, 0)
        self.wind_force = 0.5
        self.tool = "fire"
        self.painting = 0  # what the pressed button does, see KINDS
        self.pointer = (0, 0)
        # Lines to paint: x and y of both ends, and the kind. One per frame.
        self.strokes: deque[tuple[int, int, int, int, int]] = deque()
        self.bolt = (0, 0, 0.0)  # column, row, seconds left
        self.next_bolt = 0.6
        self.trees = self.burning = 0.0  # parts of the land
        self.history: deque[float] = deque(maxlen=36)
        self.next_count = 0.0

    def add_forest_shader(self) -> int:
        types = {name: int for name in self.glyphs}
        types |= {"u_reset": int, "u_step": int, "u_kind": int}
        types |= {"u_random": float, "u_seed": float, "u_river": float}
        types |= {"u_wind": glm.vec2, "u_brush": glm.vec4, "u_bolt": glm.vec3}
        types |= {"u_near": (glm.vec3, 8), "tt_Resolution": glm.vec2}
        types |= {GLOBAL_VAR_TT_TIME: float}
        bytecode, regs = all_passes_compilation(FOREST_SRC, "forest", types)
        for name, value in self.glyphs.items():
            regs.set_variable(name, value)
        regs.set_variable("u_near", [glm.vec3(*near) for near in NEIGHBORS])
        return self.rc.material_buffer.add_shader(
            materials.ShaderPy(
                bytecode,
                register_seed=regs.get_register_list(),
                ssa_json=regs.ssa_json(),
            )
        )

    def set_uniforms(self, **values) -> None:
        for name, value in values.items():
            self.rc.material_buffer.set_shader_uniform(self.forest_mat, name, value)

    def glyph_at(self, col: int, row: int) -> int:
        return self.rc.drawing_buffer.get_canvas_cell(row, col)["glyph"]

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseDown):
            self.painting = KINDS["cut" if event.button == 3 else self.tool]
            self.pointer = (event.x, event.y)
            self.paint_to(event.x, event.y)
        elif isinstance(event, events.MouseMove) and self.painting:
            self.paint_to(event.x, event.y)
        elif isinstance(event, (events.MouseUp, events.Leave)):
            self.painting = 0
        elif isinstance(event, events.MouseScrollUp):
            self.wind_force = min(1.0, self.wind_force + 0.125)
        elif isinstance(event, events.MouseScrollDown):
            self.wind_force = max(0.0, self.wind_force - 0.125)
        elif isinstance(event, events.Key):
            if event.key in WINDS:
                self.wind_way = WINDS[event.key]
            elif event.key in TOOLS:
                self.tool = TOOLS[event.key]
            elif event.key == "l":
                self.next_bolt = 0.0
            elif event.key == "space":
                self.stopped = not self.stopped
            elif event.key == "n":
                self.reset = True

    def paint_to(self, x: int, y: int) -> None:
        line = (*self.pointer, x, y, self.painting)
        self.pointer = (x, y)
        if self.strokes and self.strokes[-1][2:] == (*line[:2], self.painting):
            # The mouse is faster than the frames: one longer line.
            line = (*self.strokes.pop()[:2], *line[2:])
        self.strokes.append(line)

    def strike(self) -> None:
        """Lightning on a tree. The screen is the only place to find one."""
        self.next_bolt = self.random.uniform(*LIGHTNING_EVERY)
        width, height = self.view
        for _ in range(60):
            col = self.random.randrange(width)
            row = self.random.randrange(height // 5, max(height // 5 + 1, height - 1))
            if self.glyph_at(col, row) == self.glyphs["u_tree"]:
                self.bolt = (col, row, BOLT_TIME)
                return

    def update_step(self, delta_time: float) -> None:
        if self.view != (self.rc.width, self.rc.height):
            # The picture of another size is lost, and the forest with it.
            self.view = (self.rc.width, self.rc.height)
            self.reset = True
        if self.reset:
            self.bolt = (0, 0, 0.0)
            self.history.clear()
            self.strokes.clear()
            self.set_uniforms(
                u_seed=self.random.uniform(0.0, 6.28),
                u_river=self.random.uniform(0.55, 0.8) * self.view[0],
            )
        # The forest makes one step in this frame, or none. A frame reads only the one
        # before it, so two steps would need two frames.
        self.step_now = False
        if self.reset or self.stopped:
            return
        self.to_step -= delta_time
        if self.to_step <= 0.0:
            self.to_step = max(0.0, self.to_step + STEP)
            self.step_now = True
        col, row, left = self.bolt
        self.bolt = (col, row, max(0.0, left - delta_time))
        self.next_bolt -= delta_time
        if self.next_bolt <= 0.0:
            self.strike()

    def before_render_step(self) -> None:
        # The light needs 8 bits per channel to fade slowly.
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(8, 8, 8)
        self.rc.drawing_buffer.set_bit_size_back(8, 8, 8)
        *line, kind = self.strokes.popleft() if self.strokes else (0, 0, 0, 0, 0)
        self.set_uniforms(
            u_reset=int(self.reset),
            u_step=int(self.step_now),
            u_random=self.random.random(),
            u_wind=glm.vec2(*self.wind_way) * self.wind_force,
            u_kind=kind,
            u_brush=glm.vec4(*line),
            u_bolt=glm.vec3(self.bolt[0], self.bolt[1], self.bolt[2] / BOLT_TIME),
            tt_Time=self.time_since_start() % 3600.0,
        )
        self.reset = False

    def count(self) -> None:
        """Look at some cells of the map: how many trees, and how many fires?"""
        width, height = self.view
        rng = Random(0)  # always the same cells
        glyphs = [
            self.glyph_at(rng.randrange(width), rng.randrange(height - 1))
            for _ in range(SAMPLE)
        ]
        land = max(1, SAMPLE - glyphs.count(self.glyphs["u_water"]))
        self.trees = glyphs.count(self.glyphs["u_tree"]) / land
        self.burning = glyphs.count(self.glyphs["u_fire"]) / land
        self.history.append(self.trees)

    def post_render_step(self) -> None:
        """The last row, that the forest does not use."""
        if self.time_since_start() >= self.next_count or not self.history:
            self.next_count = self.time_since_start() + 0.5
            self.count()
        text, row = self.rc.drawing_buffer.draw_text, self.view[1] - 1
        name, value, dark = (150, 160, 180), (225, 230, 240), (8, 9, 13)
        graph = "".join(BARS[min(6, int(part * 7.0))] for part in self.history)
        wind = f"{ARROWS[self.wind_way]} {self.wind_force:.0%}"
        col = 1
        for label, content, color in (
            (
                "forest",
                f"{self.trees:4.0%} {graph:<{self.history.maxlen}}",
                (90, 200, 110),
            ),
            ("fire", f"{self.burning:4.1%}", (255, 160, 70)),
            ("wind", f"{wind:<6}", value),
            ("button", f"{self.tool:<5}", value),
            ("", "stopped" if self.stopped else "", (255, 210, 120)),
        ):
            text(row, col, label, name, dark)
            text(row, col + len(label) + 1, content, color, dark)
            col += len(label) + len(content) + 4


class WildfireApp(App):
    TITLE = "tt3de wildfire"
    SUB_TITLE = (
        "left: fire · right: cut · f c p: tool · arrows, scroll: wind · l n space"
    )

    def compose(self) -> ComposeResult:
        yield Header()
        yield Wildfire()


if __name__ == "__main__":
    app = WildfireApp()
    app._disable_tooltips = True
    app.run()
