# -*- coding: utf-8 -*-
"""Half-block / dual-sample TTSL texture on a rotating cube.

Texture: ``models/test_screen32.bmp`` (same as ``ttsl_texture_cube.py``).

The software rasterizer writes **two** vertical samples per terminal cell:
``tt_TexCoord0`` (upper) and ``tt_TexCoord1`` (lower). This shader maps each to
``tt_texture`` so you get ~2× vertical resolution when paired with the ``▀``
(upper half block) glyph: front color paints the top half, back color the bottom.

Press ``m`` (or click the overlay) to compare with single rendering: one sample
per cell and the ``█`` glyph. Both versions come from the same shader source.

Run:
    uv run python demos/3d/ttsl_texture_half_block_cube.py
"""

from pathlib import Path

from pyglm import glm
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.asset_fastloader import fast_load
from tt3de.glm_camera import ViewportScaleMode
from tt3de.richtexture import ImageTexture
from tt3de.prefab3d import Prefab3D
from tt3de.textual.rendering_switch import DualRenderingView
from tt3de.tt3de import find_glyph_indices_py, materials  # type: ignore[reportMissingImports]
from tt3de.tt_3dnodes import TT3DNode
from tt3de.ttsl.compiler import all_passes_compilation

DEMO_TAGS = ("basics", "ttsl", "half-block", "textures", "assets")

CUBE_SCALE = 2.1

# Runs once per sample: ``@`` is 0 (upper half of the cell) then 1 (lower half).
SAMPLE_SRC = """
    texel@: vec4 = tt_texture(0, tt_TexCoord@)
    rgb@: vec4 = vec4(texel@.x, texel@.y, texel@.z, 1.0)
"""


def shader_source(samples: int) -> str:
    """TTSL source taking 1 or 2 samples per cell; with 1, both colors are the same."""
    args = "".join(f"tt_TexCoord{i}: vec2, " for i in range(samples))
    body = "".join(SAMPLE_SRC.replace("@", str(i)) for i in range(samples))
    return (
        f"def texshade({args}) -> tuple[vec4, vec4, int]:"
        f"{body}    return (rgb0, rgb{samples - 1}, 0)\n"
    )


class TTSLHalfBlockTextureCubeDemo(DualRenderingView):
    def initialize(self) -> None:
        self.camera.set_viewport_scale_mode(ViewportScaleMode.FIT)
        self.camera.point_at(glm.vec3(0.0, 0.0, 0.0))

        self.rc.material_buffer.add_static(
            (0, 0, 0),
            (0, 0, 0),
            find_glyph_indices_py(" "),
        )

        bmp_path = Path(__file__).resolve().parents[2] / "models" / "test_screen32.bmp"
        img: ImageTexture = fast_load(str(bmp_path))
        self.rc.texture_buffer.add_texture(
            img.image_width, img.image_height, img.chained_data(), True, True
        )

        self._shader_mat_id = self.add_rendering_pair(
            self.add_shader(samples=2, glyph="▀"),
            self.add_shader(samples=1, glyph="█"),
        )

        self.root3Dnode = TT3DNode()
        self._cube = Prefab3D.unitary_cube()
        self._cube.material_id = self._shader_mat_id
        s = CUBE_SCALE
        self._cube_scale = glm.scale(glm.vec3(s, s, s))
        self._cube.local_transform = self._cube_scale
        self.root3Dnode.add_child(self._cube)
        self.rc.append_root(self.root3Dnode)

    def add_shader(self, samples: int, glyph: str) -> int:
        bytecode, regs = all_passes_compilation(shader_source(samples), "texshade", {})
        shader = materials.ShaderPy(
            bytecode,
            default_glyph=find_glyph_indices_py(glyph),
            register_seed=regs.get_register_list(),
            ssa_json=regs.ssa_json(),
        )
        return self.rc.material_buffer.add_shader(shader)

    def update_step(self, delta_time: float) -> None:
        angle = float(self.time_since_start()) * 0.9
        axis = glm.normalize(glm.vec3(0.3, 1.0, 0.2))
        rot = glm.rotate(angle, axis)
        self._cube.set_local_transform(rot * self._cube_scale)

    def before_render_step(self) -> None:
        pass

    def post_render_step(self) -> None:
        pass


class TTSLHalfBlockTextureCubeApp(App):
    def compose(self) -> ComposeResult:
        yield Header()
        yield TTSLHalfBlockTextureCubeDemo()


if __name__ == "__main__":
    app = TTSLHalfBlockTextureCubeApp()
    app._disable_tooltips = True
    app.run()
