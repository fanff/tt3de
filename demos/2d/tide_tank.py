# -*- coding: utf-8 -*-
"""Tide tank: throw stones into the water, the waves carry a paper boat.

- **click** above the water: a stone falls there, faster from higher up;
- **drag** in the water: stir it;
- **w**: wind, **t**: tide;
- **b**: only full blocks, to see what the partial ones give;
- **space**: stop the time, or let it go on.

The surface moves by *eighths of a cell*. The glyphs from one eighth to seven eighths sit
side by side in the glyph table, so the shader computes the one it needs. The front
color is the water, the back color is the sky: both share the cell.

Python solves the wave equation, one height per column, and writes the heights in a
texture of one row for each frame. The slope of the water goes with them: it bends the
picture of the bottom, and whitens the steep waves. The boat, the stones and the drops
are text, drawn over the finished picture with ``draw_text``. No asset.

Run:
    uv run python demos/2d/tide_tank.py
"""

from math import exp, sin, tau
from operator import mul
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
from tt3de.ttsl.compiler import all_passes_compilation

DEMO_TAGS = ("scene", "interactive", "ttsl", "glyphs", "textures", "text")

STEP = 1.0 / 24.0  # the water moves in fixed steps, so a given time is always the same
MAX_STEPS = 2000  # after a jump of the clock, older steps are skipped
SUB_STEPS = 2

COLUMNS = 256  # size of the height texture; the widest view
WAVE_SPEED = 34.0  # columns per second
DAMPING = 0.22  # part of the speed lost each second
VISCOSITY = 2.5  # smooths the small ripples first
WIND_WAVE = 24.0  # length of the waves made by the wind, in columns
WIND_FORCE = 3.2
TIDE_TIME = 36.0  # seconds
GRAVITY = 60.0  # rows per second, each second

IDLE = 6.0  # seconds without the mouse before stones fall by themselves
AUTO_EVERY = 4.5

# A dot is a blank of the paper, a space is not part of the boat.
BOAT = [
    "    /|\\    ",
    "   /.|.\\   ",
    "\\-/--+--\\-/",
    " \\_______/ ",
]
BOAT_CLIMBS = [
    "    /|\\  _/",
    "  _/.|.\\/./",
    "\\/.--+--./ ",
    " \\____--'  ",
]
BOAT_DIVES = [row[::-1].translate(str.maketrans("/\\", "\\/")) for row in BOAT_CLIMBS]
LEAN = 0.12  # slope of the water, in rows per column, where the boat leans
GULLS = ["\\_v_/", "--v--", "/^v^\\", "--v--"]
WEEDS = [
    [" ) ", "(  ", " ) ", "(  ", " ) "],
    ["\\|/", "\\|/", " | "],
    [" ,", "( ", " )", "( "],
    ["\\ /", " Y ", " | "],
]
PEBBLES = ["o", "()", "(_)", "@", "oO"]
DECOR_H = 7
EIGHTHS = " ▏▎▍▌▋▊▉"

PAPER, INK = (236, 230, 214), (70, 74, 96)

# Texel of a height: red = whole rows, green = the rest, blue = how steep the water is,
# alpha = its slope (middle: flat).
TANK_SRC = f"""
def tank(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    col: float = min(tt_FragCoord.x, {COLUMNS - 1}.0)
    texel: vec4 = tt_texel(u_heights, int(col + 0.5), 0)
    level: float = floor(texel.x * 255.0 + 0.5) + texel.y
    if u_blocks == 1:
        level = floor(level + 0.5)
    slope: float = texel.w * 4.0 - 2.0
    # Row of this cell from the bottom of the tank, and water above its lower edge.
    up: float = tt_Resolution.y - 2.0 - tt_FragCoord.y
    above: float = level - up

    # Sky: the sun goes down and comes back.
    x: float = tt_FragCoord.x / tt_Resolution.x
    y: float = tt_FragCoord.y / tt_Resolution.y
    night: vec3 = mix(vec3(0.05, 0.06, 0.20), vec3(0.62, 0.24, 0.30), clamp(y * 1.9, 0.0, 1.0))
    day: vec3 = mix(vec3(0.20, 0.42, 0.72), vec3(0.98, 0.78, 0.52), clamp(y * 1.8, 0.0, 1.0))
    air: vec3 = mix(day, night, u_dusk)
    sun: vec2 = vec2((x - 0.76) * tt_Resolution.x, (y - 0.13 - 0.27 * u_dusk) * tt_Resolution.y * 2.0)
    away: float = length(sun)
    glow: float = clamp(1.0 - away / (tt_Resolution.x * 0.24), 0.0, 1.0)
    air = mix(air, vec3(1.0, 0.72, 0.36), glow * glow * 0.6)
    air = mix(air, vec3(1.0, 0.94, 0.72), clamp(7.5 - away, 0.0, 1.0))
    sky: vec4 = vec4(air.x, air.y, air.z, 1.0)
    if above <= 0.0:
        return (sky, sky, u_space)

    # Water: darker with depth, white where it is steep, a bright line at the top.
    deep: float = clamp(above / (tt_Resolution.y * 0.62), 0.0, 1.0)
    water: vec3 = mix(vec3(0.16, 0.62, 0.72), vec3(0.02, 0.10, 0.26), deep * (2.0 - deep))
    top: float = clamp(1.0 - above / 2.2, 0.0, 1.0)
    foam: float = top * clamp(0.22 + texel.z * 1.5, 0.0, 1.0)
    water = mix(water * (1.0 - 0.35 * u_dusk), vec3(0.94, 0.98, 1.0), foam)
    sea: vec4 = vec4(water.x, water.y, water.z, 1.0)
    if above < 1.0:
        eighths: int = int(above * 8.0)
        if eighths == 0:
            return (sky, sky, u_space)
        return (sea, sky, u_bar + eighths - 1)

    # The bottom, seen through the slope of the water above it.
    if up < {DECOR_H}.0:
        bent: float = clamp(col + slope * (level - up) * 0.22, 0.0, {COLUMNS - 1}.0)
        thing: vec4 = tt_texel(u_decor, int(bent + 0.5), {DECOR_H - 1} - int(up + 0.5))
        glyph: int = int(thing.w * 255.0 + 0.5)
        light: float = clamp(0.62 + 0.13 * (level - u_mean), 0.3, 1.0)
        ground: vec3 = water
        if up < 0.5:
            ground = mix(water, vec3(0.62, 0.52, 0.34) * light, 0.6)
        back: vec4 = vec4(ground.x, ground.y, ground.z, 1.0)
        if glyph > 0:
            ink: vec3 = mix(vec3(thing.x, thing.y, thing.z) * light, water, 0.25)
            return (vec4(ink.x, ink.y, ink.z, 1.0), back, glyph)
        return (back, back, u_space)
    return (sea, sea, u_space)
"""


def bar(value: float, width: int) -> str:
    """A meter from 0 to 1, with a last block cut by eighths."""
    eighths = round(min(1.0, max(0.0, value)) * width * 8)
    text = "█" * (eighths // 8) + EIGHTHS[eighths % 8]
    return text[:width].ljust(width)


class Water:
    """Heights of the water around its mean level, one per column."""

    def __init__(self, width: int) -> None:
        self.width = width
        self.height = [0.0] * width
        self.speed = [0.0] * width

    def step(self, seconds: float, push=None) -> None:
        """The wave equation: each column is pulled by its two neighbors.

        ``push`` is an acceleration for each column.
        """
        pull, calm = WAVE_SPEED**2 * seconds, VISCOSITY * seconds
        keep = 1.0 - DAMPING * seconds
        h, v = self.height, self.speed
        # The walls send the waves back: the column beyond a wall is the same one.
        hl, hr = [h[0], *h[:-1]], [*h[1:], h[-1]]
        vl, vr = [v[0], *v[:-1]], [*v[1:], v[-1]]
        v = [
            (s + pull * (a + b - 2.0 * c) + calm * (d + e - 2.0 * s)) * keep
            for s, a, b, c, d, e in zip(v, hl, hr, h, vl, vr)
        ]
        if push:
            v = [s + p * seconds for s, p in zip(v, push)]
        h = [c + s * seconds for c, s in zip(h, v)]
        lost = sum(h) / self.width  # no water comes in or goes out
        self.height, self.speed = [c - lost for c in h], v

    def hit(self, x: float, size: float, spread: float = 3.6) -> None:
        """Dig a hole with raised sides."""
        for i in range(self.width):
            d = ((i - x) / spread) ** 2
            if d < 24.0:
                self.height[i] -= size * (1.0 - d) * exp(-d / 2.0)

    def stir(self, x: float, across: float, down: float) -> None:
        """Push the water around ``x``, by a move of the mouse in cells."""
        for i in range(self.width):
            d = (i - x) / 4.0
            if abs(d) < 4.0:
                self.speed[i] += (across * d * 5.0 - down * 7.0) * exp(-d * d)

    def at(self, x: float) -> float:
        return self.height[min(self.width - 1, max(0, round(x)))]

    def energy(self) -> float:
        slopes = [b - a for a, b in zip(self.height, self.height[1:])]
        moving = sum(map(mul, self.speed, self.speed)) / WAVE_SPEED**2
        return (sum(map(mul, slopes, slopes)) + moving) / self.width


class TideTank(TT3DViewStandAlone):
    def initialize(self) -> None:
        # One world unit is one cell; the square is larger than any terminal.
        self.camera.set_character_factor(1.0)
        self.camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
        self.camera.set_zoom_2D(2.0)

        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        self.random = Random(11)
        self.heights = self.rc.texture_buffer.add_texture(
            COLUMNS, 1, bytes(COLUMNS * 4), False, False, "nearest"
        )
        self.tank_mat = self.add_tank_shader()
        self.rc.append_root(
            TT2DUnitSquare(
                transform=glm.scale(glm.vec3(4000.0, 4000.0, 1.0)),
                material_id=self.tank_mat,
                centered=True,
            )
        )
        self.w = self.h = 0
        self.water = Water(1)
        self.steps = 0  # fixed steps done, or skipped, since the start
        self.time = 0.0  # time of the water: it stops with the space bar
        self.frozen = self.full_blocks = False
        self.wind_on = self.tide_on = False
        self.wind = self.tide = 0.0  # they come and go slowly
        self.stones: list[list[float]] = []  # x, row, speed, sunk (0 or 1)
        self.drops: list[list[float]] = []  # x, row, speed across, speed down
        self.boat_x = self.boat_speed = 0.0
        self.boat_level = self.boat_lean = 0.0
        self.stir_from: tuple[int, int] | None = None
        self.quiet = IDLE  # seconds since the last use of the mouse
        self.next_stone = 0.1

    def add_tank_shader(self) -> int:
        values = {
            "u_heights": self.heights,
            "u_decor": self.add_decor(),
            "u_space": find_glyph_indices_py(" "),
            "u_bar": find_glyph_indices_py("▁"),
        }
        types = {name: int for name in values}
        types |= {"u_blocks": int, "u_dusk": float, "u_mean": float}
        types |= {"tt_Resolution": glm.vec2}
        bytecode, regs = all_passes_compilation(TANK_SRC, "tank", types)
        for name, value in values.items():
            regs.set_variable(name, value)
        return self.rc.material_buffer.add_shader(
            materials.ShaderPy(
                bytecode,
                register_seed=regs.get_register_list(),
                ssa_json=regs.ssa_json(),
            )
        )

    def add_decor(self) -> int:
        """Weeds, pebbles and sand: color, and the glyph in alpha."""
        rng = self.random
        cells = [[(0, 0, 0, 0)] * COLUMNS for _ in range(DECOR_H)]

        def stamp(lines: list[str], x: int, row: int, color) -> None:
            for r, line in enumerate(lines, row):
                for c, char in enumerate(line, x):
                    if char != " " and c < COLUMNS:
                        cells[r][c] = (*color, find_glyph_indices_py(char))

        for x in range(COLUMNS):
            stamp([rng.choice(".,.:  ")], x, DECOR_H - 1, (240, 214, 150))
        x = 3
        while x < COLUMNS:
            if rng.random() < 0.6:
                lines = rng.choice(WEEDS)
                green = (rng.randint(60, 120), rng.randint(190, 240), 110)
                stamp(lines, x, DECOR_H - 1 - len(lines), green)
            else:
                gray = rng.randint(150, 220)
                stamp([rng.choice(PEBBLES)], x, DECOR_H - 2, (gray, gray, gray))
            x += rng.randint(5, 14)
        texels = [cell for row in cells for cell in row]
        return self.rc.texture_buffer.add_texture(
            COLUMNS, DECOR_H, texels, False, False, "nearest"
        )

    # Rows go down on the screen and heights go up: these two convert.
    def level(self, x: float) -> float:
        """Rows of water at a column, from the bottom of the tank."""
        return self.mean() + self.water.at(x)

    def surface_row(self, x: float) -> float:
        return self.h - 1 - self.level(x)

    def mean(self) -> float:
        rise = sin(self.time * tau / TIDE_TIME) * self.tide
        return self.h * (0.52 + 0.13 * rise)

    def measure(self) -> None:
        if (self.w, self.h) == (self.rc.width, self.rc.height):
            return
        old, old_w, old_h = self.water, self.w, self.h
        self.w, self.h = self.rc.width, self.rc.height
        self.water = Water(min(COLUMNS, self.w))
        if not old_w:
            self.boat_x = self.w * 0.36
            return
        # Another size: the same waves, stretched.
        part = old.width / self.water.width
        columns = [int(i * part) for i in range(self.water.width)]
        self.water.height = [old.height[i] for i in columns]
        self.water.speed = [old.speed[i] for i in columns]
        self.boat_x *= self.w / old_w
        for thing in self.stones + self.drops:
            thing[0] *= self.w / old_w
            thing[1] *= self.h / old_h

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseDown):
            self.quiet = 0.0
            if event.y < self.surface_row(event.x) - 1.0:
                self.drop_stone(event.x, event.y)
            else:
                self.stir_from = (event.x, event.y)
                self.water.stir(event.x, 0.0, 1.0)
        elif isinstance(event, events.MouseUp):
            self.stir_from = None
        elif isinstance(event, events.MouseMove) and self.stir_from:
            self.quiet = 0.0
            x, y = self.stir_from
            across, down = event.x - x, event.y - y
            self.water.stir(event.x, max(-4, min(4, across)), max(-2, min(2, down)))
            self.stir_from = (event.x, event.y)
        elif isinstance(event, events.Key):
            if event.key == "w":
                self.wind_on = not self.wind_on
            elif event.key == "t":
                self.tide_on = not self.tide_on
            elif event.key == "b":
                self.full_blocks = not self.full_blocks
            elif event.key == "space":
                self.frozen = not self.frozen

    def drop_stone(self, x: float, row: float) -> None:
        self.stones = [*self.stones[-11:], [float(x), float(row), 0.0, 0.0]]

    def advance(self) -> None:
        """One fixed step of everything."""
        self.time += STEP
        self.quiet += STEP
        self.wind += (self.wind_on - self.wind) * STEP * 0.8
        self.tide += (self.tide_on - self.tide) * STEP * 0.5
        self.next_stone -= STEP
        if self.quiet > IDLE and self.next_stone <= 0.0:
            self.next_stone = AUTO_EVERY
            self.drop_stone(self.random.uniform(0.08, 0.92) * self.w, 0.0)

        push = None
        if self.wind > 0.01:
            # A pressure that travels with the waves it makes.
            k = tau / WIND_WAVE
            force = WIND_FORCE * self.wind * self.gust()
            at = WAVE_SPEED * self.time
            push = [force * sin(k * (i - at)) for i in range(self.water.width)]
        for _ in range(SUB_STEPS):
            self.water.step(STEP / SUB_STEPS, push)
        self.move_stones()
        self.move_drops()
        self.move_boat()

    def gust(self) -> float:
        return 0.75 + 0.25 * sin(self.time * 0.9) * sin(self.time * 0.37 + 1.0)

    def move_stones(self) -> None:
        for stone in self.stones:
            x, row, speed, sunk = stone
            if sunk:
                stone[1] = min(self.h - 2.0, row + 7.0 * STEP)
                stone[0] = x + sin(row * 1.3 + x) * 2.0 * STEP
                continue
            stone[2] = speed + GRAVITY * STEP
            stone[1] = row + stone[2] * STEP
            if stone[1] >= self.surface_row(x):
                stone[3] = 1.0
                self.splash(x, stone[2])

    def splash(self, x: float, speed: float) -> None:
        self.water.hit(x, min(8.0, speed * 0.115))
        for _ in range(2 + int(speed / 5.0)):
            across = self.random.uniform(-11.0, 11.0)
            up = self.random.uniform(0.35, 0.75) * speed
            self.drops.append([x, self.surface_row(x) - 1.0, across, -up])

    def move_drops(self) -> None:
        for drop in self.drops:
            drop[3] += GRAVITY * STEP
            drop[0] += drop[2] * STEP
            drop[1] += drop[3] * STEP
        # Drops that fall back are gone; so are those out of the sides.
        self.drops = [
            drop
            for drop in self.drops
            if 0 <= drop[0] < self.w and drop[1] < self.surface_row(drop[0])
        ]

    def move_boat(self) -> None:
        half = len(BOAT[0]) // 2
        around = [self.water.at(self.boat_x + d) for d in range(-half, half + 1)]
        left, right = sum(around[:half]) / half, sum(around[-half:]) / half
        slope = (right - left) / (half + 1)
        # It slides down the waves, and the wind pushes it.
        force = -slope * 34.0 + self.wind * 5.0 - self.boat_speed * 0.7
        self.boat_speed += force * STEP
        self.boat_x += self.boat_speed * STEP
        low, high = half + 1.0, max(half + 1.0, self.w - half - 2.0)
        if not low <= self.boat_x <= high:
            self.boat_x = min(high, max(low, self.boat_x))
            self.boat_speed *= -0.5
        # It follows the water with a little delay.
        self.boat_level += (sum(around) / len(around) - self.boat_level) * 0.45
        self.boat_lean += (slope - self.boat_lean) * 0.35

    def update_step(self, delta_time: float) -> None:
        self.measure()
        wanted = int(self.time_since_start() / STEP)
        self.steps = max(self.steps, wanted - MAX_STEPS)
        while self.steps < wanted:
            self.steps += 1
            if not self.frozen:
                self.advance()

    def before_render_step(self) -> None:
        # 8 bits per channel: the sky is one long gradient.
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(8, 8, 8)
        self.rc.drawing_buffer.set_bit_size_back(8, 8, 8)
        self.write_heights()
        values = {
            "u_blocks": int(self.full_blocks),
            "u_dusk": 0.5 - 0.5 * sin(self.time * tau / 90.0 + 0.9),
            "u_mean": self.mean(),
        }
        for name, value in values.items():
            self.rc.material_buffer.set_shader_uniform(self.tank_mat, name, value)

    def write_heights(self) -> None:
        mean, h = self.mean(), self.water.height
        texels = bytearray(COLUMNS * 4)
        for i, (a, c, b) in enumerate(zip([h[0], *h], h, [*h[1:], h[-1]])):
            level = min(self.h - 1.0, max(1.0, mean + c))
            slope = (b - a) * 0.5
            texels[i * 4 : i * 4 + 4] = bytes(
                (
                    int(level),
                    int(level % 1.0 * 255.0),
                    min(255, int(abs(slope) * 400.0)),
                    min(255, max(0, int((slope + 2.0) * 63.75 + 0.5))),
                )
            )
        self.rc.texture_buffer.update_texture(self.heights, texels)

    def post_render_step(self) -> None:
        """Everything made of text, over the finished picture."""
        text = self.rc.drawing_buffer.draw_text
        for i in range(3):
            speed = 5.0 + 1.7 * i
            x = (self.time * speed + i * 47.0) % (self.w + 30.0) - 10.0
            row = self.h * (0.10 + 0.07 * i) + sin(self.time * 0.7 + i * 2.0) * 1.5
            flap = int(self.time * (3.0 + i) + i) % len(GULLS)
            text(round(row), round(x), GULLS[flap], (250, 250, 255), None, True)
        for x, row, _, sunk in self.stones:
            color = (150, 150, 160) if sunk else (54, 50, 60)
            text(round(row), round(x), "o" if sunk else "O", color)
            if sunk and row < self.h - 2.0:  # bubbles behind it
                for back in (2, 4, 5):
                    if row - back > self.surface_row(x) + 1.0:
                        text(round(row) - back, round(x + sin(row + back)), ".")
        for x, row, _, speed in self.drops:
            text(round(row), round(x), "'" if speed < 0.0 else ".", (240, 250, 255))
        self.draw_boat(text)
        self.draw_meters(text)

    def draw_boat(self, text) -> None:
        # The hull goes one row into the water.
        top = int(self.h - 1 - self.mean() - self.boat_level) - len(BOAT) + 1
        left = round(self.boat_x) - len(BOAT[0]) // 2
        drawing = BOAT
        if abs(self.boat_lean) > LEAN:
            drawing = BOAT_CLIMBS if self.boat_lean > 0.0 else BOAT_DIVES
        for r, line in enumerate(drawing):
            for c, char in enumerate(line):
                if char != " ":
                    text(top + r, left + c, char.replace(".", " "), INK, PAPER)

    def draw_meters(self, text) -> None:
        row, width = self.h - 1, max(4, min(24, self.w // 6))
        text(row, 0, " " * self.w, (0, 0, 0), (12, 18, 34))
        x = 2
        wind = self.wind * self.gust()
        waves = (self.water.energy() * 5.0) ** 0.5
        for name, value, color in (
            ("waves", waves, (110, 214, 226)),
            ("wind", wind, (240, 190, 120)),
        ):
            text(row, x, name, (150, 164, 190), None)
            x += len(name) + 1
            text(row, x, bar(value, width), color, (34, 44, 70))
            x += width + 3
        if self.tide_on:
            text(row, x, "tide", (150, 164, 190), None)
        if self.frozen:
            text(row, x + 6, "stopped", (240, 190, 120), None)


class TideTankApp(App):
    TITLE = "tt3de tide tank"
    SUB_TITLE = (
        "click: stone · drag: stir · w: wind · t: tide · b: blocks · space: stop"
    )

    def compose(self) -> ComposeResult:
        yield Header()
        yield TideTank()


if __name__ == "__main__":
    app = TideTankApp()
    app._disable_tooltips = True
    app.run()
