# -*- coding: utf-8 -*-
"""Deep tank: a dive in a flooded crater full of ASCII fish, with a camera and 12 photos.

- **up** / **down**: swim forward / back; **left** / **right**: turn;
- **w** / **s**, or the wheel: rise / sink;
- **move the mouse**: look around and aim the viewfinder; **click** or **space**: photo.
  Rare species, near, lit and in the center, are worth more; head-on is worth more again;
- **f**: throw food ahead. Small fish come for it, and the shark comes for them;
- **l**: lamp. The colors come back in the deep, but the shy fish flee;
- **n**: night, the jellyfish glow; **a**: album of the best photos; **r**: new roll.

Left alone, the submarine tours the crater by itself.

How it works: the crater, the rocks, the temple and the kelp are meshes, and their
shaders choose the characters. The animals are hand-drawn, and a drawing cannot be
scaled: a character is one cell. So each species is drawn several times, from a close-up
of nine lines to a single character, and seen from the side, from the front and from
behind. Each frame, an animal takes the drawing that fits its distance and its heading,
and is placed on whole cells at its real depth: a rock in front hides it, cell by cell.

Run:
    uv run python demos/3d/deep_tank.py

Expected performance (``scripts/dev_demo_bench.py``, release build, Apple silicon):
median about 1.3 ms and p99 about 1.8 ms per frame at 120x40, 2.0 ms and 2.6 ms at
200x56.
The budget is a p99 of 3 ms at 120x40.
"""

from __future__ import annotations

from math import atan2, cos, hypot, pi, sin, sqrt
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
    "game",
    "interactive",
    "ttsl",
    "glyphs",
    "textures",
    "transparency",
    "text",
)

Color = tuple[int, int, int]

# --- The crater ----------------------------------------------------------------------

RIM = 37.0  # the submarine stays inside
PIT = (11.0, 13.0)  # a hole in the bottom, where it is dark
TEMPLE = (-15.0, 10.0)
TEMPLE_Y = -16.5
KELP = (15.0, -17.0)
SUN = glm.normalize(glm.vec3(0.35, 0.85, 0.30))
FOG = (4.0, 42.0)  # where the water starts to hide things, and where it hides all
ROCKS = [  # x, z, radius, height
    *((3.0, -5.0, 2.4, 11.0), (-7.0, -21.0, 2.0, 8.0), (23.0, 5.0, 2.6, 9.0)),
    *((-27.0, -7.0, 2.2, 7.5), (-3.0, 27.0, 2.3, 8.5), (27.0, -24.0, 2.0, 6.0)),
    *((-21.0, 27.0, 1.8, 6.5),),
]
VENTS = [(6.0, 3.0), (-20.0, -15.0), (21.0, 20.0)]  # bubbles come out of the ground


def smooth(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def ground(x: float, z: float) -> float:
    """Height of the bottom. The surface of the water is at 0."""
    r = hypot(x, z)
    h = -8.0 - 12.0 * smooth((30.0 - r) / 18.0)
    h -= 13.0 * smooth(1.0 - hypot(x - PIT[0], z - PIT[1]) / 10.0)
    h += 0.8 * sin(x * 0.31 + 1.0) * cos(z * 0.27) + 0.45 * sin(x * 0.73 + z * 0.61)
    # Flat under the temple.
    flat = smooth(1.0 - (hypot(x - TEMPLE[0], z - TEMPLE[1]) - 7.0) / 5.0)
    h += (TEMPLE_Y - h) * flat
    if r > 34.0:
        h += (r - 34.0) ** 2 * 0.2  # the cliffs
    return min(h, 3.0)


MAP = 96  # size of the ground, and of the texture of its slopes


def relief() -> list[tuple[int, int, int, int]]:
    """For each square meter of the ground: the light of the sun, and how flat it is."""
    pixels = []
    for j in range(MAP):
        for i in range(MAP):
            x, z = i + 0.5 - MAP / 2, j + 0.5 - MAP / 2
            slope_x = ground(x + 0.5, z) - ground(x - 0.5, z)
            slope_z = ground(x, z + 0.5) - ground(x, z - 0.5)
            normal = glm.normalize(glm.vec3(-slope_x, 1.0, -slope_z))
            sun = max(0.0, glm.dot(normal, SUN))
            pixels.append((int(sun * 255), int(normal.y * 255), 0, 255))
    return pixels


def columns() -> list[tuple[float, float]]:
    """The eight columns of the temple."""
    return [
        (TEMPLE[0] + 5.5 * cos(k * pi / 4), TEMPLE[1] + 5.5 * sin(k * pi / 4))
        for k in range(8)
    ]


# What stands on the bottom: x, z, radius, height of the top.
OBSTACLES = [(x, z, r, ground(x, z) + high) for x, z, r, high in ROCKS]
OBSTACLES += [(x, z, 0.6, TEMPLE_Y + 8.2) for x, z in columns()]
OBSTACLES += [(TEMPLE[0], TEMPLE[1], 1.2, TEMPLE_Y + 2.0)]


def hidden(a: tuple[float, float, float], b: tuple[float, float, float]) -> bool:
    """Is there ground or a rock between two points?"""
    (ax, ay, az), (bx, by, bz) = a, b
    for k in range(1, 8):
        t = k / 8
        if ay + (by - ay) * t < ground(ax + (bx - ax) * t, az + (bz - az) * t):
            return True
    dx, dz = bx - ax, bz - az
    long = dx * dx + dz * dz
    for x, z, radius, top in OBSTACLES:
        t = ((x - ax) * dx + (z - az) * dz) / long if long > 1e-6 else 0.0
        if not 0.0 < t < 1.0 or ay + (by - ay) * t > top:
            continue
        if hypot(ax + dx * t - x, az + dz * t - z) < radius * 0.8:
            return True
    return False


def sunlight(y: float, day: float) -> float:
    """What is left of the sun at a depth. The same formula is in the shaders."""
    return day * 1.2 / (1.0 + y * y * 0.004)


# --- Shaders -------------------------------------------------------------------------

# Every shader starts the same way: the water between the eye and the point takes its
# color, then two lights, the sun that fades with the depth and the lamp of the submarine.
WATER = """
    e: float = dot(r, u_up)
    air: vec3 = mix(u_low, u_high, clamp(e * 0.8 + 0.5, 0.0, 1.0))
    fog: float = clamp(d * u_fog.x - u_fog.y, 0.0, 1.0)
    fog = fog * fog * (3.0 - 2.0 * fog)
"""
LIGHT = """
    y: float = dot(u_up, p) + u_eye
    sun: float = u_day * 1.2 / (1.0 + y * y * 0.004)
    cone: float = clamp((dot(r, u_aim) - 0.90) * 12.0, 0.0, 1.0)
    lamp: float = u_lamp * cone * cone / (1.0 + d * d * 0.005)
"""
START = """
    p: vec3 = tt_ViewPos
    d: float = length(p)
    r: vec3 = p / d
"""
# A random number per square of the surface, at ``g``. The squares are smaller near the eye,
# so that a square is always about one cell: no large patch of the same character.
GRAIN = """
    f: float = 1.0
    if d < 24.0:
        f = 2.0
    if d < 12.0:
        f = 4.0
    if d < 6.0:
        f = 8.0
    if d < 3.0:
        f = 16.0
    t: vec2 = floor(g * f)
    h: float = fract(sin(dot(t - floor(t / 97.0) * 97.0, vec2(12.9898, 78.233))) * 43758.547)
"""
# Lit color to a cell: the deeper, the less red is left of the sun. The lamp keeps its own.
END = """
    lit = min(lit, 1.0)
    b: vec3 = vec3(c.x * (lit * min(0.40 + 0.5 * sun * sun, 0.9) + lamp + 0.01), c.y * (lit * 0.85 + lamp + 0.02), c.z * (lit + lamp * 0.9 + 0.04))
    b = mix(b, air, fog)
    back: vec4 = vec4(b.x, b.y, b.z, 1.0)
    front: vec4 = vec4(b.x * 1.45 + 0.03, b.y * 1.45 + 0.05, b.z * 1.45 + 0.06, 1.0)
"""

GROUND_SRC = f"""
def ground(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
{START}{WATER}
    if fog > 0.985:
        return (vec4(air.x, air.y, air.z, 1.0), vec4(air.x, air.y, air.z, 1.0), u_blank)
{LIGHT}
    n: vec3 = -normalize(tt_Normal)
    w: vec2 = tt_TexCoord0
    # The slope and the light of the sun come from a texture: no facets.
    m: vec4 = tt_texture(u_relief, vec2(w.x * u_map + 0.5, w.y * u_map + 0.5))
    top: float = m.y
    # The large animals have a shadow.
    shade: float = 1.0
    s: vec3 = vec3(0.0, 0.0, 0.0)
    q: vec2 = vec2(0.0, 0.0)
    for i in range(6):
        s = u_shadows[i]
        q = w - vec2(s.x, s.y)
        if dot(q, q) < s.z:
            shade = 0.45
    # A net of light that moves, where the sun reaches the bottom.
    k: float = sin(w.x * 0.9 + sin(w.y * 0.7 + tt_Time * 0.6) * 1.4) * sin(w.y * 0.8 + sin(w.x * 0.6 - tt_Time * 0.5) * 1.4)
    net: float = clamp(1.0 - abs(k) * 5.0, 0.0, 1.0) * clamp(1.4 - d * 0.06, 0.0, 1.0)
    # Sand, and rock where it is steep.
    rock: float = clamp((0.80 - top) * 6.0, 0.0, 1.0)
    lit: float = sun * (0.40 + 0.75 * m.x) * shade * (1.0 + net * 0.5 * (1.0 - rock))
    c: vec3 = mix(vec3(0.95, 0.84, 0.58), vec3(0.50, 0.44, 0.40), rock)
{END}
    g: vec2 = w * 0.85
{GRAIN}
    if rock > 0.5:
        if h > 0.45 or fog > 0.7:
            return (front, back, u_blank)
        if n.x > 0.22:
            return (front, back, u_right)
        if n.x < -0.22:
            return (front, back, u_left)
        return (front, back, u_colon)
    if fog < 0.6:
        # Ripples in the sand, near the eye and seen from above.
        if fract(w.x * 0.45 + sin(w.y * 0.4) * 0.8) < 0.09 and d < 0.0 - dot(n, r) * 16.0:
            return (front, back, u_wave)
        if h > 0.992:
            return (vec4(b.x * 1.2 + (0.9 * lit + lamp) * (1.0 - fog), b.y * 1.2 + (0.35 * lit + lamp * 0.5) * (1.0 - fog), b.z * 1.2, 1.0), back, u_star)
        if h > 0.93:
            return (front, back, u_comma)
        if h > 0.70:
            return (front, back, u_dot)
    return (front, back, u_blank)
"""

# Rocks and columns. The UV is the place along the wall, and the height.
STONE_SRC = f"""
def stone(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
{START}{WATER}{LIGHT}
    n: vec3 = -normalize(tt_Normal)
    lit: float = sun * (0.45 + 0.75 * max(dot(n, u_sun), 0.0))
    c: vec3 = u_tone
    if dot(n, u_up) > 0.7:
        c = mix(u_tone, vec3(0.30, 0.62, 0.30), 0.5)
{END}
    if fog > 0.8 or dot(n, u_up) > 0.7:
        return (front, back, u_blank)
    g: vec2 = vec2(tt_TexCoord0.x * u_grain.x, tt_TexCoord0.y * u_grain.y)
{GRAIN}
    if h > 0.80:
        return (front, back, u_c)
    if h > 0.62:
        return (front, back, u_b)
    if h > 0.40:
        return (front, back, u_a)
    return (front, back, u_blank)
"""

# Kelp: the UV is the side of the blade, and the height from the bottom.
KELP_SRC = f"""
def kelp(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
{START}{WATER}{LIGHT}
    lit: float = sun * 0.7
    c: vec3 = mix(vec3(0.16, 0.40, 0.20), vec3(0.62, 0.80, 0.30), clamp(tt_TexCoord0.y * 0.13, 0.0, 1.0))
{END}
    if fract(tt_TexCoord0.y * 0.55 + tt_Time * 0.5 + tt_TexCoord0.x) < 0.5:
        return (front, back, u_open)
    return (front, back, u_close)
"""

# The surface, seen from below: bright right above, where the sky shows.
SURFACE_SRC = f"""
def surface(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
{START}{WATER}
    w: vec2 = tt_TexCoord0
    s: float = sin(w.x * 0.7 + tt_Time * 0.8) + sin(w.y * 1.1 - tt_Time * 0.6 + w.x * 0.4)
    sky: vec3 = vec3(0.50 * u_day + 0.02, 0.82 * u_day + 0.03, 0.95 * u_day + 0.06)
    b: vec3 = mix(air * 1.25, sky, clamp(e * 2.4 - 1.0, 0.0, 1.0) * 0.85)
    b = mix(b, air, fog)
    back: vec4 = vec4(b.x, b.y, b.z, 1.0)
    if s > 0.75 and fog < 0.9:
        return (vec4(b.x + 0.25 * u_day, b.y + 0.3 * u_day, b.z + 0.3 * u_day, 1.0), back, u_wave)
    return (back, back, u_blank)
"""

# Behind everything: the open water, darker below, with rays of sun from above.
OPEN_SRC = f"""
def open_water(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    r: vec3 = normalize(vec3((tt_TexCoord0.x - 0.5) * u_view.x, (0.5 - tt_TexCoord0.y) * u_view.y, 1.0))
    d: float = 1000.0
{WATER}
    a: float = u_yaw + r.x * 1.1
    ray: float = max(0.0, sin(a * 9.0 + e * 2.0 + tt_Time * 0.15) * sin(a * 23.0 - e * 3.0 - tt_Time * 0.2))
    ray = ray * clamp(e + 0.45, 0.0, 1.0) * u_day
    c: vec4 = vec4(air.x + 0.05 * ray, air.y + 0.20 * ray, air.z + 0.24 * ray, 1.0)
    return (c, c, u_blank)
"""

# An animal. The atlas gives the character, in alpha; red is 1 for an eye, green is 1
# inside a body. The inside is tinted: a large animal is not made of wire.
SPRITE_SRC = f"""
def sprite(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    s: vec4 = tt_texture(u_atlas, vec2(tt_TexCoord0.x + u_frame, tt_TexCoord0.y))
{START}{WATER}{LIGHT}
    ink: vec3 = mix(u_color, vec3(1.0, 1.0, 1.0), s.x)
    g: float = (ink.x + ink.y + ink.z) * 0.33
    # Without light, a color is only a shade of blue.
    seen: float = clamp(sun * 1.5 + lamp * 1.6 + u_glow, 0.0, 1.0)
    c: vec3 = mix(vec3(g * 0.35, g * 0.80, g), ink, seen) * clamp(0.55 + sun * 0.8 + lamp + u_glow, 0.0, 1.25)
    c = mix(c, air, fog)
    body: vec3 = mix(c * 0.40, air, 0.35)
    return (vec4(c.x, c.y, c.z, 1.0), vec4(body.x, body.y, body.z, s.y * 0.8 * (1.0 - fog)), int(s.w * 255.0 + 0.5))
"""
OVERLAY = {"blend_mode": "alpha_blend", "glyph_policy": "replace_from_shader"}

# --- Species -------------------------------------------------------------------------

# Every drawing faces right. A species gives its side views from the largest to the
# smallest, then its front views in the same order.
SHARK = r"""
                     .
                   .'|
 |\             _.'  |___________
 | \     __..--'                 `--._
 |  `--''                        o    `.
 |  .--..__        ||||            ____.'
 | /       `--..________....--/\/\'
 |/              \ \
                  \_\
"""
SHARK_L = r"""
          .
 |\     _/|______
 | `--''      o  `-.
 | ,-.__  |||  ___.'
 |/     `--\_\''
"""
SHARK_M = r"""
   _/|__
>=<__o__>
"""
SHARK_FRONT = r"""
      /\
     /  \
  __/    \__
 /  o    o  \
<___      ___>
    \vvvv/
     `--'
"""
SHARK_FRONT_L = r"""
   /\
 _/  \_
<_o  o_>
  `vv'
"""
SHARK_FRONT_M = r"""
 ^
<v>
"""
TURTLE = r"""
        ____
    ___/ ## \___   __
 .-' #  ##  #  `-.( o\
<________________ ___/
    /_/     /_/
"""
TURTLE_L = r"""
   .-##-.  _
 <(_#__#_)(o>
   /_/  /_/
"""
TURTLE_FRONT = r"""
   .---.
  / o o \
>(  ___  )<
  `U' `U'
"""
TURTLE_FRONT_L = r"""
 .-.
<o_o>
"""
ANGEL = r"""
 |\  ,--._
 | \/  _  \
 | _   \ o >
 |/ \__/  /
     `--'
"""
ANGEL_L = r"""
|\ ,-.
| X  o>
|/ `-'
"""
ANGEL_FRONT = r"""
 /\
/oo\
\  /
 \/
"""
ANGEL_FRONT_L = r"""
/\
\/
"""
JELLY = r"""
  .---.
 / ~ ~ \
(  o o  )
 \_____/
 ) ( ) (
 ( ) ( )
  ) ( (
"""
JELLY_L = r"""
 .-.
(o o)
 )|(
 ( )
"""
JELLY_M = r"""
/^\
)|(
"""
DRAGON = [
    r"""
 __    __    __    __   .-^-.
/  \__/  \__/  \__/  \_/ o   >
          ''    ''     `-v-v'
""",
    r"""
    __    __    __      .-^-.
\__/  \__/  \__/  \____/ o   >
       ''    ''        `-v-v'
""",
]
DRAGON_L = [
    r"""
 _   _   _  ,^.
/ \_/ \_/ \/o  >
""",
    r"""
   _   _    ,^.
\_/ \_/ \__/o  >
""",
]
DRAGON_FRONT = r"""
  \ | /
 .-^^^-.
<  o o  >
 `-vvv-'
   ) (
"""
DRAGON_FRONT_L = r"""
 \|/
<o o>
 `v'
"""
MINNOW = r"""
|\  ,--.
| >((( o>
|/  `--'
"""
MINNOW_FRONT = r"""
 .-.
(o o)
 `-'
"""
FLIP = str.maketrans("()", ")(")


def tail(drawing: str, *changes: tuple[str, str]) -> list[str]:
    """Two frames: the drawing, and the same with some parts replaced."""
    other = drawing
    for old, new in changes:
        other = other.replace(old, new)
    return [drawing, other]


class Species:
    def __init__(
        self,
        name: str,
        color: Color,
        points: int,
        length: float,  # in the world, from nose to tail
        sides: list,
        fronts: list,
        speed: float = 1.0,
        seconds: float = 0.4,  # per frame of the animation
        shy: bool = False,
        glow: float = 0.0,  # kept in the dark
        turns: bool = True,  # False: the same from every side
    ) -> None:
        self.name, self.color, self.points, self.length = name, color, points, length
        self.speed, self.seconds, self.shy, self.glow = speed, seconds, shy, glow
        self.turns = turns
        self.sides, self.fronts = sides, fronts


MINNOWS, TETRAS, ANGELS, JELLIES, TURTLES, SHARKS, DRAGONS = range(7)
SPECIES = [
    Species(
        *("minnow", (255, 190, 80), 20, 1.0),
        [tail(MINNOW, ("|\\", " \\"), ("|/", " /")), ["><(((o>", "-<(((o>"]]
        + [["><>", "-<>"], ">"],
        [MINNOW_FRONT, "(o)", "o", "."],
        *(1.6, 0.2),
    ),
    Species(
        *("tetra", (110, 235, 255), 15, 0.7),
        [["><=(o>", "-<=(o>"], [">=>", "-=>"], "=>", "-"],
        ["(o)", "o", "o", "."],
        *(1.3, 0.2),
    ),
    Species(
        *("angelfish", (255, 150, 60), 60, 1.8),
        [tail(ANGEL, (" |\\ ", " \\  "), (" |/ ", " /  "))]
        + [tail(ANGEL_L, ("|\\", " \\"), ("|/", " /")), ">♦>", "♦"],
        [ANGEL_FRONT, ANGEL_FRONT_L, "♦", "♦"],
        *(0.7, 0.4, True),
    ),
    Species(
        *("jellyfish", (245, 140, 235), 90, 2.0),
        [[JELLY, JELLY[:41] + JELLY[41:].translate(FLIP)]]
        + [[JELLY_L, JELLY_L[:13] + JELLY_L[13:].translate(FLIP)]]
        + [[JELLY_M, JELLY_M.replace(")|(", "(|)")], "n"],
        [],
        *(0.3, 0.6),
        glow=0.75,
        turns=False,
    ),
    Species(
        *("turtle", (120, 220, 120), 200, 3.0),
        [tail(TURTLE, ("/_/", "\\_\\")), tail(TURTLE_L, ("/_/", "\\_\\"))]
        + [["=(#)o", "-(#)o"], "@>"],
        [TURTLE_FRONT, TURTLE_FRONT_L, "(@)", "@"],
        *(1.1, 0.5),
    ),
    Species(
        *("shark", (190, 205, 225), 300, 6.5),
        [tail(SHARK, (" |  `", " <  `")), tail(SHARK_L, (" | `", " < `"))]
        + [tail(SHARK_M, (">=<", "-=<")), [">=^=>", "-=^=>"]],
        [SHARK_FRONT, SHARK_FRONT_L, SHARK_FRONT_M, "v"],
        *(2.4, 0.4),
    ),
    Species(
        *("sea dragon", (255, 215, 70), 500, 7.0),
        [DRAGON, DRAGON_L, ["^v^v^<o>", "v^v^v<o>"], ["~~>", "-~>"]],
        [DRAGON_FRONT, DRAGON_FRONT_L, "<o>", "o"],
        *(4.2, 0.3),
        glow=0.5,
    ),
]
COUNTS = {MINNOWS: 21, TETRAS: 24, ANGELS: 8, JELLIES: 7}
COUNTS |= {TURTLES: 2, SHARKS: 1, DRAGONS: 1}

MIRROR = str.maketrans("()<>/\\[]{}`'", ")(><\\/][}{'`")
RIGHT, LEFT, FRONT, BACK = range(4)
STRIDE = 42  # columns of the atlas from a frame to the next
ATLAS_W = 6 * STRIDE


def mirrored(lines: list[str]) -> list[str]:
    """The same drawing, facing the other way: ``><(((o>`` gives ``<o)))><``."""
    return [line[::-1].translate(MIRROR) for line in lines]


def frames_of(art: str | list[str]) -> list[list[str]]:
    """Two frames of the same size, as lists of lines."""
    frames = [
        f.strip("\n").split("\n") for f in ([art] if isinstance(art, str) else art)
    ]
    frames = (frames * 2)[:2]
    width = max(len(line) for f in frames for line in f)
    height = max(len(f) for f in frames)
    return [
        [line.ljust(width) for line in f + [""] * (height - len(f))] for f in frames
    ]


class Drawing:
    """A species at one size, seen from one side."""

    def __init__(self, kind: int, level: int, side: int, frames: list[list[str]]):
        self.kind, self.level, self.side, self.frames = kind, level, side, frames
        self.width, self.height = len(frames[0][0]), len(frames[0])
        self.column = self.row = 0  # place in the atlas
        self.free: list[TT3DPolygon] = []  # meshes that no animal uses
        ink = [[c != " " for c in line] for line in frames[0]]
        # Inside the body: ink on the four sides.
        self.inside = [
            [
                not ink[r][c]
                and any(ink[r][:c])
                and any(ink[r][c + 1 :])
                and any(row[c] for row in ink[:r])
                and any(row[c] for row in ink[r + 1 :])
                for c in range(self.width)
            ]
            for r in range(self.height)
        ]
        self.solid = any(map(any, self.inside))
        # A cell drawn in any frame, or inside, belongs to the mesh.
        self.cells = [
            [
                self.inside[r][c] or any(f[r][c] != " " for f in frames)
                for c in range(self.width)
            ]
            for r in range(self.height)
        ]


def all_drawings() -> dict[tuple[int, int, int], Drawing]:
    """Every ``(species, size, side)``. A side that is not drawn gives the nearest one."""
    drawings = {}
    for kind, species in enumerate(SPECIES):
        for level, art in enumerate(species.sides):
            right = frames_of(art)
            drawings[kind, level, RIGHT] = Drawing(kind, level, RIGHT, right)
            if not species.turns:
                continue
            left = [mirrored(f) for f in right]
            drawings[kind, level, LEFT] = Drawing(kind, level, LEFT, left)
            front = frames_of(species.fronts[level])
            drawings[kind, level, FRONT] = Drawing(kind, level, FRONT, front)
            # From behind: no eyes, no teeth.
            back = [
                [line.replace("o", ".").replace("v", "_") for line in f] for f in front
            ]
            drawings[kind, level, BACK] = Drawing(kind, level, BACK, back)
    return drawings


def build_atlas(drawings: list[Drawing]) -> tuple[list[tuple[int, int, int, int]], int]:
    """Place the drawings in three columns, and return the pixels and the height.

    The two frames of a drawing are side by side. Alpha is the character, red is 1 for
    an eye, green is 1 for the cells of a body that has an inside.
    """
    heights = [0, 0, 0]
    for drawing in sorted(drawings, key=lambda d: -d.height):
        k = heights.index(min(heights))
        drawing.column, drawing.row = k * 2 * STRIDE, heights[k]
        heights[k] += drawing.height
    height = max(heights)
    blank = (0, 0, 0, find_glyph_indices_py(" "))
    pixels = [blank] * (ATLAS_W * height)
    glyphs: dict[str, int] = {}
    for drawing in drawings:
        for number, frame in enumerate(drawing.frames):
            for r, line in enumerate(frame):
                for c, char in enumerate(line):
                    if char not in glyphs:
                        glyphs[char] = find_glyph_indices_py(char)
                    at = (
                        (drawing.row + r) * ATLAS_W
                        + drawing.column
                        + number * STRIDE
                        + c
                    )
                    eye = 255 if char == "o" and drawing.width > 1 else 0
                    pixels[at] = (eye, 255 * drawing.solid, 0, glyphs[char])
    return pixels, height


def sprite_mesh(drawing: Drawing, atlas_height: int) -> TT3DPolygon:
    """One quad per run of cells, one unit per character, top left at the origin."""
    mesh = TT3DPolygon()
    mesh.transparent = True
    for r, row in enumerate(drawing.cells):
        start = None
        for c, ink in enumerate([*row, False]):
            if ink and start is None:
                start = c
            elif not ink and start is not None:
                first = len(mesh.vertex_list)
                corners = ((start, r + 1), (c, r + 1), (c, r), (start, r))
                mesh.vertex_list += [Point3D(x, -y, 0.0) for x, y in corners]
                uv = [
                    Point2D(
                        (drawing.column + x) / ATLAS_W, (drawing.row + y) / atlas_height
                    )
                    for x, y in corners
                ]
                for t in ((0, 1, 2), (0, 2, 3)):
                    mesh.triangles.append(tuple(first + i for i in t))
                    mesh.uvmap.append(tuple(uv[i] for i in t))
                start = None
    return mesh


# --- Meshes of the crater ------------------------------------------------------------

Corner = tuple[float, float, float]


def add_face(mesh: TT3DPolygon, corners, uvs, outward: Corner) -> None:
    """A triangle or a quad, seen from the side that ``outward`` points to."""
    a, b, c = (glm.vec3(*p) for p in corners[:3])
    # The engine draws a triangle when its normal points away from the eye.
    if glm.dot(glm.cross(b - a, c - a), glm.vec3(*outward)) > 0:
        corners, uvs = corners[::-1], uvs[::-1]
    first = len(mesh.vertex_list)
    mesh.vertex_list += [Point3D(*p) for p in corners]
    points = [Point2D(*p) for p in uvs]
    for i, j, k in ((0, 1, 2), (0, 2, 3))[: len(corners) - 2]:
        mesh.triangles.append((first + i, first + j, first + k))
        mesh.uvmap.append((points[i], points[j], points[k]))


def ground_mesh(cells: int = 44, size: float = MAP) -> TT3DPolygon:
    """The bottom and the cliffs. The UV of a point is its place on the map."""
    mesh = TT3DPolygon()
    step = size / cells
    for j in range(cells + 1):
        for i in range(cells + 1):
            x, z = i * step - size / 2, j * step - size / 2
            mesh.vertex_list.append(Point3D(x, ground(x, z), z))
    for j in range(cells):
        for i in range(cells):
            a = j * (cells + 1) + i
            # Seen from above: the engine wants the normal to point down.
            square = (a, a + 1, a + cells + 2, a + cells + 1)
            for three in ((0, 1, 2), (0, 2, 3)):
                corners = [square[k] for k in three]
                mesh.triangles.append(tuple(corners))
                points = [mesh.vertex_list[k] for k in corners]
                mesh.uvmap.append(tuple(Point2D(p.x, p.z) for p in points))
    return mesh


def tower(mesh, x, z, rings, sides, twist=0.0, cap=True) -> None:
    """A stack of rings ``(height, radius)`` around a vertical axis."""

    def at(ring: int, k: int) -> Corner:
        y, radius = rings[ring]
        angle = (k + ring * twist) * 2 * pi / sides
        return (x + cos(angle) * radius, y, z + sin(angle) * radius)

    around = 2 * pi * rings[0][1] / sides
    for ring in range(len(rings) - 1):
        low, high = rings[ring][0], rings[ring + 1][0]
        for k in range(sides):
            angle = (k + 0.5 + ring * twist) * 2 * pi / sides
            corners = (
                at(ring, k),
                at(ring, k + 1),
                at(ring + 1, k + 1),
                at(ring + 1, k),
            )
            uvs = ((k * around, low), ((k + 1) * around, low))
            uvs += (((k + 1) * around, high), (k * around, high))
            add_face(mesh, corners, uvs, (cos(angle), 0.35, sin(angle)))
    if cap:
        last = len(rings) - 1
        top = (x, rings[last][0], z)
        for k in range(sides):
            corners = (at(last, k), at(last, k + 1), top)
            add_face(mesh, corners, ((0, 0),) * 3, (0, 1, 0))


def box(mesh, a: Corner, b: Corner, wide: float, high: float) -> None:
    """A beam from a to b, both in the middle of its lower face."""
    along = glm.normalize(glm.vec3(*b) - glm.vec3(*a))
    side = glm.normalize(glm.cross(glm.vec3(0, 1, 0), along)) * (wide / 2)
    up = glm.vec3(0, high, 0)
    p = {
        (i, j, k): glm.vec3(*(a, b)[i]) + side * (2 * j - 1) + up * k
        for i in (0, 1)
        for j in (0, 1)
        for k in (0, 1)
    }
    long = glm.length(glm.vec3(*b) - glm.vec3(*a))
    faces = [
        (((0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)), -side, long),
        (((0, 1, 0), (1, 1, 0), (1, 1, 1), (0, 1, 1)), side, long),
        (((0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)), up, long),
        (((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)), -up, long),
        (((0, 0, 0), (0, 1, 0), (0, 1, 1), (0, 0, 1)), -along, wide),
        (((1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1)), along, wide),
    ]
    for keys, outward, width in faces:
        corners = [tuple(p[key]) for key in keys]
        uvs = ((0, a[1]), (width, a[1]), (width, a[1] + high), (0, a[1] + high))
        add_face(mesh, corners, uvs, tuple(outward))


def rocks_mesh() -> TT3DPolygon:
    mesh = TT3DPolygon()
    for number, (x, z, radius, high) in enumerate(ROCKS):
        base = ground(x, z)
        rings = [(base - 2.0, radius * 1.35), (base + high * 0.3, radius)]
        rings += [(base + high * 0.72, radius * 0.8), (base + high, radius * 0.4)]
        tower(mesh, x, z, rings, 7, twist=0.25 + 0.1 * (number % 3))
    return mesh


def temple_meshes() -> tuple[TT3DPolygon, TT3DPolygon]:
    """Columns, and what lies flat: the floor, the beams and the altar."""
    shafts, slabs = TT3DPolygon(), TT3DPolygon()
    floor = TEMPLE_Y + 0.5
    tower(slabs, *TEMPLE, [(TEMPLE_Y - 2.0, 8.0), (floor, 7.4)], 8, twist=0.5)
    places = columns()
    for x, z in places:
        rings = [(floor, 0.75), (floor + 0.5, 0.55), (floor + 6.6, 0.5)]
        tower(shafts, x, z, rings + [(floor + 7.0, 0.8)], 6, cap=False)
    for k, (x, z) in enumerate(places):
        if k == 2:
            continue  # one beam fell a long time ago
        x1, z1 = places[(k + 1) % 8]
        box(slabs, (x, floor + 7.0, z), (x1, floor + 7.0, z1), 1.3, 0.9)
    x, z = TEMPLE
    box(slabs, (x - 1.2, floor, z), (x + 1.2, floor, z), 1.6, 1.4)
    # The fallen beam.
    box(slabs, (x + 2.0, floor, z + 8.5), (x + 5.5, floor + 0.8, z + 10.5), 1.3, 0.9)
    return shafts, slabs


def kelp_mesh(seed: int = 7) -> TT3DPolygon:
    """Blades made of two crossed strips, seen from every side."""
    mesh, rng = TT3DPolygon(), Random(seed)
    for number in range(30):
        far, angle = 8.0 * sqrt(rng.random()), rng.uniform(0, 2 * pi)
        x, z = KELP[0] + cos(angle) * far, KELP[1] + sin(angle) * far
        if number >= 24:  # a few more near the temple
            x, z = TEMPLE[0] + cos(angle) * 9.5, TEMPLE[1] + sin(angle) * 9.5
        base, high, turn = ground(x, z) - 0.3, rng.uniform(4.5, 9.0), rng.uniform(0, pi)
        for cross in (0.0, pi / 2):
            ax, az = cos(turn + cross), sin(turn + cross)
            for k in range(4):
                rows = []
                for level in (k, k + 1):
                    wide = 0.28 * (1.0 - 0.18 * level)
                    lean = 0.35 * sin(level * 1.9 + number)
                    y = base + high * level / 4
                    middle = (x + az * lean, y, z - ax * lean)
                    rows.append(
                        [
                            (middle[0] + ax * s * wide, y, middle[2] + az * s * wide)
                            for s in (-1, 1)
                        ]
                    )
                corners = (rows[0][0], rows[0][1], rows[1][1], rows[1][0])
                low, top = high * k / 4, high * (k + 1) / 4
                phase = number * 0.37
                uvs = ((phase, low), (phase, low), (phase, top), (phase, top))
                for side in (-1, 1):
                    add_face(mesh, corners, uvs, (az * side, 0, -ax * side))
    return mesh


def flat_quad(half: float, y: float) -> TT3DPolygon:
    """A square seen from below, with its place on the map as UV."""
    mesh = TT3DPolygon()
    corners = ((-half, y, -half), (half, y, -half), (half, y, half), (-half, y, half))
    add_face(mesh, corners, [(p[0], p[2]) for p in corners], (0, -1, 0))
    return mesh


def unit_quad() -> TT3DPolygon:
    mesh = TT3DPolygon()
    corners = ((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0))
    add_face(mesh, corners, ((0, 1), (1, 1), (1, 0), (0, 0)), (0, 0, -1))
    return mesh


# --- Life ----------------------------------------------------------------------------

FULL = 4  # small fish around the food that wake the shark up
DRAGON_EVERY = 45.0  # seconds in its hole between two tours
DRAGON_TOUR = [
    *((PIT[0], -14.0, PIT[1]), (0.0, -10.0, -4.0), (-11.0, -11.0, 3.0)),
    *((-6.0, -9.0, -16.0), (14.0, -10.0, -9.0), (19.0, -12.0, 8.0)),
    *((PIT[0], -20.0, PIT[1]), (PIT[0], -32.0, PIT[1])),
]
SIZES = (1.0, 0.7, 0.3, 0.1)  # what a photo is worth, from a close-up to a dot


class Guide:
    """What a school follows: a point that wanders in the part of the crater it likes."""

    def __init__(self, kind: int, home: tuple[float, float]) -> None:
        self.kind, self.home = kind, home
        self.x = self.y = self.z = self.heading = 0.0
        self.goal = (0.0, 0.0, 0.0)
        self.until = 0.0
        self.leg = 0
        self.out = True  # False: the sea dragon is in its hole


class Fish:
    def __init__(self, kind: int, guide: Guide, offset: tuple[float, float, float]):
        self.kind, self.guide, self.offset = kind, guide, offset  # ahead, right, up
        self.x = self.y = self.z = self.heading = 0.0
        self.mood = "cruise"
        self.ate_at = -9.0
        self.phase = 7.0 * offset[0] + 3.0 * offset[1]
        # On the screen: the mesh, its drawing, and the cells it covers.
        self.shape: TT3DPolygon | None = None
        self.drawing: Drawing | None = None
        self.box: tuple[int, int, int, int] | None = None
        self.level, self.side = 0, RIGHT

    @property
    def species(self) -> Species:
        return SPECIES[self.kind]


def toward(value: float, goal: float, step: float) -> float:
    return value + min(step, max(-step, goal - value))


def half_turn(angle: float) -> float:
    """The same angle, between -pi and pi."""
    return (angle + pi) % (2 * pi) - pi


# --- View ----------------------------------------------------------------------------

ROLL = 12  # photos
FRAME_W, FRAME_H = 30, 10  # viewfinder, in cells
IDLE = 20.0
SPEED, RISE, TURN = 5.5, 3.0, 1.0  # of the submarine: forward, up, and radians
HOLD = 0.55  # seconds; a key repeats itself, but only after half a second
LEAN = (0.50, 0.32)  # how far the mouse turns the head, in radians
NEAREST = 0.8  # an animal nearer than this is not drawn
BOX = 22.0  # the plankton repeats itself after that distance
WHITE, GREY, GOLD = (240, 240, 245), (130, 160, 185), (255, 225, 120)
GREEN = (110, 255, 140)
PANEL = (6, 24, 46)  # behind the texts
MARKS = "mtajTS★"  # on the sonar
TOUR = [  # of the submarine left alone: x, z, height over the bottom
    *((-5.0, -6.0, 5.0), (-13.0, -1.0, 4.0), (-25.0, 11.0, 5.0), (-13.0, 22.0, 6.0)),
    *((3.0, 19.0, 8.0), (19.0, 15.0, 9.0), (23.0, -7.0, 6.0), (7.0, -15.0, 5.0)),
]


class Photo:
    def __init__(self, score: int, caption: str, cells: list[tuple]) -> None:
        self.score, self.caption = score, caption
        self.cells = cells  # FRAME_W x FRAME_H cells: front, back, glyph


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


class DeepTank(TT3DViewStandAlone):
    BINDINGS = [
        Binding("up", "drive(0, 1)", "Swim"),
        Binding("down", "drive(0, -1)", "Back", show=False),
        Binding("left", "drive(1, -1)", "Turn"),
        Binding("right", "drive(1, 1)", "Turn", show=False),
        Binding("w", "drive(2, 1)", "Rise"),
        Binding("s", "drive(2, -1)", "Sink"),
        Binding("space", "photo", "Photo"),
        Binding("f", "feed", "Feed"),
        Binding("l", "lamp", "Lamp"),
        Binding("n", "night", "Night"),
        Binding("a", "album", "Album"),
        Binding("r", "new_roll", "New roll"),
    ]

    def __init__(self, *args, **kwargs) -> None:
        sizes = {
            "vertex_buffer_size": 32768,
            "uv_buffer_size": 16384,
            "primitive_buffer_size": 16384,
            "geometry_buffer_size": 1024,
            "transform_buffer_size": 1024,
        }
        super().__init__(*args, **sizes, **kwargs)

    def compose(self) -> ComposeResult:
        yield GameFooter(show_command_palette=False)

    def initialize(self) -> None:
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        glyph = find_glyph_indices_py
        zero = glm.vec3(0)
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), glyph(" "))
        self.uniforms: dict[int, set[str]] = {}
        self.clocks: list[int] = []  # materials that read the time
        # What every shader may read. A shader only gets the names it uses.
        self.common = {
            **{f"u_{name}": zero for name in ("up", "low", "high", "aim", "sun")},
            **{"u_fog": glm.vec2(0), "u_eye": 0.0, "u_day": 1.0, "u_lamp": 0.0},
            "u_blank": glyph(" "),
        }
        signs = {name: glyph(char) for name, char in zip("abc", "#%:")}
        ground_signs = zip(("right", "left", "colon", "wave"), "\\/:~")
        ground_signs = [*ground_signs, *zip(("star", "comma", "dot"), "*,.")]
        self.add(
            ground_mesh(),
            self.add_shader(
                *(GROUND_SRC, "ground"),
                u_shadows=[zero] * 6,
                u_relief=self.rc.texture_buffer.add_texture(
                    *(MAP, MAP, relief(), False, False, "bilinear")
                ),
                u_map=1.0 / MAP,
                **{f"u_{name}": glyph(char) for name, char in ground_signs},
            ),
        )
        rock = self.add_shader(
            *(STONE_SRC, "stone"),
            u_tone=glm.vec3(0.74, 0.70, 0.68),
            u_grain=glm.vec2(0.8, 0.8),
            **{f"u_{name}": sign for name, sign in signs.items()},
        )
        self.add(rocks_mesh(), rock)
        shafts, slabs = temple_meshes()
        for mesh, chars, grain in (
            (shafts, "|||", (0.8, 0.0)),
            (slabs, "=-=", (0.0, 0.8)),
        ):
            marble = self.add_shader(
                *(STONE_SRC, "stone"),
                u_tone=glm.vec3(1.0, 0.95, 0.82),
                u_grain=glm.vec2(*grain),
                **{f"u_{name}": glyph(char) for name, char in zip("abc", chars)},
            )
            self.add(mesh, marble)
        kelp = self.add_shader(KELP_SRC, "kelp", u_open=glyph("("), u_close=glyph(")"))
        self.add(kelp_mesh(), kelp)
        self.add(
            flat_quad(70.0, 0.0),
            self.add_shader(SURFACE_SRC, "surface", u_wave=glyph("~")),
        )
        self.open_water = self.add_shader(
            *(OPEN_SRC, "open_water"), u_view=glm.vec2(1), u_yaw=0.0
        )
        self.backdrop = self.add(unit_quad(), self.open_water)

        self.drawings = all_drawings()
        pixels, self.atlas_height = build_atlas(list(self.drawings.values()))
        atlas = self.rc.texture_buffer.add_texture(
            *(ATLAS_W, self.atlas_height, pixels, False, False, "nearest")
        )
        self.species_materials = [
            self.add_shader(
                *(SPRITE_SRC, "sprite", OVERLAY),
                u_atlas=atlas,
                u_frame=0.0,
                u_color=glm.vec3(species.color) / 255.0,
                u_glow=species.glow,
            )
            for species in SPECIES
        ]
        self.widths = [
            [self.drawings[kind, level, RIGHT].width for level in range(4)]
            for kind in range(len(SPECIES))
        ]
        self.camera.set_projectioninfo(
            fov_radians=glm.radians(80), dist_min=0.25, dist_max=90
        )

        self.rng = Random(4)
        self.clock = 0.0  # stops in the album
        self.guides: list[Guide] = []
        self.fish: list[Fish] = []
        self.populate()
        self.shark = next(f for f in self.fish if f.kind == SHARKS)
        self.food: list[list[float]] = []  # x, y, z, seconds left on the bottom
        self.feeding = 0
        self.hunt_at, self.hunt_until = (0.0, 0.0, 0.0), 0.0  # of the shark
        self.pellets = self.points(12, [self.point_material("*", (255, 210, 120))])
        bubbles = [self.point_material(g) for g in "○o•."]
        self.bubbles = self.points(7 * len(VENTS), bubbles)
        dust = [self.point_material(g, (70, 130, 150)) for g in ".'"]
        self.plankton = self.points(56, dust)
        self.plankton_at = [
            glm.vec3(*(self.rng.uniform(0, BOX) for _ in range(3)))
            for _ in self.plankton
        ]
        self.plankton_box: list[tuple | None] = [None] * len(self.plankton)

        self.eye = glm.vec3(0.0, ground(0.0, -17.0) + 5.0, -17.0)
        self.yaw, self.pitch, self.turning = 0.0, 0.0, 0.0
        self.velocity = glm.vec3(0)
        self.lean = glm.vec2(0)
        self.stick = [0.0, 0.0, 0.0]  # forward, right turn, up
        self.stick_until = [0.0, 0.0, 0.0]
        self.pressed_at = [-9.0, -9.0, -9.0]
        self.leg = 0  # of the tour
        self.cursor: glm.vec2 | None = None  # None: in the middle of the view
        self.lamp, self.night = 0.0, 0.0  # eased to the switches below
        self.lamp_on = self.night_on = False
        self.last_input = 0.0
        self.next_feed = 6.0  # attract mode
        self.state = "attract"
        self.new_roll()
        self.look()

    def add(self, shape: TT3DPolygon, material: int) -> TT3DPolygon:
        shape.material_id = material
        self.rc.append_root(shape)
        return shape

    def points(self, count: int, point_materials: list[int]) -> list:
        made = []
        for i in range(count):
            point = Prefab3D.unitary_Point()
            point.material_id = point_materials[i % len(point_materials)]
            point.transparent = True
            point.local_transform = AWAY
            self.rc.append_root(point)
            made.append(point)
        return made

    def new_roll(self) -> None:
        self.film, self.score = ROLL, 0
        self.photos: list[Photo] = []
        self.found: set[int] = set()  # species in the album
        self.shoot = False
        self.flash_at = -9.0
        self.note, self.note_until = "", 0.0

    def populate(self) -> None:
        """Schools of small fish, and a guide for each of the others."""
        for kind, count in COUNTS.items():
            size = 7 if kind == MINNOWS else 8 if kind == TETRAS else 1
            for i in range(count):
                if i % size == 0:
                    home = KELP if kind == ANGELS and i % 2 else TEMPLE
                    guide = Guide(kind, home)
                    self.guides.append(guide)
                    guide.x, guide.y, guide.z = self.habitat(guide)
                    guide.heading = self.rng.uniform(0, 2 * pi)
                    self.new_goal(guide)
                # Rows of three, each a little behind, beside and above the other.
                row, column = divmod(i % size, 3)
                offset = (
                    -1.3 * row - 0.5 * column,
                    1.4 * (column - 1),
                    0.5 * row - 0.4,
                )
                fish = Fish(kind, guide, offset if size > 1 else (0.0, 0.0, 0.0))
                fish.heading = guide.heading
                fish.x, fish.y, fish.z = guide.x, guide.y + fish.offset[2], guide.z
                self.fish.append(fish)
        dragon = self.guides[-1]
        dragon.out, dragon.until = False, 10.0

    def habitat(self, guide: Guide) -> tuple[float, float, float]:
        """A place where a species likes to be."""
        rng, kind = self.rng, guide.kind

        def ring(near, far, low, high, x=0.0, z=0.0):
            angle = rng.uniform(0, 2 * pi)
            radius = sqrt(rng.uniform(near * near, far * far))
            x, z = x + cos(angle) * radius, z + sin(angle) * radius
            return x, min(-1.5, ground(x, z) + rng.uniform(low, high)), z

        if kind == MINNOWS:
            return ring(13, 31, 2, 7)
        if kind == TETRAS:
            return ring(0, 21, 2, 9)
        if kind == ANGELS:
            return ring(2, 9, 1.5, 7, *guide.home)
        if kind == JELLIES:
            return ring(0, 7, 3, 16, *PIT)
        if kind == TURTLES:
            return ring(8, 30, 3, 14)
        if kind == SHARKS:
            # Round the crater, always the same way.
            angle = atan2(guide.z, guide.x) + 0.8
            radius = rng.uniform(19, 29)
            x, z = cos(angle) * radius, sin(angle) * radius
            return x, ground(x, z) + rng.uniform(4, 9), z
        return DRAGON_TOUR[min(guide.leg, len(DRAGON_TOUR) - 1)]

    def new_goal(self, guide: Guide) -> None:
        here = (guide.x, guide.y, guide.z)
        for _ in range(6):
            guide.goal = self.habitat(guide)
            if guide.kind == DRAGONS or not hidden(here, guide.goal):
                break
        guide.until = self.clock + self.rng.uniform(10, 18)

    def point_material(self, glyph: str, color=(170, 225, 255)) -> int:
        """Colored glyph over the scene: the cell keeps its background color."""
        cell = materials.StaticColorPy(
            *(True, False, True, (*color, 255), (0, 0, 0, 0)),
            find_glyph_indices_py(glyph),
            **OVERLAY,
        )
        return self.rc.material_buffer.add_static_color(cell)

    def add_shader(
        self, src: str, entry: str, options: dict | None = None, **own
    ) -> int:
        """Compile a shader, with the common uniforms that it reads."""
        uniforms = {n: v for n, v in self.common.items() if n in src} | own
        types = {
            name: (type(value[0]), len(value))
            if isinstance(value, list)
            else type(value)
            for name, value in uniforms.items()
        }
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
            **(options or {}),
        )
        material = self.rc.material_buffer.add_shader(shader)
        self.uniforms[material] = set(uniforms)
        if "tt_Time" in src:
            self.clocks.append(material)
        return material

    # --- Input ------------------------------------------------------------------------

    def wake(self) -> bool:
        """Note an input. False if it only started a roll or closed the album."""
        self.last_input = self.time_since_start()
        if self.state == "play":
            return True
        if self.state == "attract" or self.film == 0:
            self.new_roll()
            self.lamp_on = self.night_on = False
            self.note = "arrows: swim   w s: rise, sink   mouse: aim   click: photo"
            self.note_until = self.last_input + 8.0
        self.state = "play"
        return False

    def action_drive(self, axis: int, value: int) -> None:
        self.wake()
        now = self.last_input
        # The first press lasts until the key repeats; then each repeat is short.
        again = now - self.pressed_at[axis] < 0.3 and self.stick[axis] == value
        self.stick[axis] = float(value)
        self.stick_until[axis] = now + (0.15 if again else HOLD)
        self.pressed_at[axis] = now

    def action_photo(self) -> None:
        if self.wake() and self.film > 0:
            self.film -= 1
            self.shoot = True  # taken after the next render, before the overlays

    def action_feed(self) -> None:
        self.wake()
        self.throw_food()

    def action_lamp(self) -> None:
        self.wake()
        self.lamp_on = not self.lamp_on

    def action_night(self) -> None:
        self.wake()
        self.night_on = not self.night_on

    def action_album(self) -> None:
        if self.state == "album":
            self.wake()
        elif self.wake():
            self.state = "album"

    def action_new_roll(self) -> None:
        self.wake()
        self.new_roll()

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseMove):
            self.cursor = glm.vec2(event.x, event.y)
            if self.state != "attract":
                self.last_input = self.time_since_start()
        elif isinstance(event, events.MouseDown):
            self.cursor = glm.vec2(event.x, event.y)
            self.action_photo()
        elif isinstance(event, events.MouseScrollUp):
            self.action_drive(2, 1)
        elif isinstance(event, events.MouseScrollDown):
            self.action_drive(2, -1)

    # --- The submarine ----------------------------------------------------------------

    def pointer(self) -> glm.vec2:
        """The cell that the viewfinder and the lamp aim at."""
        if self.state == "attract":
            # Left alone, the head turns to the largest animal in view.
            boxes = [f.box for f in self.fish if f.box and f.level < 2]
            c, r, w, h = max(boxes, key=lambda b: b[2] * b[3], default=(0, 0, 0, 0))
            if w:
                return glm.vec2(c + w / 2, r + h / 2)
        if self.cursor is None or self.state == "attract":
            return glm.vec2(self.w / 2, self.h / 2)
        return self.cursor

    def sticks(self) -> tuple[float, float, float]:
        if self.state == "attract":
            return self.autopilot()
        now = self.time_since_start()
        forward, turn, up = (
            value if now < until else 0.0
            for value, until in zip(self.stick, self.stick_until)
        )
        return forward, turn, up

    def autopilot(self) -> tuple[float, float, float]:
        """Attract mode: round the crater, from a landmark to the next."""
        x, z, high = TOUR[self.leg]
        dx, dz = x - self.eye.x, z - self.eye.z
        if hypot(dx, dz) < 4.0:
            self.leg = (self.leg + 1) % len(TOUR)
        turn = half_turn(atan2(dx, dz) - self.yaw)
        up = ground(self.eye.x, self.eye.z) + high - self.eye.y
        forward = 0.55 if abs(turn) < 1.0 else 0.2
        return forward, max(-0.7, min(0.7, turn * 1.2)), max(-0.5, min(0.5, up * 0.4))

    def drive(self, dt: float) -> None:
        forward, turn, up = self.sticks()
        self.turning += (turn * TURN - self.turning) * min(1.0, dt * 5.0)
        self.yaw += self.turning * dt
        ahead = glm.vec3(sin(self.yaw), 0, cos(self.yaw))
        goal = ahead * (forward * SPEED * (1.0 if forward > 0 else 0.5))
        goal.y = up * RISE
        self.velocity += (goal - self.velocity) * min(1.0, dt * 1.8)
        eye = self.eye + self.velocity * dt
        # The cliffs, the rocks, the bottom and the surface.
        far = hypot(eye.x, eye.z)
        if far > RIM:
            eye.x, eye.z = eye.x * RIM / far, eye.z * RIM / far
        for x, z, radius, top in OBSTACLES:
            reach = radius + 1.4
            gap = hypot(eye.x - x, eye.z - z)
            if eye.y < top + 1.2 and 1e-3 < gap < reach:
                eye.x, eye.z = (
                    x + (eye.x - x) * reach / gap,
                    z + (eye.z - z) * reach / gap,
                )
        floor = ground(eye.x, eye.z) + 1.6
        floor = max(floor, ground(eye.x + ahead.x * 2.5, eye.z + ahead.z * 2.5) + 1.0)
        eye.y = min(-1.2, max(eye.y, floor))
        self.eye = eye
        # The nose follows the way up or down, and the head follows the mouse.
        nose = max(-0.3, min(0.3, -self.velocity.y * 0.08))
        self.pitch += (nose - self.pitch) * min(1.0, dt * 3.0)
        at = self.pointer()
        lean = glm.vec2(
            (at.x / self.w - 0.5) * 2 * LEAN[0], (at.y / self.h - 0.5) * 2 * LEAN[1]
        )
        self.lean += (lean - self.lean) * min(
            1.0, dt * (1.0 if self.state == "attract" else 4.0)
        )

    def look(self) -> None:
        """Place the camera, and keep what puts a drawing on whole cells."""
        self.w, self.h = max(self.size.width, 3), max(self.size.height, 3)
        camera = self.camera
        camera.move_at(self.eye)
        camera.set_yaw_pitch(self.yaw + self.lean.x, self.pitch + self.lean.y)
        self.right, self.up = camera.right_vector(), camera.up_vector()
        self.forward = camera.direction_vector()
        self.p00 = camera.perspective_matrix[0][0]
        self.p11 = camera.perspective_matrix[1][1]
        at = self.pointer()
        aim = glm.vec3(
            (2 * (at.x + 0.5) / self.w - 1) / self.p00,
            (1 - 2 * (at.y + 0.5) / self.h) / self.p11,
            1.0,
        )
        self.aim = glm.normalize(aim)  # seen from the camera
        self.aim_at = self.right * self.aim.x + self.up * self.aim.y
        self.aim_at += self.forward * self.aim.z  # in the world

    def place(self, column: float, row: float, depth: float) -> glm.mat4:
        """Origin at the corner of a cell, one unit per cell, at this depth."""
        w, h, p00, p11 = self.w, self.h, self.p00, self.p11
        x, y = (2 * column / w - 1) * depth / p00, (1 - 2 * row / h) * depth / p11
        origin = self.eye + self.right * x + self.up * y + self.forward * depth
        return glm.mat4(
            glm.vec4(self.right * (2 * depth / (w * p00)), 0),
            glm.vec4(self.up * (2 * depth / (h * p11)), 0),
            glm.vec4(self.forward, 0),
            glm.vec4(origin, 1),
        )

    # --- Simulation -------------------------------------------------------------------

    def throw_food(self) -> None:
        """Six pellets, some meters ahead, where the viewfinder aims."""
        for i in range(6):
            at = self.eye + self.aim_at * (5.5 + 0.4 * (i % 3))
            at += self.right * (0.5 * (i - 2.5)) + self.up * (0.3 * (i * 7 % 3))
            at.y = min(-1.0, max(at.y, ground(at.x, at.z) + 0.5))
            self.food.append([at.x, at.y, at.z, 12.0])
        del self.food[: -len(self.pellets)]

    def update_step(self, delta_time: float) -> None:
        dt = min(delta_time, 0.1)
        t = self.time_since_start()
        if self.state != "attract" and t - self.last_input > IDLE:
            self.state = "attract"
            self.lamp_on = self.night_on = False
        self.lamp = toward(self.lamp, float(self.lamp_on), dt * 4)
        self.night = toward(self.night, float(self.night_on), dt * 1.2)
        if self.state != "album":
            self.clock += dt
            self.drive(dt)
            self.look()
            if self.state == "attract" and self.clock >= self.next_feed:
                self.next_feed = self.clock + 14.0
                self.throw_food()
            self.move_food(dt)
            for guide in self.guides:
                self.move_guide(guide, dt)
            feeding = 0
            for fish in self.fish:
                self.move_fish(fish, dt)
                feeding += fish.mood == "feed" and fish.kind != SHARKS
            self.feeding = feeding
            if feeding >= FULL and self.food:
                x, y, z, _ = self.food[0]
                self.hunt_at, self.hunt_until = (x, y + 0.5, z), self.clock + 8.0
        self.look()
        for fish in self.fish:
            self.show_fish(fish)
        self.place_points()
        self.send_uniforms()

    def move_food(self, dt: float) -> None:
        for pellet in self.food:
            # It sinks, then stays some seconds on the bottom.
            if pellet[1] > ground(pellet[0], pellet[2]) + 0.3:
                pellet[1] -= 0.4 * dt
            else:
                pellet[3] -= dt
        self.food = [p for p in self.food if p[3] > 0]

    def move_guide(self, guide: Guide, dt: float) -> None:
        if not guide.out:
            if self.clock < guide.until:
                return
            # The sea dragon comes out of the pit.
            guide.out, guide.leg, guide.heading = True, 0, 3.6
            guide.x, guide.y, guide.z = PIT[0], ground(*PIT) + 1.5, PIT[1]
            self.new_goal(guide)
        dx, dz = guide.goal[0] - guide.x, guide.goal[2] - guide.z
        if dx * dx + dz * dz < 9.0 or self.clock > guide.until:
            guide.leg += 1
            if guide.kind == DRAGONS and guide.leg >= len(DRAGON_TOUR):
                guide.out, guide.until = False, self.clock + DRAGON_EVERY
                return
            self.new_goal(guide)
            dx, dz = guide.goal[0] - guide.x, guide.goal[2] - guide.z
        speed = SPECIES[guide.kind].speed
        rate = (0.6 if guide.kind == SHARKS else 0.9) * dt
        turn = half_turn(atan2(dx, dz) - guide.heading)
        guide.heading += max(-rate, min(rate, turn))
        guide.x += sin(guide.heading) * speed * dt
        guide.z += cos(guide.heading) * speed * dt
        guide.y = toward(guide.y, guide.goal[1], 0.45 * speed * dt)
        for x, z, radius, top in OBSTACLES:
            reach = radius + 1.5
            gap = hypot(guide.x - x, guide.z - z)
            if guide.y < top + 1.0 and 1e-3 < gap < reach:
                guide.x = x + (guide.x - x) * reach / gap
                guide.z = z + (guide.z - z) * reach / gap
        guide.y = min(-1.0, max(guide.y, ground(guide.x, guide.z) + 1.2))

    def move_fish(self, fish: Fish, dt: float) -> None:
        guide, species = fish.guide, fish.species
        if not guide.out:
            fish.y = -200.0
            return
        if fish.y < -100.0:
            fish.x, fish.y, fish.z = guide.x, guide.y, guide.z
        ahead, right, up = fish.offset
        s, c = sin(guide.heading), cos(guide.heading)
        gx, gz = guide.x + s * ahead + c * right, guide.z + c * ahead - s * right
        gy = guide.y + up + 0.12 * sin(self.clock * 1.3 + fish.phase)
        haste, fish.mood = 1.0, "cruise"
        ex, ey, ez = self.eye
        if fish.kind in (MINNOWS, TETRAS):
            shark = self.shark
            danger = (shark.x - fish.x) ** 2 + (shark.z - fish.z) ** 2 < 30
            if danger and shark.mood == "feed" and abs(shark.y - fish.y) < 4:
                fish.mood, haste = "flee", 3.0
                gx, gz = (
                    fish.x + (fish.x - shark.x) * 3,
                    fish.z + (fish.z - shark.z) * 3,
                )
                gy = fish.y + (1.5 if fish.offset[2] > 0 else -1.5)
            elif self.food:
                near = min(
                    self.food,
                    key=lambda p: (
                        (p[0] - fish.x) ** 2
                        + (p[1] - fish.y) ** 2
                        + (p[2] - fish.z) ** 2
                    ),
                )
                gap = hypot(near[0] - fish.x, near[1] - fish.y, near[2] - fish.z)
                if gap < 26:
                    fish.mood, haste = "feed", 2.5
                    # Round the food, each from its own side; then a moment to swallow.
                    gx = near[0] + 0.6 * sin(fish.phase)
                    gy, gz = near[1], near[2] + 0.6 * cos(fish.phase)
                    if gap < 1.0 and self.clock - fish.ate_at > 1.5:
                        self.food.remove(near)
                        fish.ate_at = self.clock
        elif fish.kind == SHARKS and self.clock < self.hunt_until:
            # The shark does not come for the food, but for those who eat it.
            fish.mood, haste = "feed", 1.8
            gx, gy, gz = self.hunt_at
            # It goes on from there.
            guide.x, guide.y, guide.z, guide.heading = (
                fish.x,
                fish.y,
                fish.z,
                fish.heading,
            )
        elif species.shy and self.lamp > 0.5:
            gap = hypot(fish.x - ex, fish.z - ez)
            if gap < 18:
                fish.mood, haste = "flee", 2.5
                gx = fish.x + (fish.x - ex) / max(gap, 0.1) * 8
                gz = fish.z + (fish.z - ez) / max(gap, 0.1) * 8
        dx, dy, dz = gx - fish.x, gy - fish.y, gz - fish.z
        gap = sqrt(dx * dx + dy * dy + dz * dz)
        if gap > 1e-4:
            step = min(gap, (species.speed * 1.5 + 0.5) * haste * dt) / gap
            fish.x, fish.y, fish.z = (
                fish.x + dx * step,
                fish.y + dy * step,
                fish.z + dz * step,
            )
        # Not in the porthole.
        dx, dy, dz = fish.x - ex, fish.y - ey, fish.z - ez
        near = sqrt(dx * dx + dy * dy + dz * dz)
        if 1e-3 < near < 3.0:
            fish.x, fish.y, fish.z = (
                ex + dx * 3 / near,
                ey + dy * 3 / near,
                ez + dz * 3 / near,
            )
        want = atan2(gx - fish.x, gz - fish.z) if gap > 0.8 else guide.heading
        turn = half_turn(want - fish.heading)
        fish.heading += max(-5 * dt, min(5 * dt, turn))

    # --- From the world to the cells --------------------------------------------------

    def show_fish(self, fish: Fish) -> None:
        """Choose the drawing of an animal, and put it on the cells it covers."""
        dx, dy, dz = fish.x - self.eye.x, fish.y - self.eye.y, fish.z - self.eye.z
        right, up, forward = self.right, self.up, self.forward
        depth = dx * forward.x + dy * forward.y + dz * forward.z
        if not NEAREST < depth < FOG[1]:
            self.drop(fish)
            return
        w, h = self.w, self.h
        cells = self.p00 * w / (2 * depth)  # for one unit of the world
        column = (dx * right.x + dy * right.y + dz * right.z) * cells + w / 2
        row = h / 2 - (dx * up.x + dy * up.y + dz * up.z) * self.p11 * h / (2 * depth)
        # The size: the drawing that is as wide as the animal looks from here. It
        # changes a little late, not to flicker between two sizes.
        species, widths = fish.species, self.widths[fish.kind]
        wanted = species.length * cells
        level = fish.level
        while level > 0 and widths[level - 1] <= wanted * 1.25:
            level -= 1
        while level < 3 and widths[level] > wanted * 1.45:
            level += 1
        side = RIGHT
        if species.turns:
            hx, hz = sin(fish.heading), cos(fish.heading)
            away = (hx * dx + hz * dz) / max(hypot(dx, dz), 1e-3)
            limit = 0.74 if fish.side in (FRONT, BACK) else 0.88
            if away < -limit:
                side = FRONT
            elif away > limit:
                side = BACK
            elif hx * right.x + hz * right.z < 0:
                side = LEFT
        fish.level, fish.side = level, side
        drawing = self.drawings[fish.kind, level, side]
        column = round(column - drawing.width / 2)
        row = round(row - drawing.height / 2)
        if not (-drawing.width < column < w and -drawing.height < row < h):
            self.drop(fish)
            return
        if fish.drawing is not drawing:
            self.drop(fish)
            fish.drawing = drawing
            fish.shape = drawing.free.pop() if drawing.free else self.new_shape(drawing)
        fish.shape.set_local_transform(self.place(column, row, depth))
        fish.box = (column, row, drawing.width, drawing.height)

    def new_shape(self, drawing: Drawing) -> TT3DPolygon:
        shape = sprite_mesh(drawing, self.atlas_height)
        shape.local_transform = AWAY
        return self.add(shape, self.species_materials[drawing.kind])

    def drop(self, fish: Fish) -> None:
        """Out of the view: its mesh is free for another animal."""
        if fish.shape is not None:
            fish.shape.set_local_transform(AWAY)
            fish.drawing.free.append(fish.shape)
            fish.shape = fish.drawing = None
        fish.box = None

    def place_points(self) -> None:
        for i, point in enumerate(self.pellets):
            at = (
                glm.translate(glm.vec3(*self.food[i][:3]))
                if i < len(self.food)
                else AWAY
            )
            point.set_local_transform(at)
        for i, point in enumerate(self.bubbles):
            x, z = VENTS[i % len(VENTS)]
            floor = ground(x, z)
            rise = (self.clock * (0.9 + 0.2 * (i % 3)) + i * 2.3) % -floor
            x += 0.25 * sin(self.clock * 2 + i) + 0.05 * rise * sin(i * 1.7)
            z += 0.25 * cos(self.clock * 1.6 + i) + 0.05 * rise * cos(i * 1.7)
            point.set_local_transform(glm.translate(glm.vec3(x, floor + rise, z)))
        # The plankton is the same everywhere: each grain moves to the copy of its
        # place that is the nearest to the eye.
        for i, base in enumerate(self.plankton_at):
            copy = glm.round((self.eye - base) / BOX)
            key = (copy.x, copy.y, copy.z)
            if key != self.plankton_box[i]:
                self.plankton_box[i] = key
                self.plankton[i].set_local_transform(glm.translate(base + copy * BOX))

    def send_uniforms(self) -> None:
        turned = glm.mat3(self.camera.view_matrix_3D())
        day = 1.0 - 0.85 * self.night
        # The deeper the eye, the darker the water around it.
        light = (0.2 + 0.8 * day) * (0.3 + 0.7 / (1.0 + (self.eye.y * 0.06) ** 2))
        shadows = []
        for guide in (self.shark.guide, *self.guides[:5]):
            high = guide.y - ground(guide.x, guide.z)
            wide = SPECIES[guide.kind].length * 0.4 if guide.kind > ANGELS else 1.8
            wide *= max(0.0, 1.0 - high / 16.0) * guide.out
            # The sun is not right above.
            x, z = guide.x - SUN.x / SUN.y * high, guide.z - SUN.z / SUN.y * high
            shadows.append(glm.vec3(x, z, wide * wide))
        values = {
            "u_up": turned[1],
            "u_sun": turned * SUN,
            "u_low": glm.vec3(0.015, 0.10, 0.24) * light,
            "u_high": glm.vec3(0.10, 0.50, 0.72) * light,
            "u_fog": glm.vec2(1.0, FOG[0]) / (FOG[1] - FOG[0]),
            "u_eye": float(self.eye.y),
            "u_day": day,
            "u_lamp": self.lamp * 1.1,
            "u_aim": self.aim,
            "u_shadows": shadows,
            "u_view": glm.vec2(2 / self.p00, 2 / self.p11),
            "u_yaw": self.yaw + self.lean.x,
        }
        set_uniform = self.rc.material_buffer.set_shader_uniform
        for material, names in self.uniforms.items():
            for name in names & values.keys():
                set_uniform(material, name, values[name])
        for material, species in zip(self.species_materials, SPECIES):
            frame = int(self.clock / species.seconds) % 2
            set_uniform(material, "u_frame", frame * STRIDE / ATLAS_W)
        self.backdrop.set_local_transform(self.on_screen(0.9995))

    def on_screen(self, depth: float) -> glm.mat4:
        """Place a unit quad on the whole view."""
        unclip = glm.inverse(
            self.camera.perspective_matrix * self.camera.view_matrix_3D()
        )

        def corner(x, y):
            at = unclip * glm.vec4(x, y, depth, 1)
            return glm.vec3(at.xyz) / at.w

        origin = corner(-1, -1)
        right, up = corner(1, -1) - origin, corner(-1, 1) - origin
        return glm.mat4(
            glm.vec4(right, 0),
            glm.vec4(up, 0),
            # Never in the plane of the quad: the normals need an inverse.
            glm.vec4(glm.normalize(glm.cross(right, up)), 0),
            glm.vec4(origin, 1),
        )

    # --- Photos -----------------------------------------------------------------------

    def frame_at(self) -> tuple[int, int]:
        """Top left cell of the viewfinder, kept inside the view."""
        at = self.pointer()
        column = int(at.x) - FRAME_W // 2
        row = int(at.y) - FRAME_H // 2
        return (
            max(1, min(self.w - FRAME_W - 1, column)),
            max(1, min(self.h - FRAME_H - 2, row)),
        )

    def light_on(self, fish: Fish) -> float:
        """How well an animal shows, from 0 to 1: the sun, the lamp, its own glow."""
        to = glm.vec3(fish.x, fish.y, fish.z) - self.eye
        far = glm.length(to)
        cone = min(1.0, max(0.0, (glm.dot(to / far, self.aim_at) - 0.90) * 12.0))
        lamp = self.lamp * 1.1 * cone * cone / (1.0 + far * far * 0.005)
        sun = sunlight(fish.y, 1.0 - 0.85 * self.night)
        return min(1.0, 0.2 + sun * 1.2 + lamp + fish.species.glow)

    def rate(self) -> tuple[int, str]:
        """Score and caption of what is in the viewfinder."""
        left, top = self.frame_at()
        total, best, eye = 0.0, {}, tuple(self.eye)
        self.rated: set[int] = set()
        for fish in self.fish:
            if fish.box is None:
                continue
            column, row, w, h = fish.box
            wide = min(left + FRAME_W, column + w) - max(left, column)
            tall = min(top + FRAME_H, row + h) - max(top, row)
            if wide <= 0 or tall <= 0:
                continue
            inside = wide * tall / min(w * h, FRAME_W * FRAME_H)
            if inside < 0.4 or hidden(eye, (fish.x, fish.y, fish.z)):
                continue
            off = abs(column + w / 2 - left - FRAME_W / 2) / FRAME_W
            off += abs(row + h / 2 - top - FRAME_H / 2) / FRAME_H
            species = fish.species
            name = species.name
            pose = 1.0
            if fish.side == FRONT and fish.level < 2:
                name, pose = f"{name} head-on", 1.5
            elif fish.side == BACK:
                pose = 0.7
            worth = species.points * inside * SIZES[fish.level] * pose
            worth *= self.light_on(fish) * (1.3 - 0.8 * off)
            # The first photo of a species counts twice.
            worth *= 1 + (fish.kind not in self.found)
            self.rated.add(fish.kind)
            total += worth
            if worth > best.get(species.name, (0, ""))[0]:
                best[species.name] = (worth, name, species.points)
        if not best:
            return 0, "nothing alive"
        names = [name for _, name, _ in sorted(best.values(), key=lambda b: -b[2])]
        bonus = 1 + 0.5 * (len(names) - 1)
        caption = " + ".join(names[:2]) + (f" x{bonus:g}" if bonus > 1 else "")
        if self.rated - self.found:
            caption = f"new! {caption}"
        return round(total * bonus), caption

    def take_photo(self) -> None:
        score, caption = self.rate()
        left, top = self.frame_at()
        cells = []
        for r in range(FRAME_H):
            for c in range(FRAME_W):
                cell = self.rc.drawing_buffer.get_canvas_cell(top + r, left + c)
                front = (cell["f_r"], cell["f_g"], cell["f_b"], 255)
                back = (cell["b_r"], cell["b_g"], cell["b_b"], 255)
                cells.append((front, back, cell["glyph"]))
        self.found |= self.rated
        self.photos.append(Photo(score, caption, cells))
        self.photos.sort(key=lambda photo: -photo.score)
        self.score += score
        now = self.time_since_start()
        self.flash_at = now
        self.note, self.note_until = f"+{score}  {caption}", now + 2.5
        if self.film == 0:
            self.state = "album"

    # --- Drawing ----------------------------------------------------------------------

    def before_render_step(self) -> None:
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(6, 6, 6)
        self.rc.drawing_buffer.set_bit_size_back(6, 6, 6)
        for material in self.clocks:
            self.rc.material_buffer.set_shader_time(material, self.clock)

    def post_render_step(self) -> None:
        if self.shoot:
            self.shoot = False
            self.take_photo()
        if self.state == "attract":
            self.write(
                1, 1, ("DEEP TANK  ", GOLD), ("press a key: dive with 12 photos", WHITE)
            )
        elif self.state == "album":
            self.draw_album()
        else:
            self.draw_viewfinder()
            self.draw_sonar()
            self.draw_status()

    def draw_status(self) -> None:
        film = f"FILM {self.film}/{ROLL}"
        depth = f"   DEPTH {-self.eye.y:2.0f} m"
        lamp = "   LAMP" if self.lamp_on else ""
        # One letter per species, as on the sonar: bright when it is in the album.
        found = [
            (mark, SPECIES[kind].color if kind in self.found else (60, 80, 100))
            for kind, mark in enumerate(MARKS)
        ]
        self.write(
            *(1, 1, (film, GOLD), (f"   SCORE {self.score}   ", WHITE), *found),
            *((depth, GREY), (lamp, GOLD)),
        )
        if self.time_since_start() < self.note_until:
            self.write(2, 1, (self.note, GREEN))

    def draw_viewfinder(self) -> None:
        left, top = self.frame_at()
        age = self.time_since_start() - self.flash_at
        text, right, bottom = self.rc.draw_text, left + FRAME_W - 1, top + FRAME_H - 1
        if age < 0.12:  # the flash
            for r in range(FRAME_H):
                text(top + r, left, " " * FRAME_W, WHITE, (235, 240, 255))
            return
        for row, first, last in ((top, "┏━━", "━━┓"), (bottom, "┗━━", "━━┛")):
            text(row, left, first, WHITE)
            text(row, right - 2, last, WHITE)
        for row in (top + 1, bottom - 1):
            text(row, left, "┃", WHITE)
            text(row, right, "┃", WHITE)
        text(top + FRAME_H // 2, left + FRAME_W // 2, "+", GOLD)

    def draw_sonar(self) -> None:
        """The crater from above, the way ahead at the top: one letter per school."""
        left, top = self.w - 16, self.h - 11
        if left < FRAME_W or top < 4:
            return
        text = self.rc.draw_text
        text(top, left, "╭─ sonar ─────╮", GREY, PANEL)
        for row in range(1, 8):
            text(top + row, left, "│             │", GREY, PANEL)
        text(top + 8, left, "╰─────────────╯", GREY, PANEL)
        s, c = sin(self.yaw), cos(self.yaw)
        for guide in self.guides:
            dx, dz = guide.x - self.eye.x, guide.z - self.eye.z
            column = round((dx * c - dz * s) / 6.0)
            row = round(-(dx * s + dz * c) / 11.0)
            if guide.out and abs(column) <= 6 and abs(row) <= 3:
                color = SPECIES[guide.kind].color
                text(top + 4 + row, left + 7 + column, MARKS[guide.kind], color, PANEL)
        text(top + 4, left + 7, "▲", WHITE, PANEL)

    def draw_album(self) -> None:
        """The best photos, as large as they were taken."""
        w, h = self.w, self.h
        across = max(1, min(3, w // (FRAME_W + 2)))
        down = max(1, min(2, (h - 4) // (FRAME_H + 3)))
        left = (w - across * (FRAME_W + 2)) // 2
        over = self.film == 0
        title = f"ALBUM   SCORE {self.score}   {len(self.found)}/{len(SPECIES)} species"
        more = "  space: new roll" if over else "  a: back to the dive"
        self.write(1, left, (title, GOLD), (more, WHITE))
        if not self.photos:
            self.write(3, left, ("no photo yet", WHITE))
        for i, photo in enumerate(self.photos[: across * down]):
            x, y = left + i % across * (FRAME_W + 2), 3 + i // across * (FRAME_H + 3)
            blank = " " * FRAME_W
            self.rc.draw_text(y, x, f"┌{'─' * FRAME_W}┐", WHITE, (30, 34, 44))
            for r in range(FRAME_H):
                self.rc.draw_text(y + 1 + r, x, f"│{blank}│", WHITE, (30, 34, 44))
            self.rc.draw_text(
                y + 1 + FRAME_H, x, f"└{'─' * FRAME_W}┘", WHITE, (30, 34, 44)
            )
            for k, (front, back, glyph) in enumerate(photo.cells):
                r, c = divmod(k, FRAME_W)
                self.rc.drawing_buffer.set_canvas_cell(
                    y + 1 + r, x + 1 + c, front, back, glyph
                )
            label = f" {photo.score}  {photo.caption} "[: FRAME_W - 2]
            self.rc.draw_text(y + 1 + FRAME_H, x + 2, label, GOLD, (30, 34, 44))

    def write(self, row: int, column: int, *parts) -> None:
        """Write ``(text, color)`` parts one after the other.

        Row 0 stays free: the frame rate bar of the launcher covers it.
        """
        for text, color in parts:
            self.rc.draw_text(row, column, text, color, PANEL)
            column += len(text)


AWAY = glm.translate(glm.vec3(0, -500, 0))  # far below the crater


class DeepTankApp(App):
    TITLE = "tt3de deep tank"
    SUB_TITLE = "arrows: swim · click: photo · f: feed · l: lamp"

    def compose(self) -> ComposeResult:
        yield Header()
        yield DeepTank()


if __name__ == "__main__":
    app = DeepTankApp()
    app._disable_tooltips = True
    app.run()
