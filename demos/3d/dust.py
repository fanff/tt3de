# -*- coding: utf-8 -*-
"""Dust: a large textured game level to walk through (FPS camera).

Every level texture gets its own instance of one TTSL shader. The shader lights
the surface with a sun, a sky fill and a weak bounce light, blends the texture
toward its mean color with distance (it has no mipmaps, so far walls would
otherwise turn into noise) and fades to haze. A sphere around the camera draws
the sky with the same haze color at the horizon.

Run:
    uv run python demos/3d/dust.py
"""

import math
import os
from pathlib import Path
from textwrap import dedent
from time import time

import png
from pyglm import glm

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
from tt3de.ttsl.compiler import all_passes_compilation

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

SURFACE_SRC = dedent(
    """
    def dust_surface(tt_TexCoord0: vec2, tt_TexCoord1: vec2) -> tuple[vec4, vec4, int]:
        top: vec4 = tt_texture(u_TextureIndex, tt_TexCoord0)
        bot: vec4 = tt_texture(u_TextureIndex, tt_TexCoord1)
        n: vec3 = -normalize(tt_Normal)
        sun: float = max(dot(n, tt_lightDirection(1)), 0.0)
        sky: float = dot(n, tt_lightDirection(2)) * 0.5 + 0.5
        bounce: float = max(dot(n, tt_lightDirection(3)), 0.0)
        light: vec3 = tt_lightColor(0) + tt_lightColor(1) * sun + tt_lightColor(2) * sky + tt_lightColor(3) * bounce
        d: float = length(tt_ViewPos)
        # far texels are smaller than a cell: blend toward the mean color
        blur: float = clamp(d / 70.0, 0.0, 0.85)
        fog: float = clamp((d - 15.0) / 190.0, 0.0, 0.7)
        a: vec3 = vec3(top.x, top.y, top.z)
        b: vec3 = vec3(bot.x, bot.y, bot.z)
        a = a + (u_mean - a) * blur
        b = b + (u_mean - b) * blur
        a = vec3(a.x * light.x, a.y * light.y, a.z * light.z)
        b = vec3(b.x * light.x, b.y * light.y, b.z * light.z)
        a = a + (u_haze - a) * fog
        b = b + (u_haze - b) * fog
        lo: vec3 = vec3(0.0, 0.0, 0.0)
        hi: vec3 = vec3(1.0, 1.0, 1.0)
        a = clamp(a, lo, hi)
        b = clamp(b, lo, hi)
        return (vec4(a.x, a.y, a.z, 1.0), vec4(b.x, b.y, b.z, 1.0), 0)
    """
)

SKY_SRC = dedent(
    """
    def dust_sky(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
        ray: vec3 = normalize(tt_ViewPos)
        up: float = clamp(dot(ray, tt_lightDirection(2)) * 2.2, 0.0, 1.0)
        c: vec3 = u_haze + (u_zenith - u_haze) * up
        g: float = max(dot(ray, tt_lightDirection(1)), 0.0)
        g = g * g
        g = g * g
        g = g * g
        c = c + u_glow * (g * g * 0.55)
        # the terminal output keeps 4 bits per channel: dither the gradient over
        # a 2x2 pattern (cell column parity, upper / lower half of the cell)
        px: float = mod(tt_FragCoord.x, 2.0)
        da: float = (px * 0.75 - 0.375) / 16.0
        db: float = (0.125 - px * 0.25) / 16.0
        lo: vec3 = vec3(0.0, 0.0, 0.0)
        hi: vec3 = vec3(1.0, 1.0, 1.0)
        a: vec3 = clamp(c + vec3(da, da, da), lo, hi)
        b: vec3 = clamp(c + vec3(db, db, db), lo, hi)
        return (vec4(a.x, a.y, a.z, 1.0), vec4(b.x, b.y, b.z, 1.0), 0)
    """
)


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
    def __init__(self):
        super().__init__(
            vertex_buffer_size=4096 * 20,
            geometry_buffer_size=4096 * 2,
            texture_buffer_size=64,
            transform_buffer_size=4096 * 2,
            primitive_buffer_size=4096 * 20,
            use_left_hand_perspective=False,
        )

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

        # one shader instance per level texture, replacing the unlit materials
        # created by the loader
        bytecode, reg_template = all_passes_compilation(
            SURFACE_SRC,
            "dust_surface",
            {"u_TextureIndex": int, "u_mean": glm.vec3, "u_haze": glm.vec3},
        )
        half_block = find_glyph_indices_py("▀")
        texture_dir = os.path.dirname(obj_file)
        for obj_material in polys.materials:
            reg_settings = reg_template.fork()
            reg_settings.set_variable("u_TextureIndex", obj_material.texture_index)
            reg_settings.set_variable(
                "u_mean",
                mean_texture_color(os.path.join(texture_dir, obj_material.texture)),
            )
            reg_settings.set_variable("u_haze", HAZE_COLOR)
            obj_material.material_index = self.rc.material_buffer.add_shader(
                materials.ShaderPy(
                    bytecode,
                    default_glyph=half_block,
                    register_seed=reg_settings.get_register_list(),
                    ssa_json=reg_settings.ssa_json(),
                )
            )

        for poly in polys.all_polygons(True):
            self.root3Dnode.add_child(poly)

        self.root3Dnode.local_transform = glm.rotate(
            math.radians(90), glm.vec3(-1, 0, 0)
        )
        # final append
        self.rc.append_root(self.root3Dnode)

        # sky: a sphere seen from the inside, kept centered on the camera
        sky_bytecode, sky_reg = all_passes_compilation(
            SKY_SRC,
            "dust_sky",
            {"u_haze": glm.vec3, "u_zenith": glm.vec3, "u_glow": glm.vec3},
        )
        sky_reg.set_variable("u_haze", HAZE_COLOR)
        sky_reg.set_variable("u_zenith", ZENITH_COLOR)
        sky_reg.set_variable("u_glow", SUN_GLOW_COLOR)
        self.sky = Prefab3D.latlong_uv_sphere(SKY_RADIUS, stacks=18, slices=36)
        self.sky.material_id = self.rc.material_buffer.add_shader(
            materials.ShaderPy(
                sky_bytecode,
                default_glyph=half_block,
                register_seed=sky_reg.get_register_list(),
                ssa_json=sky_reg.ssa_json(),
            )
        )
        self.sky.flipped_normals = True
        self.rc.append_root(self.sky)

        # setup a time reference, to avoid trigonometry issues
        self.reftime = time()

    def update_step(self, delta_time: float):
        self.sky.set_local_transform(glm.translate(self.camera.position_vector()))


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


if __name__ == "__main__":
    ensure_dust_assets()
    app = Demo3dView()
    app._disable_tooltips = True
    app.run()
