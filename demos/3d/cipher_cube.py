# -*- coding: utf-8 -*-
"""Cipher cube: a playable Rubik's cube whose stickers are small ASCII pictures.

- **u d l r f b**: turn a face clockwise, as you see the cube now; with **shift**,
  counter-clockwise;
- **drag** or **arrows**: orbit the cube;
- **1 2 3**: shuffle with 3, 6 or 20 turns; **s**: shuffle again;
- **z**: undo; **h**: hint, one turn of the solution; **x**: watch it solve itself.

The clock starts with your first turn. Left alone, the cube shuffles and solves itself.

How it works: the 26 pieces share one material. An atlas texture holds the art of the
six stickers (color in rgb, glyph in alpha), and the UVs of each face point to its tile.
A piece is an integer position and an integer rotation: a turn is animated with floats,
then applied with integers, so nothing drifts. The solver replays the history backwards.

Run:
    uv run python demos/3d/cipher_cube.py

Expected performance (``scripts/dev_demo_bench.py``, release build, Apple silicon):
median 0.62 ms and p99 0.80 ms per frame at 120x40, 1.13 ms and 1.36 ms at 200x56.
The budget is a p99 of 2 ms at 120x40.
"""

from __future__ import annotations

from collections import deque
from math import atan, cos, pi, sin, tan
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
from tt3de.tt_3dnodes import TT3DNode, TT3DPolygon
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

DEMO_TAGS = ("game", "interactive", "ttsl", "glyphs", "textures", "text")

# --- Shaders -------------------------------------------------------------------------

STICKER_SRC = """
def sticker(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    n: vec3 = -normalize(tt_Normal)
    l: float = 0.55 + 0.55 * max(dot(n, vec3(-0.35, 0.65, -0.67)), 0.0)
    # Position in the tile, and distance to its border: black plastic, round corners.
    f: vec2 = abs(vec2(fract(tt_TexCoord0.x * 7.0), tt_TexCoord0.y) - vec2(0.5, 0.5))
    if max(f.x, f.y) > 0.43 or f.x + f.y > 0.80 or tt_TexCoord0.x > 0.8572:
        e: float = 0.10 + 0.10 * l
        return (vec4(e * 1.5, e * 1.5, e * 1.9, 1.0), vec4(e * 0.6, e * 0.6, e * 0.8, 1.0), u_plastic)
    s: vec4 = tt_texture(u_atlas, tt_TexCoord0)
    c: vec3 = mix(vec3(s.x, s.y, s.z) * l, vec3(1.0, 1.0, 1.0), u_flash)
    b: vec3 = c * 0.46
    c = mix(c, vec3(1.0, 1.0, 1.0), 0.22)
    return (vec4(c.x, c.y, c.z, 1.0), vec4(b.x, b.y, b.z, 1.0), int(s.w * 255.0 + 0.5))
"""

BACKDROP_SRC = """
def backdrop(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    # Every cell shows a cipher letter that changes from time to time.
    h: float = fract(sin(dot(tt_FragCoord, vec2(12.9898, 78.233))) * 43758.547)
    turn: float = floor(tt_Time * 0.4 + h * 7.0)
    g: float = fract(sin(dot(vec2(h * 91.7, turn), vec2(39.346, 11.135))) * 24634.63)
    d: vec2 = vec2((tt_FragCoord.x - tt_Resolution.x * 0.5) * 0.5, tt_FragCoord.y - tt_Resolution.y * 0.5)
    ring: float = clamp(1.0 - abs(length(d) - u_ring.x) * 0.3, 0.0, 1.0) * u_ring.y
    k: float = 0.10 + 0.12 * g + ring * 0.6
    glyph: int = int(tt_texel(u_cipher, int(g * 40.0), 0).w * 255.0 + 0.5)
    if h > 0.35 + ring:
        glyph = u_space
    back: vec4 = vec4(0.008, 0.012, 0.03, 1.0)
    return (vec4(k * 0.35, k * 0.8, k, 1.0), back, glyph)
"""

CIPHER = "ABCDEFGHJKLMNPQRSTUVWXYZ0123456789+=<>?%"  # 40 characters

# --- Cube ----------------------------------------------------------------------------

# Seen from the start camera: x to the right, y up, z away from the eye.
# Outward normal, direction of the art to the right, color, art. A face differs from the
# others by its color and by its characters.
FACES = {
    "R": (
        (1, 0, 0),
        (0, 0, 1),
        (255, 62, 72),
        ["♥♥  ♥♥", "♥♥♥♥♥♥", " ♥♥♥♥ ", "  ♥♥  "],
    ),
    "L": (
        (-1, 0, 0),
        (0, 0, -1),
        (255, 145, 35),
        ["╲    ╱", " ╲╲╱╱ ", " ╱╱╲╲ ", "╱    ╲"],
    ),
    "U": (
        (0, 1, 0),
        (1, 0, 0),
        (255, 225, 60),
        ["  ♦♦  ", "♦♦  ♦♦", "♦♦  ♦♦", "  ♦♦  "],
    ),
    "D": (
        (0, -1, 0),
        (1, 0, 0),
        (75, 150, 255),
        ["~~  ~~", "  ~~  ", "~~  ~~", "  ~~  "],
    ),
    "F": (
        (0, 0, -1),
        (1, 0, 0),
        (240, 240, 250),
        ["▓▓▓▓▓▓", "▓░░░░▓", "▓░░░░▓", "▓▓▓▓▓▓"],
    ),
    "B": (
        (0, 0, 1),
        (-1, 0, 0),
        (60, 225, 115),
        ["# ## #", "######", "# ## #", "######"],
    ),
}
TILE_W, TILE_H, TILES = 10, 6, 7  # the last tile is the plastic of the hidden sides
OPPOSITE = {"R": "L", "L": "R", "U": "D", "D": "U", "F": "B", "B": "F"}
SIZE = 0.985  # side of a piece; they are 1 apart

Move = tuple[str, int]  # face, and quarter turns clockwise: 1, -1 or 2


def rounded(m: glm.mat3) -> glm.mat3:
    return glm.mat3(*(glm.vec3(*(round(x) for x in column)) for column in m))


def quarter(face: str, turns: float) -> glm.mat4:
    """A turn of ``face``. Clockwise from outside, as the engine is left-handed."""
    return glm.rotate(turns * pi / 2, glm.vec3(FACES[face][0]))


class Cube:
    """State of the 26 pieces: where each one is, and how it is rotated."""

    def __init__(self) -> None:
        axis = (-1, 0, 1)
        self.home = [
            glm.vec3(x, y, z) for x in axis for y in axis for z in axis if x or y or z
        ]
        self.reset()

    def reset(self) -> None:
        self.at = [glm.vec3(p) for p in self.home]
        self.rotation = [glm.mat3(1) for _ in self.home]

    def layer(self, face: str) -> list[int]:
        """Pieces that a turn of ``face`` moves."""
        normal = glm.vec3(FACES[face][0])
        return [i for i, p in enumerate(self.at) if glm.dot(p, normal) > 0.5]

    def turn(self, move: Move) -> None:
        face, turns = move
        # Rounded to integers: however many turns, no error adds up.
        m = rounded(glm.mat3(quarter(face, turns)))
        for i in self.layer(face):
            self.at[i] = glm.vec3(*(round(x) for x in m * self.at[i]))
            self.rotation[i] = rounded(m * self.rotation[i])

    def solved(self) -> bool:
        # A center can only spin in place: its rotation does not count.
        return all(
            at == home and (glm.dot(home, home) < 1.5 or rotation == glm.mat3(1))
            for at, home, rotation in zip(self.at, self.home, self.rotation)
        )


def simplify(moves: list[Move]) -> list[Move]:
    """Merge turns of the same face: ``U U'`` is nothing, ``U U U`` is ``U'``."""
    out: list[Move] = []
    for face, turns in moves:
        k = len(out) - 1
        # Turns of opposite faces can be swapped: look behind them.
        if k >= 1 and out[k][0] == OPPOSITE[face] and out[k - 1][0] == face:
            k -= 1
        if k >= 0 and out[k][0] == face:
            turns = (out.pop(k)[1] + turns) % 4
            if turns:
                out.insert(k, (face, {1: 1, 2: 2, 3: -1}[turns]))
        else:
            out.append((face, turns))
    return out


def solution(history: list[Move]) -> list[Move]:
    inverse = {1: -1, -1: 1, 2: 2}
    return [(face, inverse[turns]) for face, turns in reversed(simplify(history))]


def shuffle_moves(rng: Random, count: int) -> list[Move]:
    """Random turns that never cancel or merge."""
    moves: list[Move] = []
    while len(moves) < count:
        moves.append((rng.choice("RLUDFB"), rng.choice((1, -1))))
        moves = simplify(moves)
    return moves


def atlas_pixels() -> list[tuple[int, int, int, int]]:
    """The tiles side by side: each art with a margin, on its sticker color."""
    pixels = []
    for row in range(TILE_H):
        for _, _, color, art in FACES.values():
            line = f"  {art[row - 1]}  " if 1 <= row <= 4 else " " * TILE_W
            pixels += [(*color, find_glyph_indices_py(c)) for c in line]
        pixels += [(20, 20, 26, find_glyph_indices_py(" "))] * TILE_W
    return pixels


def piece_mesh(home: glm.vec3) -> TT3DPolygon:
    """A small cube, stickers outside and plastic inside."""
    mesh = TT3DPolygon()
    for k, (normal, right, _, _) in enumerate(FACES.values()):
        n, r = glm.vec3(normal), glm.vec3(right)
        up = glm.cross(r, n)  # left-handed space, seen from outside
        tile = k if glm.dot(home, n) > 0.5 else TILES - 1
        first = len(mesh.vertex_list)
        uv = []
        for a, b in ((-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)):
            p = (n * 0.5 + r * a + up * b) * SIZE
            mesh.vertex_list.append(Point3D(p.x, p.y, p.z))
            uv.append(Point2D((tile + 0.5 + a * 0.999) / TILES, 0.5 - b))
        for a, b, c in ((0, 1, 2), (0, 2, 3)):
            mesh.triangles.append((first + a, first + b, first + c))
            mesh.uvmap.append((uv[a], uv[b], uv[c]))
    return mesh


# --- View ----------------------------------------------------------------------------

LEVELS = (3, 6, 20)  # shuffle turns
TURN_TIME = 0.18
QUEUE = 4  # turns that can wait for the end of an animation
IDLE = 20.0
BURST = 2.6  # seconds of the victory
FOV = glm.radians(40.0)  # vertical
START_VIEW = (0.6, 0.5)  # yaw and pitch of the cube
WHITE, GREY, GOLD = (240, 240, 245), (130, 130, 150), (255, 225, 120)
GREEN, CYAN = (110, 255, 140), (120, 220, 255)


def clock_text(seconds: float | None) -> str:
    if seconds is None:
        return "--:--"
    return f"{int(seconds) // 60:02}:{int(seconds) % 60:02}"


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


class CipherCube(TT3DViewStandAlone):
    BINDINGS = [
        # One entry in the footer for the six faces.
        Binding("u", "turn('U', 1)", "Turn (shift: back)", key_display="u d l r f b"),
        *[Binding(f, f"turn('{f.upper()}', 1)", show=False) for f in "dlrfb"],
        *[Binding(f, f"turn('{f}', -1)", show=False) for f in "UDLRFB"],
        Binding("s", "shuffle", "Shuffle"),
        *[
            Binding(
                str(k + 1), f"shuffle({k})", "Level", show=k == 0, key_display="1-3"
            )
            for k in range(len(LEVELS))
        ],
        Binding("z", "undo", "Undo"),
        Binding("h", "hint", "Hint"),
        Binding("x", "solve", "Solve"),
        Binding("left", "orbit(-1, 0)", show=False),
        Binding("right", "orbit(1, 0)", show=False),
        Binding("up", "orbit(0, -1)", show=False),
        Binding("down", "orbit(0, 1)", show=False),
    ]

    def compose(self) -> ComposeResult:
        yield GameFooter(show_command_palette=False)

    def initialize(self) -> None:
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        space = find_glyph_indices_py(" ")
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), space)
        textures = self.rc.texture_buffer
        size = (TILE_W * TILES, TILE_H)
        atlas = textures.add_texture(*size, atlas_pixels(), False, False, "nearest")
        self.sticker = self.add_shader(
            *(STICKER_SRC, "sticker"),
            u_atlas=atlas,
            u_flash=0.0,
            u_plastic=find_glyph_indices_py("."),
        )
        self.backdrop = self.add_shader(
            *(BACKDROP_SRC, "backdrop"),
            u_ring=glm.vec2(0),
            u_cipher=textures.add_text_texture([CIPHER]),
            u_space=space,
        )

        # The pieces hang from one node: orbiting changes only its transform.
        self.cube = Cube()
        self.root = TT3DNode()
        self.pieces = [piece_mesh(home) for home in self.cube.home]
        for piece in self.pieces:
            piece.material_id = self.sticker
            self.root.add_child(piece)
        self.rc.append_root(self.root)
        wall = Prefab3D.unitary_square()
        wall.material_id = self.backdrop
        wall.local_transform = glm.translate(glm.vec3(-60, -40, 30)) * glm.scale(
            glm.vec3(120, 80, 1)
        )
        self.rc.append_root(wall)
        self.camera.move_at(glm.vec3(0, 0, -8.2))
        self.camera.point_at(glm.vec3(0))
        self.view_size = (0, 0)

        self.yaw, self.pitch = START_VIEW
        self.yaw_goal, self.pitch_goal = START_VIEW
        self.dragging = False
        self.last_input = 0.0
        self.ring_at = -10.0  # moment of the last turn, for the ring of the backdrop

        # Turns waiting to be played: the move, and its duration.
        self.queue: deque[tuple[Move, float]] = deque()
        self.turning: tuple[Move, float, list[int]] | None = None
        self.progress = 0.0
        self.history: list[Move] = []  # everything asked since the cube was solved
        self.player: list[Move] = []  # the part of it that the player can undo
        self.level = 0
        self.best: list[float | None] = [None] * len(LEVELS)
        self.start_time: float | None = None
        self.final_time = 0.0
        self.turns = 0
        self.helped = False
        self.burst_at: float | None = None

        # The scene opens on a solve in progress.
        self.rng = Random(5)
        self.state = "attract"
        self.attract_solve(now=True)
        self.place_pieces()

    def add_shader(self, src: str, entry: str, **uniforms) -> int:
        types = {name: type(value) for name, value in uniforms.items()}
        if "tt_Resolution" in src:
            types["tt_Resolution"] = glm.vec2
        bytecode, regs = all_passes_compilation(
            src, entry, {GLOBAL_VAR_TT_TIME: float, **types}
        )
        for name, value in uniforms.items():
            regs.set_variable(name, value)
        registers = regs.var_name_to_registers
        extra = {}
        if "tt_Resolution" in registers:
            extra["resolution_v2_reg"] = registers["tt_Resolution"][1]
        shader = materials.ShaderPy(
            bytecode,
            default_glyph=0,
            time_f32_reg=registers[GLOBAL_VAR_TT_TIME][1],
            register_seed=regs.get_register_list(),
            ssa_json=regs.ssa_json(),
            **extra,
        )
        return self.rc.material_buffer.add_shader(shader)

    # --- States: attract, shuffling, play, solving, burst -----------------------------

    def attract_solve(self, now: bool = False) -> None:
        """Shuffle, at once or animated, then solve."""
        moves = shuffle_moves(self.rng, 13)
        self.cube.reset()
        self.history = []
        if now:
            for move in moves:
                self.cube.turn(move)
        else:
            self.queue.extend((move, 0.12) for move in moves)
        self.queue.extend((move, 0.34) for move in solution(moves))

    def wake(self) -> None:
        """Note an input. The first one takes the cube over from attract mode."""
        self.last_input = self.time_since_start()
        if self.state == "attract":
            self.action_shuffle()

    def ask(self, move: Move, duration: float) -> None:
        self.queue.append((move, duration))
        self.history.append(move)

    def action_shuffle(self, level: int | None = None) -> None:
        self.last_input = self.time_since_start()
        if level is not None:
            self.level = level
        self.rng.seed(int(self.last_input * 1000))
        self.queue.clear()
        self.turning, self.burst_at = None, None
        self.cube.reset()
        self.history, self.player = [], []
        self.state = "shuffling"
        self.start_time, self.turns, self.helped = None, 0, False
        for move in shuffle_moves(self.rng, LEVELS[self.level]):
            self.ask(move, 0.13)
        self.place_pieces()

    def action_turn(self, face: str, turns: int) -> None:
        if self.state == "attract":
            return self.wake()
        self.last_input = self.time_since_start()
        if self.state != "play" or len(self.queue) >= QUEUE:
            return
        move = (self.seen_face(face), turns)
        self.ask(move, TURN_TIME)
        self.player.append(move)
        self.count_turn()

    def count_turn(self) -> None:
        self.turns += 1
        if self.start_time is None:
            self.start_time = self.time_since_start()

    def action_undo(self) -> None:
        self.wake()
        if self.state == "play" and self.player and len(self.queue) < QUEUE:
            face, turns = self.player.pop()
            self.ask((face, -turns), TURN_TIME)
            self.count_turn()

    def action_hint(self) -> None:
        self.wake()
        moves = solution(self.history)
        if self.state == "play" and moves and len(self.queue) < QUEUE:
            self.helped = True
            self.ask(moves[0], 0.3)
            self.player.append(moves[0])
            self.count_turn()

    def action_solve(self) -> None:
        self.wake()
        moves = solution(self.history)
        if self.state == "play" and moves:
            self.state, self.helped = "solving", True
            for i, move in enumerate(moves):  # faster and faster
                self.ask(move, max(0.09, 0.34 - 0.03 * i))

    def action_orbit(self, x: int, y: int) -> None:
        self.wake()
        self.orbit(x * pi / 8, y * pi / 8)

    def orbit(self, yaw: float, pitch: float) -> None:
        self.yaw_goal -= yaw
        self.pitch_goal = min(1.45, max(-1.45, self.pitch_goal + pitch))

    def seen_face(self, letter: str) -> str:
        """The face of the cube that is now in the place of ``letter`` on the screen."""
        view = glm.mat3(self.orbit_matrix(self.yaw_goal, self.pitch_goal))
        normals = {name: view * glm.vec3(face[0]) for name, face in FACES.items()}
        up = max(normals, key=lambda name: normals[name].y)
        sides = [name for name in FACES if name not in (up, OPPOSITE[up])]
        front = min(sides, key=lambda name: normals[name].z)
        right_normal = glm.cross(glm.vec3(FACES[front][0]), glm.vec3(FACES[up][0]))
        right = next(n for n in sides if glm.vec3(FACES[n][0]) == right_normal)
        seen = {"U": up, "F": front, "R": right}
        seen.update({OPPOSITE[k]: OPPOSITE[name] for k, name in list(seen.items())})
        return seen[letter]

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseDown):
            self.wake()
            self.dragging = True
            self.capture_mouse()
        elif isinstance(event, events.MouseUp):
            self.dragging = False
            self.release_mouse()
        elif isinstance(event, events.MouseMove) and self.dragging:
            self.last_input = self.time_since_start()
            self.orbit(event.delta_x * 0.035, event.delta_y * 0.07)

    # --- Frame ------------------------------------------------------------------------

    def orbit_matrix(self, yaw: float, pitch: float) -> glm.mat4:
        return glm.rotate(-pitch, glm.vec3(1, 0, 0)) * glm.rotate(
            yaw, glm.vec3(0, 1, 0)
        )

    def update_step(self, delta_time: float) -> None:
        t = self.time_since_start()
        self.fit_camera()
        if self.state != "attract" and t - self.last_input > IDLE:
            self.queue.clear()
            self.turning, self.burst_at = None, None
            self.state = "attract"
            self.attract_solve(now=True)
            self.place_pieces()
        if self.state == "attract":
            self.yaw_goal = START_VIEW[0] + 0.35 * t
            self.pitch_goal = START_VIEW[1] + 0.25 * sin(t * 0.7)
        ease = min(1.0, delta_time * 12.0)
        self.yaw += (self.yaw_goal - self.yaw) * ease
        self.pitch += (self.pitch_goal - self.pitch) * ease
        self.root.set_local_transform(self.orbit_matrix(self.yaw, self.pitch))

        if self.burst_at is not None:
            self.play_burst(t - self.burst_at)
        else:
            self.play_turns(delta_time)

        ring = (t - self.ring_at) * 34.0  # rows from the center
        self.set_uniform(
            self.backdrop, "u_ring", glm.vec2(6 + ring, max(0, 1 - ring / 40))
        )

    def play_turns(self, delta_time: float) -> None:
        """Advance the turn in progress; the time left over goes to the next one."""
        while delta_time > 0 and (self.turning or self.queue):
            if self.turning is None:
                move, duration = self.queue.popleft()
                if self.state == "play":  # catch up with a fast player
                    duration /= 1 + len(self.queue)
                self.turning = (move, duration, self.cube.layer(move[0]))
                self.progress, self.ring_at = 0.0, self.time_since_start()
            move, duration, layer = self.turning
            step = min(delta_time, (1.0 - self.progress) * duration)
            self.progress += step / duration
            delta_time -= step
            if self.progress < 0.999:
                eased = 1.0 - (1.0 - self.progress) ** 2
                self.place_pieces(layer, quarter(move[0], move[1] * eased))
                return
            self.cube.turn(move)
            self.turning = None
            self.place_pieces(layer)
        if not self.turning and not self.queue:
            self.turns_done()

    def turns_done(self) -> None:
        if self.state == "shuffling":
            self.state = "play"
        elif self.cube.solved():
            now = self.time_since_start()
            if self.state == "play":
                self.final_time = now - (self.start_time or now)
                best = self.best[self.level]
                if not self.helped and (best is None or self.final_time < best):
                    self.best[self.level] = self.final_time
            if self.state == "attract" or self.history:
                self.burst_at, self.history = now, []
                self.player.clear()
                if self.state != "attract":
                    self.state = "won"

    def place_pieces(self, moving=None, turn: glm.mat4 = glm.mat4(1)) -> None:
        """Move the pieces to their place; only those of ``moving`` when it is given."""
        cube = self.cube
        for i in range(len(self.pieces)) if moving is None else moving:
            at = glm.translate(cube.at[i]) * glm.mat4(cube.rotation[i])
            self.pieces[i].set_local_transform(turn * at)

    def play_burst(self, age: float) -> None:
        """The pieces fly apart, orbit the center, and snap back."""
        if age >= BURST:
            self.burst_at = None
            self.set_uniform(self.sticker, "u_flash", 0.0)
            self.place_pieces()
            if self.state == "attract":
                self.attract_solve()
            return
        k = age / BURST
        out = sin(pi * min(1.0, k * 1.08)) ** 0.7 if k < 0.92 else 0.0
        self.set_uniform(self.sticker, "u_flash", max(0.0, 0.8 - age * 2.2))
        for i, home in enumerate(self.cube.home):
            axis = glm.normalize(glm.vec3(cos(i * 2.4), 1.0, sin(i * 1.7)))
            swirl = glm.rotate(out * out * 2.2, glm.vec3(0, 1, 0))
            away = glm.translate(home * (1.0 + out * (0.75 + 0.35 * sin(i * 5.1))))
            # A small tumble: the stickers stay outside.
            turned = glm.rotate(0.9 * out * sin(age * 3 + i), axis)
            turned = turned * glm.scale(glm.vec3(1 - 0.25 * out))
            pose = swirl * away * turned * glm.mat4(self.cube.rotation[i])
            self.pieces[i].set_local_transform(pose)

    def fit_camera(self) -> None:
        """Keep the whole cube in view, for any shape of the terminal."""
        w, h = max(self.size.width, 3), max(self.size.height, 3)
        if (w, h) == self.view_size:
            return
        self.view_size = (w, h)
        aspect = w / (h * self.camera.character_factor)
        vertical = 2.0 * atan(tan(FOV / 2) * max(1.0, 1.0 / aspect))
        # The camera divides its angle by the aspect ratio.
        self.camera.set_projectioninfo(
            fov_radians=vertical * aspect, dist_min=0.2, dist_max=60.0
        )

    def set_uniform(self, material: int, name: str, value) -> None:
        self.rc.material_buffer.set_shader_uniform(material, name, value)

    def before_render_step(self) -> None:
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(6, 6, 6)
        self.rc.drawing_buffer.set_bit_size_back(6, 6, 6)
        self.rc.material_buffer.set_shader_time(self.backdrop, self.time_since_start())

    def post_render_step(self) -> None:
        # From row 1: the frame rate bar of the launcher covers row 0.
        if self.state == "attract":
            self.write(1, ("CIPHER CUBE", GOLD))
            self.write(2, ("press a key: shuffle 3 turns, then solve it", GREY))
            return
        now = self.time_since_start()
        elapsed = 0.0 if self.start_time is None else now - self.start_time
        if self.state == "won":
            elapsed = self.final_time
        self.write(
            1,
            *(("LEVEL ", GREY), (f"{LEVELS[self.level]} turns", CYAN)),
            *(("  TURNS ", GREY), (f"{self.turns}", WHITE)),
            *(("  TIME ", GREY), (clock_text(elapsed), WHITE)),
            *(("  BEST ", GREY), (clock_text(self.best[self.level]), GOLD)),
        )
        if self.state == "won":
            by = "with help" if self.helped else f"in {self.final_time:.1f} s"
            self.write(2, (f"SOLVED {by}!  s: again  1-3: level", GREEN))
        elif self.state == "shuffling":
            self.write(2, ("shuffling...", GREY))
        elif self.state == "play" and self.start_time is None:
            self.write(2, ("your turn: drag to look around, h for a hint", GREY))

    def write(self, row: int, *parts) -> None:
        """Write ``(text, color)`` parts one after the other."""
        column = 1
        for text, color in parts:
            self.rc.draw_text(row, column, text, color, (2, 3, 8))
            column += len(text)


class CipherCubeApp(App):
    TITLE = "tt3de cipher cube"
    SUB_TITLE = "u d l r f b: turn · drag: orbit · x: solve"

    def compose(self) -> ComposeResult:
        yield Header()
        yield CipherCube()


if __name__ == "__main__":
    app = CipherCubeApp()
    app._disable_tooltips = True
    app.run()
