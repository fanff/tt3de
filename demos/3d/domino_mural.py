# -*- coding: utf-8 -*-
"""Domino mural: 180 dominoes. Push one, and the fallen ones reveal a picture.

- **click**: push the domino under the mouse; **space**: push the first one;
- **w**: write a word of up to six letters, it becomes the next mural;
- **n**: next picture, or next level; **g**: puzzle, or show;
- **s**: slow motion; **r**: stand them all up again, time runs backwards.

In a show, a domino takes its four neighbours along. In a puzzle, it only takes the next
one on its right, some are missing, and you have a few pushes (click a domino) and a few
spare dominoes (click a gap). Everything must fall:

- ``╳`` also pushes the domino of the row in front;
- ``▓`` is heavy: two pushes within a second;
- ``~`` is slow: half the speed.

How it works: one texture of 80 x 54 characters holds the picture and, below it, the
fronts. Each domino is a box that shows its own slice, and all share one material: a new
picture is one ``update_texture``. There is no physics engine: the angle of a domino is a
formula of its age, and only those that move get a new transform.

Run:
    uv run python demos/3d/domino_mural.py

Expected performance (``scripts/dev_demo_bench.py``, release build, Apple silicon):
median 0.77 ms and p99 1.05 ms per frame at 120x40, 1.34 ms and 1.72 ms at 200x56.
The budget is a p99 of 2 ms at 120x40.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from math import hypot, sin, tan

from pyglm import glm
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import Footer, Header

from tt3de.points import Point2D, Point3D
from tt3de.textual_standalone import TT3DViewStandAlone
from tt3de.tt3de import find_glyph_indices_py, materials  # type: ignore[reportMissingImports]
from tt3de.tt_3dnodes import TT3DPolygon
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

DEMO_TAGS = ("game", "interactive", "ttsl", "glyphs", "textures", "text")

COLS, ROWS = 20, 9
TILE_W, TILE_H = 4, 3  # characters of the picture on one domino
ART_W, ART_H = COLS * TILE_W, ROWS * TILE_H
Color = tuple[int, int, int]
Cell = tuple[int, int]  # column, row; row 0 is the far one

# --- Pictures: a function from a place to a character and a color --------------------
# x goes from -1.95 to 1.95 and y from -1 (bottom) to 1.


def fade(a: Color, b: Color, k: float) -> Color:
    k = min(1.0, max(0.0, k))
    return tuple(int(p + (q - p) * k) for p, q in zip(a, b))  # type: ignore


def inside(shape: list[tuple[float, float]], x: float, y: float) -> bool:
    """Whether a point is in a polygon."""
    found = False
    for (xa, ya), (xb, yb) in zip(shape, [*shape[1:], shape[0]]):
        if (ya > y) != (yb > y) and x < xa + (y - ya) * (xb - xa) / (yb - ya):
            found = not found
    return found


def heart(x: float, y: float) -> tuple[str, Color]:
    a, b = x * 1.05, y * 1.12 + 0.12
    f = (a * a + b * b - 0.72) ** 3 - a * a * b**3
    if f < 0:
        return "♥", fade((255, 60, 110), (255, 190, 110), (x + 1) / 2 + y * 0.2)
    return ".-:"[int(x * 20 + y * 13) % 3], fade((50, 60, 170), (60, 130, 200), -y)


def sunset(x: float, y: float) -> tuple[str, Color]:
    d = hypot(x, y - 0.05)
    if y < -0.2:
        wave = sin(y * 40) + sin(x * 9 + y * 25)
        if abs(x) < 0.5 - 0.3 * y and wave > 0:
            return "=", fade((255, 190, 80), (240, 90, 70), -y)
        return "~", fade((60, 80, 170), (25, 35, 100), -y)
    if d < 0.62:
        return "@", fade((255, 120, 70), (255, 235, 120), y + 0.25)
    if abs(y - 0.55 - 0.06 * sin(x * 7)) < 0.05 and x > 0.55:
        return "=", (255, 200, 180)
    return ":", fade((255, 110, 80), (95, 50, 150), y * 0.9 + 0.2)


KNIGHT = [
    *((-0.60, -0.95), (0.70, -0.95), (0.70, -0.74), (0.52, -0.68), (0.60, -0.2)),
    *((0.50, 0.3), (0.18, 0.7), (-0.02, 0.78), (-0.06, 0.97), (-0.24, 0.75)),
    *((-0.55, 0.38), (-0.85, 0.02), (-0.72, -0.18), (-0.48, -0.10), (-0.2, 0.05)),
    *((-0.08, 0.0), (-0.34, -0.35), (-0.45, -0.68), (-0.60, -0.74)),
]


def knight(x: float, y: float) -> tuple[str, Color]:
    if inside(KNIGHT, x, y):
        if hypot(x + 0.28, y - 0.42) < 0.09:
            return "o", (40, 30, 60)
        if y < -0.7:
            return "=", (225, 190, 120)
        return "#", fade((190, 150, 90), (255, 240, 200), y * 0.6 + 0.5 - x * 0.3)
    dark = (int((x + 4) * 2.05) + int((y + 4) * 2.0)) % 2
    return ("▒", (60, 95, 85)) if dark else (".", (120, 160, 140))


def rocket(x: float, y: float) -> tuple[str, Color]:
    # Along the flight, up to the right, and across it.
    a, b = (x + y) * 0.75, (y - x) * 0.75
    width = 0.24 * (1 - max(0.0, a - 0.25) ** 2 * 3.2)
    if -0.5 < a < 0.82 and abs(b) < width:
        if hypot(a - 0.32, b) < 0.13:
            return "O", (110, 215, 255)
        if a > 0.52:
            return "%", (255, 85, 85)
        return "#", fade((250, 250, 255), (140, 150, 190), 0.5 - b * 2)
    if -0.62 < a < -0.12 and abs(b) < 0.24 + (-0.12 - a) * 0.6:
        return "%", (235, 60, 80)
    tail = -0.5 - a
    if 0 < tail < 0.75 and abs(b) < 0.2 - tail * 0.22 + 0.03 * sin(a * 40):
        return "*", fade((255, 245, 140), (255, 80, 30), tail * 1.6)
    if (int(x * 41) * 37 + int(y * 27) * 91) % 53 == 0:
        return "+", (255, 255, 220)
    return ".", fade((60, 40, 120), (25, 30, 80), y)


def cat(x: float, y: float) -> tuple[str, Color]:
    side = abs(x)
    face = (x / 0.95) ** 2 + ((y + 0.12) / 0.72) ** 2
    ear = inside([(0.28, 0.45), (0.78, 0.95), (0.88, 0.2)], side, y)
    if hypot((side - 0.40) / 1.25, y - 0.08) < 0.17:
        pupil = abs(side - 0.40) < 0.06
        return ("█", (20, 25, 20)) if pupil else ("O", (150, 255, 110))
    if side < 0.10 and abs(y + 0.22) < 0.06:
        return "▼", (255, 130, 160)
    if abs(y + 0.38 + 0.1 * sin(side * 14)) < 0.035 and side < 0.34:
        return "~", (90, 40, 30)
    if 0.5 < side < 1.55 and abs(y + 0.25 - (side - 0.5) * 0.16 * sin(y * 25)) < 0.12:
        if int(y * 27 + 60) % 2:
            return "-", (255, 250, 235)
    if ear and inside([(0.42, 0.45), (0.72, 0.8), (0.76, 0.35)], side, y):
        return ":", (255, 150, 170)
    if ear or face < 1:
        stripe = sin(y * 22 + side * 5) > 0.35 and (side > 0.6 or y > 0.32)
        return ("%", (205, 105, 45)) if stripe else ("#", (255, 170, 80))
    return ".", fade((70, 60, 130), (120, 70, 140), y)


PICTURES: list[tuple[str, Callable[[float, float], tuple[str, Color]]]] = [
    ("a heart", heart),
    ("a sunset", sunset),
    ("a rocket", rocket),
    ("a cat", cat),
    ("a knight", knight),
]

# Letters of 5 x 7 points: one digit in base 32 for each line.
_FONT = """A ehhvhhh B uhhuhhu C ehggghe D uhhhhhu E vgguggv F vgguggg G ehgnhhf H hhhvhhh
I e44444e J 72222ic K hikokih L ggggggv M hrllhhh N hpljhhh O ehhhhhe P uhhuggg Q ehhhlid
R uhhukih S fgge11u T v444444 U hhhhhhe V hhhhha4 W hhhllla X hha4ahh Y hha4444 Z v1248gv
0 ehjlphe 1 4c4444e 2 eh168gv 3 v2421he 4 26aiv22 5 vgu11he 6 68guhhe 7 v124888 8 ehhehhe
9 ehhf12c""".split()
FONT = {
    char: [int(digit, 32) for digit in lines]
    for char, lines in zip(_FONT[::2], _FONT[1::2])
}
LETTERS = 6


def word_picture(word: str) -> list[tuple[str, Color]]:
    """A word in large letters, each one made of itself."""
    art = [
        (".-:"[(c + r) % 3], (60, 60, 130)) for r in range(ART_H) for c in range(ART_W)
    ]
    wide = min(5, (ART_W - 2) // (6 * len(word) - 1))
    left = (ART_W - wide * (6 * len(word) - 1)) // 2
    for k, char in enumerate(word):
        color = fade((255, 110, 130), (120, 230, 255), k / max(1, len(word) - 1))
        for r in range(7 * 3):
            for c in range(5 * wide):
                if FONT[char][r // 3] >> (4 - c // wide) & 1:
                    at = (r + 3) * ART_W + left + k * 6 * wide + c
                    art[at] = (char, fade(color, (255, 255, 255), 0.35 - r / 40))
    return art


def picture(
    draw: Callable[[float, float], tuple[str, Color]],
) -> list[tuple[str, Color]]:
    return [
        draw(((c + 0.5) / ART_W * 2 - 1) * 1.95, 1 - (r + 0.5) / ART_H * 2)
        for r in range(ART_H)
        for c in range(ART_W)
    ]


def texels(art: list[tuple[str, Color]]) -> bytes:
    """Four bytes for each character: its color, and its number in the place of alpha."""
    glyphs = {char: find_glyph_indices_py(char) for char, _ in art}
    return bytes(v for char, color in art for v in (*color, glyphs[char]))


# --- Rules ---------------------------------------------------------------------------

NORMAL, SPLITTER, HEAVY, SLOW = ".X#~"
GAP = "_"  # a spare domino can go there
FALL = 1 / 2.6  # seconds, for a whole fall
TOUCH = 0.11  # age at which a domino pushes its neighbour on the side
TOUCH_FRONT = 0.20  # and the one in front
PATIENCE = 1.0  # a heavy one waits that long for its second push


@dataclass
class Level:
    name: str
    rows: list[str]
    pushes: int
    spares: int
    # How it can be solved: spare dominoes, then pushes with their moment.
    # The places are those of ``rows``.
    answer: tuple[list[Cell], list[tuple[float, Cell]]]


LEVELS = [
    Level("one push", ["........"], 1, 0, ([], [(0, (0, 0))])),
    Level("mind the gap", ["....._......"], 1, 1, ([(5, 0)], [(0, (0, 0))])),
    Level(
        "three rows",
        [".........", ".........", "........."],
        3,
        0,
        ([], [(0, (0, 0)), (0, (0, 1)), (0, (0, 2))]),
    ),
    Level(
        "the zip",
        ["X.........", "X.........", "X.........", "X.........", "X........."],
        1,
        0,
        ([], [(0, (0, 0))]),
    ),
    Level(
        "stairs",
        ["....X....", "    ..X_.....", "      X..._...", "      ........"],
        1,
        2,
        ([(7, 1), (10, 2)], [(0, (0, 0))]),
    ),
    Level("the heavy one", ["....#....."], 2, 0, ([], [(0, (0, 0)), (0.4, (4, 0))])),
    Level(
        "together",
        ["......X....", "......#...."],
        2,
        0,
        ([], [(0, (0, 0)), (0, (0, 1))]),
    ),
    Level(
        "take your time",
        ["X..........X...", ".~~~~~~~~~~#..."],
        2,
        0,
        ([], [(0, (0, 0)), (2.5, (11, 1))]),
    ),
    Level(
        "the long way",
        ["...X.......X....", "   ~~_~~...#...X", "   ............#"],
        2,
        1,
        ([(5, 1)], [(0, (0, 0)), (1.4, (3, 2))]),
    ),
    Level(
        "the last one",
        [
            "X.....X........X",
            "~~~_..#X.......#",
            "       .~~.....X",
            "X_............_#",
            "X...........~~.X",
            "................",
        ],
        2,
        3,
        ([(3, 1), (1, 3), (14, 3)], [(0, (0, 0)), (1.2, (0, 3))]),
    ),
]


class Dominoes:
    """Which ones fall, and when. No drawing here."""

    def __init__(self, pieces: dict[Cell, str], all_ways: bool = True) -> None:
        self.pieces = pieces
        self.all_ways = all_ways  # a show; otherwise the rules of a puzzle
        self.time = 0.0
        self.began: dict[Cell, float] = {}  # moment when each one starts to fall
        self.waiting: list[tuple[float, Cell]] = []  # pushes to come
        self.pushed: dict[Cell, float] = {}  # first push of the heavy ones
        self.moving: set[Cell] = set()

    def duration(self, cell: Cell) -> float:
        return FALL * (2 if self.pieces[cell] == SLOW else 1)

    def neighbours(self, cell: Cell) -> list[tuple[float, Cell]]:
        """Those that a domino pushes, and after how long."""
        i, j = cell
        if self.all_ways:
            sides = [(TOUCH, (i - 1, j)), (TOUCH, (i + 1, j))]
            return [*sides, (TOUCH_FRONT, (i, j + 1)), (TOUCH_FRONT, (i, j - 1))]
        found = [(TOUCH, (i + 1, j))]
        if self.pieces[cell] == SPLITTER:
            found.append((TOUCH, (i, j + 1)))
        slow = 2 if self.pieces[cell] == SLOW else 1
        return [(delay * 1.5 * slow, near) for delay, near in found]

    def push(self, cell: Cell, at: float | None = None) -> bool:
        """One push; says whether the domino was still standing."""
        at = self.time if at is None else at
        if cell not in self.pieces or cell in self.began:
            return False
        if self.pieces[cell] == HEAVY and not self.all_ways:
            first = self.pushed.get(cell)
            self.pushed[cell] = at
            if first is None or at - first > PATIENCE:
                return True
        self.began[cell] = at
        self.moving.add(cell)
        for delay, near in self.neighbours(cell):
            if near in self.pieces and near not in self.began:
                self.waiting.append((at + delay, near))
        return True

    def step(self, dt: float) -> None:
        self.time += dt
        while due := [push for push in self.waiting if push[0] <= self.time]:
            # In order, so that the result does not depend on the frame rate.
            first = min(due)
            self.waiting.remove(first)
            self.push(first[1], first[0])

    def angle(self, cell: Cell) -> float:
        """From 0, standing, to 1, lying: faster and faster, as in a real fall."""
        if cell not in self.began:
            return 0.0
        age = (self.time - self.began[cell]) / self.duration(cell)
        return min(1.0, max(0.0, age)) ** 2

    @property
    def fallen(self) -> int:
        return len(self.began)

    @property
    def still(self) -> bool:
        return not self.waiting and not self.moving

    @property
    def done(self) -> bool:
        return self.fallen == len(self.pieces) and not self.moving


def level_corner(level: Level) -> Cell:
    """Where the first character of a level is: a level is in the middle of the table."""
    wide = max(map(len, level.rows))
    return (COLS - wide) // 2, (ROWS - len(level.rows)) // 2


def level_pieces(level: Level) -> tuple[dict[Cell, str], set[Cell]]:
    """Dominoes and gaps of a level."""
    left, top = level_corner(level)
    pieces, gaps = {}, set()
    for r, row in enumerate(level.rows):
        for c, char in enumerate(row):
            if char == GAP:
                gaps.add((left + c, top + r))
            elif char != " ":
                pieces[left + c, top + r] = char
    return pieces, gaps


# --- Shaders -------------------------------------------------------------------------

DOMINO_SRC = """
def domino(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    n: vec3 = -normalize(tt_Normal)
    s: vec4 = tt_texture(u_art, vec2(fract(tt_TexCoord0.x), tt_TexCoord0.y))
    glyph: int = int(s.w * 255.0 + 0.5)
    # Brightest on the way down: this flash makes the wave visible.
    d: float = max(dot(n, u_sun), 0.0)
    if tt_TexCoord0.y > 0.5:
        # Fronts are ivory with dark signs. The thin sides are bright on a standing
        # domino, and only a dark line between those that lie.
        l: float = 0.62
        if tt_TexCoord0.x > 1.0:
            l = 0.10 + 0.85 * d
        b: vec4 = vec4(s.x * l, s.y * l, s.z * l, 1.0)
        return (vec4(s.x * l * 0.22, s.y * l * 0.2, s.z * l * 0.25, 1.0), b, glyph)
    k: float = 0.25 + 0.95 * d * d
    c: vec3 = vec3(s.x, s.y, s.z) * k
    return (vec4(c.x, c.y, c.z, 1.0), vec4(c.x * 0.42, c.y * 0.42, c.z * 0.42, 1.0), glyph)
"""

FELT_SRC = """
def felt(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    p: vec2 = tt_TexCoord0
    h: float = fract(sin(dot(floor(p * 4.0), vec2(12.9898, 78.233))) * 43758.547)
    # A soft spot of light follows the wave.
    d: vec2 = p - u_spot
    l: float = 0.35 + 0.9 / (1.0 + dot(d, d) * 0.03)
    b: vec4 = vec4(0.02 * l, 0.10 * l, 0.085 * l, 1.0)
    if h > 0.9:
        return (vec4(0.08 * l, 0.26 * l, 0.21 * l, 1.0), b, u_dot)
    return (b, b, u_blank)
"""

# --- View ----------------------------------------------------------------------------

STEP_X, STEP_Z = 0.88, 1.0  # from one domino to the next
WIDTH, HEIGHT, THICK = 0.84, 0.96, 0.13
LYING = glm.radians(88)
FOV = glm.radians(55)
MIDDLE = glm.vec3(0, 0, (ROWS - 1) * STEP_Z / 2 - 0.4)  # of the picture
SUN = glm.normalize(glm.vec3(-0.15, 0.84, 0.52))  # where the light comes from
IDLE = 20.0
SLOW_MOTION = 0.25
WHITE, GREY, GOLD, RED = (
    (240, 240, 245),
    (150, 165, 165),
    (255, 225, 120),
    (255, 110, 100),
)
BACK = (4, 16, 14)  # behind the texts
AWAY = glm.translate(glm.vec3(0, 0, -200))
FRONTS: dict[str, tuple[Color, str]] = {
    SPLITTER: ((190, 130, 255), " ╲╱  ╱╲     "),
    HEAVY: ((200, 90, 75), "▓▓▓▓▓▓▓▓▓▓▓▓"),
    SLOW: ((90, 180, 255), "~~~~ ~~ ~~~~"),
}
IVORY = (255, 246, 220)
PIPS = ("     ••     ", "   •    •   ", "•  •    •  •", "•  • •• •  •")


def place(cell: Cell) -> glm.vec3:
    """Middle of the foot of a domino, on the side where it falls."""
    i, j = cell
    return glm.vec3((i - (COLS - 1) / 2) * STEP_X, 0, (ROWS - 1 - j) * STEP_Z)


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


class DominoMural(TT3DViewStandAlone):
    BINDINGS = [
        Binding("space", "topple", "Push"),
        Binding("w", "write", "Write a word"),
        Binding("n", "next", "Next"),
        Binding("g", "puzzle", "Puzzle"),
        Binding("s", "slow", "Slow motion"),
        Binding("r", "again", "Stand up"),
    ]

    def __init__(self, *args, **kwargs) -> None:
        sizes = {"vertex_buffer_size": 8192, "uv_buffer_size": 4096}
        super().__init__(*args, transform_buffer_size=256, **sizes, **kwargs)

    def compose(self) -> ComposeResult:
        yield GameFooter(show_command_palette=False)

    def initialize(self) -> None:
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        blank = find_glyph_indices_py(" ")
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), blank)
        self.art = self.rc.texture_buffer.add_texture(
            *(ART_W, 2 * ART_H, bytes(ART_W * 2 * ART_H * 4), False, False, "nearest")
        )
        self.ivory = material = self.add_shader(
            DOMINO_SRC, "domino", u_art=self.art, u_sun=glm.vec3(0)
        )
        self.shapes = {
            (i, j): self.add(domino_mesh(i, j), material)
            for j in range(ROWS)
            for i in range(COLS)
        }
        self.felt = self.add_shader(
            *(FELT_SRC, "felt"),
            u_spot=glm.vec2(0),
            u_dot=find_glyph_indices_py("."),
            u_blank=blank,
        )
        self.add(felt_mesh(), self.felt)

        # Texels of the pictures and of the lines of a front, ready before they are needed.
        self.pictures = [texels(picture(draw)) for _, draw in PICTURES]
        looks = {f"{NORMAL}{n}": (IVORY, signs) for n, signs in enumerate(PIPS)}
        self.fronts = {
            kind: [
                texels([(sign, color) for sign in signs[k : k + TILE_W]])
                for k in range(0, len(signs), TILE_W)
            ]
            for kind, (color, signs) in {**looks, **FRONTS}.items()
        }

        self.view_size = (0, 0)
        self.auto = True
        self.slow = False
        self.typing: str | None = None
        self.last_input = 0.0
        self.shown, self.level = 0, 0
        self.solved: set[int] = set()
        self.spot = glm.vec3(MIDDLE)
        # Of the camera: 0 in front of the dominoes, 1 above the picture.
        self.rise = 0.0
        self.hover: Cell | None = None
        self.show_picture(0)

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

    # --- Setting the table ------------------------------------------------------------

    def show_picture(self, number: int, word: str = "") -> None:
        """All 180 dominoes, with a picture or a word."""
        self.puzzle: Level | None = None
        self.shown = number % len(PICTURES)
        name = PICTURES[self.shown][0]
        self.title = f'"{word}"' if word else name
        art = texels(word_picture(word)) if word else self.pictures[self.shown]
        pieces = {cell: NORMAL for cell in self.shapes}
        self.columns, self.lines = COLS, ROWS
        self.set_table(Dominoes(pieces), set(), art)

    def start_level(self, number: int) -> None:
        self.level = number % len(LEVELS)
        self.puzzle = level = LEVELS[self.level]
        self.title = level.name
        pieces, gaps = level_pieces(level)
        self.pushes, self.spares = level.pushes, level.spares
        # The camera comes closer for a small level.
        self.columns = max(12, max(map(len, level.rows)) + 2)
        self.lines = max(4, len(level.rows) + 1)
        art = self.pictures[self.level % len(PICTURES)]
        self.set_table(Dominoes(pieces, all_ways=False), gaps, art)

    def set_table(self, dominoes: Dominoes, gaps: set[Cell], art: bytes) -> None:
        self.dominoes, self.gaps, self.picture = dominoes, gaps, art
        self.backwards = False
        self.ended_at: float | None = None
        self.paint()
        for cell, shape in self.shapes.items():
            standing = glm.translate(place(cell))
            shape.set_local_transform(standing if cell in dominoes.pieces else AWAY)

    def paint(self) -> None:
        """Write the texture: the picture, then the front of every domino."""
        fronts = []
        for r in range(ART_H):
            for i in range(COLS):
                j = r // TILE_H
                kind = self.dominoes.pieces.get((i, j), NORMAL)
                pips = kind + str((i * 7 + j * 5) % len(PIPS))
                fronts.append(self.fronts.get(kind, self.fronts.get(pips))[r % TILE_H])
        self.rc.texture_buffer.update_texture(self.art, self.picture + b"".join(fronts))

    # --- Input ------------------------------------------------------------------------

    def wake(self) -> bool:
        """Note an input. The first one stands a new picture up."""
        self.last_input = self.time_since_start()
        if self.auto:
            self.auto = False
            self.show_picture(self.shown + 1)
            return False
        return True

    def action_topple(self) -> None:
        # Here the first key already pushes: nobody waits for a domino.
        self.wake()
        standing = [c for c in self.dominoes.pieces if c not in self.dominoes.began]
        if self.dominoes.fallen and not self.dominoes.waiting and not self.puzzle:
            self.action_next()
        elif standing:
            self.push(min(standing, key=lambda c: (c[1], c[0])))

    def push(self, cell: Cell) -> None:
        if self.backwards:
            return
        if self.puzzle:
            if not self.pushes or not self.dominoes.push(cell):
                return
            self.pushes -= 1
        else:
            self.dominoes.push(cell)

    def action_next(self) -> None:
        if self.wake():
            if self.puzzle:
                self.start_level(self.level + 1)
            else:
                self.show_picture(self.shown + 1)

    def action_puzzle(self) -> None:
        self.wake()
        if self.puzzle:
            self.show_picture(self.shown)
        else:
            self.start_level(self.level)

    def action_slow(self) -> None:
        # Does not end the attract mode.
        self.last_input = self.time_since_start()
        self.slow = not self.slow

    def action_again(self) -> None:
        if self.wake() and self.dominoes.began:
            self.backwards = True

    def action_write(self) -> None:
        self.wake()
        self.typing = ""

    def type_key(self, event: events.Key) -> None:
        """A key while a word is typed."""
        self.last_input = self.time_since_start()
        char = (event.character or "").upper()
        assert self.typing is not None
        if event.key == "enter":
            word, self.typing = self.typing, None
            if word:
                self.show_picture(self.shown, word)
        elif event.key == "backspace":
            self.typing = self.typing[:-1]
        elif char in FONT and len(self.typing) < LETTERS:
            self.typing += char

    async def on_event(self, event: events.Event) -> None:
        if isinstance(event, events.Key) and self.typing is not None:
            if event.key not in ("escape", "ctrl+q"):
                event.stop()
                event.prevent_default()
                self.type_key(event)
                return
            self.typing = None
        await super().on_event(event)
        if isinstance(event, events.MouseMove):
            self.last_input = self.time_since_start()
            self.hover = self.cell_under(event.x + 0.5, event.y + 0.5)
        elif isinstance(event, events.MouseDown):
            self.wake()
            self.typing = None
            cell = self.cell_under(event.x + 0.5, event.y + 0.5)
            if cell in self.gaps and self.spares and not self.dominoes.began:
                self.place_spare(cell)
            elif cell:
                self.push(cell)

    def place_spare(self, cell: Cell) -> None:
        self.spares -= 1
        self.gaps.remove(cell)
        self.dominoes.pieces[cell] = NORMAL
        self.shapes[cell].set_local_transform(glm.translate(place(cell)))
        self.paint()

    def cell_under(self, x: float, y: float) -> Cell | None:
        """The standing domino drawn in a cell of the terminal, or the gap."""
        w, h = self.view_size
        if not w:
            return None
        clip = self.camera.perspective_matrix * self.camera.view_matrix_3D()
        at = glm.inverse(clip) * glm.vec4(2 * x / w - 1, 1 - 2 * y / h, 0.5, 1)
        ray = glm.vec3(at.xyz) / at.w - self.eye
        gap = None
        for j in range(ROWS - 1, -1, -1):  # the nearest first
            z = place((0, j)).z
            hit = self.eye + ray * ((z - self.eye.z) / ray.z)
            cell = (round(hit.x / STEP_X + (COLS - 1) / 2), j)
            if 0 <= hit.y <= HEIGHT and cell in self.dominoes.pieces:
                if cell not in self.dominoes.began:
                    return cell
            if -0.1 <= hit.y <= HEIGHT * 0.6 and cell in self.gaps:
                gap = gap or cell
        return gap

    # --- Frame ------------------------------------------------------------------------

    def update_step(self, delta_time: float) -> None:
        t = self.time_since_start()
        dt = min(delta_time, 0.1) * (SLOW_MOTION if self.slow else 1.0)
        if not self.auto and t - self.last_input > IDLE and self.dominoes.still:
            self.auto, self.typing, self.slow = True, None, False
            self.show_picture(self.shown + 1)
        if self.auto:
            self.play_alone()
        if self.backwards:
            self.run_backwards(dt)
        else:
            self.dominoes.step(dt)
        self.move_dominoes()
        dominoes = self.dominoes
        if dominoes.began and dominoes.still and self.ended_at is None:
            self.ended_at = t
            if self.puzzle and dominoes.done:
                self.solved.add(self.level)
        self.move_camera(min(delta_time, 0.1))

    def play_alone(self) -> None:
        """Attract mode: push, admire, stand up, next picture."""
        dominoes, t = self.dominoes, self.time_since_start()
        if self.backwards:
            return
        if not dominoes.began and dominoes.time > 0.7:
            starts = [(0, 8), (10, 4), (19, 0), (0, 0), (10, 8)]
            dominoes.push(starts[self.shown])
        elif self.ended_at is not None and t - self.ended_at > 2.8:
            self.backwards = True

    def run_backwards(self, dt: float) -> None:
        dominoes = self.dominoes
        dominoes.time -= dt * 2.5
        # With a margin of more than one frame, for the last pose of each: upright.
        dominoes.moving = {
            cell
            for cell, began in dominoes.began.items()
            if -0.3 < dominoes.time - began < dominoes.duration(cell)
        }
        dominoes.waiting.clear()
        if dominoes.time < min(dominoes.began.values()):
            if self.puzzle:
                self.start_level(self.level)
            elif self.auto:
                self.show_picture(self.shown + 1)
            else:
                self.set_table(Dominoes(dominoes.pieces), set(), self.picture)

    def move_dominoes(self) -> None:
        """Only those that move: the others cost nothing."""
        dominoes = self.dominoes
        front = glm.vec3(0)
        count = len(dominoes.moving)
        for cell in list(dominoes.moving):
            angle = dominoes.angle(cell)
            foot = place(cell)
            pose = glm.translate(foot)
            pose = pose * glm.rotate(-angle * LYING, glm.vec3(1, 0, 0))
            self.shapes[cell].set_local_transform(pose)
            front += foot
            if angle >= 1 and not self.backwards:
                dominoes.moving.remove(cell)
        # Heavy ones shake while they wait for the second push.
        for cell, moment in dominoes.pushed.items():
            if cell not in dominoes.began:
                age = dominoes.time - moment
                lean = 0.12 * sin(age * 18) * max(0.0, 1 - age / PATIENCE)
                pose = glm.translate(place(cell)) * glm.rotate(lean, glm.vec3(1, 0, 0))
                self.shapes[cell].set_local_transform(pose)
        self.wave = front / count if count else None

    def move_camera(self, dt: float) -> None:
        self.view_size = w, h = max(self.size.width, 3), max(self.size.height, 3)
        aspect = w / (h * self.camera.character_factor)
        self.camera.set_projectioninfo(
            fov_radians=FOV * aspect, dist_min=0.3, dist_max=120
        )
        dominoes = self.dominoes
        share = dominoes.fallen / max(1, len(dominoes.pieces))
        goal = 1.0 if dominoes.done and not self.backwards else 0.45 * share
        self.rise += (goal - self.rise) * min(1.0, dt * 2.2)
        spot = self.wave if self.wave is not None else MIDDLE
        self.spot = self.spot + (spot - self.spot) * min(1.0, dt * 3)
        self.rc.material_buffer.set_shader_uniform(
            self.felt, "u_spot", glm.vec2(self.spot.x, self.spot.z)
        )
        # From low in front to high above, far enough to show the whole width.
        rise = self.rise
        pitch = glm.radians(38 + 40 * rise)
        half_width = self.columns * STEP_X / 2 * (1.06 if rise < 0.5 else 1.03)
        across = half_width / (tan(FOV / 2) * aspect)
        along = (0.4 + self.lines * STEP_Z / 2 + 0.9 * (1 - rise)) / tan(FOV / 2)
        distance = max(across + 3.0 * (1 - rise) * self.columns / COLS, along)
        follow = (self.spot.x - MIDDLE.x) * 0.18 * (1 - rise)
        target = MIDDLE + glm.vec3(follow, 0, 0)
        self.eye = target + glm.vec3(0, glm.sin(pitch), -glm.cos(pitch)) * distance
        self.camera.move_at(self.eye)
        self.camera.point_at(target)
        # Normals are in the space of the camera: the light must be too.
        sun = glm.mat3(self.camera.view_matrix_3D()) * SUN
        self.rc.material_buffer.set_shader_uniform(self.ivory, "u_sun", sun)

    def before_render_step(self) -> None:
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(6, 6, 6)
        self.rc.drawing_buffer.set_bit_size_back(6, 6, 6)

    def cell_of(self, point: glm.vec3) -> tuple[int, int]:
        clip = self.camera.perspective_matrix * self.camera.view_matrix_3D()
        at = clip * glm.vec4(point, 1.0)
        w, h = self.view_size
        return int((at.x / at.w + 1) * w / 2), int((1 - at.y / at.w) * h / 2)

    def mark(self, cell: Cell, height: float, text: str, color: Color) -> None:
        column, row = self.cell_of(place(cell) + glm.vec3(0, height, 0))
        w, h = self.view_size
        column -= len(text) // 2
        if 2 <= row < h - 1 and 0 <= column < w - len(text):
            self.rc.draw_text(row, column, text, color, BACK)

    def post_render_step(self) -> None:
        # From row 1: the frame rate bar of the launcher covers row 0.
        dominoes, h = self.dominoes, self.view_size[1]
        count = f"FALLEN {dominoes.fallen}/{len(dominoes.pieces)}  "
        over = dominoes.began and dominoes.still and not self.backwards
        if self.auto:
            self.write(
                1, ("DOMINO MURAL  ", GOLD), ("click or press space to push", WHITE)
            )
            return
        if self.puzzle:
            for gap in self.gaps:
                self.mark(gap, 0.1, "[ ]", GOLD if gap == self.hover else GREY)
            self.write(
                1,
                (f"LEVEL {self.level + 1} {self.title}  ", GOLD),
                (count, WHITE),
                (f"PUSHES {self.pushes}  ", WHITE if self.pushes else GREY),
                (f"SPARES {self.spares}", WHITE if self.spares else GREY),
            )
            if over and dominoes.done:
                last = len(self.solved) == len(LEVELS)
                self.center(
                    h - 3, "all levels solved!" if last else "solved!  n: next", GOLD
                )
            elif over and not self.pushes:
                self.center(h - 3, "some still stand   r: try again", RED)
        else:
            self.write(1, ("DOMINO MURAL  ", GOLD), (count, WHITE))
            if over and dominoes.done:
                self.center(h - 2, f"{self.title}   n: next   w: write", WHITE)
        if self.hover in dominoes.pieces and self.hover not in dominoes.began:
            self.mark(self.hover, HEIGHT + 0.25, "▼", GOLD)
        if self.typing is not None:
            blanks = "_" * (LETTERS - len(self.typing))
            self.center(h // 2 - 1, f"write: {self.typing}{blanks}   enter: ok", GOLD)
        if self.slow:
            self.write(2, ("slow motion", GREY))

    def center(self, row: int, text: str, color) -> None:
        column = (self.view_size[0] - len(text)) // 2 - 1
        self.rc.draw_text(row, max(0, column), f" {text} ", color, BACK)

    def write(self, row: int, *parts) -> None:
        """Write ``(text, color)`` parts one after the other."""
        column = 1
        for text, color in parts:
            self.rc.draw_text(row, column, text, color, BACK)
            column += len(text)


# --- Meshes --------------------------------------------------------------------------


def mesh_of(quads) -> TT3DPolygon:
    """Mesh from ``(corners, uvs)``, seen from where the corners are counter-clockwise."""
    mesh = TT3DPolygon()
    for corners, uvs in quads:
        first = len(mesh.vertex_list)
        mesh.vertex_list += [Point3D(*p) for p in corners]
        uv = [Point2D(*p) for p in uvs]
        for a, b, c in ((0, 1, 2), (0, 2, 3)):
            mesh.triangles.append((first + a, first + b, first + c))
            mesh.uvmap.append((uv[a], uv[b], uv[c]))
    return mesh


def domino_mesh(i: int, j: int) -> TT3DPolygon:
    """A box without its bottom. It falls towards the reader, around its front edge.

    The picture is on the back: nobody sees it before the fall.
    """
    x, y, z = WIDTH / 2, HEIGHT, THICK
    u0, u1 = i / COLS, (i + 1) / COLS
    v0, v1 = j / ROWS / 2, (j + 1) / ROWS / 2
    f0, f1 = v0 + 0.5, v1 + 0.5
    # A point of the front without a sign, for the thin sides.
    # One unit further: the shader knows that this is not a front.
    plain = (1 + (u0 + u1) / 2 - 0.001, f0 + 0.25 / ART_H)
    front = ((-x, 0, 0), (x, 0, 0), (x, y, 0), (-x, y, 0))
    back = ((x, 0, z), (-x, 0, z), (-x, y, z), (x, y, z))
    top = ((-x, y, 0), (x, y, 0), (x, y, z), (-x, y, z))
    right = ((x, 0, 0), (x, 0, z), (x, y, z), (x, y, 0))
    left = ((-x, 0, z), (-x, 0, 0), (-x, y, 0), (-x, y, z))
    return mesh_of(
        [
            (front, ((u0, f1), (u1, f1), (u1, f0), (u0, f0))),
            (back, ((u1, v0), (u0, v0), (u0, v1), (u1, v1))),
            *((side, (plain,) * 4) for side in (top, right, left)),
        ]
    )


def felt_mesh() -> TT3DPolygon:
    """The table. Its UVs are the coordinates of the scene."""
    flat = ((-45, -14), (45, -14), (45, 40), (-45, 40))
    return mesh_of([([(x, -0.01, z) for x, z in flat], flat)])


class DominoMuralApp(App):
    TITLE = "tt3de domino mural"
    SUB_TITLE = "click: push · w: write a word · g: puzzle"

    def compose(self) -> ComposeResult:
        yield Header()
        yield DominoMural()


if __name__ == "__main__":
    app = DominoMuralApp()
    app._disable_tooltips = True
    app.run()
