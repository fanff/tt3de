# -*- coding: utf-8 -*-
"""Wind map: moving air drawn with stroke characters only.

The character of a cell carries a vector: the direction of the wind picks the
stroke, its strength picks the weight (calm, normal, gust).

- **move the mouse**: a whirl follows the cursor;
- **click**: pin a copy of it (six at most, then the oldest one goes);
- **right click** or **x**: remove the pinned whirl closest to the cursor;
- **scroll**: strength of the whirl; past zero it turns the other way;
- **g**: next character set (ASCII, box strokes, arrows, half strokes);
- **space**: hold or release the whirls that cross the map on their own.

How it works: one TTSL shader adds up the drift and twelve whirls, sent as a uniform
array every frame. It then looks the glyph up in a *direction table*, a small texture
indexed by the direction itself: no ``atan``, no ``if``, and another character set is
only another texture. The leaves and the ``H`` / ``L`` marks are one-point nodes,
added and removed while the scene runs. No asset.

Run:
    uv run python demos/2d/wind_map.py
"""

from math import atan2, hypot, sin, tau
from random import Random

from pyglm import glm
from textual import events
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.glm_camera import ViewportScaleMode
from tt3de.points import Point3D
from tt3de.textual_standalone import TT3DViewStandAlone
from tt3de.tt3de import (  # type: ignore[reportMissingImports]
    find_glyph_indices_py,
    glyph_indices,
    materials,
)
from tt3de.tt_2dnodes import TT2DNode, TT2DPoints, TT2DUnitSquare
from tt3de.ttsl.compiler import all_passes_compilation

DEMO_TAGS = ("scene", "interactive", "ttsl", "glyphs", "textures", "transparency")

# Positions are in cell widths, x to the right and y down. A cell is twice as high as
# it is wide, so y is twice the row, and a whirl is round on the screen.
DRIFT = 0.6  # the steady wind, to the right
WHIRL = 18.0  # strength of a whirl. Its speed peaks at WHIRL / (2 * CORE)
CORE = 6.0  # distance from the center where a whirl is the fastest
MAP_SIZE = 100.0  # the two values above are for a view this high; others are scaled
SPIN_STEP, SPIN_MAX = 3.0, 30.0  # the wheel

# Whirls that cross the map: start (0..1), height (0..1), strength, map widths per
# second. A positive strength turns clockwise on the screen: a high pressure, "H".
FREE = [
    (0.36, 0.34, 20.0, 0.011),
    (0.70, 0.64, -22.0, 0.009),
    (0.05, 0.74, -14.0, 0.013),
    (0.90, 0.22, 13.0, 0.012),
    (0.55, 0.92, 11.0, 0.015),
]
MAX_PINNED = 6
SLOTS = len(FREE) + MAX_PINNED + 1  # and the whirl of the cursor

# Glyphs for calm air, normal wind and gusts. Each string goes around the full turn,
# counterclockwise from the right. The glyph table has no diagonal arrow and no heavy
# half stroke going down.
CHARACTER_SETS = [
    (".", "-/|\\-/|\\", "=/#\\=/#\\"),
    ("┈┊┈┊", "─╱│╲─╱│╲", "━╱┃╲━╱┃╲"),
    ("•", "→↑←↓", "►▲◄▼"),
    ("╌╎╌╎", "╶╵╴╷", "╺╹╸┃"),
]
TABLE = 16  # side of the direction table, in texels

# The dashes are noise averaged along the wind (a line integral convolution). Cells
# along a streamline average the same texels and get the same value: a dash. Only a
# window of these cells counts. It slides along the wind, and the dashes with it.
NOISE = 64  # side of the noise texture, in texels
TAPS = 16  # cells the window slides over before it starts again
DASH_SPEED = 10.0  # cells per second

STEP = 1.0 / 24.0  # the leaves move in fixed steps, so a given time is always the same
MAX_STEPS = 2000  # steps made up for after a jump of the clock
LEAVES = 30
LEAF_SPEED = 14.0  # cells per second for a wind of 1
LEAF_LOOKS = [("*", (255, 176, 66)), (",", (240, 120, 60)), ("'", (255, 214, 110))]

WIND_SRC = f"""
def wind(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    p: vec2 = vec2(tt_FragCoord.x, tt_FragCoord.y * 2.0)
    f: vec2 = vec2({DRIFT}, 0.0)
    for i in range({SLOTS}):
        d: vec2 = p - vec2(u_whirl[i].x, u_whirl[i].y)
        f = f + vec2(-d.y, d.x) * (u_whirl[i].z / (u_core + dot(d, d)))
    speed: float = length(f)
    n: vec2 = normalize(f)

    level: float = clamp(speed * 0.62, 0.0, 1.0)
    back: vec4 = vec4(0.01 + 0.02 * level, 0.03 + 0.05 * level, 0.09 + 0.10 * level, 1.0)

    # Dashes. Where the window starts again they fade into others: the two sines make
    # this happen at a different moment in each part of the map.
    phase: float = u_phase + 0.5 * sin(p.x * 0.05 + 0.7) + 0.5 * sin(p.y * 0.07)
    ink: float = 0.0
    for k in range({TAPS}):
        window: float = clamp(0.3 + cos((float(k) / {TAPS}.0 + phase) * {tau}), 0.0, 1.0)
        q: vec2 = p + n * (float(k) - {(TAPS - 1) / 2})
        # The added size keeps the texel positions positive.
        t: vec4 = tt_texel(u_noise, int(q.x + {NOISE}.5), int(q.y * 0.5 + {NOISE}.5))
        ink = ink + (t.x - 0.5) * window
    if ink < -0.3:
        return (back, back, u_space)

    # Direction table: one square per strength, from calm to gust, top to bottom.
    band: float = clamp(floor(speed * 1.1 + 0.5), 0.0, 2.0)
    col: float = n.x * {TABLE / 2 - 0.01} + {TABLE / 2}
    row: float = n.y * {TABLE / 2 - 0.01} + {TABLE / 2} + band * {TABLE}.0
    g: vec4 = tt_texel(u_table, int(col), int(row))

    slow: vec3 = vec3(0.16, 0.34, 0.72)
    fast: vec3 = vec3(0.92, 1.0, 1.0)
    rgb: vec3 = mix(slow, fast, level * level) * clamp(0.8 + ink * 0.25, 0.6, 1.0)
    return (vec4(rgb.x, rgb.y, rgb.z, 1.0), back, int(g.w * 255.0 + 0.5))
"""


def direction_table(bands: tuple[str, ...]) -> list[tuple[int, int, int, int]]:
    """Texels whose alpha is the glyph for the direction they are in, from the center."""
    texels = []
    for band in bands:
        glyphs = glyph_indices(band)
        for row in range(TABLE):
            for col in range(TABLE):
                x, y = col + 0.5 - TABLE / 2, row + 0.5 - TABLE / 2
                turn = atan2(-y, x) / tau  # y goes down on the screen
                texels.append((0, 0, 0, glyphs[round(turn * len(band)) % len(band)]))
    return texels


class WindMap(TT3DViewStandAlone):
    def initialize(self) -> None:
        # One world unit is one cell, with (0, 0) in the middle of the view.
        self.camera.set_character_factor(1.0)
        self.camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
        self.camera.set_zoom_2D(2.0)

        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        self.random = Random(7)
        self.tables = [
            self.rc.texture_buffer.add_texture(
                TABLE, TABLE * len(bands), direction_table(bands), False, False
            )
            for bands in CHARACTER_SETS
        ]
        self.table = 0
        self.wind_mat = self.add_wind_shader()
        self.leaf_mats = [self.glyph_material(*look) for look in LEAF_LOOKS]
        self.high_mat = self.glyph_material("H", (255, 236, 140), (120, 60, 0))
        self.low_mat = self.glyph_material("L", (190, 255, 220), (0, 80, 84))

        self.map = TT2DNode()
        self.map.add_child(
            TT2DUnitSquare(  # larger than any terminal
                transform=glm.translate(glm.vec3(0.0, 0.0, 0.9))
                * glm.scale(glm.vec3(4000.0, 4000.0, 1.0)),
                material_id=self.wind_mat,
                centered=True,
            )
        )
        self.rc.append_root(self.map)

        # Whirls are [x, y, strength]; the mark of each one is the node at its center.
        self.free = [[0.0, 0.0, 0.0] for _ in FREE]
        self.free_marks = [self.add_point(self.mark(w[2]), 0.1) for w in FREE]
        self.pinned: list[list[float]] = []
        self.pinned_marks: list[TT2DPoints] = []
        self.cursor: tuple[float, float] | None = None
        self.cursor_spin = WHIRL
        self.cursor_mark: TT2DPoints | None = None
        # Leaves are [x, y, node].
        self.leaves: list[list] = []

        self.steps = 0  # steps done since the start
        self.held = False
        self.free_clock = 0.0  # seconds the free whirls have been moving
        self.view_w = self.view_h = 0.0  # known at the first frame

    def add_wind_shader(self) -> int:
        noise = [(self.random.randrange(256), 0, 0, 255) for _ in range(NOISE * NOISE)]
        values = {
            "u_noise": self.rc.texture_buffer.add_texture(NOISE, NOISE, noise),
            "u_table": self.tables[0],
            "u_space": find_glyph_indices_py(" "),
        }
        types = {name: int for name in values}
        types |= {"u_core": float, "u_phase": float, "u_whirl": (glm.vec3, SLOTS)}
        bytecode, regs = all_passes_compilation(WIND_SRC, "wind", types)
        for name, value in values.items():
            regs.set_variable(name, value)
        shader = materials.ShaderPy(
            bytecode, register_seed=regs.get_register_list(), ssa_json=regs.ssa_json()
        )
        return self.rc.material_buffer.add_shader(shader)

    def glyph_material(self, glyph: str, rgb, back=None) -> int:
        """Colored glyph; without ``back`` it keeps the background of the cell."""
        cell = materials.StaticColorPy(
            True,
            back is not None,
            True,
            (*rgb, 255),
            (*(back or (0, 0, 0)), 255),
            find_glyph_indices_py(glyph),
            blend_mode="alpha_blend",
            glyph_policy="replace_from_shader",
        )
        return self.rc.material_buffer.add_static_color(cell)

    def mark(self, spin: float) -> int:
        return self.high_mat if spin > 0.0 else self.low_mat

    def add_point(self, material_id: int, depth: float) -> TT2DPoints:
        point = TT2DPoints(
            point_list=[Point3D(0.0, 0.0, depth)], material_id=material_id
        )
        point.transparent = True  # drawn over the wind
        self.map.add_child(point)
        return point

    def place(self, point: TT2DPoints, x: float, y: float) -> None:
        """Move a point to the cell that contains a map position."""
        # A point is drawn in the cell its position is rounded to: no half cell here.
        col, row = round(x), round(y / 2.0)
        world = glm.vec3(col - self.rc.width / 2, self.rc.height / 2 - row, 0.0)
        point.set_local_transform(glm.translate(world))

    # ---------------------------------------------------------------- controls

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseMove):
            self.cursor = (event.x, event.y * 2.0)
        elif isinstance(event, events.Leave):
            self.cursor = None
        elif isinstance(event, events.MouseDown):
            self.cursor = (event.x, event.y * 2.0)
            if event.button == 3:
                self.unpin_closest()
            else:
                self.pin()
        elif isinstance(event, events.MouseScrollUp):
            self.change_spin(SPIN_STEP)
        elif isinstance(event, events.MouseScrollDown):
            self.change_spin(-SPIN_STEP)
        elif isinstance(event, events.Key):
            if event.key == "g":
                self.table = (self.table + 1) % len(self.tables)
                self.rc.material_buffer.set_shader_uniform(
                    self.wind_mat, "u_table", self.tables[self.table]
                )
            elif event.key == "x":
                self.unpin_closest()
            elif event.key == "space":
                self.held = not self.held

    def change_spin(self, step: float) -> None:
        spin = self.cursor_spin + step
        if spin == 0.0:  # no whirl at all: go on to the other direction
            spin = step
        self.cursor_spin = max(-SPIN_MAX, min(SPIN_MAX, spin))

    def pin(self) -> None:
        if len(self.pinned) == MAX_PINNED:
            self.unpin(0)
        self.pinned.append([*self.cursor, self.cursor_spin])
        self.pinned_marks.append(self.add_point(self.mark(self.cursor_spin), 0.2))

    def unpin(self, i: int) -> None:
        del self.pinned[i]
        self.pinned_marks.pop(i).remove()

    def unpin_closest(self) -> None:
        if self.pinned:
            x, y = self.cursor or (self.view_w / 2, self.view_h / 2)
            self.unpin(
                min(
                    range(len(self.pinned)),
                    key=lambda i: hypot(self.pinned[i][0] - x, self.pinned[i][1] - y),
                )
            )

    # -------------------------------------------------------------- simulation

    def measure(self) -> None:
        """Follow the size of the view: what is on the map keeps its relative place."""
        w, h = float(self.rc.width), self.rc.height * 2.0
        if (w, h) == (self.view_w, self.view_h):
            return
        if self.view_w:
            for thing in self.pinned + self.leaves:
                thing[0] *= w / self.view_w
                thing[1] *= h / self.view_h
        self.view_w, self.view_h = w, h
        self.scale = min(w, h) / MAP_SIZE
        self.core = (CORE * self.scale) ** 2
        while len(self.leaves) < LEAVES:
            self.add_leaf(self.random.random() * w)

    def add_leaf(self, x: float) -> None:
        node = self.add_point(self.random.choice(self.leaf_mats), 0.3)
        self.leaves.append([x, self.random.random() * self.view_h, node])

    def move_free_whirls(self) -> None:
        t = self.free_clock
        for whirl, (start, height, spin, pace) in zip(self.free, FREE):
            along = (start + pace * t) % 1.0
            whirl[0] = (along * 1.3 - 0.15) * self.view_w
            whirl[1] = (height + 0.06 * sin(t * 0.23 + start * tau)) * self.view_h
            # It dies out before it jumps from the right side back to the left one.
            whirl[2] = spin * min(1.0, along * 10.0, (1.0 - along) * 10.0)

    def whirls(self) -> list[tuple[float, float, float]]:
        """Every whirl there is now, with its strength scaled to the view."""
        there = self.free + self.pinned
        if self.cursor is not None:
            there = there + [[*self.cursor, self.cursor_spin]]
        return [(x, y, spin * self.scale) for x, y, spin in there]

    def blow_leaves(self) -> None:
        """Move the leaves by one step, along the same wind as the shader."""
        whirls, core, reach = self.whirls(), self.core, LEAF_SPEED * STEP
        gone = []
        for leaf in self.leaves:
            x, y, _ = leaf
            u, v = DRIFT, 0.0
            for wx, wy, spin in whirls:
                dx, dy = x - wx, y - wy
                k = spin / (core + dx * dx + dy * dy)
                u -= dy * k
                v += dx * k
            leaf[0], leaf[1] = x + u * reach, y + v * reach
            if not (
                -4.0 < leaf[0] < self.view_w + 1.0
                and -4.0 < leaf[1] < self.view_h + 3.0
            ):
                gone.append(leaf)
        for leaf in gone:  # a new one comes in, upwind
            self.leaves.remove(leaf)
            leaf[2].remove()
            self.add_leaf(-1.0)

    def update_step(self, delta_time: float) -> None:
        self.measure()
        wanted = int(self.time_since_start() / STEP)
        if wanted - self.steps > MAX_STEPS:
            if not self.held:
                self.free_clock += (wanted - MAX_STEPS - self.steps) * STEP
            self.steps = wanted - MAX_STEPS
        self.move_free_whirls()
        while self.steps < wanted:
            self.steps += 1
            if not self.held:
                self.free_clock += STEP
                self.move_free_whirls()
            self.blow_leaves()

        for x, y, leaf in self.leaves:
            self.place(leaf, x, y)
        for mark, whirl in zip(
            self.free_marks + self.pinned_marks, self.free + self.pinned
        ):
            self.place(mark, whirl[0], whirl[1])
        self.update_cursor_mark()

    def update_cursor_mark(self) -> None:
        if self.cursor is None:
            if self.cursor_mark is not None:
                self.cursor_mark.remove()
                self.cursor_mark = None
            return
        if self.cursor_mark is None:
            self.cursor_mark = self.add_point(self.mark(self.cursor_spin), 0.05)
        self.cursor_mark.set_material_id(self.mark(self.cursor_spin))
        self.place(self.cursor_mark, *self.cursor)

    def before_render_step(self) -> None:
        # Full color depth: with fewer bits the dark background shows bands of other hues.
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(8, 8, 8)
        self.rc.drawing_buffer.set_bit_size_back(8, 8, 8)

        whirls = [glm.vec3(*whirl) for whirl in self.whirls()]
        whirls += [glm.vec3(0.0)] * (SLOTS - len(whirls))  # strength 0: an unused slot
        phase = self.time_since_start() * DASH_SPEED / TAPS % 1.0
        buffer = self.rc.material_buffer
        buffer.set_shader_uniform(self.wind_mat, "u_whirl", whirls)
        buffer.set_shader_uniform(self.wind_mat, "u_phase", phase)
        buffer.set_shader_uniform(self.wind_mat, "u_core", self.core)

    def post_render_step(self) -> None:
        pass


class WindMapApp(App):
    TITLE = "tt3de wind map"
    SUB_TITLE = "move: whirl · click: pin · x: unpin · scroll: spin · g: characters · space: hold"

    def compose(self) -> ComposeResult:
        yield Header()
        yield WindMap()


if __name__ == "__main__":
    app = WindMapApp()
    app._disable_tooltips = True
    app.run()
