# -*- coding: utf-8 -*-
"""Glyph rain: falling characters that develop a picture or decode a text.

- **move the mouse**: a lens that shows the page through the rain;
- **scroll**: size of the lens;
- **space**: next page now;
- **c**: next set of characters (all, letters and digits, blocks);
- **m**: next tone ramp for the pictures.

The glyph is a number, and one TTSL shader works it out for each cell in three ways:

- the **rain** adds a random number to the first glyph of a family: digits, box drawing,
  chess pieces... sit side by side in the glyph table. Each column has its family;
- a **picture** is a texture of tones, and a ramp of glyphs turns a tone into a glyph;
- a **text** is a texture that holds the glyphs themselves, read cell by cell.

Python only says how far the page is developed, or washed away. No asset.

Run:
    uv run python demos/2d/glyph_rain.py
"""

from math import hypot, sin, sqrt
from random import Random

from pyglm import glm
from textual import events
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.glm_camera import ViewportScaleMode
from tt3de.textual_standalone import TT3DViewStandAlone
from tt3de.tt3de import (  # type: ignore[reportMissingImports]
    glyph_indices,
    materials,
)
from tt3de.tt_2dnodes import TT2DUnitSquare
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

DEMO_TAGS = ("scene", "interactive", "ttsl", "glyphs", "textures")

# Characters that follow each other in the glyph table.
DIGITS, LOWER, UPPER = (
    "0123456789",
    "abcdefghijklmnopqrstuvwxyz",
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
)
BARS, SHADES, QUADRANTS = "▁▂▃▄▅▆▇█", "░▒▓", "▖▗▘▙▚▛▜▝▞▟"
LINES, DOUBLE_LINES, CORNERS = "├┝┞┟┠┡┢┣┤┥┦┧┨┩┪┫┬┭┮┯┰┳┴┶", "═║╒╓╔╕╖", "╭╮╯╰╱╲╳"
CHESS, SUITS, ARROWS = "♚♛♜♝♞♟", "♠♣♥♦", "▲▼↑↓→←►◄"
FAMILY_SETS = [
    [DIGITS, LOWER, LINES, QUADRANTS, CHESS, UPPER, SUITS, BARS, ARROWS, CORNERS],
    [DIGITS, LOWER, UPPER, DIGITS],
    [QUADRANTS, BARS, SHADES, QUADRANTS],
]
FAMILIES = 16  # texels of a family texture; sets are repeated to fill it

RAMPS = [" .:-=+*#%@", " ░▒▓█", " ▁▂▃▄▅▆▇█"]
TONES = 40  # texels of a ramp texture, a multiple of the length of most ramps

# The life of a page, in seconds: only rain, developing, readable, washed away.
RAIN, DEVELOP, HOLD, WASH = 1.5, 4.0, 6.0, 4.0
CYCLE = RAIN + DEVELOP + HOLD + WASH
LENS_MIN, LENS_START, LENS_MAX = 0, 9, 30  # in rows

TEXT = [
    "╭────────────────────────────────────────────────────────╮",
    "│                                                        │",
    "│   THE GLYPH IS THE PIXEL                               │",
    "│                                                        │",
    "│   A terminal has no pixels, it has characters.         │",
    "│   Each one carries something else than a letter:       │",
    "│                                                        │",
    "│     a tone          . : - = + * # % @     ░ ▒ ▓ █      │",
    "│     a height        ▁ ▂ ▃ ▄ ▅ ▆ ▇                      │",
    "│     a direction     ─ ╱ │ ╲     ← ↑ → ↓                │",
    "│     a corner        ▖ ▗ ▘ ▝     ╭ ╮ ╰ ╯                │",
    "│     a character     ♚ ♛ ♜ ♝ ♞ ♟     ☺ ♪ ★              │",
    "│                                                        │",
    "│   This rain knows 256 of them.                         │",
    "│   Yours to fall, and to land where they mean it.       │",
    "│                                                        │",
    "╰────────────────────────────────────────────────────────╯",
]
CAPTION = ["", "ALAS, POOR ASCII", "I KNEW HIM, 7 BITS OF INFINITE JEST"]
LETTERS = {
    "T": ["#####", "  #  ", "  #  ", "  #  ", "  #  ", "  #  ", "  #  "],
    "3": ["#### ", "    #", "    #", " ### ", "    #", "    #", "#### "],
    "D": ["#### ", "#   #", "#   #", "#   #", "#   #", "#   #", "#### "],
    "E": ["#####", "#    ", "#    ", "#### ", "#    ", "#    ", "#####"],
}

RAIN_SRC = f"""
def rain(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    c: vec2 = tt_FragCoord
    size: vec2 = tt_Resolution

    # Two random numbers for the column, and one for the cell.
    one: float = fract(sin(c.x * 12.9898 + 4.1) * 43758.547)
    two: float = fract(sin(c.x * 39.346 + 1.7) * 24634.635)
    own: float = fract(sin(c.x * 12.9898 + c.y * 78.233) * 43758.547)

    # The drop: brightest where it has just passed, then the tail fades.
    long: float = 18.0 + 26.0 * two
    past: float = fract((tt_Time * (6.0 + 15.0 * one) - c.y) / long + two)
    tail: float = (1.0 - past) * (1.0 - past) * (1.0 - past)
    head: float = clamp(1.6 - past * long, 0.0, 1.0)

    # A glyph of the family of the column, changed from time to time.
    tick: float = mod(floor(tt_Time * (0.6 + 7.0 * own * own) + own * 9.0), 61.0)
    luck: float = fract(sin(c.x * 12.9898 + c.y * 78.233 + tick * 3.717) * 43758.547)
    family: vec4 = tt_texel(u_family, int(fract(one * 57.3) * {FAMILIES}.0), 0)
    glyph: int = int(family.x * 255.0 + 0.5) + int(luck * family.y * 255.0)
    rgb: vec3 = mix(vec3(0.06, 0.85, 0.30) * tail, vec3(0.85, 1.0, 0.88), head)

    # What of the page is there: between the front that develops it and the one that
    # washes it away. Both go down, not at the same time in every column.
    front: float = (u_develop * 1.5 - 0.5 * two) * size.y
    wash: float = (u_wash * 1.5 - 0.5 * one) * size.y
    shown: int = 0
    if c.y < front and c.y >= wash:
        shown = 1
    edge: float = min(abs(c.y - front), abs(c.y - wash))
    if edge < 1.0 and u_develop > 0.0 and u_wash < 1.0:
        rgb = vec3(1.0, 1.0, 0.9)
    lens: float = length(vec2((c.x - u_lens.x) * 0.5, c.y - u_lens.y)) - u_lens.z
    glass: float = 0.0
    if lens < 0.0:
        shown = 1
        glass = 1.0

    if shown == 1:
        cell: vec2 = c - u_text_at
        if cell.x >= 0.0 and cell.x < u_text_size.x and cell.y >= 0.0 and cell.y < u_text_size.y:
            letter: vec4 = tt_texel(u_text, int(cell.x + 0.5), int(cell.y + 0.5))
            glyph = int(letter.w * 255.0 + 0.5)
            rgb = vec3(1.0, 0.86, 0.55) * (0.8 + 0.2 * tail)
            head = 0.0
            tail = 0.0
        else:
            uv: vec2 = vec2((c.x + 0.5 - u_tone_at.x) * u_tone_scale.x, (c.y + 0.5 - u_tone_at.y) * u_tone_scale.y)
            tone: float = 0.0
            if uv.x > 0.0 and uv.x < 1.0 and uv.y > 0.0 and uv.y < 1.0:
                tone = tt_texture(u_tone, uv).x
            if tone > 0.02:
                glyph = int(tt_texel(u_ramp, int(tone * {TONES - 0.01}), 0).w * 255.0 + 0.5)
                rgb = mix(vec3(0.75, 0.36, 0.12), vec3(1.0, 0.95, 0.78), tone) * (0.35 + 0.65 * tone + 0.25 * tail)
                tail = 0.0
            else:
                rgb = rgb * 0.28  # the rain goes on around the picture
                tail = tail * 0.3
    rim: float = clamp(1.0 - abs(lens) * 1.4, 0.0, 1.0) * clamp(u_lens.z, 0.0, 1.0)
    back: vec3 = vec3(0.0, 0.10, 0.04) * tail + vec3(0.05, 0.04, 0.02) * glass + vec3(0.16, 0.14, 0.07) * rim
    return (vec4(min(rgb.x, 1.0), min(rgb.y, 1.0), min(rgb.z, 1.0), 1.0), vec4(back.x, back.y, back.z, 1.0), glyph)
"""


def moon(side: int) -> list[list[float]]:
    """Tones, from 0 to 1, of a cratered ball lit from the left."""
    rng = Random(4)
    craters = []
    for _ in range(30):
        x, y, r = (
            rng.uniform(-0.9, 0.9),
            rng.uniform(-0.9, 0.9),
            rng.uniform(0.07, 0.27),
        )
        craters.append((x, y, r * (1.2 - hypot(x, y) * 0.6)))
    rows = []
    for j in range(side):
        row = []
        for i in range(side):
            x, y = (i + 0.5) / side * 2.0 - 1.0, (j + 0.5) / side * 2.0 - 1.0
            r2 = x * x + y * y
            if r2 >= 0.98:
                row.append(0.0)
                continue
            light = (-0.62 * x - 0.38 * y + 0.69 * sqrt(1.0 - r2)) * 0.74
            light -= 0.12 * (sin(x * 4.0 + 1.0) * sin(y * 3.0 + x * 2.0) > 0.35)  # seas
            for a, b, r in craters:
                d = hypot(x - a, y - b) / r
                slope = ((x - a) * 0.85 + (y - b) * 0.52) / r
                if d < 1.0:  # the far wall catches the light, the near one is dark
                    light += 0.55 * slope * d * d
                elif d < 1.35:  # and the other way round outside of the rim
                    light -= 0.45 * slope * (1.35 - d) / 0.35
            row.append(max(0.05, min(1.0, light)))
        rows.append(row)
    return rows


def title(word: str, size: int) -> list[list[float]]:
    """Tones of a word in large block letters, with a shadow."""
    ink = ["  ".join(LETTERS[c][row] for c in word) + " " for row in range(7)] + [""]
    w, h = len(ink[0]) * size, 8 * size

    def filled(x: float, y: float) -> bool:
        row = ink[int(y // size)] if 0 <= y < 8 * size else ""
        return 0 <= x < len(row) * size and row[int(x // size)] == "#"

    shift = size * 0.6
    return [
        [
            1.0 - 0.45 * y / h if filled(x, y) else 0.22 * filled(x - shift, y - shift)
            for x in range(w)
        ]
        for y in range(h)
    ]


def skull(side: int) -> list[list[float]]:
    rows = []
    for j in range(side):
        row = []
        for i in range(side):
            x, y = abs((i + 0.5) / side * 2.0 - 1.0), (j + 0.5) / side * 2.0 - 1.0
            left = (i + 0.5) / side * 2.0 - 1.0
            cranium = 1.0 - (x / 0.78) ** 2 - ((y + 0.22) / 0.74) ** 2
            jaw = min((0.46 - x) * 6.0, (0.96 - y) * 6.0, (y - 0.2) * 6.0)
            shape = max(cranium, min(jaw, 0.6))
            light = min(1.0, 0.45 + 0.6 * sqrt(max(shape, 0.0)) - 0.28 * left)
            eye = ((x - 0.34) / 0.23) ** 2 + ((y + 0.02) / 0.22) ** 2
            nose = 0.27 < y < 0.45 and x < (y - 0.27) * 1.1 and x > 0.025
            teeth = y > 0.62 and (x * 9.0 % 1.0 < 0.2 or abs(y - 0.78) < 0.025)
            if shape <= 0.0:
                light = 0.0
            elif eye < 1.0:
                light = 0.05 + 0.1 * eye
            elif nose or teeth:
                light = 0.1
            row.append(light)
        rows.append(row)
    return rows


class GlyphRain(TT3DViewStandAlone):
    def initialize(self) -> None:
        # One world unit is one cell; the square is larger than any terminal.
        self.camera.set_character_factor(1.0)
        self.camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
        self.camera.set_zoom_2D(2.0)

        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        textures = self.rc.texture_buffer
        self.families = [self.add_families(families) for families in FAMILY_SETS]
        self.ramps = [
            textures.add_text_texture(
                ["".join(ramp[i * len(ramp) // TONES] for i in range(TONES))]
            )
            for ramp in RAMPS
        ]
        # Pages: a picture, a text, or both.
        self.pages = [
            self.add_page(moon(100), []),
            self.add_page([], TEXT),
            self.add_page(title("TT3DE", 5), []),
            self.add_page(skull(100), CAPTION),
        ]
        self.family = self.ramp = 0
        self.rain_mat = self.add_rain_shader()
        self.rc.append_root(
            TT2DUnitSquare(
                transform=glm.scale(glm.vec3(4000.0, 4000.0, 1.0)),
                material_id=self.rain_mat,
                centered=True,
            )
        )
        self.skipped = 0.0  # seconds of the cycle that were skipped with a key
        self.cursor: tuple[float, float] | None = None
        self.lens = LENS_START

    def add_families(self, families: list[str]) -> int:
        """One texel per family: red = its first glyph, green = how many there are."""
        texels = []
        for i in range(FAMILIES):
            glyphs = glyph_indices(families[i % len(families)])
            if glyphs != list(range(glyphs[0], glyphs[0] + len(glyphs))):
                raise ValueError(f"not side by side: {families[i % len(families)]}")
            texels.append((glyphs[0], len(glyphs), 0, 255))
        return self.rc.texture_buffer.add_texture(
            FAMILIES, 1, texels, False, False, "nearest"
        )

    def add_page(self, tones: list[list[float]], text: list[str]) -> dict:
        textures = self.rc.texture_buffer
        width = max(map(len, text), default=0)
        tones = tones or [[0.0]]
        pixels = [(int(tone * 255), 0, 0, 255) for row in tones for tone in row]
        return {
            "tone": textures.add_texture(
                len(tones[0]), len(tones), pixels, False, False, "bilinear"
            ),
            "tone_size": (len(tones[0]), len(tones)),
            "text": textures.add_text_texture(
                [line.center(width) for line in text] or [" "]
            ),
            "text_size": (width, len(text)),
        }

    def add_rain_shader(self) -> int:
        types = {GLOBAL_VAR_TT_TIME: float, "tt_Resolution": glm.vec2}
        types |= {"u_develop": float, "u_wash": float, "u_lens": glm.vec3}
        types |= {"u_family": int, "u_ramp": int, "u_tone": int, "u_text": int}
        types |= {"u_text_at": glm.vec2, "u_text_size": glm.vec2}
        types |= {"u_tone_at": glm.vec2, "u_tone_scale": glm.vec2}
        bytecode, regs = all_passes_compilation(RAIN_SRC, "rain", types)
        return self.rc.material_buffer.add_shader(
            materials.ShaderPy(
                bytecode,
                register_seed=regs.get_register_list(),
                ssa_json=regs.ssa_json(),
            )
        )

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseMove):
            self.cursor = (event.x, event.y)
        elif isinstance(event, events.Leave):
            self.cursor = None
        elif isinstance(event, events.MouseScrollUp):
            self.lens = min(LENS_MAX, self.lens + 1)
        elif isinstance(event, events.MouseScrollDown):
            self.lens = max(LENS_MIN, self.lens - 1)
        elif isinstance(event, events.Key):
            if event.key == "space":  # to where the next page starts to develop
                self.skipped += CYCLE - (self.page_clock() - RAIN) % CYCLE
            elif event.key == "c":
                self.family = (self.family + 1) % len(self.families)
            elif event.key == "m":
                self.ramp = (self.ramp + 1) % len(self.ramps)

    def page_clock(self) -> float:
        return self.time_since_start() + self.skipped

    def update_step(self, delta_time: float) -> None:
        pass

    def before_render_step(self) -> None:
        # 7 bits per channel, for smooth tails.
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(7, 7, 7)
        self.rc.drawing_buffer.set_bit_size_back(7, 7, 7)

        w, h = self.rc.width, self.rc.height
        number, age = divmod(self.page_clock(), CYCLE)
        page = self.pages[int(number) % len(self.pages)]
        text_w, text_h = page["text_size"]
        tone_w, tone_h = page["tone_size"]
        # The picture fills the view, above the text if there is one. A row is as high
        # as two columns are wide.
        room = h - 2 - (text_h if tone_h > 1 else 0)
        rows = min(room, w * 0.94 / tone_w * tone_h / 2.0)
        cols = rows * 2.0 * tone_w / tone_h
        if tone_h > 1:
            text_row = 1 + round((room + rows) / 2)
        else:
            text_row = (h - text_h) // 2

        values = {
            GLOBAL_VAR_TT_TIME: self.time_since_start(),
            "u_develop": max(0.0, min(1.0, (age - RAIN) / DEVELOP)),
            "u_wash": max(0.0, min(1.0, (age - RAIN - DEVELOP - HOLD) / WASH)),
            "u_family": self.families[self.family],
            "u_ramp": self.ramps[self.ramp],
            "u_tone": page["tone"],
            "u_text": page["text"],
            "u_text_at": glm.vec2((w - text_w) // 2, text_row),
            "u_text_size": glm.vec2(text_w, text_h),
            "u_tone_at": glm.vec2((w - cols) / 2, 1 + (room - rows) / 2),
            "u_tone_scale": glm.vec2(1.0 / cols, 1.0 / rows),
            "u_lens": glm.vec3(0.0, 0.0, -1.0),
        }
        if self.cursor is not None and self.lens > 0:
            values["u_lens"] = glm.vec3(*self.cursor, self.lens)
        for name, value in values.items():
            self.rc.material_buffer.set_shader_uniform(self.rain_mat, name, value)

    def post_render_step(self) -> None:
        pass


class GlyphRainApp(App):
    TITLE = "tt3de glyph rain"
    SUB_TITLE = (
        "move: lens · scroll: its size · space: next page · c: characters · m: tones"
    )

    def compose(self) -> ComposeResult:
        yield Header()
        yield GlyphRain()


if __name__ == "__main__":
    app = GlyphRainApp()
    app._disable_tooltips = True
    app.run()
