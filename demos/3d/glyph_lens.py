# -*- coding: utf-8 -*-
"""Glyph lens: the spinning ASCII donut, and a lens that redraws it in another style.

One shader draws the object in six ASCII styles. The trick is a *glyph matcap*: a
picture of a lit sphere, indexed by the surface normal, whose texels hold a color
(rgb) and a glyph (alpha). Python paints one tile per style; the shader looks it up,
and picks another tile for the cells inside the lens.

**The game**: a 5-letter word is written around the object. Each letter shows in one
style only. Spin the object, sweep the lens over it and change its style to collect
the letters, or guess the word early. Three words, one clock.

- **move the mouse**: move the lens; **scroll**: its size;
- **space**: next style inside the lens; **tab**: next style outside;
- **left / right**: push the spin; **o**: next object;
- **enter**, five letters, **enter**: guess the word (a wrong guess costs 10 s).

Left alone, the scene plays by itself.

Expected performance (``scripts/dev_demo_bench.py``, release build, Apple silicon):
median 0.63 ms and p99 0.73 ms per frame at 120x40, 1.06 ms and 1.22 ms at 200x56.
The budget is a p99 of 2 ms at 120x40.

Run:
    uv run python demos/3d/glyph_lens.py
"""

from __future__ import annotations

from functools import lru_cache
from math import atan, cos, floor, pi, sin, sqrt, tan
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

DEMO_TAGS = ("scene", "interactive", "ttsl", "glyphs", "textures", "text")

TAU = 2.0 * pi

# --- Shaders -------------------------------------------------------------------------

LENS_SRC = """
def lens(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    # The style is a row of tiles. Cells are twice as tall as wide.
    d: vec2 = tt_FragCoord - u_lens
    row: float = u_out
    if d.x * d.x * 0.25 + d.y * d.y < u_radius2:
        row = u_in
    # Normal of the surface, then the matcap tile of the style at that normal.
    q: vec4 = tt_texture(u_normals, tt_TexCoord0)
    s: vec4 = tt_texture(u_matcaps, vec2(dot(q, u_to_x), (row + dot(q, u_to_y)) * u_inv_rows))
    glyph: int = int(s.w * 255.0 + 0.5)
    # Letter mask: 0, or 1 + the only style that shows this letter.
    m: float = tt_texture(u_mask, vec2(tt_TexCoord0.x, fract(u_top - tt_TexCoord0.y) * u_band)).w * 255.0
    if abs(m - row - 1.0) < 0.5 or (m > 0.5 and u_all > 0.5):
        ink: vec4 = vec4(0.65 + 0.35 * s.x, 0.65 + 0.35 * s.y, 0.65 + 0.35 * s.z, 1.0)
        return (ink, vec4(s.x * 0.62, s.y * 0.62, s.z * 0.62, 1.0), glyph)
    return (vec4(s.x, s.y, s.z, 1.0), vec4(s.x * 0.12, s.y * 0.12, s.z * 0.12, 1.0), glyph)
"""

FLOOR_SRC = """
def stage(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    p: vec2 = tt_TexCoord0 * 28.0
    f: vec2 = abs(fract(p) - vec2(0.5, 0.5))
    fade: float = 1.0 / (1.0 + 0.006 * dot(tt_ViewPos, tt_ViewPos))
    d: vec2 = tt_FragCoord - u_lens
    glyph: int = u_dot
    if d.x * d.x * 0.25 + d.y * d.y < u_radius2:
        glyph = u_plus
        fade = fade * 1.6 + 0.08
    c: vec4 = vec4(u_tint.x * fade, u_tint.y * fade, u_tint.z * fade, 1.0)
    if max(f.x, f.y) < 0.43:
        glyph = u_space
    return (c, vec4(0.012, 0.012, 0.03, 1.0), glyph)
"""

# --- Styles: one matcap tile each ----------------------------------------------------

TILE = 40  # texels per side; six tiles of 40 rows fit the 256 rows of a texture
LIGHT = glm.normalize(glm.vec3(-0.5, 0.7, -0.6))  # view space: up, left, near the eye
STYLES = ("donut", "strokes", "blocks", "binary", "cards", "notes")
# A bright color per style, for the HUD and the floor.
TINTS = (
    (255, 176, 84),
    (150, 235, 255),
    (176, 110, 255),
    (70, 255, 130),
    (255, 90, 110),
    (255, 130, 220),
)


def style_texel(style: str, i: int, j: int, x: float, y: float, lum: float):
    """Glyph and color of one matcap texel: normal ``(x, y)``, luminance 0..1."""
    if style == "donut":
        glyph = ".,-~:;=!*#$@"[min(11, int(lum * 12))]
        return glyph, (255, 105 + 135 * lum, 40 + 150 * lum**3)
    if style == "strokes":  # along the contour, like an engraving
        slope = abs(x) / (abs(y) + 1e-6)
        glyph = (
            "─" if slope < 0.5 else "│" if slope > 2.6 else "╲" if x * y > 0 else "╱"
        )
        return glyph, (55 + 190 * lum, 110 + 140 * lum, 150 + 105 * lum)
    if style == "blocks":
        return "░▒▓█"[min(3, int(lum * 4))], (75 + 150 * lum, 45 + 120 * lum, 255)
    if style == "binary":
        glyph = "01"[int(sin(i * 12.99 + j * 78.23) * 43758.5) % 2]
        return glyph, (10 + 130 * lum**3, 75 + 180 * lum, 60 + 80 * lum)
    if style == "cards":
        band = min(3, int(lum * 4))
        dim = 0.5 + 0.5 * lum
        red = (255 * dim, 60 * dim, 80 * dim)
        return "♠♥♣♦"[band], red if band % 2 else (190 * dim, 205 * dim, 255 * dim)
    # Notes: sparse, dots in the shade. The back color carries the shape.
    glyph = " "
    if lum > 0.12 and (i + 2 * j) % 5 < 2:
        glyph = "♪♫"[j % 2] if lum > 0.55 else "•"
    return glyph, (110 + 145 * lum, 50 + 150 * lum, 120 + 115 * lum)


def matcap_pixels() -> list[tuple[int, int, int, int]]:
    """All the tiles, one above the other."""
    pixels = []
    for style in STYLES:
        for j in range(TILE):
            for i in range(TILE):
                x, y = (i + 0.5) / TILE * 2 - 1, 1 - (j + 0.5) / TILE * 2
                normal = glm.vec3(x, y, -sqrt(max(0.0, 1 - x * x - y * y)))
                diffuse = max(0.0, glm.dot(glm.normalize(normal), LIGHT))
                lum = min(1.0, 0.04 + 0.78 * diffuse + 0.35 * diffuse**16)
                glyph, color = style_texel(style, i, j, x, y, lum)
                rgb = (min(255, int(c)) for c in color)
                pixels.append((*rgb, find_glyph_indices_py(glyph)))
    return pixels


# --- Objects: parametric surfaces, u around the axis, v upwards on the outer side -----


def donut(u: float, v: float) -> glm.vec3:
    ring = 1.6 + 0.8 * cos(v * TAU)
    return glm.vec3(ring * cos(u * TAU), 0.8 * sin(v * TAU), ring * sin(u * TAU))


def sphere(u: float, v: float) -> glm.vec3:
    ring = 2.1 * sin(v * pi)
    return glm.vec3(ring * cos(u * TAU), -2.1 * cos(v * pi), ring * sin(u * TAU))


def twisted_ring(u: float, v: float) -> glm.vec3:
    """A donut whose tube is an ellipse that turns three half turns on the way round."""
    r = 0.78 * (1.0 + 0.26 * cos(2 * v * TAU + 3 * u * TAU))
    ring = 1.6 + r * cos(v * TAU)
    return glm.vec3(ring * cos(u * TAU), r * sin(v * TAU), ring * sin(u * TAU))


# Height and radius of the vase, from the foot to the lip, then down inside the neck.
VASE = [
    *[(-2.1, 0.0), (-2.1, 0.55), (-2.0, 0.85), (-1.6, 1.15), (-1.0, 1.5), (-0.4, 1.62)],
    *[(0.2, 1.5), (0.8, 1.1), (1.2, 0.78), (1.6, 0.7), (1.95, 0.86), (2.1, 1.1)],
    *[(2.05, 0.95), (1.7, 0.6), (1.5, 0.0)],
]


def vase(u: float, v: float) -> glm.vec3:
    at = min(max(v, 0.0), 0.99999) * (len(VASE) - 1)
    k = int(at)
    low, high = glm.vec2(VASE[k]), glm.vec2(VASE[k + 1])
    y, ring = low + (high - low) * (at - k)
    return glm.vec3(ring * cos(u * TAU), y, ring * sin(u * TAU))


# Surface, tilt towards the camera, and the band of v that carries the letters.
OBJECTS = [
    ("donut", donut, 0.48, (-0.08, 0.28)),
    ("sphere", sphere, 0.22, (0.36, 0.76)),
    ("twisted ring", twisted_ring, 0.48, (-0.08, 0.28)),
    ("vase", vase, 0.15, (0.19, 0.57)),
]
MESH_U, MESH_V = 28, 14
NORMAL_U, NORMAL_V = 84, 42


def surface_mesh(surface) -> TT3DPolygon:
    mesh = TT3DPolygon()
    for i in range(MESH_U + 1):
        for j in range(MESH_V + 1):
            mesh.vertex_list.append(Point3D(*surface(i / MESH_U, j / MESH_V)))
    for i in range(MESH_U):
        for j in range(MESH_V):
            corners = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
            index = [a * (MESH_V + 1) + b for a, b in corners]
            uv = [Point2D(a / MESH_U, b / MESH_V) for a, b in corners]
            for a, b, c in ((0, 1, 2), (0, 2, 3)):
                mesh.triangles.append((index[a], index[b], index[c]))
                mesh.uvmap.append((uv[a], uv[b], uv[c]))
    return mesh


def surface_normal(surface, u: float, v: float) -> glm.vec3:
    """Outward normal, from finite differences."""
    e = 0.004
    v = min(max(v, 2 * e), 1 - 2 * e)  # the poles of a sphere have no tangent
    along_u = surface(u + e, v) - surface(u - e, v)
    along_v = surface(u, v + e) - surface(u, v - e)
    return glm.normalize(glm.cross(along_v, along_u))


def normal_pixels(surface) -> list[tuple[int, int, int, int]]:
    """Object-space normals as colors. A bilinear texel ``k`` sits at ``k / size``."""
    pixels = []
    for j in range(NORMAL_V):
        for i in range(NORMAL_U):
            n = surface_normal(surface, i / NORMAL_U, j / NORMAL_V)
            pixels.append((*(int((c * 0.5 + 0.5) * 255 + 0.5) for c in n), 255))
    return pixels


# --- Hidden word ---------------------------------------------------------------------

LETTERS = 5
WORDS = (
    "GLYPH PIXEL TORUS SHADE PRISM CURVE LIGHT ASCII FRAME BRUSH WHEEL SPARK "
    "ORBIT QUARK VOXEL MAGIC JOKER CHORD PIANO TEMPO"
).split()
# 5 x 7 font: one byte per column, lowest bit at the top.
FONT = {
    c: bytes.fromhex(columns)
    for c, columns in zip(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
        "7E1111117E 7F49494936 3E41414122 7F4141413E 7F49494941 7F09090901 3E41495938 "
        "7F0808087F 00417F4100 2040413F01 7F08142241 7F40404040 7F020C027F 7F0408107F "
        "3E4141413E 7F09090906 3E4151215E 7F09192946 2649494932 01017F0101 3F4040403F "
        "1F2040201F 3F4038403F 6314081463 0304780403 6151494543".split(),
    )
}
SECTOR = 8  # mask columns per letter: 5 for the letter, 3 around it
MASK_W, MASK_H = SECTOR * LETTERS, 9


def mask_pixels(word: str, styles: list[int]) -> list[tuple[int, int, int, int]]:
    """Shape of the letters; alpha is 1 + the style that shows them."""
    rows = [[(0, 0, 0, 0)] * MASK_W for _ in range(MASK_H)]
    for i, (letter, style) in enumerate(zip(word, styles)):
        for x, column in enumerate(FONT[letter]):
            for y in range(7):
                if column >> y & 1:
                    rows[1 + y][i * SECTOR + 1 + x] = (0, 0, 0, style + 1)
    return [pixel for row in rows for pixel in row]


# --- Lens ring -----------------------------------------------------------------------


def lens_radius2(rows: int) -> float:
    return rows * rows / 4.0 + 0.01


@lru_cache
def ring_text(rows: int) -> list[tuple[int, int, str]]:
    """Outline of a lens of ``rows`` rows, as ``(row, column, text)`` from its center.

    It goes through the cells just outside of the disc tested by the shaders.
    """
    top = -(rows - 1) / 2.0
    edge = []  # column of the outline, on each row
    for i in range(rows):
        y = top + i
        edge.append(int(floor(2.0 * sqrt(lens_radius2(rows) - y * y))) + 1)
    first = edge[0]
    bar = "─" * (2 * first - 1)
    out = [(-1, -first, f"╭{bar}╮"), (rows, -first, f"╰{bar}╯")]
    for i, inner in enumerate(edge):
        upper = i < rows / 2
        outer = max(inner, edge[min(i + 1, rows - 1) if upper else max(i - 1, 0)])
        if outer == inner:
            left = right = "│"
        else:
            bar = "─" * (outer - inner - 1)
            left, right = f"╭{bar}╯", f"╰{bar}╮"
            if not upper:
                left, right = f"╰{bar}╮", f"╭{bar}╯"
        out += [(i, -outer, left), (i, inner, right)]
    return out


# --- View ----------------------------------------------------------------------------

LENS_MIN, LENS_MAX = 4, 14  # rows
CLOCK = 240.0  # seconds for the three words
ROUNDS = 3
PENALTY = 10.0
IDLE = 20.0  # seconds without input before the scene plays by itself
HOLD = 0.35  # seconds a letter must stay in the lens to be collected
FOV = glm.radians(45.0)  # vertical
CAMERA = glm.vec3(0.0, 1.0, -6.8)
# Attract mode: (style outside, style inside), changed every ATTRACT_STEP seconds.
ATTRACT = [(0, 1), (0, 3), (2, 0), (4, 1), (3, 5), (1, 4), (5, 2)]
ATTRACT_STEP = 1.6

WHITE, GREY, GOLD = (240, 240, 245), (130, 130, 145), (255, 225, 120)
GREEN, RED = (110, 255, 140), (255, 100, 100)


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


class GlyphLens(TT3DViewStandAlone):
    BINDINGS = [
        Binding("space", "lens_style", "Lens style"),
        Binding("tab", "outer_style", "Outer style"),
        Binding("left", "spin(-1)", "Spin"),
        Binding("right", "spin(1)", "Spin"),
        Binding("o", "next_object", "Object"),
        Binding("enter", "guess", "Guess"),
    ]

    def compose(self) -> ComposeResult:
        yield GameFooter(show_command_palette=False)

    def initialize(self) -> None:
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        space = find_glyph_indices_py(" ")
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), space)
        textures = self.rc.texture_buffer
        matcaps = textures.add_texture(
            TILE, TILE * len(STYLES), matcap_pixels(), False, False, "nearest"
        )
        self.mask = textures.add_texture(
            MASK_W, MASK_H, [(0, 0, 0, 0)] * (MASK_W * MASK_H), True, False, "nearest"
        )

        # One material per object: only the normals and the band of letters change.
        self.lens_materials: list[int] = []
        self.objects: list[TT3DPolygon] = []
        for name, surface, _, (low, high) in OBJECTS:
            closed = name in ("donut", "twisted ring")  # v goes round the tube
            normals = textures.add_texture(
                *(NORMAL_U, NORMAL_V, normal_pixels(surface)), True, closed, "bilinear"
            )
            material = self.add_shader(
                *(LENS_SRC, "lens"),
                u_lens=glm.vec2(0),
                u_radius2=1.0,
                u_out=0.0,
                u_in=1.0,
                u_to_x=glm.vec4(0),
                u_to_y=glm.vec4(0),
                u_all=0.0,
                u_top=high,
                u_band=1.0 / (high - low),
                u_inv_rows=1.0 / len(STYLES),
                u_normals=normals,
                u_matcaps=matcaps,
                u_mask=self.mask,
            )
            self.lens_materials.append(material)
            self.objects.append(self.add(surface_mesh(surface), material))

        self.stage = self.add_shader(
            *(FLOOR_SRC, "stage"),
            u_lens=glm.vec2(0),
            u_radius2=1.0,
            u_tint=glm.vec3(1),
            u_dot=find_glyph_indices_py("."),
            u_plus=find_glyph_indices_py("+"),
            u_space=space,
        )
        lay_flat = glm.rotate(pi / 2, glm.vec3(1, 0, 0)) * glm.scale(
            glm.vec3(32, 32, 1)
        )
        floor_quad = self.add(Prefab3D.unitary_square(), self.stage)
        floor_quad.local_transform = glm.translate(glm.vec3(-16, -2.7, -5)) * lay_flat

        self.camera.move_at(CAMERA)
        self.camera.point_at(glm.vec3(0))
        self.view_size = (0, 0)

        self.object = 0
        self.outer, self.inner = ATTRACT[0]
        self.lens_rows = 12
        self.lens = glm.vec2(0)  # column and row of its center
        self.mouse: tuple[int, int] | None = None
        self.last_mouse = self.last_input = -IDLE
        self.angle, self.spin = 0.4, 0.6  # around the axis of the object
        self.sway = 1.0  # 1: the object tumbles, 0: it stands still to be read

        # Seeded again when a game starts, by the moment of the key press.
        self.rng = Random(3)
        self.start_attract()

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
            # Stands for index 0, which is "!": the donut ramp needs that glyph.
            default_glyph=find_glyph_indices_py("!"),
            time_f32_reg=regs.var_name_to_registers[GLOBAL_VAR_TT_TIME][1],
            register_seed=regs.get_register_list(),
            ssa_json=regs.ssa_json(),
        )
        return self.rc.material_buffer.add_shader(shader)

    def set_uniforms(self, material: int, **uniforms) -> None:
        for name, value in uniforms.items():
            self.rc.material_buffer.set_shader_uniform(material, name, value)

    # --- Game: attract -> play -> solved -> play ... -> over -> attract ---------------

    def start_attract(self) -> None:
        self.state = "attract"
        self.new_word()

    def start_game(self, now: float) -> None:
        self.rng.seed(int(now * 1000))
        self.words = self.rng.sample(WORDS, ROUNDS)
        self.round = 0
        self.ends_at = now + CLOCK
        self.outer, self.inner = 0, 1
        self.state = "play"
        self.new_word()

    def new_word(self) -> None:
        self.word = self.rng.choice(WORDS)
        if self.state == "play":
            self.word = self.words[self.round]
        # Five letters, five different styles.
        self.letter_styles = self.rng.sample(range(len(STYLES)), LETTERS)
        self.found = [False] * LETTERS
        self.held = 0.0  # seconds the current letter has been in the lens
        self.guess: str | None = None  # the letters typed so far
        self.note, self.note_color, self.note_until = "", WHITE, 0.0
        pixels = mask_pixels(self.word, self.letter_styles)
        self.rc.texture_buffer.update_texture(self.mask, pixels)

    def say(self, text: str, color, seconds: float = 2.5) -> None:
        self.note, self.note_color = text, color
        self.note_until = self.time_since_start() + seconds

    def solve(self) -> None:
        now = self.time_since_start()
        self.guess = None
        self.found = [True] * LETTERS
        self.round += 1
        if self.round == ROUNDS:
            self.score = self.ends_at - now
            self.state = "over"
            return
        self.state, self.resume_at = "solved", now + 2.5
        self.ends_at += 2.5  # the clock waits for the next word
        self.say(f"SOLVED! word {self.round + 1} of {ROUNDS} is next", GREEN)

    def wake(self) -> bool:
        """Note an input. False if it only started a new game."""
        self.last_input = now = self.time_since_start()
        if self.state in ("attract", "over"):
            self.start_game(now)
            return False
        return True

    def submit(self) -> None:
        guess, self.guess = self.guess, None
        if len(guess) < LETTERS:
            return self.say("guess cancelled", GREY)
        if guess == self.word:
            return self.solve()
        self.ends_at -= PENALTY
        self.say(f"not {guess}: -{PENALTY:.0f} s", RED)

    # --- Input ------------------------------------------------------------------------

    def action_lens_style(self) -> None:
        self.wake()
        self.inner = (self.inner + 1) % len(STYLES)

    def action_outer_style(self) -> None:
        self.wake()
        self.outer = (self.outer + 1) % len(STYLES)

    def action_spin(self, direction: int) -> None:
        self.wake()
        self.spin = min(3.0, max(-3.0, self.spin + 0.9 * direction))

    def action_next_object(self) -> None:
        self.wake()
        self.object = (self.object + 1) % len(OBJECTS)

    def action_guess(self) -> None:
        if self.wake() and self.state == "play":
            self.guess = ""

    async def on_event(self, event: events.Event) -> None:
        # While a guess is typed, letters are letters: no binding must see them.
        if isinstance(event, events.Key) and self.guess is not None:
            if event.key not in ("escape", "ctrl+q"):
                event.stop()
                self.type_key(event)
                return
        await super().on_event(event)
        if isinstance(event, events.MouseMove):
            self.mouse = (event.x, event.y)
            self.last_mouse = self.time_since_start()
        elif isinstance(event, events.MouseDown):
            self.wake()
        elif isinstance(event, events.MouseScrollUp):
            self.resize_lens(1)
        elif isinstance(event, events.MouseScrollDown):
            self.resize_lens(-1)

    def type_key(self, event: events.Key) -> None:
        self.wake()
        letter = (event.character or "").upper()
        if event.key == "enter":
            self.submit()
        elif event.key == "backspace":
            self.guess = self.guess[:-1]
        elif letter in FONT and len(self.guess) < LETTERS:
            self.guess += letter

    def resize_lens(self, step: int) -> None:
        self.last_mouse = self.time_since_start()
        self.lens_rows = min(LENS_MAX, max(LENS_MIN, self.lens_rows + step))

    # --- Frame ------------------------------------------------------------------------

    def update_step(self, delta_time: float) -> None:
        t = self.time_since_start()
        self.fit_camera()
        self.update_state(t)
        self.move_lens(t)

        attract = self.state == "attract"
        self.sway += (float(attract) - self.sway) * min(1.0, delta_time * 3.0)
        # A push fades to a slow drift, in the same direction.
        rest = (0.6 if attract else 0.12) * (1.0 if self.spin >= 0 else -1.0)
        self.spin += (rest - self.spin) * min(1.0, delta_time * 0.9)
        self.angle -= self.spin * delta_time

        tilt = OBJECTS[self.object][2] + self.sway * (0.2 + 0.45 * sin(t * 0.8))
        roll = self.sway * 0.45 * sin(t * 0.55 + 0.6)
        self.pose = (
            glm.rotate(roll, glm.vec3(0, 0, 1))
            * glm.rotate(-tilt, glm.vec3(1, 0, 0))
            * glm.rotate(self.angle, glm.vec3(0, 1, 0))
        )
        for i, shape in enumerate(self.objects):
            # The hidden objects wait behind the camera.
            away = glm.translate(glm.vec3(0, 0, -60))
            shape.set_local_transform(self.pose if i == self.object else away)
        if self.state == "play":
            self.collect(delta_time)
        self.send_uniforms()

    def fit_camera(self) -> None:
        """Keep the whole object in view, for any shape of the terminal."""
        w, h = max(self.size.width, 3), max(self.size.height, 3)
        if (w, h) == self.view_size:
            return
        self.view_size = (w, h)
        aspect = w / (h * self.camera.character_factor)
        vertical = 2.0 * atan(tan(FOV / 2) * max(1.0, 1.1 / aspect))
        # The camera divides its angle by the aspect ratio.
        self.camera.set_projectioninfo(
            fov_radians=vertical * aspect, dist_min=0.2, dist_max=60.0
        )

    def update_state(self, t: float) -> None:
        idle = t - max(self.last_input, self.last_mouse) > IDLE
        if self.state != "attract" and idle:
            self.start_attract()
        elif self.state == "solved" and t >= self.resume_at:
            self.state = "play"
            self.new_word()
        elif self.state == "play" and t >= self.ends_at:
            self.state, self.score, self.guess = "over", 0.0, None
        if self.state == "attract":
            step = int(t / ATTRACT_STEP)
            self.outer, self.inner = ATTRACT[step % len(ATTRACT)]
            self.object = step // len(ATTRACT) % len(OBJECTS)

    def move_lens(self, t: float) -> None:
        """Center of the lens: under the mouse, or wandering in attract mode."""
        w, h = self.view_size
        if self.mouse is not None and (
            self.state != "attract" or t - self.last_mouse < 4
        ):
            x, y = self.mouse
        else:
            x = round(w * 0.5 + min(w * 0.4, h * 0.62) * sin(t * 1.1 + 0.9))
            y = round(h * 0.5 + h * 0.2 * cos(t * 1.7 + 0.9))
        # An even number of rows has its center between two rows.
        self.lens = glm.vec2(x, y - 0.5 * (self.lens_rows % 2 == 0))

    def letter_cell(self, i: int) -> glm.vec2 | None:
        """Column and row of letter ``i``; None when it does not face the camera."""
        _, surface, _, (low, high) = OBJECTS[self.object]
        u, v = (i + 0.5) / LETTERS, (low + high) / 2
        to_view = self.camera.view_matrix_3D() * self.pose
        at = to_view * glm.vec4(surface(u, v), 1.0)
        facing = glm.mat3(to_view) * surface_normal(surface, u, v % 1.0)
        if glm.dot(facing, glm.normalize(glm.vec3(at))) > -0.6:
            return None
        clip = self.camera.perspective_matrix * at
        w, h = self.view_size
        return glm.vec2((clip.x / clip.w + 1) * w, (1 - clip.y / clip.w) * h) / 2

    def collect(self, delta_time: float) -> None:
        """Take the letter shown by the lens, once it has been held long enough."""
        held, self.held = self.held, 0.0
        if self.inner not in self.letter_styles:
            return
        i = self.letter_styles.index(self.inner)
        cell = None if self.found[i] else self.letter_cell(i)
        if cell is None:
            return
        d = cell - self.lens
        if d.x * d.x / 4 + d.y * d.y > lens_radius2(self.lens_rows):
            return
        self.held = held + delta_time
        if self.held >= HOLD:
            self.held, self.found[i] = 0.0, True
            self.say(f"found {self.word[i]}!", GREEN)
            if all(self.found):
                self.solve()

    def send_uniforms(self) -> None:
        # Rows of the view-model matrix, scaled so that a normal stored as a color
        # gives a position in the tile: x to the right, y down.
        to_view = glm.transpose(glm.mat3(self.camera.view_matrix_3D() * self.pose))
        right, up = to_view[0], to_view[1]
        shared = {"u_lens": self.lens, "u_radius2": lens_radius2(self.lens_rows)}
        self.set_uniforms(
            self.lens_materials[self.object],
            u_to_x=glm.vec4(right * 0.98, 0.5 - 0.49 * (right.x + right.y + right.z)),
            u_to_y=glm.vec4(up * -0.98, 0.5 + 0.49 * (up.x + up.y + up.z)),
            u_out=float(self.outer),
            u_in=float(self.inner),
            u_all=float(self.state in ("solved", "over")),
            **shared,
        )
        tint = glm.vec3(TINTS[self.outer]) / 255.0
        self.set_uniforms(self.stage, u_tint=tint, **shared)

    def before_render_step(self) -> None:
        # 6 bits per channel: fewer bits shift the hue of the dark back colors.
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(6, 6, 6)
        self.rc.drawing_buffer.set_bit_size_back(6, 6, 6)

    def post_render_step(self) -> None:
        self.draw_ring()
        self.draw_hud()

    def draw_ring(self) -> None:
        top = int(self.lens.y - (self.lens_rows - 1) / 2)
        color = GREEN if self.held > 0 else GOLD
        for row, col, text in ring_text(self.lens_rows):
            self.rc.draw_text(top + row, int(self.lens.x) + col, text, color)

    def write(self, row: int, col: int, *parts) -> None:
        """Write ``(text, color)`` parts one after the other."""
        for text, color in parts:
            self.rc.draw_text(row, col, text, color)
            col += len(text)

    def draw_hud(self) -> None:
        # From row 1: the frame rate bar of the launcher covers row 0.
        t = self.time_since_start()
        style = (STYLES[self.inner].ljust(9), TINTS[self.inner])
        if self.state == "attract":
            self.write(1, 1, ("GLYPH LENS  ", GOLD), style)
            self.write(2, 1, ("press a key: find the hidden word", GREY))
            return
        if self.state == "over":
            won = self.score > 0
            title = f"FINAL TIME {self.score:.1f} s left" if won else "TIME IS UP"
            self.write(1, 1, (title, GREEN if won else RED))
            self.write(2, 1, (f"the word was {self.word}  press a key", GREY))
            return
        slots = " ".join(c if ok else "_" for c, ok in zip(self.word, self.found))
        left = max(0, int(self.ends_at - t))
        self.write(
            *(1, 1),
            *(("LENS ", GREY), style, ("WORD ", GREY), (slots, WHITE)),
            (f"  {self.found.count(False)} left", GREY),
            (f"  {left // 60}:{left % 60:02}", RED if left < 30 else GOLD),
        )
        if self.guess is not None:
            typed = " ".join(self.guess.ljust(LETTERS, "_"))
            self.write(2, 1, ("GUESS ", GOLD), (typed, WHITE), ("  enter: ok", GREY))
        elif t < self.note_until:
            self.write(2, 1, (self.note, self.note_color))


class GlyphLensApp(App):
    TITLE = "tt3de glyph lens"
    SUB_TITLE = "move: lens · scroll: size · find the hidden word"

    def compose(self) -> ComposeResult:
        yield Header()
        yield GlyphLens()


if __name__ == "__main__":
    app = GlyphLensApp()
    app._disable_tooltips = True
    app.run()
