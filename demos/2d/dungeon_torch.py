# -*- coding: utf-8 -*-
"""Dungeon torch: a roguelike map lit by the torch you carry.

- **arrows** or **h j k l**: walk; walls block, doors open when you push them;
- **click**: put the blue crystal, a second light, on the floor at the cursor;
- **r**: next map (the stairs ``▼`` do the same);
- **t**: next look (stone, ice, purist).

The torch burns down as time passes: pick up oil ``♥`` to feed it, and gems ``♦``
for the pleasure. Until the first key, the hero walks on their own.

How it works: the map is a texture with one texel per cell. One TTSL shader walks
from each light to the cell and looks for a wall on the way, which gives the shadows.
Then a second texture, the *look table*, turns (tile, light level) into a glyph and a
color. Doors and explored cells are written back in the map with ``update_texture``.
The hero and the things to pick up are one-point nodes, there only while lit. No asset.

Run:
    uv run python demos/2d/dungeon_torch.py
"""

from collections import deque
from math import ceil, sin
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
    glyph_indices,
    materials,
)
from tt3de.tt_2dnodes import TT2DNode, TT2DPoints, TT2DUnitSquare
from tt3de.ttsl.compiler import all_passes_compilation

DEMO_TAGS = (
    "game",
    "interactive",
    "ttsl",
    "glyphs",
    "textures",
    "transparency",
    "text",
)

MAPS = 6
MAP_W, MAP_H = 240, 110  # in cells; a texture can go up to 256 x 256
MAX_ROOMS, GEMS, OILS = 34, 24, 14

# Tile kinds, which are also the rows of the look table.
FLOOR, WALL, DOOR, WATER, STAIRS, OPEN_DOOR = range(6)
OPAQUE = (WALL, DOOR)

# Look tables: for each tile its color, and its glyph for eight levels of light, from
# dark to bright. The second one is also what an explored place looks like in the dark.
LOOKS = [
    [  # stone
        ((214, 176, 128), " ..::::*"),
        ((226, 190, 150), " ░░▒▒▓▓█"),
        ((255, 170, 70), " +++++++"),
        ((90, 160, 255), " --~~~=="),
        ((255, 255, 170), " ▼▼▼▼▼▼▼"),
        ((255, 170, 70), " '''''''"),
    ],
    [  # ice cave
        ((150, 200, 235), " .'',,;*"),
        ((190, 235, 255), " ╱╱╱╳╳▲▲"),
        ((140, 255, 220), " ┼┼┼┼┼┼┼"),
        ((60, 120, 255), " ┈┈──━━━"),
        ((255, 255, 255), " ▼▼▼▼▼▼▼"),
        ((140, 255, 220), " ╎╎╎╎╎╎╎"),
    ],
    [  # purist
        ((190, 190, 190), " ......."),
        ((235, 235, 235), " #######"),
        ((235, 200, 120), " +++++++"),
        ((130, 170, 235), " ~~~~~~~"),
        ((255, 255, 255), " >>>>>>>"),
        ((235, 200, 120), " '''''''"),
    ],
]
LEVELS = 8

# Distances are in cell widths; a row counts for two, so a lit area is round.
RADIUS_LOW, RADIUS_FULL = 9.0, 34.0  # of the torch, empty and full
CRYSTAL_RADIUS = 20.0
BURN = 1.0 / 60.0  # part of the torch burnt per second
OIL = 0.3  # part of the torch given back by a flask
WALK = 40  # cells looked at between a light and what it lights

STEP = 1.0 / 24.0  # the game runs in fixed steps, so a given time is always the same
MAX_STEPS = 2000  # steps made up for after a jump of the clock
AUTO_PACE = 3  # steps between two moves of the hero left alone

KEYS = {
    "left": (-1, 0),
    "right": (1, 0),
    "up": (0, -1),
    "down": (0, 1),
    "h": (-1, 0),
    "l": (1, 0),
    "k": (0, -1),
    "j": (0, 1),
}

# Map texel: red = stops the light, green = kind of tile, blue = explored.
DUNGEON_SRC = f"""
def dungeon(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    p: vec2 = tt_FragCoord + u_scroll
    here: vec4 = tt_texel(u_map, int(p.x + 0.5), int(p.y + 0.5))
    lit: float = 0.0
    light: vec3 = vec3(0.0, 0.0, 0.0)
    for i in range(2):
        lamp: vec2 = vec2(u_lamp[i].x, u_lamp[i].y)
        to: vec2 = p - lamp
        glow: float = clamp(1.1 - length(vec2(to.x, to.y * 2.0)) / u_lamp[i].z, 0.0, 1.0)
        if glow > 0.0:
            # A wall is lit when the open cell in front of it is: a ray to the wall
            # itself would run into the wall next to it.
            end: vec2 = p
            if here.x > 0.5:
                side: vec2 = vec2(0.0 - clamp(to.x, -1.0, 1.0), 0.0 - clamp(to.y, -1.0, 1.0))
                row: vec4 = tt_texel(u_map, int(p.x + 0.5), int(p.y + side.y + 0.5))
                col: vec4 = tt_texel(u_map, int(p.x + side.x + 0.5), int(p.y + 0.5))
                end = p + side
                if col.x < 0.5:
                    end = vec2(p.x + side.x, p.y)
                if row.x < 0.5:
                    end = vec2(p.x, p.y + side.y)
            for k in range(1, {WALK}):
                q: vec2 = mix(lamp, end, float(k) / {WALK}.0)
                met: vec4 = tt_texel(u_map, int(q.x + 0.5), int(q.y + 0.5))
                if met.x > 0.5:
                    glow = 0.0
            lit = lit + glow
            light = light + u_tint[i] * glow

    level: int = int(clamp(lit, 0.0, 0.999) * {LEVELS}.0)
    if level == 0 and here.z > 0.5:
        # Explored, and dark now.
        level = 1
        light = vec3(0.24, 0.27, 0.40)
    look: vec4 = tt_texel(u_look, level, int(here.y * 255.0 + 0.5))
    rgb: vec3 = vec3(look.x * light.x, look.y * light.y, look.z * light.z)
    front: vec4 = vec4(min(rgb.x, 1.0), min(rgb.y, 1.0), min(rgb.z, 1.0), 1.0)
    dim: vec3 = rgb * 0.16
    return (front, vec4(dim.x, dim.y, dim.z, 1.0), int(look.w * 255.0 + 0.5))
"""


class Level:
    """A map: rooms joined by corridors, and what lies on the floor."""

    def __init__(self, seed: int) -> None:
        rng = Random(seed)
        self.tiles = [[WALL] * MAP_W for _ in range(MAP_H)]
        rooms: list[tuple[int, int, int, int]] = []  # x, y, width, height
        for _ in range(900):
            w, h = rng.randint(14, 32), rng.randint(6, 12)
            x, y = rng.randint(2, MAP_W - w - 2), rng.randint(2, MAP_H - h - 2)
            if len(rooms) < MAX_ROOMS and all(
                x > a + c + 3 or a > x + w + 3 or y > b + d + 2 or b > y + h + 2
                for a, b, c, d in rooms
            ):
                rooms.append((x, y, w, h))
        for x, y, w, h in rooms:
            self.fill(x, y, w, h, FLOOR)
        for x, y, w, h in rooms:
            if rng.random() < 0.4:
                self.fill(x + 3, y + 2, w - 6, h - 4, WATER)
            elif rng.random() < 0.75:  # pillars, for the shadows they cast
                for px in range(x + 4, x + w - 4, 7):
                    for py in range(y + 2, y + h - 2, 3):
                        self.fill(px, py, 2, 1, WALL)
        centers = [(x + w // 2, y + h // 2) for x, y, w, h in rooms]
        for i in range(1, len(centers)):  # each room to the closest one before it
            x, y = centers[i]
            a, b = min(centers[:i], key=lambda c: abs(c[0] - x) + 2 * abs(c[1] - y))
            self.fill(min(x, a), y, abs(x - a) + 2, 1, FLOOR)
            self.fill(a, min(y, b), 2, abs(y - b) + 1, FLOOR)
        for y in range(1, MAP_H - 1):  # doors, where a corridor enters a room
            for x in range(1, MAP_W - 1):
                if (
                    self.tiles[y][x] == FLOOR
                    and self.tiles[y - 1][x] == self.tiles[y + 1][x] == WALL
                    and any(
                        x in (a - 1, a + w) and b <= y < b + h for a, b, w, h in rooms
                    )
                    and rng.random() < 0.6
                ):
                    self.tiles[y][x] = DOOR

        self.hero = centers[0]
        # The stairs are in the room that is the farthest on foot.
        reach = self.distances(self.hero)
        x, y = max(centers, key=lambda c: reach[c])
        self.tiles[y][x] = STAIRS
        floor = [c for c in reach if self.tiles[c[1]][c[0]] == FLOOR and reach[c] > 4]
        spots = rng.sample(sorted(floor), GEMS + OILS)
        # The crystal starts in the closest room, where it can be seen from afar.
        self.crystal = min(centers[1:], key=lambda c: reach[c])
        self.things = {c: "♦" if i < GEMS else "♥" for i, c in enumerate(spots)}
        self.texels = bytearray(MAP_W * MAP_H * 4)
        for y in range(MAP_H):
            for x in range(MAP_W):
                self.write(x, y, explored=False)

    def fill(self, x: int, y: int, w: int, h: int, tile: int) -> None:
        for row in self.tiles[y : y + h]:
            row[x : x + w] = [tile] * w

    def distances(self, start: tuple[int, int]) -> dict[tuple[int, int], int]:
        """Steps from a cell to every cell that can be walked to."""
        found = {start: 0}
        queue = deque([start])
        while queue:
            x, y = queue.popleft()
            for cell in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if cell not in found and self.tiles[cell[1]][cell[0]] != WALL:
                    found[cell] = found[x, y] + 1
                    queue.append(cell)
        return found

    def lit_from(self, x: int, y: int, radius: float) -> set[tuple[int, int]]:
        """Cells a light reaches: the shader's shadow walk, for the game rules."""
        tiles, lit = self.tiles, {(x, y)}
        wide, high = int(radius), int(radius / 2)
        for row in range(max(1, y - high), min(MAP_H - 1, y + high + 1)):
            for col in range(max(1, x - wide), min(MAP_W - 1, x + wide + 1)):
                dx, dy = col - x, row - y
                n = max(abs(dx), abs(dy))
                if tiles[row][col] in OPAQUE or dx * dx + 4 * dy * dy > radius * radius:
                    continue
                for k in range(1, n):
                    if (
                        tiles[int(y + dy * k / n + 0.5)][int(x + dx * k / n + 0.5)]
                        in OPAQUE
                    ):
                        break
                else:
                    lit.add((col, row))
        walls = {
            (c + a, r + b)
            for c, r in lit
            for a in (-1, 0, 1)
            for b in (-1, 0, 1)
            if tiles[r + b][c + a] in OPAQUE
        }
        return lit | walls

    def write(self, x: int, y: int, explored: bool) -> None:
        """Update the texel of a cell."""
        tile, at = self.tiles[y][x], (y * MAP_W + x) * 4
        stops = 255 if tile in OPAQUE else 0
        self.texels[at : at + 4] = bytes((stops, tile, 255 * explored, 255))


class DungeonTorch(TT3DViewStandAlone):
    def initialize(self) -> None:
        # One world unit is one cell, with (0, 0) in the middle of the view.
        self.camera.set_character_factor(1.0)
        self.camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
        self.camera.set_zoom_2D(2.0)

        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        textures = self.rc.texture_buffer
        self.levels = [Level(seed) for seed in range(MAPS)]
        self.maps = [
            textures.add_texture(MAP_W, MAP_H, level.texels, False, False, "nearest")
            for level in self.levels
        ]
        self.looks = [
            textures.add_texture(
                LEVELS,
                len(look),
                [(*rgb, g) for rgb, row in look for g in glyph_indices(row)],
                False,
                False,
                "nearest",
            )
            for look in LOOKS
        ]
        self.look = 0
        self.dungeon_mat = self.add_dungeon_shader()
        self.glyph_mats = {
            glyph: self.glyph_material(glyph, rgb)
            for glyph, rgb in (
                ("@", (255, 255, 255)),
                ("♦", (120, 255, 200)),
                ("♥", (255, 90, 80)),
                ("◙", (170, 210, 255)),
            )
        }

        self.scene = TT2DNode()
        self.scene.add_child(
            TT2DUnitSquare(  # larger than any terminal
                transform=glm.translate(glm.vec3(0.0, 0.0, 0.9))
                * glm.scale(glm.vec3(4000.0, 4000.0, 1.0)),
                material_id=self.dungeon_mat,
                centered=True,
            )
        )
        self.hero_node = self.add_point("@", 0.1)
        self.rc.append_root(self.scene)

        self.fuel = 1.0
        self.gems = 0
        self.steps = 0  # steps done since the start
        self.alone = True  # the hero walks on their own until the first key
        self.route: list[tuple[int, int]] = []
        self.thing_nodes: dict[tuple[int, int], TT2DPoints] = {}
        self.crystal_node = self.add_point("◙", 0.15)
        self.view = (0, 0)
        self.scroll = (0.0, 0.0)
        self.enter(0)

    def add_dungeon_shader(self) -> int:
        types = {"u_map": int, "u_look": int, "u_scroll": glm.vec2}
        types |= {"u_lamp": (glm.vec3, 2), "u_tint": (glm.vec3, 2)}
        bytecode, regs = all_passes_compilation(DUNGEON_SRC, "dungeon", types)
        regs.set_variable("u_look", self.looks[0])
        regs.set_variable(
            "u_tint", [glm.vec3(1.25, 1.0, 0.72), glm.vec3(0.4, 0.75, 1.5)]
        )
        shader = materials.ShaderPy(
            bytecode, register_seed=regs.get_register_list(), ssa_json=regs.ssa_json()
        )
        return self.rc.material_buffer.add_shader(shader)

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

    def add_point(self, glyph: str, depth: float) -> TT2DPoints:
        point = TT2DPoints(
            point_list=[Point3D(0.0, 0.0, depth)], material_id=self.glyph_mats[glyph]
        )
        point.transparent = True  # drawn over the map
        self.scene.add_child(point)
        return point

    # -------------------------------------------------------------------- game

    def enter(self, number: int) -> None:
        """Go to the start of a map. Each map stays as it was left."""
        self.number = number % MAPS
        self.level = self.levels[self.number]
        self.rc.material_buffer.set_shader_uniform(
            self.dungeon_mat, "u_map", self.maps[self.number]
        )
        self.x, self.y = self.level.hero
        self.route.clear()
        self.view = (0, 0)  # so the view jumps to the hero
        self.look_around()

    @property
    def radius(self) -> float:
        return RADIUS_LOW + (RADIUS_FULL - RADIUS_LOW) * self.fuel

    def look_around(self) -> None:
        """After a move or a new light: what is lit is explored, and its things show."""
        lit = self.level.lit_from(self.x, self.y, self.radius)
        lit |= self.level.lit_from(*self.level.crystal, CRYSTAL_RADIUS)
        for cell in lit:
            self.level.write(*cell, explored=True)
        self.rc.texture_buffer.update_texture(self.maps[self.number], self.level.texels)
        shown = {cell for cell in self.level.things if cell in lit}
        for cell in self.thing_nodes.keys() - shown:
            self.thing_nodes.pop(cell).remove()
        for cell in shown - self.thing_nodes.keys():
            self.thing_nodes[cell] = self.add_point(self.level.things[cell], 0.2)

    def walk(self, dx: int, dy: int) -> None:
        x, y = self.x + dx, self.y + dy
        tile = self.level.tiles[y][x]
        if tile == WALL:
            return
        if tile == DOOR:  # pushing it opens it, the next move goes through
            self.level.tiles[y][x] = OPEN_DOOR
        elif tile == STAIRS:
            self.enter(self.number + 1)
            return
        else:
            self.x, self.y = x, y
            thing = self.level.things.pop((x, y), None)
            if thing == "♦":
                self.gems += 1
            elif thing == "♥":
                self.fuel = min(1.0, self.fuel + OIL)
        self.look_around()

    def walk_alone(self) -> None:
        """One move towards the closest thing, or to the stairs when all are taken."""
        level = self.level
        if not self.route:
            reach = level.distances((self.x, self.y))
            goals = [cell for cell in level.things if cell in reach] or [
                cell for cell in reach if level.tiles[cell[1]][cell[0]] == STAIRS
            ]
            x, y = min(goals, key=lambda cell: reach[cell])
            while (x, y) != (self.x, self.y):  # back from the goal, downhill
                self.route.append((x, y))
                around = ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))
                x, y = min((c for c in around if c in reach), key=lambda c: reach[c])
        x, y = self.route[-1]
        self.walk(x - self.x, y - self.y)
        if self.route and (self.x, self.y) == (x, y):
            self.route.pop()

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseDown):
            x, y = event.x + round(self.scroll[0]), event.y + round(self.scroll[1])
            on_map = 0 <= x < MAP_W and 0 <= y < MAP_H
            if on_map and self.level.tiles[y][x] not in OPAQUE:
                self.level.crystal = (x, y)
                self.look_around()
        elif isinstance(event, events.Key):
            if event.key in KEYS:
                self.alone = False
                self.walk(*KEYS[event.key])
            elif event.key == "r":
                self.enter(self.number + 1)
            elif event.key == "t":
                self.look = (self.look + 1) % len(LOOKS)
                self.rc.material_buffer.set_shader_uniform(
                    self.dungeon_mat, "u_look", self.looks[self.look]
                )

    # ------------------------------------------------------------------- frame

    def follow(self) -> None:
        """Scroll towards the hero, without leaving the map more than needed."""
        target = []
        for at, view, size in (
            (self.x, self.rc.width, MAP_W),
            (self.y, self.rc.height, MAP_H),
        ):
            room = size - view
            target.append(max(0, min(room, at - view // 2)) if room > 0 else room // 2)
        if self.view != (self.rc.width, self.rc.height):  # a new map, or a resize
            self.view = (self.rc.width, self.rc.height)
            self.scroll = (target[0], target[1])
        else:
            sx, sy = self.scroll
            self.scroll = (sx + (target[0] - sx) * 0.2, sy + (target[1] - sy) * 0.2)

    def place(self, point: TT2DPoints, x: int, y: int) -> None:
        """Move a point to a cell of the map."""
        # A point is drawn in the cell its position is rounded to: no half cell here.
        col, row = x - round(self.scroll[0]), y - round(self.scroll[1])
        world = glm.vec3(col - self.rc.width / 2, self.rc.height / 2 - row, 0.0)
        point.set_local_transform(glm.translate(world))

    def update_step(self, delta_time: float) -> None:
        wanted = int(self.time_since_start() / STEP)
        self.steps = max(self.steps, wanted - MAX_STEPS)
        self.follow()
        while self.steps < wanted:
            self.steps += 1
            self.fuel = max(0.0, self.fuel - BURN * STEP)
            if self.alone and self.steps % AUTO_PACE == 0:
                self.walk_alone()
            self.follow()

        self.place(self.hero_node, self.x, self.y)
        for cell, node in self.thing_nodes.items():
            self.place(node, *cell)
        self.place(self.crystal_node, *self.level.crystal)

    def before_render_step(self) -> None:
        # Full color depth, for a smooth falloff of the light.
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(8, 8, 8)
        self.rc.drawing_buffer.set_bit_size_back(8, 8, 8)
        t = self.time_since_start()
        flicker = 1.0 + 0.035 * sin(t * 11.0) + 0.025 * sin(t * 17.3 + 1.0)
        torch = glm.vec3(self.x, self.y, self.radius * flicker)
        crystal = glm.vec3(*self.level.crystal, CRYSTAL_RADIUS * (1.0 + 0.03 * sin(t)))
        buffer, mat = self.rc.material_buffer, self.dungeon_mat
        scroll = glm.vec2(round(self.scroll[0]), round(self.scroll[1]))
        buffer.set_shader_uniform(mat, "u_scroll", scroll)
        buffer.set_shader_uniform(mat, "u_lamp", [torch, crystal])

    def post_render_step(self) -> None:
        flame = "█" * ceil(self.fuel * 10.0)
        self.rc.draw_text(
            0,
            1,
            f" MAP {self.number + 1}/{MAPS}   ♦ {self.gems}   TORCH {flame:░<10} ",
            front=(255, 214, 140),
            back=(30, 18, 10),
        )


class DungeonTorchApp(App):
    TITLE = "tt3de dungeon torch"
    SUB_TITLE = "arrows / hjkl: walk · click: crystal · r: next map · t: look"

    def compose(self) -> ComposeResult:
        yield Header()
        yield DungeonTorch()


if __name__ == "__main__":
    app = DungeonTorchApp()
    app._disable_tooltips = True
    app.run()
