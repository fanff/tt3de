# -*- coding: utf-8 -*-
"""Fireworks over a city, mirrored in the water (2D scene, no asset).

- one TTSL backdrop: night sky, stars, a skyline with lit windows, and the same
  skyline folded over the waterline as a rippling reflection;
- each firework is one ``TT2DPoints`` node: collapsed to a single point it is the
  rising rocket (with a ``TT2DLines`` trail), then its transform scales it up into
  the burst; four burst shapes, and a finale of eight every 20 seconds;
- each firework has its own material and uses ``tt_Time`` as its **age**: the
  shader fades the color and picks the glyph (``*`` then ``+`` then ``.``);
- an additive glow disc (``TT2DPolygon``, transparent pass) lights the sky around
  a fresh burst, and the same disc, flattened, shines on the water under it;
- the finale shares one wide warm flash over the whole sky.

Run:
    uv run python demos/2d/fireworks.py
"""

from math import cos, exp, sin, sqrt, tau

from pyglm import glm
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.points import Point2D, Point3D
from tt3de.textual_standalone import TT3DViewStandAlone
from tt3de.tt3de import find_glyph_indices_py, materials  # type: ignore[reportMissingImports]
from tt3de.tt_2dnodes import TT2DLines, TT2DPoints, TT2DPolygon, TT2DUnitSquare
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

DEMO_TAGS = ("scene", "ttsl", "glyphs", "half-block", "transparency")

COLORS = [
    (1, 0.3, 0.2),
    (0.3, 0.7, 1),
    (1, 0.8, 0.2),
    (0.4, 1, 0.5),
    (1, 0.4, 0.9),
    (0.7, 0.5, 1),
]
RISE, SPARKS = 1.2, 40  # seconds a rocket climbs, and sparks per burst
# (seconds between two launches, time offset, 1.0 for the bigger finale bursts):
# six fireworks take turns all the time, eight more go off together every 20 s.
SCHEDULE = [(5.0, i * 1.14, 0.0) for i in range(6)]
FIRST_GRAND = len(SCHEDULE)
SCHEDULE += [(20.0, 9.0 + i * 0.2, 1.0) for i in range(8)]
# Burst shapes: (angle, distance from the center) of spark i.
TURN = tau / SPARKS
SHAPES = [
    lambda i: (i * 0.48 + i % 3, (1.0, 0.7, 0.4)[i % 3] * (0.9 + 0.1 * sin(i * 7.0))),
    lambda i: (i * TURN, 1.0 if i % 5 else 0.25),  # ring
    lambda i: (i * 0.42, sqrt((i + 1) / SPARKS)),  # spiral
    lambda i: (i * TURN, 0.4 + 0.6 * abs(cos(2.5 * i * TURN))),  # five-pointed star
]
WATERLINE = -0.22  # the backdrop puts it at 28% of its height
# Depth: a larger z is further away, and it must stay between 0 and 1.
BEHIND = glm.translate(glm.vec3(0.0, 0.0, 0.9))
OUT = "    return (vec4(rgb0.x, rgb0.y, rgb0.z, 1.0), vec4(rgb1.x, rgb1.y, rgb1.z, 1.0), 0)\n"

BACKDROP_SRC = (
    """
def backdrop(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    seed: vec2 = vec2(12.9898, 78.233)
    night: vec3 = vec3(0.02, 0.02, 0.07)
    dusk: vec3 = vec3(0.16, 0.07, 0.20)
    # Once per cell: the ripple below the waterline, the building of this column
    # (hashed height), and maybe a star.
    x: float = tt_TexCoord0.x
    if tt_TexCoord0.y < 0.28:
        x = x + 0.0015 * sin(tt_TexCoord0.y * 500.0 + tt_Time * 3.0)
    column: float = floor(x * 110.0)
    tall: float = fract(column * fract(column * 0.3183))  # cheap hash, no sin
    roof: float = 0.03 + 0.16 * tall * tall
    cell: float = dot(floor(vec2(x * 900.0, tt_TexCoord0.y * 100.0)), seed)
    star: float = fract(cell * fract(cell * 0.3183))
"""
    + "".join(
        """
    # Height above the waterline; below it, the same picture upside down and dimmed.
    y@: float = tt_TexCoord@.y - 0.28
    dim@: float = 1.0
    if y@ < 0.0:
        y@ = y@ * -1.6
        dim@ = 0.6 + 0.2 * sin(y@ * 260.0 - tt_Time * 2.0)
    rgb@: vec3 = night + dusk * clamp(1.0 - y@ * 6.0, 0.0, 1.0)
    if y@ < roof:
        rgb@ = vec3(0.03, 0.03, 0.06)
        lit@: float = fract(sin(dot(floor(vec2(x * 440.0, y@ * 90.0)), seed)) * 43758.547)
        if lit@ > 0.72:
            rgb@ = vec3(0.9, 0.7, 0.3) * lit@
    rgb@ = rgb@ * dim@
""".replace("@", half)
        for half in "01"
    )
    + """
    if star > 0.992 and y0 > roof:
        rgb0 = rgb0 + vec3(0.5, 0.55, 0.7) * dim0
"""
    + OUT
)

# tt_Time is the age of the firework: 0 while the rocket climbs, then seconds since the burst.
SPARK_SRC = """
def spark(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    fade: float = clamp(1.0 - tt_Time / 3.8, 0.0, 1.0)
    heat: float = clamp(1.0 - tt_Time * 1.2, 0.0, 1.0)
    flicker: float = 0.75 + 0.25 * fract(sin(dot(tt_FragCoord, vec2(12.9898, 78.233)) + tt_Time * 5.0) * 43758.547)
    rgb: vec3 = (u_color + (vec3(1.0, 1.0, 0.9) - u_color) * heat) * ((0.6 + 0.4 * fade) * flicker)
    front: vec4 = vec4(rgb.x, rgb.y, rgb.z, 1.0)
    # The cell behind a spark is plain night sky; the glow is then added over it.
    sky: vec4 = vec4(0.02, 0.02, 0.07, 1.0)
    if fade > 0.55:
        return (front, sky, u_big)
    if fade > 0.2:
        return (front, sky, u_mid)
    return (front, sky, u_small)
"""

# tt_Time is the age again; one sample per cell is enough for a soft glow.
GLOW_SRC = """
def glow(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    flash: float = clamp(1.0 - tt_Time, 0.0, 1.0)
    d: float = clamp(1.0 - length(tt_TexCoord0 - vec2(0.5, 0.5)) * 2.0, 0.0, 1.0)
    rgb: vec3 = u_color * (d * d * flash)
    c: vec4 = vec4(rgb.x, rgb.y, rgb.z, 1.0)
    return (c, c, 0)
"""


def place(x: float, y: float, z: float, width: float, height: float) -> glm.mat4:
    return glm.translate(glm.vec3(x, y, z)) * glm.scale(glm.vec3(width, height, 1.0))


def disc(material_id: int) -> TT2DPolygon:
    """Disc of diameter 1 with UV 0..1: a glow that leaves no square corners."""
    rim = [
        Point3D(cos(i * tau / 12) / 2, sin(i * tau / 12) / 2, 0.0) for i in range(13)
    ]
    uv = [Point2D(p.x + 0.5, p.y + 0.5) for p in rim]
    return TT2DPolygon(
        point_list=[Point3D(0.0, 0.0, 0.0), *rim],
        triangles=[(0, i + 1, i + 2) for i in range(12)],
        uvmap=[(Point2D(0.5, 0.5), uv[i], uv[i + 1]) for i in range(12)],
        material_id=material_id,
    )


class Fireworks(TT3DViewStandAlone):
    def initialize(self) -> None:
        self.camera.set_zoom_2D(2.0)  # the unit square takes the whole height
        mats = self.rc.material_buffer
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        mats.add_static((0, 0, 0), (0, 0, 0), 0)
        glyphs = {
            f"u_{k}": find_glyph_indices_py(g)
            for k, g in (("big", "*"), ("mid", "+"), ("small", "."))
        }
        look = {"u_color": glm.vec3}
        spark = all_passes_compilation(
            SPARK_SRC,
            "spark",
            {GLOBAL_VAR_TT_TIME: float, **look, **dict.fromkeys(glyphs, int)},
        )
        glow = all_passes_compilation(
            GLOW_SRC, "glow", {GLOBAL_VAR_TT_TIME: float, **look}
        )
        backdrop = all_passes_compilation(
            BACKDROP_SRC, "backdrop", {GLOBAL_VAR_TT_TIME: float}
        )

        self.backdrop_mat = self.material(backdrop, "▀")
        self.rc.append_root(
            TT2DUnitSquare(
                transform=BEHIND * glm.scale(glm.vec3(4, 1, 1)),
                material_id=self.backdrop_mat,
                centered=True,
            )
        )

        trail_mat = mats.add_static(
            (255, 190, 90), (5, 5, 18), find_glyph_indices_py("|")
        )
        self.shows = []  # (schedule, sparks, trail, halo, halo on the water, materials)
        for k, schedule in enumerate(SCHEDULE):
            look = {"u_color": glm.vec3(COLORS[k % len(COLORS)])}
            spark_mat = self.material(spark, "*", **look, **glyphs)
            # The finale shares one warm flash over the whole sky instead of eight glows.
            if schedule[2]:
                look = {"u_color": glm.vec3(0.9, 0.75, 0.55)}
            glow_mat = self.material(glow, "▀", "additive", **look)
            points = []
            for i in range(SPARKS):
                angle, reach = SHAPES[k % len(SHAPES)](i)
                points.append(Point3D(cos(angle) * reach, sin(angle) * reach, 0.0))
            tail = [Point3D(0.0, 0.0, 0.0), Point3D(0.0, -1.0, 0.0)]
            nodes = [
                TT2DPoints(point_list=points, material_id=spark_mat),
                TT2DLines(point_list=tail, material_id=trail_mat),
                disc(glow_mat),
                disc(glow_mat),
            ]
            for node in nodes:
                # Sparks and trails are opaque; glows are nearer and added over them
                # in the second pass.
                node.transparent = isinstance(node, TT2DPolygon)
                self.rc.append_root(node)
            self.shows.append((schedule, *nodes, spark_mat, glow_mat))

    def material(
        self, compiled, glyph: str, blend_mode="alpha_blend", **uniforms
    ) -> int:
        bytecode, template = compiled
        regs = template.fork()
        for name, value in uniforms.items():
            regs.set_variable(name, value)
        shader = materials.ShaderPy(
            bytecode,
            default_glyph=find_glyph_indices_py(glyph),
            time_f32_reg=regs.var_name_to_registers[GLOBAL_VAR_TT_TIME][1],
            register_seed=regs.get_register_list(),
            ssa_json=regs.ssa_json(),
            blend_mode=blend_mode,
            glyph_policy="replace_from_shader" if glyph == "*" else "preserve_existing",
        )
        return self.rc.material_buffer.add_shader(shader)

    def update_step(self, delta_time: float) -> None:
        t = self.time_since_start()
        mats = self.rc.material_buffer
        mats.set_shader_time(self.backdrop_mat, t)
        for k, show in enumerate(self.shows):
            (period, offset, grand), sparks, trail, halo, shine, spark_mat, glow_mat = (
                show
            )
            launch, clock = divmod(t + offset, period)
            age = clock - RISE
            # Golden-ratio steps: a new place for every launch, without random state.
            x = ((k * 0.618 + launch * 0.381) % 1.0 - 0.5) * 1.6
            top = WATERLINE + 0.45 + 0.22 * ((k * 0.37 + launch * 0.618) % 1.0)
            near = 0.01 * k  # one depth per firework: overlapping ones do not fight
            if age < 0.0:
                # Rocket: every spark on the same point, climbing and slowing down,
                # with a short trail of fire under it.
                y, size = WATERLINE + (top - WATERLINE) * (1.0 - (age / RISE) ** 2), 0.0
                trail.set_local_transform(
                    place(x, y, 0.5 + near, 1.0, min(0.09, -age * 0.2))
                )
            else:
                # Burst: fast at first, then it hangs and sinks. Burnt out: off screen.
                y = top - 0.009 * age * age if age < 3.6 else 9.0
                size = (0.13 + 0.04 * (k % 3) + 0.05 * grand) * (1.0 - exp(-3.0 * age))
                trail.set_local_transform(place(x, 9.0, 0.5, 1.0, 1.0))
            sparks.set_local_transform(place(x, y, 0.5 + near, size, size))
            # The glow lasts one second; after that its discs are shrunk to nothing,
            # as every cell they cover costs shading time even when they add no light.
            # Where glows overlap only the nearest is drawn (one transparent layer per
            # cell), so the freshest one is the nearest, and the finale flash beats all.
            lit = 1.0 if 0.0 < age < 1.0 else 0.0
            wide, high, depth = 0.65 * lit, 0.65 * lit, 0.1 + 0.1 * lit * age
            if grand:
                x, top, depth = 0.0, WATERLINE + 0.55, 0.05
                wide, high = (3.0 * lit, lit) if k == FIRST_GRAND else (0.0, 0.0)
            halo.set_local_transform(place(x, top, depth, wide, high))
            shine.set_local_transform(
                place(x, WATERLINE - 0.1, depth + 0.2, 2.0 * wide, 0.3 * high)
            )
            mats.set_shader_time(spark_mat, max(age, 0.0))
            mats.set_shader_time(glow_mat, age)

    def before_render_step(self) -> None:
        # 7 bits per channel for smooth glows. Done every frame as a resize
        # replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(7, 7, 7)
        self.rc.drawing_buffer.set_bit_size_back(7, 7, 7)

    def post_render_step(self) -> None:
        pass


class FireworksApp(App):
    def compose(self) -> ComposeResult:
        yield Header()
        yield Fireworks()


if __name__ == "__main__":
    app = FireworksApp()
    app._disable_tooltips = True
    app.run()
