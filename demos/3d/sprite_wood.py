# -*- coding: utf-8 -*-
"""Sprite wood: a night walk through a wood where every tree is one flat quad.

- **c**: turn the cutout of the sprites off and on;
- **l**: lightning;
- **left / right**: turn;
- **space**: stop, and walk again.

Each tree is a small picture typed in this file, shown by a ``TT3DSprite``: one
quad that faces the camera by itself. The texels around the drawing are empty.
The sprite materials are *cutouts* (``cutout=True``): the rasterizer drops the
cells a sprite leaves empty, so the trunks behind show between the branches, and
the moon shows through the whole wood.

Press ``c`` to see the same scene without it: the engine keeps one transparent
surface per cell, so the empty part of the nearest quad hides every sprite
behind it.

There is one material per drawing. The color of each tree is a uniform of its
node (``set_uniform``), and the fog and the lightning are global uniforms: one
call for every shader of the scene.

The camera does not move. The trees slide under it and come back at the other
end of the wood, behind the fog.

Run:
    uv run python demos/3d/sprite_wood.py
"""

from math import sin, sqrt

from pyglm import glm
from textual import events
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.prefab3d import Prefab3D
from tt3de.textual_standalone import TT3DViewStandAlone
from tt3de.tt3de import find_glyph_indices_py, materials  # type: ignore[reportMissingImports]
from tt3de.tt_3dnodes import TT3DSprite
from tt3de.ttsl.compiler import all_passes_compilation

DEMO_TAGS = (
    "scene",
    "interactive",
    "ttsl",
    "half-block",
    "textures",
    "transparency",
    "text",
)

NIGHT = glm.vec3(0.03, 0.06, 0.13)  # the sky, and what the fog fades to
FOG = 22.0  # distance at which a tree is lost in the night
WOOD = 46.0  # side of the square of wood that follows the walker
ROWS = 11  # trees per side
EYE = 1.7
SPEED = 2.2  # world units per second
TURN = 0.9  # radians per second while a key is held
ROOM = 4.5  # the walker keeps this distance to the trees
STEP = 0.05  # seconds: the walk is computed in steps of this duration

FLASH = 0.5  # seconds of light after a lightning

# One character is one texel; "." is empty.
PALETTE = {
    "g": (58, 122, 60),
    "G": (26, 74, 44),
    "t": (84, 56, 36),
    "w": (226, 226, 214),
    "k": (40, 40, 44),
    "y": (222, 184, 54),
    "o": (214, 120, 38),
    "b": (118, 84, 56),
    "f": (70, 140, 66),
    "m": (236, 232, 204),
    "M": (196, 192, 170),
}

PINE = """
.......gg.......
.......gg.......
......gGGg......
......gGGg......
.....gGGGGg.....
....gGGGGGGg....
......GGGG......
.....gGGGGg.....
....gGGGGGGg....
...gGGGGGGGGg...
..gGG.GGGG.GGg..
.....GGGGGG.....
....gGGGGGGg....
...gGGGGGGGGg...
..gGGGGGGGGGGg..
.gGG.GGGGGG.GGg.
gG..gGGGGGGg..Gg
.......tt.......
.......tt.......
.......tt.......
.......tt.......
.......tt.......
"""

BIRCH = """
....yy....oy....
...yoyy..yyyo...
..yy.yy..y.yy...
...y..w.wy..y...
.oy....ww..yy...
yyy.y..ww.yyoy..
.yy.yw.ww..yy...
..y..wwkw.......
......www...yo..
.yo...kww..wyy..
.yyy...wwww..y..
..yw...ww.......
....w..kw.......
.....wwww.......
.......ww.......
.......wk.......
.......ww.......
.......ww.......
.......kw.......
.......ww.......
.......ww.......
.......wk.......
.......ww.......
......www.......
"""

BARE = """
..b........b....
..b...b....b..b.
...b..b...b...b.
...b...b..b..b..
....b..b.b...b..
.b..b...bb..b...
..b..b..bb.b....
...b.b..bbb.....
....bb..bb......
.....bbbbb...b..
......bbb...b...
......bbb..b....
......bbbbb.....
......bbb.......
......bbb.......
......bbb.......
......bbb.......
......bbb.......
.....bbbb.......
.....bbbbb......
"""

FERN = """
..f...f...f..f..
f.ff..ff.ff.ff.f
ff.ff.fGff.ffGff
.fGffGfGfGfffGf.
..fGfGGGGGfGGf..
....fGGGGGGf....
"""

MOON = """
....mmmm....
..mmmmmmmm..
.mmmMmmmmmm.
.mmMMmmmmmm.
mmmmmmmmMmmm
mmmmmmmmmmmm
mmmmmMmmmmmm
mmmmMMMmmmmm
.mmmmMmmmmm.
.mmmmmmmmMm.
..mmmmmmmm..
....mmmm....
"""

# drawing, height in the world, and two tints: the picture of each tree is
# multiplied by a color between them
TREES = [
    (PINE, 5.6, ((1.0, 1.0, 1.0), (0.7, 1.0, 0.85))),
    (BIRCH, 5.2, ((1.0, 1.0, 1.0), (1.0, 0.8, 0.7))),
    (BARE, 4.4, ((1.0, 1.0, 1.0), (0.8, 0.8, 0.9))),
    (FERN, 0.9, ((1.0, 1.0, 1.0), (0.75, 0.9, 0.55))),
]

# Empty texels return alpha 0 for their half of the cell. A cell with two empty
# halves is dropped by the rasterizer, as the material is a cutout.
# u_fog, u_night and u_flash are the same for every shader of the scene: they are
# global uniforms. u_tint is set per tree, on its node.
SPRITE_SRC = """
def sprite(tt_TexCoord0: vec2, tt_TexCoord1: vec2) -> tuple[vec4, vec4, int]:
    top: vec4 = tt_texture(u_tex, tt_TexCoord0)
    low: vec4 = tt_texture(u_tex, tt_TexCoord1)
    fog: float = clamp(1.0 - length(tt_ViewPos) / u_fog, 0.0, 1.0)
    lit: float = clamp(fog * fog + u_flash * fog, 0.0, 1.0)
    front: vec4 = vec4(0.0, 0.0, 0.0, 0.0)
    back: vec4 = vec4(0.0, 0.0, 0.0, 0.0)
    if top.w > 0.5:
        tinted0: vec3 = vec3(top.x * u_tint.x, top.y * u_tint.y, top.z * u_tint.z)
        rgb0: vec3 = mix(u_night, tinted0, lit)
        front = vec4(rgb0.x, rgb0.y, rgb0.z, 1.0)
    if low.w > 0.5:
        tinted1: vec3 = vec3(low.x * u_tint.x, low.y * u_tint.y, low.z * u_tint.z)
        rgb1: vec3 = mix(u_night, tinted1, lit)
        back = vec4(rgb1.x, rgb1.y, rgb1.z, 1.0)
    return (front, back, 0)
"""

# The ground is a quad around the walker; its UV is the position on the ground.
# u_walked moves the moss with the trees.
GROUND_SRC = """
def ground(tt_TexCoord0: vec2, tt_TexCoord1: vec2) -> tuple[vec4, vec4, int]:
    tile0: vec2 = floor((tt_TexCoord0 + u_walked) * 1.6)
    tile1: vec2 = floor((tt_TexCoord1 + u_walked) * 1.6)
    moss0: float = fract(sin(dot(tile0, vec2(12.9898, 78.233))) * 43758.5453)
    moss1: float = fract(sin(dot(tile1, vec2(12.9898, 78.233))) * 43758.5453)
    fog0: float = clamp(1.0 - length(tt_TexCoord0) / u_fog, 0.0, 1.0)
    fog1: float = clamp(1.0 - length(tt_TexCoord1) / u_fog, 0.0, 1.0)
    moss_rgb0: vec3 = mix(vec3(0.07, 0.15, 0.10), vec3(0.16, 0.26, 0.13), moss0)
    moss_rgb1: vec3 = mix(vec3(0.07, 0.15, 0.10), vec3(0.16, 0.26, 0.13), moss1)
    rgb0: vec3 = mix(u_night, moss_rgb0, clamp(fog0 * fog0 + u_flash * fog0, 0.0, 1.0))
    rgb1: vec3 = mix(u_night, moss_rgb1, clamp(fog1 * fog1 + u_flash * fog1, 0.0, 1.0))
    return (vec4(rgb0.x, rgb0.y, rgb0.z, 1.0), vec4(rgb1.x, rgb1.y, rgb1.z, 1.0), 0)
"""


def texels(drawing: str) -> tuple[int, int, list[tuple[int, int, int, int]]]:
    """Width, height and RGBA texels of a drawing, the top row first."""
    rows = drawing.strip("\n").split("\n")
    width = len(rows[0])
    assert all(len(row) == width for row in rows), "every row has the same width"
    pixels = [
        (*PALETTE[char], 255) if char != "." else (0, 0, 0, 0)
        for row in rows
        for char in row
    ]
    return width, len(rows), pixels


def scatter(index: int) -> float:
    """A number from 0 to 1 that only depends on ``index``."""
    return (sin(index * 12.9898) * 43758.5453) % 1.0


class SpriteWood(TT3DViewStandAlone):
    def __init__(self) -> None:
        super().__init__(transform_buffer_size=512, geometry_buffer_size=512)

    def initialize(self) -> None:
        self.camera.set_projectioninfo(
            fov_radians=glm.radians(70.0), dist_min=0.3, dist_max=200.0
        )
        self.camera.move_at(glm.vec3(0.0, EYE, 0.0))
        night = tuple(int(c * 255) for c in NIGHT)
        # Slot 0 is what empty cells sample: the sky.
        self.rc.material_buffer.add_static(night, night, find_glyph_indices_py(" "))

        self.cutout = True
        self.walking = True
        self.turning = 0.0  # -1 or 1 while a key is held
        self.turn_until = 0.0
        self.heading = 0.0  # what the keys have set; the walker wanders around it
        self.yaw = 0.0
        self.walked = glm.vec2(0.0, 0.0)
        self.clock = 0.0
        self.lightning_at = -FLASH

        # The same for every shader of the scene, the ones added below included.
        self.rc.set_global_uniform("u_fog", FOG)
        self.rc.set_global_uniform("u_night", NIGHT)
        self.rc.set_global_uniform("u_flash", 0.0)

        self.sprite_shader = all_passes_compilation(
            SPRITE_SRC,
            "sprite",
            {
                "u_tex": int,
                "u_fog": float,
                "u_night": glm.vec3,
                "u_tint": glm.vec3,
                "u_flash": float,
            },
        )
        self.sprite_materials: list[int] = []

        ground = Prefab3D.unitary_square()
        ground.material_id = self.add_ground()
        # The UV of the prefab goes from 0 to 1: make it the position on the ground.
        ground.uvmap = [
            tuple(
                type(uv)((uv.x - 0.5) * 2 * WOOD, (uv.y - 0.5) * 2 * WOOD) for uv in uvs
            )
            for uvs in ground.uvmap
        ]
        ground.local_transform = (
            glm.translate(glm.vec3(-WOOD, 0.0, -WOOD))
            * glm.rotate(glm.radians(90.0), glm.vec3(1, 0, 0))
            * glm.scale(glm.vec3(2 * WOOD, 2 * WOOD, 1))
        )
        self.rc.append_root(ground)

        # The moon is far away: it does not move when the walker does, and the fog
        # does not reach it. That is a value of its node, not another material.
        self.moon = TT3DSprite(
            material_id=self.add_sprite_material(MOON),
            size=(11.0, 11.0),
            position=glm.vec3(34.0, 26.0, 90.0),
        )
        self.moon.set_uniform("u_fog", 1e9)
        self.rc.append_root(self.moon)

        # [sprite, place in the wood]
        self.trees: list[tuple[TT3DSprite, glm.vec2]] = []
        kinds = [
            (texels(drawing)[:2], height, self.add_sprite_material(drawing), tints)
            for drawing, height, tints in TREES
        ]
        for index in range(ROWS * ROWS):
            # three trees for one fern, on a grid with some disorder
            (cols, rows), height, material, tints = kinds[(index * 7) % 13 % len(kinds)]
            height *= 0.8 + 0.5 * scatter(index + 300)
            place = glm.vec2(
                (index % ROWS + scatter(index)) * WOOD / ROWS,
                (index // ROWS + scatter(index + 100)) * WOOD / ROWS,
            )
            # a sprite stands on its position and turns to the camera by itself
            tree = TT3DSprite(material_id=material, size=(height * cols / rows, height))
            # one material per drawing: the color of this tree is a value of its node
            tree.set_uniform(
                "u_tint",
                glm.mix(glm.vec3(*tints[0]), glm.vec3(*tints[1]), scatter(index + 500)),
            )
            self.rc.append_root(tree)
            self.trees.append((tree, place))

    def add_ground(self) -> int:
        bytecode, registers = all_passes_compilation(
            GROUND_SRC,
            "ground",
            {
                "u_walked": glm.vec2,
                "u_fog": float,
                "u_night": glm.vec3,
                "u_flash": float,
            },
        )
        registers.set_variable("u_walked", glm.vec2(0.0, 0.0))
        shader = materials.ShaderPy(
            bytecode,
            default_glyph=find_glyph_indices_py("▀"),
            register_seed=registers.get_register_list(),
            ssa_json=registers.ssa_json(),
        )
        self.ground_material = self.rc.material_buffer.add_shader(shader)
        return self.ground_material

    def add_sprite_material(self, drawing: str) -> int:
        """A cutout material that draws ``drawing``, for sprites of the transparent pass."""
        width, height, pixels = texels(drawing)
        texture = self.rc.texture_buffer.add_texture(
            width, height, pixels, False, False, "nearest"
        )
        bytecode, template = self.sprite_shader
        registers = template.fork()
        registers.set_variable("u_tex", texture)
        registers.set_variable("u_tint", glm.vec3(1.0, 1.0, 1.0))
        shader = materials.ShaderPy(
            bytecode,
            default_glyph=find_glyph_indices_py("▀"),
            register_seed=registers.get_register_list(),
            ssa_json=registers.ssa_json(),
            # the half cells on the outline are blended with what is behind
            blend_mode="alpha_blend",
            glyph_policy="replace_from_shader",
            # the cells with nothing in them hide nothing
            cutout=True,
        )
        material = self.rc.material_buffer.add_shader(shader)
        self.sprite_materials.append(material)
        return material

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if not isinstance(event, events.Key):
            return
        if event.key == "c":
            self.set_cutout(not self.cutout)
        elif event.key == "l":
            self.lightning_at = self.time_since_start()
        elif event.key == "space":
            self.walking = not self.walking
        elif event.key in ("left", "right"):
            # a terminal repeats a held key: keep turning for a short time
            self.turning = -1.0 if event.key == "left" else 1.0
            self.turn_until = self.time_since_start() + 0.25

    def set_cutout(self, cutout: bool) -> None:
        self.cutout = cutout
        for material in self.sprite_materials:
            self.rc.material_buffer.set_cutout(material, cutout)

    def update_step(self, delta_time: float) -> None:
        # The time of the scene, not `delta_time`, and in small steps: a capture
        # at a given time (`dev_tt3de_screenshot.py --time`) shows the place a
        # walk of that duration leads to.
        until = self.time_since_start()
        while self.clock < until:
            step = min(STEP, until - self.clock)
            self.clock += step
            if self.clock < self.turn_until:
                self.heading += self.turning * TURN * step
            self.yaw = self.heading + 0.35 * sin(
                self.clock * 0.31
            )  # the walker wanders
            self.camera.set_yaw_pitch(self.yaw, 0.0)
            if self.walking:
                ahead = self.camera.direction_vector()
                self.walked += glm.vec2(ahead.x, ahead.z) * SPEED * step
        if self.walking:
            self.camera.set_yaw_pitch(self.yaw, 0.03 * sin(until * 2.6))

        half = WOOD / 2
        for tree, place in self.trees:
            x = (place.x - self.walked.x) % WOOD - half
            z = (place.y - self.walked.y) % WOOD - half
            # the walker goes around a tree: it stays at arm's length, and turns aside
            near = max(sqrt(x * x + z * z), 0.01)
            if near < ROOM:
                x, z = x * ROOM / near, z * ROOM / near
            tree.position = glm.vec3(x, 0.0, z)

    def before_render_step(self) -> None:
        # Smooth fog: the default 4 bits per channel shows color bands. Done every
        # frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(7, 7, 7)
        self.rc.drawing_buffer.set_bit_size_back(7, 7, 7)
        self.rc.material_buffer.set_shader_uniform(
            self.ground_material, "u_walked", self.walked
        )
        # The lightning: one value for the ground and every tree.
        since = self.time_since_start() - self.lightning_at
        flash = max(0.0, 1.0 - since / FLASH) if since >= 0.0 else 0.0
        self.rc.set_global_uniform("u_flash", flash * flash)

    def post_render_step(self) -> None:
        state = "on " if self.cutout else "off"
        self.rc.draw_text(
            self.size.height - 1,
            1,
            f" c: cutout {state} ",
            front=(236, 232, 204),
            back=(30, 40, 60) if self.cutout else (120, 40, 30),
        )


class SpriteWoodApp(App):
    def compose(self) -> ComposeResult:
        yield Header()
        yield SpriteWood()


if __name__ == "__main__":
    app = SpriteWoodApp()
    app._disable_tooltips = True
    app.run()
