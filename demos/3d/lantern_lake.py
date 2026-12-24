# -*- coding: utf-8 -*-
"""Lantern lake: glowing paper lanterns rise over a lake that mirrors them.

Everything is procedural (no texture, no model file). It combines:

- TTSL sky with moon, twinkling stars and mountain ridges, at two samples per
  cell thanks to the ``▀`` glyph (``tt_TexCoord0`` / ``tt_TexCoord1``);
- a planar mirror: the scene is built twice, the second time flipped under the
  water, and seen through an alpha-blended water quad (transparent pass);
- one ``LightBuffer`` point light per lantern, summed in the water shader.

Press ``m`` (or click the overlay) to compare with single rendering: one sample
per cell and the ``█`` glyph. Both versions come from the same shader source.

Run:
    uv run python demos/3d/lantern_lake.py
"""

from math import cos, sin

from pyglm import glm
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.prefab3d import Prefab3D
from tt3de.textual.rendering_switch import DualRenderingView
from tt3de.tt3de import find_glyph_indices_py, materials  # type: ignore[reportMissingImports]
from tt3de.tt_3dnodes import TT3DNode
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

DEMO_TAGS = ("scene", "ttsl", "half-block", "lights", "transparency")

LANTERN_COUNT = 16
CEILING = 9.0  # height at which a lantern fades out and restarts from the lake
PAPER_COLORS = [
    glm.vec3(1.0, 0.50, 0.14),
    glm.vec3(1.0, 0.30, 0.22),
    glm.vec3(1.0, 0.68, 0.26),
    glm.vec3(0.95, 0.32, 0.55),
]


def unroll(body: str, count: int) -> str:
    """Repeat shader lines ``count`` times, replacing ``@`` with the index.

    With ``count=2``, ``tt_TexCoord@`` becomes ``tt_TexCoord0`` (upper half of the
    cell) then ``tt_TexCoord1`` (lower half).
    """
    return "".join(body.replace("@", str(i)) for i in range(count))


def shader_source(src: tuple[str, str], samples: int) -> str:
    """TTSL source of a (head, body) shader taking 1 or 2 samples per cell.

    The head runs once per cell and the body once per sample. With a single
    sample, both colors of the cell are the same.
    """
    head, body = src
    a, b = "rgb0", f"rgb{samples - 1}"
    return f"""{head}{unroll(body, samples)}
    return (vec4({a}.x, {a}.y, {a}.z, 1.0), vec4({b}.x, {b}.y, {b}.z, 1.0), 0)
"""


SKY_SRC = (
    "def sky(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:",
    """
    uv@: vec2 = tt_TexCoord@
    # Dusk gradient: warm haze on the horizon, deep blue above.
    haze@: float = 1.0 - clamp(uv@.y * 2.2, 0.0, 1.0)
    rgb@: vec3 = vec3(0.02, 0.03, 0.10) + vec3(0.40, 0.13, 0.20) * (haze@ * haze@)
    # One hashed star per grid tile, each with its own twinkle phase.
    tile@: vec2 = floor(vec2(uv@.x * 260.0, uv@.y * 130.0))
    h@: float = fract(sin(dot(tile@, vec2(12.9898, 78.233))) * 43758.547)
    if h@ > 0.988:
        rgb@ = rgb@ + vec3(0.8, 0.85, 1.0) * ((0.55 + 0.45 * sin(tt_Time * 2.0 + h@ * 9000.0)) * (1.0 - haze@))
    # Moon disc and halo.
    d@: float = length(vec2((uv@.x - 0.60) * 2.0, uv@.y - 0.26))
    rgb@ = rgb@ + vec3(0.30, 0.28, 0.36) * (0.012 / (0.012 + d@ * d@))
    if d@ < 0.045:
        rgb@ = vec3(1.0, 0.96, 0.84)
    # Two mountain ridges, the nearest one darker.
    if uv@.y < 0.10 + 0.030 * sin(uv@.x * 23.0) + 0.016 * sin(uv@.x * 61.0 + 1.0):
        rgb@ = vec3(0.17, 0.09, 0.21)
    if uv@.y < 0.055 + 0.025 * sin(uv@.x * 31.0 + 2.0) + 0.010 * sin(uv@.x * 97.0):
        rgb@ = vec3(0.05, 0.04, 0.10)
""",
)

LANTERN_SRC = (
    """
def lantern(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    # Flat per-face normal: gives each paper side a slightly different tone.
    n: vec3 = normalize(tt_Normal)
    side: float = 0.80 + 0.20 * abs(n.z)
    flicker: float = 0.92 + 0.08 * sin(tt_Time * 9.0 + u_paper.y * 40.0)
""",
    """
    uv@: vec2 = tt_TexCoord@
    # Candle: brightest at the bottom centre, fading up the paper.
    p@: vec2 = vec2((uv@.x - 0.5) * 1.3, uv@.y - 0.22)
    glow@: float = clamp(1.15 - length(p@) * 1.1, 0.0, 1.0) * flicker
    rgb@: vec3 = u_paper * ((0.35 + 0.75 * glow@) * side) + vec3(0.6, 0.55, 0.30) * (glow@ * glow@ * glow@)
    if abs(uv@.y - 0.5) > 0.46:
        rgb@ = u_paper * 0.30
""",
)

# One color per cell in both modes, so there is a single version of it: the blending
# keeps the glyph of what lies behind, and tints its two halves alike.
WATER_SRC = (
    """
def water(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    x: float = tt_TexCoord0.x * 120.0
    z: float = tt_TexCoord0.y * 60.0
    wave: float = 0.5 * sin(z * 5.0 + sin(x * 0.9 + tt_Time) * 1.5 - tt_Time * 1.6)
    wave = wave + 0.5 * sin(x * 1.7 - z * 2.3 + tt_Time * 1.1)
    crest: float = 0.65 + 0.35 * wave
    lit: vec3 = vec3(0.015, 0.03, 0.08)
"""
    + unroll(
        """
    # Lantern @ lights the ripples around it (all in view space).
    to@: vec3 = tt_lightPosition(@) - tt_ViewPos
    att@: vec3 = tt_lightAttenuation(@)
    lit = lit + tt_lightColor(@) * (crest / (att@.x + att@.z * dot(to@, to@)))
""",
        LANTERN_COUNT,
    )
    + """
    # Crests hide the mirrored world below, troughs reveal it.
    c: vec4 = vec4(lit.x, lit.y, lit.z, 0.46 + 0.26 * wave)
    return (c, c, 0)
"""
)


class LanternLake(DualRenderingView):
    def initialize(self) -> None:
        self.camera.set_projectioninfo(
            fov_radians=glm.radians(75.0), dist_min=0.2, dist_max=200.0
        )
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        self.shader_ids: list[int] = []

        sky_mat = self.add_shader(SKY_SRC, "sky")
        paper_mats = [
            self.add_shader(LANTERN_SRC, "lantern", u_paper=c) for c in PAPER_COLORS
        ]
        water_mat = self.add_version(WATER_SRC, "water", "▀", blend_mode="alpha_blend")

        # Same content twice: the real world, and its reflection flipped on Y.
        self.lanterns: list[list[TT3DNode]] = []
        for flip in (1.0, -1.0):
            world = TT3DNode(transform=glm.scale(glm.vec3(1.0, flip, 1.0)))
            sky = Prefab3D.unitary_square()
            sky.material_id = sky_mat
            sky.local_transform = glm.translate(glm.vec3(-60, 0, 45)) * glm.scale(
                glm.vec3(120, 60, 1)
            )
            world.add_child(sky)
            self.lanterns.append([])
            for i in range(LANTERN_COUNT):
                paper = Prefab3D.unitary_cube()
                for p in paper.vertex_list:  # narrow the base: cube -> lantern
                    if p.y < 0:
                        p.x, p.z = p.x * 0.65, p.z * 0.65
                paper.material_id = paper_mats[i % len(paper_mats)]
                world.add_child(paper)
                self.lanterns[-1].append(paper)
            self.rc.append_root(world)

        water = Prefab3D.unitary_square()
        water.material_id = water_mat
        water.transparent = True
        water.local_transform = (
            glm.translate(glm.vec3(-60, 0, -15))
            * glm.rotate(glm.radians(90.0), glm.vec3(1, 0, 0))
            * glm.scale(glm.vec3(120, 60, 1))
        )
        self.rc.append_root(water)

    def add_shader(
        self, src: tuple[str, str], entry: str, blend_mode=None, **uniforms
    ) -> int:
        """Add the double and the single version of a shader; returns the double id."""
        return self.add_rendering_pair(
            self.add_version(shader_source(src, 2), entry, "▀", blend_mode, **uniforms),
            self.add_version(shader_source(src, 1), entry, "█", blend_mode, **uniforms),
        )

    def add_version(
        self, src: str, entry: str, glyph: str, blend_mode=None, **uniforms
    ) -> int:
        types = {name: type(value) for name, value in uniforms.items()}
        bytecode, regs = all_passes_compilation(
            src, entry, {GLOBAL_VAR_TT_TIME: float, **types}
        )
        for name, value in uniforms.items():
            regs.set_variable(name, value)
        shader = materials.ShaderPy(
            bytecode,
            default_glyph=find_glyph_indices_py(glyph),
            time_f32_reg=regs.var_name_to_registers[GLOBAL_VAR_TT_TIME][1],
            register_seed=regs.get_register_list(),
            ssa_json=regs.ssa_json(),
            blend_mode=blend_mode,
        )
        self.shader_ids.append(self.rc.material_buffer.add_shader(shader))
        return self.shader_ids[-1]

    def update_step(self, delta_time: float) -> None:
        t = self.time_since_start()
        self.camera.move_at(glm.vec3(2.5 * sin(t * 0.13), 3.0 + 0.5 * sin(t * 0.2), -8))
        self.camera.point_at(glm.vec3(0.0, 2.7, 4.0))

        for i, (real, mirrored) in enumerate(zip(*self.lanterns)):
            # Golden-ratio steps spread the lanterns without any random state.
            spread = (i * 0.618034) % 1.0
            y = (i * CEILING / LANTERN_COUNT + t * (0.25 + 0.15 * spread)) % CEILING
            fade = min(1.0, y, (CEILING - y) * 0.7)
            if i % 5 < 2:  # these ones never take off, they float on the lake
                y, fade = 0.06 * sin(t * 1.5 + i), 0.8
            pos = glm.vec3(
                (spread - 0.5) * 17.0 + 0.5 * sin(t * 0.5 + i),
                y + 0.6,
                (i * 0.37 % 1.0) * 15.0 - 1.0 + 0.4 * cos(t * 0.4 + i),
            )
            size = glm.scale(glm.vec3(0.95, 1.25, 0.95) * max(fade, 0.01))
            spin = glm.rotate(t * 0.3 + i, glm.vec3(0.08 * sin(t + i), 1, 0))
            real.set_local_transform(glm.translate(pos) * spin * size)
            # The reflection sways a little, as if refracted by the ripples.
            sway = glm.vec3(0.10 * sin(t * 2.3 + i * 2.0), 0, 0)
            mirrored.set_local_transform(glm.translate(pos + sway) * spin * size)
            color = PAPER_COLORS[i % len(PAPER_COLORS)] * fade
            self.rc.light_buffer.set_point(
                i, color=color, position=pos, attenuation=(1.0, 0.0, 1.6)
            )

    def before_render_step(self) -> None:
        # Smooth gradients: the default 4 bits per channel shows color bands. Done
        # every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(7, 7, 7)
        self.rc.drawing_buffer.set_bit_size_back(7, 7, 7)
        for shader_id in self.shader_ids:
            self.rc.material_buffer.set_shader_time(shader_id, self.time_since_start())

    def post_render_step(self) -> None:
        pass


class LanternLakeApp(App):
    def compose(self) -> ComposeResult:
        yield Header()
        yield LanternLake()


if __name__ == "__main__":
    app = LanternLakeApp()
    app._disable_tooltips = True
    app.run()
