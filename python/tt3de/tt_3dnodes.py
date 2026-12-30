# -*- coding: utf-8 -*-
from typing import List, Optional, Tuple

from pyglm import glm

from tt3de.points import Point2D, Point3D
from tt3de.render_context_rust import RustRenderContext
from tt3de.tt_2dnodes import (
    DirtyProcessor,
    TreeNode,
    WithMaterialID,
    absolute_triangles,
    add_node_transform,
    check_geometry_room,
    own_geometry,
    take_3d_vertices,
    take_triangles,
    take_uvs,
)
from tt3de.utils import p2d_tovec2, random_node_id


class TT3DNode(TreeNode, DirtyProcessor):
    def __init__(self, name: str | None = None, transform: Optional[glm.mat4] = None):
        if name is None:
            name = f"Node3D_{random_node_id()}"
        super().__init__(name=name)
        self.name = name if name is not None else random_node_id()

        self.local_transform: glm.mat4 = (
            transform if transform is not None else glm.mat4(1.0)
        )
        self.global_transform_dirty: bool = True
        self.global_transform_matrix: glm.mat4 = self.local_transform
        self.elements: List[TT3DNode] = []
        self.parent: TT3DNode = None
        self._billboard: str | None = None

    @property
    def billboard(self) -> str | None:
        """
        How the node turns to the camera by itself: ``"upright"``, ``"screen"`` or ``None``.

        With a billboard, the engine replaces the rotation of the node at each render;
        the position and the scale of its transform are kept, and nothing is computed
        in Python.

        - ``"upright"``: the node turns around its Y axis only. It stays vertical when
          the camera looks up or down: characters, trees, pickups on a floor.
        - ``"screen"``: the node is always parallel to the screen: particles, halos,
          labels.
        - ``None`` (default): the node follows its transform.

        The geometry of the node is turned around the origin of the node, so build it
        around its anchor: for example a quad from ``(-0.5, 0)`` to ``(0.5, 1)`` stands
        on its position. ``TT3DSprite`` does this. The children of the node are not
        turned: give them their own ``billboard``.
        """
        return self._billboard

    @billboard.setter
    def billboard(self, mode: str | None) -> None:
        if mode not in (None, "upright", "screen"):
            raise ValueError(
                f'unknown billboard mode {mode!r}: use "upright", "screen" or None'
            )
        self._billboard = mode
        if self.rc is not None and self.node_id is not None:
            self.rc.transform_buffer.set_node_billboard(self.node_id, mode)

    def add_child(self, child: "TT3DNode"):  # type: ignore
        """
        Adds a child element to the list of elements.

        When this node is already in a render context, the child is inserted in it
        right away.

        Args:
            child: The child element to be added.
        """
        child.global_transform_dirty = True
        super().add_child(child)

    def global_transform(self) -> glm.mat4:
        return self.global_transform_matrix

    def to_global_transform(self) -> glm.mat4:
        if self.parent is not None:
            return self.parent.global_transform() * self.local_transform
        else:
            return self.local_transform

    def __recalc_global_transform(self):
        self.global_transform_matrix = self.to_global_transform()

    def set_local_transform(self, transform: glm.mat4):
        self.local_transform = transform
        self.global_transform_dirty = True

    def apply_transform(self, transform: glm.mat4):
        self.local_transform = transform * self.local_transform
        self.global_transform_dirty = True

    def sync_in_context(self, rc: "RustRenderContext"):
        if self.global_transform_dirty:
            assert self.node_id is not None
            self.__recalc_global_transform()
            rc.transform_buffer.set_node_transform(
                self.node_id, self.global_transform_matrix
            )
            self.global_transform_dirty = False
            for child in self.elements:
                child.global_transform_dirty = True

        for child in self.elements:
            child.sync_in_context(rc)

    def insert_in(self, rc: "RustRenderContext"):
        """
        Inserts the node in the render context.

        This function will add the node's transform to the render context's transform
        buffer and recursively insert all child elements. Also setting the node_id
        attribute and rc attribute.
        """
        if self.node_id is not None:
            raise ValueError("Already inserted in context")
        self.node_id = add_node_transform(rc, self.global_transform_matrix)
        self.rc = rc
        self.global_transform_dirty = True
        if self._billboard is not None:
            rc.transform_buffer.set_node_billboard(self.node_id, self._billboard)

        for e in self.elements:
            e.insert_in(rc)


class TT3DPolygonFan(WithMaterialID, TT3DNode):
    def __init__(
        self,
        name: str | None = None,
        transform: Optional[glm.mat4] = None,
        material_id=0,
    ):
        if name is None:
            name = f"PolygonFan_{random_node_id()}"
        super().__init__(name=name, transform=transform, material_id=material_id)
        self.vertex_list: List[Point3D] = []
        self.uvmap: List[tuple[Point2D, Point2D, Point2D]] = []
        self.geom_id = None
        self.transparent: bool = False

    def insert_in(self, rc: "RustRenderContext"):
        super().insert_in(rc)

        start_idx = None
        for p3d in self.vertex_list:
            vertex_idx = rc.vertex_buffer.add_3d_vertex(p3d.x, p3d.y, p3d.z)
            if start_idx is None:
                start_idx = vertex_idx

        start_uv = None
        for uva, uvb, uvc in self.uvmap:
            idx = rc.vertex_buffer.add_uv(
                p2d_tovec2(uva), p2d_tovec2(uvb), p2d_tovec2(uvc)
            )
            if start_uv is None:
                start_uv = idx

        # rc.geometry_buffer.add_line3d(start_idx, self.node_id, self.material_id, 0)
        # rc.geometry_buffer.add_line3d(start_idx+1, self.node_id, self.material_id, 0)
        self.geom_id = rc.geometry_buffer.add_polygon_3d(
            start_idx,
            len(self.vertex_list) - 2,
            self.node_id,
            self.material_id,
            start_uv,
            self.transparent,
        )


class TT3DPolygon(WithMaterialID, TT3DNode):
    def __init__(
        self,
        name: str | None = None,
        transform: Optional[glm.mat4] = None,
        material_id=0,
    ):
        super().__init__(name=name, transform=transform, material_id=material_id)
        self.vertex_list: List[Point3D] = []
        self.triangles: List[Tuple[int, int, int]] = []
        self.uvmap: List[tuple[Point2D, Point2D, Point2D]] = []
        self.geom_id = None
        self.flipped_normals: bool = False
        self.transparent: bool = False
        # index of the UV triplet of the first triangle, once in a render context
        self.uv_start: int | None = None

    def insert_in(self, rc: "RustRenderContext"):
        super().insert_in(rc)
        if self.geom_id is not None:
            raise ValueError("Already inserted in GeometryBuffer")
        assert rc.geometry_buffer is not None
        assert self.node_id is not None

        check_geometry_room(rc)
        # insert all vertices
        start_idx = take_3d_vertices(self, rc, self.vertex_list)

        # insert all triangles
        triangle_count = len(self.triangles)
        assert triangle_count == len(self.uvmap)
        normals = []
        for idx_a, idx_b, idx_c in self.triangles:
            pa = self.vertex_list[idx_a]
            pb = self.vertex_list[idx_b]
            pc = self.vertex_list[idx_c]
            ab = glm.vec3(pb.x - pa.x, pb.y - pa.y, pb.z - pa.z)
            ac = glm.vec3(pc.x - pa.x, pc.y - pa.y, pc.z - pa.z)
            normal = glm.normalize(glm.cross(ab, ac))
            if self.flipped_normals:
                normal = -normal
            normals.append((normal.x, normal.y, normal.z))
        start_uv, triangle_start = take_triangles(
            self,
            rc,
            absolute_triangles(start_idx, len(self.vertex_list), self.triangles),
            [
                ((uva.x, uva.y), (uvb.x, uvb.y), (uvc.x, uvc.y))
                for uva, uvb, uvc in self.uvmap
            ],
            normals,
        )
        self.uv_start = start_uv
        self.geom_id = rc.geometry_buffer.add_polygon_3d(
            start_idx,
            len(self.vertex_list),
            start_uv,
            triangle_start,
            triangle_count,
            self.node_id,
            self.material_id,
            self.transparent,
        )
        own_geometry(self, rc)


class TT3DSprite(TT3DPolygon):
    """
    A picture on one quad that faces the camera: an enemy, a tree, a pickup.

    ::

        enemy = TT3DSprite(
            material_id=guard_material,   # a material that draws the sprite sheet
            size=(1.0, 1.6),              # in world units
            frames=(4, 2),                # 4 columns and 2 rows of pictures
        )
        rc.append_root(enemy)

        enemy.position = glm.vec3(3.0, 0.0, 7.0)   # where its feet are
        enemy.frame = 5                            # second row, second picture

    - ``size``: width and height in world units.
    - ``anchor``: the point of the picture that is at ``position``, from ``(0, 0)``
      (bottom left) to ``(1, 1)`` (top right). The default ``(0.5, 0)`` is the middle
      of the bottom edge: the sprite stands on its position.
    - ``frames``: columns and rows of the sprite sheet, ``(1, 1)`` for one picture.
      ``frame`` counts from the top left picture, row by row. The first row of the
      texture is the top of the picture, as in an image file.
    - ``flip_x``: mirror the picture, for a character that walks the other way.
    - ``billboard``: ``"upright"`` (default), ``"screen"`` or ``None``, see
      ``TT3DNode.billboard``. The sprite turns around its anchor.
    - ``transparent``: the sprite is drawn in the transparent pass (default), so the
      half cells of its outline are blended with what is behind.

    The material decides what is drawn. Give it ``cutout=True`` so that the empty
    part of the picture hides nothing: ``TT3DSprite.texture_material`` builds one from
    a texture, without a shader. With a TTSL shader, sample the texture at
    ``tt_TexCoord0`` and ``tt_TexCoord1``: they already cover the current frame only.
    ``set_uniform`` gives one sprite its own value of a uniform.

    ``position`` and ``size`` write the transform of the node; use them, or
    ``set_local_transform``, not both.
    """

    def __init__(
        self,
        material_id: int = 0,
        size: tuple[float, float] = (1.0, 1.0),
        anchor: tuple[float, float] = (0.5, 0.0),
        position: Optional[glm.vec3] = None,
        frames: tuple[int, int] = (1, 1),
        frame: int = 0,
        flip_x: bool = False,
        billboard: str | None = "upright",
        transparent: bool = True,
        name: str | None = None,
    ):
        super().__init__(name=name, material_id=material_id)
        columns, rows = frames
        if columns < 1 or rows < 1:
            raise ValueError(f"frames must be at least (1, 1), got {frames!r}")
        self.frames = (int(columns), int(rows))
        self.anchor = (float(anchor[0]), float(anchor[1]))
        self._frame = self._checked_frame(frame)
        self._flip_x = bool(flip_x)
        self._position = glm.vec3(position) if position is not None else glm.vec3(0.0)
        self._size = glm.vec2(size[0], size[1])
        self.transparent = transparent
        self.billboard = billboard

        ax, ay = self.anchor
        self.vertex_list = [
            Point3D(-ax, -ay, 0.0),
            Point3D(1.0 - ax, -ay, 0.0),
            Point3D(1.0 - ax, 1.0 - ay, 0.0),
            Point3D(-ax, 1.0 - ay, 0.0),
        ]
        self.triangles = [(0, 1, 2), (0, 2, 3)]
        self.uvmap = self._frame_uvs()
        self._place()

    @staticmethod
    def texture_material(
        rc: "RustRenderContext", texture_idx: int, cutout: bool = True
    ) -> int:
        """
        Add a material that draws a texture on sprites, without a shader.

        Two texels per cell with the half block ``▀``; the texels with alpha 0 are
        empty and, with ``cutout``, hide nothing. Returns the material index.
        """
        from tt3de.tt3de import find_glyph_indices_py, materials, toglyphmethod

        return rc.material_buffer.add_base_texture(
            materials.BaseTexturePy(
                albedo_texture_idx=texture_idx,
                front_uv_0=True,
                back_uv_0=False,
                glyph_method=toglyphmethod.ToGlyphMethodPyStatic(
                    find_glyph_indices_py("▀")
                ),
                blend_mode="alpha_blend",
                glyph_policy="replace_from_shader",
                cutout=cutout,
            )
        )

    @property
    def position(self) -> glm.vec3:
        """Where the anchor of the sprite is, in the space of its parent."""
        return glm.vec3(self._position)

    @position.setter
    def position(self, value: glm.vec3) -> None:
        self._position = glm.vec3(value)
        self._place()

    @property
    def size(self) -> glm.vec2:
        """Width and height of the picture, in world units."""
        return glm.vec2(self._size)

    @size.setter
    def size(self, value) -> None:
        self._size = glm.vec2(value[0], value[1])
        self._place()

    @property
    def frame(self) -> int:
        """The picture of the sheet that is shown, from 0 at the top left."""
        return self._frame

    @frame.setter
    def frame(self, value: int) -> None:
        value = self._checked_frame(value)
        if value != self._frame:
            self._frame = value
            self._update_uvs()

    @property
    def flip_x(self) -> bool:
        """``True`` to mirror the picture left to right."""
        return self._flip_x

    @flip_x.setter
    def flip_x(self, value: bool) -> None:
        if bool(value) != self._flip_x:
            self._flip_x = bool(value)
            self._update_uvs()

    def _checked_frame(self, frame: int) -> int:
        count = self.frames[0] * self.frames[1]
        if not 0 <= frame < count:
            raise ValueError(
                f"frame {frame} is not in the sheet: it has {count} frames "
                f"({self.frames[0]} columns, {self.frames[1]} rows)"
            )
        return int(frame)

    def _place(self) -> None:
        self.set_local_transform(
            glm.translate(self._position)
            * glm.scale(glm.vec3(self._size.x, self._size.y, 1.0))
        )

    def _frame_uvs(self) -> List[tuple[Point2D, Point2D, Point2D]]:
        """UVs of the two triangles, for the current frame."""
        columns, rows = self.frames
        column, row = self._frame % columns, self._frame // columns
        left, right = column / columns, (column + 1) / columns
        if self._flip_x:
            left, right = right, left
        # the first row of the texture (v = 0) is the top of the picture
        top, bottom = row / rows, (row + 1) / rows
        return [
            (Point2D(left, bottom), Point2D(right, bottom), Point2D(right, top)),
            (Point2D(left, bottom), Point2D(right, top), Point2D(left, top)),
        ]

    def _update_uvs(self) -> None:
        self.uvmap = self._frame_uvs()
        if self.rc is not None and self.uv_start is not None:
            self.rc.vertex_buffer.set_uvs(
                self.uv_start,
                [((a.x, a.y), (b.x, b.y), (c.x, c.y)) for a, b, c in self.uvmap],
            )


class TT3DPoint(WithMaterialID, TT3DNode):
    def __init__(
        self,
        name: str | None = None,
        transform: Optional[glm.mat4] = None,
        material_id=0,
    ):
        super().__init__(name=name, transform=transform, material_id=material_id)
        self.vertex_list: List[Point3D] = []
        self.uvmap: List[tuple[Point2D, Point2D, Point2D]] = []
        self.geom_id = None
        self.transparent: bool = False

    def insert_in(self, rc: "RustRenderContext"):
        super().insert_in(rc)
        assert self.node_id is not None

        assert self.vertex_list
        assert self.uvmap
        check_geometry_room(rc)
        start_idx = take_3d_vertices(self, rc, self.vertex_list)
        start_uv = take_uvs(
            self,
            rc,
            [
                ((uva.x, uva.y), (uvb.x, uvb.y), (uvc.x, uvc.y))
                for uva, uvb, uvc in self.uvmap
            ],
        )
        self.geom_id = rc.geometry_buffer.add_point_3d(
            start_idx, start_uv, self.node_id, self.material_id, self.transparent
        )
        own_geometry(self, rc)


class TT3DLine(WithMaterialID, TT3DNode):
    def __init__(
        self,
        name: str | None = None,
        transform: Optional[glm.mat4] = None,
        material_id=0,
    ):
        super().__init__(name=name, transform=transform, material_id=material_id)
        self.vertex_list: List[Point3D] = []
        self.segment_uv: List[Tuple[Point2D, Point2D]] = []
        self.geom_id = None
        self.transparent: bool = False

    def insert_in(self, rc: "RustRenderContext"):
        super().insert_in(rc)
        check_geometry_room(rc)
        start = take_3d_vertices(self, rc, self.vertex_list)
        self.vertex_indices = list(range(start, start + len(self.vertex_list)))
        uv_start = take_uvs(
            self,
            rc,
            [
                ((uva.x, uva.y), (uvb.x, uvb.y), (0.0, 0.0))
                for uva, uvb in self.segment_uv
            ],
        )
        self.segment_idx = list(range(uv_start, uv_start + len(self.segment_uv)))
        assert self.node_id is not None
        self.geom_id = rc.geometry_buffer.add_line3d(
            start,
            len(self.vertex_list),
            uv_start,
            self.node_id,
            self.material_id,
            self.transparent,
        )
        own_geometry(self, rc)
