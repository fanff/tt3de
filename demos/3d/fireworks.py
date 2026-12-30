# -*- coding: utf-8 -*-
"""Fireworks: launch rockets over a night skyline with the mouse.

- **click**: a rocket climbs to the spot under the cursor and bursts there;
- **space**: a salvo of three;
- left alone, the show goes on by itself.

Each burst is a set of glyph points (``*`` then ``+`` then ``.`` as it fades,
swapped with ``set_material_id``) and one ``LightBuffer`` point light: it lights
the sides of the towers that face it and leaves a streak on the water. The path
of every spark is a function of its age, so there is no particle state to keep.

Three TTSL shaders at two samples per cell (``▀``): ``sky``, ``tower`` (hashed
windows on plain cubes) and ``water``. No asset.

Press ``m`` (or click the overlay) to compare with single rendering: one sample
per cell and the ``█`` glyph. Both versions come from the same shader source.

Run:
    uv run python demos/3d/fireworks.py
"""

from math import cos, exp, pi, sin, sqrt

from pyglm import glm
from textual import events
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.prefab3d import Prefab3D
from tt3de.textual.rendering_switch import DualRenderingView
from tt3de.tt3de import find_glyph_indices_py, materials  # type: ignore[reportMissingImports]
from tt3de.tt_3dnodes import TT3DPoint
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

DEMO_TAGS = (
    "scene",
    "interactive",
    "ttsl",
    "glyphs",
    "half-block",
    "lights",
    "transparency",
)

# Burst colors: gold, pink, cyan, green, violet.
COLORS = [(1, 0.8, 0.3), (1, 0.3, 0.6), (0.3, 0.9, 1), (0.5, 1, 0.4), (0.7, 0.5, 1)]
FADE = (("*", 1.0, 0.45), ("+", 0.8, 1.1), (".", 0.5, 2.0))  # glyph, shade, until age
SLOTS, SPARKS = 4, 40  # bursts alive at the same time, sparks in each
RISE, LIFE = 0.7, FADE[-1][2]  # seconds a rocket climbs, then seconds a burst lasts
BURST_Z = 9.0  # every burst happens in this plane, between the water and the towers
PAUSE = 1.2  # seconds without a launch before the show fires one by itself
OVERLAY = ("alpha_blend", "replace_from_shader")  # blend mode, glyph policy
HIDDEN = glm.translate(glm.vec3(0, 0, -50))  # behind the camera
# Velocities of the sparks: a golden-angle spiral covers the sphere evenly, and
# every spark has its own speed, so the ball is not hollow.
DIRS = [
    glm.vec3(cos(j * 2.4) * sqrt(1 - y * y), y, sin(j * 2.4) * sqrt(1 - y * y))
    * (0.45 + 0.55 * ((j * 0.618034) % 1.0))
    for j, y in ((j, 1 - (2 * j + 1) / SPARKS) for j in range(SPARKS))
]


def unroll(body: str, count: int) -> str:
    """Repeat shader lines ``count`` times, replacing ``@`` with the index."""
    return "".join(body.replace("@", str(i)) for i in range(count))


def shader_source(src: tuple[str, str], samples: int) -> str:
    """TTSL source of a ``(head, body)`` shader taking 1 or 2 samples per cell.

    The head runs once per cell and the body once per sample: 0 is the upper half
    of the cell, 1 the lower. With one sample, both colors of the cell are the same.
    """
    head, body = src
    a, b = "rgb0", f"rgb{samples - 1}"
    return (
        f"{head}{unroll(body, samples)}    return (vec4({a}.x, {a}.y, {a}.z, 1.0),"
        f" vec4({b}.x, {b}.y, {b}.z, 1.0), 0)\n"
    )


SKY_SRC = (
    "def sky(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:",
    """
    uv@: vec2 = tt_TexCoord@
    low@: float = 1.0 - clamp(uv@.y * 1.6, 0.0, 1.0)
    rgb@: vec3 = vec3(0.01, 0.01, 0.05) + vec3(0.16, 0.06, 0.20) * (low@ * low@)
    # One hashed star per tile, twinkling.
    h@: float = fract(sin(dot(floor(vec2(uv@.x * 1400.0, uv@.y * 520.0)), vec2(12.9898, 78.233))) * 43758.547)
    if h@ > 0.993:
        rgb@ = rgb@ + vec3(0.4, 0.45, 0.6) * (1.0 + sin(tt_Time * 2.0 + h@ * 9000.0))
""",
)

TOWER_SRC = (
    """
def tower(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    n: vec3 = -normalize(tt_Normal)
    lit: vec3 = vec3(0.02, 0.025, 0.06)
"""
    + unroll(
        """
    to@: vec3 = tt_lightPosition(@) - tt_ViewPos
    lit = lit + tt_lightColor(@) * ((0.1 + max(dot(n, normalize(to@)), 0.0)) / (1.0 + 0.03 * dot(to@, to@)))
""",
        SLOTS,
    ),
    """
    # A grid of windows: a hash decides which ones are lit.
    w@: vec2 = vec2(tt_TexCoord@.x * u_grid.x, tt_TexCoord@.y * u_grid.y)
    h@: float = fract(sin(dot(floor(w@), vec2(12.9898, 78.233)) + u_grid.x) * 43758.547)
    f@: vec2 = abs(fract(w@) - vec2(0.5, 0.5))
    rgb@: vec3 = lit * 0.6
    if h@ > 0.55 and max(f@.x, f@.y) < 0.3:
        rgb@ = vec3(1.0, 0.75, 0.35) * (h@ - 0.3) + lit * 0.3
""",
)

WATER_SRC = (
    """
def water(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    glow: vec3 = vec3(0.0, 0.0, 0.0)
"""
    + unroll(
        """
    # A burst is mirrored as a streak: only the sideways distance to it counts.
    at@: vec3 = tt_lightPosition(@) - tt_ViewPos
    glow = glow + tt_lightColor(@) * (1.0 / (1.0 + 0.5 * at@.x * at@.x))
""",
        SLOTS,
    ),
    """
    uv@: vec2 = tt_TexCoord@
    r@: float = 0.5 + 0.5 * sin(uv@.y * 140.0 + tt_Time * 2.0 + 3.0 * sin(uv@.x * 60.0 + tt_Time))
    rgb@: vec3 = vec3(0.01, 0.02, 0.06) + vec3(0.07, 0.03, 0.10) * uv@.y + glow * (r@ * r@ * 0.5)
""",
)


class Fireworks(DualRenderingView):
    def __init__(self) -> None:
        # About 190 nodes (sparks, rockets, towers): more than the default 64 transforms.
        super().__init__(transform_buffer_size=256, geometry_buffer_size=256)

    def initialize(self) -> None:
        self.camera.set_projectioninfo(
            fov_radians=glm.radians(70.0), dist_min=0.2, dist_max=200.0
        )
        self.camera.move_at(glm.vec3(0.0, 4.0, -9.0))
        self.camera.point_at(glm.vec3(0.0, 6.0, 10.0))
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        self.shader_ids: list[int] = []
        square, point = Prefab3D.unitary_square, Prefab3D.unitary_Point

        sky = glm.translate(glm.vec3(-90, -5, 45)) * glm.scale(glm.vec3(180, 75, 1))
        self.add(square(), self.add_shader(SKY_SRC, "sky"), sky)
        water = (
            glm.translate(glm.vec3(-30, 0, -8))
            * glm.rotate(pi / 2, glm.vec3(1, 0, 0))
            * glm.scale(glm.vec3(60, 21, 1))
        )
        self.add(square(), self.add_shader(WATER_SRC, "water"), water)
        # Three window grids; each tower takes the one that fits its height.
        grids = [
            self.add_shader(TOWER_SRC, "tower", u_grid=glm.vec2(3 + g, 4 + 4 * g))
            for g in range(3)
        ]
        for i in range(15):
            tall = (i * 0.618034) % 1.0  # golden-ratio steps: no random state
            size = glm.vec3(2.0 + (i * 0.37) % 1.0, 2.5 + 6.5 * tall, 2.0)
            center = glm.vec3(i * 2.7 - 19.0, size.y / 2, 14.0 + 3.0 * (i * 0.75 % 1.0))
            place = glm.translate(center) * glm.scale(size)
            self.add(Prefab3D.unitary_cube(), grids[min(2, int(tall * 3))], place)

        # One material per color and fading step, then the pools of glyph points.
        self.spark_mats = [
            [self.glyph_material(g, [c * shade for c in color]) for g, shade, _ in FADE]
            for color in COLORS
        ]
        self.sparks = [
            [self.add(point(), self.spark_mats[0][0]) for _ in range(SPARKS)]
            for _ in range(SLOTS)
        ]
        rocket_mat = self.glyph_material("•", (1.0, 0.9, 0.7))
        self.rockets = [self.add(point(), rocket_mat) for _ in range(SLOTS)]
        self.aim_mark = self.add(point(), self.glyph_material("+", (0.5, 0.5, 0.6)))
        # A slot holds (launch time, burst position, color index, fading step shown).
        self.bursts: list[tuple[float, glm.vec3, int, int] | None] = [None] * SLOTS
        self.shots = 0
        self.last_shot = -PAUSE

    def add(self, shape, mat_id: int, transform=HIDDEN):
        shape.material_id = mat_id
        shape.transparent = isinstance(shape, TT3DPoint)  # glyphs go over the scene
        shape.local_transform = transform
        self.rc.append_root(shape)
        return shape

    def glyph_material(self, glyph: str, color) -> int:
        """Colored glyph drawn over the scene: the cell keeps its background color."""
        rgba = (*(int(c * 255) for c in color), 255)
        index = find_glyph_indices_py(glyph)
        # Write the front color and the glyph only (front, back, glyph = True, False, True).
        cell = materials.StaticColorPy(
            True, False, True, rgba, (0, 0, 0, 0), index, *OVERLAY
        )
        return self.rc.material_buffer.add_static_color(cell)

    def add_shader(self, src: tuple[str, str], entry: str, **uniforms) -> int:
        """Add the double and the single version of a shader; returns the double id."""
        return self.add_rendering_pair(
            self.add_version(shader_source(src, 2), entry, "▀", uniforms),
            self.add_version(shader_source(src, 1), entry, "█", uniforms),
        )

    def add_version(self, src: str, entry: str, glyph: str, uniforms: dict) -> int:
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
        )
        self.shader_ids.append(self.rc.material_buffer.add_shader(shader))
        return self.shader_ids[-1]

    def aim(self, x: float, y: float) -> glm.vec3:
        """Point of the burst plane under a cell of the view."""
        # Center of the cell in clip space (-1..1, y up), then a ray through it.
        clip_x = (x + 0.5) / max(self.size.width, 1) * 2.0 - 1.0
        clip_y = 1.0 - (y + 0.5) / max(self.size.height, 1) * 2.0
        camera = self.camera
        to_world = glm.inverse(camera.perspective_matrix * camera.view_matrix_3D())
        near = to_world * glm.vec4(clip_x, clip_y, 0.0, 1.0)
        far = to_world * glm.vec4(clip_x, clip_y, 1.0, 1.0)
        origin = glm.vec3(near) / near.w
        ray = glm.vec3(far) / far.w - origin
        hit = origin + ray * ((BURST_Z - origin.z) / ray.z)
        return glm.vec3(
            min(13.0, max(-13.0, hit.x)), min(12.0, max(2.5, hit.y)), BURST_Z
        )

    def launch(self, spot: glm.vec3 | None = None, delay: float = 0.0) -> None:
        """Send a rocket to ``spot``, or to a spot picked from the shot number."""
        n, now = self.shots, self.time_since_start()
        if spot is None:
            height = 5.0 + 4.0 * ((n * 0.618034) % 1.0)
            spot = glm.vec3(11.0 * sin(n * 2.4), height, BURST_Z)
        self.clear(n % SLOTS)  # the oldest burst gives its place
        self.bursts[n % SLOTS] = (now + delay, spot, n % len(COLORS), -1)
        self.shots, self.last_shot = n + 1, now

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseMove):
            self.aim_mark.set_local_transform(glm.translate(self.aim(event.x, event.y)))
        elif isinstance(event, events.MouseDown):
            self.launch(self.aim(event.x, event.y))
        elif isinstance(event, events.Key) and event.key == "space":
            for k in range(3):
                self.launch(delay=k * 0.25)

    def update_step(self, delta_time: float) -> None:
        t = self.time_since_start()
        if t - self.last_shot > PAUSE:
            self.launch()
        for slot, burst in enumerate(self.bursts):
            glow, rocket, center = glm.vec3(0), HIDDEN, glm.vec3(0, 0, -50)
            if burst is not None:
                start, center, color, _ = burst
                age = t - start - RISE
                if age < 0.0:  # still climbing, straight up from the water
                    height = center.y * max(0.0, 1.0 + age / RISE)
                    rocket = glm.translate(glm.vec3(center.x, height, BURST_Z))
                elif age < LIFE:
                    glow = glm.vec3(COLORS[color]) * (2.5 * exp(-2.0 * age))
                    self.spread(slot, burst, age)
                else:
                    self.clear(slot)
            self.rockets[slot].set_local_transform(rocket)
            self.rc.light_buffer.set_point(
                slot, color=glow, position=center, attenuation=(1.0, 0.0, 0.03)
            )

    def spread(self, slot: int, burst, age: float) -> None:
        """Place the sparks of a burst: a ball that slows down, then sinks."""
        start, center, color, shown = burst
        step = next(i for i, fade in enumerate(FADE) if age < fade[2])
        if step != shown:  # the sparks change glyph and shade as they fade
            for spark in self.sparks[slot]:
                spark.set_material_id(self.spark_mats[color][step])
            self.bursts[slot] = (start, center, color, step)
        radius = 3.6 * (1.0 - exp(-3.0 * age))
        sink = center - glm.vec3(0.0, 0.5 * age * age, 0.0)
        for spark, direction in zip(self.sparks[slot], DIRS):
            spark.set_local_transform(glm.translate(sink + direction * radius))

    def clear(self, slot: int) -> None:
        for spark in self.sparks[slot]:
            spark.set_local_transform(HIDDEN)
        self.bursts[slot] = None

    def before_render_step(self) -> None:
        # 5 bits per channel: smoother night gradient than the default 4.
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(5, 5, 5)
        self.rc.drawing_buffer.set_bit_size_back(5, 5, 5)
        for shader_id in self.shader_ids:
            self.rc.material_buffer.set_shader_time(shader_id, self.time_since_start())

    def post_render_step(self) -> None:
        pass


class FireworksApp(App):
    TITLE = "tt3de fireworks"
    SUB_TITLE = "click: launch a rocket there · space: salvo"

    def compose(self) -> ComposeResult:
        yield Header()
        yield Fireworks()


if __name__ == "__main__":
    app = FireworksApp()
    app._disable_tooltips = True
    app.run()
