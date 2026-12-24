# -*- coding: utf-8 -*-
"""Contour glider: a paper plane brings the mail, over a map drawn with contour lines.

- **left** / **right**: bank; **down** / **up**: climb / dive;
- **mouse**: hold a button, and the plane flies towards the pointer;
- **space**: drop a letter; **c**: camera behind, on the nose, or above, as a map;
- **t**: sunset, night, dawn, noon; **r**: start again.

There is no engine. A dive gives speed, a climb spends it. Look for warm air: it rises in
columns of ``^``, and where the wind meets a slope. Nine villages wait for a letter: drop it
inside the ring of dots. A village that has its mail sends you up again.

How it works: the mesh is the map. The height and the light of each point are written in
its UVs, so the shader knows the exact height of every cell of the terminal. From the
normal it also knows how the height changes from one cell to the next: that gives the
place of a contour line, and its direction, ``─ │ ╱ ╲``. The terrain is a sum of sines that
repeats itself, cut in tiles, and each tile moves to be near the plane: there is no border.

Run:
    uv run python demos/3d/contour_glider.py

Expected performance (``scripts/dev_demo_bench.py``, release build, Apple silicon):
median 0.92 ms and p99 1.05 ms per frame at 120x40, 1.55 ms and 1.68 ms at 200x56.
The budget is a p99 of 2 ms at 120x40.
"""

from __future__ import annotations

from collections.abc import Iterable
from math import atan2, cos, exp, hypot, pi, sin, tan
from random import Random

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

Color = tuple[int, int, int]

# --- The world -----------------------------------------------------------------------

SIZE = 96.0  # the map repeats itself after that distance
TOP = 10.0  # height of the terrain where ``relief`` is 1
CELLS, TILES = 48, 4  # squares of the mesh, and tiles, along one side of the map
SEA = 0.02
LEVELS = 14  # contour lines from 0 to 1
SUN = glm.normalize(glm.vec3(-0.55, 0.62, 0.60))  # for the light written in the mesh
WIND = glm.normalize(glm.vec3(1.0, 0.0, 0.35))
METERS = 25  # shown for one unit
RING = 3.0  # around a village


def relief(x: float, z: float) -> float:
    """Height of the ground, 0 for the sea. Every period divides the size of the map."""
    k = 2 * pi / SIZE
    x, z = x * k, z * k
    h = 0.5 * sin(x + 1) * cos(z * 2) + 0.35 * sin(x * 3 + z)
    h += 0.25 * cos(z * 4 - x * 2) + 0.12 * sin(x * 7) * sin(z * 6)
    return max(0.0, h * 0.7 + 0.22)


def ground(x: float, z: float) -> float:
    return relief(x, z) * TOP


def slope(x: float, z: float) -> tuple[float, float]:
    """How the ground rises along x and along z."""
    e = 0.4
    return (
        (ground(x + e, z) - ground(x - e, z)) / (2 * e),
        (ground(x, z + e) - ground(x, z - e)) / (2 * e),
    )


def sunlight(x: float, z: float) -> float:
    a, b = slope(x, z)
    return max(0.0, glm.dot(glm.normalize(glm.vec3(-a * 1.4, 1, -b * 1.4)), SUN))


def around(a: float, b: float) -> float:
    """From a to b, the short way on a map that repeats itself."""
    return (b - a + SIZE / 2) % SIZE - SIZE / 2


def away(a: glm.vec3, b: glm.vec3) -> float:
    return hypot(around(a.x, b.x), around(a.z, b.z))


def best_places(count: int, apart: float, note) -> list[glm.vec3]:
    """The best places of the map for a note, at some distance from each other."""
    places = [(x * 1.5, z * 1.5) for x in range(64) for z in range(64)]
    chosen: list[glm.vec3] = []
    for x, z in sorted(places, key=lambda p: -note(*p)):
        place = glm.vec3(x, ground(x, z), z)
        if all(away(place, other) > apart for other in chosen):
            chosen.append(place)
            if len(chosen) == count:
                break
    return chosen


def for_a_village(x: float, z: float) -> float:
    """Flat meadows, not far from the sea."""
    h = relief(x, z)
    return -hypot(*slope(x, z)) - 9 * max(0.0, 0.12 - h) - 3 * max(0.0, h - 0.28)


def for_warm_air(x: float, z: float) -> float:
    """Sunny slopes, at half height."""
    return sunlight(x, z) - abs(relief(x, z) - 0.38)


VILLAGES = best_places(9, 21.0, for_a_village)
COLUMNS = best_places(7, 24.0, for_warm_air)
COLUMN_TOP = 16.0  # height of the warm air above the ground


def lift(at: glm.vec3) -> float:
    """Vertical speed of the air."""
    clear = at.y - ground(at.x, at.z)
    a, b = slope(at.x, at.z)
    up = 2.2 * max(0.0, a * WIND.x + b * WIND.z) * exp(-max(0.0, clear) / 5)
    if clear < COLUMN_TOP:
        for column in COLUMNS:
            d = away(at, column)
            if d < 14:
                up += 2.6 * exp(-d * d / 30)
    return up


# --- The plane -----------------------------------------------------------------------

CRUISE = 6.5
PULL = 5.0  # what a slope of the path gives or takes


class Glider:
    """The flight, without any drawing."""

    def __init__(self, at: glm.vec3, heading: float) -> None:
        self.at = glm.vec3(at)
        self.heading = heading
        self.speed = CRUISE
        self.bank = 0.0
        self.climb = 0.0  # angle of the path
        self.rising = 0.0  # vertical speed, air included

    @property
    def forward(self) -> glm.vec3:
        return glm.vec3(sin(self.heading), 0, cos(self.heading))

    @property
    def velocity(self) -> glm.vec3:
        flat = self.forward * cos(self.climb) * self.speed
        return glm.vec3(flat.x, self.rising, flat.z)

    @property
    def clearance(self) -> float:
        return self.at.y - ground(self.at.x, self.at.z)

    def step(self, dt: float, right: float, up: float) -> None:
        """Fly, with the stick from -1 to 1 on both axes."""
        self.bank += (right * 0.9 - self.bank) * min(1.0, dt * 3.5)
        self.heading += 1.5 * sin(self.bank) * dt
        goal = up * 0.6 - 0.075
        # The air is dense near the ground: the nose goes up by itself.
        ahead = self.at + self.forward * 2.5
        clear = min(self.clearance, self.at.y - ground(ahead.x, ahead.z))
        if clear < 2.5:
            goal = max(goal, -0.25) + (2.5 - clear) * 0.28
        # Too slow to climb: the nose goes down.
        goal = min(goal, (self.speed - 3.2) * 0.35)
        self.climb += (goal - self.climb) * min(1.0, dt * 3.0)
        drag = 0.0088 * self.speed**2 + 0.10 * self.bank**2
        self.speed += (-PULL * sin(self.climb) - drag) * dt
        self.speed = min(16.0, max(2.5, self.speed))
        # Below some speed the wings do not carry any more.
        stall = 0.6 * max(0.0, 4.4 - self.speed)
        self.rising = self.speed * sin(self.climb) + lift(self.at) - stall
        self.at = self.at + self.velocity * dt
        # Thin air: no way out of the map by the top.
        self.at.y = min(self.at.y, 26.0)
        self.at.x %= SIZE
        self.at.z %= SIZE


class Letter:
    def __init__(self, at: glm.vec3, velocity: glm.vec3) -> None:
        self.at, self.velocity = glm.vec3(at), velocity * 0.9
        self.age = 0.0
        self.down = False

    def step(self, dt: float) -> None:
        if self.down:
            return
        self.age += dt
        slow = exp(-0.5 * dt)
        v = self.velocity
        self.velocity = glm.vec3(v.x * slow, max(-5.0, v.y - 7 * dt), v.z * slow)
        self.at = self.at + self.velocity * dt
        floor = ground(self.at.x, self.at.z)
        if self.at.y <= floor:
            self.at.y, self.down = floor, True


def landing(at: glm.vec3, velocity: glm.vec3) -> glm.vec3:
    """Where a letter would land if it was dropped now."""
    letter = Letter(at, velocity)
    for _ in range(60):
        letter.step(0.12)
        if letter.down:
            break
    return letter.at


# --- Shaders -------------------------------------------------------------------------

TOPO_SRC = """
def topo(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    h: float = tt_TexCoord0.x
    p: vec3 = tt_ViewPos
    n: vec3 = -normalize(tt_Normal)
    d: float = length(p)
    fog: float = clamp(d * u_fog.x - u_fog.y, 0.0, 1.0)
    clear: float = 1.0 - fog
    # Place on the map.
    w: vec2 = vec2(dot(p, u_east), dot(p, u_north)) + u_eye
    c: vec4 = tt_texture(u_palette, vec2(clamp(h, 0.0, 0.99), 0.5))
    l: float = tt_TexCoord0.y
    # The shadow of the plane is right below it: it shows the altitude.
    q: vec2 = w - u_plane
    if dot(q, q) < 0.35:
        l = l * 0.25
    # The nearest village lights the ground at night.
    v: vec2 = w - vec2(u_village.x, u_village.y)
    e: float = length(v)
    g: float = u_night * 1.1 / (1.0 + e * e * 0.35)
    r: vec3 = vec3(c.x * (u_shade.x + u_sun.x * l + g), c.y * (u_shade.y + u_sun.y * l + g * 0.75), c.z * (u_shade.z + u_sun.z * l + g * 0.35))
    # Far away the ground has the color of the sky behind it, and nobody sees its end.
    air: vec3 = mix(u_far, u_top, clamp(dot(u_up, p) / d * 3.0, 0.0, 1.0))
    if fog > 0.2:
        gl: float = max(dot(u_sun_at, p) / d, 0.0)
        gl = gl * gl * gl * gl
        gl = gl * gl * gl * gl * 0.36
        air = air + u_sun * gl
    b: vec3 = mix(r, air, fog)
    f: vec3 = b * 1.45 + vec3(0.03, 0.03, 0.03)
    back: vec4 = vec4(b.x * (0.62 + fog * 0.38), b.y * (0.62 + fog * 0.38), b.z * (0.62 + fog * 0.38), 1.0)
    front: vec4 = vec4(f.x, f.y, f.z, 1.0)
    if fog > 0.95:
        return (back, back, u_blank)
    if h < 0.02:
        # The sea, with the way of the sun on it. The waves repeat with the map.
        s: float = sin(w.x * 1.701696 + w.y * 0.589049 + tt_Time * 1.1) + sin(w.y * 2.290745 - w.x * 0.523599 - tt_Time * 0.7)
        a: float = p.x / d - u_glint
        z: float = 1.0 / (1.0 + a * a * 120.0) * clear
        if s > 1.35 - z * 1.3:
            t: float = 0.25 + z * 1.2
            return (vec4(f.x + u_sun.x * t * 0.6, f.y + u_sun.y * t * 0.6, f.z + u_sun.z * t * 0.6, 1.0), back, u_wave)
        if s > 0.2:
            return (front, back, u_wave)
        return (front, back, u_blank)
    if abs(e - 3.0) < 0.10 + d * 0.011 and u_village.z > 0.5:
        return (vec4(1.0, 0.9, 0.45, 1.0), back, u_ring)
    # How many contour lines the ground crosses from this cell to the next ones: follow
    # the plane of the triangle, to the right and down.
    k: float = dot(n, p)
    y: float = dot(u_up, p)
    i: vec3 = vec3(p.x / p.z + u_cell.x, p.y / p.z, 1.0)
    j: vec3 = vec3(p.x / p.z, p.y / p.z - u_cell.y, 1.0)
    x1: float = (dot(u_up, i) * k / dot(n, i) - y) * u_levels
    y1: float = (dot(u_up, j) * k / dot(n, j) - y) * u_levels
    ax: float = abs(x1)
    ay: float = abs(y1)
    m: float = max(ax, ay)
    o: float = 0.5 - abs(fract(h * 14.0 + (x1 + y1) * 0.5) - 0.5)
    if o < m * 0.5 and m < 0.75:
        t: float = clear * 0.85
        line: vec4 = vec4(mix(f.x, u_line.x, t), mix(f.y, u_line.y, t), mix(f.z, u_line.z, t), 1.0)
        if ay > ax * 2.0:
            return (line, back, u_flat)
        if ax > ay * 2.0:
            return (line, back, u_tall)
        if x1 * y1 > 0.0:
            return (line, back, u_rise)
        return (line, back, u_fall)
    # Snow, then trees, then the slope.
    if h > 0.80:
        if fract(w.x * 0.6875) + fract(w.y * 0.875) > 1.3:
            return (front, back, u_star)
        return (front, back, u_dot)
    if h > 0.20 and h < 0.46 and d < 34.0:
        t2: vec2 = floor(w * 1.25)
        t3: vec2 = t2 - floor(t2 / 120.0) * 120.0
        if fract(sin(dot(t3, vec2(12.9898, 78.233))) * 43758.547) > 0.80:
            return (vec4(f.x * 0.7, f.y, f.z * 0.65, 1.0), back, u_tree)
    if n.x > 0.20:
        return (front, back, u_right)
    if n.x < -0.20:
        return (front, back, u_left)
    if n.z < -0.52:
        return (front, back, u_colon)
    if n.z > -0.30:
        return (front, back, u_quote)
    return (front, back, u_dot)
"""

SKY_SRC = """
def sky(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    # Direction of the cell: in the space of the camera, then its height over the horizon.
    r: vec3 = normalize(vec3((tt_TexCoord0.x - 0.5) * u_view.x, (0.5 - tt_TexCoord0.y) * u_view.y, 1.0))
    e: float = dot(r, u_up)
    c: vec3 = mix(u_far, u_top, clamp(e * 3.0, 0.0, 1.0))
    s: float = max(dot(r, u_sun_at), 0.0)
    a: float = u_yaw + r.x * 1.1
    # The sun, and its glow.
    if s > u_disc:
        return (vec4(1.0, 0.98, 0.85, 1.0), vec4(1.0, 0.93, 0.72, 1.0), u_blank)
    g: float = s * s * s * s
    g = g * g * g * g * 0.36
    c = vec3(c.x + u_glow.x * g, c.y + u_glow.y * g, c.z + u_glow.z * g)
    # Long thin clouds near the horizon.
    k: float = sin(e * 46.0 + sin(a * 3.0) * 1.5) + sin(a * 5.0 + e * 17.0 + tt_Time * 0.03)
    if k > 1.25 and e > 0.02 and e < 0.42:
        t: float = (k - 1.25) * 0.32
        b: vec4 = vec4(c.x + u_glow.x * t + 0.02, c.y + u_glow.y * t + 0.02, c.z + u_glow.z * t + 0.03, 1.0)
        return (b, b, u_blank)
    if u_night > 0.3 and e > 0.03:
        q: vec2 = floor(vec2(a / u_cell.x, e / u_cell.y))
        h: float = fract(sin(dot(q, vec2(12.9898, 78.233))) * 43758.547)
        if h > 0.992:
            z: float = (0.45 + 0.4 * sin(tt_Time * 2.0 + h * 900.0)) * u_night
            return (vec4(c.x + z, c.y + z, c.z + z, 1.0), vec4(c.x, c.y, c.z, 1.0), u_dot)
    return (vec4(c.x, c.y, c.z, 1.0), vec4(c.x, c.y, c.z, 1.0), u_blank)
"""

# Paper, and houses: the UV says which color, and if there are windows.
PAPER_SRC = """
def paper(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    k: float = tt_TexCoord0.x
    a: vec4 = vec4(k * (0.50 + u_light.x), k * (0.50 + u_light.y), k * (0.54 + u_light.z), 1.0)
    return (a, a, u_blank)
"""

HOUSE_SRC = """
def house(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    fog: float = clamp(length(tt_ViewPos) * u_fog.x - u_fog.y, 0.0, 1.0)
    c: vec3 = vec3(0.92, 0.86, 0.74)
    if tt_TexCoord0.x > 0.5:
        c = vec3(0.86, 0.33, 0.22)
    l: float = tt_TexCoord0.y
    a: vec3 = vec3(c.x * (u_shade.x + u_sun.x * l), c.y * (u_shade.y + u_sun.y * l), c.z * (u_shade.z + u_sun.z * l))
    b: vec3 = mix(a, u_far, fog)
    if tt_TexCoord0.x < 0.5 and u_night > 0.3:
        b = mix(b, vec3(1.0, 0.78, 0.32), u_night * 0.85 * (1.0 - fog))
    return (vec4(b.x * 0.5, b.y * 0.5, b.z * 0.5, 1.0), vec4(b.x, b.y, b.z, 1.0), u_blank)
"""

# --- View ----------------------------------------------------------------------------

FOV = glm.radians(50)
NEAR, FAR = 0.3, 90.0
FOG = (24.0, 47.0)  # where it starts, and where it hides everything
IDLE = 20.0
HOLD = 0.6  # seconds; a key repeats itself, but only after half a second
WHITE, GREY, GOLD, PINK = (
    (245, 245, 250),
    (170, 170, 185),
    (255, 225, 120),
    (255, 130, 150),
)
BACK = (22, 18, 36)  # behind the texts
AWAY = glm.translate(glm.vec3(0, -500, 0))
CAMERAS = ("behind", "nose", "map")
PALETTE = [
    *((40, 95, 150), (225, 200, 140), (130, 180, 90), (75, 145, 70)),
    *((65, 115, 70), (135, 112, 88), (155, 145, 145), (245, 245, 255)),
]
# Of the day: top of the sky, horizon, sun, shade, contour lines, then night and height of
# the sun.
V3 = tuple[float, float, float]
TIMES: list[tuple[str, tuple[V3, V3, V3, V3, V3], float, float]] = [
    (
        "sunset",
        (
            *((0.20, 0.13, 0.38), (0.93, 0.50, 0.38), (1.12, 0.72, 0.44)),
            *((0.26, 0.20, 0.33), (1.0, 0.92, 0.74)),
        ),
        *(0.0, 0.055),
    ),
    (
        "night",
        (
            *((0.012, 0.016, 0.07), (0.08, 0.11, 0.23), (0.20, 0.27, 0.42)),
            *((0.07, 0.09, 0.16), (0.38, 0.66, 0.86)),
        ),
        *(1.0, 0.42),
    ),
    (
        "dawn",
        (
            *((0.26, 0.38, 0.62), (0.97, 0.78, 0.70), (0.95, 0.74, 0.62)),
            *((0.28, 0.30, 0.42), (1.0, 0.95, 0.90)),
        ),
        *(0.0, 0.14),
    ),
    (
        "noon",
        (
            *((0.14, 0.38, 0.80), (0.72, 0.86, 0.96), (0.88, 0.86, 0.74)),
            *((0.30, 0.34, 0.40), (1.0, 1.0, 0.92)),
        ),
        *(0.0, 0.75),
    ),
]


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


class ContourGlider(TT3DViewStandAlone):
    BINDINGS = [
        Binding("left", "stick(-1, 0)", "Bank"),
        Binding("right", "stick(1, 0)", "Bank", show=False),
        Binding("down", "stick(0, 1)", "Climb"),
        Binding("up", "stick(0, -1)", "Dive"),
        Binding("space", "drop", "Drop letter"),
        Binding("c", "camera", "Camera"),
        Binding("t", "daytime", "Daytime"),
        Binding("r", "restart", "Restart"),
    ]

    def __init__(self, *args, **kwargs) -> None:
        sizes = {
            "vertex_buffer_size": 16384,
            "uv_buffer_size": 16384,
            "primitive_buffer_size": 8192,
        }
        super().__init__(*args, transform_buffer_size=128, **sizes, **kwargs)

    def compose(self) -> ComposeResult:
        yield GameFooter(show_command_palette=False)

    def initialize(self) -> None:
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        glyph = find_glyph_indices_py
        blank, zero = glyph(" "), glm.vec3(0)
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), blank)
        palette = self.rc.texture_buffer.add_texture(
            *(len(PALETTE), 1, PALETTE, False, False, "bilinear")
        )
        self.topo = self.add_shader(
            *(TOPO_SRC, "topo"),
            **{f"u_{name}": zero for name in ("east", "north", "up", "village")},
            **{
                f"u_{name}": zero
                for name in ("sun", "shade", "far", "line", "top", "sun_at")
            },
            **{f"u_{name}": glm.vec2(0) for name in ("eye", "plane", "cell")},
            u_fog=glm.vec2(0),
            u_night=0.0,
            u_glint=0.0,
            u_levels=LEVELS / TOP,
            u_palette=palette,
            u_blank=blank,
            u_wave=glyph("~"),
            u_ring=glyph("•"),
            u_flat=glyph("─"),
            u_tall=glyph("│"),
            u_rise=glyph("╱"),
            u_fall=glyph("╲"),
            u_star=glyph("*"),
            u_dot=glyph("."),
            u_tree=glyph("♣"),
            u_right=glyph("\\"),
            u_left=glyph("/"),
            u_colon=glyph(":"),
            u_quote=glyph("'"),
        )
        self.sky = self.add_shader(
            *(SKY_SRC, "sky"),
            **{f"u_{name}": zero for name in ("far", "top", "up", "sun_at", "glow")},
            u_view=glm.vec2(0),
            u_cell=glm.vec2(1),
            u_yaw=0.0,
            u_night=0.0,
            u_disc=0.9985,
            u_dot=glyph("."),
            u_blank=blank,
        )
        self.paper = self.add_shader(PAPER_SRC, "paper", u_light=zero, u_blank=blank)
        self.house = self.add_shader(
            *(HOUSE_SRC, "house"),
            **{f"u_{name}": zero for name in ("sun", "shade", "far")},
            u_fog=glm.vec2(0),
            u_night=0.0,
            u_blank=blank,
        )
        self.tiles = {
            (a, b): self.add(tile, self.topo)
            for (a, b), tile in terrain_tiles().items()
        }
        self.tile_at: dict[tuple[int, int], tuple[float, float]] = {}
        self.houses = [self.add(village_mesh(v), self.house) for v in VILLAGES]
        self.plane_shape = self.add(plane_mesh(), self.paper)
        self.letter_shapes = [self.add(letter_mesh(), self.paper) for _ in range(4)]
        self.backdrop = self.add(unit_quad(), self.sky)

        self.view_size = (0, 0)
        self.rng = Random(4)
        self.auto = True
        self.last_input = 0.0
        self.point_of_view = 0
        self.daytime = 0
        self.light = daylight(0)
        self.start()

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

    # --- The game ---------------------------------------------------------------------

    def start(self) -> None:
        """A new flight, over the sea, towards the sun."""
        self.glider = Glider(glm.vec3(START[0], 13, START[1]), START[2])
        self.look = self.glider.heading
        self.new_mail()

    def new_mail(self) -> None:
        self.letters: list[Letter] = []
        self.stars = [0] * len(VILLAGES)  # of each village, 0 for no mail
        self.down = ""  # why the flight is over
        self.message, self.message_until = "", 0.0
        self.stick = glm.vec2(0)
        self.pushed = [0.0, 0.0]  # where the keys want the stick
        self.pushed_until = [0.0, 0.0]
        self.pointer: tuple[float, float] | None = None
        self.flown = 0.0
        self.last_drop = -9.0
        self.boost = 0.0

    def wake(self) -> None:
        """Note an input. The first one gives the stick, in the middle of the flight."""
        self.last_input = self.time_since_start()
        if self.auto:
            self.auto = False
            self.new_mail()
            # Some height to begin with, without a jump.
            self.boost = 2.5

    def say(self, text: str) -> None:
        self.message, self.message_until = text, self.time_since_start() + 2.5

    def nearest(self, only_waiting: bool = True) -> int | None:
        """The nearest village, that waits for a letter or not."""
        found = [
            (away(self.glider.at, village), k)
            for k, village in enumerate(VILLAGES)
            if not (only_waiting and self.stars[k])
        ]
        return min(found)[1] if found else None

    def drop(self) -> None:
        if self.down or self.flown - self.last_drop < 0.8:
            return
        self.last_drop = self.flown
        self.letters = self.letters[-3:]
        self.letters.append(Letter(self.glider.at, self.glider.velocity))

    def deliver(self, letter: Letter) -> None:
        """A letter is on the ground: is it in a village?"""
        k = min(range(len(VILLAGES)), key=lambda k: away(letter.at, VILLAGES[k]))
        d = away(letter.at, VILLAGES[k])
        if d > RING:
            if d < 4 * RING:
                self.say(f"missed by {(d - RING) * METERS:.0f} m")
            return
        stars = 3 if d < 1.1 else 2 if d < 2.1 else 1
        if not self.stars[k]:
            self.boost = 1.6
        self.stars[k] = max(self.stars[k], stars)
        if all(self.stars):
            self.say("all the mail is delivered!  r: again")
            self.message_until += 6
        else:
            self.say(("delivered", "well done", "right in the middle!")[stars - 1])

    def touch(self) -> None:
        """The plane is on the ground."""
        glider = self.glider
        k = self.nearest(only_waiting=False)
        assert k is not None
        if away(glider.at, VILLAGES[k]) < RING + 1:
            # Somebody throws it again.
            glider.at.y += 0.4
            glider.speed, glider.climb = 9.0, 0.5
            self.boost = 2.0
            self.say("the village throws you up again")
        elif relief(glider.at.x, glider.at.z) < SEA:
            self.down = "wet paper"
        else:
            self.down = "landed"
        # On the ground, not in it.
        glider.at.y = ground(glider.at.x, glider.at.z) + 0.3
        glider.climb = 0.0

    # --- Input ------------------------------------------------------------------------

    def action_stick(self, right: int, up: int) -> None:
        self.wake()
        if self.down:
            return
        axis, value = (0, right) if right else (1, up)
        self.pushed[axis] = value
        self.pushed_until[axis] = self.last_input + HOLD

    def action_drop(self) -> None:
        if self.down and not self.auto:
            self.action_restart()
            return
        self.wake()
        self.drop()

    def action_camera(self) -> None:
        # Does not end the attract mode.
        self.last_input = self.time_since_start()
        self.point_of_view = (self.point_of_view + 1) % len(CAMERAS)

    def action_daytime(self) -> None:
        self.last_input = self.time_since_start()
        self.daytime = (self.daytime + 1) % len(TIMES)

    def action_restart(self) -> None:
        self.wake()
        self.start()

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseDown):
            self.wake()
            self.capture_mouse()
            self.pointer = (event.x, event.y)
        elif isinstance(event, events.MouseMove):
            if self.pointer:
                self.last_input = self.time_since_start()
                self.pointer = (event.x, event.y)
        elif isinstance(event, events.MouseUp):
            self.release_mouse()
            self.pointer = None

    def stick_goal(self) -> tuple[float, float]:
        if self.auto:
            return self.steer_alone()
        if self.pointer:
            self.last_input = self.time_since_start()
            w, h = self.view_size
            x = (self.pointer[0] + 0.5) / w * 2 - 1
            y = 1 - (self.pointer[1] + 0.5) / h * 2
            return max(-1.0, min(1.0, x * 1.5)), max(-1.0, min(1.0, y * 1.5))
        now = self.time_since_start()
        x, y = (
            value if now < until else 0.0
            for value, until in zip(self.pushed, self.pushed_until)
        )
        return x, y

    def steer_alone(self) -> tuple[float, float]:
        """Attract mode: to the next village, not too low, and a letter at the right time."""
        glider = self.glider
        k = self.nearest()
        if k is None:
            self.new_mail()
            return 0.0, 0.0
        x, z = around(glider.at.x, VILLAGES[k].x), around(glider.at.z, VILLAGES[k].z)
        turn = (atan2(x, z) - glider.heading + pi) % (2 * pi) - pi
        far = hypot(x, z)
        if far < 9 and abs(turn) > 1.0:
            turn = 0.0  # too near to turn: fly on, and come back
        if far < 16 and not self.letters:
            if away(landing(glider.at, glider.velocity), VILLAGES[k]) < 1.0:
                self.drop()
        if self.letters and all(letter.down for letter in self.letters):
            self.letters.clear()
        # This pilot cheats: the speed is free.
        glider.speed += (CRUISE - glider.speed) * 0.05
        ahead = [glider.at + glider.forward * d for d in (0, 4, 8, 12)]
        wanted = max(ground(p.x, p.z) for p in ahead) + 4.5
        up = (wanted - glider.at.y) * 0.35 - lift(glider.at) * 0.2
        return max(-1.0, min(1.0, turn * 1.4)), max(-0.7, min(1.0, up))

    # --- Frame ------------------------------------------------------------------------

    def update_step(self, delta_time: float) -> None:
        dt = min(delta_time, 0.1)
        now = self.time_since_start()
        if not self.auto and now - self.last_input > IDLE:
            # Only a flight that is over starts again elsewhere.
            if self.down:
                self.start()
            self.new_mail()
            self.auto = True
        self.fly(dt)
        # The light changes slowly.
        goal = daylight(self.daytime)
        k = min(1.0, dt * 1.8)
        self.light = [a + (b - a) * k for a, b in zip(self.light, goal)]
        self.place_camera(dt)
        self.place_tiles()
        self.place_shapes()
        self.set_uniforms()

    def fly(self, dt: float) -> None:
        glider = self.glider
        if not self.down:
            goal = glm.vec2(*self.stick_goal())
            self.stick = self.stick + (goal - self.stick) * min(1.0, dt * 6)
            glider.step(dt, self.stick.x, self.stick.y)
            self.flown += dt
            if self.boost > 0:
                self.boost -= dt
                glider.at.y += 3.6 * dt
                glider.speed += 1.2 * dt
            if glider.clearance < 0.15:
                self.touch()
        for letter in self.letters:
            if not letter.down:
                letter.step(dt)
                if letter.down:
                    self.deliver(letter)

    def place_camera(self, dt: float) -> None:
        self.view_size = w, h = max(self.size.width, 3), max(self.size.height, 3)
        aspect = w / (h * self.camera.character_factor)
        # Never wider than a right angle: the map must be larger than the view.
        fov = min(FOV, 2 * atan2(1.0, aspect))
        self.half = glm.vec2(tan(fov / 2) * aspect, tan(fov / 2))
        self.camera.set_projectioninfo(
            fov_radians=fov * aspect, dist_min=NEAR, dist_max=FAR
        )
        glider = self.glider
        turn = (glider.heading - self.look + pi) % (2 * pi) - pi
        self.look += turn * min(1.0, dt * 2.6)
        forward = glm.vec3(sin(self.look), 0, cos(self.look))
        view = CAMERAS[self.point_of_view]
        if view == "behind":
            self.eye = glider.at - forward * 5.0 + glm.vec3(0, 1.75, 0)
            floor = ground(self.eye.x, self.eye.z) + 0.9
            self.eye.y = max(self.eye.y, floor)
            pitch = 0.20 - glider.climb * 0.25
        elif view == "nose":
            self.eye = glider.at + glm.vec3(0, 0.25, 0)
            pitch = 0.16 - glider.climb * 0.7
        else:
            # As high as possible without seeing the end of the tiles.
            self.eye = glider.at + forward * 3
            self.eye.y = max(glider.at.y + 10, 33 / glm.length(self.half))
            pitch = 1.5
        self.camera.move_at(self.eye)
        self.camera.set_yaw_pitch(self.look, pitch)
        self.view = self.camera.view_matrix_3D()
        self.clip = self.camera.perspective_matrix * self.view
        self.unclip = glm.inverse(self.clip)
        self.forward = forward

    def place_tiles(self) -> None:
        """Each tile goes to the copy of the map that is in front of the camera."""
        view = CAMERAS[self.point_of_view]
        middle = self.eye + self.forward * (0 if view == "map" else 20)
        width = SIZE / TILES
        for (a, b), shape in self.tiles.items():
            x, z = (a + 0.5) * width, (b + 0.5) * width
            at = (
                round((middle.x - x) / SIZE) * SIZE,
                round((middle.z - z) / SIZE) * SIZE,
            )
            if self.tile_at.get((a, b)) != at:
                self.tile_at[a, b] = at
                shape.set_local_transform(glm.translate(glm.vec3(at[0], 0, at[1])))

    def near(self, place: glm.vec3) -> glm.vec3:
        """The copy of a place that is the nearest to the camera."""
        return glm.vec3(
            self.eye.x + around(self.eye.x, place.x),
            place.y,
            self.eye.z + around(self.eye.z, place.z),
        )

    def place_shapes(self) -> None:
        for shape, village in zip(self.houses, VILLAGES):
            at = self.near(village)
            seen = away(self.eye, village) < FOG[1]
            shape.set_local_transform(glm.translate(at) if seen else AWAY)
        glider = self.glider
        pose = glm.translate(glider.at) * glm.rotate(glider.heading, glm.vec3(0, 1, 0))
        pose = pose * glm.rotate(-glider.climb * 1.2, glm.vec3(1, 0, 0))
        pose = pose * glm.rotate(-glider.bank * 1.1, glm.vec3(0, 0, 1))
        view = CAMERAS[self.point_of_view]
        if view == "nose":
            pose = AWAY
        elif view == "map":
            pose = pose * glm.scale(glm.vec3(2.2))
        self.plane_shape.set_local_transform(pose)
        for k, shape in enumerate(self.letter_shapes):
            if k >= len(self.letters):
                shape.set_local_transform(AWAY)
                continue
            letter = self.letters[k]
            pose = glm.translate(self.near(letter.at) + glm.vec3(0, 0.15, 0))
            pose = pose * glm.rotate(self.look, glm.vec3(0, 1, 0))
            tilt = 1.2 if letter.down else 0.5 + 0.8 * sin(letter.age * 7)
            shape.set_local_transform(pose * glm.rotate(tilt, glm.vec3(1, 0, 0)))
        self.backdrop.set_local_transform(self.on_screen(0.9995))

    def on_screen(self, depth: float) -> glm.mat4:
        """Place a unit quad on the whole view."""

        def corner(x, y):
            at = self.unclip * glm.vec4(x, y, depth, 1)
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

    def set_uniforms(self) -> None:
        def uniform(material, **values):
            for name, value in values.items():
                self.rc.material_buffer.set_shader_uniform(material, f"u_{name}", value)

        top, far, sun, shade, line = (
            glm.vec3(*self.light[k : k + 3]) for k in range(0, 15, 3)
        )
        night, height = self.light[15:]
        turned = glm.mat3(self.view)
        to_world = glm.transpose(turned)
        w, h = self.view_size
        cell = glm.vec2(2 * self.half.x / w, 2 * self.half.y / h)
        # A map has no fog.
        fog = glm.vec2(1, FOG[0]) / (FOG[1] - FOG[0])
        if CAMERAS[self.point_of_view] == "map":
            fog = glm.vec2(0)
        k = self.nearest(only_waiting=False)
        village = self.near(VILLAGES[k])
        sun_at = turned * glm.normalize(glm.vec3(SUN.x, height, SUN.z))
        for material in (self.topo, self.house):
            uniform(material, sun=sun, shade=shade, far=far, night=night, fog=fog)
        uniform(
            self.topo,
            # Lines of the matrix from the camera to the world.
            east=glm.vec3(to_world[0].x, to_world[1].x, to_world[2].x),
            north=glm.vec3(to_world[0].z, to_world[1].z, to_world[2].z),
            up=turned[1],
            eye=glm.vec2(self.eye.x, self.eye.z),
            plane=glm.vec2(self.glider.at.x, self.glider.at.z),
            village=glm.vec3(village.x, village.z, 0.0 if self.stars[k] else 1.0),
            cell=cell,
            glint=float(sun_at.x),
            line=line,
            top=top,
            sun_at=sun_at,
        )
        uniform(
            self.sky,
            far=far,
            top=top,
            up=turned[1],
            sun_at=sun_at,
            glow=sun,
            view=self.half * 2,
            cell=cell,
            yaw=float(self.look),
            night=night,
        )
        uniform(self.paper, light=sun * 0.42)

    def before_render_step(self) -> None:
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(6, 6, 6)
        self.rc.drawing_buffer.set_bit_size_back(6, 6, 6)
        for material in (self.topo, self.sky):
            self.rc.material_buffer.set_shader_time(material, self.time_since_start())

    # --- Drawn on the characters ------------------------------------------------------

    def project(self, point: glm.vec3) -> tuple[int, int, float] | None:
        """Row, column and depth of a point, or None when it is behind the eye."""
        at = self.clip * glm.vec4(point, 1.0)
        if at.w < NEAR:
            return None
        w, h = self.view_size
        column = int((at.x / at.w + 1) * w / 2) if abs(at.x) < at.w else -1
        row = int((1 - at.y / at.w) * h / 2) if abs(at.y) < at.w else -1
        return row, column, at.z / at.w

    def sprite(self, point: glm.vec3, char: str, color: Color) -> None:
        """One character in the scene, hidden by what is in front of it."""
        found = self.project(point)
        if not found:
            return
        row, column, depth = found
        w, h = self.view_size
        if not (1 < row < h - 1 and 0 <= column < w):
            return
        buffer = self.rc.drawing_buffer
        if buffer.get_depth_buffer_cell(row, column, 0)["depth"] < depth:
            return
        cell = buffer.get_canvas_cell(row, column)
        back = (cell["b_r"], cell["b_g"], cell["b_b"], 255)
        buffer.set_canvas_cell(
            *(row, column, (*color, 255), back), find_glyph_indices_py(char)
        )

    def post_render_step(self) -> None:
        now = self.time_since_start()
        glider = self.glider
        self.draw_warm_air(now)
        self.draw_marks()
        # From row 1: the frame rate bar of the launcher covers row 0.
        if self.auto:
            self.write(1, ("CONTOUR GLIDER  ", GOLD), ("press an arrow to fly", WHITE))
            return
        rise = glider.rising if not self.down else 0.0
        arrow = "▲" if rise > 0.25 else "▼" if rise < -0.25 else "─"
        color = GOLD if rise > 0.25 else WHITE
        # Where the wind goes, seen from the plane.
        angle = (atan2(WIND.x, WIND.z) - glider.heading) % (2 * pi)
        wind = "▲►▼◄"[round(angle / (pi / 2)) % 4]
        self.write(
            1,
            (f"ALT {max(0.0, glider.at.y) * METERS:4.0f} m  ", WHITE),
            (f"{arrow} {rise:+.1f}  ", color),
            (f"SPEED {glider.speed * 7:3.0f}  ", WHITE if glider.speed > 4 else PINK),
            (f"MAIL {sum(map(bool, self.stars))}/{len(VILLAGES)}  ", GOLD),
            (f"★{sum(self.stars)}  ", GOLD),
            (f"WIND {wind}", GREY),
        )
        if self.down:
            minutes = f"{int(self.flown // 60)}:{int(self.flown % 60):02d}"
            text = f"{self.down} after {minutes}   space: fly again"
            self.center(3, text, GOLD)
        elif now < self.message_until:
            self.center(3, self.message, GOLD)

    def draw_warm_air(self, now: float) -> None:
        """Columns of small signs that rise."""
        for n, column in enumerate(COLUMNS):
            d = away(self.eye, column)
            if d > 40 or CAMERAS[self.point_of_view] == "map":
                continue
            at = self.near(column)
            if glm.dot(at - self.eye, self.forward) < 0:
                continue
            for k in range(16):
                y = (now * 2.2 + k * COLUMN_TOP / 16) % COLUMN_TOP
                angle = k * 2.4 + n + y * 0.25
                side = 1.0 + 0.2 * y
                point = at + glm.vec3(cos(angle) * side, y, sin(angle) * side)
                bright = (255, 235, 190) if d < 22 else (230, 190, 160)
                self.sprite(point, "^" if d < 22 else "'", bright)

    def draw_marks(self) -> None:
        """Hearts over the villages that have their mail, and the way to the next one."""
        for village, stars in zip(VILLAGES, self.stars):
            if stars and away(self.eye, village) < FOG[1]:
                self.sprite(self.near(village) + glm.vec3(0, 2.4, 0), "♥", PINK)
        k = self.nearest()
        if k is None or self.down:
            return
        village, (w, h) = VILLAGES[k], self.view_size
        d = away(self.glider.at, village)
        text = f"{d * METERS:.0f}m"
        at = self.near(village) + glm.vec3(0, 2.6, 0)
        found = self.project(at)
        if found and found[1] >= 0 and 2 < found[0] < h - 2:
            row, column = found[:2]
            column = max(0, min(w - len(text) - 3, column - 1))
            self.rc.draw_text(row, column, f"▼ {text}", GOLD, BACK)
        else:
            # Out of the view: on which side?
            side = glm.dot(at - self.eye, glm.vec3(self.forward.z, 0, -self.forward.x))
            if side < 0:
                self.rc.draw_text(h // 2, 0, f"◄ {text}", GOLD, BACK)
            else:
                self.rc.draw_text(h // 2, w - len(text) - 2, f"{text} ►", GOLD, BACK)
        if d < 26 and not self.auto:
            # Where a letter would land.
            spot = landing(self.glider.at, self.glider.velocity)
            good = away(spot, village) < RING
            spot = self.near(spot) + glm.vec3(0, 0.3, 0)
            self.sprite(spot, "★" if good else "+", GOLD if good else WHITE)

    def center(self, row: int, text: str, color: Color) -> None:
        column = (self.view_size[0] - len(text)) // 2 - 1
        self.rc.draw_text(row, max(0, column), f" {text} ", color, BACK)

    def write(self, row: int, *parts: Iterable[tuple[str, Color]]) -> None:
        """Write ``(text, color)`` parts one after the other."""
        column = 1
        for text, color in parts:
            self.rc.draw_text(row, column, text, color, BACK)
            column += len(text)


START = (2.0, 60.0, -0.25)  # place on the map, and heading


def daylight(number: int) -> list[float]:
    """All the numbers of a time of day, in one list, to go slowly from one to another."""
    _, colors, night, height = TIMES[number]
    return [*(value for color in colors for value in color), night, height]


# --- Meshes --------------------------------------------------------------------------


def mesh_of(quads, both_sides: bool = False) -> TT3DPolygon:
    """Mesh from ``(corners, uvs)``, seen from where the corners are counter-clockwise."""
    mesh = TT3DPolygon()
    for corners, uvs in quads:
        for side in (1, -1) if both_sides else (1,):
            first = len(mesh.vertex_list)
            mesh.vertex_list += [Point3D(*p) for p in corners[::side]]
            uv = [Point2D(*p) for p in uvs[::side]]
            for a, b, c in ((0, 1, 2), (0, 2, 3))[: len(corners) - 2]:
                mesh.triangles.append((first + a, first + b, first + c))
                mesh.uvmap.append((uv[a], uv[b], uv[c]))
    return mesh


def terrain_tiles() -> dict[tuple[int, int], TT3DPolygon]:
    """The map. The UV of a point is its height and its light; squares share points."""
    step, side = SIZE / CELLS, CELLS // TILES
    points, uvs = {}, {}
    for i in range(CELLS + 1):
        for j in range(CELLS + 1):
            x, z = i * step, j * step
            points[i, j] = Point3D(x, ground(x, z), z)
            uvs[i, j] = Point2D(relief(x, z), sunlight(x, z))
    tiles = {}
    for a in range(TILES):
        for b in range(TILES):
            mesh = tiles[a, b] = TT3DPolygon()
            corners = [
                (i, j)
                for i in range(a * side, (a + 1) * side + 1)
                for j in range(b * side, (b + 1) * side + 1)
            ]
            index = {corner: k for k, corner in enumerate(corners)}
            mesh.vertex_list = [points[corner] for corner in corners]
            for i in range(a * side, (a + 1) * side):
                for j in range(b * side, (b + 1) * side):
                    square = ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1))
                    for triangle in ((0, 1, 2), (0, 2, 3)):
                        three = [square[k] for k in triangle]
                        mesh.triangles.append(tuple(index[c] for c in three))
                        mesh.uvmap.append(tuple(uvs[c] for c in three))
    return tiles


def plane_mesh() -> TT3DPolygon:
    """A sheet of paper with its folds: two wings, and a keel. The UV is the brightness."""
    nose, keel = (0, 0, 0.95), (0, -0.30, -0.65)
    faces = []
    for side, wing, body in ((-1, 1.0, 0.62), (1, 0.84, 0.46)):
        tip, fold = (side * 0.72, 0.16, -0.7), (side * 0.07, 0, -0.65)
        faces.append(((nose, tip, fold), ((wing, 0),) * 3))
        faces.append(((nose, fold, keel), ((body, 0),) * 3))
    return mesh_of(faces, both_sides=True)


def letter_mesh() -> TT3DPolygon:
    corners = ((-0.32, -0.2, 0), (0.32, -0.2, 0), (0.32, 0.2, 0), (-0.32, 0.2, 0))
    return mesh_of([(corners, ((1.0, 0),) * 4)], both_sides=True)


def village_mesh(village: glm.vec3) -> TT3DPolygon:
    """Six houses. U is 0 for a wall and 1 for a roof, V is the light."""
    quads = []
    for k in range(6):
        angle, far = k * 1.13 + village.x, 0.0 if k == 0 else 1.5
        x, z = cos(angle) * far, sin(angle) * far
        big = 0.62 if k == 0 else 0.42
        a, b, high, roof = big, big * 0.8, big * 1.3, big * 2.4
        low = ground(village.x + x, village.z + z) - village.y - 0.25
        high, roof = low + 0.25 + high, low + 0.25 + roof
        p = {
            (i, j, y): (x + i * a, y, z + j * b)
            for i in (-1, 1)
            for j in (-1, 1)
            for y in (low, high)
        }
        ends = [(x - a, roof, z), (x + a, roof, z)]
        for (i0, j0), (i1, j1), light in (
            ((-1, -1), (1, -1), 0.35),
            ((1, 1), (-1, 1), 0.85),
            ((1, -1), (1, 1), 0.3),
            ((-1, 1), (-1, -1), 0.9),
        ):
            wall = (p[i0, j0, low], p[i1, j1, low], p[i1, j1, high], p[i0, j0, high])
            quads.append((wall, ((0, light),) * 4))
        front = (p[-1, -1, high], p[1, -1, high], ends[1], ends[0])
        rear = (p[1, 1, high], p[-1, 1, high], ends[0], ends[1])
        quads.append((front, ((1, 0.5),) * 4))
        quads.append((rear, ((1, 1.0),) * 4))
        quads.append(((p[1, -1, high], p[1, 1, high], ends[1]), ((0, 0.3),) * 3))
        quads.append(((p[-1, 1, high], p[-1, -1, high], ends[0]), ((0, 0.9),) * 3))
    return mesh_of(quads)


def unit_quad() -> TT3DPolygon:
    corners = ((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0))
    return mesh_of([(corners, ((0, 1), (1, 1), (1, 0), (0, 0)))])


class ContourGliderApp(App):
    TITLE = "tt3de contour glider"
    SUB_TITLE = "arrows: fly · space: drop a letter"

    def compose(self) -> ComposeResult:
        yield Header()
        yield ContourGlider()


if __name__ == "__main__":
    app = ContourGliderApp()
    app._disable_tooltips = True
    app.run()
