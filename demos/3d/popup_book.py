# -*- coding: utf-8 -*-
"""The pop-up book: turn a page, and an ASCII castle unfolds out of it.

- **right / left**, or **drag** a page: turn it. Let go half way, and it stays there;
- **move the mouse**: look around the book;
- **space**: pull the tab of the page: something moves;
- **n**: day or night, the windows light up;
- **click**: pick a hidden note.

The dragon lost its voice. Three notes hide in each of the four stories: one behind a
layer (look from the side), one freed by the tab, one that only shows while the page is
half open. With the twelve notes, the last page is worth reading again.

How it works: each layer is a cut-out card, a mesh with one quad per run of characters,
hinged on the page. Its characters are as large as the cells of the terminal, so the art
stays sharp. The turning page is a strip of eight quads, each one bent a little more
than the one before. Pieces moved by a tab wait under the page, hidden by its depth.

Run:
    uv run python demos/3d/popup_book.py

Expected performance (``scripts/dev_demo_bench.py``, release build, Apple silicon):
median 0.63 ms and p99 0.73 ms per frame at 120x40, 1.06 ms and 1.16 ms at 200x56.
The budget is a p99 of 2 ms at 120x40.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from math import atan, cos, pi, sin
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

DEMO_TAGS = (
    "scene",
    "interactive",
    "ttsl",
    "glyphs",
    "textures",
    "transparency",
    "text",
)

# --- Shaders -------------------------------------------------------------------------

PAGE_SRC = """
def page(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    n: vec3 = -normalize(tt_Normal)
    l: float = 0.42 + 0.58 * abs(dot(n, normalize(vec3(-0.55, 0.8, -0.35))))
    # The back of the turning page has its UVs one unit further.
    uv: vec2 = tt_TexCoord0
    s: vec4 = tt_texture(u_front, uv)
    if uv.x >= 1.5:
        uv = vec2(uv.x - 2.0, uv.y)
        s = tt_texture(u_back, uv)
    # Shadow of each layer, behind its hinge, as long as the layer is high.
    for i in range(4):
        d: float = uv.y - u_hinge[i].x
        if d < 0.02 and d > 0.0 - u_hinge[i].y:
            l = l * (0.72 - d * 0.6)
    ink: vec3 = vec3(s.x, s.y, s.z) * l
    b: vec3 = vec3(u_paper.x * l, u_paper.y * l, u_paper.z * l)
    return (vec4(ink.x, ink.y, ink.z, 1.0), vec4(b.x, b.y, b.z, 1.0), int(s.w * 255.0 + 0.5))
"""

CARD_SRC = """
def card(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    n: vec3 = -normalize(tt_Normal)
    l: float = 0.62 + 0.55 * abs(dot(n, normalize(vec3(-0.4, 0.5, -0.8))))
    s: vec4 = tt_texture(u_atlas, tt_TexCoord0)
    dim: float = l * (1.0 - 0.55 * u_night)
    c: vec3 = vec3(s.x, s.y, s.z) * dim
    b: vec3 = vec3(u_card.x * dim, u_card.y * dim, u_card.z * (l * (1.0 - 0.35 * u_night)))
    # Windows: full red, and in blue the moment when they light up.
    if s.x > 0.99 and s.z < 0.33:
        c = vec3(0.16, 0.16, 0.26) * l
        if s.z * 3.0 < u_lit:
            c = vec3(1.0, 0.86, 0.4)
            b = vec3(0.45, 0.30, 0.08)
    return (vec4(c.x, c.y, c.z, 1.0), vec4(b.x, b.y, b.z, 1.0), int(s.w * 255.0 + 0.5))
"""

TABLE_SRC = """
def table(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    p: vec2 = vec2(tt_TexCoord0.x * 40.0, tt_TexCoord0.y * 26.0)
    plank: float = floor(p.y * 0.4)
    # Wood grain: long waves along the planks.
    g: float = sin(p.x * 0.7 + plank * 2.4 + sin(p.y * 5.0 + plank) * 1.4 + sin(p.x * 0.23) * 3.0)
    d: vec2 = tt_TexCoord0 - vec2(0.5, 0.42)
    pool: float = clamp(1.15 - dot(d, d) * 8.0, 0.2, 1.0) * (1.0 - 0.6 * u_night)
    k: float = (0.75 + 0.25 * g) * pool
    glyph: int = u_grain
    if g > 0.35:
        glyph = u_grain + 1
    if fract(p.y * 0.4) < 0.07:
        k = k * 0.4
    front: vec4 = vec4(0.46 * k, 0.27 * k, 0.13 * k + 0.05 * u_night, 1.0)
    return (front, vec4(0.23 * k, 0.12 * k, 0.055 * k + 0.04 * u_night, 1.0), glyph)
"""
OVERLAY = {"blend_mode": "alpha_blend", "glyph_policy": "replace_from_shader"}

# --- Paper and cards -----------------------------------------------------------------

CARD_W = 64  # characters
SHIFT_U, SHIFT_V = 0.25, 0.35
Color = tuple[int, int, int]
GREEN, DARK_GREEN, BROWN = (110, 220, 110), (70, 165, 95), (190, 140, 90)
STONE, ROOF, FLAG = (205, 200, 235), (240, 120, 110), (255, 120, 110)
FOAM, HULL, SAIL = (190, 235, 255), (225, 165, 100), (250, 245, 225)
WINDOW: Color = (255, 200, 0)  # blue is set by ``windows``
MOON, SCALES, HORN = (254, 245, 200), (255, 140, 90), (255, 225, 150)


@dataclass
class Card:
    """A cut-out: characters with their colors. ``None`` is a hole."""

    height: int
    tint: tuple[float, float, float]  # color of the cardboard
    z: float  # hinge on the page
    x: float = 0.0
    tab: tuple[str, float, float] = ("", 0.0, 0.0)  # how the tab moves it
    cells: list[list[tuple[str, Color] | None]] = field(default_factory=list)
    width: int = CARD_W

    def __post_init__(self) -> None:
        self.cells = [[None] * self.width for _ in range(self.height)]

    def stamp(
        self, x: int, art: list[str] | str, color: Color, up: int = 0, gap: int = 99
    ) -> Card:
        """Draw with the foot of the art on the page, ``up`` rows higher.

        The spaces inside a line are cardboard, those around it are cut away, and so
        is any run of ``gap`` spaces.
        """
        lines = art.strip("\n").split("\n") if isinstance(art, str) else art
        for r, line in enumerate(reversed(lines)):
            row, inside = self.height - 1 - r - up, line.strip()
            start = x + len(line) - len(line.lstrip())
            inside = inside.replace(" " * gap, "\0" * gap)
            inside = re.sub("\0 +", lambda m: "\0" * len(m[0]), inside)
            for c, char in enumerate(inside):
                if char != "\0" and 0 <= row and 0 <= start + c < self.width:
                    self.cells[row][start + c] = (char, color)
        return self

    def windows(self, rng: Random) -> Card:
        """Turn every ``#`` into a window that lights up at its own moment."""
        for row in self.cells:
            for c, cell in enumerate(row):
                if cell and cell[0] == "#":
                    row[c] = ("o", (255, 200, rng.randrange(0, 80)))
        return self


def pine(height: int) -> list[str]:
    rows = [" " * (height - 1 - i) + "/" + "*" * (2 * i) + "\\" for i in range(height)]
    return [*rows, " " * (height - 1) + "||"]


def tower(width: int, height: int, door: bool = False) -> list[str]:
    """A tower with a flag, a pointed roof and battlements."""
    half, inner = width // 2, width - 2
    rows = [" " * half + "|>", " " * half + "|"]
    rows += [" " * (half - i) + "/" + "~" * (2 * i - 1) + "\\" for i in range(1, half)]
    rows += [("[]" * width)[: width + width % 2]]
    for r in range(height):
        hole = "#" if r % 3 == 1 else " "
        rows.append("|" + (hole + "   ").center(inner)[:inner] + "|")
    if door:
        rows[-2:] = ["|" + "/^\\".center(inner) + "|", "|" + "|||".center(inner) + "|"]
    return rows


def house(width: int, height: int, rng: Random) -> list[str]:
    """A town building, with rows of windows."""
    rows = [" " + "_" * (width - 2)]
    for r in range(height):
        line = "".join(
            "#" if c % 3 == 1 and rng.random() < 0.8 else " " for c in range(width - 2)
        )
        rows.append("|" + (line if r % 2 == 0 else " " * (width - 2)) + "|")
    return rows


FOX = r"""
 /\_/\      _
( o.o )____/ )
 > ^ <  __  /
 /_/|_|/  \_\
"""
THE_MOON = r"""
    _.--._
  .'  o   '.
 /  .    o  \
|      .     |
 \  o     . /
  '.__  __.'
     ''''
"""
SMALL_DRAGON = r"""
          __     _
   /\___ /  \___/ o\__
  /  \  V   /   \___  \~~
 / /\ \____/  /\    ''
/_/  \___\~\_/  \
"""
SHIP = r"""
         |>
     ____|____
     \   |    \
      )  |     )
     /___|____/
  _______|________
  \  o   o   o   /
   \____________/
"""
WHALE = r"""
              .  .
               ||
     ________.-''-.
\\  /              \
 \\/   ~~        o  |
  \____            /
       '--.______.'
"""
CLOCK_TOWER = r"""
      /\
     /  \
    /____\
   |  __  |
   | /| \ |
   | \_\/ |
   |______|
   |  #   |
   |      |
   |   #  |
   |      |
   |  #   |
   |      |
"""
DRAGON = r"""
   __                                            __
  /  \_                 /\    /\               _/  \
 / /   \__              \ \__/ /            __/   \ \
/ / /     \__        ___/      \___      __/     \ \ \
|/ /  /      \__    /   (@)  (@)   \  __/      \  \ \|
/ /  /   /      \__|    __    __    |/     \    \  \ \
| /  /  /    /     |   /  o  o  \   |    \   \  \  \ |
|/  /  /   /   __  |   \_VVVVVV_/   |  __  \  \  \  \|
/__/__/__/__--'  \_ \   \      /   / _/  '--_\__\__\_\
                   \ \___\_^^_/___/ /
                    \   ( ==== )   /
                     | (  ====  ) |
                     | (  ====  ) |
                    _|_(__====__)_|_
"""


def waves(width: int, phase: int) -> list[str]:
    crest = "".join("_.-^-._ "[(c + phase) % 8] for c in range(width))
    # Closed line by line, so that a wave is one solid piece of card.
    return [
        crest.replace(" ", "_"),
        ("~ ~~~ " * width)[phase : width + phase - 1] + "~",
    ]


def build_spreads() -> list[list[Card]]:
    """The cards of the five double pages, from the back to the front."""
    rng = Random(8)
    forest_back = Card(10, (0.05, 0.17, 0.12), 1.55)
    for i in range(8):
        forest_back.stamp(1 + i * 8 - i % 2, pine(4 + (i * 5) % 4), DARK_GREEN)
    forest = Card(8, (0.07, 0.24, 0.13), 0.55)
    for i in (0, 1, 2, 5, 6):
        forest.stamp(i * 9 + i % 2, pine(5 + i % 3), GREEN)
    foxes = Card(4, (0.30, 0.13, 0.05), -0.35)
    foxes.stamp(12, FOX, (255, 175, 95)).stamp(38, FOX, (255, 200, 130))
    moon = Card(7, (0.30, 0.27, 0.14), 1.9, 0.6, ("rise", -1.6, 1.25))
    moon.stamp(26, THE_MOON, MOON)

    trees = Card(8, (0.05, 0.19, 0.11), 1.75)
    for i in range(8):
        trees.stamp(i * 8, pine(4 + i * 3 % 4), DARK_GREEN)
    castle = Card(15, (0.17, 0.15, 0.32), 0.85)
    castle.stamp(16, ["[]" * 16] + ["|" + " _|_ _|_  " * 3 + "|"] * 5, STONE)
    castle.stamp(8, tower(9, 7), STONE).stamp(46, tower(9, 7), STONE)
    castle.stamp(27, tower(11, 6), STONE)
    castle.stamp(29, [".-----.", "|     |", "|     |", "|     |"], (150, 140, 190))
    castle.windows(rng)
    dragon = Card(5, (0.33, 0.08, 0.05), -0.75)
    dragon.stamp(4, SMALL_DRAGON, SCALES)
    bridge = Card(4, (0.27, 0.16, 0.07), 0.8, 0.0, ("bridge", 0.0, 0.0))
    bridge.stamp(30, ["|=|=|", "|=|=|", "|=|=|", "|=|=|"], HULL)

    far, middle, near = (
        Card(
            3 + i, (0.03, 0.12 + 0.05 * i, 0.30 + 0.07 * i), z, 0.0, ("slide", side, 0)
        )
        for i, (z, side) in enumerate(((1.5, 0.35), (0.6, -0.45), (-0.55, 0.55)))
    )
    far.stamp(2, waves(60, 0), FOAM, up=1).stamp(2, ["~" * 60], FOAM)
    middle.stamp(1, waves(62, 3), FOAM, up=2).stamp(1, ["~ " * 30 + "~"] * 2, FOAM)
    near.stamp(0, waves(64, 5), FOAM, up=2).stamp(0, ["~~ ~" * 16] * 2, FOAM)
    ship = Card(9, (0.30, 0.18, 0.09), 1.05, 0.0, ("sail", -0.6, 0.0))
    ship.stamp(8, SHIP, SAIL).stamp(10, [r"\  o   o   o   /", r" \____________/"], HULL)
    whale = Card(7, (0.10, 0.17, 0.33), 0.05, 0.0, ("jump", -1.4, 1.9))
    whale.stamp(34, WHALE, (170, 200, 255))

    sky = Card(12, (0.05, 0.05, 0.17), 1.8, 0.0, ("rise", -1.3, 0.35))
    for i in range(16):
        x, up = (i * 37) % 60 + 1, (i * 5) % 9 + 1
        sky.stamp(x, ["*" if i % 3 else "."], MOON, up=up)
    sky.stamp(44, ["_..", "( (", "'--"], MOON, up=8)
    roofs = Card(14, (0.10, 0.10, 0.24), 0.95)
    for i in range(7):
        roofs.stamp(i * 9, house(9, 5 + (i * 4) % 6, rng), (165, 165, 225))
    street = Card(13, (0.17, 0.12, 0.26), -0.1)
    for x, w, h in ((0, 12, 4), (11, 9, 3), (43, 10, 3), (52, 12, 5)):
        street.stamp(x, house(w, h, rng), (225, 185, 235))
    street.stamp(23, CLOCK_TOWER, (250, 215, 170))
    roofs.windows(rng), street.windows(rng)

    hills = Card(8, (0.19, 0.10, 0.22), 1.75)
    for i in range(6):
        hills.stamp(i * 10, pine(4 + i % 3), (150, 110, 190))
    great = Card(14, (0.36, 0.09, 0.05), 0.5, 0.0, ("sing", 0.0, 0.0))
    great.stamp(6, DRAGON, SCALES, gap=8)
    grass = Card(2, (0.08, 0.24, 0.12), -0.9)
    grass.stamp(1, ["\\|/ ,\\|/  \\|/ " * 5][0:1], GREEN)
    return [
        [forest_back, moon, forest, foxes],
        [trees, castle, bridge, dragon],
        [far, ship, middle, whale, near],
        [sky, roofs, street],
        [hills, great, grass],
    ]


# Title, story, and the hidden notes: how each one is revealed, and where it is.
STORY = [
    (
        "The forest",
        "Once upon a time, in a forest made of letters, two foxes heard a silence. "
        "The dragon had lost its voice.",
    ),
    (
        "The castle",
        "At the castle, nobody slept: without the song of the dragon, the night never "
        "ended. The gate was closed. Who will pull the tab?",
    ),
    (
        "The sea",
        "They took a paper ship and asked the whale. She had swallowed three notes, "
        "and she was very sorry.",
    ),
    (
        "The night city",
        "In the city, all the windows were dark. One lamp was lit, then another, and "
        "under each lamp, somebody hummed.",
    ),
    ("The song", ""),
]
SILENT = "The dragon opened its mouth, and nothing came out. {} notes are still hidden."
SONG = "And the dragon sang! The notes flew out of the book, and the forest slept."
NOTES = [
    [("side", -1.0, 1.15, 0.75), ("tab", 0.9, 2.1, 1.0), ("fold", 1.8, 0.35, -1.3)],
    [("side", 1.0, 1.3, 0.95), ("tab", 0.0, 0.4, 0.5), ("fold", -1.6, 0.35, -1.5)],
    [("side", -1.0, 0.75, 1.2), ("tab", 1.0, 0.75, -0.2), ("fold", -0.8, 0.4, -1.4)],
    [("side", 1.0, 1.5, 0.3), ("tab", 0.0, 1.75, -0.4), ("fold", 1.4, 0.4, -1.2)],
    [],
]
PAPER = glm.vec3(0.93, 0.87, 0.74)
GROUNDS = ['"  ,   .  " ', "o . o  .   o", "~  ~~   ~  ", "=  .   =   ", "~  *   ♪  . "]
GROUND_W, GROUND_H = 48, 22


def ground_lines(k: int) -> list[str]:
    """What is printed on a page: a border, and a pattern of the place."""
    pattern = GROUNDS[k] * 8
    lines = ["*" + "~" * (GROUND_W - 2) + "*"]
    for r in range(GROUND_H - 2):
        shift = r * 5 % len(GROUNDS[k])
        inside = (
            pattern[shift : shift + GROUND_W - 4] if r % 2 else " " * (GROUND_W - 4)
        )
        lines.append(f"| {inside} |")
    return [*lines, lines[0]]


# --- View ----------------------------------------------------------------------------

PAGE_X, PAGE_Z = 4.0, 2.2  # half width and half depth of the open book
STRIPS = 8
TURN_SPEED = 0.85  # pages per second
TOTAL_NOTES = sum(map(len, NOTES))
IDLE = 20.0
WHITE, GREY, GOLD = (240, 240, 245), (165, 150, 140), (255, 225, 120)
CRIMSON = (205, 20, 60)  # for the notes seen against the paper
BACK = (16, 10, 8)  # behind the texts
AWAY = glm.translate(glm.vec3(0, 0, -60))
VIEW_DISTANCE, VIEW_PITCH = 7.7, 0.56
TILT = 0.06  # the pages go down from the spine to the edges
CHARACTER = 0.09  # largest width of a character of a card
SONG_POINTS = 24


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


class PopupBook(TT3DViewStandAlone):
    BINDINGS = [
        Binding("left", "turn(-1)", "Back"),
        Binding("right", "turn(1)", "Turn the page"),
        Binding("space", "pull", "Pull the tab"),
        Binding("n", "night", "Night"),
    ]

    def __init__(self, *args, **kwargs) -> None:
        sizes = {"vertex_buffer_size": 16384, "uv_buffer_size": 8192}
        super().__init__(*args, transform_buffer_size=128, **sizes, **kwargs)

    def compose(self) -> ComposeResult:
        yield GameFooter(show_command_palette=False)

    def initialize(self) -> None:
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static(
            (0, 0, 0), (0, 0, 0), find_glyph_indices_py(" ")
        )
        self.table = self.add_shader(
            TABLE_SRC, "table", u_night=0.0, u_grain=find_glyph_indices_py("-")
        )
        wood = self.add(Prefab3D.unitary_square(), self.table)
        flat = glm.rotate(pi / 2, glm.vec3(1, 0, 0)) * glm.scale(glm.vec3(26, 18, 1))
        wood.local_transform = glm.translate(glm.vec3(-13, -0.6, -6.5)) * flat

        self.build_pages()
        self.build_cards()

        singing = [self.point_material(g, c) for g, c in zip("♪♫*", (GOLD, FOAM, FLAG))]
        self.song = [self.add_point(singing[i % 3]) for i in range(SONG_POINTS)]
        self.note_points = [
            self.add_point(self.point_material("♪", c)) for c in (GOLD, GOLD, CRIMSON)
        ]

        self.view_size = (0, 0)
        self.leaf = 0.0  # which double page is open; between two of them, a page turns
        self.leaf_goal: float | None = 0.0
        self.shown = 0  # the spread whose cards are in the scene
        self.tab = 0.0
        self.tab_out = False
        self.night, self.night_on = 0.0, False
        self.yaw, self.pitch = 0.0, VIEW_PITCH  # of the view, around the book
        self.look = glm.vec2(0)
        self.found = [[False] * len(notes) for notes in NOTES]
        self.state = "attract"
        self.last_input = 0.0
        self.opened_at = 0.0  # when the current story started
        self.press: int | None = None  # last column of the mouse, button down
        self.dragging = False
        self.message, self.message_until = "", 0.0

    def build_pages(self) -> None:
        self.grounds = [
            self.rc.texture_buffer.add_text_texture(
                ground_lines(k), color=(105, 85, 65)
            )
            for k in range(len(STORY))
        ]
        self.page_materials = [
            self.add_shader(
                *(PAGE_SRC, "page"),
                arrays={"u_hinge": [glm.vec2(0)] * 4},
                u_front=self.grounds[0],
                u_back=self.grounds[0],
                u_paper=PAPER,
            )
            for _ in range(3)  # left, right, turning
        ]
        cover = self.add_shader(
            *(PAGE_SRC, "page"),
            arrays={"u_hinge": [glm.vec2(0)] * 4},
            u_front=self.rc.texture_buffer.add_text_texture(["  "], color=(0, 0, 0)),
            u_back=self.grounds[0],
            u_paper=glm.vec3(0.42, 0.10, 0.10),
        )
        for side in (-1, 1):
            tilt = glm.rotate(-side * TILT, glm.vec3(0, 0, 1))
            x0, x1 = sorted((0.0, side * PAGE_X))
            page = self.add(
                page_quad(x0, x1, x0 / PAGE_X % 1.0), self.page_materials[side > 0]
            )
            page.local_transform = tilt
            board = self.add(page_quad(x0 * 1.04, x1 * 1.04, 0.0, 1.06), cover)
            board.local_transform = glm.translate(glm.vec3(0, -0.12, 0)) * tilt
        width = PAGE_X / STRIPS
        self.strips = [
            self.add(
                page_quad(0, width, i / STRIPS, 1.0, 1 / STRIPS, both=True),
                self.page_materials[2],
            )
            for i in range(STRIPS)
        ]

    def build_cards(self) -> None:
        """All the cards in one atlas, one above the other."""
        self.spreads = build_spreads()
        cards = [card for spread in self.spreads for card in spread]
        pixels = [
            (*cell[1], find_glyph_indices_py(cell[0])) if cell else (0, 0, 0, 1)
            for card in cards
            for row in [*card.cells, [None] * CARD_W]
            for cell in row
        ]
        height = len(pixels) // CARD_W
        atlas = self.rc.texture_buffer.add_texture(
            *(CARD_W, height, pixels, False, False, "nearest")
        )
        self.shapes: list[list[tuple[Card, TT3DPolygon, int]]] = []
        first = 0
        for spread in self.spreads:
            shapes = []
            for card in spread:
                material = self.add_shader(
                    *(CARD_SRC, "card"),
                    u_atlas=atlas,
                    u_card=glm.vec3(card.tint),
                    u_night=0.0,
                    u_lit=0.0,
                )
                shape = self.add(card_mesh(card, first, height), material)
                shape.local_transform = AWAY
                shapes.append((card, shape, material))
                first += card.height + 1  # an empty row in between
            self.shapes.append(shapes)

    def add(self, shape: TT3DPolygon, material: int) -> TT3DPolygon:
        shape.material_id = material
        self.rc.append_root(shape)
        return shape

    def add_point(self, material: int):
        point = Prefab3D.unitary_Point()
        point.material_id, point.transparent = material, True
        point.local_transform = AWAY
        self.rc.append_root(point)
        return point

    def point_material(self, glyph: str, color: Color) -> int:
        """Colored glyph over the scene: the cell keeps its background color."""
        cell = materials.StaticColorPy(
            *(True, False, True, (*color, 255), (0, 0, 0, 0)),
            find_glyph_indices_py(glyph),
            **OVERLAY,
        )
        return self.rc.material_buffer.add_static_color(cell)

    def add_shader(self, src: str, entry: str, arrays=None, **uniforms) -> int:
        types: dict = {name: type(value) for name, value in uniforms.items()}
        for name, values in (arrays or {}).items():
            types[name] = (type(values[0]), len(values))
        bytecode, regs = all_passes_compilation(
            src, entry, {GLOBAL_VAR_TT_TIME: float, **types}
        )
        for name, value in {**uniforms, **(arrays or {})}.items():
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

    def wake(self) -> None:
        self.last_input = self.time_since_start()
        if self.state == "attract":
            self.state = "read"
            self.leaf_goal = float(round(self.leaf))
            self.night_on = False

    @property
    def spread(self) -> int:
        """The double page whose cards are out."""
        return int(self.leaf + 0.5)

    @property
    def opening(self) -> float:
        """How open it is: 1 lies flat, 0 when the turning page is upright."""
        return abs(1.0 - 2.0 * (self.leaf % 1.0))

    def action_turn(self, way: int) -> None:
        self.wake()
        start = self.leaf if self.leaf_goal is None else self.leaf_goal
        # From a page left half way: finish the turn, or take it back.
        goal = int(start + 1) if way > 0 else int(-(-start // 1)) - 1
        self.leaf_goal = float(min(len(STORY) - 1, max(0, goal)))

    def action_pull(self) -> None:
        self.wake()
        self.tab_out = not self.tab_out

    def action_night(self) -> None:
        self.wake()
        self.night_on = not self.night_on

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        w, h = max(self.size.width, 1), max(self.size.height, 1)
        if isinstance(event, events.MouseMove):
            self.last_input = self.time_since_start()
            self.look = glm.vec2(2 * event.x / w - 1, 2 * event.y / h - 1)
            if self.press is not None and event.x != self.press:
                self.dragging = True
                self.leaf_goal = None  # the page stays where the hand leaves it
                leaf = self.leaf - (event.x - self.press) / (w * 0.6)
                self.leaf = min(len(STORY) - 1.0, max(0.0, leaf))
                self.press = event.x
        elif isinstance(event, events.MouseDown):
            self.wake()
            self.press, self.dragging = event.x, False
            self.capture_mouse()
        elif isinstance(event, events.MouseUp):
            self.release_mouse()
            if self.press is not None and not self.dragging:
                self.pick(event.x, event.y)
            self.press = None
            # Almost there: the page falls into place.
            if self.dragging and abs(self.leaf - round(self.leaf)) < 0.12:
                self.leaf_goal = float(round(self.leaf))

    # --- Notes ------------------------------------------------------------------------

    def note_place(self, i: int) -> glm.vec3 | None:
        """Where note ``i`` of this spread is, or None while it is hidden."""
        how, x, y, z = NOTES[self.spread][i]
        if how == "side":  # x is the side to look from
            if self.yaw * x < 0.14 or self.opening < 0.9:
                return None
            return glm.vec3(-x * 2.45, y, z)
        if how == "tab" and (self.tab < 0.8 or self.opening < 0.9):
            return None
        if how == "fold" and not 0.12 < self.opening < 0.8:
            return None
        return glm.vec3(x, y, z)

    def cell_of(self, place: glm.vec3) -> tuple[float, float]:
        clip = self.camera.perspective_matrix * self.camera.view_matrix_3D()
        at = clip * glm.vec4(place, 1.0)
        w, h = self.view_size
        return (at.x / at.w + 1) * w / 2, (1 - at.y / at.w) * h / 2

    def pick(self, x: int, y: int) -> None:
        for i, found in enumerate(self.found[self.spread]):
            place = None if found else self.note_place(i)
            if place is None:
                continue
            column, row = self.cell_of(place)
            if abs(column - x - 0.5) <= 2.5 and abs(row - y - 0.5) <= 1.5:
                self.found[self.spread][i] = True
                left = TOTAL_NOTES - self.count_found()
                self.message = (
                    f"a note! {left} left" if left else "the dragon can sing!"
                )
                self.message_until = self.time_since_start() + 3.0
                return

    def count_found(self) -> int:
        return sum(map(sum, self.found))

    @property
    def singing(self) -> bool:
        last = self.spread == len(STORY) - 1 and self.opening > 0.6
        return last and (self.state == "attract" or self.count_found() == TOTAL_NOTES)

    # --- Frame ------------------------------------------------------------------------

    def update_step(self, delta_time: float) -> None:
        t = self.time_since_start()
        if (
            self.state != "attract"
            and t - self.last_input > IDLE
            and self.press is None
        ):
            self.state = "attract"
        if self.state == "attract":
            self.read_alone(t)
        if self.leaf_goal is not None:
            step = TURN_SPEED * delta_time * max(1.0, abs(self.leaf_goal - self.leaf))
            self.leaf += min(step, max(-step, self.leaf_goal - self.leaf))
        if self.spread != self.shown:
            for _, shape, _ in self.shapes[self.shown]:
                shape.set_local_transform(AWAY)
            self.tab, self.tab_out, self.opened_at = 0.0, False, t
            self.shown = self.spread
        pull = delta_time * (0.55 if self.spread == 3 else 0.9)
        self.tab += min(pull, max(-pull, float(self.tab_out) - self.tab))
        self.night += (float(self.night_on) - self.night) * min(1.0, delta_time * 4)
        self.move_camera(delta_time, t)
        self.move_pages()
        self.move_cards(t)
        self.move_notes(t)

    def read_alone(self, t: float) -> None:
        """Attract mode: turn a page, pull its tab, and so on."""
        beat = t % (3.6 * len(STORY))
        self.leaf_goal = float(int(beat / 3.6))
        self.tab_out = beat % 3.6 > 1.6 and self.leaf == self.leaf_goal
        self.night_on = self.leaf_goal == 3
        self.look = glm.vec2(0.8 * sin(t * 0.7), 0.4 * sin(t * 0.5))

    def move_camera(self, delta_time: float, t: float) -> None:
        w, h = max(self.size.width, 3), max(self.size.height, 3)
        if (w, h) != self.view_size:
            self.view_size = (w, h)
            aspect = w / (h * self.camera.character_factor)
            # The whole width of the book, and enough height for the towers.
            # A large terminal shows more table: the cards keep one cell per character.
            half_width = max(0.60, 0.36 * aspect) * min(1.45, max(1.0, w / 135))
            # On a small one, the cards are taller: look higher.
            self.target = glm.vec3(0, 0.45 + 0.075 * min(16, max(0, 40 - h)), 0)
            vertical = 2 * atan(half_width / aspect)
            self.camera.set_projectioninfo(
                fov_radians=vertical * aspect, dist_min=0.2, dist_max=60
            )
        ease = min(1.0, delta_time * 5)
        self.yaw += (0.33 * self.look.x - self.yaw) * ease
        self.pitch += (VIEW_PITCH - 0.10 * self.look.y - self.pitch) * ease
        away = glm.vec3(
            sin(self.yaw) * cos(self.pitch),
            sin(self.pitch),
            -cos(self.yaw) * cos(self.pitch),
        )
        self.camera.move_at(self.target + away * VIEW_DISTANCE)
        self.camera.point_at(self.target)

    def move_pages(self) -> None:
        turn = self.leaf % 1.0
        low = min(int(self.leaf), len(STORY) - 1)
        high = min(low + 1, len(STORY) - 1)
        left, right, turning = self.page_materials
        self.set_uniforms(left, u_front=self.grounds[low])
        self.set_uniforms(right, u_front=self.grounds[high if turn else low])
        self.set_uniforms(turning, u_front=self.grounds[low], u_back=self.grounds[high])
        # The page curls while it turns: each strip bends more than the one before.
        angle, at = turn * (pi + 2 * TILT) - TILT, glm.vec3(0, 0.015, 0)
        curl = -sin(turn * pi) * 0.17
        angle -= curl * (STRIPS - 1) * 0.5
        for strip in self.strips:
            if not turn:
                strip.set_local_transform(AWAY)
                continue
            strip.set_local_transform(
                glm.translate(at) * glm.rotate(angle, glm.vec3(0, 0, 1))
            )
            at = at + glm.vec3(cos(angle), sin(angle), 0) * (PAGE_X / STRIPS)
            at.y = max(at.y, 0.02 - TILT * abs(at.x))
            angle += curl

    def move_cards(self, t: float) -> None:
        shapes, shadows = self.shapes[self.spread], []
        count = len(shapes)
        lit = max(self.night, self.tab if self.spread == 3 else 0.0)
        for i, (card, shape, material) in enumerate(shapes):
            # The layers rise one after the other.
            k = min(1.0, max(0.02, self.opening * 1.6 - (count - 1 - i) * 0.15))
            k = k * k * (3 - 2 * k)
            scale = self.character_size(card)
            pose = glm.translate(glm.vec3(card.x, 0.03, card.z))
            pose = pose * glm.rotate((1 - k) * pi / 2, glm.vec3(1, 0, 0))
            pose = pose * self.tab_motion(card, t, scale)
            shape.set_local_transform(pose * glm.scale(glm.vec3(scale, 1)))
            self.set_uniforms(material, u_night=self.night, u_lit=lit)
            if not card.tab[0] and len(shadows) < 4:
                hinge = 0.5 - card.z / (2 * PAGE_Z)
                shadows.append(glm.vec2(hinge, 0.012 * card.height * k))
        shadows += [glm.vec2(-9, 0)] * (4 - len(shadows))
        paper = PAPER * (1.0 - 0.55 * self.night)
        paper.z += 0.12 * self.night
        for material in self.page_materials:
            self.set_uniforms(material, u_hinge=shadows, u_paper=paper)
        self.set_uniforms(self.table, u_night=self.night)

    def tab_motion(self, card: Card, t: float, scale: glm.vec2) -> glm.mat4:
        """What the tab does to a piece, in the plane of its layer."""
        how, a, b = card.tab
        g = self.tab * self.tab * (3 - 2 * self.tab)
        shift = glm.vec3(0)
        if how == "rise":  # from under the page
            shift.y = a + (b - a) * g
        elif how == "slide":
            shift.x = a * sin(t * 1.4) * (0.25 + 0.75 * g)
        elif how == "sail":
            shift.x = a * (2 * g - 1)
            return glm.translate(shift) * glm.rotate(
                0.05 * sin(t * 1.7), glm.vec3(0, 0, 1)
            )
        elif how == "jump":
            shift = glm.vec3(
                0.7 - 1.4 * self.tab, a + (b - a) * sin(pi * min(1, g * 0.72)), 0
            )
        elif how == "bridge":  # falls towards the reader
            return glm.rotate(-g * 1.5, glm.vec3(1, 0, 0))
        elif how == "sing":
            shift.y = 0.06 * sin(t * 6) * (self.singing or self.tab)
        return glm.translate(shift)

    def character_size(self, card: Card) -> glm.vec2:
        """World size of a character that covers one cell, at mid-height of a card.

        On a large terminal, a whole number of cells: the art never gets uneven.
        """
        w, h = self.view_size
        p = self.camera.perspective_matrix
        up, along = sin(self.pitch), cos(self.pitch)
        cell = glm.vec2(2 / (w * p[0][0]), 2 / (h * p[1][1])) * VIEW_DISTANCE
        cells = max(1, int(CHARACTER / cell.x))
        middle = card.height * cells * cell.y * 0.5 - self.target.y
        d = VIEW_DISTANCE + card.z * along - middle * up
        cell = cell * (d / VIEW_DISTANCE)
        # Seen from above, an upright card looks shorter, more so near the reader.
        shorter = along + (card.z * up + middle * along) / d * up
        return glm.vec2(cell.x, cell.y / shorter) * cells

    def move_notes(self, t: float) -> None:
        for i, point in enumerate(self.note_points):
            place = None
            if i < len(NOTES[self.spread]) and not self.found[self.spread][i]:
                place = self.note_place(i)
            if place is not None:
                place = place + glm.vec3(0, 0.05 * sin(t * 5 + i), 0)
            pose = AWAY if place is None else glm.translate(place)
            point.set_local_transform(pose)
        for i, point in enumerate(self.song):
            if not self.singing:
                point.set_local_transform(AWAY)
                continue
            age = (t * 0.32 + i / SONG_POINTS) % 1.0
            turn = i * 2.4 + age * 5
            out = 0.3 + 3.2 * age
            place = glm.vec3(
                cos(turn) * out, 0.9 + 2.2 * age, -0.2 + sin(turn) * out * 0.5
            )
            point.set_local_transform(glm.translate(place))

    def set_uniforms(self, material: int, **uniforms) -> None:
        for name, value in uniforms.items():
            self.rc.material_buffer.set_shader_uniform(material, name, value)

    def before_render_step(self) -> None:
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(6, 6, 6)
        self.rc.drawing_buffer.set_bit_size_back(6, 6, 6)

    def post_render_step(self) -> None:
        # From row 1: the frame rate bar of the launcher covers row 0.
        t, (w, h) = self.time_since_start(), self.view_size
        title, story = STORY[self.spread]
        page = f"{self.spread + 1}/{len(STORY)}"
        if self.state == "attract":
            self.write(
                1, ("THE POP-UP BOOK  ", GOLD), ("press a key to read it", WHITE)
            )
        else:
            notes = [("♪ " if f else "_ ", GOLD) for f in self.found[self.spread]]
            total = f" {self.count_found()}/{TOTAL_NOTES}"
            self.write(1, (f"{page} {title}  ", GOLD), *notes, (total, GREY))
            if t < self.message_until:
                self.write(2, (self.message, (150, 255, 160)))
        if not story:
            left = TOTAL_NOTES - self.count_found()
            story = SONG if self.singing else SILENT.format(left)
        # The story, one letter at a time, on two or three lines above the footer.
        shown = int((t - self.opened_at) * 45)
        lines = wrap(story, min(w - 4, 76))
        for i, line in enumerate(lines):
            text = line[: max(0, shown)]
            shown -= len(line)
            if text:
                column = (w - len(line)) // 2
                row = h - 1 - len(lines) + i
                self.rc.draw_text(row, column, text, WHITE, BACK)

    def write(self, row: int, *parts) -> None:
        """Write ``(text, color)`` parts one after the other."""
        column = 1
        for text, color in parts:
            self.rc.draw_text(row, column, text, color, BACK)
            column += len(text)


def wrap(text: str, width: int) -> list[str]:
    lines = [""]
    for word in text.split():
        if lines[-1] and len(lines[-1]) + 1 + len(word) > width:
            lines.append("")
        lines[-1] += (" " if lines[-1] else "") + word
    return lines


def quads_mesh(quads) -> TT3DPolygon:
    """Mesh from ``(corners, uvs)``; seen from where the corners are counter-clockwise."""
    mesh = TT3DPolygon()
    for corners, uvs in quads:
        first = len(mesh.vertex_list)
        mesh.vertex_list += [Point3D(*p) for p in corners]
        uv = [Point2D(*p) for p in uvs]
        for a, b, c in ((0, 1, 2), (0, 2, 3)):
            mesh.triangles.append((first + a, first + b, first + c))
            mesh.uvmap.append((uv[a], uv[b], uv[c]))
    return mesh


def page_quad(
    x0: float, x1: float, u0: float, deep=1.0, du: float = 1.0, both: bool = False
) -> TT3DPolygon:
    """A piece of page lying flat, printed on one side or on both."""
    z = PAGE_Z * deep
    corners = [(x0, 0, -z), (x1, 0, -z), (x1, 0, z), (x0, 0, z)]
    uvs = [(u0, 1), (u0 + du, 1), (u0 + du, 0), (u0, 0)]
    quads = [(corners, uvs)]
    if both:
        # Two units further: the shader takes the texture of the back, mirrored.
        back = [(3.0 - u, v) for u, v in uvs]
        quads.append((corners[::-1], back[::-1]))
    return quads_mesh(quads)


def card_mesh(card: Card, first_row: int, atlas_rows: int) -> TT3DPolygon:
    """One quad per run of characters, one unit per character, standing on y = 0."""
    quads = []
    for r, row in enumerate(card.cells):
        start = None
        for c, cell in enumerate([*row, None]):
            if cell and start is None:
                start = c
            elif not cell and start is not None:
                x0, x1 = start - card.width / 2, c - card.width / 2
                y0, y1 = card.height - r - 1, card.height - r
                # The engine reads UVs at the top left of a cell. A bit further,
                # each cell shows the character that covers its middle.
                u0, u1 = (start + SHIFT_U) / CARD_W, (c + SHIFT_U) / CARD_W
                v0, v1 = ((first_row + r + SHIFT_V + i) / atlas_rows for i in (0, 1))
                corners = ((x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0))
                uvs = ((u0, v1), (u1, v1), (u1, v0), (u0, v0))
                quads.append((corners, uvs))
                if card.tab[0] == "bridge":  # seen from behind once it is down
                    quads.append((corners[::-1], uvs[::-1]))
                start = None
    return quads_mesh(quads)


class PopupBookApp(App):
    TITLE = "tt3de pop-up book"
    SUB_TITLE = "left / right: turn · space: pull the tab · click: pick a note"

    def compose(self) -> ComposeResult:
        yield Header()
        yield PopupBook()


if __name__ == "__main__":
    app = PopupBookApp()
    app._disable_tooltips = True
    app.run()
