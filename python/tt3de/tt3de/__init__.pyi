from ast import List
from typing import Any, Dict, Tuple
from pyglm import glm

from tt3de.tt3de.materials import (
    BaseTexturePy,
    ShaderPy,
    StaticColorPy,
)

def get_glyph_set() -> str:
    """
    Returns the static glyph set as a string.

    Returns:
        str: The static glyph set.
    """
    ...

def find_glyph_indices_py(input: str) -> int:
    """
    Index of a character in the glyph table (see ``get_glyph_set``).

    Args:
        input (str): A single character.

    Returns:
        int: The glyph index, from 0 to 255.

    Raises:
        ValueError: The glyph table does not have this character.
    """
    ...

def glyph_indices(text: str) -> list[int]:
    """
    Indices in the glyph table of every character of ``text``, in order.

    Args:
        text (str): Any number of characters, for example a ramp ``" .:-=+*#%@"``.

    Returns:
        list[int]: One index from 0 to 255 per character.

    Raises:
        ValueError: The glyph table does not have one of the characters.
    """
    ...

class TextureBufferPy:
    growable: bool

    def __init__(self, max_size: int, growable: bool = True):
        """
        Initializes the texture buffer.
        Each Texture must be within self.max_texture_size size.

        Args:
            max_size (int): The number of textures the buffer has room for at first.
            growable (bool): Take more room when full (the default). With False the
                size is a hard limit: the ``add_*`` methods raise ``ValueError``.
        """
        self.max_texture_size = max_size
        ...

    def capacity(self) -> int:
        """
        Returns:
            int: The number of textures that fit before the buffer grows or gets full.
        """
        ...

    def add_texture(
        self,
        image_width: int,
        image_height: int,
        chained_data: list[tuple[int, ...]] | bytes | bytearray,
        repeat_width: bool = True,
        repeat_height: bool = True,
        filter_mode: str = "bilinear",
    ) -> int:
        """
        Adds a texture to the buffer.

        Args:
            image_width (int): The width of the image.
            image_height (int): The height of the image.
            chained_data: The pixels, row by row: a list of ``(r, g, b)`` or
                ``(r, g, b, a)`` tuples, or bytes with 4 bytes (RGBA) per pixel.
            repeat_width (bool): Whether to repeat the texture horizontally.
            repeat_height (bool): Whether to repeat the texture vertically.
            filter_mode (str): ``"nearest"`` or ``"bilinear"``.

        Returns:
            int: The index of the texture.

        Raises:
            ValueError: The number of pixels is not ``image_width * image_height``, or
                the buffer is full.
        """
        ...

    def add_text_texture(
        self,
        lines: list[str],
        color: tuple[int, int, int] = (255, 255, 255),
        colors: list[tuple[int, int, int]] | None = None,
        repeat_width: bool = False,
        repeat_height: bool = False,
    ) -> int:
        """
        Adds a texture holding text, one texel per character: alpha is the index of the
        glyph, rgb is the color. It uses the nearest filter.

        Args:
            lines: The text. The first line is the first row of the texture (``v`` = 0).
                Short lines are padded with spaces to the longest one.
            color: The color of the text.
            colors: One color per line, used in place of ``color``.
            repeat_width (bool): Whether to repeat the texture horizontally.
            repeat_height (bool): Whether to repeat the texture vertically.

        Returns:
            int: The index of the texture.

        Raises:
            ValueError: The glyph table does not have one of the characters, there is no
                text, ``colors`` does not have one color per line, or the buffer is full.
        """
        ...

    def update_texture(
        self, idx: int, pixels: list[tuple[int, ...]] | bytes | bytearray
    ) -> None:
        """
        Replaces the pixels of a texture. Its size, repeat and filter mode are kept.

        Args:
            idx (int): The index of the texture.
            pixels: The pixels, in the format of ``add_texture``.

        Raises:
            ValueError: There is no texture at this index, it is an atlas or a noise
                texture, or the number of pixels is not the one of the texture.
        """
        ...

    def update_text_texture(
        self,
        idx: int,
        lines: list[str],
        color: tuple[int, int, int] = (255, 255, 255),
        colors: list[tuple[int, int, int]] | None = None,
    ) -> None:
        """
        Replaces the text of a texture. Its size is kept; what the text does not fill
        becomes spaces.

        Args:
            idx (int): The index of the texture.
            lines: The text, not larger than the texture.
            color: The color of the text.
            colors: One color per line, used in place of ``color``.

        Raises:
            ValueError: The text is larger than the texture, the glyph table does not have
                one of the characters, or the texture is not a plain texture with the
                nearest filter.
        """
        ...

    def add_atlas_texture_from_iter(
        self,
        width: int,
        height: int,
        pixels: List[int],
        pix_size_width: int,
        pix_size_height: int,
    ) -> int:
        """
        Adds an atlas texture from an iterator of pixels.

        Args:
            width (int): The width of the atlas texture.
            height (int): The height of the atlas texture.
            pixels (List[int]): The pixel data.
            pix_size_width (int): The width of each pixel.
            pix_size_height (int): The height of each pixel.

        Raises:
            ValueError: The buffer is full.
        """
        ...

    def get_rgba_at(
        self, texture_idx: int, u: float, v: float
    ) -> Tuple[int, int, int, int]:
        """
        Fetches the RGBA value at the given UV coordinates for a specific texture.

        Args:
            texture_idx (int): The index of the texture.
            u (float): The U coordinate (0.0 to 1.0).
            v (float): The V coordinate (0.0 to 1.0).
        Returns:
            Tuple[int, int, int, int]: The RGBA value as a tuple.
        """
        ...

class MaterialBufferPy:
    growable: bool

    def __init__(self, max_size=64, growable: bool = True):
        """
        Initializes the material buffer.
        Args:
            max_size (int): The number of materials the buffer has room for at first.
            growable (bool): Take more room when full (the default). With False the
                size is a hard limit: the ``add_*`` methods raise ``ValueError``.
        """
        ...

    def capacity(self) -> int:
        """
        Returns:
            int: The number of materials that fit before the buffer grows or gets full.
        """
        ...

    def add_static(
        self,
        front: Tuple[int, int, int] | Tuple[int, int, int, int],
        back: Tuple[int, int, int] | Tuple[int, int, int, int],
        glyph_idx: int,
    ) -> int:
        """
        Adds a static material to the buffer.
        Args:
            albedo (Tuple[int, int, int]): The albedo color.
            emissive (Tuple[int, int, int]): The emissive color.
            glyph_idx (int): The glyph index.
        Returns:
            int: The index of the material.
        """
        ...

    def add_static_color(
        self,
        mat: StaticColorPy,
    ) -> int:
        """
        Adds a static color material to the buffer.

        Args:
            mat (StaticColorPy): The static color material to add.

        Returns:
            int: The index of the material.
        """
        ...

    def add_base_texture(
        self,
        mat: BaseTexturePy,
    ) -> int:
        """
        Adds a base texture material to the buffer.

        Args:
            mat (BaseTexturePy): The base texture material to add.

        Returns:
            int: The index of the material.
        """
        ...

    def add_shader(
        self,
        mat: ShaderPy,
    ) -> int:
        """
        Adds a shader material to the buffer.

        Args:
            mat (ShaderPy): Shader material wrapping compiled TTSL IR (`ssa_json`).

        Returns:
            int: The index of the material.
        """
        ...

    def is_cutout(self, material_idx: int) -> bool:
        """
        ``True`` when the material is a cutout: the cells it leaves empty (alpha 0 for
        the front and the back colors) are dropped by the rasterizer and hide nothing.
        """
        ...

    def set_cutout(self, material_idx: int, cutout: bool) -> None:
        """
        Turns the cutout of a material on or off, from the next render.

        Raises ``ValueError`` for a material that is not a shader or a base texture.
        """
        ...

    def set_node_uniform(
        self, material_idx: int, node_id: int, name: str, value: Any
    ) -> None:
        """
        Gives a uniform of a shader material a value for one node only.

        The cells drawn by the node ``node_id`` use it; the other nodes that share
        the material keep the value of the material. ``value`` is as in
        ``set_shader_uniform``. Nodes call this for you: see ``node.set_uniform``.

        Raises ``KeyError`` for a name the shader does not declare, ``TypeError`` for a
        value of the wrong type, ``ValueError`` when the material is not a shader.
        """
        ...

    def get_node_uniform(self, material_idx: int, node_id: int, name: str) -> Any:
        """The value ``set_node_uniform`` gave to this node, or ``None``."""
        ...

    def clear_node_uniforms(
        self, material_idx: int, node_id: int, name: str | None = None
    ) -> int:
        """
        Removes the value of ``name`` for this node, or all of them without ``name``.

        Returns the number of values removed.
        """
        ...

    def set_global_uniform(self, name: str, value: Any) -> int:
        """
        Gives ``value`` to the uniform ``name`` of every shader material that declares
        it: the ones in the buffer and the ones added later.

        Returns the number of shaders written now. Raises ``TypeError``, and writes
        nothing, when a shader declares ``name`` with another type.
        """
        ...

    def get_global_uniform(self, name: str) -> Any:
        """The value given by ``set_global_uniform``; ``KeyError`` for an unknown name."""
        ...

    def global_uniforms(self) -> dict[str, Any]:
        """The global uniforms: names and values."""
        ...

    def remove_global_uniform(self, name: str) -> bool:
        """
        Forgets a global uniform: the shaders added later do not get it.

        Returns ``False`` for an unknown name.
        """
        ...

    def set_clock(
        self, time_seconds: float, delta_time_seconds: float, frame: int
    ) -> None:
        """
        The clock of the frame for every shader material: ``tt_Time``, ``tt_DeltaTime``
        and ``tt_Frame``, for the ones each shader declares.

        A material that got one of them from ``set_shader_time``,
        ``set_shader_delta_time`` or ``set_shader_frame`` keeps that one.
        """
        ...

    def set_camera_clip(self, near: float, far: float) -> None:
        """
        The clip distances of the camera for every shader material: ``tt_Near`` and
        ``tt_Far``. A material that got one from ``set_shader_near`` or
        ``set_shader_far`` keeps it.
        """
        ...

    def set_shader_time(self, material_idx: int, time_seconds: float) -> None:
        """
        Updates a shader material `tt_Time` uniform in place.

        After this call the material keeps its own time: ``set_clock`` leaves it alone.

        Args:
            material_idx (int): Index returned by `add_shader`.
            time_seconds (float): Seconds since app start.
        """
        ...

    def set_shader_delta_time(self, material_idx: int, dt_seconds: float) -> None:
        """
        Updates a shader material ``tt_DeltaTime`` uniform in place (frame delta, seconds).

        Args:
            material_idx (int): Index returned by `add_shader`.
            dt_seconds (float): Elapsed time since the previous frame.
        """
        ...

    def set_shader_frame(self, material_idx: int, frame: int) -> None:
        """
        Updates a shader material ``tt_Frame`` uniform in place.

        Values are non-negative frame counters and saturate to the TTSL ``i32`` maximum.
        """
        ...

    def set_shader_resolution(
        self, material_idx: int, width_cells: float, height_cells: float
    ) -> None:
        """
        Updates a shader material ``tt_Resolution`` uniform ``(width_cells, height_cells)`` in place.

        Non-positive dimensions are normalized to ``1.0`` (same default as compile-time seeding).
        """
        ...

    def set_shader_near(self, material_idx: int, near_clip_distance: float) -> None:
        """Updates ``tt_Near`` for a shader material (near clip distance, engine units)."""
        ...

    def set_shader_far(self, material_idx: int, far_clip_distance: float) -> None:
        """Updates ``tt_Far`` for a shader material (far clip distance, engine units)."""
        ...

    def add_textured(self, albedo_texture_idx: int, glyph_idx: int) -> int:
        """
        Adds a textured material to the buffer.

        Args:
            albedo_texture_idx (int): The index of the albedo texture.
            glyph_idx (int): The glyph index.

        Returns:
            int: The index of the material.
        """
        ...

class GeometryBufferPy:
    growable: bool

    def __init__(self, max_size=64, growable: bool = True):
        """
        Initializes the geometry buffer.

        Args:
            max_size (int): The number of geometries the buffer has room for at first.
            growable (bool): Take more room when full (the default). With False the
                size is a hard limit: the ``add_*`` methods raise ``RuntimeError``.
        """
        ...

    def clear(self) -> None:
        """
        Clears all stored geometries.
        """
        ...

    def get_element(self, idx: int) -> dict:
        """
        Fetches a geometry element at the given index.

        Args:
            idx (int): The index of the geometry element to fetch.

        Returns:
            dict: A dictionary representing the geometry element.
        """
        ...

    def geometry_count(self) -> int:
        """
        Returns:
            int: The current number of geometries stored.
        """
        ...

    def add_points_2d(
        self,
        p_start: int,
        point_count: int,
        uv_idx: int,
        node_id: int,
        material_id: int,
    ) -> int:
        """
        Adds 2D points geometry to the buffer.
        Args:
            p_start (int): The starting point index.
            point_count (int): The number of points.
            uv_idx (int): The UV index.
            node_id (int): The node ID.
            material_id (int): The material ID.
        """
        ...

    def add_line2d(
        self,
        p_start: int,
        point_count: int,
        uv_idx: int,
        node_id: int,
        material_id: int,
    ) -> int:
        """
        Adds a 2D line geometry to the buffer.

        """
        ...

    def add_rect2d(
        self,
        p_start: int,
        uv_start_index: int,
        node_id: int,
        material_id: int,
    ) -> int:
        """
        Adds a 2D rectangle geometry to the buffer.
        Args:
            p_start (int): The starting point index.
            uv_start_index (int): The starting UV index.
            node_id (int): The node ID.
            material_id (int): The material ID.
        """
        ...

    def add_polygon2d(
        self,
        p_start: int,
        p_count: int,
        uv_start: int,
        triangle_start: int,
        triangle_count: int,
        node_id: int,
        material_id: int,
    ) -> int:
        """
        Adds a 2D polygon geometry to the buffer.

        Args:
            p_start (int): The starting point index.
            p_count (int): The number of points.
            uv_start (int): The starting UV index.
            triangle_start (int): The starting triangle index.
            triangle_count (int): The number of triangles.
            node_id (int): The node ID.
            material_id (int): The material ID.
        Returns:
            int: The index of the geometry.
        """
        ...

    def update_geometry_material(self, geom_idx: int, new_material_id: int) -> None:
        """
        Updates the material ID of a geometry element.

        Args:
            geom_idx (int): The index of the geometry element to update.
            new_material_id (int): The new material ID to set.
        """
        ...

    def add_polygon_3d(
        self,
        p_start: int,
        p_count: int,
        uv_start: int,
        triangle_start: int,
        triangle_count: int,
        node_id: int,
        material_id: int,
    ) -> int:
        """
        Adds a 3D polygon geometry to the buffer.
        Args:
            p_start (int): The starting point index.
            p_count (int): The number of points.
            uv_start (int): The starting UV index.
            triangle_start (int): The starting triangle index.
            triangle_count (int): The number of triangles.
            node_id (int): The node ID.
            material_id (int): The material ID.
        Returns:
            int: The index of the geometry.
        """
        ...

    def add_point_3d(
        self,
        p_idx: int,
        uv_idx: int,
        node_id: int,
        material_id: int,
    ) -> int:
        """
        Adds a 3D point geometry to the buffer.

        Args:
            p_idx (int): The point index.
            uv_idx (int): The UV index.
            node_id (int): The node ID.
            material_id (int): The material ID.

        Returns:
            int: The index of the geometry.
        """
        ...

    def add_line3d(
        self,
        p_start: int,
        point_count: int,
        uv_idx: int,
        node_id: int,
        material_id: int,
    ) -> int:
        """
        Adds a 3D line geometry to the buffer.

        Args:
            p_start (int): The starting point index.
            point_count (int): The number of points.
            uv_idx (int): The UV index.
            node_id (int): The node ID.
            material_id (int): The material ID.

        Returns:
            int: The index of the geometry.
        """
        ...

class VertexBufferPy:
    growable: bool

    def __init__(
        self,
        max_vertex_size=1024,
        max_uv_size=1024,
        max_vertex_2d_size=1024,
        growable: bool = True,
    ):
        """
        Initializes the vertex buffer.

        Args:
            max_vertex_size (int): The number of 3D vertices there is room for at first.
            max_uv_size (int): The number of UV triplets there is room for at first. A
                triangle takes one triplet.
            max_vertex_2d_size (int): The number of 2D vertices there is room for at first.
            growable (bool): Take more room when full (the default). With False the
                size is a hard limit: the ``add_*`` methods raise ``ValueError``.
        """
        ...

    def get_uv_capacity(self) -> int:
        """
        Returns:
            int: The number of UV triplets the buffer was created for, which is the
                limit of a buffer that is not growable.
        """
        ...

    def set_uvs(
        self,
        start: int,
        uvs: list[
            tuple[tuple[float, float], tuple[float, float], tuple[float, float]]
        ],
    ) -> None:
        """
        Replaces UV triplets that are already in the buffer, from index ``start``.

        The new values are used from the next render. Raises ``ValueError`` when the
        range is not inside the buffer.
        """
        ...

    def add_2d_vertex(self, x: float, y: float, z: float) -> int:
        """
        Adds a 2D vertex to the buffer.

        Args:
            x (float): The x-coordinate of the vertex.
            y (float): The y-coordinate of the vertex.
            z (float): The z-coordinate of the vertex.

        Returns:
            int: The index of the newly added vertex.
        """
        ...

    def get_2d_vertex_tuple(self, idx: int) -> tuple:
        """
        Fetches a 2D vertex at the given index.

        Args:
            idx (int): The index of the vertex to fetch.

        Returns:
            tuple: A tuple representing the vertex (x, y, z, w).
        """
        ...

    def get_2d_calculated_tuple(self, idx: int) -> tuple:
        """
        Fetches a 2D vertex in clip space at the given index.

        Args:
            idx (int): The index of the vertex to fetch.
        Returns:

            tuple: A tuple representing the clip space vertex (x, y, z, w).
        """
        ...

    def add_3d_vertex(self, x: float, y: float, z: float) -> int:
        """
        Adds a 3D vertex to the buffer.

        Args:
            x (float): The x-coordinate of the vertex.
            y (float): The y-coordinate of the vertex.
            z (float): The z-coordinate of the vertex.

        Returns:
            int: The index of the newly added vertex.
        """
        ...

    def get_3d_capacity(self) -> int:
        """
        Returns:
            int: The maximum number of 3D vertices that can be stored.
        """
        ...

    def get_3d_len(self) -> int:
        """
        Returns:
            int: The current number of 3D vertices stored.
        """
        ...

    def get_2d_capacity(self) -> int:
        """
        Returns:
            int: The maximum number of 2D vertices that can be stored.
        """
        ...

    def get_2d_len(self) -> int:
        """
        Returns:
            int: The current number of 2D vertices stored.
        """
        ...

    def get_uv_size(self) -> int:
        """
        Returns:
            int: The current number of UV sets stored.
        """
        ...

    def get_3d_vertex_tuple(self, idx: int) -> tuple:
        """
        Fetches a vertex at the given index.

        Args:
            idx (int): The index of the vertex to fetch.

        Returns:
            tuple: A tuple representing the vertex (x, y, z, w).
        """
        ...

    def get_3d_calculated_tuple(self, idx: int) -> tuple:
        """
        Fetches a vertex in clip space at the given index.

        Args:
            idx (int): The index of the vertex to fetch.
        Returns:
            tuple: A tuple representing the clip space vertex (x, y, z, w).
        """
        ...

    def add_uv(
        self,
        uv0: glm.vec2,
        uv1: glm.vec2,
        uv2: glm.vec2,
    ) -> int:
        """
        Adds a UV set to the buffer.

        Args:
            uv0 (glm.vec2): The first UV coordinate.
            uv1 (glm.vec2): The second UV coordinate.
            uv2 (glm.vec2): The third UV coordinate.

        Returns:
            int: The index of the newly added UV set.
        """
        ...

    def add_3d_triangle(
        self,
        v0: int,
        v1: int,
        v2: int,
        uva: glm.vec2,
        uvb: glm.vec2,
        uvc: glm.vec2,
        normal: glm.vec3,
    ) -> Tuple[int, int]:
        """
        Adds a 3D triangle to the buffer.

        Args:
            v0 (int): The index of the first vertex.
            v1 (int): The index of the second vertex.
            v2 (int): The index of the third vertex.
            uva (glm.vec2): The UV coordinate for the first vertex.
            uvb (glm.vec2): The UV coordinate for the second vertex.
            uvc (glm.vec2): The UV coordinate for the third vertex.
            normal (glm.vec3): The normal vector for the triangle.

        Returns:
            (int, int): A tuple containing the UV index and triangle index.
        """
        ...

class TransformPackPy:
    growable: bool

    def __init__(self, max_size=64, growable: bool = True):
        """
        Initializes the transform pack.

        Args:
            max_size (int): The number of transforms the pack has room for at first.
            growable (bool): Take more room when full (the default). With False the
                size is a hard limit: ``add_node_transform`` raises ``RuntimeError``.
        """
        ...

    def clear(self) -> None:
        """
        Remove all stored node transforms.
        """
        ...

    def node_count(self) -> int:
        """
        Returns:
            int: The current number of stored node transforms.
        """
        ...

    def add_node_transform(self, value: glm.mat4) -> int:
        """
        Append a node transform.

        Args:
            value (glm.mat4): A 4x4 transform matrix (flat 16-length or 4x4 nested).

        Returns:
            int: The index of the newly added node.
        """
        ...

    def set_node_transform(self, idx: int, value: glm.mat4) -> None:
        """
        Overwrite a node transform at a given index.

        Args:
            idx (int): The node index to set.
            value (glm.mat4): A 4x4 transform matrix (flat 16-length or 4x4 nested).
        """
        ...

    def set_node_billboard(self, idx: int, mode: str | None) -> None:
        """
        Makes the 3D geometry of a node turn to the camera at each render.

        ``mode`` is ``"upright"`` (the node turns around its Y axis only),
        ``"screen"`` (always parallel to the screen) or ``None`` (the node follows its
        transform). The position and the scale of the transform are kept.

        Raises ``ValueError`` for another mode, or a node that is not in the buffer.
        """
        ...

    def get_node_billboard(self, idx: int) -> str | None:
        """The billboard mode of a node: ``"upright"``, ``"screen"`` or ``None``."""
        ...

    def get_node_transform(self, idx: int) -> glm.mat4:
        """
        Fetch a node transform.

        Args:
            idx (int): The node index to read.

        Returns:
            glm.mat4: A 4x4 transform matrix.
        """
        ...

    def set_view_matrix_glm(self, value: glm.mat4) -> None:
        """
        Set the 2D view matrix.

        Args:
            value (Mat4Like): A 4x4 view matrix.
        """
        ...

    def get_view_matrix(self) -> glm.mat4:
        """
        Get the 2D view matrix.

        Returns:
            glm.mat4: The current 4x4 view matrix (typically a flat 16-length list).
        """
        ...

    def set_view_matrix_3d(self, value: glm.mat4) -> None:
        """
        Set the 3D view matrix.

        Args:
            value (glm.mat4): A 4x4 view matrix.
        """
        ...

    def get_view_matrix_3d(self) -> glm.mat4:
        """
        Get the 3D view matrix.

        Returns:
            glm.mat4: The current 4x4 3D view matrix (typically a flat 16-length list).
        """
        ...

    def set_projection_matrix(self, value: glm.mat4) -> None:
        """
        Set the 3D projection matrix.

        Args:
            value (glm.mat4): A 4x4 projection matrix.
        """
        ...

    def get_projection_matrix(self) -> glm.mat4:
        """
        Get the 3D projection matrix.

        Returns:
            glm.mat4: The current 4x4 projection matrix (typically a flat 16-length list).
        """
        ...

class DrawingBufferPy:
    def __init__(
        self, max_row: int, max_col: int, flip_x: bool = False, flip_y: bool = False
    ):
        """
        Initializes the drawing buffer.

        Args:
            max_row (int): The maximum number of rows.
            max_col (int): The maximum number of columns.
        """
        ...

    def hard_clear(self, default_depth: float) -> None:
        """
        Clears the drawing buffer with a default depth value.

        When a shader reads the previous frame (``tt_previousFront``, ...), the canvas
        that was just rendered is kept for it.

        Args:
            default_depth (float): The default depth value to set.
        """
        ...

    def get_row_count(self) -> int:
        """
        Returns:
            int: The current number of rows.
        """
        ...

    def get_col_count(self) -> int:
        """
        Returns:
            int: The current number of columns.
        """
        ...

    def get_flip_x(self) -> bool:
        """
        Returns:
            bool: Whether the X axis is flipped.
        """
        ...

    def set_flip_x(self, flip: bool) -> None:
        """
        Sets whether the X axis is flipped.

        Args:
            flip (bool): Whether to flip the X axis.
        """
        ...

    def get_flip_y(self) -> bool:
        """
        Returns:
            bool: Whether the Y axis is flipped.
        """
        ...

    def set_flip_y(self, flip: bool) -> None:
        """
        Sets whether the Y axis is flipped.

        Args:
            flip (bool): Whether to flip the Y axis.
        """
        ...

    def get_cache_size(self) -> int:
        """
        Returns:
            int: The current rich.style Style cache size.
        """
        ...

    def set_depth_content(
        self,
        row: int,
        col: int,
        normal: glm.vec3,
        depth: float,
        uv0: glm.vec2,
        uv1: glm.vec2,
        node_id: int,
        geom_id: int,
        material_id: int,
        primitive_id: int,
        front_facing: bool = True,
        line_coord: float = 0.0,
        point_coord: glm.vec2 | None = None,
        view_pos: glm.vec3 | None = None,
    ) -> None:
        """
        Sets the depth content for a specific cell in the drawing buffer.
        Args:
            row (int): The row index.
            col (int): The column index.
            normal (glm.vec3): The normal vector.
            depth (float): The depth value.
            uv0 (glm.vec2): The first UV coordinate.
            uv1 (glm.vec2): The second UV coordinate.
            node_id (int): The node ID.
            geom_id (int): The geometry ID.
            material_id (int): The material ID.
            primitive_id (int): The primitive ID.
            front_facing (bool): Per-cell face orientation flag (default ``True``).
            line_coord (float): TTSL ``tt_LineCoord`` payload for this sample (default ``0.0``).
            point_coord (glm.vec2 | None): TTSL ``tt_PointCoord`` payload (default ``(0, 0)``).
        """
        ...

    def draw_text(
        self,
        row: int,
        col: int,
        text: str,
        front: tuple[int, int, int] | tuple[int, int, int, int] = (255, 255, 255),
        back: tuple[int, int, int] | tuple[int, int, int, int] | None = None,
        skip_spaces: bool = False,
    ) -> int:
        """
        Writes text on the canvas, over the picture. Call it after the render.

        Args:
            row (int): The row of the first character; 0 is the top row.
            col (int): The column of the first character; 0 is the left column.
            text (str): The text. ``"\\n"`` goes to the next row, back at ``col``.
            front: The text color, from 0 to 255 per channel.
            back: The back color; ``None`` keeps the one of each cell.
            skip_spaces (bool): If true, a space leaves its cell untouched.

        Returns:
            int: The number of cells written. Cells outside of the canvas are skipped.

        Raises:
            ValueError: The glyph table does not have one of the characters (nothing is
                written), or a color does not have 3 or 4 values.
        """
        ...

class PrimitiveBufferPy:
    growable: bool

    def __init__(self, max_size=64, growable: bool = True):
        """
        Initializes the primitive buffer.

        Args:
            max_size (int): The number of primitives, drawn in one frame, the buffer has
                room for at first.
            growable (bool): Take more room when full (the default). With False the
                size is a hard limit: the primitives that do not fit are dropped and
                counted, and ``build_primitives_py`` raises ``RuntimeError``.
        """
        ...

    def capacity(self) -> int:
        """
        Returns:
            int: The number of primitives that fit before the buffer grows or gets full.
        """
        ...

    def dropped_count(self) -> int:
        """
        Returns:
            int: The number of primitives refused since the last ``clear`` because the
                buffer was full. Always 0 for a growable buffer.
        """
        ...

    def primitive_count(self) -> int:
        """
        Returns:
            int: The current number of primitives stored.
        """
        ...

    def clear(self) -> None:
        """
        Clears all stored primitives.
        """
        ...

    def get_all_as_dicts(self) -> List[Dict]:
        """
        Fetches all primitives as a list of dictionaries.

        Returns:
            list: A list of dictionaries representing the primitives.
        """
        ...

    def get_primitive(self, idx: int) -> dict:
        """
        Fetches a primitive at the given index.

        Args:
            idx (int): The index of the primitive to fetch.

        Returns:
            dict: A dictionary representing the primitive.
        """
        ...

def build_primitives_py(
    geometry_buffer: GeometryBufferPy,
    vertex_buffer: VertexBufferPy,
    transform_buffer: TransformPackPy,
    dbpy: DrawingBufferPy,
    primitive_buffer: PrimitiveBufferPy,
) -> None:
    """
    Builds primitives from the geometry buffer into the primitive buffer.

    Raises ``RuntimeError`` when the primitive buffer is not growable and some
    primitives of the frame did not fit.
    """
    ...


def raster_all_py(
    pb: PrimitiveBufferPy,
    vbuffpy: VertexBufferPy,
    db: DrawingBufferPy,
    pass_filter: str | None = None,
    material_buffer: MaterialBufferPy | None = None,
    texture_buffer: TextureBufferPy | None = None,
    light_buffer: object | None = None,
) -> None:
    """
    Rasterizes the primitives of a pass in the drawing buffer.

    ``pass_filter`` is ``"opaque"`` (the default) or ``"transparent"``.

    With ``material_buffer`` and ``texture_buffer``, the cutout materials are taken
    into account: a cell such a material leaves empty is dropped, and what is behind
    stays visible. Give ``light_buffer`` (a ``LightBufferPy``) too when the cutout
    shaders read lights. Without the two buffers, every material is drawn as a full
    shape.

    Raises ``ValueError`` when only one of the two buffers is given.
    """
    ...
