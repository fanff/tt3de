# -*- coding: utf-8 -*-
"""Dust: a large textured game level to walk through (FPS camera).

Every level texture gets its own instance of one TTSL shader. The shader lights
the surface with a sun, a sky fill and a weak bounce light, blends the texture
toward its mean color with distance (it has no mipmaps, so far walls would
otherwise turn into noise) and fades to haze. A sphere around the camera draws
the sky with the same haze color at the horizon.

Press ``m`` to switch between "double" rendering (half block, two colors per
cell) and "simple" rendering (full block, one color per cell). Both versions of
every material are built at start; the switch only changes material ids.

Run:
    uv run python demos/3d/dust.py
"""

import math
import os
from pathlib import Path
from time import time

import png
from pyglm import glm

from textual import events
from textual.app import App, ComposeResult
from textual.widgets import (
    Header,
    Static,
)

from tt3de.obj_loader import load_obj
from tt3de.prefab3d import Prefab3D
from tt3de.textual_widget import TT3DFpsView
from tt3de.tt3de import find_glyph_indices_py, materials  # type: ignore[reportMissingImports]
from tt3de.tt_3dnodes import TT3DNode
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_RESOLUTION, all_passes_compilation

_DEMO_DIR = Path(__file__).resolve().parent
_DUST_URL = (
    "https://models.spriters-resource.com/media/assets/308/310948.zip"
    "?updated=1755502951"
)
_DUST_OBJ = _DEMO_DIR / "Dust" / "Dust.obj"

CAM_NEAR = 0.5
CAM_FAR = 400.0
SKY_RADIUS = 300.0

# Light slots, shared by both shaders. Directions point toward the light.
LIGHT_AMBIENT, LIGHT_SUN, LIGHT_SKY, LIGHT_BOUNCE = 0, 1, 2, 3
SUN_DIRECTION = (0.48, 0.74, 0.47)
BOUNCE_DIRECTION = (-0.75, 0.15, -0.64)

# Haze sits in the middle of a 4-bit color step, so the dithered sky stays flat
# below the horizon.
HAZE_COLOR = glm.vec3(12.5, 11.5, 9.5) / 16.0
ZENITH_COLOR = glm.vec3(0.24, 0.47, 0.78)
SUN_GLOW_COLOR = glm.vec3(1.0, 0.86, 0.60)

# "double" rendering draws each cell with the half block: the shader returns one
# color for the upper half and one for the lower half, which doubles the vertical
# resolution. "simple" rendering computes one color per cell (full block).
GLYPH_DOUBLE = "▀"
GLYPH_SIMPLE = "█"

_SURFACE_HEAD = """
    n: vec3 = -normalize(tt_Normal)
    sun: float = max(dot(n, tt_lightDirection(1)), 0.0)
    sky: float = dot(n, tt_lightDirection(2)) * 0.5 + 0.5
    bounce: float = max(dot(n, tt_lightDirection(3)), 0.0)
    light: vec3 = tt_lightColor(0) + tt_lightColor(1) * sun + tt_lightColor(2) * sky + tt_lightColor(3) * bounce
    d: float = length(tt_ViewPos)
    # far texels are smaller than a cell: blend toward the mean color
    blur: float = clamp(d / 70.0, 0.0, 0.85)
    fog: float = clamp((d - 15.0) / 190.0, 0.0, 0.7)
    lo: vec3 = vec3(0.0, 0.0, 0.0)
    hi: vec3 = vec3(1.0, 1.0, 1.0)
"""

# Shades one texture sample; "@" is the sample name and "#" its UV input.
_SURFACE_SAMPLE = """
    t@: vec4 = tt_texture(u_TextureIndex, #)
    @: vec3 = vec3(t@.x, t@.y, t@.z)
    @ = @ + (u_mean - @) * blur
    @ = vec3(@.x * light.x, @.y * light.y, @.z * light.z)
    @ = clamp(@ + (u_haze - @) * fog, lo, hi)
"""


def _surface_sample(name: str, uv: str) -> str:
    return _SURFACE_SAMPLE.replace("@", name).replace("#", uv)


SURFACE_DOUBLE_SRC = (
    """
def dust_surface(tt_TexCoord0: vec2, tt_TexCoord1: vec2) -> tuple[vec4, vec4, int]:"""
    + _SURFACE_HEAD
    + _surface_sample("a", "tt_TexCoord0")
    + _surface_sample("b", "tt_TexCoord1")
    + """
    return (vec4(a.x, a.y, a.z, 1.0), vec4(b.x, b.y, b.z, 1.0), 0)
"""
)

SURFACE_SIMPLE_SRC = (
    """
def dust_surface(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:"""
    + _SURFACE_HEAD
    + _surface_sample("a", "tt_TexCoord0")
    + """
    c: vec4 = vec4(a.x, a.y, a.z, 1.0)
    return (c, c, 0)
"""
)

# The terminal output keeps 4 bits per channel, so the sky gradient is dithered
# by at most one color step: over the columns and the two halves of a cell in
# double rendering, over a checkerboard of cells in simple rendering.
_SKY_HEAD = """
def dust_sky(tt_FragPos: vec2) -> tuple[vec4, vec4, int]:
    # column and row of the cell (the engine does not fill tt_FragCoord)
    col: float = floor((tt_FragPos.x * 0.5 + 0.5) * tt_Resolution.x)
    row: float = floor((tt_FragPos.y * 0.5 + 0.5) * tt_Resolution.y)
    ray: vec3 = normalize(tt_ViewPos)
    up: float = clamp(dot(ray, tt_lightDirection(2)) * 2.2, 0.0, 1.0)
    c: vec3 = u_haze + (u_zenith - u_haze) * up
    g: float = max(dot(ray, tt_lightDirection(1)), 0.0)
    g = g * g
    g = g * g
    g = g * g
    c = c + u_glow * (g * g * 0.55)
    lo: vec3 = vec3(0.0, 0.0, 0.0)
    hi: vec3 = vec3(1.0, 1.0, 1.0)
"""

SKY_DOUBLE_SRC = (
    _SKY_HEAD
    + """
    px: float = mod(col, 2.0)
    da: float = (px * 0.75 - 0.375) / 16.0
    db: float = (0.125 - px * 0.25) / 16.0
    a: vec3 = clamp(c + vec3(da, da, da), lo, hi)
    b: vec3 = clamp(c + vec3(db, db, db), lo, hi)
    return (vec4(a.x, a.y, a.z, 1.0), vec4(b.x, b.y, b.z, 1.0), 0)
"""
)

SKY_SIMPLE_SRC = (
    _SKY_HEAD
    + """
    px: float = mod(col + row, 2.0)
    da: float = (px * 0.5 - 0.25) / 16.0
    a: vec3 = clamp(c + vec3(da, da, da), lo, hi)
    rgb: vec4 = vec4(a.x, a.y, a.z, 1.0)
    return (rgb, rgb, 0)
"""
)


def rendering_label(double: bool) -> str:
    name = "double (half block)" if double else "simple (full block)"
    return f"rendering: {name} - m to switch"


def mean_texture_color(png_path: str) -> glm.vec3:
    """Mean color of an RGB(A) PNG, as 0..1 floats (one row out of four)."""
    width, _height, rows, metadata = png.Reader(filename=png_path).read()
    planes = metadata["planes"]
    if planes < 3:
        return glm.vec3(0.5, 0.5, 0.5)
    total = [0, 0, 0]
    count = 0
    for row_idx, row in enumerate(rows):
        if row_idx % 4:
            continue
        for channel in range(3):
            total[channel] += sum(row[channel::planes])
        count += width
    return glm.vec3(*(c / (count * 255.0) for c in total))


def download_extract(url, dest, folder_name="Dust"):
    import io
    import zipfile

    import requests

    target_obj = os.path.join(dest, folder_name, "Dust.obj")
    if os.path.exists(target_obj):
        return

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://models.spriters-resource.com/",
    }
    r = requests.get(url, headers=headers, timeout=30)
    r.raise_for_status()

    content_type = r.headers.get("Content-Type", "")
    if "zip" not in content_type and r.content[:4] != b"PK\x03\x04":
        raise RuntimeError(
            f"Download from {url} did not return a zip file "
            f"(Content-Type: {content_type}). "
            "The URL may have changed. Please update the download link."
        )

    z = zipfile.ZipFile(io.BytesIO(r.content))
    z.extractall(dest)


def ensure_dust_assets() -> Path:
    """Fetch Dust.obj on first run. Must not run at import time (``all.py``)."""
    if _DUST_OBJ.is_file():
        return _DUST_OBJ
    download_extract(_DUST_URL, str(_DEMO_DIR))
    if not _DUST_OBJ.is_file():
        raise FileNotFoundError(f"Dust assets missing after download: {_DUST_OBJ}")
    return _DUST_OBJ


class GLMTester(TT3DFpsView):
    # Rendering used at start; press "m" to switch while the demo runs.
    DOUBLE_RENDERING = True

    def __init__(self):
        super().__init__(
            vertex_buffer_size=4096 * 20,
            geometry_buffer_size=4096 * 2,
            texture_buffer_size=64,
            transform_buffer_size=4096 * 2,
            primitive_buffer_size=4096 * 20,
            use_left_hand_perspective=False,
        )

    def add_shader_pair(self, simple_src, double_src, entry, variants):
        """Add the simple and the double version of one shader.

        ``variants`` is a list of uniform dictionaries; each one gives a
        ``(simple_id, double_id)`` pair of material ids. Each source is compiled
        once and shared by all its variants.
        """
        types = {name: type(value) for name, value in variants[0].items()}
        types[GLOBAL_VAR_TT_RESOLUTION] = glm.vec2
        ids = []
        for src, glyph in ((simple_src, GLYPH_SIMPLE), (double_src, GLYPH_DOUBLE)):
            bytecode, reg_template = all_passes_compilation(src, entry, types)
            ids.append([])
            for uniforms in variants:
                regs = reg_template.fork()
                for name, value in uniforms.items():
                    regs.set_variable(name, value)
                ids[-1].append(
                    self.rc.material_buffer.add_shader(
                        materials.ShaderPy(
                            bytecode,
                            default_glyph=find_glyph_indices_py(glyph),
                            register_seed=regs.get_register_list(),
                            ssa_json=regs.ssa_json(),
                            resolution_v2_reg=regs.var_name_to_registers[
                                GLOBAL_VAR_TT_RESOLUTION
                            ][1],
                        )
                    )
                )
        return list(zip(*ids))

    def set_double_rendering(self, double: bool) -> None:
        """Switch every mesh between its simple and its double material."""
        self.double_rendering = double
        for node, simple_id, double_id in self.switchable:
            node.set_material_id(double_id if double else simple_id)

    async def on_event(self, event: events.Event):
        if isinstance(event, events.Key) and event.key == "m":
            self.set_double_rendering(not self.double_rendering)
            self.app.sub_title = rendering_label(self.double_rendering)
        await super().on_event(event)

    def initialize(self):
        self.camera.set_projectioninfo(dist_min=CAM_NEAR, dist_max=CAM_FAR)

        # slot 0 fills the cells nothing is drawn on; the sky sphere covers them
        self.rc.material_buffer.add_static(
            (0, 0, 0), (0, 0, 0), find_glyph_indices_py(" ")
        )

        lights = self.rc.light_buffer
        lights.set_ambient(LIGHT_AMBIENT, color=(0.20, 0.21, 0.26))
        lights.set_directional(
            LIGHT_SUN, color=(1.00, 0.90, 0.72), direction=SUN_DIRECTION
        )
        lights.set_directional(
            LIGHT_SKY, color=(0.16, 0.20, 0.28), direction=(0.0, 1.0, 0.0)
        )
        lights.set_directional(
            LIGHT_BOUNCE, color=(0.30, 0.24, 0.16), direction=BOUNCE_DIRECTION
        )

        # create a root 3D node
        self.root3Dnode = TT3DNode()

        obj_file = str(ensure_dust_assets())

        polys = load_obj(obj_file, self.rc.texture_buffer, self.rc.material_buffer)

        # one simple and one double shader material per level texture, replacing
        # the unlit materials created by the loader
        texture_dir = os.path.dirname(obj_file)
        surface_ids = self.add_shader_pair(
            SURFACE_SIMPLE_SRC,
            SURFACE_DOUBLE_SRC,
            "dust_surface",
            [
                {
                    "u_TextureIndex": obj_material.texture_index,
                    "u_mean": mean_texture_color(
                        os.path.join(texture_dir, obj_material.texture)
                    ),
                    "u_haze": HAZE_COLOR,
                }
                for obj_material in polys.materials
            ],
        )
        # (node, simple material id, double material id) for every mesh
        self.switchable = []
        ids_by_double = {}
        for obj_material, (simple_id, double_id) in zip(polys.materials, surface_ids):
            obj_material.material_index = double_id
            ids_by_double[double_id] = simple_id

        for poly in polys.all_polygons(True):
            self.root3Dnode.add_child(poly)
            self.switchable.append(
                (poly, ids_by_double[poly.material_id], poly.material_id)
            )

        self.root3Dnode.local_transform = glm.rotate(
            math.radians(90), glm.vec3(-1, 0, 0)
        )
        # final append
        self.rc.append_root(self.root3Dnode)

        # sky: a sphere seen from the inside, kept centered on the camera
        ((sky_simple_id, sky_double_id),) = self.add_shader_pair(
            SKY_SIMPLE_SRC,
            SKY_DOUBLE_SRC,
            "dust_sky",
            [
                {
                    "u_haze": HAZE_COLOR,
                    "u_zenith": ZENITH_COLOR,
                    "u_glow": SUN_GLOW_COLOR,
                }
            ],
        )
        self.sky = Prefab3D.latlong_uv_sphere(SKY_RADIUS, stacks=18, slices=36)
        self.sky.material_id = sky_double_id
        self.sky.flipped_normals = True
        self.rc.append_root(self.sky)
        self.switchable.append((self.sky, sky_simple_id, sky_double_id))
        self.sky_material_ids = (sky_simple_id, sky_double_id)

        self.set_double_rendering(self.DOUBLE_RENDERING)

        # setup a time reference, to avoid trigonometry issues
        self.reftime = time()

    def update_step(self, delta_time: float):
        self.sky.set_local_transform(glm.translate(self.camera.position_vector()))

    def before_render_step(self):
        # the sky dither needs the size of the view, which changes on resize
        for mat_id in self.sky_material_ids:
            self.rc.material_buffer.set_shader_resolution(
                mat_id, float(self.rc.width), float(self.rc.height)
            )


class Content(Static):
    def compose(self) -> ComposeResult:
        yield GLMTester()


class Demo3dView(App):
    DEFAULT_CSS = """
    Content {
        layout: horizontal;
        height: 100%;
    }
    TT3DView {
        height: 100%;
        width: 4fr;

    }

    .someinfo {
        height: 100%;
        width: 1fr;
        border: solid red;
    }

    """

    def compose(self) -> ComposeResult:
        yield Header()
        yield Content()

    def on_mount(self) -> None:
        self.sub_title = rendering_label(GLMTester.DOUBLE_RENDERING)


if __name__ == "__main__":
    ensure_dust_assets()
    app = Demo3dView()
    app._disable_tooltips = True
    app.run()
