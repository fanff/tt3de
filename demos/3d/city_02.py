# -*- coding: utf-8 -*-
"""A second textured town spinning on itself.

Press ``m`` (or click the overlay) to compare double rendering (two texture samples
per cell, ``▀``) with single rendering (one sample per cell, ``█``).
"""

from time import time

from pyglm import glm

from textual.app import App, ComposeResult
from textual.widgets import (
    Header,
)

from tt3de.asset_fastloader import fast_load
from tt3de.tt3de import find_glyph_indices_py, materials


from tt3de.textual.rendering_switch import DualRenderingView
from tt3de.textual_widget import TT3DFpsView

from tt3de.tt_3dnodes import TT3DNode
from tt3de.tt3de import toglyphmethod

DEMO_TAGS = ("basics", "interactive", "half-block", "textures", "assets")


class GLMTester(DualRenderingView, TT3DFpsView):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, vertex_buffer_size=4096 * 3, **kwargs)

    def initialize(self):
        # prepare a bunch of material
        img = fast_load("models/cities/TownColor_256.bmp")
        tex_idx = self.rc.texture_buffer.add_texture(
            img.image_width, img.image_height, img.chained_data(), True, True
        )
        SPACE = find_glyph_indices_py(" ")
        self.rc.material_buffer.add_static((200, 10, 10), (50, 50, 50), SPACE)  # 0
        mat_id = self.add_texture_material(tex_idx)

        # create a root 3D node
        self.root3Dnode = TT3DNode()

        self.city = fast_load(
            "models/cities/Town_2.obj",
            flip_triangles=True,
        )
        self.city.material_id = mat_id
        self.root3Dnode.add_child(self.city)

        # final append
        self.rc.append_root(self.root3Dnode)

        # setup a time reference, to avoid trigonometry issues
        self.reftime = time()

    def add_texture_material(self, texture_idx: int) -> int:
        """Add the double and the single version; returns the double id."""
        ids = [
            self.rc.material_buffer.add_base_texture(
                materials.BaseTexturePy(
                    albedo_texture_idx=texture_idx,
                    albedo_texture_subid=0,
                    glyph_texture_idx=0,
                    glyph_texture_subid=0,
                    front=True,
                    back=True,
                    glyph=True,
                    glyph_uv_0=True,
                    front_uv_0=True,
                    # Double: the back color is the lower half of the cell.
                    back_uv_0=not double,
                    glyph_method=toglyphmethod.ToGlyphMethodPyStatic(
                        find_glyph_indices_py("▀" if double else "█")
                    ),
                )
            )
            for double in (True, False)
        ]
        return self.add_rendering_pair(*ids)

    def update_step(self, timediff):
        time_since_start = time() - self.reftime

        self.city.set_local_transform(
            glm.rotate(time_since_start / 2, glm.vec3(0, 1, 0))
        )


class Demo3dView(App):
    def compose(self) -> ComposeResult:
        yield Header()
        yield GLMTester()


if __name__ == "__main__":
    app = Demo3dView()
    app._disable_tooltips = True
    app.run()
