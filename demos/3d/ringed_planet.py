# -*- coding: utf-8 -*-
"""Ringed planet: a gas giant, its icy rings, and real eclipses.

Everything is procedural (no texture, no model file). It combines:

- analytic shadows in TTSL: the rings shade the planet, the planet shades its
  rings and rocks, and the moon drags a round eclipse spot over the clouds;
- ``LightBuffer`` slots as shared view-space uniforms: the sun, but also the
  ring axis and the body positions, that every shader reads;
- pixel-smooth spheres: the normal comes from ``tt_ViewPos``, not the facets;
- the rings are one alpha-blended quad, carved into bands by its shader;
- the scene graph: turning 3 belt nodes moves all the rocks.

Press ``m`` (or click the overlay) to compare with single rendering: one sample
per cell and the ``█`` glyph. Both versions come from the same shader source.

Run:
    uv run python demos/3d/ringed_planet.py
"""

import re
from math import cos, pi, sin
from random import Random

from pyglm import glm
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.prefab3d import Prefab3D
from tt3de.textual.rendering_switch import DualRenderingView
from tt3de.tt3de import find_glyph_indices_py, materials  # type: ignore[reportMissingImports]
from tt3de.tt_3dnodes import TT3DNode
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

DEMO_TAGS = ("scene", "ttsl", "half-block", "lights", "transparency")

PLANET_RADIUS, MOON_RADIUS, RING_RADIUS = 3.0, 0.55, 7.0
SUN_DIR = glm.normalize(glm.vec3(0.80, 0.30, -0.45))
TILT = glm.rotate(glm.radians(-14.0), glm.vec3(0, 0, 1))  # axis of the whole system
ROCKS_PER_BELT = 20

# LightBuffer slots, see ``update_step``.
SUN, AXIS, PLANET, MOON = range(4)


# Uniforms of the planet shader.
PALETTE = {
    "u_dark": glm.vec3(0.70, 0.33, 0.16),
    "u_pale": glm.vec3(0.98, 0.84, 0.62),
    "u_grey": glm.vec3(0.42, 0.40, 0.52),
    "u_storm": glm.vec3(0.86, 0.20, 0.09),
}


def shader_source(src: tuple[str, str, str], samples: int) -> str:
    """TTSL source of a (head, body, color) shader taking 1 or 2 samples per cell.

    The head runs once per cell. The body runs once per sample: the upper then
    the lower half of the cell, or only one for both. ``color`` is what a sample
    returns. In all of them ``@`` is the sample index.

    The head may compute both samples at once: ``pack`` is a ``vec2``, ``pack[e@]``
    is ``vec2(e0, e1)`` and ``.$`` reads the value of a sample. With a single
    sample, these are plain floats.
    """
    head, body, color = src
    if samples == 2:
        head = re.sub(
            r"pack\[(.*?)\]",
            lambda m: f"vec2({m[1].replace('@', '0')}, {m[1].replace('@', '1')})",
            head,
        ).replace(": pack", ": vec2")
        halves = (("0", ".x"), ("1", ".y"))
    else:
        head = re.sub(r"pack\[(.*?)\]", lambda m: m[1].replace("@", "0"), head)
        head = head.replace(": pack", ": float")
        halves = (("0", ""),)
    lines = "".join(body.replace("@", i).replace(".$", c) for i, c in halves)
    upper, lower = color.replace("@", "0"), color.replace("@", str(samples - 1))
    return f"{head}{lines}\n    return ({upper}, {lower}, 0)\n"


def density(out: str, r: str) -> str:
    """Shader lines: ring opacity at radius ``r`` (1.0 is the outer edge)."""
    return f"""
    {out}: float = 0.0
    if {r} > 0.56 and {r} < 0.99:
        {out} = 0.62 + 0.24 * sin({r} * 41.0) + 0.14 * sin({r} * 89.0 + 1.0)
        if abs({r} - 0.83) < 0.017:
            {out} = 0.04
"""


def shadow(name: str, caster: int, radius: float) -> str:
    """Shader lines: ``name`` is 0.0 in the shadow of a sphere, 1.0 outside."""
    return f"""
    {name}: float = 1.0
    {name}_v: vec3 = tt_ViewPos - tt_lightPosition({caster})
    {name}_a: float = dot({name}_v, sun)
    if {name}_a < 0.0:
        {name} = clamp((length({name}_v - sun * {name}_a) - {radius}) * 4.0 + 0.5, 0.0, 1.0)
"""


OPAQUE = "vec4(rgb@.x, rgb@.y, rgb@.z, 1.0)"

SKY_SRC = (
    """
def sky(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    s: float = max(dot(normalize(tt_ViewPos), tt_lightDirection(0)), 0.0)
    glare: vec3 = vec3(1.0, 0.72, 0.42) * (0.0011 / (1.0011 - s))
""",
    """
    uv@: vec2 = tt_TexCoord@
    # Nebula: two sine clouds along a wavy galactic plane.
    g@: float = uv@.y - 0.5 + 0.09 * sin(uv@.x * 12.566)
    fog@: float = (0.6 + 0.4 * sin(uv@.x * 37.7 + 4.0 * sin(uv@.y * 25.0))) / (1.0 + 90.0 * g@ * g@)
    rgb@: vec3 = vec3(0.008, 0.010, 0.030) + vec3(0.10, 0.035, 0.15) * fog@ + glare
    # At most one hashed star per tile, each with its own twinkle phase.
    h@: float = fract(sin(dot(floor(vec2(uv@.x * 520.0, uv@.y * 260.0)), vec2(12.9898, 78.233))) * 43758.547)
    if h@ > 0.990 - 0.010 * fog@:
        rgb@ = rgb@ + vec3(0.75, 0.82, 1.0) * (0.55 + 0.40 * sin(tt_Time * 2.0 + h@ * 9000.0))
""",
    OPAQUE,
)

PLANET_SRC = (
    """
def planet(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    sun: vec3 = tt_lightDirection(0)
    axis: vec3 = tt_lightDirection(1)
    v: vec3 = tt_ViewPos - tt_lightPosition(2)
    n: vec3 = normalize(v)
    day: float = clamp(dot(n, sun) * 1.25 + 0.08, 0.0, 1.0)
"""
    + shadow("moon", MOON, MOON_RADIUS)
    + f"""
    # Follow the ray to the sun: which part of the rings does it go through?
    k: float = 0.0 - dot(v, axis) / dot(sun, axis)
    r: float = length(v + sun * k) / {RING_RADIUS}
"""
    + density("ring", "r")
    + """
    if k > 0.0:
        day = day * (1.0 - 0.85 * ring)
    light: vec3 = tt_lightColor(0) * (day * moon) + vec3(0.012, 0.014, 0.035)
    # Atmosphere: blue rim on the day side, sunset glow when the sun is behind.
    eye: vec3 = normalize(tt_ViewPos)
    rim: float = 1.0 - max(0.0 - dot(n, eye), 0.0)
    air: vec3 = vec3(0.12, 0.30, 0.70) * (rim * rim * rim * day)
    air = air + vec3(1.0, 0.40, 0.15) * (rim * rim * rim * rim * max(dot(eye, sun), 0.0) * 0.7)
    # Cloud bands, bent by waves drifting in opposite directions. All the samples
    # of the cell are computed at once.
    x: pack = pack[tt_TexCoord@.x] * 6.28318
    y: pack = pack[tt_TexCoord@.y]
    drift: pack = pack[0.5] * tt_Time
    w: pack = sin(x * 5.0 + y * 31.0 + drift) + sin(x * 11.0 - y * 57.0 - drift) * 0.6
    b: pack = sin(y * 44.0 + w * 0.55) * 0.5 + pack[0.5]
    c: pack = sin(y * 97.0 + w * 0.90) * 0.2 + pack[0.2]
""",
    """
    col@: vec3 = u_dark + (u_pale - u_dark) * b.$
    col@ = col@ + (u_grey - col@) * c.$
    # The great storm: a swirling oval.
    e@: float = length(vec2(x.$ - 3.14, y.$ * 9.0 - 3.3))
    if e@ < 0.8:
        col@ = u_storm + (col@ - u_storm) * (e@ * e@ * 1.5 + 0.12 * sin(e@ * 24.0 - tt_Time * 2.0))
    rgb@: vec3 = vec3(col@.x * light.x, col@.y * light.y, col@.z * light.z) + air
""",
    OPAQUE,
)

# Lit once per cell in both modes, so there is a single version of it.
ROCK_SRC = (
    """
def rock(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    sun: vec3 = tt_lightDirection(0)
"""
    + shadow("lit", PLANET, PLANET_RADIUS)
    + """
    # Mesh normals point inwards here (see the engine's culling rule).
    n: vec3 = normalize(tt_Normal) * (0.0 - 1.0)
    day: float = max(dot(n, sun), 0.0) * lit
    # The dark side still gets some light bounced by the planet.
    bounce: float = max(dot(n, normalize(tt_lightPosition(2) - tt_ViewPos)), 0.0)
    c: vec3 = vec3(0.90, 0.88, 0.92) * day + vec3(0.16, 0.09, 0.06) * bounce + vec3(0.03, 0.03, 0.05)
    return (vec4(c.x, c.y, c.z, 1.0), vec4(c.x, c.y, c.z, 1.0), 0)
"""
)

RING_SRC = (
    """
def rings(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    sun: vec3 = tt_lightDirection(0)
"""
    + shadow("lit", PLANET, PLANET_RADIUS),
    """
    p@: vec2 = (tt_TexCoord@ - vec2(0.5, 0.5)) * 2.0
    r@: float = length(p@)
"""
    + density("d@", "r@")
    + """
    c@: vec3 = (vec3(0.62, 0.46, 0.34) + vec3(0.33, 0.44, 0.50) * d@) * (0.05 + 0.90 * lit)
    # Ice glitter: a few grains flash as they tumble.
    h@: float = fract(sin(dot(floor(p@ * 90.0), vec2(12.9898, 78.233))) * 43758.547)
    if h@ > 0.97 and sin(tt_Time * 3.0 + h@ * 7000.0) > 0.6:
        c@ = c@ + vec3(0.35, 0.40, 0.50) * lit
""",
    "vec4(c@.x, c@.y, c@.z, d@ * 0.9)",
)


class RingedPlanet(DualRenderingView):
    def __init__(self) -> None:
        super().__init__(transform_buffer_size=128)

    def initialize(self) -> None:
        self.camera.set_projectioninfo(
            fov_radians=glm.radians(75.0), dist_min=0.1, dist_max=200.0
        )
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        self.shader_ids: list[int] = []
        rock_mat = self.add_version(ROCK_SRC, "rock", "▀")

        self.sky = Prefab3D.latlong_uv_sphere(90.0, 10, 16)
        self.sky.triangles = [(a, c, b) for a, b, c in self.sky.triangles]  # inside out
        self.sky.uvmap = [(a, c, b) for a, b, c in self.sky.uvmap]
        self.sky.material_id = self.add_shader(SKY_SRC, "sky")
        self.rc.append_root(self.sky)

        self.planet = Prefab3D.latlong_uv_sphere(PLANET_RADIUS, 18, 32)
        self.planet.material_id = self.add_shader(PLANET_SRC, "planet", **PALETTE)
        self.rc.append_root(self.planet)

        self.moon = Prefab3D.latlong_uv_sphere(MOON_RADIUS, 6, 10)
        self.moon.material_id = rock_mat
        self.rc.append_root(self.moon)

        rng = Random(7)
        self.belts: list[TT3DNode] = []
        for radius in (4.5, 5.3, 6.4):
            belt = TT3DNode()
            for i in range(ROCKS_PER_BELT):
                rock = Prefab3D.latlong_uv_sphere(1.0, 3, 5)
                rock.material_id = rock_mat
                angle = (i + rng.random()) * 2 * pi / ROCKS_PER_BELT
                r = radius + rng.uniform(-0.3, 0.3)
                rock.local_transform = (
                    glm.translate(
                        glm.vec3(r * cos(angle), rng.gauss(0, 0.09), r * sin(angle))
                    )
                    * glm.rotate(rng.uniform(0, 6), glm.vec3(1, rng.random(), 0.5))
                    * glm.scale(glm.vec3(*(rng.uniform(0.03, 0.12) for _ in "xyz")))
                )
                belt.add_child(rock)
            self.belts.append(belt)
            self.rc.append_root(belt)

        # Back faces are culled: one quad to see the rings from below, one from above.
        ring_mat = self.add_shader(RING_SRC, "rings", blend_mode="alpha_blend")
        for side in (90.0, -90.0):
            rings = Prefab3D.unitary_square()
            rings.material_id = ring_mat
            rings.transparent = True
            rings.local_transform = (
                TILT
                * glm.rotate(glm.radians(side), glm.vec3(1, 0, 0))
                * glm.scale(glm.vec3(2 * RING_RADIUS))
                * glm.translate(glm.vec3(-0.5, -0.5, 0))
            )
            self.rc.append_root(rings)

    def add_shader(
        self, src: tuple[str, str, str], entry: str, blend_mode=None, **uniforms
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
        # The camera swings around the sunlit side, up to a thin crescent, breathes
        # in and out, and dives through the ring plane.
        angle, dist = 5.8 + 1.9 * sin(t * 0.06), 10.5 + 3.0 * cos(t * 0.17)
        eye = glm.vec3(dist * cos(angle), 3.2 * cos(t * 0.21), dist * sin(angle))
        self.camera.move_at(eye)
        self.camera.point_at(glm.vec3(0.0, 0.3 * sin(t * 0.3), 0.0))
        self.sky.set_local_transform(glm.translate(eye))

        self.planet.set_local_transform(
            TILT * glm.rotate(t * 0.15 - 4.7, glm.vec3(0, 1, 0))
        )
        # Inner belts turn faster, as Kepler asks.
        for belt, speed in zip(self.belts, (0.16, 0.12, 0.09)):
            belt.set_local_transform(TILT * glm.rotate(t * speed, glm.vec3(0, 1, 0)))
        # The orbit goes through the sun direction: one eclipse per turn.
        side = glm.normalize(glm.cross(SUN_DIR, glm.vec3(0, 1, 0)))
        orbit = t * 0.25 - 0.8
        moon_pos = (SUN_DIR * cos(orbit) + side * sin(orbit)) * 8.2
        self.moon.set_local_transform(glm.translate(moon_pos))

        # Only the sun shines; the other slots carry vectors to the shaders, that
        # the engine converts to view space for us.
        lights, dark, flat = self.rc.light_buffer, glm.vec3(0.0), (1.0, 0.0, 0.0)
        lights.set_directional(SUN, color=glm.vec3(1.05, 0.98, 0.90), direction=SUN_DIR)
        lights.set_directional(
            AXIS, color=dark, direction=(TILT * glm.vec4(0, 1, 0, 0)).xyz
        )
        lights.set_point(PLANET, color=dark, position=glm.vec3(0.0), attenuation=flat)
        lights.set_point(MOON, color=dark, position=moon_pos, attenuation=flat)

    def before_render_step(self) -> None:
        # Smooth gradients: the default 4 bits per channel shows color bands. Done
        # every frame because a resize replaces the drawing buffer.
        self.rc.drawing_buffer.set_bit_size_front(7, 7, 7)
        self.rc.drawing_buffer.set_bit_size_back(7, 7, 7)
        for shader_id in self.shader_ids:
            self.rc.material_buffer.set_shader_time(shader_id, self.time_since_start())

    def post_render_step(self) -> None:
        pass


class RingedPlanetApp(App):
    def compose(self) -> ComposeResult:
        yield Header()
        yield RingedPlanet()


if __name__ == "__main__":
    app = RingedPlanetApp()
    app._disable_tooltips = True
    app.run()
