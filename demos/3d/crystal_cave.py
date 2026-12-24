# -*- coding: utf-8 -*-
"""Crystal cave: guide a wisp of light through the dark with the mouse.

The cave is black until something lights it. Everything is procedural:

- **move the mouse**: the wisp flies to the floor or the wall under the cursor
  (the cursor is unprojected with the camera matrices);
- **click**: the wisp leaves an ember behind, a colored ``LightBuffer`` point
  light (the three most recent stay);
- **scroll**: the wisp flies higher or lower; **c**: blow the embers out.

Left alone for a few seconds, the wisp wanders by itself.

Two TTSL shaders at two samples per cell (``▀``): ``rock`` (hashed stone with
glinting flecks) and ``crystal`` (hexagonal spikes made from
``Prefab3D.unitary_circle``, with a specular highlight and an inner glow).

Press ``m`` (or click the overlay) to compare with single rendering: one sample
per cell and the ``█`` glyph. Both versions come from the same shader source.

Run:
    uv run python demos/3d/crystal_cave.py
"""

from math import cos, pi, sin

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

WISP = (0.75, 0.85, 1.0)
EMBERS = [(1.0, 0.55, 0.15), (1.0, 0.2, 0.7), (0.2, 1.0, 0.6)]  # amber, pink, green
TINTS = [(0.35, 0.75, 1.0), (0.8, 0.4, 1.0), (0.4, 1.0, 0.75), (1.0, 0.5, 0.7)]
LIGHTS = 1 + len(EMBERS)  # slot 0 is the wisp
HALF_W, WALL_Z = 11.0, 9.0  # the floor spans x in [-HALF_W, HALF_W], up to the wall
OVERLAY = ("alpha_blend", "replace_from_shader")  # blend mode, glyph policy
IDLE = 4.0  # seconds without mouse before the wisp wanders by itself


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


ROCK_SRC = (
    """
def rock(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    n: vec3 = -normalize(tt_Normal)
    lit: vec3 = vec3(0.010, 0.014, 0.030)
"""
    + unroll(
        """
    to@: vec3 = tt_lightPosition(@) - tt_ViewPos
    lit = lit + tt_lightColor(@) * (max(dot(n, normalize(to@)), 0.0) / (1.0 + 0.3 * dot(to@, to@)))
""",
        LIGHTS,
    ),
    """
    # Rough stone: one hashed grey per small tile; a few tiles are glinting flecks.
    h@: float = fract(sin(dot(floor(vec2(tt_TexCoord@.x * 88.0, tt_TexCoord@.y * 60.0)), vec2(12.9898, 78.233))) * 43758.547)
    rgb@: vec3 = lit * (0.7 + 0.3 * h@)
    if h@ > 0.97:
        rgb@ = rgb@ * (2.2 + 1.2 * sin(tt_Time * 3.0 + h@ * 900.0))
""",
)

CRYSTAL_SRC = (
    """
def crystal(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    n: vec3 = -normalize(tt_Normal)
    eye: vec3 = -normalize(tt_ViewPos)
    lit: vec3 = vec3(0.0, 0.0, 0.0)
    shine: vec3 = vec3(0.0, 0.0, 0.0)
"""
    + unroll(
        """
    to@: vec3 = tt_lightPosition(@) - tt_ViewPos
    dir@: vec3 = normalize(to@)
    near@: float = 1.0 / (1.0 + 0.3 * dot(to@, to@))
    # Half vector highlight, to the power 8.
    s@: float = max(dot(n, normalize(dir@ + eye)), 0.0)
    s@ = s@ * s@
    s@ = s@ * s@
    # The 0.2 lets some light through the facets turned away from it.
    lit = lit + tt_lightColor(@) * ((0.2 + 0.6 * max(dot(n, dir@), 0.0)) * near@)
    shine = shine + tt_lightColor(@) * (s@ * s@ * near@)
""",
        LIGHTS,
    ),
    """
    # 0 at the tip of the spike, 1 at its foot: the glow breathes from the tip.
    r@: float = length(tt_TexCoord@ - vec2(0.5, 0.5)) * 2.0
    g@: float = (0.10 + 0.07 * sin(tt_Time * 1.3 + u_phase)) * (1.2 - r@)
    rgb@: vec3 = vec3(u_tint.x * (lit.x + g@), u_tint.y * (lit.y + g@), u_tint.z * (lit.z + g@)) + shine
""",
)


class CrystalCave(DualRenderingView):
    def initialize(self) -> None:
        self.camera.set_projectioninfo(
            fov_radians=glm.radians(70.0), dist_min=0.2, dist_max=100.0
        )
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        self.shader_ids: list[int] = []
        square, point = Prefab3D.unitary_square, Prefab3D.unitary_Point

        rock = self.add_shader(ROCK_SRC, "rock")
        size = glm.scale(glm.vec3(HALF_W * 2, WALL_Z + 6, 1))
        lay_flat = glm.rotate(pi / 2, glm.vec3(1, 0, 0)) * size
        self.add(square(), rock, glm.vec3(-HALF_W, 0, -6), lay_flat)  # floor
        self.add(square(), rock, glm.vec3(-HALF_W, 0, WALL_Z), size)  # back wall

        gems = [
            self.add_shader(CRYSTAL_SRC, "crystal", u_tint=glm.vec3(c), u_phase=i * 1.7)
            for i, c in enumerate(TINTS)
        ]
        for i in range(8):  # clusters, spread with golden-ratio steps (no random state)
            a, b = (i * 0.618034) % 1.0, (i * 0.754878) % 1.0
            foot = glm.vec3((a - 0.5) * 17.0, 0.0, 1.0 + b * 7.0)
            for k in range(3):  # one tall spike and two smaller leaning ones
                axis = glm.vec3(sin(i + k * 2.1), 0, cos(i * 2.0 + k))
                size = glm.vec3(1.1, 2.0 + 2.0 * a, 1.1) / (1.0 + 0.5 * k)
                lean = glm.rotate(k * 0.5, axis) * glm.scale(size)
                self.add(self.spike(), gems[(i + k) % len(gems)], foot, lean)

        # Glyph points: the wisp, its trail, and one ember per extra light.
        self.wisp = self.add(point(), self.glyph_material("○", WISP))
        dim = [self.glyph_material(g, (0.45, 0.6, 0.9)) for g in "*+.."]
        self.trail = [self.add(point(), m) for m in dim]
        self.embers = [self.add(point(), self.glyph_material("*", c)) for c in EMBERS]
        # Where each ember burns, or None when it is out. One is lit at the start.
        self.ember_pos: list[glm.vec3 | None] = [glm.vec3(-1.0, 1.2, 5.0), None, None]
        self.next_ember = 1
        self.mouse: tuple[float, float] | None = None  # cursor, in clip space
        self.last_move = -IDLE
        self.hover = 1.0  # distance kept from the floor and from the wall
        self.pos = glm.vec3(0.0, self.hover, 3.0)
        self.path = [glm.vec3(self.pos)] * 13  # past positions, for the trail

    def spike(self):
        """Hexagonal spike, foot on y=0, tip at y=1: a disc with its center pulled up."""
        cone = Prefab3D.unitary_circle(6)
        for p in cone.vertex_list:
            p.y, p.z = (1.0 if p.x == 0.0 and p.y == 0.0 else 0.0), p.y
        return cone

    def add(self, shape, mat_id: int, at=glm.vec3(0), transform=glm.mat4(1.0)):
        shape.material_id = mat_id
        shape.transparent = isinstance(shape, TT3DPoint)  # glyphs go over the scene
        shape.local_transform = glm.translate(at) * transform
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

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseMove):
            # Center of the cell under the cursor, in clip space (-1..1, y up).
            x = (event.x + 0.5) / max(self.size.width, 1) * 2.0 - 1.0
            y = 1.0 - (event.y + 0.5) / max(self.size.height, 1) * 2.0
            self.mouse, self.last_move = (x, y), self.time_since_start()
        elif isinstance(event, events.MouseDown):
            self.ember_pos[self.next_ember] = glm.vec3(self.pos)
            self.next_ember = (self.next_ember + 1) % len(EMBERS)
        elif isinstance(event, events.MouseScrollUp):
            self.hover = min(4.0, self.hover + 0.25)
        elif isinstance(event, events.MouseScrollDown):
            self.hover = max(0.4, self.hover - 0.25)
        elif isinstance(event, events.Key) and event.key == "c":
            self.ember_pos = [None] * len(EMBERS)

    def target(self, t: float) -> glm.vec3:
        """Where the wisp wants to be: under the cursor, or wandering when idle."""
        if self.mouse is None or t - self.last_move > IDLE:
            height = self.hover + 0.4 * sin(t * 1.1)
            return glm.vec3(7.5 * sin(t * 0.45), height, 4.0 + 3.5 * sin(t * 0.7 + 1.0))
        # Unproject the cursor on the near and far planes: that gives a ray.
        camera = self.camera
        to_world = glm.inverse(camera.perspective_matrix * camera.view_matrix_3D())
        near = to_world * glm.vec4(*self.mouse, 0.0, 1.0)
        far = to_world * glm.vec4(*self.mouse, 1.0, 1.0)
        origin = glm.vec3(near) / near.w
        ray = glm.normalize(glm.vec3(far) / far.w - origin)
        # Follow it to the wall or to the floor (y = 0), whichever comes first.
        reach = (WALL_Z - origin.z) / max(ray.z, 1e-3)
        if ray.y < -1e-3:
            reach = min(reach, -origin.y / ray.y)
        hit = origin + ray * reach
        side = HALF_W - self.hover
        x, z = min(side, max(-side, hit.x)), min(hit.z, WALL_Z - self.hover)
        return glm.vec3(x, max(hit.y, self.hover), z)

    def update_step(self, delta_time: float) -> None:
        t = self.time_since_start()
        self.camera.move_at(glm.vec3(0.8 * sin(t * 0.2), 4.2, -6.5))
        self.camera.point_at(glm.vec3(0.0, 1.8, 4.0))

        # The wisp eases towards its target; the sparks replay where it has been.
        self.pos = self.pos + (self.target(t) - self.pos) * min(1.0, delta_time * 5.0)
        self.path = [glm.vec3(self.pos)] + self.path[:-1]
        self.wisp.set_local_transform(glm.translate(self.pos))
        for i, spark in enumerate(self.trail):
            wobble = glm.vec3(0.0, 0.12 * sin(t * 6.0 + i * 2.0), 0.0)
            spark.set_local_transform(glm.translate(self.path[3 * i + 3] + wobble))

        flicker = glm.vec3(WISP) * (1.3 + 0.12 * sin(t * 9.0))
        self.set_light(0, flicker, self.pos)
        for i, (color, spot) in enumerate(zip(EMBERS, self.ember_pos)):
            if spot is None:  # out: a black light, parked behind the camera
                place, glow = glm.vec3(0, 0, -50), glm.vec3(0)
            else:
                place = spot + glm.vec3(0, 0.15 * sin(t * 1.5 + i), 0)
                glow = glm.vec3(color) * (1.3 + 0.2 * sin(t * 2.0 + i * 2.1))
            self.set_light(1 + i, glow, place)
            self.embers[i].set_local_transform(glm.translate(place))

    def set_light(self, slot: int, color: glm.vec3, position: glm.vec3) -> None:
        # The shaders apply their own falloff, 1 / (1 + 0.3 d²).
        self.rc.light_buffer.set_point(
            slot, color=color, position=position, attenuation=(1.0, 0.0, 0.3)
        )

    def before_render_step(self) -> None:
        # 5 bits per channel: smoother falloff in the dark than the default 4.
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(5, 5, 5)
        self.rc.drawing_buffer.set_bit_size_back(5, 5, 5)
        for shader_id in self.shader_ids:
            self.rc.material_buffer.set_shader_time(shader_id, self.time_since_start())

    def post_render_step(self) -> None:
        pass


class CrystalCaveApp(App):
    TITLE = "tt3de crystal cave"
    SUB_TITLE = "move: guide the wisp · click: ember · scroll: height · c: clear"

    def compose(self) -> ComposeResult:
        yield Header()
        yield CrystalCave()


if __name__ == "__main__":
    app = CrystalCaveApp()
    app._disable_tooltips = True
    app.run()
