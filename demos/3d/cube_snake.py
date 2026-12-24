# -*- coding: utf-8 -*-
"""Cube snake: the board is a small cube planet. Go over an edge, and the world rolls.

- **left / right**: turn, as seen from the snake;
- **up**: dash, a few double steps for one segment;
- **p**: pause, the mouse then turns the planet;
- **v**: view, near or far; **r**: restart.

Six faces of 12 x 12 tiles and no border: only the snake itself and the rocks are deadly.
A star is worth five fruits and lets you go through everything for six seconds, water is
slow, and a hole leads to its twin on another face. The arrow at the top points to the
fruit.

How it works: the whole board is one texture of 72 x 12 texels, the six faces side by
side, and the shader looks up the drawing of each tile in an atlas. Moving the snake is
one ``update_texture``: the number of things on the board costs nothing. Edges have no
special case: a tile is a point in 3D, a direction is a vector, and going over an edge
exchanges the direction and the normal of the face.

Run:
    uv run python demos/3d/cube_snake.py

Expected performance (``scripts/dev_demo_bench.py``, release build, Apple silicon):
median 0.69 ms and p99 1.05 ms per frame at 120x40, 1.20 ms and 1.70 ms at 200x56.
The budget is a p99 of 2 ms at 120x40.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Collection
from functools import cache
from math import atan, pi, sin, tan
from random import Random

from pyglm import glm
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import Footer, Header

from tt3de.points import Point2D, Point3D
from tt3de.prefab3d import Prefab3D
from tt3de.textual_standalone import TT3DViewStandAlone
from tt3de.tt3de import find_glyph_indices_py, materials  # type: ignore[reportMissingImports]
from tt3de.tt_3dnodes import TT3DPolygon
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

DEMO_TAGS = ("game", "interactive", "ttsl", "glyphs", "textures", "text")

# --- The planet: tiles, faces, and the way over an edge ------------------------------

N = 12
FACES = 6
Vec = tuple[int, int, int]
Tile = tuple[int, int, int]  # face, column, row

# Normal of each face, and its axis to the right; the axis up follows from them.
NORMALS: tuple[Vec, ...] = (
    *((0, 0, -1), (1, 0, 0), (0, 0, 1)),
    *((-1, 0, 0), (0, 1, 0), (0, -1, 0)),
)
RIGHTS: tuple[Vec, ...] = (
    *((1, 0, 0), (0, 0, 1), (-1, 0, 0)),
    *((0, 0, -1), (1, 0, 0), (1, 0, 0)),
)


def cross(a: Vec, b: Vec) -> Vec:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def dot(a: Vec, b: Vec) -> int:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def minus(a: Vec) -> Vec:
    return (-a[0], -a[1], -a[2])


UPS = tuple(cross(minus(n), r) for n, r in zip(NORMALS, RIGHTS))


def point_of(tile: Tile) -> Vec:
    """Middle of a tile, in half tiles from the middle of the cube."""
    face, column, row = tile
    a, b = 2 * column - N + 1, 2 * row - N + 1
    n, r, u = NORMALS[face], RIGHTS[face], UPS[face]
    return tuple(N * n[i] + a * r[i] + b * u[i] for i in range(3))  # type: ignore


def forward(tile: Tile, way: Vec) -> tuple[Tile, Vec]:
    """The next tile in a direction, and the direction there."""
    normal = NORMALS[tile[0]]
    here = point_of(tile)
    there = tuple(p + 2 * d for p, d in zip(here, way))
    if abs(dot(there, way)) > N:  # type: ignore
        # Over the edge: half a tile along each of the two faces.
        there = tuple(p + d - n for p, d, n in zip(here, way, normal))
        normal, way = way, minus(normal)
    face = NORMALS.index(normal)
    column = (dot(there, RIGHTS[face]) + N - 1) // 2  # type: ignore
    row = (dot(there, UPS[face]) + N - 1) // 2  # type: ignore
    return (face, column, row), way


# --- Rules ---------------------------------------------------------------------------

GROUND, FRUIT, STAR, WATER, ROCK, HOLE = 0, 6, 7, 8, 9, 10
BODY = 11  # one drawing for each axis of the body, then the heads
HEAD = 14
EMPTY = {GROUND, WATER}
START_LENGTH = 6
STAR_TIME, DASH_STEPS = 6.0, 5
SPEED, FASTER, TOP_SPEED = 5.5, 0.14, 11.0  # tiles per second


class Planet:
    """The rules, without any drawing. ``events`` tells what happened."""

    def __init__(self, seed: int, length: int = START_LENGTH) -> None:
        self.rng = Random(seed)
        self.tiles: dict[Tile, int] = {}
        self.twins: dict[Tile, Tile] = {}
        self.head: Tile = (0, 3, 5)
        self.way: Vec = RIGHTS[0]
        self.body: deque[tuple[Tile, Vec]] = deque([(self.head, self.way)])
        self.to_grow = length - 1
        self.fruits = 0
        self.turns: deque[int] = deque(maxlen=2)
        self.star = 0.0  # seconds left without collisions
        self.dash = 0
        self.wait = 0.0  # until the next step
        self.dead = False
        self.events: list[str] = []
        self.furnish()
        self.fruit = self.new_fruit()

    def furnish(self) -> None:
        rng = self.rng
        for face in range(FACES):
            if face % 2:
                # A pond.
                x, y = rng.randrange(1, 8), rng.randrange(1, 8)
                for i in range(12):
                    if i not in (0, 3, 8, 11):
                        self.tiles[face, x + i % 4, y + i // 4] = WATER
            for _ in range(4 if face else 2):
                self.tiles[self.free_tile(face)] = ROCK
        for a, b in ((0, 2), (4, 5)):
            first, second = self.free_tile(a), self.free_tile(b)
            self.tiles[first] = self.tiles[second] = HOLE
            self.twins[first], self.twins[second] = second, first
        self.tiles[self.free_tile(3)] = STAR

    def free_tile(self, face: int) -> Tile:
        """A tile with nothing on it nor around it, not on the first steps."""
        while True:
            x, y = self.rng.randrange(1, N - 1), self.rng.randrange(1, N - 1)
            around = [(face, x + i, y + j) for i in (-1, 0, 1) for j in (-1, 0, 1)]
            busy = {tile for tile, _ in self.body}
            if any(tile in self.tiles or tile in busy for tile in around):
                continue
            if face == 0 and abs(y - 5) < 2:
                continue
            return face, x, y

    def new_fruit(self) -> Tile:
        face = self.rng.choice([f for f in range(FACES) if f != self.head[0]])
        tile = self.free_tile(face)
        self.tiles[tile] = FRUIT
        return tile

    @property
    def speed(self) -> float:
        speed = min(TOP_SPEED, SPEED + FASTER * self.fruits)
        if self.dash:
            return speed * 2.2
        return speed * (0.55 if self.tiles.get(self.head) == WATER else 1.0)

    def turned(self, side: int) -> Vec:
        """The direction after a turn to the right (1) or to the left (-1)."""
        right = cross(NORMALS[self.head[0]], self.way)
        return right if side > 0 else minus(right)

    def turn(self, side: int) -> None:
        self.turns.append(side)

    def start_dash(self) -> bool:
        if self.dash or len(self.body) <= 3 or self.dead:
            return False
        self.dash = DASH_STEPS
        self.body.pop()
        return True

    def next_step(self, way: Vec) -> tuple[Tile, Vec]:
        """Where a step leads, holes included."""
        tile, way = forward(self.head, way)
        if tile in self.twins:
            # Out of the other hole, along an axis of its face.
            tile = self.twins[tile]
            normal = NORMALS[tile[0]]
            if dot(way, normal):
                way = UPS[tile[0]]
            tile, way = forward(tile, way)
        return tile, way

    def deadly(self, tile: Tile) -> bool:
        if self.star > 0:
            return False
        # The tail leaves its tile during the step.
        body = list(self.body)[: None if self.to_grow else -1]
        return self.tiles.get(tile) == ROCK or any(tile == part for part, _ in body)

    def advance(self, dt: float) -> None:
        """Time goes by: as many steps as it takes."""
        if self.dead:
            return
        self.star = max(0.0, self.star - dt)
        self.wait -= dt
        while self.wait <= 0 and not self.dead:
            self.step()
            self.wait += 1 / self.speed

    def step(self) -> None:
        if self.turns:
            self.way = self.turned(self.turns.popleft())
        tile, way = self.next_step(self.way)
        if self.deadly(tile):
            self.dead = True
            self.events.append("dead")
            return
        self.dash = max(0, self.dash - 1)
        self.head, self.way = tile, way
        self.body.appendleft((tile, way))
        if self.to_grow:
            self.to_grow -= 1
        else:
            self.body.pop()
        found = self.tiles.get(tile, GROUND)
        if found == FRUIT:
            del self.tiles[tile]
            self.to_grow += 1
            self.fruits += 1
            self.fruit = self.new_fruit()
            self.events.append("fruit")
        elif found == STAR:
            del self.tiles[tile]
            self.to_grow += 5
            self.star = STAR_TIME
            self.tiles[self.free_tile(self.rng.randrange(1, FACES))] = STAR
            self.events.append("star")

    # --- Autopilot --------------------------------------------------------------------

    def think(self) -> None:
        """Turn towards the fruit, along the shortest way that is not deadly."""
        if self.turns:
            return
        closed = {tile for tile, _ in self.body}
        closed.update(t for t, kind in self.tiles.items() if kind in (ROCK, HOLE))
        sides: dict[Tile, int] = {}
        for side in (0, 1, -1):
            tile = self.next_step(self.turned(side) if side else self.way)[0]
            if tile not in closed:
                sides.setdefault(tile, side)
        if not sides:
            return
        # From the fruit to one of the next tiles; failing that, where there is room.
        best = flood(self.fruit, closed, sides)[0]
        if best is None:
            best = max(sides, key=lambda tile: flood(tile, closed, (), 120)[1])
        if sides[best]:
            self.turn(sides[best])


def flood(
    start: Tile, closed: set[Tile], goals: Collection[Tile], limit: int = 864
) -> tuple[Tile | None, int]:
    """Spread from a tile: the first goal reached, and how many tiles were seen."""
    near = neighbours()
    seen, edge = {start}, [start]
    if start in goals:
        return start, 1
    while edge and len(seen) < limit:
        further = []
        for tile in edge:
            for other in near[tile]:
                if other not in seen and other not in closed:
                    if other in goals:
                        return other, len(seen)
                    seen.add(other)
                    further.append(other)
        edge = further
    return None, len(seen)


@cache
def neighbours() -> dict[Tile, tuple[Tile, ...]]:
    """The four tiles around each tile."""
    return {
        (face, x, y): tuple(forward((face, x, y), way)[0] for way in AXES[face])
        for face in range(FACES)
        for x in range(N)
        for y in range(N)
    }


AXES = tuple((right, up, minus(right), minus(up)) for right, up in zip(RIGHTS, UPS))

# --- Drawings ------------------------------------------------------------------------

TILE_W, TILE_H = 6, 3
GREEN, YELLOW = (110, 255, 130), (255, 250, 140)
# Two drawings of the head for each direction on the face, then the ground of each face.
ART: list[tuple[tuple[str, str, str], tuple[int, int, int]]] = [
    (("  .   ", "      ", "    . "), (80, 190, 110)),
    (("      ", " ,  , ", "      "), (225, 175, 90)),
    ((" :    ", "      ", "   :  "), (90, 165, 240)),
    (("   '  ", "      ", " '    "), (235, 120, 150)),
    (("      ", "  *   ", "      "), (170, 205, 235)),
    (("  _   ", "      ", "   _  "), (180, 130, 235)),
    (("▟█▙▟█▙", "▜████▛", "  ▜▛  "), (255, 70, 95)),
    (("  ▟▙  ", "▀████▀", " ▟▀▀▙ "), (255, 220, 70)),
    (("~~  ~~", " ~~~~ ", "~~  ~~"), (110, 190, 255)),
    (("▟####▙", "######", "▜####▛"), (190, 180, 175)),
    ((" ▄██▄ ", "██◘◘██", " ▀██▀ "), (150, 95, 255)),
    (("██████", "▓▒▓▒▓▒", "██████"), GREEN),  # along the columns
    (("█▓██▓█", "█▒██▒█", "█▓██▓█"), GREEN),  # along the rows
    (("▟████▙", "█▓▒▒▓█", "▜████▛"), GREEN),  # in a corner
    (("████▙ ", "██ o█►", "████▛ "), YELLOW),  # head to the right, up, left, down
    ((" ▟██▙ ", "█o██o█", "██████"), YELLOW),
    ((" ▟████", "◄█o ██", " ▜████"), YELLOW),
    (("██████", "█o██o█", " ▜██▛ "), YELLOW),
]

WORLD_SRC = """
def world(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    st: vec4 = tt_texture(u_state, tt_TexCoord0)
    kind: float = floor(st.x * 255.0 + 0.5)
    cell: vec2 = vec2(tt_TexCoord0.x * 72.0, tt_TexCoord0.y * 12.0)
    f: vec2 = fract(cell)
    s: vec4 = tt_texture(u_atlas, vec2((kind + f.x) / u_kinds, f.y))
    ground: vec4 = tt_texture(u_atlas, vec2((floor(cell.x / 12.0) + 0.5) / u_kinds, 0.5))
    n: vec3 = -normalize(tt_Normal)
    # The front face gets the full light, whatever side of the planet it is.
    l: float = 0.55 + 0.50 * max(dot(n, normalize(vec3(-0.30, 0.45, -0.85))), 0.0)
    checker: float = 0.36 + 0.07 * fract((floor(cell.x) + floor(cell.y)) * 0.5) * 2.0
    b: vec3 = vec3(st.z, st.z, st.z) + vec3(ground.x, ground.y, ground.z) * checker
    c: vec3 = vec3(s.x, s.y, s.z)
    k: float = 0.75
    if kind > 5.5:
        # Things: the brightness is in the green channel of the board.
        k = st.y * 1.35
        b = c * (0.38 * k)
    if kind > 10.5 and u_star > 0.0:
        # With a star, the snake goes through all the colors.
        w: float = tt_Time * 9.0 + st.y * 20.0
        c = vec3(0.6 + 0.4 * sin(w), 0.6 + 0.4 * sin(w + 2.1), 0.6 + 0.4 * sin(w + 4.2))
        b = c * 0.4
    k = k * l
    front: vec4 = vec4(c.x * k, c.y * k, c.z * k, 1.0)
    return (front, vec4(b.x * l, b.y * l, b.z * l, 1.0), int(s.w * 255.0 + 0.5))
"""

SPACE_SRC = """
def space(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    # A nebula that turns with the planet, and stars.
    p: vec2 = vec2(tt_FragCoord.x * 0.035 + u_turn.x, tt_FragCoord.y * 0.07 + u_turn.y)
    n: float = sin(p.x * 1.7 + sin(p.y * 2.3) * 1.4) * sin(p.y * 1.9 + sin(p.x * 1.1) * 1.7)
    m: float = clamp(n * 0.5 + 0.35, 0.0, 1.0)
    back: vec4 = vec4(0.02 + 0.10 * m * m, 0.02 + 0.03 * m, 0.05 + 0.15 * m, 1.0)
    h: float = fract(sin(dot(floor(tt_FragCoord), vec2(12.9898, 78.233))) * 43758.547)
    if h > 0.988:
        t: float = 0.5 + 0.4 * sin(tt_Time * 2.0 + h * 900.0)
        return (vec4(t, t, t, 1.0), back, u_dot)
    return (back, back, u_blank)
"""

MOON_SRC = """
def moon(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    n: vec3 = -normalize(tt_Normal)
    l: float = 0.12 + 0.88 * max(dot(n, normalize(vec3(-0.6, 0.5, -0.6))), 0.0)
    s: vec4 = tt_texture(u_ramp, vec2(clamp(l, 0.0, 0.99), 0.5))
    front: vec4 = vec4(l, l * 0.95, l * 0.8, 1.0)
    return (front, vec4(l * 0.4, l * 0.38, l * 0.33, 1.0), int(s.w * 255.0 + 0.5))
"""

# --- View ----------------------------------------------------------------------------

FOV = glm.radians(50)
NEAR, FAR = 3.8, 5.2  # distance of the camera
TILT = glm.radians(13)
IDLE = 20.0
WHITE, GREY, GOLD, RED = (
    (240, 240, 245),
    (150, 150, 175),
    (255, 225, 120),
    (255, 95, 95),
)
BACK = (8, 7, 20)  # behind the texts
COMPASS = "►╱▲╲◄╱▼╲"


class GameFooter(Footer):
    """Footer that keeps its mouse events: the scene below must not see them."""

    def on_mouse_down(self, event: events.MouseDown) -> None:
        event.stop()

    def on_mouse_up(self, event: events.MouseUp) -> None:
        event.stop()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        event.stop()

    def on_click(self, event: events.Click) -> None:
        event.stop()


class CubeSnake(TT3DViewStandAlone):
    BINDINGS = [
        Binding("left", "turn(-1)", "Turn left"),
        Binding("right", "turn(1)", "Turn right"),
        Binding("up", "dash", "Dash"),
        Binding("p", "pause", "Pause"),
        Binding("v", "view", "View"),
        Binding("r", "restart", "Restart"),
    ]

    def compose(self) -> ComposeResult:
        yield GameFooter(show_command_palette=False)

    def initialize(self) -> None:
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        blank = find_glyph_indices_py(" ")
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), blank)
        textures = self.rc.texture_buffer
        self.board = textures.add_texture(
            *(N * FACES, N, bytes(N * N * FACES * 4), False, False, "nearest")
        )
        pixels = [
            (*color, find_glyph_indices_py(rows[r][c]))
            for r in range(TILE_H)
            for rows, color in ART
            for c in range(TILE_W)
        ]
        atlas = textures.add_texture(
            *(TILE_W * len(ART), TILE_H, pixels, False, False, "nearest")
        )
        self.world = self.add_shader(
            *(WORLD_SRC, "world"),
            u_state=self.board,
            u_atlas=atlas,
            u_kinds=float(len(ART)),
            u_star=0.0,
        )
        self.space = self.add_shader(
            *(SPACE_SRC, "space"),
            u_turn=glm.vec2(0),
            u_dot=find_glyph_indices_py("."),
            u_blank=blank,
        )
        ramp = textures.add_text_texture([" .:-=+*#%@"])
        moon = self.add_shader(MOON_SRC, "moon", u_ramp=ramp)
        self.cube = self.add(cube_mesh(), self.world)
        self.moon = self.add(Prefab3D.latlong_uv_sphere(0.22, 6, 10), moon)
        wall = self.add(Prefab3D.unitary_square(), self.space)
        size = glm.scale(glm.vec3(160, 100, 1))
        wall.local_transform = glm.translate(glm.vec3(-80, -50, 25)) * size

        neighbours()  # once, before the first frame
        self.view_size = (0, 0)
        self.rng = Random(4)
        self.best = 0
        self.last_input = 0.0
        self.far = False
        self.distance = FAR
        self.new_game(auto=True)

    def new_game(self, auto: bool) -> None:
        self.auto = auto
        self.paused = False
        length = 16 if auto else START_LENGTH
        self.planet = Planet(self.rng.randrange(10**6), length)
        self.dead_at = 0.0
        self.eaten_at = -10.0
        self.message, self.message_until = "", 0.0
        self.free = glm.quat(1, 0, 0, 0)  # turn given with the mouse, in a pause
        self.face, self.up = 0, UPS[0]
        self.turned = self.goal()
        self.center_of_view = glm.vec3(0)

    def add(self, shape: TT3DPolygon, material: int) -> TT3DPolygon:
        shape.material_id = material
        self.rc.append_root(shape)
        return shape

    def add_shader(self, src: str, entry: str, **uniforms) -> int:
        types = {name: type(value) for name, value in uniforms.items()}
        bytecode, regs = all_passes_compilation(
            src, entry, {GLOBAL_VAR_TT_TIME: float, **types}
        )
        for name, value in uniforms.items():
            regs.set_variable(name, value)
        shader = materials.ShaderPy(
            bytecode,
            default_glyph=0,
            time_f32_reg=regs.var_name_to_registers[GLOBAL_VAR_TT_TIME][1],
            register_seed=regs.get_register_list(),
            ssa_json=regs.ssa_json(),
        )
        return self.rc.material_buffer.add_shader(shader)

    # --- Input ------------------------------------------------------------------------

    def wake(self) -> bool:
        """Note an input. The first one only starts a game."""
        self.last_input = self.time_since_start()
        if self.auto:
            self.new_game(auto=False)
            return False
        return True

    def action_turn(self, side: int) -> None:
        if self.wake() and not self.paused:
            self.planet.turn(side)

    def action_dash(self) -> None:
        if self.wake() and not self.paused:
            self.planet.start_dash()

    def action_pause(self) -> None:
        if self.wake() and not self.planet.dead:
            self.paused = not self.paused

    def action_view(self) -> None:
        # Does not start a game: the attract mode can be watched from near.
        self.last_input = self.time_since_start()
        self.far = not self.far

    def action_restart(self) -> None:
        self.last_input = self.time_since_start()
        self.new_game(auto=False)

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseMove):
            if self.paused:
                self.last_input = self.time_since_start()
                x = event.x / max(self.size.width, 1) - 0.5
                y = event.y / max(self.size.height, 1) - 0.5
                self.free = glm.angleAxis(-x * 2 * pi, glm.vec3(0, 1, 0))
                self.free = glm.angleAxis(-y * pi, glm.vec3(1, 0, 0)) * self.free
        elif isinstance(event, events.MouseDown):
            self.wake()

    # --- Frame ------------------------------------------------------------------------

    def update_step(self, delta_time: float) -> None:
        t, planet = self.time_since_start(), self.planet
        if not self.auto and t - self.last_input > IDLE and not self.moving:
            self.new_game(auto=True)
        elif planet.dead and self.auto and t - self.dead_at > 2.5:
            self.new_game(auto=True)
        if not self.paused:
            if self.auto and planet.wait <= delta_time:
                planet.think()
            planet.advance(min(delta_time, 0.2))
            self.show_events(t)
        self.paint()
        self.move_view(delta_time, t)

    @property
    def moving(self) -> bool:
        """A long straight walk needs no key: this is not an idle player."""
        return not self.paused and not self.planet.dead

    def show_events(self, t: float) -> None:
        for name in self.planet.events:
            if name == "fruit":
                self.eaten_at = t
            elif name == "star":
                self.eaten_at = t
                self.message, self.message_until = "NOTHING CAN STOP YOU", t + 1.5
            elif name == "dead":
                self.dead_at = t
                if not self.auto:
                    self.best = max(self.best, len(self.planet.body))
        self.planet.events.clear()

    def paint(self) -> None:
        """Write the whole board in its texture: drawing, brightness, flash."""
        planet, t = self.planet, self.time_since_start()
        board = bytearray(self.empty_board)
        for (face, x, y), kind in planet.tiles.items():
            at = ((N - 1 - y) * N * FACES + face * N + x) * 4
            board[at] = kind
            shine = 205
            if kind in (FRUIT, STAR):
                shine = 200 + int(50 * sin(t * 6))
            elif kind == WATER:
                shine = 220 + int(30 * sin(t * 2 + x + y))
            board[at + 1] = shine
        body = list(planet.body)
        count = len(body)
        wave = (t - self.eaten_at) * 30  # runs along the body after a fruit
        dead = planet.dead and int((t - self.dead_at) * 8) % 2
        for i in range(count - 1, -1, -1):
            (face, x, y), way = body[i]
            at = ((N - 1 - y) * N * FACES + face * N + x) * 4
            if i == 0:
                board[at] = HEAD + AXES[face].index(way)
            else:
                # The part in front came from here: a corner when it turned.
                came = way
                gone = self.way_out(body[i], body[i - 1])
                axis = AXES[face].index(came) % 2
                straight = gone is None or AXES[face].index(gone) % 2 == axis
                board[at] = BODY + (axis if straight else 2)
            shine = 215 - 135 * i / max(count, 14)
            if abs(i - wave) < 2.5:
                shine = 255
            board[at + 1] = 60 if dead else int(shine)
        self.rc.texture_buffer.update_texture(self.board, bytes(board))

    @staticmethod
    def way_out(part: tuple[Tile, Vec], ahead: tuple[Tile, Vec]) -> Vec | None:
        """Direction in which the snake left a tile."""
        for way in AXES[part[0][0]]:
            if forward(part[0], way)[0] == ahead[0]:
                return way
        return None  # through a hole

    empty_board = bytes(
        value
        for _ in range(N)
        for face in range(FACES)
        for _ in range(N)
        for value in (GROUND + face, 255, 0, 0)
    )

    def goal(self) -> glm.quat:
        """The turn of the planet that shows the head well: its face looks at the camera."""
        face = self.planet.head[0]
        if face != self.face:
            # Roll with the edge, then keep the sides of the new face straight.
            normal = glm.vec3(NORMALS[face])
            up = glm.vec3(self.up)
            if abs(glm.dot(normal, up)) > 0.5:
                up = -glm.vec3(NORMALS[self.face]) * glm.dot(normal, up)
            self.up = max(AXES[face], key=lambda axis: glm.dot(glm.vec3(axis), up))
            self.face = face
        # Between the middle of the face and the head: the turn starts early.
        head = glm.normalize(glm.vec3(point_of(self.planet.head)))
        # A bit ahead of the snake too, to show what is over the next edge.
        ahead = head * 1.1 + glm.vec3(self.planet.way) * 0.35
        front = glm.normalize(glm.vec3(NORMALS[face]) + ahead)
        right = glm.normalize(glm.cross(glm.vec3(self.up), front))
        up = glm.cross(front, right)
        # Rows of the rotation: right to x, up to y, front to the camera (-z).
        turn = glm.transpose(glm.mat3(-right, up, -front))
        return glm.normalize(glm.quat_cast(turn))

    def move_view(self, delta_time: float, t: float) -> None:
        w, h = max(self.size.width, 3), max(self.size.height, 3)
        self.view_size = (w, h)
        aspect = w / (h * self.camera.character_factor)
        fov = 2 * atan(tan(FOV / 2) * max(1.0, 1.0 / aspect))
        self.camera.set_projectioninfo(
            fov_radians=fov * aspect, dist_min=0.2, dist_max=60
        )
        wanted = FAR if self.far else NEAR
        self.distance += (wanted - self.distance) * min(1.0, delta_time * 5)
        # About a third of a second for a new face.
        self.turned = glm.slerp(self.turned, self.goal(), min(1.0, delta_time * 7))
        lean = glm.angleAxis(-TILT, glm.normalize(glm.vec3(1, 0.75, 0)))
        turn = self.free * lean * self.turned if self.paused else lean * self.turned
        self.turn = glm.mat4_cast(turn)
        self.cube.set_local_transform(self.turn)
        # The camera slides with the head.
        head = glm.mat3(self.turn) * glm.vec3(point_of(self.planet.head)) / N
        aim = glm.vec3(head.x, head.y, 0) * (0.15 if self.far or self.paused else 0.55)
        self.center_of_view = self.center_of_view + (aim - self.center_of_view) * min(
            1.0, delta_time * 4
        )
        self.camera.move_at(self.center_of_view - glm.vec3(0, 0, self.distance))
        self.camera.point_at(self.center_of_view)
        orbit = glm.rotate(-t * 0.25, glm.vec3(0.3, 1, 0.1))
        self.moon.set_local_transform(orbit * glm.translate(glm.vec3(2.5, 0.35, 0)))
        front = glm.transpose(glm.mat3(self.turn)) * glm.vec3(0, 0, -1)
        materials_ = self.rc.material_buffer
        materials_.set_shader_uniform(
            self.space, "u_turn", glm.vec2(front.x * 1.5 + front.z, front.y * 1.5)
        )
        materials_.set_shader_uniform(self.world, "u_star", self.planet.star)

    def before_render_step(self) -> None:
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(6, 6, 6)
        self.rc.drawing_buffer.set_bit_size_back(6, 6, 6)
        for material in (self.world, self.space):
            self.rc.material_buffer.set_shader_time(material, self.time_since_start())

    def on_screen(self, tile: Tile) -> tuple[float, float, bool]:
        """Column and row of a tile, and whether its face looks at the camera."""
        place = self.turn * glm.vec4(glm.vec3(point_of(tile)) / N, 1)
        clip = self.camera.perspective_matrix * self.camera.view_matrix_3D() * place
        normal = glm.mat3(self.turn) * glm.vec3(NORMALS[tile[0]])
        w, h = self.view_size
        eye = self.center_of_view - glm.vec3(0, 0, self.distance)
        seen = glm.dot(normal, glm.vec3(place) - eye) < 0
        return (clip.x / clip.w + 1) * w / 2, (1 - clip.y / clip.w) * h / 2, seen

    def compass(self) -> str:
        """Arrow from the head to the fruit, as seen on the screen."""
        head = glm.mat3(self.turn) * glm.vec3(point_of(self.planet.head))
        fruit = glm.mat3(self.turn) * glm.vec3(point_of(self.planet.fruit))
        way = glm.vec2(fruit.x - head.x, fruit.y - head.y)
        angle = glm.atan(way.y, way.x)
        return COMPASS[round(angle / (pi / 4)) % 8]

    def post_render_step(self) -> None:
        # From row 1: the frame rate bar of the launcher covers row 0.
        t, planet, h = self.time_since_start(), self.planet, self.view_size[1]
        if self.auto:
            self.write(1, ("CUBE SNAKE  ", GOLD), ("press a key to play", WHITE))
            return
        behind = not self.on_screen(planet.fruit)[2]
        self.write(
            1,
            (f"LENGTH {len(planet.body)}  ", GOLD),
            ("♥ ", RED),
            (self.compass(), WHITE),
            (" other side  " if behind else "  ", GREY),
            (f"BEST {self.best}  ", GREY),
            (f"★ {planet.star:.0f}" if planet.star else "", GOLD),
        )
        if planet.dead:
            self.center(h // 2 - 1, "GAME OVER", RED)
            self.center(
                h // 2 + 1, f"length {len(planet.body)}   best {self.best}", WHITE
            )
            self.center(h // 2 + 2, "r: play again", GREY)
        elif self.paused:
            self.center(h - 4, "PAUSE   mouse: look around", GOLD)
        elif t < self.message_until:
            self.center(3, self.message, GOLD)

    def center(self, row: int, text: str, color) -> None:
        column = (self.view_size[0] - len(text)) // 2 - 1
        self.rc.draw_text(row, max(0, column), f" {text} ", color, BACK)

    def write(self, row: int, *parts) -> None:
        """Write ``(text, color)`` parts one after the other."""
        column = 1
        for text, color in parts:
            if text:
                self.rc.draw_text(row, column, text, color, BACK)
            column += len(text)


def cube_mesh() -> TT3DPolygon:
    """Six quads; the UVs of each one are its part of the board."""
    mesh = TT3DPolygon()
    for face in range(FACES):
        n, r, u = (glm.vec3(v[face]) for v in (NORMALS, RIGHTS, UPS))
        for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            mesh.vertex_list.append(Point3D(*(n + r * a + u * b)))
        u0, u1, first = face / FACES, (face + 1) / FACES, face * 4
        uv = [Point2D(*p) for p in ((u0, 1), (u1, 1), (u1, 0), (u0, 0))]
        for a, b, c in ((0, 1, 2), (0, 2, 3)):
            mesh.triangles.append((first + a, first + b, first + c))
            mesh.uvmap.append((uv[a], uv[b], uv[c]))
    return mesh


class CubeSnakeApp(App):
    TITLE = "tt3de cube snake"
    SUB_TITLE = "left / right: turn · up: dash · p: pause"

    def compose(self) -> ComposeResult:
        yield Header()
        yield CubeSnake()


if __name__ == "__main__":
    app = CubeSnakeApp()
    app._disable_tooltips = True
    app.run()
