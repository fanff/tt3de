# -*- coding: utf-8 -*-
"""Tiny solar system: one TTSL shader, zero assets.

A gas giant, an icy moon, a glowing ember moon and an asteroid belt all share a
single procedural shader (different uniforms per material). It shows most of the
engine in one scene:

* half-block ``▀`` dual sampling (``tt_TexCoord0`` / ``tt_TexCoord1``) for 2x rows
* animated bands driven by ``tt_Time``
* ``LightBuffer``: ambient + a cool directional star + a warm point light
  carried by the ember moon as it sweeps around the planet
* rim glow from ``tt_Normal`` / ``tt_ViewPos``
* scene-graph orbits, an orbiting camera, and glyph points for the star field

Press ``m`` (or click the overlay) to compare with single rendering: one sample
per cell and the ``█`` glyph. Both versions come from the same shader source.

Run:
    uv run python demos/3d/ttsl_planet.py
"""

import math
import random
from textwrap import dedent

from pyglm import glm
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.glm_camera import ViewportScaleMode
from tt3de.prefab3d import Prefab3D
from tt3de.textual.rendering_switch import DualRenderingView
from tt3de.tt3de import find_glyph_indices_py, materials  # type: ignore[reportMissingImports]
from tt3de.tt_3dnodes import TT3DNode
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

DEMO_TAGS = ("scene", "ttsl", "glyphs", "half-block", "lights")

# The head runs once per cell, the body once per sample: ``@`` is the sample index.
SHADER_HEAD = dedent(
    """
    def planet(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
        n: vec3 = normalize(tt_Normal) * -1.0  # prefab normals point inward
        to_ember: vec3 = tt_lightPosition(1) - tt_ViewPos
        dist: float = length(to_ember)
        ember: float = max(dot(n, normalize(to_ember)), 0.0) / (1.0 + 0.03 * dist * dist)
        sun: float = max(dot(n, tt_lightDirection(2)), 0.0)
        rim: float = 1.0 - abs(dot(n, normalize(tt_ViewPos)))
        direct: vec3 = tt_lightColor(1) * ember + tt_lightColor(2) * sun
        shade: vec3 = (tt_lightColor(0) + direct * (1.0 + rim * rim)) * (1.0 - u_glow)
        shade = clamp(shade + vec3(u_glow, u_glow, u_glow), vec3(0.0, 0.0, 0.0), vec3(1.0, 1.0, 1.0))
    """
)
SHADER_BODY = """
    # Turbulent latitude bands; U is periodic so the seam stays invisible.
    swirl@: float = sin(tt_TexCoord@.x * 12.566 + tt_Time * 0.5)
    w@: float = 0.5 + 0.5 * sin(tt_TexCoord@.y * u_bands + swirl@ * 1.6)
    c@: vec3 = u_a * (1.0 - w@) + u_b * w@
    # vec3 * vec3 is not a TTSL op yet, so tint per component.
    rgb@: vec3 = vec3(c@.x * shade.x, c@.y * shade.y, c@.z * shade.z)
"""


def shader_source(samples: int) -> str:
    """TTSL source taking 1 or 2 samples per cell (0: upper half, 1: lower half).

    With a single sample, both colors of the cell are the same.
    """
    lines = "".join(SHADER_BODY.replace("@", str(i)) for i in range(samples))
    a, b = "rgb0", f"rgb{samples - 1}"
    return (
        f"{SHADER_HEAD}{lines}    return (vec4({a}.x, {a}.y, {a}.z, 1.0),"
        f" vec4({b}.x, {b}.y, {b}.z, 1.0), 0)\n"
    )


EMBER = (1.0, 0.62, 0.30)  # point light color
EMBER_ORBIT = 2.3


class PlanetDemo(DualRenderingView):
    def __init__(self) -> None:
        super().__init__(
            vertex_buffer_size=8192,
            primitive_buffer_size=8192,
            transform_buffer_size=512,
            geometry_buffer_size=512,
        )

    def _material(self, a, b, bands: float, glow: float = 0.0) -> int:
        """Add the double and the single version of a material; returns the double id."""
        return self.add_rendering_pair(
            self._version(self._double_shader, "▀", a, b, bands, glow),
            self._version(self._single_shader, "█", a, b, bands, glow),
        )

    def _version(self, shader, glyph: str, a, b, bands: float, glow: float) -> int:
        bytecode, reg_template = shader
        reg = reg_template.fork()
        reg.set_variable("u_a", glm.vec3(a))
        reg.set_variable("u_b", glm.vec3(b))
        reg.set_variable("u_bands", bands)
        reg.set_variable("u_glow", glow)
        mat_id = self.rc.material_buffer.add_shader(
            materials.ShaderPy(
                bytecode,
                time_f32_reg=reg.var_name_to_registers[GLOBAL_VAR_TT_TIME][1],
                default_glyph=find_glyph_indices_py(glyph),
                register_seed=reg.get_register_list(),
                ssa_json=reg.ssa_json(),
            )
        )
        self._shader_ids.append(mat_id)
        return mat_id

    def _sphere(self, parent: TT3DNode, radius: float, detail: int, mat_id: int):
        sphere = Prefab3D.latlong_uv_sphere(radius, stacks=detail, slices=detail * 2)
        sphere.material_id = mat_id
        parent.add_child(sphere)
        return sphere

    def initialize(self) -> None:
        rng = random.Random(7)
        self.camera.set_viewport_scale_mode(ViewportScaleMode.FIT)
        self.camera.set_projectioninfo(
            dist_min=0.1, dist_max=100.0, fov_radians=glm.radians(60.0)
        )
        mats = self.rc.material_buffer
        mats.add_static((0, 0, 0), (0, 0, 0), find_glyph_indices_py(" "))  # 0: space

        uniforms = {
            GLOBAL_VAR_TT_TIME: float,
            "u_a": glm.vec3,
            "u_b": glm.vec3,
            "u_bands": float,
            "u_glow": float,
        }
        self._double_shader, self._single_shader = (
            all_passes_compilation(shader_source(samples), "planet", uniforms)
            for samples in (2, 1)
        )
        self._shader_ids: list[int] = []
        giant = self._material((0.95, 0.55, 0.25), (0.35, 0.12, 0.40), bands=26.0)
        ice = self._material((0.75, 0.90, 1.00), (0.25, 0.45, 0.80), bands=9.0)
        ember = self._material(
            (1.0, 0.85, 0.35), (1.0, 0.30, 0.05), bands=14.0, glow=1.0
        )
        rock = self._material((0.60, 0.55, 0.50), (0.30, 0.27, 0.25), bands=3.0)

        lights = self.rc.light_buffer
        lights.set_ambient(0, color=(0.10, 0.11, 0.18))
        lights.set_directional(
            2, color=(0.60, 0.66, 0.85), direction=(-0.6, 0.45, -0.65)
        )

        self.world = TT3DNode()
        self.planet = self._sphere(self.world, 1.0, 14, giant)
        self.ice_orbit = TT3DNode()
        self.world.add_child(self.ice_orbit)
        self._sphere(self.ice_orbit, 0.22, 7, ice).local_transform = glm.translate(
            glm.vec3(1.75, 0.0, 0.0)
        )
        self.ember_moon = self._sphere(self.world, 0.16, 6, ember)

        # Asteroid belt: tiny lit cubes on a tilted, slowly spinning ring.
        self.belt = TT3DNode()
        self.world.add_child(self.belt)
        for i in range(36):
            angle = i / 36 * math.tau + rng.uniform(-0.05, 0.05)
            radius = rng.uniform(1.45, 1.6)
            cube = Prefab3D.unitary_cube()
            cube.material_id = rock
            cube.local_transform = (
                glm.translate(glm.vec3(math.cos(angle), 0.0, math.sin(angle)) * radius)
                * glm.rotate(rng.uniform(0.0, 3.0), glm.vec3(0.3, 1.0, 0.5))
                * glm.scale(glm.vec3(rng.uniform(0.04, 0.09)))
            )
            self.belt.add_child(cube)

        # Star field: glyph points on a far band around the camera orbit.
        for glyph, color in (
            (".", (130, 130, 170)),
            ("+", (170, 170, 220)),
            ("*", (255, 240, 200)),
        ):
            star_mat = mats.add_static(color, (0, 0, 0), find_glyph_indices_py(glyph))
            for _ in range(60):
                angle = rng.uniform(0.0, math.tau)
                star = Prefab3D.unitary_Point()
                star.material_id = star_mat
                star.local_transform = glm.translate(
                    glm.vec3(math.cos(angle), rng.uniform(-0.5, 0.5), math.sin(angle))
                    * 30.0
                )
                self.world.add_child(star)

        self.rc.append_root(self.world)

    def update_step(self, delta_time: float) -> None:
        t = self.time_since_start()
        up = glm.vec3(0.0, 1.0, 0.0)
        self.planet.set_local_transform(glm.rotate(t * 0.15, up))
        self.ice_orbit.set_local_transform(
            glm.rotate(0.5, glm.vec3(0.0, 0.0, 1.0)) * glm.rotate(t * 0.8, up)
        )
        self.belt.set_local_transform(
            glm.rotate(-0.35, glm.vec3(1.0, 0.0, 0.3)) * glm.rotate(t * 0.12, up)
        )
        ember_pos = glm.vec3(
            math.cos(t * 0.6) * EMBER_ORBIT,
            math.sin(t * 0.4) * 0.8,
            math.sin(t * 0.6) * EMBER_ORBIT,
        )
        self.ember_moon.set_local_transform(glm.translate(ember_pos))
        self.rc.light_buffer.set_point(
            1, color=EMBER, position=ember_pos, attenuation=(1.0, 0.0, 0.03)
        )
        cam_angle = t * 0.1
        self.camera.move_at(
            glm.vec3(math.sin(cam_angle) * 4.4, 1.3, -math.cos(cam_angle) * 4.4)
        )
        self.camera.point_at(glm.vec3(0.0, 0.0, 0.0))

    def before_render_step(self) -> None:
        t = float(self.time_since_start())
        for mat_id in self._shader_ids:
            self.rc.material_buffer.set_shader_time(mat_id, t)

    def post_render_step(self) -> None:
        pass


class PlanetApp(App):
    def compose(self) -> ComposeResult:
        yield Header()
        yield PlanetDemo()


if __name__ == "__main__":
    app = PlanetApp()
    app._disable_tooltips = True
    app.run()
