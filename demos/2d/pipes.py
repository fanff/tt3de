# -*- coding: utf-8 -*-
"""Pipes: they grow, turn and fill the screen, like the old screensaver.

- **g**: next character set (ASCII, light, heavy, rounded);
- **p**: water running in the pipes, or not;
- **scroll**: speed; below zero the pipes shrink back;
- **space**: other pipes now.

Python never says which piece to draw. It only writes, for each cell, which pipe owns it
and when it is born. The TTSL shader looks at the four neighbors of the cell: it is
joined to those of the same pipe that are born just before or just after it. The four
answers make a number from 0 to 15, and a *junction table* gives the glyph: a corner, a
straight, or an end piece at the head of a pipe that is still growing. No asset.

Run:
    uv run python demos/2d/pipes.py
"""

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

DEMO_TAGS = ("scene", "interactive", "ttsl", "glyphs", "textures")

# Glyph for each group of joined sides: north 1, east 2, south 4, west 8.
ASCII = " |-+||++-+-+++++"
ASCII_FULL = " H=#HH##=#=#####"
LIGHT = " ╵╶└╷│┌├╴┘─┴┐┤┬┼"
HEAVY = " ╹╺┗┃┃┏┣╸┛━┻┓┫┳╋"  # the glyph table has no heavy end going down
ROUND = " ╵╶╰╷│╭├╴╯─┴╮┤┬┼"
# Each set, with the one used where water runs.
SETS = [(ASCII, ASCII_FULL), (LIGHT, HEAVY), (HEAVY, LIGHT), (ROUND, HEAVY)]

COLORS = [
    (0.98, 0.42, 0.36),
    (1.00, 0.70, 0.28),
    (0.96, 0.90, 0.42),
    (0.44, 0.86, 0.46),
    (0.32, 0.84, 0.86),
    (0.42, 0.62, 1.00),
    (0.74, 0.52, 1.00),
    (1.00, 0.56, 0.82),
]
GRID_W, GRID_H = 256, 128  # texels of the layout; a larger view stays empty beyond

CELLS_PER_HEAD = 700  # how many pipes grow at once
TURN = 0.09  # chance to turn at each cell
FILLED = 0.82  # a layout is done when this part of the view is taken
MAX_PIPES = 255
GROWTH = 24.0  # seconds to grow a layout at normal speed
HOLD, FADE = 3.5, 1.2  # seconds
SPEED_STEP, SPEED_MAX = 0.5, 6.0

STEP = 1.0 / 24.0  # pipes grow in fixed steps, so a given time is always the same

# Layout texel: red and green = when the cell is born, blue = color, alpha = pipe.
PIPES_SRC = f"""
def pipes(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    empty: vec4 = vec4(0.015, 0.02, 0.035, 1.0)
    x: int = int(tt_FragCoord.x + 0.5)
    y: int = int(tt_FragCoord.y + 0.5)
    if x >= {GRID_W} or y >= {GRID_H}:
        return (empty, empty, u_space)
    me: vec4 = tt_texel(u_layout, x, y)
    born: int = int(me.x * 255.0 + 0.5) * 256 + int(me.y * 255.0 + 0.5)
    if me.w < 0.002 or born > u_step:
        return (empty, empty, u_space)

    # Joined to a neighbor of the same pipe, born one step before or after.
    joined: int = 0
    side: int = 1
    for i in range(4):
        other: vec4 = tt_texel(u_layout, x + u_dx[i], y + u_dy[i])
        when: int = int(other.x * 255.0 + 0.5) * 256 + int(other.y * 255.0 + 0.5)
        if abs(other.w - me.w) < 0.002 and when <= u_step:
            if when == born + 1 or when == born - 1:
                joined = joined + side
        side = side * 2

    # Water: a stretch of the pipe that moves on, drawn with the other characters.
    run: float = fract((float(born) - tt_Time * 22.0) / 46.0 + me.w * 7.7)
    row: int = u_set * 2
    light: float = 0.62
    if run < 0.17 and u_water == 1:
        row = row + 1
        light = 0.75 + 1.5 * run
    glyph: vec4 = tt_texel(u_table, joined, row)

    # The newest cells are white hot.
    hot: float = clamp(1.0 - float(u_step - born) / 14.0, 0.0, 1.0)
    rgb: vec3 = vec3(0.0, 0.0, 0.0)
    color: int = int(me.z * 255.0 + 0.5)
    for k in range({len(COLORS)}):
        if k == color:
            rgb = u_color[k]
    rgb = mix(rgb * light, vec3(1.0, 1.0, 1.0), hot) * u_fade
    back: vec3 = vec3(empty.x, empty.y, empty.z) + rgb * 0.13
    return (vec4(rgb.x, rgb.y, rgb.z, 1.0), vec4(back.x, back.y, back.z, 1.0), int(glyph.w * 255.0 + 0.5))
"""
SIDES = ((0, -1), (1, 0), (0, 1), (-1, 0))  # north, east, south, west


def lay_pipes(rng: Random, w: int, h: int) -> tuple[dict[tuple[int, int], tuple], int]:
    """Let pipes grow at random until the grid is full.

    Returns the cells as ``{(x, y): (born, color, pipe)}``, and the number of steps.
    """
    cells: dict[tuple[int, int], tuple] = {}
    heads: list[list] = []  # x, y, side, color, pipe
    free = [(x, y) for x in range(w) for y in range(h)]
    rng.shuffle(free)
    wanted = max(3, w * h // CELLS_PER_HEAD)
    pipes = step = 0

    def is_free(x: int, y: int) -> bool:
        return 0 <= x < w and 0 <= y < h and (x, y) not in cells

    while len(cells) < FILLED * w * h:
        while len(heads) < wanted and free and pipes < MAX_PIPES:
            x, y = free.pop()
            # A start with room around it: no pipe of one or two cells.
            if all(is_free(x + a, y + b) for a in (-1, 0, 1) for b in (-1, 0, 1)):
                pipes += 1
                color = rng.randrange(len(COLORS))
                heads.append([x, y, rng.randrange(4), color, pipes])
                cells[x, y] = (step, color, pipes)
        if not heads:
            break
        step += 1
        for head in heads[:]:
            x, y, side, color, pipe = head
            left, right = (side + 1) % 4, (side + 3) % 4
            turns = [left, right] if rng.random() < 0.5 else [right, left]
            order = [*turns, side] if rng.random() < TURN else [side, *turns]
            for way in order:
                a, b = x + SIDES[way][0], y + SIDES[way][1]
                if is_free(a, b):
                    head[:3] = a, b, way
                    cells[a, b] = (step, color, pipe)
                    break
            else:  # boxed in
                heads.remove(head)
    return cells, step


class Pipes(TT3DViewStandAlone):
    def initialize(self) -> None:
        # One world unit is one cell; the square is larger than any terminal.
        self.camera.set_character_factor(1.0)
        self.camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
        self.camera.set_zoom_2D(2.0)

        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        self.random = Random(5)
        self.layout_texture = self.rc.texture_buffer.add_texture(
            GRID_W, GRID_H, bytes(GRID_W * GRID_H * 4), False, False, "nearest"
        )
        self.pipes_mat = self.add_pipes_shader()
        self.rc.append_root(
            TT2DUnitSquare(
                transform=glm.scale(glm.vec3(4000.0, 4000.0, 1.0)),
                material_id=self.pipes_mat,
                centered=True,
            )
        )
        self.set = 0
        self.water = True
        self.speed = 1.0
        self.steps = 0  # fixed steps done since the start
        self.view = (0, 0)
        self.cells: dict[tuple[int, int], tuple] = {}
        self.grown = 0.0  # steps of the layout that are visible
        self.length = 1  # steps of the whole layout
        self.rest = 0.0  # seconds since it is complete

    def add_pipes_shader(self) -> int:
        table = [row for pair in SETS for row in pair]
        values = {
            "u_layout": self.layout_texture,
            "u_table": self.rc.texture_buffer.add_text_texture(table),
            "u_space": find_glyph_indices_py(" "),
        }
        types = {name: int for name in values}
        types |= {"u_step": int, "u_set": int, "u_water": int, "u_fade": float}
        types |= {"u_dx": (int, 4), "u_dy": (int, 4)}
        types |= {"u_color": (glm.vec3, len(COLORS)), GLOBAL_VAR_TT_TIME: float}
        bytecode, regs = all_passes_compilation(PIPES_SRC, "pipes", types)
        for name, value in values.items():
            regs.set_variable(name, value)
        regs.set_variable("u_dx", [dx for dx, _ in SIDES])
        regs.set_variable("u_dy", [dy for _, dy in SIDES])
        regs.set_variable("u_color", [glm.vec3(*rgb) for rgb in COLORS])
        return self.rc.material_buffer.add_shader(
            materials.ShaderPy(
                bytecode,
                register_seed=regs.get_register_list(),
                ssa_json=regs.ssa_json(),
            )
        )

    def new_layout(self) -> None:
        self.view = (self.rc.width, self.rc.height)
        w, h = min(GRID_W, self.view[0]), min(GRID_H, self.view[1])
        self.cells, self.length = lay_pipes(self.random, w, h)
        texels = bytearray(GRID_W * GRID_H * 4)
        for (x, y), (born, color, pipe) in self.cells.items():
            at = (y * GRID_W + x) * 4
            texels[at : at + 4] = bytes((born // 256, born % 256, color, pipe))
        self.rc.texture_buffer.update_texture(self.layout_texture, texels)
        self.grown = self.rest = 0.0

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseScrollUp):
            self.speed = min(SPEED_MAX, self.speed + SPEED_STEP)
        elif isinstance(event, events.MouseScrollDown):
            self.speed = max(-SPEED_MAX, self.speed - SPEED_STEP)
        elif isinstance(event, events.Key):
            if event.key == "g":
                self.set = (self.set + 1) % len(SETS)
            elif event.key == "p":
                self.water = not self.water
            elif event.key == "space":
                self.new_layout()

    def advance(self) -> None:
        """One fixed step: grow, then rest, fade, and start again."""
        self.steps += 1
        if self.rest == 0.0 or self.speed < 0.0:
            self.rest = 0.0
            self.grown += self.length / GROWTH * self.speed * STEP
            self.grown = max(0.0, self.grown)
            if self.grown >= self.length:
                self.grown = float(self.length)
                self.rest = STEP
        else:
            self.rest += STEP
            if self.rest > HOLD + FADE:
                self.new_layout()

    def update_step(self, delta_time: float) -> None:
        if self.view != (self.rc.width, self.rc.height):
            # Other pipes for the new size, as far along as the old ones.
            part, rest = self.grown / self.length, self.rest
            self.new_layout()
            self.grown, self.rest = part * self.length, rest
        wanted = int(self.time_since_start() / STEP)
        # After a jump of the clock, one cycle is enough to be somewhere.
        self.steps = max(self.steps, wanted - int(2 * GROWTH / STEP))
        while self.steps < wanted:
            self.advance()

    def before_render_step(self) -> None:
        # 6 bits per channel, for the fades.
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(6, 6, 6)
        self.rc.drawing_buffer.set_bit_size_back(6, 6, 6)
        values = {
            GLOBAL_VAR_TT_TIME: self.time_since_start() % 4600.0,
            # Time goes on when all is grown, so that the last cells cool down.
            "u_step": int(self.grown + self.rest * self.length / GROWTH),
            "u_set": self.set,
            "u_water": int(self.water),
            "u_fade": min(1.0, max(0.0, 1.0 - (self.rest - HOLD) / FADE)),
        }
        for name, value in values.items():
            self.rc.material_buffer.set_shader_uniform(self.pipes_mat, name, value)

    def post_render_step(self) -> None:
        pass


class PipesApp(App):
    TITLE = "tt3de pipes"
    SUB_TITLE = "g: characters · p: water · scroll: speed · space: other pipes"

    def compose(self) -> ComposeResult:
        yield Header()
        yield Pipes()


if __name__ == "__main__":
    app = PipesApp()
    app._disable_tooltips = True
    app.run()
