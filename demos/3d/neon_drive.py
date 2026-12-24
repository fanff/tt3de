# -*- coding: utf-8 -*-
"""Neon drive: an endless synthwave road towards a striped sunset.

Three small TTSL shaders, a handful of cubes, no asset:

- ``sky``: dusk gradient, stars and a sun whose stripes keep sinking;
- ``road``: a perspective grid scrolling under the camera, lit by a point light;
- ``peak``: wireframe pyramids (cubes with a collapsed top) with contour lines,
  fading into the horizon haze with ``tt_ViewPos``.

All of them shade two samples per cell with the ``▀`` glyph (``tt_TexCoord0`` /
``tt_TexCoord1``). A spinning gem carries the ``LightBuffer`` point light.

Press ``m`` (or click the overlay) to compare with single rendering: one sample
per cell and the ``█`` glyph. Both versions come from the same shader source.

Run:
    uv run python demos/3d/neon_drive.py
"""

from math import pi, sin

from pyglm import glm
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.prefab3d import Prefab3D
from tt3de.textual.rendering_switch import DualRenderingView
from tt3de.tt3de import find_glyph_indices_py, materials  # type: ignore[reportMissingImports]
from tt3de.tt_3dnodes import TT3DNode
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

DEMO_TAGS = ("scene", "ttsl", "half-block", "lights")

SPEED = 8.0  # world units per second; the road shader scrolls at the same pace
TRACK = 64.0  # a peak travels this far before restarting at the horizon
PEAK_COUNT = 22
CYAN, PINK, WHITE = (0.1, 0.9, 1.0), (1.0, 0.2, 0.75), (1.0, 0.95, 0.9)
# A shader is a (head, body) pair: the head runs once per cell, the body once per
# sample, with ``@`` standing for the sample index.
SKY_SRC = (
    "def sky(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:",
    """
    uv@: vec2 = tt_TexCoord@
    haze@: float = 1.0 - clamp(uv@.y * 2.5, 0.0, 1.0)
    rgb@: vec3 = vec3(0.03, 0.0, 0.10) + vec3(0.55, 0.08, 0.40) * (haze@ * haze@)
    # One hashed star per tile, twinkling.
    h@: float = fract(sin(dot(floor(vec2(uv@.x * 480.0, uv@.y * 120.0)), vec2(12.9898, 78.233))) * 43758.547)
    if h@ > 0.985:
        rgb@ = rgb@ + vec3(0.7, 0.8, 1.0) * ((0.5 + 0.5 * sin(tt_Time * 2.0 + h@ * 9000.0)) * (1.0 - haze@))
    # Sun: yellow to pink, with stripes that widen as they sink to the horizon.
    d@: float = length(vec2((uv@.x - 0.5) * 4.0, uv@.y - 0.2))
    rgb@ = rgb@ + vec3(0.5, 0.15, 0.2) * (0.02 / (0.02 + d@ * d@))
    if d@ < 0.25 and fract(uv@.y * 26.0 + tt_Time * 0.25) > (0.27 - uv@.y) * 3.0:
        rgb@ = vec3(1.0, 0.25, 0.55) + vec3(0.0, 0.65, -0.35) * clamp(uv@.y * 2.6 - 0.1, 0.0, 1.0)
""",
)

ROAD_SRC = (
    """
def road(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    to: vec3 = tt_lightPosition(0) - tt_ViewPos
    lit: vec3 = vec3(0.04, 0.0, 0.10) + tt_lightColor(0) * (0.5 / (1.0 + 0.04 * dot(to, to)))
""",
    """
    far@: float = tt_TexCoord@.y
    near@: float = clamp(1.0 - far@ * 2.2, 0.0, 1.0)
    # Distance to the closest grid line, along and across the road (4 unit cells).
    gx@: float = abs(fract(tt_TexCoord@.x * 40.0) - 0.5)
    gz@: float = abs(fract(far@ * 17.5 + tt_Time * SCROLL) - 0.5)
    rgb@: vec3 = lit + vec3(0.9, 0.15, 0.65) * (far@ * far@)
    # Lines get thicker with distance to stay visible, then melt into the haze.
    if gx@ > 0.485 - far@ * 0.12:
        rgb@ = vec3(0.1, 0.9, 1.0) + vec3(0.9, -0.7, -0.25) * far@
    if gz@ > 0.488 - far@ * 0.3 and near@ > 0.0:
        rgb@ = rgb@ + (vec3(0.1, 0.9, 1.0) - rgb@) * near@
""".replace("SCROLL", str(SPEED / 4.0)),
)

PEAK_SRC = (
    """
def peak(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    n: vec3 = normalize(tt_Normal)
    to: vec3 = tt_lightPosition(0) - tt_ViewPos
    fog: float = clamp(length(tt_ViewPos) / 58.0, 0.0, 1.0)
    body: vec3 = vec3(0.20, 0.05, 0.38) * (0.35 + abs(n.x)) + tt_lightColor(0) * (0.6 / (1.0 + 0.04 * dot(to, to)))
""",
    """
    uv@: vec2 = tt_TexCoord@
    # Each side is a triangle (0,0) (1,0) (0,1) in UV: distance to its 3 edges.
    edge@: float = -max(max(-uv@.x, -uv@.y), uv@.x + uv@.y - 1.0)
    rgb@: vec3 = body
    # Two separate tests: an `or` between them shades the body black.
    if edge@ < 0.03 + 0.05 * fog:
        rgb@ = u_neon
    if fract(uv@.y * 5.0 - tt_Time * 0.4) < 0.12:
        rgb@ = u_neon
    rgb@ = rgb@ + (vec3(0.9, 0.15, 0.65) - rgb@) * (fog * fog * fog)
""",
)


def shader_source(src: tuple[str, str], samples: int) -> str:
    """TTSL source of a shader taking 1 or 2 samples per cell.

    Sample 0 is the upper half of the cell and sample 1 the lower half. With a
    single sample, both colors of the cell are the same.
    """
    head, body = src
    lines = "".join(body.replace("@", str(i)) for i in range(samples))
    a, b = "rgb0", f"rgb{samples - 1}"
    return (
        f"{head}{lines}    return (vec4({a}.x, {a}.y, {a}.z, 1.0),"
        f" vec4({b}.x, {b}.y, {b}.z, 1.0), 0)\n"
    )


def pyramid(mat_id: int) -> TT3DNode:
    """Unit cube whose top face is collapsed to a point; base on y=0, apex at y=1."""
    shape = Prefab3D.unitary_cube()
    for p in shape.vertex_list:
        p.x, p.y, p.z = (0.0, 1.0, 0.0) if p.y > 0 else (p.x, 0.0, p.z)
    shape.material_id = mat_id
    return shape


class NeonDrive(DualRenderingView):
    def initialize(self) -> None:
        self.camera.set_projectioninfo(
            fov_radians=glm.radians(75.0), dist_min=0.2, dist_max=200.0
        )
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        self.shader_ids: list[int] = []

        self.sky = Prefab3D.unitary_square()
        self.sky.material_id = self.add_shader(SKY_SRC, "sky")
        road = Prefab3D.unitary_square()
        road.material_id = self.add_shader(ROAD_SRC, "road")
        road.local_transform = (
            glm.translate(glm.vec3(-80, 0, -10))
            * glm.rotate(pi / 2, glm.vec3(1, 0, 0))
            * glm.scale(glm.vec3(160, 70, 1))
        )
        self.rc.append_root(self.sky)
        self.rc.append_root(road)

        neons = [
            self.add_shader(PEAK_SRC, "peak", u_neon=glm.vec3(c)) for c in (CYAN, PINK)
        ]
        self.peaks = [pyramid(neons[i % 2]) for i in range(PEAK_COUNT)]
        # The gem: two white pyramids glued by their base.
        white = self.add_shader(PEAK_SRC, "peak", u_neon=glm.vec3(WHITE))
        self.gem = TT3DNode()
        for half_turn in (0.0, pi):
            half = pyramid(white)
            half.local_transform = glm.rotate(half_turn, glm.vec3(1, 0, 0))
            self.gem.add_child(half)
        for node in (*self.peaks, self.gem):
            self.rc.append_root(node)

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

    def update_step(self, delta_time: float) -> None:
        t = self.time_since_start()
        cam_x = 1.5 * sin(t * 0.3)
        self.camera.move_at(glm.vec3(cam_x, 2.0 + 0.3 * sin(t * 0.5), -6))
        self.camera.point_at(glm.vec3(cam_x, 3.5, 20.0))
        # The sky follows the camera sideways: the sun stays infinitely far.
        self.sky.set_local_transform(
            glm.translate(glm.vec3(cam_x - 120, 0, 60))
            * glm.scale(glm.vec3(240, 60, 1))
        )

        for i, peak in enumerate(self.peaks):
            # Golden-ratio steps spread the peaks without any random state.
            spread = (i * 0.618034) % 1.0
            z = (i * TRACK / PEAK_COUNT - t * SPEED) % TRACK
            side = 1.0 if i % 2 else -1.0
            grow = min(1.0, (TRACK - z) / 10.0)  # rise from the ground at the horizon
            size = glm.vec3(
                5.0 + 5.0 * spread, (3.0 + 9.0 * spread * spread) * grow, 6.0
            )
            pos = glm.vec3(side * (13.0 + 14.0 * ((i * 0.37) % 1.0)), 0.0, z - 8.0)
            peak.set_local_transform(glm.translate(pos) * glm.scale(size))

        gem_pos = glm.vec3(
            3.0 * sin(t * 0.6), 3.2 + 0.5 * sin(t * 1.7), 7.0 + 3.0 * sin(t * 0.4)
        )
        self.gem.set_local_transform(
            glm.translate(gem_pos)
            * glm.rotate(t * 1.5, glm.vec3(0.2, 1, 0))
            * glm.scale(glm.vec3(1.5, 2.0, 1.5))
        )
        pulse = 0.5 + 0.5 * sin(t * 0.8)  # the light drifts from cyan to pink
        color = glm.vec3(CYAN) * (1.0 - pulse) + glm.vec3(PINK) * pulse
        self.rc.light_buffer.set_point(
            0, color=color, position=gem_pos, attenuation=(1.0, 0.0, 0.04)
        )

    def before_render_step(self) -> None:
        # 5 bits per channel: smoother dusk gradient than the default 4, still cheap
        # to convert to Textual. Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(5, 5, 5)
        self.rc.drawing_buffer.set_bit_size_back(5, 5, 5)
        for shader_id in self.shader_ids:
            self.rc.material_buffer.set_shader_time(shader_id, self.time_since_start())

    def post_render_step(self) -> None:
        pass


class NeonDriveApp(App):
    def compose(self) -> ComposeResult:
        yield Header()
        yield NeonDrive()


if __name__ == "__main__":
    app = NeonDriveApp()
    app._disable_tooltips = True
    app.run()
