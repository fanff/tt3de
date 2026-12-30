# -*- coding: utf-8 -*-
import math
from typing import Callable, List, Optional, Tuple

from pyglm import glm

from typing import TYPE_CHECKING


if TYPE_CHECKING:
    from tt3de.render_context_rust import RustRenderContext

from tt3de.points import Point2D, Point3D
from tt3de.utils import random_node_id


def insert_with_rollback(node: "TreeNode", rc: "RustRenderContext") -> None:
    """Insert ``node`` in ``rc``; if a buffer is full, release what it took and raise."""
    # Checked first: the rollback below must not release a node that was already in.
    pending = [node]
    while pending:
        current = pending.pop()
        if current.node_id is not None:
            raise ValueError("Already inserted in context")
        pending.extend(current.elements)
    try:
        node.insert_in(rc)
    except Exception:
        node.remove_from(rc)
        raise


def add_node_transform(rc: "RustRenderContext", matrix: glm.mat4) -> int:
    """Take a slot of the transform buffer, or raise when a fixed buffer has none left."""
    if rc.transform_buffer.is_full():
        raise RuntimeError(
            f"the transform buffer is full ({rc.transform_buffer.capacity()} nodes): "
            "create the view or the render context with a larger transform_buffer_size, "
            "or with auto_grow_buffers=True"
        )
    return rc.transform_buffer.add_node_transform(matrix)


def check_geometry_room(rc: "RustRenderContext") -> None:
    """Raise when a fixed geometry buffer cannot take one more geometry."""
    if rc.geometry_buffer.is_full():
        raise RuntimeError(
            f"the geometry buffer is full ({rc.geometry_buffer.capacity()} geometries): "
            "create the view or the render context with a larger geometry_buffer_size, "
            "or with auto_grow_buffers=True"
        )


class TreeNode:
    def __init__(self, name: str | None = None):
        self.name: str = name if name is not None else random_node_id()
        self.elements: List[TreeNode] = []

        # will be set when added to a parent node
        self.parent: TreeNode = None
        self.rc: "RustRenderContext" = None
        # will be set when inserted in the render context
        self.node_id: int | None = None
        # one callback per range this node took in the buffers of the render context
        self._releases: List[Callable[[], None]] = []

    def add_child(self, child: "TreeNode"):
        """
        Adds a child element to the list of elements.

        When this node is already in a render context, the child (and its own
        children) is inserted in it right away, and is drawn from the next frame.

        Args:
            child: The child element to be added.
        """
        child.parent = self
        self.elements.append(child)
        if self.rc is not None and child.node_id is None:
            try:
                insert_with_rollback(child, self.rc)
            except Exception:
                self.elements.remove(child)
                child.parent = None
                raise

    def remove_child(self, child: "TreeNode"):
        """
        Removes a child from this node, and from the render context if it is in one.

        The child and its own children stop being drawn, and what they took in the
        buffers of the render context (vertices, UVs, geometry, transform) is free for
        other nodes. The child keeps its children and can be added again later.
        """
        self.elements.remove(child)
        child.parent = None
        if child.rc is not None:
            child.remove_from(child.rc)

    def remove(self):
        """
        Removes this node from its parent, or from the render context if it is a root.

        See ``remove_child``. Does nothing for a node that is in neither.
        """
        if self.parent is not None:
            self.parent.remove_child(self)
        elif self.rc is not None:
            self.rc.remove_root(self)

    def remove_from(self, rc: "RustRenderContext"):
        """
        Releases what this node and its children took in the render context.

        This is the counterpart of ``insert_in``. It does not detach the node from
        its parent: call ``remove``, ``remove_child`` or ``rc.remove_root`` instead.
        """
        for child in self.elements:
            child.remove_from(rc)
        for release in reversed(self._releases):
            release()
        self._releases.clear()
        if self.node_id is not None:
            rc.transform_buffer.remove_node_transform(self.node_id)
        self.node_id = None
        self.rc = None

    def parent_chain_iterator(self):
        current = self.parent
        while current is not None:
            yield current
            current = current.parent


class DirtyProcessor:
    def sync_in_context(self, rc: "RustRenderContext"):
        pass


# The helpers below take a range in a buffer of the render context for a node, and
# record how to give it back when the node is removed (see ``TreeNode.remove_from``).


def take_2d_vertices(
    node: TreeNode, rc: "RustRenderContext", points: List[Point3D]
) -> int:
    """Add the points as contiguous 2D vertices; returns the index of the first one."""
    count = len(points)
    start = rc.vertex_buffer.add_2d_vertices([(p.x, p.y, p.z) for p in points])
    node._releases.append(lambda: rc.vertex_buffer.free_2d_vertices(start, count))
    return start


def take_3d_vertices(
    node: TreeNode, rc: "RustRenderContext", points: List[Point3D]
) -> int:
    """Add the points as contiguous 3D vertices; returns the index of the first one."""
    count = len(points)
    start = rc.vertex_buffer.add_3d_vertices([(p.x, p.y, p.z) for p in points])
    node._releases.append(lambda: rc.vertex_buffer.free_3d_vertices(start, count))
    return start


def take_uvs(node: TreeNode, rc: "RustRenderContext", uvs: list) -> int:
    """Add contiguous UV triplets ``((u, v), (u, v), (u, v))``; returns the first index."""
    count = len(uvs)
    start = rc.vertex_buffer.add_uvs(uvs)
    node._releases.append(lambda: rc.vertex_buffer.free_uvs(start, count))
    return start


def take_triangles(
    node: TreeNode, rc: "RustRenderContext", triangles: list, uvs: list, normals: list
) -> Tuple[int, int]:
    """Add contiguous triangles with their UVs and normals: ``(uv_start, triangle_start)``."""
    count = len(triangles)
    uv_start, triangle_start = rc.vertex_buffer.add_triangles(triangles, uvs, normals)
    node._releases.append(
        lambda: rc.vertex_buffer.free_triangles(uv_start, triangle_start, count)
    )
    return uv_start, triangle_start


def absolute_triangles(start: int, vertex_count: int, triangles: list) -> list:
    """
    Triangles as indices in the vertex buffer, from indices in the vertex list of a node.

    A negative index counts from the end of the list, as in Python (some model files
    use that).
    """
    return [
        tuple(start + (i if i >= 0 else vertex_count + i) for i in triangle)
        for triangle in triangles
    ]


def own_geometry(node: TreeNode, rc: "RustRenderContext") -> None:
    """Record that ``node.geom_id`` must be removed from the geometry buffer with the node."""
    geom_id = node.geom_id

    def release():
        rc.geometry_buffer.remove_geometry(geom_id)
        node.geom_id = None

    node._releases.append(release)


class Transform2DMixin:
    """
    Mixin that assumes the class has:
        self.local_transform: glm.mat4
    and provides position / rotation / scale properties.

    No extra storage: everything lives in the mat4.
    """

    # --- Position ---------------------------------------------------------
    @property
    def position(self) -> glm.vec3:
        t = self.local_transform
        return glm.vec3(t[3].x, t[3].y, t[3].z)

    @position.setter
    def position(self, value: glm.vec3) -> None:
        t = self.local_transform
        t[3].x = value.x
        t[3].y = value.y
        t[3].z = value.z
        self.local_transform = t
        self.global_transform_dirty = True

    @property
    def scale(self) -> glm.vec2:
        m = self.local_transform
        # lengths of the basis vectors (first two columns)
        sx = glm.length(glm.vec2(m[0].x, m[0].y))
        sy = glm.length(glm.vec2(m[1].x, m[1].y))
        return glm.vec2(sx, sy)

    @scale.setter
    def scale(self, value: glm.vec2) -> None:
        m = self.local_transform
        angle = self.rotation  # keep current rotation
        c, s = math.cos(angle), math.sin(angle)

        # rebuild first two columns from rotation * scale (no shear)
        m[0].x = value.x * c
        m[0].y = value.x * s
        m[1].x = -value.y * s
        m[1].y = value.y * c

        self.local_transform = m
        self.global_transform_dirty = True

    @property
    def rotation(self) -> float:
        """Rotation in Radians."""
        m = self.local_transform
        # assuming no shear; extract angle from first column
        return math.atan2(m[0].y, m[0].x)

    @rotation.setter
    def rotation(self, angle: float) -> None:
        m = self.local_transform
        scale = self.scale  # keep current scale
        c, s = math.cos(angle), math.sin(angle)

        m[0].x = scale.x * c
        m[0].y = scale.x * s
        m[1].x = -scale.y * s
        m[1].y = scale.y * c

        self.local_transform = m
        self.global_transform_dirty = True


class TT2DNode(TreeNode, DirtyProcessor, Transform2DMixin):
    def __init__(self, name: str | None = None, transform: Optional[glm.mat4] = None):
        super().__init__(name=name)

        self.local_transform: glm.mat4 = (
            transform if transform is not None else glm.mat4(1.0)
        )

        self.global_transform_dirty: bool = True
        self.global_transform_matrix: glm.mat4 = self.local_transform

        # will be set when added to a parent node
        # declared here for type checking purposes
        self.elements: List[TT2DNode] = []
        self.parent: TT2DNode = None

    def add_child(self, child: "TT2DNode"):  # type: ignore
        """
        Adds a child element to the list of elements.

        Args:
            child: The child element to be added.
        """
        # set before the child is inserted, as inserting reads it
        child.global_transform_dirty = True
        # call the super add_child to set the parent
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

    def get_position(self) -> glm.vec3:
        pos_vec = self.global_transform_matrix[3]
        return glm.vec3(pos_vec.x, pos_vec.y, pos_vec.z)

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

    def insert_in(
        self,
        rc: "RustRenderContext",
    ):
        if self.node_id is not None:
            raise ValueError("Already inserted in context")
        self.node_id = add_node_transform(rc, self.global_transform_matrix)
        self.rc = rc
        self.global_transform_dirty = True

        for e in self.elements:
            e.insert_in(rc)


class WithMaterialID(DirtyProcessor):
    def __init__(self, material_id=0, **kwargs):
        super().__init__(**kwargs)
        self.material_id = material_id
        self.dirty_material = True
        self.transparent: bool = False
        # will be set when inserted in the render context
        self.geom_id = None
        # values of uniforms for this node only, see ``set_uniform``
        self._uniforms: dict = {}

    def insert_in(self, rc: "RustRenderContext"):
        super().insert_in(rc)
        self._send_uniforms(rc, self.material_id)

    def remove_from(self, rc: "RustRenderContext"):
        if self._uniforms and self.node_id is not None:
            # the next node that takes this id must not get these values
            _forget_node_uniforms(rc, self.material_id, self.node_id)
        super().remove_from(rc)
        # so that the material is sent again if the node is inserted again
        self.dirty_material = True

    def set_uniform(self, name: str, value) -> None:
        """
        Give a uniform of the shader a value for this node only.

        The other nodes drawn with the same material keep the value of the material
        (``material_buffer.set_shader_uniform``), so one material is enough for many
        objects that differ by a color, a frame number or a flash::

            enemy.set_uniform("u_flash", 1.0)      # this enemy only
            enemy.clear_uniform("u_flash")         # back to the value of the material

        ``value`` is a bool, an int, a float or a ``glm.vec2`` / ``vec3`` / ``vec4``, of
        the type the shader declares. It can be set before the node is in a render
        context, and it follows the node when its material changes. Children do not
        get it.

        On a node that is in a render context, raises ``KeyError`` for a name the
        shader does not declare, ``TypeError`` for a value of the wrong type and
        ``ValueError`` when the material is not a shader; the node then keeps the
        value it had. Before that, the same errors are raised when the node is
        inserted.
        """
        if self.rc is not None and self.node_id is not None:
            self.rc.material_buffer.set_node_uniform(
                self.material_id, self.node_id, name, value
            )
        self._uniforms[name] = value

    def get_uniform(self, name: str):
        """The value ``set_uniform`` gave to ``name``, or ``None``: the one of the material."""
        return self._uniforms.get(name)

    def clear_uniform(self, name: str | None = None) -> None:
        """
        Remove the value of ``name`` for this node, or all of them without ``name``.

        The node is drawn with the values of its material again.
        """
        if name is None:
            self._uniforms.clear()
        else:
            self._uniforms.pop(name, None)
        if self.rc is not None and self.node_id is not None:
            _forget_node_uniforms(self.rc, self.material_id, self.node_id, name)

    def _send_uniforms(self, rc: "RustRenderContext", material_id: int) -> None:
        """Give the uniforms of this node to ``material_id``: all of them, or none."""
        if not self._uniforms or self.node_id is None:
            return
        try:
            for name, value in self._uniforms.items():
                rc.material_buffer.set_node_uniform(
                    material_id, self.node_id, name, value
                )
        except Exception:
            _forget_node_uniforms(rc, material_id, self.node_id)
            raise

    def sync_in_context(self, rc: "RustRenderContext"):
        assert isinstance(self.geom_id, int)
        if self.dirty_material:
            rc.geometry_buffer.update_geometry_material(
                self.geom_id,
                self.material_id,
            )
            self.dirty_material = False
        super().sync_in_context(rc)

    def set_material_id(self, material_id: int):
        """
        Draw this node with another material, from the next render.

        The uniforms of the node (``set_uniform``) go with it: the new material must
        declare them, or the error of ``set_uniform`` is raised and nothing changes.
        """
        if self.material_id != material_id:
            if self.rc is not None and self.node_id is not None:
                self._send_uniforms(self.rc, material_id)
                if self._uniforms:
                    _forget_node_uniforms(self.rc, self.material_id, self.node_id)
            self.material_id = material_id
            self.dirty_material = True


def _forget_node_uniforms(
    rc: "RustRenderContext", material_id: int, node_id: int, name: str | None = None
) -> None:
    """Remove the values of a node from a material; nothing to do if it is not a shader."""
    try:
        rc.material_buffer.clear_node_uniforms(material_id, node_id, name)
    except ValueError:
        pass


class TT2DPoints(WithMaterialID, TT2DNode):
    def __init__(
        self,
        name: str | None = None,
        transform: Optional[glm.mat4] = None,
        point_list: List[Point3D] | None = None,
        material_id: int = 0,
    ):
        super().__init__(name=name, transform=transform, material_id=material_id)

        self.point_list: List[Point3D] = point_list if point_list is not None else []
        self.dirty_points = False

    def insert_in(self, rc: "RustRenderContext"):
        super().insert_in(rc)
        assert self.node_id is not None

        check_geometry_room(rc)
        start = take_2d_vertices(self, rc, self.point_list)
        self.allocated_verts = len(self.point_list)
        self.vert_idx = list(range(start, start + self.allocated_verts))

        self.geom_id = rc.geometry_buffer.add_points_2d(
            start,
            self.allocated_verts,
            0,
            self.node_id,
            self.material_id,
            self.transparent,
        )
        own_geometry(self, rc)


class TT2DLines(TT2DNode):
    def __init__(
        self,
        name: str | None = None,
        transform: Optional[glm.mat4] = None,
        point_list: List[Point3D] | None = None,
        segment_uv: List[Tuple[Point2D, Point2D]] | None = None,
        material_id=0,
    ):
        super().__init__(name=name, transform=transform)
        self.point_list: List[Point3D] = point_list if point_list is not None else []
        self.segment_uv: List[Tuple[Point2D, Point2D]] = (
            segment_uv
            if segment_uv is not None
            else [
                (Point2D(0.0, 0.0), Point2D(1.0, 1.0))
                for _ in range(len(self.point_list) - 1)
            ]
        )
        self.material_id = material_id
        self.transparent: bool = False

        # will be set when inserted in the render context
        self.geom_id = None
        self.vertex_indices: List[int] = []

    def insert_in(self, rc: "RustRenderContext"):
        super().insert_in(rc)
        assert self.node_id is not None
        check_geometry_room(rc)
        # insert all points as vertices
        start = take_2d_vertices(self, rc, self.point_list)
        self.vertex_indices = list(range(start, start + len(self.point_list)))
        uv_start = take_uvs(
            self,
            rc,
            [
                ((uva.x, uva.y), (uvb.x, uvb.y), (0.0, 0.0))
                for uva, uvb in self.segment_uv
            ],
        )
        self.segment_idx = list(range(uv_start, uv_start + len(self.segment_uv)))

        self.geom_id = rc.geometry_buffer.add_line2d(
            start,
            len(self.point_list),
            uv_start,
            self.node_id,
            self.material_id,
            self.transparent,
        )
        own_geometry(self, rc)


class TT2DPolygon(WithMaterialID, TT2DNode):
    def __init__(
        self,
        name: str | None = None,
        transform: Optional[glm.mat4] = None,
        point_list: List[Point3D] | None = None,
        triangles: List[Tuple[int, int, int]] | None = None,
        uvmap: List[Tuple[Point2D, Point2D, Point2D]] | None = None,
        material_id=0,
    ):
        super().__init__(name=name, transform=transform, material_id=material_id)

        self.vertex_list: List[Point3D] = point_list if point_list is not None else []
        self.triangles: List[Tuple[int, int, int]] = (
            triangles if triangles is not None else []
        )
        self.uvmap: List[Tuple[Point2D, Point2D, Point2D]] = (
            uvmap if uvmap is not None else []
        )
        # will be set when inserted in the render context
        self.geom_id = None

    def insert_in(self, rc: "RustRenderContext"):
        super().insert_in(rc)
        assert self.node_id is not None

        check_geometry_room(rc)
        # add all points as vertices
        start = take_2d_vertices(self, rc, self.vertex_list)
        self.vertex_indices = list(range(start, start + len(self.vertex_list)))

        # insert all triangles
        triangle_count = len(self.triangles)
        assert triangle_count == len(self.uvmap)
        start_uv, triangle_start = take_triangles(
            self,
            rc,
            absolute_triangles(start, len(self.vertex_list), self.triangles),
            [
                ((uva.x, uva.y), (uvb.x, uvb.y), (uvc.x, uvc.y))
                for uva, uvb, uvc in self.uvmap
            ],
            [(0.0, 0.0, 1.0)] * triangle_count,
        )

        self.geom_id = rc.geometry_buffer.add_polygon2d(
            start,
            len(self.vertex_indices),
            start_uv,
            triangle_start,
            triangle_count,
            self.node_id,
            self.material_id,
            self.transparent,
        )
        own_geometry(self, rc)


class TT2DUnitSquare(TT2DPolygon):
    def __init__(
        self,
        name: str | None = None,
        transform: Optional[glm.mat4] = None,
        material_id=0,
        centered: bool = False,
    ):
        shift = Point3D(-0.5, -0.5, 0.0) if centered else Point3D(0.0, 0.0, 0.0)
        super().__init__(
            name=name,
            transform=transform,
            point_list=[
                Point3D(0.0, 0.0, 0.0) + shift,
                Point3D(1.0, 0.0, 0.0) + shift,
                Point3D(1.0, 1.0, 0.0) + shift,
                Point3D(0.0, 1.0, 0.0) + shift,
            ],
            triangles=[(0, 1, 2), (2, 3, 0)],
            uvmap=[
                (Point2D(0.0, 0.0), Point2D(1.0, 0.0), Point2D(1.0, 1.0)),
                (Point2D(1.0, 1.0), Point2D(0.0, 1.0), Point2D(0.0, 0.0)),
            ],
            material_id=material_id,
        )


class TT2DRect(TT2DNode):
    def __init__(
        self,
        name: str | None = None,
        transform: Optional[glm.mat4] = None,
        width: float = 1.0,
        height: float = 1.0,
        material_id=0,
    ):
        super().__init__(name=name, transform=transform)

        self.width = width
        self.height = height
        self.material_id = material_id
        self.transparent: bool = False

        # will be set when inserted in the render context
        self.geom_id = None
        self.vertex_indices: List[int] = []

    def insert_in(self, rc: "RustRenderContext"):
        super().insert_in(rc)
        assert self.node_id is not None
        check_geometry_room(rc)
        # add rectangle vertices
        start = take_2d_vertices(
            self, rc, [Point3D(0.0, 0.0, 0.0), Point3D(self.width, self.height, 0.0)]
        )
        self.vertex_indices = [start, start + 1]

        uv_start_index = take_uvs(self, rc, [((0.0, 0.0), (1.0, 1.0), (0.0, 0.0))])

        self.geom_id = rc.geometry_buffer.add_rect2d(
            start,
            uv_start_index,
            self.node_id,
            self.material_id,
            self.transparent,
        )
        own_geometry(self, rc)
