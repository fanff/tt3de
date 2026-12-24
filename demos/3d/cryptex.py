# -*- coding: utf-8 -*-
"""Cryptex: guess the word of five letters written on the rings of a cylinder.

- **letters**: turn a ring to that letter, and go to the next ring; **backspace**: go back;
- **left** / **right**: choose a ring; **up** / **down**: turn it by one letter;
- **mouse**: drag a ring, throw it, or use the wheel;
- **enter**: try the word, then next word; **tab**: get one letter, for the price of a try.

You have six tries. After each one the metal gives the answer: green for the right place,
yellow for a letter that is elsewhere, dark for a letter that is not in the word. The
rings remember it, so they are also the list of the letters that remain.

How it works: a font of 26 letters is rolled around each ring, and alpha holds the
character of each letter, so that a letter is drawn with itself. One 5 x 26 texture holds
the color of every letter on every ring. The active letters are shown again by five
quads in front of the rings, a magnifier: they are placed on whole cells of the terminal
to be sharp at any size.

Run:
    uv run python demos/3d/cryptex.py

Expected performance (``scripts/dev_demo_bench.py``, release build, Apple silicon):
median 0.78 ms and p99 0.93 ms per frame at 120x40, 1.37 ms and 1.68 ms at 200x56.
The budget is a p99 of 2 ms at 120x40.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from math import atan, cos, exp, floor, pi, sin, tan
from random import Random
from string import ascii_uppercase as ALPHABET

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

WORDS = """
about above actor adult after again agent alarm album alive allow alone angel anger angle
apple arena armor arrow awake bacon badge baker beach beard beast berry birth black blade
blank blast blaze blend blind block blood board boost brain brave bread break brick bride
brief bring broom brown brush build bunch cabin cable camel candy canoe chain chair chalk
charm chase cheap cheek chess chest chief child clean clear climb clock close cloud coach
coast comet coral couch crane crash cream crowd crown dance devil diary dream dress drift
drink drive eagle early earth elbow empty enemy enjoy entry equal event extra faith fancy
fever field fight flame flash float flood floor flour fluid focus force forest frame fresh
frost fruit ghost giant glass globe glory glove glyph grape grass green guest guide happy
heart heavy honey horse hotel house human image ivory jelly jewel judge juice knife knock
laser laugh layer lemon level light lucky lunch magic maple march metal model money month
motor mouse mouth movie music night noise north novel nurse ocean olive onion opera orbit
paint panel paper party peace pearl phone photo piano pilot pixel pizza place plane planet
plant plate point power price pride print prize proud queen quick quiet radio raven river
robot round royal salad scale scene score shade shape shark sharp sheep shelf shine shirt
shore skate skill sleep smile smoke snake solid sound south space spark spice spoon sport
staff stage stair stamp steam steel stone storm story sugar swamp sweet sword table tiger
toast torch tower track train treat trick truck uncle unity value video voice wagon water
whale wheat wheel white witch world wrist young zebra
""".upper().split()
WORDS = [word for word in WORDS if len(word) == 5]

# Letters of 5 x 5 points: one digit in base 32 for each line.
FONT = {
    char: [int(digit, 32) for digit in lines]
    for char, lines in zip(
        ALPHABET,
        """ehvhh uhuhu fgggf uhhhu vgugv vgugg fgjhf hhvhh v444v 722ic hisih ggggv hrlhh
        hpljh ehhhe uhugg ehlid uhuih fge1u v4444 hhhhe hhha4 hhlrh ha4ah ha444 v248v""".split(),
    )
}

# --- Rules ---------------------------------------------------------------------------

RINGS, TRIES, N = 5, 6, len(ALPHABET)
UNKNOWN, ABSENT, PRESENT, ELSEWHERE, RIGHT, LOST = range(6)


def marks(guess: str, answer: str) -> list[int]:
    """What each letter of a try is worth.

    The right places first: they use up their copies of a letter.
    """
    rest = Counter(a for g, a in zip(guess, answer) if g != a)
    result = []
    for g, a in zip(guess, answer):
        if g == a:
            result.append(RIGHT)
        elif rest[g] > 0:
            rest[g] -= 1
            result.append(ELSEWHERE)
        else:
            result.append(ABSENT)
    return result


class Puzzle:
    """A word to find, and what is known about it."""

    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.tries: list[tuple[str, list[int]]] = []
        # What was learned of a letter at one place.
        self.places: list[dict[str, int]] = [{} for _ in range(RINGS)]

    def submit(self, word: str) -> list[int]:
        found = marks(word, self.answer)
        self.tries.append((word, found))
        return found

    def learn(self, ring: int, letter: str, mark: int) -> None:
        self.places[ring][letter] = mark

    def state(self, ring: int, letter: str) -> int:
        """What to show for a letter of a ring."""
        if letter in self.places[ring]:
            return self.places[ring][letter]
        seen = {place[letter] for place in self.places if letter in place}
        if seen & {RIGHT, ELSEWHERE}:
            return PRESENT
        return ABSENT if ABSENT in seen else UNKNOWN

    def hint(self) -> int | None:
        """The ring of a letter that is given, for the price of a try."""
        if len(self.tries) >= TRIES - 1:
            return None
        for ring, letter in enumerate(self.answer):
            if self.places[ring].get(letter) != RIGHT:
                word = "." * ring + letter + "." * (RINGS - 1 - ring)
                self.tries.append((word, [RIGHT if c != "." else ABSENT for c in word]))
                return ring
        return None

    @property
    def won(self) -> bool:
        return any(word == self.answer for word, _ in self.tries)

    @property
    def lost(self) -> bool:
        return not self.won and len(self.tries) >= TRIES

    def possible(self) -> list[str]:
        """The words of the list that agree with all the tries."""
        real = [t for t in self.tries if "." not in t[0]]
        return [w for w in WORDS if all(marks(g, w) == found for g, found in real)]


class Ring:
    """How a ring turns. One unit is one letter, and the position is never wrapped."""

    def __init__(self, position: float = 0.0) -> None:
        self.position = position
        self.speed = 0.0
        self.target: float | None = position  # None while it turns freely
        self.held = False  # the target is the mouse

    @property
    def letter(self) -> str:
        """The letter where it is, or where it goes."""
        place = self.position if self.target is None else self.target
        return ALPHABET[round(place) % N]

    @property
    def still(self) -> bool:
        if self.held or self.target is None:
            return False
        return abs(self.target - self.position) < 0.02 and abs(self.speed) < 0.1

    def turn(self, letters: int) -> None:
        start = self.position if self.target is None else self.target
        self.target = round(start) + letters

    def go(self, letter: str, turns: int = 0) -> None:
        """The shortest way to a letter, and some full turns for the show."""
        start = self.position if self.target is None else self.target
        away = (ALPHABET.index(letter) - round(start) + N // 2) % N - N // 2
        self.target = round(start) + away + (N * turns if away >= 0 else -N * turns)

    def throw(self, speed: float) -> None:
        self.speed, self.target, self.held = speed, None, False

    def step(self, dt: float) -> None:
        parts = max(1, round(dt * 120))
        dt /= parts
        for _ in range(parts):
            if self.target is None:
                self.speed *= exp(-1.7 * dt)
                if abs(self.speed) < 3.0:
                    self.target = round(self.position + self.speed * 0.2)
            else:
                # A spring. Softer in the hand: the ring is heavy.
                pull, brake = (90.0, 17.0) if self.held else (130.0, 17.0)
                away = self.target - self.position
                self.speed += (away * pull - self.speed * brake) * dt
            self.position += self.speed * dt


# --- Shaders -------------------------------------------------------------------------

RING_SRC = """
def ring(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    n: vec3 = -normalize(tt_Normal)
    # The light does not turn with the ring.
    l: float = max(dot(n, vec3(-0.15, 0.42, -0.89)), 0.0)
    h: float = l * l * l * l * l * l
    if tt_TexCoord0.x > 1.5:
        # The sides, with engraved circles. They are seen when the cylinder opens.
        e: float = 0.10 + u_light * 0.9 * (1.0 - tt_TexCoord0.y)
        if fract(tt_TexCoord0.y * 3.0) > 0.6:
            e = e * 0.6
        return (vec4(e, e * 0.75, e * 0.4, 1.0), vec4(e * 0.7, e * 0.5, e * 0.2, 1.0), u_side)
    t: vec4 = tt_texture(u_known, tt_TexCoord0)
    x: float = tt_TexCoord0.x * 5.0
    s: vec4 = tt_texture(u_font, vec2(fract(x), tt_TexCoord0.y))
    if abs(floor(x) - u_picked) < 0.5:
        l = l * 1.25 + 0.06
    k: float = 0.12 + 0.80 * l
    m: vec3 = vec3(t.x, t.y, t.z) * k + vec3(1.0, 0.85, 0.65) * (h * 0.22)
    b: vec4 = vec4(m.x * 0.36, m.y * 0.36, m.z * 0.36, 1.0)
    if s.x > 0.5:
        w: float = (0.12 + 0.75 * l) * t.w
        return (vec4(w, w, w * 0.9, 1.0), b, int(s.w * 255.0 + 0.5))
    r: vec4 = tt_texture(u_ramp, vec2(clamp(l * 0.8 + h * 0.2, 0.0, 0.99), 0.5))
    return (vec4(m.x * 0.7, m.y * 0.7, m.z * 0.7, 1.0), b, int(r.w * 255.0 + 0.5))
"""

LENS_SRC = """
def lens(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    # Cell of the terminal inside the lens.
    c: float = floor(tt_TexCoord0.x * u_cells.x + 0.3)
    r: float = floor(tt_TexCoord0.y * u_cells.y + 0.3)
    m: vec3 = u_tint
    if r < 0.5 or r > u_cells.y - 1.5:
        # The frame.
        f: float = 0.45 + 0.55 * u_on
        g: int = u_line
        if u_on > 0.5 and abs(c + 0.5 - u_cells.x * 0.5) < 1.1:
            g = u_down
            if r < 0.5:
                g = u_up
        return (vec4(f, f * 0.82, f * 0.5, 1.0), vec4(0.10, 0.07, 0.04, 1.0), g)
    x: float = (c + 0.5 - u_cells.x * 0.5) / (2.0 * u_zoom) + 4.51
    y: float = (r + 0.5 - u_cells.y * 0.5) / u_zoom + 3.51
    s: vec4 = vec4(0.0, 0.0, 0.0, 0.0)
    if x > 0.0 and x < 9.0:
        s = tt_texture(u_font, vec2(x / 9.0, fract((u_turn * 7.0 + y) / 182.0)))
    # Glass: lighter at the top, with a reflection.
    a: float = 0.20 + 0.10 * (1.0 - r / u_cells.y) + 0.10 * u_flash
    if abs(c + r * 2.0 - u_cells.x * 0.85) < 1.6:
        a = a + 0.06
    if s.x > 0.5:
        b: float = 0.62 + 0.25 * u_flash
        return (vec4(1.0, 1.0, 0.95, 1.0), vec4(m.x * b, m.y * b, m.z * b, 1.0), int(s.w * 255.0 + 0.5))
    return (vec4(0.0, 0.0, 0.0, 1.0), vec4(m.x * a, m.y * a, m.z * a, 1.0), u_blank)
"""

CAP_SRC = """
def cap(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    n: vec3 = -normalize(tt_Normal)
    l: float = max(dot(n, vec3(-0.15, 0.42, -0.89)), 0.0)
    l = 0.12 + 0.8 * l * l
    # Notches all around, for the fingers.
    if fract(tt_TexCoord0.y * 40.0) > 0.5:
        l = l * 0.55
    return (vec4(l, l * 0.72, l * 0.36, 1.0), vec4(l * 0.5, l * 0.33, l * 0.14, 1.0), u_glyph)
"""

CORE_SRC = """
def core(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    # What is inside: dark, until the cylinder opens.
    p: vec2 = floor(vec2(tt_TexCoord0.x * 90.0, tt_TexCoord0.y * 26.0 - tt_Time * 9.0))
    h: float = fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.547)
    l: float = u_light * (0.65 + 0.35 * h)
    g: int = u_blank
    if h > 0.6 and u_light > 0.1:
        g = u_star
    return (vec4(l, l, l * 0.9, 1.0), vec4(0.03 + l, 0.02 + l * 0.82, 0.02 + l * 0.42, 1.0), g)
"""

DUST_SRC = """
def dust(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    p: vec2 = tt_TexCoord0
    # A beam of light from the top left, and the light of the open cylinder.
    d: float = abs(p.x * 0.75 + p.y - 0.62) * (1.6 + 1.2 * p.x)
    l: float = clamp(1.0 - d * 2.2, 0.0, 1.0) * 0.55
    q: vec2 = vec2(p.x - 0.5, p.y - 0.5)
    l = l + u_light * 1.9 / (1.0 + dot(q, q) * 7.0)
    b: vec4 = vec4(0.022 + l * 0.13, 0.024 + l * 0.10, 0.045 + l * 0.06, 1.0)
    # Two layers of slow dust.
    for i in range(2):
        z: float = float(i) * 0.5 + 1.0
        a: vec2 = vec2(p.x * 95.0 * z + tt_Time * 0.8 * z, p.y * 34.0 * z - tt_Time * (0.35 + u_light * 9.0))
        c: vec2 = floor(a)
        h: float = fract(sin(dot(c, vec2(12.9898, 78.233)) + z) * 43758.547)
        if h > 0.985:
            k: float = 0.12 + l * 0.9
            return (vec4(k, k * 0.85, k * 0.6, 1.0), b, u_dot)
    return (b, b, u_blank)
"""

SPARK_SRC = """
def spark(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    s: vec4 = tt_texture(u_font, tt_TexCoord0)
    if s.x > 0.5:
        return (vec4(1.0, 0.95, 0.7, 1.0), vec4(0.85, 0.6, 0.15, 1.0), int(s.w * 255.0 + 0.5))
    return (vec4(0.0, 0.0, 0.0, 0.0), vec4(0.0, 0.0, 0.0, 0.0), u_blank)
"""

# --- View ----------------------------------------------------------------------------

RADIUS, WIDTH, PITCH = 1.9, 1.14, 1.2
CAP = 0.30  # width of a cap
GAP = 0.17  # between two rings when the cylinder is open
FOV = glm.radians(40)
IDLE = 20.0
REVEAL, SPIN = 0.34, 0.55  # seconds between two rings, and for one to turn
SPARKS = 30
WHITE, GREY, GOLD = (240, 240, 245), (140, 140, 155), (255, 215, 120)
BACK = (14, 12, 16)  # behind the texts
AWAY = glm.translate(glm.vec3(0, 0, -200))
# Metal of a letter, and how bright the letter is.
METALS: dict[int, tuple[Color, int]] = {
    UNKNOWN: ((215, 125, 60), 235),
    ABSENT: ((62, 62, 74), 95),
    PRESENT: ((235, 175, 50), 255),
    ELSEWHERE: ((255, 215, 25), 255),
    RIGHT: ((50, 215, 90), 255),
    LOST: ((235, 70, 60), 255),
}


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


class Cryptex(TT3DViewStandAlone):
    BINDINGS = [
        Binding("left", "pick(-1)", "Ring"),
        Binding("right", "pick(1)", "Ring", show=False),
        Binding("up", "turn(1)", "Turn"),
        Binding("down", "turn(-1)", "Turn", show=False),
        Binding("enter", "enter", "Try the word"),
        Binding("tab", "hint", "A letter for a try"),
        Binding("backspace", "pick(-1)", "Back", show=False),
    ]

    def __init__(self, *args, **kwargs) -> None:
        sizes = {"vertex_buffer_size": 8192, "uv_buffer_size": 8192}
        super().__init__(*args, transform_buffer_size=128, **sizes, **kwargs)

    def compose(self) -> ComposeResult:
        yield GameFooter(show_command_palette=False)

    def initialize(self) -> None:
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        glyph = find_glyph_indices_py
        blank = glyph(" ")
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), blank)
        textures = self.rc.texture_buffer
        font = textures.add_texture(*font_texture(), False, True, "nearest")
        ramp = textures.add_text_texture([" .:-=+*#"])
        self.tints = [(0.0,) * 4] * (RINGS * N)
        self.known = textures.add_texture(
            *(RINGS, N, bytes(RINGS * N * 4), False, True, "nearest")
        )
        self.metal = self.add_shader(
            *(RING_SRC, "ring"),
            u_font=font,
            u_ramp=ramp,
            u_known=self.known,
            u_picked=0.0,
            u_light=0.0,
            u_side=glyph("-"),
        )
        self.dust = self.add_shader(
            *(DUST_SRC, "dust"), u_light=0.0, u_dot=glyph("."), u_blank=blank
        )
        self.core = self.add_shader(
            *(CORE_SRC, "core"), u_light=0.0, u_star=glyph("*"), u_blank=blank
        )
        cap = self.add_shader(CAP_SRC, "cap", u_glyph=glyph("="))
        spark = self.add_shader(
            *(SPARK_SRC, "spark"),
            transparent=True,
            u_font=font,
            u_blank=blank,
        )
        self.ring_shapes = [self.add(ring_mesh(i), self.metal) for i in range(RINGS)]
        self.caps = [self.add(tube(CAP, RADIUS + 0.08, 40), cap) for _ in range(2)]
        self.add(tube(RINGS * PITCH + 1.4, RADIUS * 0.72, 26), self.core)
        self.lenses = []
        for _ in range(RINGS):
            lens = self.add_shader(
                *(LENS_SRC, "lens"),
                u_font=font,
                u_cells=glm.vec2(1),
                u_zoom=1.0,
                u_turn=0.0,
                u_tint=glm.vec3(0),
                u_on=0.0,
                u_flash=0.0,
                u_line=glyph("═"),
                u_up=glyph("▲"),
                u_down=glyph("▼"),
                u_blank=blank,
            )
            self.lenses.append((self.add(unit_quad(), lens), lens))
        self.backdrop = self.add(unit_quad(), self.dust)
        self.spark_shapes = [
            self.add(spark_mesh(k), spark, transparent=True) for k in range(SPARKS)
        ]

        self.view_size = (0, 0)
        self.rng = Random(5)
        self.rings = [Ring(ALPHABET.index(c)) for c in "TT3DE".replace("3", "H")]
        self.flash = [0.0] * RINGS
        self.auto = True
        self.last_input = 0.0
        self.streak = 0
        self.open = 0.0
        self.grabbed: tuple[int, float, float] | None = None
        self.rows_per_letter = 4.0
        self.new_word("GLYPH")
        self.guess = "GRAPE"  # the first one of the attract mode

    def add(
        self, shape: TT3DPolygon, material: int, transparent: bool = False
    ) -> TT3DPolygon:
        shape.material_id = material
        shape.transparent = transparent
        self.rc.append_root(shape)
        return shape

    def add_shader(
        self, src: str, entry: str, transparent: bool = False, **uniforms
    ) -> int:
        types = {name: type(value) for name, value in uniforms.items()}
        bytecode, regs = all_passes_compilation(
            src, entry, {GLOBAL_VAR_TT_TIME: float, **types}
        )
        for name, value in uniforms.items():
            regs.set_variable(name, value)
        overlay = {"blend_mode": "alpha_blend", "glyph_policy": "replace_from_shader"}
        shader = materials.ShaderPy(
            bytecode,
            default_glyph=0,
            time_f32_reg=regs.var_name_to_registers[GLOBAL_VAR_TT_TIME][1],
            register_seed=regs.get_register_list(),
            ssa_json=regs.ssa_json(),
            **(overlay if transparent else {}),
        )
        return self.rc.material_buffer.add_shader(shader)

    # --- The game ---------------------------------------------------------------------

    def new_word(self, answer: str | None = None) -> None:
        self.puzzle = Puzzle(answer or self.rng.choice(WORDS))
        self.phase = "play"  # then "reveal", then "play" again, "won" or "lost"
        self.phase_time = 0.0
        self.picked = 0
        self.typed = 0  # letters typed by the attract mode
        self.guess = self.rng.choice(WORDS)

    @property
    def word(self) -> str:
        return "".join(ring.letter for ring in self.rings)

    def wake(self) -> None:
        """Note an input. The first one starts a new word."""
        self.last_input = self.time_since_start()
        if self.auto:
            self.auto = False
            self.streak = 0
            # The clock of the player chooses the words.
            self.rng = Random(int(self.last_input * 1000))
            self.new_word()

    def type_letter(self, letter: str) -> None:
        self.finish_reveal()
        if self.phase == "play":
            self.rings[self.picked].go(letter, turns=1)
            self.picked = min(self.picked + 1, RINGS - 1)

    def try_word(self) -> None:
        for ring in self.rings:
            ring.held = False
            ring.turn(0)
        self.grabbed = None
        self.found = self.puzzle.submit(self.word)
        self.shown = 0  # rings that gave their answer
        self.turned = 0  # rings that started to turn
        self.phase, self.phase_time = "reveal", 0.0

    def reveal(self) -> None:
        """One ring after the other: a full turn, then its color."""
        while self.turned < RINGS and self.phase_time >= self.turned * REVEAL:
            self.rings[self.turned].turn(N)
            self.turned += 1
        while self.shown < RINGS and self.phase_time >= self.shown * REVEAL + SPIN:
            ring = self.shown
            letter = self.puzzle.tries[-1][0][ring]
            self.puzzle.learn(ring, letter, self.found[ring])
            self.flash[ring] = 1.0
            self.shown += 1
        if self.phase_time >= RINGS * REVEAL + SPIN:
            self.phase_time, self.picked, self.typed = 0.0, 0, 0
            if self.puzzle.won:
                self.phase = "won"
                self.streak += 1
            elif self.puzzle.lost:
                self.phase = "lost"
                self.streak = 0
                for ring in self.rings:
                    ring.throw(self.rng.choice((-1, 1)) * self.rng.uniform(40, 60))
            else:
                self.phase = "play"
                if words := self.puzzle.possible():
                    self.guess = self.rng.choice(words)

    def finish_reveal(self) -> None:
        """For those who type faster than the rings turn."""
        if self.phase == "reveal":
            self.phase_time = RINGS * REVEAL + SPIN
            self.reveal()

    def action_enter(self) -> None:
        if self.auto:
            self.wake()
        elif self.phase == "play":
            self.wake()
            self.try_word()
        elif self.phase in ("won", "lost") and self.phase_time > 0.5:
            self.wake()
            self.new_word()

    def action_hint(self) -> None:
        self.wake()
        self.finish_reveal()
        if self.phase == "play" and (ring := self.puzzle.hint()) is not None:
            letter = self.puzzle.answer[ring]
            self.puzzle.learn(ring, letter, RIGHT)
            self.rings[ring].go(letter, turns=1)
            self.flash[ring] = 1.0

    def action_pick(self, step: int) -> None:
        self.wake()
        self.picked = (self.picked + step) % RINGS

    def action_turn(self, letters: int) -> None:
        self.wake()
        self.finish_reveal()
        if self.phase == "play":
            self.rings[self.picked].turn(letters)

    # --- Input ------------------------------------------------------------------------

    async def on_event(self, event: events.Event) -> None:
        if isinstance(event, events.Key):
            letter = (event.character or "").upper()
            if len(letter) == 1 and letter in ALPHABET:
                event.stop()
                event.prevent_default()
                self.wake()
                self.type_letter(letter)
                return
        await super().on_event(event)
        if isinstance(event, events.MouseDown):
            self.wake()
            self.finish_reveal()
            ring = self.ring_under(event.x)
            if ring is not None and self.phase == "play":
                self.picked = ring
                self.capture_mouse()
                self.grabbed = (ring, event.y, self.rings[ring].position)
                self.rings[ring].held = True
                self.rings[ring].target = self.rings[ring].position
        elif isinstance(event, events.MouseMove):
            self.last_input = self.time_since_start()
            if self.grabbed:
                ring, y, position = self.grabbed
                # The letters follow the hand: down is towards the previous one.
                self.rings[ring].target = (
                    position - (event.y - y) / self.rows_per_letter
                )
        elif isinstance(event, events.MouseUp):
            self.release_mouse()
            if self.grabbed:
                ring = self.rings[self.grabbed[0]]
                ring.throw(ring.speed)
                self.grabbed = None
        elif isinstance(event, (events.MouseScrollDown, events.MouseScrollUp)):
            self.wake()
            self.finish_reveal()
            ring = self.ring_under(event.x)
            if ring is not None and self.phase == "play":
                self.picked = ring
                down = isinstance(event, events.MouseScrollDown)
                self.rings[ring].turn(1 if down else -1)

    def ring_under(self, x: float) -> int | None:
        w, _ = self.view_size
        if not w:
            return None
        ring = floor((x + 0.5 - w / 2) / self.pitch_columns + RINGS / 2)
        return ring if 0 <= ring < RINGS else None

    # --- Frame ------------------------------------------------------------------------

    def update_step(self, delta_time: float) -> None:
        dt = min(delta_time, 0.1)
        self.phase_time += dt
        if not self.auto and self.time_since_start() - self.last_input > IDLE:
            self.auto = True
            self.new_word()
        if self.phase == "reveal":
            self.reveal()
        elif self.phase == "lost" and self.phase_time > 1.6:
            for i, letter in enumerate(self.puzzle.answer):
                if self.puzzle.places[i].get(letter) not in (LOST, RIGHT):
                    self.puzzle.learn(i, letter, LOST)
                self.rings[i].go(letter)
        if self.auto:
            self.play_alone()
        for ring in self.rings:
            ring.step(dt)
        self.flash = [max(0.0, f - dt * 1.6) for f in self.flash]
        goal = 1.0 if self.phase == "won" and self.phase_time > 0.25 else 0.0
        self.open += (goal - self.open) * min(1.0, dt * 4.5)
        self.place_camera()
        self.paint_known(dt)
        self.place_rings()
        self.place_sparks()

    def play_alone(self) -> None:
        """Attract mode: type a word that is still possible, try it, look at the answer."""
        if self.phase == "play":
            if self.typed < RINGS:
                if self.phase_time > 0.5 + 0.24 * self.typed:
                    self.type_letter(self.guess[self.typed])
                    self.typed += 1
            elif self.phase_time > 0.5 + 0.24 * RINGS + 0.55:
                self.try_word()
        elif self.phase in ("won", "lost") and self.phase_time > 5.0:
            self.new_word()

    def place_camera(self) -> None:
        self.view_size = w, h = max(self.size.width, 3), max(self.size.height, 3)
        aspect = w / (h * self.camera.character_factor)
        self.camera.set_projectioninfo(
            fov_radians=FOV * aspect, dist_min=0.2, dist_max=100
        )
        # Far enough for the width of the rings and the height of the cylinder.
        half = tan(FOV / 2)
        across = RADIUS + (RINGS * PITCH / 2 + CAP + 0.1) / (half * aspect)
        along = RADIUS * 1.06 / sin(atan(half * max(0.4, 1 - 5 / h)))
        distance = max(across, along)
        # A slow sway: the rings are a solid object.
        t, sway = self.time_since_start(), 1 - self.open
        self.eye = glm.vec3(0.35 * sin(t * 0.5) * sway, 0.12 * sin(t * 0.37), -distance)
        self.camera.move_at(self.eye)
        self.camera.point_at(glm.vec3(0, 0, 0))
        self.clip = self.camera.perspective_matrix * self.camera.view_matrix_3D()
        self.unclip = glm.inverse(self.clip)
        # Sizes in cells, on the front of the rings.
        front = distance - RADIUS
        self.pitch_columns = PITCH / (front * half * aspect) * w / 2
        self.rows_per_letter = 2 * pi * RADIUS / N / (front * half) * h / 2
        # Lines of the terminal for one point of a large letter.
        by_width = floor((self.pitch_columns - 0.5) / 10)
        self.zoom = max(1, min(by_width, floor((h * 0.42 - 3) / 5)))
        self.camera_depth = distance

    def paint_known(self, dt: float) -> None:
        """Write the color of every letter on every ring, when one changes."""
        k = min(1.0, dt * 9)
        colors = []
        for letter in ALPHABET:
            for ring in range(RINGS):
                metal, light = METALS[self.puzzle.state(ring, letter)]
                colors.append((*metal, light))
        if colors == self.tints:
            return
        self.tints = [
            goal
            if max(abs(a - b) for a, b in zip(now, goal)) < 3
            else tuple(a + (b - a) * k for a, b in zip(now, goal))
            for now, goal in zip(self.tints, colors)
        ]
        data = bytes(int(value) for color in self.tints for value in color)
        self.rc.texture_buffer.update_texture(self.known, data)

    def place_rings(self) -> None:
        uniform = self.rc.material_buffer.set_shader_uniform
        light = self.open
        for material in (self.metal, self.dust, self.core):
            uniform(material, "u_light", light)
        uniform(self.metal, "u_picked", float(self.picked))
        w, h = self.view_size
        rows = 5 * self.zoom + 3
        columns = round(self.pitch_columns)
        spread = PITCH + GAP * light
        for i, ring in enumerate(self.rings):
            x = (i - (RINGS - 1) / 2) * spread
            swell = 1.03 if i == self.picked and self.phase == "play" else 1.0
            turn = glm.rotate(
                (ring.position + 0.5) / N * 2 * pi, glm.vec3(1, 0, 0)
            ) * glm.scale(glm.vec3(1, swell, swell))
            self.ring_shapes[i].set_local_transform(
                glm.translate(glm.vec3(x, 0, 0)) * turn
            )
            # The lens is on whole cells of the terminal.
            shape, material = self.lenses[i]
            center = self.clip * glm.vec4(x, 0, -RADIUS * 1.03 - 0.12, 1)
            column = round((center.x / center.w + 1) * w / 2 - columns / 2)
            row = round((1 - center.y / center.w) * h / 2 - rows / 2)
            depth = center.z / center.w
            shape.set_local_transform(self.on_cells(column, row, columns, rows, depth))
            letter = round(ring.position) % N
            r, g, b, _ = self.tints[letter * RINGS + i]
            uniform(material, "u_cells", glm.vec2(columns, rows))
            uniform(material, "u_zoom", float(self.zoom))
            uniform(material, "u_turn", ring.position % N)
            uniform(material, "u_tint", glm.vec3(r, g, b) / 255)
            on = i == self.picked and self.phase == "play"
            uniform(material, "u_on", 1.0 if on else 0.0)
            uniform(material, "u_flash", max(self.flash[i], light))
            if i in (0, RINGS - 1):
                side = -1 if i == 0 else 1
                edge = x + side * (WIDTH / 2 + CAP / 2 + 0.05 + 0.3 * light)
                self.caps[i > 0].set_local_transform(
                    glm.translate(glm.vec3(edge, 0, 0))
                )
                self.arrow_row = row + rows // 2
        self.backdrop.set_local_transform(self.on_cells(0, 0, w, h, 0.9985))

    def on_cells(self, column, row, columns, rows, depth) -> glm.mat4:
        """Place a unit quad on a rectangle of the terminal."""
        w, h = self.view_size

        def corner(c, r):
            at = self.unclip * glm.vec4(2 * c / w - 1, 1 - 2 * r / h, depth, 1)
            return glm.vec3(at.xyz) / at.w

        origin = corner(column, row + rows)
        right = corner(column + columns, row + rows) - origin
        up = corner(column, row) - origin
        return glm.mat4(
            glm.vec4(right, 0),
            glm.vec4(up, 0),
            glm.vec4(0, 0, 1, 0),
            glm.vec4(origin, 1),
        )

    def place_sparks(self) -> None:
        """Letters that fly out of the open cylinder, towards the eye."""
        if self.phase != "won" and self.open < 0.02:
            if self.flying:
                for shape in self.spark_shapes:
                    shape.set_local_transform(AWAY)
                self.flying = False
            return
        self.flying = True
        for k, shape in enumerate(self.spark_shapes):
            age = self.phase_time - 0.35 - k * 0.09
            if age < 0 or self.phase != "won":
                shape.set_local_transform(AWAY)
                continue
            age = age % (SPARKS * 0.09)
            angle = k * 2.4
            way = glm.vec3(cos(angle) * 2.6, sin(angle) * 1.5, -self.camera_depth * 0.9)
            start = glm.vec3((k % 4 - 1.5) * (PITCH + GAP), 0, 0)
            at = start + glm.vec3(way.x, way.y, 0) * age * 1.1
            at.z = -RADIUS * 0.7 + way.z * age * age * 0.8
            size = 0.42
            pose = glm.translate(at) * glm.rotate(
                0.5 * sin(age * 4 + k), glm.vec3(0, 0, 1)
            )
            shape.set_local_transform(pose * glm.scale(glm.vec3(size)))

    flying = True

    def before_render_step(self) -> None:
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(6, 6, 6)
        self.rc.drawing_buffer.set_bit_size_back(6, 6, 6)
        for material in (self.dust, self.core):
            self.rc.material_buffer.set_shader_time(material, self.time_since_start())

    # --- Texts ------------------------------------------------------------------------

    def post_render_step(self) -> None:
        # From row 1: the frame rate bar of the launcher covers row 0.
        w, h = self.view_size
        puzzle = self.puzzle
        parts = [("CRYPTEX  ", GOLD)]
        if self.auto:
            parts.append(("type a word of 5 letters", WHITE))
        else:
            count = min(TRIES, len(puzzle.tries) + (self.phase == "play"))
            parts.append((f"TRY {count}/{TRIES}  ", WHITE))
            if self.streak:
                parts.append((f"STREAK {self.streak}", GOLD))
        self.write(1, 1, parts)
        if w >= 90:
            legend = [
                ("right place  ", METALS[RIGHT][0]),
                ("elsewhere  ", METALS[ELSEWHERE][0]),
                ("not in the word", GREY),
            ]
            self.write(1, w - 1 - sum(len(text) for text, _ in legend), legend)
        # The arrows show the line that counts.
        self.rc.draw_text(self.arrow_row, 0, "►", GOLD, BACK)
        self.rc.draw_text(self.arrow_row, w - 1, "◄", GOLD, BACK)
        self.write_tries(h - 2)
        if self.phase == "won":
            self.center(h - 3, f"open! in {len(puzzle.tries)}   enter: next word", GOLD)
        elif self.phase == "lost" and self.phase_time > 2.2:
            text = f"it was {puzzle.answer}   enter: next word"
            self.center(h - 3, text, METALS[LOST][0])

    def write_tries(self, row: int) -> None:
        """The words that were tried, each letter on its color."""
        width = TRIES * (RINGS + 1) - 1
        column = (self.view_size[0] - width) // 2
        for k in range(TRIES):
            if k >= len(self.puzzle.tries):
                self.rc.draw_text(row, column, ".....", (90, 80, 75), BACK)
            else:
                word, found = self.puzzle.tries[k]
                hidden = self.phase == "reveal" and k == len(self.puzzle.tries) - 1
                for i, (letter, mark) in enumerate(zip(word, found)):
                    known = not hidden or i < self.shown
                    back = METALS[mark][0] if known else BACK
                    front = (15, 15, 20) if known and mark != ABSENT else WHITE
                    self.rc.draw_text(row, column + i, letter, front, back)
            column += RINGS + 1

    def center(self, row: int, text: str, color: Color) -> None:
        column = (self.view_size[0] - len(text)) // 2 - 1
        self.rc.draw_text(row, max(0, column), f" {text} ", color, BACK)

    def write(self, row: int, column: int, parts: Iterable[tuple[str, Color]]) -> None:
        """Write ``(text, color)`` parts one after the other."""
        for text, color in parts:
            self.rc.draw_text(row, column, text, color, BACK)
            column += len(text)


# --- Meshes and textures -------------------------------------------------------------


def font_texture() -> tuple[int, int, list[tuple[int, int, int, int]]]:
    """All the letters, one above the other: 9 x 7 texels each, margins included.

    Red says "part of a letter", and alpha holds the character of the letter.
    """
    pixels = []
    for char in ALPHABET:
        lines = [0, *FONT[char], 0]
        glyph = find_glyph_indices_py(char)
        for line in lines:
            for c in range(9):
                on = 2 <= c <= 6 and line >> (6 - c) & 1
                pixels.append((255 if on else 0, 0, 0, glyph))
    return 9, 7 * N, pixels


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


def tube_quads(width: float, radius: float, parts: int, u0=0.0, u1=1.0) -> list:
    """The outside of a tube along x. V goes down the front, all around."""

    def at(x, v):
        return (x, -radius * sin(2 * pi * v), -radius * cos(2 * pi * v))

    quads = []
    for k in range(parts):
        v0, v1 = k / parts, (k + 1) / parts
        x = width / 2
        quads.append(
            (
                (at(-x, v1), at(x, v1), at(x, v0), at(-x, v0)),
                ((u0, v1), (u1, v1), (u1, v0), (u0, v0)),
            )
        )
    return quads


def tube(width: float, radius: float, parts: int) -> TT3DPolygon:
    return mesh_of(tube_quads(width, radius, parts))


def ring_mesh(i: int) -> TT3DPolygon:
    """A ring: two faces for each letter, and the sides."""
    quads = tube_quads(WIDTH, RADIUS, 2 * N, i / RINGS, (i + 1) / RINGS)
    parts, inner = 26, RADIUS * 0.7
    for side in (-1, 1):
        x = side * WIDTH / 2
        for k in range(parts):
            a, b = 2 * pi * k / parts, 2 * pi * (k + side) / parts
            corners = [
                (x, -r * sin(angle), -r * cos(angle))
                for r, angle in ((inner, a), (inner, b), (RADIUS, b), (RADIUS, a))
            ]
            quads.append((corners, ((2, 0), (3, 0), (3, 1), (2, 1))))
    return mesh_of(quads)


def unit_quad() -> TT3DPolygon:
    corners = ((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0))
    return mesh_of([(corners, ((0, 1), (1, 1), (1, 0), (0, 0)))])


def spark_mesh(k: int) -> TT3DPolygon:
    """One letter that flies."""
    letter = k * 7 % N
    v0, v1 = letter / N, (letter + 1) / N
    corners = ((-0.6, -0.5, 0), (0.6, -0.5, 0), (0.6, 0.5, 0), (-0.6, 0.5, 0))
    return mesh_of([(corners, ((0, v1), (1, v1), (1, v0), (0, v0)))])


class CryptexApp(App):
    TITLE = "tt3de cryptex"
    SUB_TITLE = "type a word of 5 letters · enter: try it"

    def compose(self) -> ComposeResult:
        yield Header()
        yield Cryptex()


if __name__ == "__main__":
    app = CryptexApp()
    app._disable_tooltips = True
    app.run()
