# -*- coding: utf-8 -*-
"""Winter night: a pine tree with a twinkling garland, under an aurora.

Everything is procedural (no texture, no model file). It combines:

- cones made from ``Prefab3D.unitary_circle`` by pulling its center out;
- three TTSL shaders at two samples per cell (``▀``): aurora sky, snowy ground
  and pine needles with a snow fringe;
- one ``LightBuffer`` point light per garland bulb: they light the facets of
  the turning tree and leave colored pools on the snow;
- glyph points for the snowflakes, the bulbs and the star.

Press ``m`` (or click the overlay) to compare with single rendering: one sample
per cell and the ``█`` glyph. Both versions come from the same shader source.

Run:
    uv run python demos/3d/winter_night.py
"""

from math import cos, pi, sin

from pyglm import glm
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.prefab3d import Prefab3D
from tt3de.textual.rendering_switch import DualRenderingView
from tt3de.tt3de import find_glyph_indices_py, materials  # type: ignore[reportMissingImports]
from tt3de.tt_3dnodes import TT3DNode
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

DEMO_TAGS = ("scene", "ttsl", "glyphs", "half-block", "lights", "transparency")

# Garland bulb colors: red, amber, blue, pink, green.
BULBS = [(1, 0.25, 0.2), (1, 0.75, 0.2), (0.3, 0.6, 1), (1, 0.3, 0.8), (0.3, 1, 0.5)]
STAR = len(BULBS)  # light slot of the star, after the bulbs
# Cones of a tree, bottom to top: (base height, radius, height).
TIERS = [(0.8 + i * 1.1, 2.0 - i * 0.45, 1.9 - i * 0.2) for i in range(4)]
FLAKES, SNOW_TOP = 110, 9.0
OVERLAY = ("alpha_blend", "replace_from_shader")  # blend mode, glyph policy
STAR_POS = glm.vec3(0.0, TIERS[-1][0] + TIERS[-1][2] + 0.25, 0.0)  # just above the tip
FALLOFF = (1.0, 0.0, 0.3)  # the shaders apply their own 1 / (1 + 0.3 d²)


def unroll(body: str, count: int) -> str:
    """Repeat shader lines ``count`` times, replacing ``@`` with the index."""
    return "".join(body.replace("@", str(i)) for i in range(count))


def shader_source(src: tuple[str, str], samples: int) -> str:
    """TTSL source of a shader taking 1 or 2 samples per cell.

    Sample 0 is the upper half of the cell and sample 1 the lower half. With a
    single sample, both colors of the cell are the same.
    """
    head, body = src
    a, b = "rgb0", f"rgb{samples - 1}"
    return (
        f"{head}{unroll(body, samples)}    return (vec4({a}.x, {a}.y, {a}.z, 1.0),"
        f" vec4({b}.x, {b}.y, {b}.z, 1.0), 0)\n"
    )


# A shader is a (head, body) pair: the head runs once per cell, the body once per
# sample, with ``@`` standing for the sample index.
SKY_SRC = (
    """
def sky(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    # Values used by both samples are named once: every literal costs a register.
    one: float = 1.0
    slow: float = tt_Time * 0.3
    twinkle: float = tt_Time * 2.0
    night: vec3 = vec3(0.02, 0.03, 0.09)
    haze: vec3 = vec3(0.05, 0.10, 0.20)
    star: vec3 = vec3(0.35, 0.4, 0.5)
    seed: vec2 = vec2(12.9898, 78.233)
    # Aurora: a waving ribbon, sharp below, fading upwards, cut into vertical rays.
    # It is smooth, so one sample per cell is enough: this halves its cost.
    x: float = tt_TexCoord0.x
    band: float = tt_TexCoord0.y - 0.25 - 0.06 * sin(x * 9.0 + slow)
    glow: float = clamp(one - band * 5.0, 0.0, one) * clamp(one + band * 25.0, 0.0, one)
    rays: float = 0.7 + 0.3 * sin(x * 260.0 + 4.0 * sin(slow + x * 7.0))
    aurora: vec3 = (vec3(0.1, 0.9, 0.45) + vec3(0.5, -0.7, 0.4) * clamp(band * 7.0, 0.0, one)) * (glow * glow * rays)
""",
    """
    uv@: vec2 = tt_TexCoord@
    rgb@: vec3 = night + haze * (one - uv@.y) + aurora
    h@: float = fract(sin(dot(floor(vec2(uv@.x * 560.0, uv@.y * 200.0)), seed)) * 43758.547)
    if h@ > 0.992:
        rgb@ = rgb@ + star * (one + sin(twinkle + h@ * 9000.0))
    # Jagged mountain ridge from two triangle waves.
    if uv@.y < 0.045 + 0.09 * abs(fract(uv@.x * 6.0) - 0.5) + 0.04 * abs(fract(uv@.x * 17.0) - 0.5):
        rgb@ = night
""",
)


def lights(facing: str, count: int) -> str:
    """Add what the first ``count`` lights send to this cell (all in view space)."""
    body = """
    to@: vec3 = tt_lightPosition(@) - tt_ViewPos
    lit = lit + tt_lightColor(@) * (FACING / (1.0 + 0.3 * dot(to@, to@)))
"""
    return unroll(body.replace("FACING", facing), count)


GROUND_SRC = (
    """
def ground(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    lit: vec3 = vec3(0.30, 0.38, 0.62)
"""
    + lights("1.6", STAR),  # the star is too high to light the snow
    """
    p@: vec2 = vec2(tt_TexCoord@.x * 80.0, tt_TexCoord@.y * 52.0)
    # Soft drifts, then a few flakes catching the light.
    rgb@: vec3 = lit * ((0.85 + 0.15 * sin(p@.x * 0.9) * sin(p@.y * 1.3)) * (1.0 - 0.75 * tt_TexCoord@.y))
    h@: float = fract(sin(dot(floor(p@ * 4.0), vec2(12.9898, 78.233))) * 43758.547)
    if h@ > 0.97 and sin(tt_Time * 3.0 + h@ * 900.0) > 0.6:
        rgb@ = rgb@ * 1.7
""",
)

PINE_LIGHTS = lights("(0.3 + 2.2 * max(dot(n, normalize(to@)), 0.0))", STAR + 1)
PINE_SRC = (
    """
def pine(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    n: vec3 = -normalize(tt_Normal)
    lit: vec3 = vec3(0.30, 0.38, 0.60) * (0.45 + 1.1 * max(dot(n, vec3(-0.55, 0.45, -0.70)), 0.0))
"""
    + PINE_LIGHTS,
    """
    # Distance from the tip of the cone (0) to its rim (1).
    r@: float = length(tt_TexCoord@ - vec2(0.5, 0.5)) * 2.0
    c@: vec3 = vec3(0.10, 0.42, 0.20) * (0.45 + 0.55 * r@)
    if r@ > 0.80 + 0.10 * sin(tt_TexCoord@.x * 45.0) * sin(tt_TexCoord@.y * 45.0):
        c@ = vec3(0.85, 0.92, 1.0)
    rgb@: vec3 = vec3(c@.x * lit.x, c@.y * lit.y, c@.z * lit.z)
""",
)


class WinterNight(DualRenderingView):
    def __init__(self) -> None:
        # About 175 nodes (flakes, cones, bulbs): more than the default 64 transforms.
        super().__init__(transform_buffer_size=256, geometry_buffer_size=256)

    def initialize(self) -> None:
        self.camera.set_projectioninfo(
            fov_radians=glm.radians(60.0), dist_min=0.2, dist_max=200.0
        )
        mats = self.rc.material_buffer
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        mats.add_static((0, 0, 0), (0, 0, 0), 0)
        self.shader_ids: list[int] = []
        square, point = Prefab3D.unitary_square, Prefab3D.unitary_Point

        self.sky = self.add(square(), self.add_shader(SKY_SRC, "sky"))
        lay_flat = glm.rotate(pi / 2, glm.vec3(1, 0, 0)) * glm.scale(
            glm.vec3(80, 52, 1)
        )
        ground_mat = self.add_shader(GROUND_SRC, "ground")
        self.add(square(), ground_mat, glm.translate(glm.vec3(-40, 0, -12)) * lay_flat)

        trunk_mat = mats.add_static((70, 45, 30), (70, 45, 30), 0)
        self.pine = self.make_tree(self.add_shader(PINE_SRC, "pine"), trunk_mat)
        # The bulbs and the star turn with the tree; bulb lights follow in update_step.
        self.bulb_pos = []
        for i, color in enumerate(BULBS):
            y, radius, height = TIERS[i % len(TIERS)]
            reach = radius * 0.78
            spot = glm.vec3(
                cos(i * 2.4) * reach, y + height * 0.3, sin(i * 2.4) * reach
            )
            self.bulb_pos.append(spot)
            rgb = tuple(int(c * 255) for c in color)
            bulb_mat = mats.add_static(rgb, rgb, 0)
            self.add(
                Prefab3D.unitary_cube(0.09), bulb_mat, glm.translate(spot), self.pine
            )
        star_mat = self.glyph_material("★", (1.0, 0.9, 0.4))
        self.add(point(), star_mat, glm.translate(STAR_POS), self.pine, True)
        self.rc.light_buffer.set_point(
            STAR, color=(0.9, 0.8, 0.4), position=STAR_POS, attenuation=FALLOFF
        )
        self.rc.append_root(self.pine)

        # A few smaller trees further away: the same shader without the garland lights.
        head, body = PINE_SRC
        far_mat = self.add_shader((head.replace(PINE_LIGHTS, ""), body), "pine")
        for i in range(7):
            z = 5.0 + (i * 7.3) % 20.0
            x = (1.0 if i % 2 else -1.0) * (0.28 + 0.035 * i) * (z + 9.5)
            small = self.make_tree(far_mat, trunk_mat)
            small.local_transform = glm.translate(glm.vec3(x, 0, z)) * glm.scale(
                glm.vec3(0.55 + 0.1 * (i % 3))
            )
            self.rc.append_root(small)

        shades = ((".", 0.65), ("*", 1.0), ("+", 0.8))
        flake_mats = [self.glyph_material(g, (c, c, 1.0)) for g, c in shades]
        self.flakes = [
            self.add(point(), flake_mats[i % 3], transparent=True)
            for i in range(FLAKES)
        ]

    def add(self, shape, mat_id, transform=None, parent=None, transparent=False):
        """Set up a prefab and attach it to ``parent``, or to the scene root."""
        shape.material_id, shape.transparent = mat_id, transparent
        if transform is not None:
            shape.local_transform = transform
        if parent is None:
            self.rc.append_root(shape)
        else:
            parent.add_child(shape)
        return shape

    def make_tree(self, pine_mat: int, trunk_mat: int) -> TT3DNode:
        tree = TT3DNode()
        # Half of the trunk is buried.
        self.add(
            Prefab3D.unitary_cube(), trunk_mat, glm.scale(glm.vec3(0.45, 2, 0.45)), tree
        )
        for i, (y, radius, height) in enumerate(TIERS):
            cone = Prefab3D.unitary_circle(8)
            cone.vertex_list[0].z = -1.0  # pull the center out: the disc becomes a cone
            shape = (
                glm.translate(glm.vec3(0, y, 0))
                * glm.rotate(i * 0.27, glm.vec3(0, 1, 0))
                * glm.rotate(pi / 2, glm.vec3(1, 0, 0))  # tip towards +Y
                * glm.scale(glm.vec3(radius * 2.0, radius * 2.0, height))
            )
            self.add(cone, pine_mat, shape, tree)
        return tree

    def glyph_material(self, glyph: str, color) -> int:
        """Colored glyph drawn over the scene: the cell keeps its background color."""
        rgba = (*(int(c * 255) for c in color), 255)
        # Glyphs of the upper half of the table come back negative: wrap to 0..255.
        index = find_glyph_indices_py(glyph)
        # Write the front color and the glyph only (front, back, glyph = True, False, True).
        cell = materials.StaticColorPy(
            True, False, True, rgba, (0, 0, 0, 0), index, *OVERLAY
        )
        return self.rc.material_buffer.add_static_color(cell)

    def add_shader(self, src: tuple[str, str], entry: str) -> int:
        """Add the double and the single version of a shader; returns the double id."""
        return self.add_rendering_pair(
            self.add_version(shader_source(src, 2), entry, "▀"),
            self.add_version(shader_source(src, 1), entry, "█"),
        )

    def add_version(self, src: str, entry: str, glyph: str) -> int:
        bytecode, regs = all_passes_compilation(src, entry, {GLOBAL_VAR_TT_TIME: float})
        shader = materials.ShaderPy(
            bytecode,
            default_glyph=find_glyph_indices_py(glyph),
            time_f32_reg=regs.var_name_to_registers[GLOBAL_VAR_TT_TIME][1],
            register_seed=regs.get_register_list(),
            ssa_json=regs.ssa_json(),
        )
        self.shader_ids.append(self.rc.material_buffer.add_shader(shader))
        return self.shader_ids[-1]

    def update_step(self, delta_time: float) -> None:
        t = self.time_since_start()
        cam_x = 1.6 * sin(t * 0.25)
        self.camera.move_at(glm.vec3(cam_x, 2.0, -10.5))
        self.camera.point_at(glm.vec3(cam_x, 3.4, 0.0))
        # The sky follows the camera sideways, as if infinitely far.
        self.sky.set_local_transform(
            glm.translate(glm.vec3(cam_x - 70, 0, 40)) * glm.scale(glm.vec3(140, 50, 1))
        )

        turn = glm.rotate(t * 0.35, glm.vec3(0, 1, 0))
        self.pine.set_local_transform(turn)
        lights = self.rc.light_buffer
        for i, (color, spot) in enumerate(zip(BULBS, self.bulb_pos)):
            glow = glm.vec3(color) * (0.55 + 0.45 * sin(t * 2.5 + i * 1.9))  # twinkle
            pos = glm.vec3(turn * glm.vec4(spot, 1.0))
            lights.set_point(i, color=glow, position=pos, attenuation=FALLOFF)

        for i, flake in enumerate(self.flakes):
            # Golden-ratio steps spread the flakes without any random state.
            a, b = (i * 0.618034) % 1.0, (i * 0.754878) % 1.0
            y = (a * SNOW_TOP - t * (0.5 + 0.5 * b)) % SNOW_TOP
            x = (b - 0.5) * 22.0 + 0.4 * sin(t * 0.8 + i)
            z = a * 97.0 % 14.0 - 7.0
            flake.set_local_transform(glm.translate(glm.vec3(x, y, z)))

    def before_render_step(self) -> None:
        # 5 bits per channel: smoother night gradient than the default 4, still cheap
        # to convert to Textual. Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(5, 5, 5)
        self.rc.drawing_buffer.set_bit_size_back(5, 5, 5)
        for shader_id in self.shader_ids:
            self.rc.material_buffer.set_shader_time(shader_id, self.time_since_start())

    def post_render_step(self) -> None:
        pass


class WinterNightApp(App):
    def compose(self) -> ComposeResult:
        yield Header()
        yield WinterNight()


if __name__ == "__main__":
    app = WinterNightApp()
    app._disable_tooltips = True
    app.run()
