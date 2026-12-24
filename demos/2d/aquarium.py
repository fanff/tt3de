# -*- coding: utf-8 -*-
r"""Aquarium: fish typed as text in this file, swimming in front of each other.

- **click**: drop food; the closest fish swim to it;
- **space**: lower or raise the hook; a fish that bites is pulled out;
- **s**: call the shark (it also comes on its own).

The glyph is the drawing: each character of a drawing is one texel, whose alpha is the
index of the glyph. Two ways to put drawings on the screen are used side by side:

- the **school** is composed in one TTSL shader. It knows where each fish is and looks,
  for each cell, for the nearest fish that has a character there. The water, the weeds
  and the sand are in the same shader, so fish swim behind them;
- the **shark** and the **hook** are quads in the scene, in the transparent pass.

Bubbles and food are one-point nodes, added and removed as the scene runs. No asset.

Run:
    uv run python demos/2d/aquarium.py
"""

from dataclasses import dataclass
from math import hypot, sin
from random import Random

from pyglm import glm
from textual import events
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.glm_camera import ViewportScaleMode
from tt3de.points import Point3D
from tt3de.textual_standalone import TT3DViewStandAlone
from tt3de.tt3de import (  # type: ignore[reportMissingImports]
    find_glyph_indices_py,
    materials,
)
from tt3de.tt_2dnodes import TT2DNode, TT2DPoints, TT2DUnitSquare
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

DEMO_TAGS = ("scene", "interactive", "ttsl", "glyphs", "textures", "transparency")

# Drawings look to the right; the other direction is made by code. Two frames each, for
# the tail. Spaces enclosed by the outline are the body, the others are water.
SPECIES = [
    ([r"><(o>"], [r"-<(o>"]),
    (
        [
            r"  .-.  ",
            r"\/  o\ ",
            r"/\__-/ ",
        ],
        [
            r"  .-.  ",
            r"|/  o\ ",
            r"|\__-/ ",
        ],
    ),
    (
        [
            r"    _/\_   ",
            r"\\ / || o\ ",
            r" ><  ||  _>",
            r"// \_||_/  ",
            r"     \/    ",
        ],
        [
            r"    _/\_   ",
            r"|\ / || o\ ",
            r" ><  ||  _>",
            r"|/ \_||_/  ",
            r"     \/    ",
        ],
    ),
    ([r"~~-~~-~~-o>"], [r"-~~-~~-~~o>"]),
    (
        [
            r"   .:'':. ",
            r">=:  .  o:",
            r">=: .  . >",
            r"   ':..:' ",
        ],
        [
            r"   .:'':. ",
            r"-=:  .  o:",
            r"-=: .  . >",
            r"   ':..:' ",
        ],
    ),
    (
        [
            r"      __/|__      ",
            r"\\__--      --.o\ ",
            r"/ __          __=>",
            r"//  --.____.--    ",
        ],
        [
            r"      __/|__      ",
            r"|\__--      --.o\ ",
            r"| __          __=>",
            r"|/  --.____.--    ",
        ],
    ),
]
SHARK = [
    r"                       ,|                     ",
    r"                     ,' |                     ",
    r" |\                ,'   |                     ",
    r" | \         __,--'     '--..__               ",
    r"  \ \__,---''        ))        '--..__        ",
    r"   >                 ))           o   ''--.   ",
    r"  / /''---..__       ))        ________,,,'>  ",
    r" | /          ''-.,_      __   VvVvVvVvVv'    ",
    r" |/                 \  \''  ''-.._______)     ",
    r"                     \  \                     ",
    r"                      '--'                    ",
]
CASTLE = [
    r"        |>       ",
    r"  _   _ | _   _  ",
    r" | |_| |_| |_| | ",
    r" |   _     _   | ",
    r" |  | |   | |  | ",
    r" |_ '-'_-_'-' _| ",
    r"  |   | | |   |  ",
    r"  |___|_|_|___|  ",
]
TURNED = str.maketrans("<>/\\()[]{}", "><\\/)(][}{")
COLORS = [
    (1.0, 0.62, 0.20),
    (1.0, 0.38, 0.36),
    (0.98, 0.86, 0.30),
    (0.50, 0.90, 0.55),
    (0.55, 0.80, 1.0),
    (0.88, 0.60, 1.0),
]
SLOT_W, SLOT_H = 18, 5  # room for a drawing in the atlas, in characters

FISH = 20  # in the shader, from the nearest to the farthest
FRONT = 9  # the first ones swim in front of the weeds, the others behind
CELLS_PER_FISH = 330  # a small view gets fewer fish
DECOR_W, DECOR_H = 256, 16  # weeds and sand, anchored to the bottom, repeated
SURFACE = 2  # rows above the water
HOOK_LINE = 80  # rows of the line of the hook, more than any view
MAX_BUBBLES, MAX_FOOD = 26, 12

STEP = 1.0 / 24.0  # the tank runs in fixed steps, so a given time is always the same
MAX_STEPS = 2000  # steps made up for after a jump of the clock
FIRST_SHARK, SHARK_EVERY = 6.0, 40.0  # seconds

# Texels of a drawing: red = how much of the color of the fish, green = how much white,
# blue = 1 inside of the body, alpha = the glyph, or 0 where there is no drawing.
TANK_SRC = f"""
def tank(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    c: vec2 = tt_FragCoord
    deep: float = c.y / tt_Resolution.y
    white: vec3 = vec3(1.0, 1.0, 1.0)

    # The surface, and the night above it.
    wave: float = {SURFACE}.0 + 0.9 * sin(c.x * 0.13 + tt_Time) * sin(c.x * 0.047 - tt_Time * 0.6)
    if c.y < wave - 0.5:
        return (vec4(0.0, 0.0, 0.0, 1.0), vec4(0.01, 0.01, 0.04, 1.0), u_space)

    # Water, with slanted rays of light that fade with the depth.
    slant: float = c.x + c.y * 0.9
    ray: float = max(sin(slant * 0.11 + tt_Time * 0.25) * sin(slant * 0.043 - tt_Time * 0.17), 0.0)
    ray = ray * (1.0 - deep) * (1.0 - deep)
    water: vec3 = mix(vec3(0.02, 0.22, 0.36), vec3(0.0, 0.035, 0.11), deep) + vec3(0.05, 0.16, 0.17) * ray
    back: vec4 = vec4(water.x, water.y, water.z, 1.0)
    if c.y < wave + 0.5:
        return (vec4(0.6, 0.9, 1.0, 1.0), back, u_wave)

    for i in range({FISH}):
        if i == {FRONT}:
            # What lies on the sand, then the weeds, which bend more towards their top.
            up: float = tt_Resolution.y - 1.0 - c.y
            if up < {DECOR_H}.0:
                row: int = int({DECOR_H - 1}.5 - up)
                sand: vec4 = tt_texel(u_sand, int(c.x + 0.5), row)
                if sand.w > 0.0:
                    s: vec3 = vec3(sand.x, sand.y, sand.z)
                    ground: vec3 = mix(water, vec3(0.75, 0.62, 0.42), 0.22)
                    return (vec4(s.x, s.y, s.z, 1.0), vec4(ground.x, ground.y, ground.z, 1.0), int(sand.w * 255.0 + 0.5))
                bend: float = sin(tt_Time * 0.9 + c.x * 0.07 + up * 0.35) * up * 0.16
                weed: vec4 = tt_texel(u_weeds, int(c.x + bend + {DECOR_W}.5), row)
                if weed.w > 0.0:
                    return (vec4(weed.x, weed.y, weed.z, 1.0), back, int(weed.w * 255.0 + 0.5))
        x: float = c.x - u_fish[i].x
        y: float = c.y - u_fish[i].y
        if x >= 0.0 and x < {SLOT_W}.0 and y >= 0.0 and y < {SLOT_H}.0:
            t: vec4 = tt_texel(u_atlas, int(u_fish[i].z + x + 0.5), int(u_fish[i].w + y + 0.5))
            if t.w > 0.0:
                # A far fish takes the color of the water.
                ink: vec3 = mix(u_tint[i] * t.x + white * t.y, water, u_far[i])
                body: vec3 = mix(water, mix(u_tint[i], water, u_far[i]), t.z * 0.2)
                return (vec4(ink.x, ink.y, ink.z, 1.0), vec4(body.x, body.y, body.z, 1.0), int(t.w * 255.0 + 0.5))
    return (back, back, u_space)
"""

SPRITE_SRC = """
def sprite(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    # v goes up on a quad, and down in a texture.
    t: vec4 = tt_texture(u_drawing, vec2(tt_TexCoord0.x, 1.0 - tt_TexCoord0.y))
    if t.w <= 0.0:
        none: vec4 = vec4(0.0, 0.0, 0.0, 0.0)
        return (none, none, 0)
    ink: vec3 = u_color * t.x + vec3(1.0, 1.0, 1.0) * t.y
    body: vec3 = u_color * 0.3
    return (vec4(ink.x, ink.y, ink.z, 1.0), vec4(body.x, body.y, body.z, t.z), int(t.w * 255.0 + 0.5))
"""


def turn(lines: list[str]) -> list[str]:
    """The same drawing, looking the other way."""
    return [line[::-1].translate(TURNED) for line in lines]


def water_around(lines: list[str]) -> set[tuple[int, int]]:
    """Spaces that can be reached from outside of a drawing, as (row, column)."""
    h, w = len(lines), max(map(len, lines))
    queue, found = [(-1, -1)], {(-1, -1)}
    while queue:
        row, col = queue.pop()
        for y, x in ((row + 1, col), (row - 1, col), (row, col + 1), (row, col - 1)):
            if not (-1 <= y <= h and -1 <= x <= w) or (y, x) in found:
                continue
            drawn = 0 <= y < h and 0 <= x < len(lines[y]) and lines[y][x] != " "
            if not drawn:
                found.add((y, x))
                queue.append((y, x))
    return found


def drawing_texels(lines: list[str], width: int, height: int) -> list[list[tuple]]:
    """Rows of texels for a drawing, padded with see-through ones."""
    water = water_around(lines)
    rows = [[(0, 0, 0, 0)] * width for _ in range(height)]
    for y, line in enumerate(lines):
        for x, glyph in enumerate(line):
            if (y, x) in water:
                continue
            index = find_glyph_indices_py(glyph)
            if index == 0:
                raise ValueError(f"{glyph!r} has glyph 0, which means see-through")
            light = glyph in "oVv"  # eyes and teeth
            around = ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1))
            inside = 0 if any(cell in water for cell in around) else 255
            rows[y][x] = (0 if light else 255, 255 if light else 0, inside, index)
    return rows


@dataclass
class Fish:
    species: int
    x: float  # left side of the drawing, in cells
    y: float
    way: int  # 1 to the right, -1 to the left
    pace: float  # cells per second
    level: float  # the row it goes back to
    phase: float
    rush: float = 0.0  # seconds of fast swimming left
    hooked: bool = False

    @property
    def width(self) -> int:
        return len(SPECIES[self.species][0][0])

    @property
    def mouth(self) -> tuple[float, float]:
        middle = len(SPECIES[self.species][0]) // 2
        return self.x + (self.width if self.way > 0 else 0), self.y + middle


class Aquarium(TT3DViewStandAlone):
    def initialize(self) -> None:
        # One world unit is one cell, with (0, 0) in the middle of the view.
        self.camera.set_character_factor(1.0)
        self.camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
        self.camera.set_zoom_2D(2.0)

        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        self.random = Random(11)
        self.tank_mat = self.add_tank_shader()
        self.shark_drawings = [
            self.add_drawing(drawing) for drawing in (SHARK, turn(SHARK))
        ]
        hook = ["  |"] * HOOK_LINE + [r"\_|"]
        self.shark_mat = self.add_sprite_shader(
            self.shark_drawings[0], (0.62, 0.72, 0.82)
        )
        self.hook_mat = self.add_sprite_shader(
            self.add_drawing(hook), (0.95, 0.95, 0.85)
        )
        self.bubble_mats = [
            self.glyph_material(glyph, (170, 225, 255)) for glyph in ".oO"
        ]
        self.food_mat = self.glyph_material("•", (255, 190, 90))

        self.scene = TT2DNode()
        self.scene.add_child(self.quad(self.tank_mat, 4000, 4000, 0.9))
        self.shark_node = self.quad(self.shark_mat, len(SHARK[0]), len(SHARK), 0.3)
        self.hook_node = self.quad(self.hook_mat, 3, HOOK_LINE + 1, 0.2)
        for node in (self.shark_node, self.hook_node):
            node.transparent = True
            self.scene.add_child(node)
        self.rc.append_root(self.scene)

        self.fish: list[Fish] = []
        self.bubbles: list[list] = []  # [x, y, node]
        self.food: list[list] = []  # [x, y, node]
        self.shark: list[float] | None = None  # x, y, way
        self.next_shark = FIRST_SHARK
        self.hook_x = 0.0
        self.hook_tip = -4.0  # row of the end of the line
        self.hook_goal = -4.0
        self.steps = 0  # steps done since the start
        self.w = self.h = 0  # known at the first frame

    # ---------------------------------------------------------------- materials

    def quad(self, material_id: int, w: int, h: int, depth: float) -> TT2DUnitSquare:
        node = TT2DUnitSquare(material_id=material_id, centered=True)
        node.box = (w, h, depth)
        self.place_quad(node, -2000.0, -2000.0)
        return node

    def place_quad(self, node: TT2DUnitSquare, col: float, row: float) -> None:
        """Put the top left character of a drawing in a cell."""
        w, h, depth = node.box
        x = round(col) + w / 2 - self.rc.width / 2
        y = self.rc.height / 2 - round(row) - h / 2
        node.set_local_transform(
            glm.translate(glm.vec3(x, y, depth)) * glm.scale(glm.vec3(w, h, 1.0))
        )

    def add_drawing(self, lines: list[str]) -> int:
        rows = drawing_texels(lines, len(lines[0]), len(lines))
        return self.add_texels(rows)

    def add_texels(self, rows: list[list[tuple]], repeat: bool = False) -> int:
        texels = [texel for row in rows for texel in row]
        return self.rc.texture_buffer.add_texture(
            len(rows[0]), len(rows), texels, repeat, False, "nearest"
        )

    def add_shader(self, src: str, entry: str, blend_mode=None, **uniforms) -> int:
        types = {name: type(value) for name, value in uniforms.items()}
        if entry == "tank":
            types |= {GLOBAL_VAR_TT_TIME: float, "tt_Resolution": glm.vec2}
            types |= {"u_fish": (glm.vec4, FISH), "u_tint": (glm.vec3, FISH)}
            types |= {"u_far": (float, FISH)}
        bytecode, regs = all_passes_compilation(src, entry, types)
        for name, value in uniforms.items():
            regs.set_variable(name, value)
        settings = {"register_seed": regs.get_register_list()}
        if blend_mode:
            settings |= {"blend_mode": blend_mode}
            settings |= {"glyph_policy": "replace_from_shader"}
        return self.rc.material_buffer.add_shader(
            materials.ShaderPy(bytecode, ssa_json=regs.ssa_json(), **settings)
        )

    def add_sprite_shader(self, drawing: int, rgb) -> int:
        return self.add_shader(
            SPRITE_SRC,
            "sprite",
            blend_mode="alpha_blend",
            u_drawing=drawing,
            u_color=glm.vec3(*rgb),
        )

    def add_tank_shader(self) -> int:
        atlas = []  # one row of drawings per species: two frames, then turned
        for frames in SPECIES:
            drawings = [*frames, *(turn(frame) for frame in frames)]
            slots = [drawing_texels(d, SLOT_W, SLOT_H) for d in drawings]
            atlas += [[t for row in rows for t in row] for rows in zip(*slots)]
        mat = self.add_shader(
            TANK_SRC,
            "tank",
            u_atlas=self.add_texels(atlas),
            u_weeds=self.add_texels(self.weeds(), repeat=True),
            u_sand=self.add_texels(self.sand(), repeat=True),
            u_space=find_glyph_indices_py(" "),
            u_wave=find_glyph_indices_py("~"),
        )
        tints = [glm.vec3(*COLORS[i % len(COLORS)]) for i in range(FISH)]
        far = [0.0 if i < FRONT else 0.3 + 0.03 * (i - FRONT) for i in range(FISH)]
        self.rc.material_buffer.set_shader_uniform(mat, "u_tint", tints)
        self.rc.material_buffer.set_shader_uniform(mat, "u_far", far)
        return mat

    def weeds(self) -> list[list[tuple]]:
        rows = [[(0, 0, 0, 0)] * DECOR_W for _ in range(DECOR_H)]
        x = 3
        while x < DECOR_W - 4:
            for stem in range(self.random.randint(1, 4)):
                height = self.random.randint(4, DECOR_H - 1)
                green = self.random.randint(110, 210)
                for up in range(1, height):
                    glyph = find_glyph_indices_py("()"[(up + stem) % 2])
                    rgb = (30, green * (up + 8) // (height + 8), 70)
                    rows[DECOR_H - 1 - up][x + stem * 2] = (*rgb, glyph)
            x += self.random.randint(9, 26)
        return rows

    def sand(self) -> list[list[tuple]]:
        rows = [[(0, 0, 0, 0)] * DECOR_W for _ in range(DECOR_H)]
        for x in range(DECOR_W):
            top = 2 if sin(x * 0.0736) + sin(x * 0.1963) > 0.3 else 1
            for up in range(top + 1):
                glyph = self.random.choice(" .,:. '.")
                shade = self.random.randint(150, 215)
                rgb = (shade, shade * 4 // 5, shade // 2)
                rows[DECOR_H - 1 - up][x] = (*rgb, find_glyph_indices_py(glyph))
        castle = drawing_texels(CASTLE, len(CASTLE[0]), len(CASTLE))
        for left, rgb in ((38, (190, 170, 205)), (172, (170, 180, 200))):
            for y, line in enumerate(castle):
                at = DECOR_H - 1 - len(CASTLE) + y
                for x, (*_, glyph) in enumerate(line):
                    if glyph:
                        rows[at][left + x] = (*rgb, glyph)
        for _ in range(9):
            x = self.random.randrange(DECOR_W)
            rows[DECOR_H - 1][x] = (255, 130, 110, find_glyph_indices_py("★"))
        return rows

    def glyph_material(self, glyph: str, rgb) -> int:
        """Colored glyph that keeps the background of the cell."""
        cell = materials.StaticColorPy(
            True,
            False,
            True,
            (*rgb, 255),
            (0, 0, 0, 0),
            find_glyph_indices_py(glyph),
            blend_mode="alpha_blend",
            glyph_policy="replace_from_shader",
        )
        return self.rc.material_buffer.add_static_color(cell)

    # --------------------------------------------------------------- the tank

    def add_point(self, x: float, y: float, material_id: int) -> list:
        node = TT2DPoints(point_list=[Point3D(0.0, 0.0, 0.1)], material_id=material_id)
        node.transparent = True  # drawn over the tank
        self.scene.add_child(node)
        return [x, y, node]

    def new_fish(self, i: int, inside: bool) -> Fish:
        rng = self.random
        # Small ones are more common, and the far ones are small.
        species = rng.choice([0, 0, 1, 1, 3] if i >= FRONT else [0, 1, 2, 3, 4, 5])
        way = rng.choice((-1, 1))
        level = rng.uniform(SURFACE + 2, max(SURFACE + 3, self.h - SLOT_H - 3))
        fish = Fish(species, 0.0, level, way, rng.uniform(4, 11), level, rng.random())
        if inside:
            fish.x = rng.uniform(0, self.w - fish.width)
        else:  # it comes in from the side
            fish.x = float(-fish.width if way > 0 else self.w)
        return fish

    def measure(self) -> None:
        if (self.w, self.h) == (self.rc.width, self.rc.height):
            return
        old_w, old_h = self.w, self.h
        self.w, self.h = self.rc.width, self.rc.height
        if old_w:
            for fish in self.fish:
                fish.x *= self.w / old_w
                fish.y *= self.h / old_h
                fish.level *= self.h / old_h
        count = max(5, min(FISH, self.w * self.h // CELLS_PER_FISH))
        del self.fish[count:]
        while len(self.fish) < count:
            self.fish.append(self.new_fish(len(self.fish), inside=True))
        # Front and back fish alternate, or a small view would only have near ones.
        near = [k for k in range(FISH) if k < FRONT]
        behind = [k for k in range(FISH) if k >= FRONT]
        order = [k for pair in zip(near, behind) for k in pair] + behind[len(near) :]
        self.slots = order[:count]

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseMove):
            if self.hook_goal < 0:
                self.hook_x = event.x
        elif isinstance(event, events.MouseDown):
            for dx in (-2, 0, 2):
                if len(self.food) < MAX_FOOD:
                    y = max(SURFACE + 1.0, event.y + abs(dx) * 0.4)
                    self.food.append(self.add_point(event.x + dx, y, self.food_mat))
        elif isinstance(event, events.Key):
            if event.key == "space":
                self.cast()
            elif event.key == "s":
                self.call_shark()

    def cast(self) -> None:
        if self.hook_goal > 0:
            self.hook_goal = -4.0
        else:
            self.hook_x = self.hook_x or self.w * 0.5
            self.hook_goal = self.h * 0.6

    def call_shark(self) -> None:
        if self.shark is not None:
            return
        way = self.random.choice((-1, 1))
        x = -len(SHARK[0]) if way > 0 else self.w
        self.shark = [x, self.random.uniform(0.2, 0.45) * self.h, way]
        self.rc.material_buffer.set_shader_uniform(
            self.shark_mat, "u_drawing", self.shark_drawings[way < 0]
        )

    def swim(self, fish: Fish, t: float) -> None:
        rng = self.random
        mouth_x, mouth_y = fish.mouth
        if fish.hooked:  # pulled up with the line
            fish.y = self.hook_tip - (mouth_y - fish.y)
            fish.x += self.hook_x - mouth_x
            return
        level, pace = fish.level + 1.3 * sin(t * 0.6 + fish.phase * 6.28), fish.pace
        if self.shark is not None:  # away from it
            dx = mouth_x - self.shark[0] - len(SHARK[0]) / 2
            dy = mouth_y - self.shark[1] - len(SHARK) / 2
            if abs(dx) < 38 and abs(dy) < 11:
                fish.way = 1 if dx > 0 else -1
                level += 8.0 if dy > 0 else -8.0
                fish.rush = 1.0
        elif self.food:
            meal = min(
                self.food, key=lambda f: hypot(f[0] - mouth_x, 2 * (f[1] - mouth_y))
            )
            dx, dy = meal[0] - mouth_x, meal[1] - mouth_y
            if hypot(dx, 2 * dy) < 45:
                level = meal[1] - (mouth_y - fish.y)
                if abs(dx) > fish.width + 2:
                    fish.way = 1 if dx > 0 else -1
                    fish.rush = 0.3
                if abs(dx) < 1.6 and abs(dy) < 1.1:
                    meal[2].remove()
                    self.food.remove(meal)
        if fish.rush > 0:
            fish.rush -= STEP
            pace *= 2.4
        fish.x += fish.way * pace * STEP
        fish.y += max(-6.0, min(6.0, (level - fish.y) * 1.5)) * STEP
        fish.y = max(SURFACE + 1.0, min(self.h - 4.0, fish.y))
        if rng.random() < 0.0016:
            fish.way = -fish.way
        if len(self.bubbles) < MAX_BUBBLES and rng.random() < 0.006:
            self.bubbles.append(
                self.add_point(mouth_x, mouth_y - 1, self.bubble_mats[0])
            )
        tip = self.hook_tip
        if (
            self.hook_goal > 0
            and abs(mouth_x - self.hook_x) < 1.5
            and abs(mouth_y - tip) < 1.5
        ):
            fish.hooked = True
            self.hook_goal = -8.0

    def advance(self) -> None:
        """One step of the tank."""
        self.steps += 1
        t = self.steps * STEP
        if t > self.next_shark:
            self.next_shark = t + SHARK_EVERY
            self.call_shark()
        if self.shark is not None:
            self.shark[0] += self.shark[2] * 15.0 * STEP
            if not -len(SHARK[0]) - 1 < self.shark[0] < self.w + 1:
                self.shark = None
        self.hook_tip += (
            max(-14.0, min(14.0, self.hook_goal - self.hook_tip)) * STEP * 1.2
        )

        for i, fish in enumerate(self.fish):
            self.swim(fish, t)
            gone = not -fish.width - 1 < fish.x < self.w + 1
            if gone or (fish.hooked and fish.y < -SLOT_H):
                self.fish[i] = self.new_fish(self.slots[i], inside=False)
        for bubble in self.bubbles[:]:
            bubble[1] -= 5.0 * STEP
            bubble[0] += sin(t * 3.0 + bubble[1]) * 2.0 * STEP
            if bubble[1] < SURFACE + 1:
                bubble[2].remove()
                self.bubbles.remove(bubble)
        for pellet in self.food[:]:
            pellet[1] += 1.6 * STEP
            if pellet[1] > self.h - 2:  # lost in the sand
                pellet[2].remove()
                self.food.remove(pellet)

    # ------------------------------------------------------------------- frame

    def update_step(self, delta_time: float) -> None:
        self.measure()
        wanted = int(self.time_since_start() / STEP)
        self.steps = max(self.steps, wanted - MAX_STEPS)
        while self.steps < wanted:
            self.advance()

        for x, y, node in self.bubbles:
            size = 2 - min(2, int(3.0 * y / self.h))  # they grow on the way up
            node.set_material_id(self.bubble_mats[size])
            self.place_point(node, x, y)
        for x, y, node in self.food:
            self.place_point(node, x, y)
        if self.shark is not None:
            y = self.shark[1] + 1.5 * sin(self.steps * STEP * 0.8)
            self.place_quad(self.shark_node, self.shark[0], y)
        else:
            self.place_quad(self.shark_node, -2000.0, 0.0)
        self.place_quad(
            self.hook_node, self.hook_x - 1, round(self.hook_tip) - HOOK_LINE
        )

    def place_point(self, node: TT2DPoints, x: float, y: float) -> None:
        # A point is drawn in the cell its position is rounded to: no half cell here.
        world = glm.vec3(round(x) - self.w / 2, self.h / 2 - round(y), 0.0)
        node.set_local_transform(glm.translate(world))

    def before_render_step(self) -> None:
        # Full color depth, for a smooth water.
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(8, 8, 8)
        self.rc.drawing_buffer.set_bit_size_back(8, 8, 8)
        t = self.time_since_start()
        slots = [glm.vec4(-1000.0, 0.0, 0.0, 0.0)] * FISH
        for slot, fish in zip(self.slots, self.fish):
            speed = fish.pace * (2.4 if fish.rush > 0 or fish.hooked else 1.0)
            frame = int(t * speed * 0.55 + fish.phase * 2) % 2 + 2 * (fish.way < 0)
            slots[slot] = glm.vec4(
                round(fish.x), round(fish.y), frame * SLOT_W, fish.species * SLOT_H
            )
        buffer = self.rc.material_buffer
        buffer.set_shader_uniform(self.tank_mat, "u_fish", slots)
        buffer.set_shader_uniform(self.tank_mat, GLOBAL_VAR_TT_TIME, t)

    def post_render_step(self) -> None:
        pass


class AquariumApp(App):
    TITLE = "tt3de aquarium"
    SUB_TITLE = "click: food · space: hook · s: shark"

    def compose(self) -> ComposeResult:
        yield Header()
        yield Aquarium()


if __name__ == "__main__":
    app = AquariumApp()
    app._disable_tooltips = True
    app.run()
