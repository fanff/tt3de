# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import TYPE_CHECKING, Union


if TYPE_CHECKING:
    from tt3de.tt_2dnodes import TT2DNode
    from tt3de.tt_3dnodes import TT3DNode

from typing import List

from pyglm import glm
from textual.geometry import Region
from textual.strip import Strip

from tt3de.glm_camera import GLMCamera
from tt3de.textual.prerendered_strip import PRERENDER_SUPPORTED, PrerenderedStrip
from tt3de.tt3de import (
    DrawingBufferPy,
    GeometryBufferPy,
    LightBufferPy,
    MaterialBufferPy,
    PrimitiveBufferPy,
    TextureBufferPy,
    TransformPackPy,
    VertexBufferPy,
    apply_material_py,
    apply_material_py_parallel,
    build_primitives_py,
    raster_all_py,
)


class RustRenderContext:
    def __init__(
        self,
        screen_width,
        screen_height,
        vertex_buffer_size=1024,
        uv_buffer_size=1024,
        vertex_2d_buffer_size=1024,
        geometry_buffer_size=256,
        primitive_buffer_size=2048,
        transform_buffer_size=64,
        texture_buffer_size=32,
        material_buffer_size=32,
        material_parallel_threads: int | None = 8,
        auto_grow_buffers: bool = True,
    ):
        """
        Create buffers for Rust-backed rasterization.

        ``auto_grow_buffers``: the ``*_buffer_size`` arguments are the room each buffer
        starts with. With ``True`` (the default) a buffer that is full takes more room.
        With ``False`` the buffers keep their size, so the memory they use is known in
        advance, and what does not fit raises an error. See ``buffer_stats()``.

        ``material_parallel_threads``: ``None`` runs the material pass on one thread;
        a positive integer builds a per-context Rayon pool with that many threads (default ``8``).
        Values ``<= 0`` are treated like ``None`` (serial).
        """
        self.width = screen_width
        self.height = screen_height
        if material_parallel_threads is not None and material_parallel_threads < 1:
            material_parallel_threads = None
        self._material_parallel_threads = material_parallel_threads
        self.auto_grow_buffers = auto_grow_buffers

        self.texture_buffer = TextureBufferPy(
            texture_buffer_size, growable=auto_grow_buffers
        )
        self.light_buffer = LightBufferPy()
        self.material_buffer = MaterialBufferPy(
            material_buffer_size, growable=auto_grow_buffers
        )
        self.vertex_buffer = VertexBufferPy(
            vertex_buffer_size,
            uv_buffer_size,
            vertex_2d_buffer_size,
            growable=auto_grow_buffers,
        )
        self.geometry_buffer: GeometryBufferPy = GeometryBufferPy(
            geometry_buffer_size, growable=auto_grow_buffers
        )
        self.geometry_buffer.add_point_3d(0, 0, node_id=0, material_id=0)
        self.primitive_buffer = PrimitiveBufferPy(
            primitive_buffer_size, growable=auto_grow_buffers
        )
        self.transform_buffer = TransformPackPy(
            transform_buffer_size, growable=auto_grow_buffers
        )
        self.drawing_buffer: DrawingBufferPy = DrawingBufferPy(
            max_row=self.height,
            max_col=self.width,
            material_parallel_threads=(
                0
                if self._material_parallel_threads is None
                else self._material_parallel_threads
            ),
        )

        self.global_bit_size = 4
        # self.drawing_buffer.set_bit_size_front(self.global_bit_size,self.global_bit_size,self.global_bit_size)
        # self.drawing_buffer.set_bit_size_back(self.global_bit_size,self.global_bit_size,self.global_bit_size)

        self.drawing_buffer.hard_clear(1000.0)
        self.roots_nodes: List[Union["TT3DNode", "TT2DNode"]] = []
        # the clock given to the shaders, see ``set_clock``
        self.clock_time: float | None = None
        self.clock_frame: int = -1

    def set_global_uniform(self, name: str, value) -> int:
        """
        Give a value to the uniform ``name`` of every shader that declares it.

        One call replaces a loop over the materials, for what is the same everywhere:
        the fog distance, the color of the night, a flash::

            rc.set_global_uniform("u_fog", 14.0)       # once
            rc.set_global_uniform("u_flash", amount)   # when it changes

        The shaders added later get the value too, in place of the one they were
        compiled with. Returns the number of shaders written now.

        A value given to one material after this call
        (``material_buffer.set_shader_uniform``) replaces the global one for that
        material, until the next ``set_global_uniform`` of the same name. A value of a
        node (``node.set_uniform``) always comes first.

        Raises ``TypeError``, and changes nothing, when a shader declares ``name``
        with another type.
        """
        return self.material_buffer.set_global_uniform(name, value)

    def set_clock(
        self,
        time: float,
        delta_time: float | None = None,
        frame: int | None = None,
    ) -> None:
        """
        Give the time of the frame to every shader: ``tt_Time``, ``tt_DeltaTime``, ``tt_Frame``.

        ``TT3DViewStandAlone`` calls it before each frame, with the time since the
        start: a shader that reads ``tt_Time`` needs no other call. With your own
        loop, call it once per frame before ``render``.

        Without ``delta_time``, it is the time since the previous call (0 the first
        time). Without ``frame``, the calls are counted from 0.

        A material whose time was set with ``material_buffer.set_shader_time`` keeps
        that time: use it for a material that runs on its own clock.
        """
        if delta_time is None:
            delta_time = 0.0 if self.clock_time is None else time - self.clock_time
        self.clock_frame = self.clock_frame + 1 if frame is None else frame
        self.clock_time = time
        self.material_buffer.set_clock(time, max(delta_time, 0.0), self.clock_frame)

    def update_wh(self, w, h):
        if w != self.width or h != self.height:
            self.width, self.height = w, h
            self.drawing_buffer = DrawingBufferPy(
                max_row=self.height,
                max_col=self.width,
                material_parallel_threads=(
                    0
                    if self._material_parallel_threads is None
                    else self._material_parallel_threads
                ),
            )
            # self.drawing_buffer.set_bit_size_front(self.global_bit_size,self.global_bit_size,self.global_bit_size)
            # self.drawing_buffer.set_bit_size_back(self.global_bit_size,self.global_bit_size,self.global_bit_size)
            self.drawing_buffer.hard_clear(1000.0)

    def clear_canvas(self):
        self.drawing_buffer.hard_clear(1000.0)

    def buffer_stats(self) -> dict[str, tuple[int, int]]:
        """
        How full each buffer is: ``{name: (used, capacity)}``.

        The names are the ones of the ``*_buffer_size`` arguments, without the suffix.
        ``primitive`` counts the primitives of the last rendered frame. With
        ``auto_grow_buffers`` a capacity is the room the buffer has now, which is larger
        than its starting size once it has grown; read the values after a few frames to
        pick the sizes of a context that must not grow.
        """
        vertices = self.vertex_buffer
        return {
            "vertex": (vertices.get_3d_len(), vertices.get_3d_capacity()),
            "uv": (vertices.get_uv_size(), vertices.get_uv_capacity()),
            "vertex_2d": (vertices.get_2d_len(), vertices.get_2d_capacity()),
            "geometry": (
                self.geometry_buffer.geometry_count(),
                self.geometry_buffer.capacity(),
            ),
            "primitive": (
                self.primitive_buffer.primitive_count(),
                self.primitive_buffer.capacity(),
            ),
            "transform": (
                self.transform_buffer.node_count(),
                self.transform_buffer.capacity(),
            ),
            "texture": (self.texture_buffer.size(), self.texture_buffer.capacity()),
            "material": (
                self.material_buffer.count(),
                self.material_buffer.capacity(),
            ),
        }

    def draw_text(
        self,
        row: int,
        col: int,
        text: str,
        front=(255, 255, 255),
        back=None,
        skip_spaces: bool = False,
    ) -> int:
        """
        Write text over the rendered picture; call it after ``render``, for example in
        ``post_render_step``.

        See ``DrawingBufferPy.draw_text``.
        """
        return self.drawing_buffer.draw_text(row, col, text, front, back, skip_spaces)

    def render(self, camera: GLMCamera):
        self.transform_buffer.set_view_matrix_glm(camera.view_matrix_2D)

        view_matrix_3d = glm.inverse(camera._rot) * glm.translate(-camera._pos)
        self.transform_buffer.set_view_matrix_3d(view_matrix_3d)
        # transform_buffer.set_view_matrix_3d(glm.inverse(camera._rot)) # camera.view_matrix_3D())
        # node_id = transform_buffer.add_node_transform(glm.translate(-camera._pos))#glm.mat4(1.0) )

        self.transform_buffer.set_projection_matrix(camera.perspective_matrix)
        self.light_buffer.update_view_space(view_matrix_3d)
        # tt_Near and tt_Far of the shaders that declare them
        self.material_buffer.set_camera_clip(camera.dist_min, camera.dist_max)

        # build the primitives in the primitive buffer using the projected geometry
        self.primitive_buffer.clear()

        self.process_dirty()

        build_primitives_py(
            self.geometry_buffer,
            self.vertex_buffer,
            self.transform_buffer,
            self.drawing_buffer,
            self.primitive_buffer,
        )
        # The rasterizer gets the materials: a cutout material is shaded there, to drop
        # the cells it leaves empty.
        raster_all_py(
            self.primitive_buffer,
            self.vertex_buffer,
            self.drawing_buffer,
            pass_filter="opaque",
            material_buffer=self.material_buffer,
            texture_buffer=self.texture_buffer,
            light_buffer=self.light_buffer,
        )
        if self._material_parallel_threads is None:
            apply_material_py(
                self.material_buffer,
                self.texture_buffer,
                self.vertex_buffer,
                self.primitive_buffer,
                self.drawing_buffer,
                pass_filter="opaque",
                light_buffer=self.light_buffer,
            )
        else:
            apply_material_py_parallel(
                self.material_buffer,
                self.texture_buffer,
                self.vertex_buffer,
                self.primitive_buffer,
                self.drawing_buffer,
                pass_filter="opaque",
                light_buffer=self.light_buffer,
            )

        raster_all_py(
            self.primitive_buffer,
            self.vertex_buffer,
            self.drawing_buffer,
            pass_filter="transparent",
            material_buffer=self.material_buffer,
            texture_buffer=self.texture_buffer,
            light_buffer=self.light_buffer,
        )
        apply_material_py(
            self.material_buffer,
            self.texture_buffer,
            self.vertex_buffer,
            self.primitive_buffer,
            self.drawing_buffer,
            pass_filter="transparent",
            light_buffer=self.light_buffer,
        )

    def to_textual_2(self, region: Region, prerender: bool = False) -> List[Strip]:
        """
        Export a region of the canvas as Textual strips.

        Args:
            region: Region of the canvas, in cells.
            prerender: Give Textual the rendered text of each row instead of its
                segments (see ``tt3de.textual.prerendered_strip``). Only valid for
                a truecolor console: pass ``console_is_truecolor(console)``.
        """
        width = region.width
        max_x = region.x + width
        max_y = region.y + region.height
        if prerender and PRERENDER_SUPPORTED:
            return [
                PrerenderedStrip(ansi, width)
                for ansi in self.drawing_buffer.to_textual_ansi(
                    region.x, max_x, region.y, max_y
                )
            ]
        return [
            Strip(line, width)
            for line in self.drawing_buffer.to_textual_strips(
                region.x, max_x, region.y, max_y
            )
        ]

    def process_dirty(self):
        for elem in self.roots_nodes:
            elem.sync_in_context(self)

    def append_root(self, elem: Union["TT3DNode", "TT2DNode"]):
        """
        Append a 2D or 3D node to the render context.

        This will call the "insert_in" method on the object you are appending and
        recursively on all its children. The buffers grow when the node needs more
        room. If the context was created with ``auto_grow_buffers=False`` and a
        buffer is too small, an error is raised and nothing of the node stays in the
        context.
        """
        from tt3de.tt_2dnodes import insert_with_rollback

        insert_with_rollback(elem, self)
        self.roots_nodes.append(elem)

    def remove_root(self, elem: Union["TT3DNode", "TT2DNode"]):
        """
        Remove a node added with ``append_root``, with all its children.

        The nodes stop being drawn from the next render. Their vertices, UVs,
        geometries and transforms are released, and reused by the nodes inserted
        later. The node can be appended again.

        To remove a node that is not a root, use ``node.remove()`` or
        ``parent.remove_child(node)``.
        """
        self.roots_nodes.remove(elem)
        elem.remove_from(self)
