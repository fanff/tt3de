# -*- coding: utf-8 -*-
"""Deep tank: the classic ASCII aquarium with real depth, and you are the photographer.

- **move the mouse**: aim the viewfinder; the view pans a little;
- **click** or **space**: take a photo. A roll has 12. Rare species, near and in the
  center, are worth more, and two species together more again;
- **f**: drop food. Small fish come for it, and the shark comes for them;
- **l**: lamp, the colors come back to the deep fish, but the shy ones flee;
- **n**: night, the jellyfish glow; **a**: album of the best photos.

Left alone, it is an aquarium.

How it works: a character of a sprite covers exactly one cell at any depth. Each fish
is placed on whole cells from the camera matrix, so its art is never distorted, and the
depth shows by color, speed and parallax. A sprite is a mesh with one quad per run of
characters: what swims behind shows through the gaps. A mirrored mesh would not mirror
its characters, so each species has two drawings, one per direction.

Run:
    uv run python demos/3d/deep_tank.py

Expected performance (``scripts/dev_demo_bench.py``, release build, Apple silicon):
median 1.04 ms and p99 1.24 ms per frame at 120x40, 1.57 ms and 1.89 ms at 200x56.
The budget is a p99 of 2 ms at 120x40.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import sin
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

# --- Shaders -------------------------------------------------------------------------

WATER_SRC = """
def water(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    y: float = (tt_FragCoord.y + 0.5) / tt_Resolution.y
    x: float = tt_FragCoord.x / tt_Resolution.x - u_pan * 0.02
    # Two crossed sines make the rays; they fade with depth.
    ray: float = max(0.0, sin(x * 14.0 + y * 5.0 + tt_Time * 0.3) * sin(x * 31.0 + y * 9.0 - tt_Time * 0.5))
    ray = ray * (1.0 - y) * (1.0 - 0.8 * u_night)
    c: vec3 = vec3(0.02, 0.10, 0.22) * ((1.4 - y) * (1.0 - 0.7 * u_night)) + vec3(0.10, 0.35, 0.45) * ray
    # The lamp: a pool of light around the cursor.
    d: vec2 = vec2((tt_FragCoord.x - u_cursor.x) * 0.5, tt_FragCoord.y - u_cursor.y)
    c = c + vec3(0.16, 0.19, 0.14) * (u_lamp * clamp(1.0 - length(d) * 0.055, 0.0, 1.0))
    glyph: int = u_space
    front: vec3 = c * 1.7
    w: float = sin(tt_FragCoord.x * 0.35 + sin(tt_FragCoord.y * 0.9 + tt_Time) * 2.0)
    if y < 0.12 and w > 0.2:
        glyph = u_wave
        front = vec3(0.5, 0.9, 1.0) * (1.0 - 0.6 * u_night)
    # Sand, with dunes.
    bed: float = 0.93 + 0.02 * sin(x * 9.0) + 0.012 * sin(x * 23.0 + 1.0)
    if y > bed:
        h: float = fract(sin(dot(vec2(floor(tt_FragCoord.x - u_pan * 3.0), tt_FragCoord.y), vec2(12.9898, 78.233))) * 43758.547)
        c = vec3(0.16, 0.15, 0.12) * (1.0 - 0.6 * u_night) + c * 0.5
        front = c * 2.0
        if h > 0.6:
            glyph = u_dot
        if h > 0.92:
            glyph = u_shell
    return (vec4(front.x, front.y, front.z, 1.0), vec4(c.x, c.y, c.z, 1.0), glyph)
"""

SPRITE_SRC = """
def sprite(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    # u_frame moves to the next drawing of the animation.
    s: vec4 = tt_texture(u_atlas, vec2(tt_TexCoord0.x + u_frame, tt_TexCoord0.y))
    near: float = clamp(1.40 - tt_ViewPos.z * 0.044 + 0.55 * u_lamp, 0.12, 1.0)
    light: float = 1.0 - u_night * (0.62 - u_glow)
    c: vec3 = mix(vec3(0.05, 0.22, 0.35), vec3(s.x, s.y, s.z), near) * light
    # No background: the light rays pass behind.
    return (vec4(c.x, c.y, c.z, 1.0), vec4(0.0, 0.0, 0.0, 0.0), int(s.w * 255.0 + 0.5))
"""
OVERLAY = {"blend_mode": "alpha_blend", "glyph_policy": "replace_from_shader"}

# --- Species -------------------------------------------------------------------------


@dataclass
class Species:
    """Drawings face to the right. Frames have the same size."""

    name: str
    frames: list[str]
    color: tuple[int, int, int]
    points: int = 0
    shy: bool = False
    glow: float = 0.0  # kept at night
    turns: bool = True  # has a second drawing for the left
    seconds: float = 0.4  # per frame
    lines: list[list[str]] = field(default_factory=list)

    def __post_init__(self) -> None:
        frames = [f.strip("\n").split("\n") for f in self.frames]
        self.width = max(len(line) for f in frames for line in f)
        self.height = max(len(f) for f in frames)
        self.lines = [
            [line.ljust(self.width) for line in f + [""] * (self.height - len(f))]
            for f in frames
        ]


ANGEL = r"""
 |\  ,--._
 | \/  _  \
 | _   \ o >
 |/ \__/  /
     `--'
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
TURTLE = r"""
        ____
    ___/ ## \___   __
 .-' #  ##  #  `-.( o\
<________________ ___/
    /_/     /_/
"""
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
WEED = "\n".join([" (", ")"] * 4)
SMALL, TEAL, ANGELS, JELLIES, TURTLES, SHARKS, DRAGONS, WEEDS = range(8)
SPECIES = [
    Species("minnow", ["><(((o>", "-<(((o>"], (255, 190, 80), 20, seconds=0.2),
    Species("tetra", ["><>", "-<>"], (110, 235, 255), 15, seconds=0.2),
    Species(
        "angelfish",
        [ANGEL, ANGEL.replace(" |\\ ", " \\  ").replace(" |/ ", " /  ")],
        *((255, 150, 60), 60, True),
    ),
    Species(
        "jellyfish",
        [JELLY, JELLY[:41] + JELLY[41:].translate(str.maketrans("()", ")("))],
        *((245, 140, 235), 90),
        glow=0.75,
        turns=False,
        seconds=0.6,
    ),
    Species("turtle", [TURTLE, TURTLE.replace("/_/", "\\_\\")], (120, 220, 120), 200),
    Species("shark", [SHARK, SHARK.replace(" |  `", " <  `")], (190, 205, 225), 300),
    Species("sea dragon", DRAGON, (255, 215, 70), 500, glow=0.5, seconds=0.3),
    Species("", [WEED, WEED.translate(str.maketrans("()", ")("))], (70, 190, 90)),
]
COUNTS = {TEAL: 14, SMALL: 12, ANGELS: 6, JELLIES: 4, TURTLES: 1, SHARKS: 1, DRAGONS: 1}

MIRROR = str.maketrans("()<>/\\[]{}`'", ")(><\\/][}{'`")
ATLAS_W = 128


def mirrored(lines: list[str]) -> list[str]:
    """The same drawing, facing the other way: ``><(((o>`` gives ``<o)))><``."""
    return [line[::-1].translate(MIRROR) for line in lines]


def build_atlas() -> tuple[
    list[tuple[int, int, int, int]], dict[tuple[int, bool], int]
]:
    """Pixels of the atlas, and the first row of each ``(species, faces left)``.

    The frames of a species are side by side.
    """
    pixels, rows = [], {}
    for k, species in enumerate(SPECIES):
        for left in (False, True)[: 1 + species.turns]:
            rows[k, left] = len(pixels) // ATLAS_W
            frames = [mirrored(f) if left else f for f in species.lines]
            for parts in zip(*frames):
                for char in "".join(parts).ljust(ATLAS_W):
                    color = (255, 255, 255) if char == "o" else species.color
                    pixels.append((*color, find_glyph_indices_py(char)))
    return pixels, rows


def sprite_mesh(frames: list[list[str]], row: int, atlas_rows: int) -> TT3DPolygon:
    """One quad per run of characters, one unit per character, top left at the origin.

    A cell drawn in any of the frames belongs to the mesh.
    """
    mesh = TT3DPolygon()
    mesh.transparent = True
    for r, parts in enumerate(zip(*frames)):
        inked = [any(c != " " for c in column) for column in zip(*parts)] + [False]
        start = None
        for c, ink in enumerate(inked):
            if ink and start is None:
                start = c
            elif not ink and start is not None:
                first = len(mesh.vertex_list)
                corners = ((start, r + 1), (c, r + 1), (c, r), (start, r))
                mesh.vertex_list += [Point3D(x, -y, 0.0) for x, y in corners]
                uv = [Point2D(x / ATLAS_W, (row + y) / atlas_rows) for x, y in corners]
                for t in ((0, 1, 2), (0, 2, 3)):
                    mesh.triangles.append(tuple(first + i for i in t))
                    mesh.uvmap.append(tuple(uv[i] for i in t))
                start = None
    return mesh


# --- Life ----------------------------------------------------------------------------

EYE = 9.0  # distance from the camera to the first lane
LANES = (0.0, 5.0, 10.0, 16.0)
PAN = 2.2  # largest side move of the camera
FOOD_Z = 1.5
FULL = 4  # small fish around the food that wake the shark up
TURN_TIME = 0.15
DRAGON_EVERY, DRAGON_FOR = 60.0, 9.0


@dataclass
class Guide:
    """What a school follows. ``x`` in world units, ``y`` from 0, top, to 1, bottom."""

    x: float
    y: float
    z: float
    side: int  # direction: 1 to the right, -1 to the left
    speed: float


@dataclass
class Fish:
    kind: int
    guide: Guide
    offset: tuple[float, float]  # place in the school
    shapes: tuple[TT3DPolygon, ...]  # facing right, and left
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    side: int = 1
    turned_at: float = -9.0
    ate_at: float = -9.0
    mood: str = "cruise"

    @property
    def species(self) -> Species:
        return SPECIES[self.kind]


def toward(value: float, goal: float, step: float) -> float:
    return value + min(step, max(-step, goal - value))


# --- View ----------------------------------------------------------------------------

ROLL = 12  # photos
FRAME_W, FRAME_H = 30, 10  # viewfinder, in cells
IDLE = 20.0
WHITE, GREY, GOLD = (240, 240, 245), (150, 170, 190), (255, 225, 120)
GREEN = (110, 255, 140)
BUBBLES = 24


@dataclass
class Photo:
    score: int
    caption: str
    cells: list[tuple]  # FRAME_W x FRAME_H cells: front, back, glyph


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
        Binding("space", "photo", "Photo"),
        Binding("f", "feed", "Feed"),
        Binding("l", "lamp", "Lamp"),
        Binding("n", "night", "Night"),
        Binding("a", "album", "Album"),
        Binding("r", "new_roll", "New roll"),
    ]

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(
            *args, transform_buffer_size=256, uv_buffer_size=4096, **kwargs
        )

    def compose(self) -> ComposeResult:
        yield GameFooter(show_command_palette=False)

    def initialize(self) -> None:
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        glyph = find_glyph_indices_py
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), glyph(" "))
        self.water = self.add_shader(
            *(WATER_SRC, "water", {}),
            u_cursor=glm.vec2(0),
            u_lamp=0.0,
            u_night=0.0,
            u_pan=0.0,
            u_space=glyph(" "),
            u_wave=glyph("~"),
            u_dot=glyph("."),
            u_shell=glyph("*"),
        )
        wall = Prefab3D.unitary_square()
        wall.material_id = self.water
        wall.local_transform = glm.translate(glm.vec3(-80, -60, 60)) * glm.scale(
            glm.vec3(160, 120, 1)
        )
        self.rc.append_root(wall)

        pixels, self.atlas_rows = build_atlas()
        self.atlas_height = len(pixels) // ATLAS_W
        atlas = self.rc.texture_buffer.add_texture(
            *(ATLAS_W, self.atlas_height, pixels, False, False, "nearest")
        )
        self.species_materials = [
            self.add_shader(
                *(SPRITE_SRC, "sprite", OVERLAY),
                u_atlas=atlas,
                u_frame=0.0,
                u_lamp=0.0,
                u_night=0.0,
                u_glow=species.glow,
            )
            for species in SPECIES
        ]
        self.camera.move_at(glm.vec3(0))
        self.camera.point_at(glm.vec3(0, 0, 1))
        self.camera.set_projectioninfo(
            fov_radians=glm.radians(60), dist_min=0.2, dist_max=90
        )

        self.rng = Random(4)
        self.schools: list[Guide] = []
        self.fish: list[Fish] = []
        self.populate()
        bubble_materials = [self.point_material(g) for g in "○o•."]
        self.bubbles = []
        for i in range(BUBBLES):
            point = Prefab3D.unitary_Point()
            point.material_id, point.transparent = bubble_materials[i % 4], True
            self.rc.append_root(point)
            self.bubbles.append(point)
        food_material = self.point_material("*", (255, 210, 120))
        self.pellets = []
        for _ in range(12):
            point = Prefab3D.unitary_Point()
            point.material_id, point.transparent = food_material, True
            self.rc.append_root(point)
            self.pellets.append(point)
        self.food: list[list[float]] = []  # x, y

        self.pan = 0.0
        self.cursor = glm.vec2(60, 20)
        self.lamp, self.night = 0.0, 0.0  # eased to the switches below
        self.lamp_on = self.night_on = False
        self.last_input = 0.0
        self.next_feed = 1.5  # attract mode
        self.state = "attract"
        self.new_roll()

    def new_roll(self) -> None:
        self.film, self.score = ROLL, 0
        self.photos: list[Photo] = []
        self.shoot = False
        self.flash_at = -9.0
        self.note, self.note_until = "", 0.0

    def populate(self) -> None:
        """Schools of small fish, and a guide for each of the others."""
        for kind, count in COUNTS.items():
            size = 6 if kind == SMALL else 7 if kind == TEAL else 1
            for i in range(count):
                if i % size == 0:
                    guide = Guide(0, 0, 0, 1, 0)
                    self.schools.append(guide)
                    self.launch(guide, kind, anywhere=True, lane=len(self.schools))
                # Rows of three, a little out of line.
                row, column = divmod(i % size, 3)
                offset = (-0.95 * column - 0.4 * row, 0.055 * row + 0.03 * (column % 2))
                self.add_fish(kind, guide, offset if size > 1 else (0.0, 0.0))
        for i in range(9):  # seaweed: a sprite that stays in place
            z = LANES[i * 3 % 4]
            half = (EYE + z) * 0.6
            guide = Guide(half * (2 * ((i * 0.618) % 1.0) - 1), 0.0, z, 1, 0.0)
            self.add_fish(WEEDS, guide, (0.0, 0.0))

    def add_fish(self, kind: int, guide: Guide, offset: tuple[float, float]) -> None:
        shapes = []
        species = SPECIES[kind]
        for left in (False, True)[: 1 + species.turns]:
            frames = [mirrored(f) if left else f for f in species.lines]
            row = self.atlas_rows[kind, left]
            shape = sprite_mesh(frames, row, self.atlas_height)
            shape.material_id = self.species_materials[kind]
            shape.local_transform = AWAY
            self.rc.append_root(shape)
            shapes.append(shape)
        fish = Fish(kind, guide, offset, tuple(shapes))
        fish.x, fish.y, fish.z = guide.x + offset[0], guide.y + offset[1], guide.z
        fish.side = guide.side
        self.fish.append(fish)

    def launch(self, guide: Guide, kind: int, anywhere=False, lane=None) -> None:
        """Give a school a new course, from one side of the tank."""
        rng = self.rng
        lane = rng.randrange(4) if lane is None else lane % 4
        guide.z = LANES[lane]
        guide.y = rng.uniform(0.2, 0.75)
        guide.side = rng.choice((1, -1))
        guide.speed = rng.uniform(0.55, 1.0)
        if kind == JELLIES:
            guide.z, guide.speed = max(5.0, guide.z), 0.18
        elif kind == TURTLES:
            guide.z, guide.speed, guide.y = LANES[1], 0.5, 0.6
        elif kind == SHARKS:
            guide.z, guide.speed, guide.y = LANES[1] + 1.5, 1.2, 0.35
        elif kind == DRAGONS:
            guide.z, guide.speed, guide.y = LANES[0] + 2, 3.4, 0.45
        half = (EYE + guide.z) * 0.6
        guide.x = rng.uniform(-half, half) if anywhere else -guide.side * (half + 4)
        if kind == DRAGONS:
            guide.x = -guide.side * 60  # waits for its minute

    def point_material(self, glyph: str, color=(170, 225, 255)) -> int:
        """Colored glyph over the scene: the cell keeps its background color."""
        cell = materials.StaticColorPy(
            *(True, False, True, (*color, 255), (0, 0, 0, 0)),
            find_glyph_indices_py(glyph),
            **OVERLAY,
        )
        return self.rc.material_buffer.add_static_color(cell)

    def add_shader(self, src: str, entry: str, options: dict, **uniforms) -> int:
        types = {name: type(value) for name, value in uniforms.items()}
        types["tt_Resolution"] = glm.vec2
        bytecode, regs = all_passes_compilation(
            src, entry, {GLOBAL_VAR_TT_TIME: float, **types}
        )
        for name, value in uniforms.items():
            regs.set_variable(name, value)
        registers = regs.var_name_to_registers
        shader = materials.ShaderPy(
            bytecode,
            default_glyph=0,
            time_f32_reg=registers[GLOBAL_VAR_TT_TIME][1],
            resolution_v2_reg=registers["tt_Resolution"][1],
            register_seed=regs.get_register_list(),
            ssa_json=regs.ssa_json(),
            **options,
        )
        return self.rc.material_buffer.add_shader(shader)

    # --- Input ------------------------------------------------------------------------

    def wake(self) -> bool:
        """Note an input. False if it only started a roll or closed the album."""
        self.last_input = self.time_since_start()
        if self.state == "play":
            return True
        if self.state == "attract" or self.film == 0:
            self.new_roll()
            self.lamp_on = self.night_on = False
        self.state = "play"
        return False

    def action_photo(self) -> None:
        if self.wake() and self.film > 0:
            self.film -= 1
            self.shoot = True  # taken after the next render, before the overlays

    def action_feed(self) -> None:
        self.wake()
        self.drop_food(self.cursor)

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

    # --- Projection: world <-> cells --------------------------------------------------

    def cell_of(self, x: float, z: float) -> float:
        """Column of a world position."""
        scale = self.camera.perspective_matrix[0][0]
        return ((x - self.pan) * scale / (z + EYE) + 1) / 2 * self.size.width

    def world_of(self, column: float, z: float) -> float:
        scale = self.camera.perspective_matrix[0][0]
        return (2 * column / self.size.width - 1) * (z + EYE) / scale + self.pan

    def row_of(self, y: float) -> float:
        return y * self.size.height

    def place(self, column: float, row: float, z: float) -> glm.mat4:
        """Origin at the corner of a cell, one unit per cell, at this depth."""
        p, d = self.camera.perspective_matrix, z + EYE
        w, h = self.size.width, self.size.height
        at = glm.vec3(
            (2 * column / w - 1) * d / p[0][0], (1 - 2 * row / h) * d / p[1][1], d
        )
        size = glm.vec3(2 * d / (w * p[0][0]), 2 * d / (h * p[1][1]), 1.0)
        return glm.translate(at) * glm.scale(size)

    # --- Simulation -------------------------------------------------------------------

    def drop_food(self, cell: glm.vec2) -> None:
        x, y = self.world_of(cell.x, FOOD_Z), cell.y / max(self.size.height, 1)
        for i in range(6):
            spread = 0.35 * (i - 2.5)
            self.food.append([x + spread, min(0.8, y) - 0.02 * (i * 7 % 3)])
        del self.food[: -len(self.pellets)]

    def update_step(self, delta_time: float) -> None:
        t = self.time_since_start()
        if self.state != "attract" and t - self.last_input > IDLE:
            self.state = "attract"
            self.lamp_on = self.night_on = False
        if self.state == "attract" and t >= self.next_feed:
            self.next_feed = t + 13.0
            w, h = self.size.width, self.size.height
            self.drop_food(glm.vec2(w * (0.5 + 0.25 * sin(t * 1.7)), h * 0.3))
        aim = 0.0
        if self.state != "attract":
            aim = PAN * (2 * self.cursor.x / max(self.size.width, 1) - 1)
        else:
            aim = PAN * 0.6 * sin(t * 0.13)
        self.pan += (aim - self.pan) * min(1.0, delta_time * 2.0)
        self.lamp = toward(self.lamp, float(self.lamp_on), delta_time * 4)
        self.night = toward(self.night, float(self.night_on), delta_time * 1.2)

        if self.state != "album":
            self.move_food(delta_time)
            self.move_schools(delta_time, t)
            for fish in self.fish:
                self.move_fish(fish, delta_time, t)
        self.move_bubbles(t)
        self.send_uniforms(t)

    def move_food(self, delta_time: float) -> None:
        for pellet in self.food:
            pellet[1] += 0.035 * delta_time
        self.food = [p for p in self.food if p[1] < 0.9]
        for i, point in enumerate(self.pellets):
            place = AWAY
            if i < len(self.food):
                x, y = self.food[i]
                column, row = self.cell_of(x, FOOD_Z), self.row_of(y)
                place = self.place(column, row, FOOD_Z)
            point.set_local_transform(place)

    def move_schools(self, delta_time: float, t: float) -> None:
        for fish in self.fish:
            guide = fish.guide
            if fish.offset != (0.0, 0.0) or fish.kind == WEEDS:
                continue  # the first fish of a school moves its guide
            if fish.kind == DRAGONS and abs(guide.x) >= 59:
                if t % DRAGON_EVERY > DRAGON_FOR and t % DRAGON_EVERY < DRAGON_FOR + 1:
                    half = (EYE + guide.z) * 0.6
                    guide.x = fish.x = -guide.side * (half + 4)
                    fish.side = guide.side
                continue
            guide.x += guide.side * guide.speed * delta_time
            half = (EYE + guide.z) * 0.6 + 5
            if guide.x * guide.side > half:
                self.launch(guide, fish.kind)
                # The whole school is out of view: it moves to its new start.
                for other in self.fish:
                    if other.guide is guide:
                        other.x = guide.x - guide.side * abs(other.offset[0])
                        other.y, other.z = guide.y + other.offset[1], guide.z
                        other.side = guide.side

    def move_fish(self, fish: Fish, delta_time: float, t: float) -> None:
        guide = fish.guide
        if fish.kind == WEEDS:
            column = round(self.cell_of(guide.x, guide.z))
            row = self.size.height - 1 - round(guide.z / 6) - fish.species.height
            fish.shapes[0].set_local_transform(self.place(column, row, guide.z))
            return
        goal_x = guide.x + fish.offset[0] * guide.side
        goal_y = guide.y + fish.offset[1] + 0.012 * sin(t * 1.3 + fish.offset[0] * 3)
        goal_z, haste = guide.z, 1.0
        fish.mood = "cruise"
        shark = next(f for f in self.fish if f.kind == SHARKS)
        if fish.kind in (SMALL, TEAL):
            danger = abs(shark.x - fish.x) < 3.5 and abs(shark.z - fish.z) < 4
            if danger and shark.mood == "feed":
                fish.mood, haste = "flee", 5.0
                goal_x = fish.x + (6 if fish.x > shark.x else -6)
                goal_y = fish.y + (0.2 if fish.offset[1] > 0.03 else -0.2)
            elif self.food:
                near = min(
                    self.food, key=lambda p: abs(p[0] - fish.x) + abs(p[1] - fish.y)
                )
                if abs(near[0] - fish.x) < 11:
                    fish.mood, haste = "feed", 4.0
                    goal_x, goal_y, goal_z = near[0], near[1], FOOD_Z + 0.5
                    gap = abs(near[0] - fish.x) + 6 * abs(near[1] - fish.y)
                    # At the food, in depth too; then a moment to swallow.
                    if gap + abs(goal_z - fish.z) < 0.6 and t - fish.ate_at > 1.5:
                        self.food.remove(near)
                        fish.ate_at = t
        elif fish.kind == SHARKS and self.food:
            crowd = [f for f in self.fish if f.mood == "feed" and f is not fish]
            if len(crowd) >= FULL:
                fish.mood, haste = "feed", 3.0
                goal_x = sum(p[0] for p in self.food) / len(self.food)
                goal_y, goal_z = self.food[0][1], FOOD_Z + 1.5
                guide.x = fish.x  # it goes on from there
        elif fish.species.shy and self.lamp > 0.5:
            fish.mood, haste = "flee", 2.5
            goal_z = LANES[-1] + 6
        # A few additions: go towards the goal, no faster than allowed.
        step = (guide.speed + 0.5) * haste
        move = min(step, max(-step, (goal_x - fish.x) * 2.0))
        fish.x += move * delta_time
        fish.y = toward(fish.y, min(0.86, max(0.1, goal_y)), 0.09 * haste * delta_time)
        fish.z = toward(fish.z, goal_z, 1.6 * haste * delta_time)
        side = fish.side
        if abs(move) > 0.25:
            side = 1 if move > 0 else -1
        if side != fish.side and t - fish.turned_at > 0.6:
            fish.side, fish.turned_at = side, t
        self.show_fish(fish, t)

    def show_fish(self, fish: Fish, t: float) -> None:
        column, row, width, height = self.box(fish)
        shown = len(fish.shapes) == 2 and fish.side < 0
        place = AWAY
        if -width < column < self.size.width:
            place = self.place(column, row, fish.z)
            if fish.species.turns and t - fish.turned_at < TURN_TIME:
                # Half turn: seen from the front, a fish is thin.
                place = place * glm.translate(glm.vec3(width * 0.35, 0, 0))
                place = place * glm.scale(glm.vec3(0.3, 1, 1))
        for i, shape in enumerate(fish.shapes):
            shape.set_local_transform(place if i == int(shown) else AWAY)

    def box(self, fish: Fish) -> tuple[int, int, int, int]:
        """Cells covered by a fish: column, row, width, height."""
        w, h = fish.species.width, fish.species.height
        column = round(self.cell_of(fish.x, fish.z) - w / 2)
        return column, round(self.row_of(fish.y) - h / 2), w, h

    def move_bubbles(self, t: float) -> None:
        for i, point in enumerate(self.bubbles):
            z = LANES[i // 8 % 3]
            rise = (t * (0.07 + 0.02 * (i % 3)) + i * 0.381) % 1.0
            x = (EYE + z) * 0.6 * (2 * ((i // 6 * 0.618 + 0.2) % 1.0) - 1)
            x += 0.15 * sin(t * 2 + i) + 0.1 * (i % 6)
            row = self.row_of(0.95 - rise * 0.85)
            point.set_local_transform(self.place(self.cell_of(x, z), row, z))

    def send_uniforms(self, t: float) -> None:
        set_uniform = self.rc.material_buffer.set_shader_uniform
        for material, species in zip(self.species_materials, SPECIES):
            frame = int(t / species.seconds) % len(species.lines)
            set_uniform(material, "u_frame", frame * species.width / ATLAS_W)
            set_uniform(material, "u_lamp", self.lamp)
            set_uniform(material, "u_night", self.night)
        set_uniform(self.water, "u_cursor", self.cursor)
        set_uniform(self.water, "u_lamp", self.lamp)
        set_uniform(self.water, "u_night", self.night)
        set_uniform(self.water, "u_pan", self.pan)

    # --- Photos -----------------------------------------------------------------------

    def frame_at(self) -> tuple[int, int]:
        """Top left cell of the viewfinder, kept inside the view."""
        w, h = self.size.width, self.size.height
        column = int(self.cursor.x) - FRAME_W // 2
        row = int(self.cursor.y) - FRAME_H // 2
        return max(1, min(w - FRAME_W - 1, column)), max(1, min(h - FRAME_H - 2, row))

    def rate(self) -> tuple[int, str]:
        """Score and caption of what is in the viewfinder."""
        left, top = self.frame_at()
        total, names = 0.0, []
        for fish in self.fish:
            if fish.kind == WEEDS:
                continue
            column, row, w, h = self.box(fish)
            wide = min(left + FRAME_W, column + w) - max(left, column)
            tall = min(top + FRAME_H, row + h) - max(top, row)
            if wide <= 0 or tall <= 0:
                continue
            inside = wide * tall / min(w * h, FRAME_W * FRAME_H)
            if inside < 0.4:
                continue
            off = abs(column + w / 2 - left - FRAME_W / 2) / FRAME_W
            off += abs(row + h / 2 - top - FRAME_H / 2) / FRAME_H
            near = 1.25 - 0.03 * fish.z
            total += fish.species.points * inside * near * (1.3 - 0.8 * off)
            if fish.species.name not in names:
                names.append(fish.species.name)
        if not names:
            return 0, "only water"
        names.sort(key=lambda name: -next(s.points for s in SPECIES if s.name == name))
        bonus = 1 + 0.5 * (len(names) - 1)
        caption = " + ".join(names[:2]) + (f" x{bonus:g}" if bonus > 1 else "")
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
        self.rc.material_buffer.set_shader_time(self.water, self.time_since_start())

    def post_render_step(self) -> None:
        if self.shoot:
            self.shoot = False
            self.take_photo()
        if self.state == "attract":
            self.write(
                1, 1, ("DEEP TANK  ", GOLD), ("press a key: take 12 photos", WHITE)
            )
        elif self.state == "album":
            self.draw_album()
        else:
            self.draw_viewfinder()
            self.draw_status()

    def draw_status(self) -> None:
        film = f"FILM {self.film}/{ROLL}"
        self.write(1, 1, (film, GOLD), (f"   SCORE {self.score}", WHITE))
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

    def draw_album(self) -> None:
        """The best photos, as large as they were taken."""
        w, h = self.size.width, self.size.height
        across = max(1, min(3, w // (FRAME_W + 2)))
        down = max(1, min(2, (h - 4) // (FRAME_H + 3)))
        left = (w - across * (FRAME_W + 2)) // 2
        over = self.film == 0
        title = f"ALBUM   SCORE {self.score}"
        more = "  space: new roll" if over else "  a: back to the tank"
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
            self.rc.draw_text(row, column, text, color, (6, 24, 46))
            column += len(text)


AWAY = glm.translate(glm.vec3(0, 0, -50))  # behind the camera


class DeepTankApp(App):
    TITLE = "tt3de deep tank"
    SUB_TITLE = "click: photo · f: feed · l: lamp · n: night"

    def compose(self) -> ComposeResult:
        yield Header()
        yield DeepTank()


if __name__ == "__main__":
    app = DeepTankApp()
    app._disable_tooltips = True
    app.run()
