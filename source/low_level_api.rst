
Low Level API
==============

Main Buffer Usage
-----------------

This section documents all core buffers used by the 3D engine.
Each buffer has a specific responsibility in the rendering pipeline and interacts
with others as the scene is transformed, rasterized, shaded, and drawn.


Transform Buffer
^^^^^^^^^^^^^^^^
Stores all 3D transformations required for rendering the scene.

This includes:

- Model transforms for every object in the scene
- Camera transformation
- Camera projection parameters (perspective or orthographic)

The transform buffer is consulted during the **Project & Clip** phase to position
all geometry correctly on screen.

A node can be a **billboard**: ``transform_buffer.set_node_billboard(node_id, mode)``
with ``"upright"``, ``"screen"`` or ``None``, and ``get_node_billboard(node_id)``.
During **Project & Clip**, the rotation part of the model-view matrix of such a
node is replaced, so its 3D geometry (polygons, lines, points) faces the camera;
the position and the scale of each axis are kept.

- ``"screen"``: the axes of the node are the axes of the view.
- ``"upright"``: the Y axis of the node keeps its direction, and the node turns
  around it. When that axis points at the camera, the node is drawn as
  ``"screen"``.

The mode belongs to the node slot and is reset when the slot is released. The
nodes use it through ``TT3DNode.billboard``: see *Nodes that face the camera*
in :doc:`high_level_api`.


Geometry Buffer
^^^^^^^^^^^^^^^
Stores all original 3D geometry data.

Contents typically include:

- Polygon, PolygonFan, Line, and Point primitives
- Vertex attributes such as:

  - Positions
  - Normals (if used)
  - UV texture coordinates
  - Any additional per-vertex metadata

Notes:

- Index **0** of the Geometry Buffer is reserved and intentionally ignored. It is never rendered by the `render_primitive` function.
- ``vertex_buffer.set_uvs(start, uvs)`` rewrites the UV of triangles that are
  already in the buffer (``uvs`` is a list of three ``(u, v)`` per triangle,
  ``start`` the index ``add_uvs`` or ``add_uv`` returned for the first one). ``TT3DSprite``
  uses it to change the frame of a sprite sheet without touching the mesh.


Primitive Buffer
^^^^^^^^^^^^^^^^

Holds the **2D projected primitives** after transformation from 3D space to
screen space.

This buffer contains:

- Triangles
- Lines
- Points

These primitives are already clipped and ready for rasterization.


Texture Buffer
^^^^^^^^^^^^^^
Stores 2D texture data used by materials when shading pixels.

Textures typically contain:

- Diffuse color information
- Optional patterns or procedural images
- Images mapped via the object’s UV coordinates

Textures are referenced by entries in the **Material Buffer**.

``TextureBufferPy.add_texture(width, height, pixels, …)`` accepts an optional
keyword ``filter_mode`` (default ``"bilinear"``): use ``"nearest"`` for
point-sampled (pixel-art) lookups or ``"bilinear"`` for four-texel interpolation.
The same option applies to ``add_atlas_texture_from_iter``. Invalid values raise
``ValueError``. Sampling from materials and from TTSL ``tt_texture`` follows the
mode stored on each texture slot.

``pixels`` is a list of ``(r, g, b)`` or ``(r, g, b, a)`` tuples, or a ``bytes`` /
``bytearray`` with 4 bytes (RGBA) per pixel. ``update_texture(idx, pixels)`` replaces
the pixels of a texture between two frames. The number of pixels must stay the same.
It does not work on atlas and noise textures.

``TextureBufferPy(32)`` has room for 32 textures and grows when it is full. With
``TextureBufferPy(32, growable=False)`` the number of slots is fixed: adding a texture
to a full buffer raises ``ValueError`` (``texture buffer is full (32 slots)``) and
leaves the buffer unchanged. The same holds for text, atlas and noise textures.

Every buffer class takes this ``growable`` argument, ``True`` by default:
``VertexBufferPy``, ``GeometryBufferPy``, ``PrimitiveBufferPy``, ``TransformPackPy``,
``TextureBufferPy`` and ``MaterialBufferPy``. ``RustRenderContext`` sets it on all of
them from its ``auto_grow_buffers`` argument; see *Buffer sizes* in
:doc:`high_level_api` for the error each fixed buffer raises.

Text textures
~~~~~~~~~~~~~

``add_text_texture(lines)`` stores text in a texture, one texel per character. The
alpha of a texel is the index of its glyph and the rgb is its color. The first line is
the first row of the texture (``v = 0``). Short lines are padded with spaces.

To draw it without a shader, use a ``BaseTexturePy`` material with
``ToGlyphMethodPyFromAlpha``:

.. code-block:: python

    from pyglm import glm
    from tt3de.tt3de import materials, toglyphmethod
    from tt3de.tt_2dnodes import TT2DUnitSquare

    text = self.rc.texture_buffer.add_text_texture(
        ["╭────╮", "│ hi │", "╰────╯"],
        colors=[(90, 90, 90), (255, 200, 0), (90, 90, 90)],  # one per line
    )
    material = self.rc.material_buffer.add_base_texture(
        materials.BaseTexturePy(
            albedo_texture_idx=text,
            glyph_texture_idx=text,
            back=False,
            glyph_method=toglyphmethod.ToGlyphMethodPyFromAlpha(),
            blend_mode="alpha_blend",
            glyph_policy="replace_from_shader",
        )
    )
    square = TT2DUnitSquare(
        # v grows upwards on this square: a negative height puts the first line on top
        transform=glm.scale(glm.vec3(1.0, -1.0, 1.0)),
        material_id=material,
        centered=True,
    )
    square.transparent = True  # what is behind shows through the spaces

    # later, between two frames
    self.rc.texture_buffer.update_text_texture(text, ["", "  bye"])

- A space leaves the cell as it is. On an opaque node this is the cleared canvas, so
  set ``transparent`` to see what is behind. The ``blend_mode`` and ``glyph_policy``
  above are needed for a transparent node, and have no effect on an opaque one.
- A space still takes the cell: another text behind it, in the same pass, is hidden.
  Add ``cutout=True`` to the material and the spaces hide nothing, see
  `Cutout materials`_.
- Every other glyph is drawn, also glyph 0, which is ``!``.
- Keep ``back=False``: with ``back=True`` the background gets the color of the text.
- The text is sampled like any texture. For one character per cell, the shape must
  cover as many cells as the text has characters.
- ``update_text_texture`` keeps the size of the texture. Smaller text is padded with
  spaces, larger text raises ``ValueError``.


Light Buffer
^^^^^^^^^^^^
Stores up to 32 light slots (Python ``capacity`` is a runtime cap, default 16).
Each occupied slot is ambient (color), directional (color + world direction),
or point (color + world position + constant/linear/quadratic attenuation).

Users write **world-space** directions and positions. Before shading,
``RustRenderContext.render`` calls ``LightBufferPy.update_view_space`` with
``view_matrix_3d``. TTSL accessors return **view-space** direction/position
(and space-independent color / attenuation). Empty or out-of-range indices
read as zeros. ``tt_lightCount`` is the dense prefix (highest occupied index + 1).

The apply path binds the buffer for both opaque and transparent material
passes. Non-shader materials ignore it.


Material Buffer
^^^^^^^^^^^^^^^
Defines how each object should appear when rendered.

Materials may specify:

- Flat colors
- Texture references
- Shading parameters
- Rules controlling how the **Pixel Shader** will interpret per-pixel data

Each geometry instance references a material entry to determine its final
appearance on screen.


Drawing Buffer
^^^^^^^^^^^^^^

Contains all final screen output information, separated into two primary parts:

Canvas:
    A 2D array of "ASCII art pixels", each storing:

    - Foreground color
    - Background color
    - Output glyph

    This represents the final rendered frame.

Depth Buffer:
    A parallel 2D array storing depth values for each pixel.
    Used to ensure correct visibility and occlusion.

Depth layer resolve
^^^^^^^^^^^^^^^^^^^

``DrawingBufferPy`` uses one canonical two-pass model with one depth winner per pass:

1. **Opaque pass** rasterizes non-transparent primitives into ``DrawBuffer<1, f32>``.
2. **Opaque material resolve** writes full ``CanvasCell`` state (front/back/glyph).
3. **Transparent pass** rasterizes transparent primitives into another
   ``DrawBuffer<1, f32>``.
4. **Transparent composite** blends ``front_color`` **and** ``back_color``
   onto the opaque canvas (same ``BlendMode``). ``GlyphPolicy::replace_from_shader``
   copies the source glyph only when either half has alpha above 0.5, so fully
   keyed sprite cells leave the destination glyph in place.

Blend/composite is centralized through ``BlendMode`` (``replace``,
``alpha_blend``, ``additive``, ``glyph_dither``, ``half_block_composite``),
while glyph behavior in transparent compositing is explicit through
``GlyphPolicy`` (``preserve_existing`` / ``replace_from_shader``).

Depth ordering of overlapping transparent primitives remains raster-order
dependent in this milestone (no transparent sort yet).

For comparison, classic OpenGL normally has one depth value per pixel. A
fragment passes or fails the depth test against that single value; if it passes,
it may blend its color into the framebuffer and update the depth buffer.
Transparent rendering is usually handled separately by drawing opaque geometry
first, then drawing transparent geometry back-to-front with blending enabled
and depth writes disabled, or by using advanced techniques such as depth
peeling, A-buffers, or K-buffers.

Cutout materials
^^^^^^^^^^^^^^^^

Each pass keeps one surface per cell: the nearest one. The material runs after,
on that surface only. So a quad that draws a sprite hides what is behind its
whole rectangle, also where the sprite is empty.

A **cutout** material changes this. ``BaseTexturePy`` and ``ShaderPy`` take
``cutout=True``:

.. code-block:: python

    sprite = materials.ShaderPy(
        bytecode,
        register_seed=registers.get_register_list(),
        ssa_json=registers.ssa_json(),
        blend_mode="alpha_blend",
        glyph_policy="replace_from_shader",
        cutout=True,
    )

For a primitive with a cutout material, the rasterizer runs the material on each
fragment that passes the depth test. When the result is empty, the fragment is
dropped: it does not take the cell, and its depth is not written. The surface
behind stays, or comes later, in any order of the primitives.

- A fragment is **empty** when the front color and the back color both have
  alpha 0. A shader returns ``vec4(0.0, 0.0, 0.0, 0.0)`` twice for it. A
  ``BaseTexturePy`` gives it for texels with alpha 0, and for the spaces of a
  text texture.
- The test is per cell. A cell where only one half is drawn is kept. In the
  transparent pass the other half is blended with the opaque picture: put the
  sprites there (``node.transparent = True``) for outlines of half a cell. In
  the opaque pass the whole cell belongs to the sprite.
- A sprite of the transparent pass that is behind such an outline cell does not
  show in its empty half: the pass still keeps one surface per cell.
- The flag works in both passes and for every primitive (triangles, lines,
  points, rectangles).
- ``material_buffer.set_cutout(material_id, True)`` changes the flag of a
  material of the buffer, and ``is_cutout(material_id)`` reads it. Other
  material modes raise ``ValueError``: they have no empty part.

**Cost.** The material of a cutout runs once more than usual: for the test, on
one thread, on every fragment that reaches the depth test in front of what is
already there. Then the winner of the cell is shaded as usual. With many sprites
over each other, the test is the larger part: in ``demos/3d/sprite_wood.py``
(about 120 sprites, 120x40 cells) a frame takes 7.2 ms with the cutout and
3.4 ms without. Scenes that have no cutout material pay nothing.

``raster_all_py`` needs the buffers that the materials read. ``RustRenderContext``
passes them. In your own pipeline:

.. code-block:: python

    raster_all_py(
        primitive_buffer,
        vertex_buffer,
        drawing_buffer,
        pass_filter="transparent",
        material_buffer=material_buffer,  # both, or none of the two
        texture_buffer=texture_buffer,
        light_buffer=light_buffer,        # optional: for shaders that read lights
    )

Without ``material_buffer`` and ``texture_buffer``, the ``cutout`` flags are
ignored and every primitive takes its whole shape.

Working references: ``demos/3d/sprite_wood.py`` (press ``c`` to compare) and
``tests/tt3de/test_cutout.py``.

Migration note
^^^^^^^^^^^^^^

The ``legacy_layers`` constructor kwarg was removed from ``DrawingBufferPy``.
Update existing code by deleting that kwarg and validating scenes that relied
on legacy two-layer stacking artifacts.


Material modes
--------------

Materials are entries in the **Material Buffer** that decide how each shaded
cell is filled. The Rust enum lives in
``crates/tt3de-core/src/material/materials.rs`` and is exposed to Python
through ``MaterialBufferPy`` in ``crates/tt3de-py/src/material/``.

Most demos start from the bundled bank ``MaterialPerfab.rust_set_0()`` and
then add custom slots on top — that helper pre-populates slots ``0..14`` with
static colors, debug helpers, and textured prefabs (see
``python/tt3de/asset_fastloader.py`` for the exact contents). Custom slots are
appended in the order they are added; each ``add_*`` call returns the slot
index that ``material_id`` references on a node or mesh.

StaticColor
^^^^^^^^^^^

``StaticColor`` writes any subset of front color, back color, and glyph through
booleans:

- ``front``, ``back``, ``glyph`` — per-channel write toggles
- ``front_color``, ``back_color`` — ``(r, g, b, a)`` tuples in ``0..255``
- ``glyph_idx`` — index into the glyph palette (use ``find_glyph_indices_py``)

.. code-block:: python

    from tt3de.tt3de import find_glyph_indices_py, materials

    background = self.rc.material_buffer.add_static_color(
        materials.StaticColorPy(
            front=False, back=True, glyph=False,
            front_color=(0, 0, 0, 255),
            back_color=(0, 0, 0, 255),
            glyph_idx=0,
        )
    )

A faster shortcut for opaque ``(rgb, rgb, glyph)`` fills used in
``demos/2d/ttsl_square.py`` and ``demos/2d/bouncing_clock.py`` is
``MaterialBufferPy.add_static(front_rgb, back_rgb, glyph_idx)``.

BaseTexture
^^^^^^^^^^^

``BaseTexture`` is the modern texture-driven mode used by
``demos/3d/some_models.py`` and ``demos/3d/city_01.py`` /
``demos/3d/city_02.py``:

- channel toggles: ``front``, ``back``, ``glyph``
- per-channel UV source: ``front_uv_0``, ``back_uv_0``, ``glyph_uv_0``
  (``True`` picks the rasterizer's primary ``uv``; ``False`` picks ``uv_1`` so
  the back channel can read the second sample on a half-block ``▀`` cell)
- texture references: ``albedo_texture_idx`` (+ ``albedo_texture_subid``)
  for the color sample, ``glyph_texture_idx`` (+ ``glyph_texture_subid``)
  for the glyph-selection sample
- ``glyph_method`` — see `Glyph mapping methods`_ below
- ``cutout`` — ``True`` so that texels with alpha 0 hide nothing, see
  `Cutout materials`_

.. code-block:: python

    from tt3de.tt3de import find_glyph_indices_py, materials, toglyphmethod

    HALF_BLOCK = find_glyph_indices_py("▀")
    mat_id = self.rc.material_buffer.add_base_texture(
        materials.BaseTexturePy(
            albedo_texture_idx=tex_idx,
            albedo_texture_subid=0,
            glyph_texture_idx=0,
            glyph_texture_subid=0,
            front=True,
            back=True,
            glyph=True,
            glyph_uv_0=True,
            front_uv_0=True,
            back_uv_0=False,
            glyph_method=toglyphmethod.ToGlyphMethodPyStatic(HALF_BLOCK),
        )
    )

Textured (legacy)
^^^^^^^^^^^^^^^^^

``MaterialBufferPy.add_textured(albedo_texture_idx, glyph_idx)`` is the older
fast path: one albedo texture and a fixed glyph index — equivalent to a
``BaseTexture`` with all channel booleans set and ``ToGlyphMethodPyStatic``.
Prefer ``add_base_texture`` for new code so per-channel and per-UV control
stay explicit.

Shader (compiled TTSL)
^^^^^^^^^^^^^^^^^^^^^^

``ShaderPy`` runs compiled TTSL bytecode at material-application time so the
shader's return tuple ``(front: vec3, back: vec3, glyph: int)`` directly drives
the cell. See :doc:`ttsl` for the language surface and built-in / uniform
list.

The pattern used in ``demos/2d/ttsl_square.py``,
``demos/3d/ttsl_texture_cube.py``, ``demos/3d/ttsl_texture_half_block_cube.py``,
and ``demos/3d/ttsl_fog.py`` is:

1. compile once with ``all_passes_compilation(SHADER_SRC, "<entry>", globals_dict)``
2. seed material slot ``0`` with a plain static fill — ``RustRenderContext``
   uses ``material_id=0`` for cleared / sentinel depth samples, so any other
   choice runs the shader across the whole canvas
3. instantiate ``materials.ShaderPy(bytecode, ...)`` and add it via
   ``MaterialBufferPy.add_shader(...)``

.. code-block:: python

    from tt3de.tt3de import find_glyph_indices_py, materials
    from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

    bytecode, reg_settings = all_passes_compilation(
        SHADER_SRC, "my_shader", {GLOBAL_VAR_TT_TIME: float}
    )

    # slot-0 sentinel fill (do not run TTSL on cleared cells)
    self.rc.material_buffer.add_static(
        (0, 0, 0), (0, 0, 0), find_glyph_indices_py(" ")
    )

    shader_mat = materials.ShaderPy(
        bytecode,
        default_glyph=find_glyph_indices_py("█"),
        register_seed=reg_settings.get_register_list(),
        ssa_json=reg_settings.ssa_json(),
    )
    self._shader_mat_id = self.rc.material_buffer.add_shader(shader_mat)

The engine uniforms ``tt_Time``, ``tt_DeltaTime``, ``tt_Frame``,
``tt_Resolution``, ``tt_Near`` and ``tt_Far`` are found by their name in the
compiled shader. The ``ShaderPy`` keyword fields ``time_f32_reg``,
``delta_time_f32_reg``, ``frame_i32_reg``, ``resolution_v2_reg``,
``near_f32_reg`` and ``far_f32_reg`` are optional: give one only to use another
register than the one of the name. The fields of the per-pixel inputs
(``front_facing_bool_reg``, ``frag_depth_f32_reg``, ``line_coord_f32_reg``,
``point_coord_v2_reg``) are unchanged. A register index comes from
``reg_settings.var_name_to_registers[<name>]`` after compilation.

``cutout=True`` makes the cells where the shader returns alpha 0 for both halves
hide nothing: see `Cutout materials`_.

**Engine uniforms for all the shaders.** Two calls of the material buffer feed
every shader that declares the names:

.. code-block:: python

    material_buffer.set_clock(time_seconds, delta_time_seconds, frame)  # tt_Time, tt_DeltaTime, tt_Frame
    material_buffer.set_camera_clip(near, far)                          # tt_Near, tt_Far

``RustRenderContext.render`` calls ``set_camera_clip`` with the camera it gets,
and ``RustRenderContext.set_clock(time)`` computes the delta and the frame
number; ``TT3DViewStandAlone`` calls it before each frame. A shader added later
gets the current values when it is added. ``tt_Resolution`` is set by the
renderer to the size of the buffer it draws.

**One material on its own values.** ``set_shader_time``,
``set_shader_delta_time``, ``set_shader_frame``, ``set_shader_resolution``,
``set_shader_near`` and ``set_shader_far`` write the value of one material.
After such a call the engine leaves that value alone for this material:
``set_clock`` and ``set_camera_clip`` skip it. These update **seed / uniform**
registers only — per-pixel inputs such as ``tt_FragCoord`` are written by the
runtime each shaded cell.

User-defined uniforms (any name other than the ``tt_*`` engine list) flow
through the ``register_seed`` snapshot. ``demos/3d/ttsl_fog.py`` reuses one
bytecode across three materials by cloning ``RegisterSettings``, calling
``set_variable("u_albedo", glm.vec3(...))`` on each clone, and reading
``get_register_list()`` for the matching ``ShaderPy``. To change one of them
after ``add_shader``, call
``material_buffer.set_shader_uniform(material_id, "u_albedo", glm.vec3(...))``:
see *Changing a uniform at run time* in :doc:`high_level_api`.

A uniform has up to three sources. For each shaded cell, the first one that
exists is used:

.. list-table::
   :header-rows: 1
   :widths: 18 42 40

   * - Source
     - Call on ``material_buffer``
     - Scope
   * - Node
     - ``set_node_uniform(material_id, node_id, name, value)``,
       ``get_node_uniform``, ``clear_node_uniforms(material_id, node_id, name=None)``
     - The cells of one node drawn with this material.
   * - Material
     - ``set_shader_uniform(material_id, name, value)``
     - One material.
   * - Global
     - ``set_global_uniform(name, value)``, ``get_global_uniform``,
       ``global_uniforms()``, ``remove_global_uniform(name)``
     - Every shader that declares ``name``, also the ones added later.

- Material and global values share one slot per material: the last call of the
  two wins.
- A node value is stored with the material and the node id. It is checked when
  it is set (``KeyError`` for an unknown name, ``TypeError`` for another type,
  ``ValueError`` when the material is not a shader), and written in the
  registers before the shader runs on a cell of that node. A material where no
  node has a value takes the same path as before.
- Node ids are reused: clear the values of a node when it is removed. The
  nodes of ``tt3de.tt_2dnodes`` and ``tt3de.tt_3dnodes`` do it
  (``node.set_uniform``, see *One value for one node* in
  :doc:`high_level_api`).
- ``set_global_uniform`` checks all the shaders first: when one declares the
  name with another type, ``TypeError`` is raised and nothing is written.
  ``add_shader`` raises it for a new shader that does not agree with a global
  value.

Debug helpers
^^^^^^^^^^^^^

``MaterialBufferPy.add_debug_depth(glyph_idx)`` and
``MaterialBufferPy.add_debug_uv(glyph_idx)`` expose visualization materials
backed by ``DebugDepth`` / ``DebugUV`` in Rust. Useful when inspecting
rasterizer output during pipeline debugging.

The Rust enum also defines ``Noise``, ``StaticGlyph``, and ``Custom`` variants
that are not fully surfaced in the Python wrapper today.

Glyph mapping methods
^^^^^^^^^^^^^^^^^^^^^

``BaseTexturePy.glyph_method`` controls how the glyph index is derived from the
glyph-source sample. The Python wrapper currently exposes:

- ``toglyphmethod.ToGlyphMethodPyStatic(glyph_idx)`` — always emit the same
  glyph (the common path; used by ``demos/3d/some_models.py``,
  ``demos/3d/city_01.py``, ``demos/3d/city_02.py``).
- ``toglyphmethod.ToGlyphMethodPyMap4Luminance((g0, g1, g2, g3))`` — sample
  the glyph texture, compute luminance, and map to one of four buckets.
- ``toglyphmethod.ToGlyphMethodPyFromAlpha()`` — the alpha of the glyph texture is
  the glyph index. See `Text textures`_.

The Rust side defines an additional ``ToGlyphMethod`` variant (``Map4Color``) that
is not yet bound from Python.


Overall Pipeline Flow
---------------------

When rendering a 3D scene, the engine processes data through a sequence of
operations. Each stage consumes one or more buffers and produces new data for
the next stage in the pipeline.

Conceptually:

- **Nodes (transform buffer)** define where things are positioned in 3D space.
- **Geometry + vertex data (geometry buffer)** define what the objects look like.
- **Project & Clip** transforms them into screen-space primitives.
- **Raster** converts primitives into pixel-level information.
- **Pixel Shader** applies textures and materials to produce final colors.
- The **Drawing Buffer** holds the completed frame.


Project & Clip
^^^^^^^^^^^^^^

Inputs:

- Node transforms (model, view, projection)
- Vertex data
- Geometry instances

Actions:

- Apply model, view, and projection matrices to all vertices
- Clip geometry against near/far planes and screen boundaries
- Produce 2D screen-space primitives (triangles, lines, points)
- Emit the results into the **Primitive Buffer**

Output:

- Filled Primitive Buffer with ready-to-rasterize primitives


Raster
^^^^^^

Inputs:

- Primitive Buffer
- Material Buffer and Texture Buffer, for the primitives with a cutout material

Actions:

- Convert primitives into pixel coverage by rasterization.
- Compute per-pixel attributes such as:

  - Depth
  - Barycentric coordinates
  - Interpolated normals
  - Interpolated UVs

- For a `cutout material <Cutout materials_>`_, run the material on the pixel and
  drop the pixel when the material draws nothing there
- Store all per-pixel metadata in the **PixInfo** structure of the Drawing Buffer

Output:

- PixInfo buffer containing detailed per-pixel attributes


Pixel Shader
^^^^^^^^^^^^

Inputs:

- PixInfo buffer
- Material Buffer
- Texture Buffer

Actions:

- Determine which material applies to the pixel
- Sample textures when required by the material
- Compute the final shaded color
- Write the color (and glyph) to the Drawing Buffer’s **Canvas**

Output:

- Fully shaded Canvas representing the final frame


Where to see this in demos
--------------------------

- ``demos/2d/material_test.py``: material switching and glyph/textured output
- ``demos/3d/triangle_test.py``: primitive generation and simple material assignment
- ``demos/3d/some_models.py``: textured materials, model loading, and per-frame transforms
- ``demos/3d/city_01.py`` / ``demos/3d/city_02.py``: larger mesh workloads and camera movement context
