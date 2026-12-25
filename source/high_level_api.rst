High Level API
==============

This page documents the "day-to-day" Python API used in the demos.
The intended workflow is:

1. create a ``TT3DViewStandAlone`` (or ``TT3DFpsView``) widget
2. initialize materials/textures and build a scene graph
3. append one or more root nodes to the render context
4. animate with ``update_step(delta_time)``
5. embed the view in a Textual ``App``


Minimal app structure
---------------------

.. code-block:: python

    from textual.app import App, ComposeResult
    from textual.widgets import Header
    from tt3de.textual_standalone import TT3DViewStandAlone

    class DemoView(TT3DViewStandAlone):
        def initialize(self):
            pass

        def update_step(self, delta_time: float):
            pass

    class DemoApp(App):
        def compose(self) -> ComposeResult:
            yield Header()
            yield DemoView()

.. note::

   The view is a Textual widget, so some attribute names are already taken.
   ``self.tree = ...`` fails with ``AttributeError: property 'tree' of '...'
   object has no setter``; ``self.app``, ``self.screen``, ``self.parent``,
   ``self.children``, ``self.styles``, ``self.size`` and ``self.name`` belong to
   Textual too. The view itself uses ``self.rc`` (render context) and
   ``self.camera``. Give scene objects a more specific name, such as
   ``self.pine`` or ``self.world``.


Buffer sizes
------------

A view allocates its buffers in the constructor, with the sizes below. A buffer
that gets full **grows**: it takes at least twice its size, and keeps what it
holds. A scene of any size therefore works with the default sizes.

Growing copies the buffer, so a size close to what the scene needs avoids a few
copies while it is built. Pass the sizes from your own ``__init__``:

.. code-block:: python

    class BigSceneView(TT3DViewStandAlone):
        def __init__(self) -> None:
            super().__init__(
                vertex_buffer_size=8192,
                primitive_buffer_size=8192,
                transform_buffer_size=512,
                geometry_buffer_size=512,
            )

Fixed buffers
^^^^^^^^^^^^^

``auto_grow_buffers=False`` keeps every buffer at the size it was created with,
so the memory the view uses is known in advance. What does not fit then raises
an error: nothing is dropped without a message.

.. code-block:: python

    class SmallMemoryView(TT3DViewStandAlone):
        def __init__(self) -> None:
            super().__init__(
                auto_grow_buffers=False,
                vertex_buffer_size=2048,
                uv_buffer_size=2048,
                primitive_buffer_size=2048,
            )

``RustRenderContext`` takes the same argument.

.. list-table::
   :header-rows: 1
   :widths: 24 8 36 32

   * - Argument
     - Default
     - Uses one entry per
     - Error of a fixed buffer that is full
   * - ``transform_buffer_size``
     - 64
     - Node, including plain ``TT3DNode`` / ``TT2DNode`` containers and the root
     - ``RuntimeError`` in ``append_root`` or ``add_child``
   * - ``geometry_buffer_size``
     - 256
     - Mesh, point or line node, whatever its triangle count. One entry is reserved.
     - ``RuntimeError`` in ``append_root`` or ``add_child``
   * - ``vertex_buffer_size``
     - 4096
     - 3D vertex of a mesh, point or line
     - ``ValueError`` in ``append_root`` or ``add_child``
   * - ``vertex_2d_buffer_size``
     - 1024
     - 2D vertex of a shape
     - ``ValueError`` in ``append_root`` or ``add_child``
   * - ``uv_buffer_size``
     - 1024
     - Triangle, or segment with UVs
     - ``ValueError`` in ``append_root`` or ``add_child``
   * - ``primitive_buffer_size``
     - 4096
     - Triangle, point or line that is drawn **in one frame**, after culling and clipping
     - ``RuntimeError`` when the frame is rendered
   * - ``material_buffer_size``
     - 256
     - ``add_static`` / ``add_textured`` / ``add_shader`` call
     - ``ValueError`` in the ``add_*`` call
   * - ``texture_buffer_size``
     - 32
     - ``add_texture`` call
     - ``ValueError`` in the ``add_*`` call

Each message names the buffer and its size. A node that does not fit leaves the
scene as it was before the call.

The light buffer is not part of this: it has 16 slots and never grows
(``ValueError: light index 16 is out of range for capacity 16``).

.. note::

   The primitive buffer is filled again for every frame, so a fixed one must
   hold the busiest frame, not the average one: the number of primitives changes
   with what is in view.

``self.rc.buffer_stats()`` returns ``{name: (used, capacity)}`` for the eight
buffers, the names being the arguments without ``_buffer_size``. Let the buffers
grow while you develop, read the numbers after the busiest frames, and use them
as the sizes of the fixed buffers:

.. code-block:: python

    def post_render_step(self):
        if self.frame_idx == 300:
            self.app.log(self.rc.buffer_stats())
            # {'vertex': (5120, 8192), 'uv': (2560, 1024), 'primitive': (1708, 4096), ...}

With growing buffers the capacity is the room the buffer has now. For ``uv`` it
stays the starting size, which only limits a fixed buffer.

To size the buffers, count what the scene creates. A
``Prefab3D.latlong_uv_sphere(stacks=s, slices=n)`` has ``(s + 1) * (n + 1)``
vertices and ``2 * s * n`` triangles; a ``Prefab3D.unitary_cube()`` has 12
triangles. ``scripts/dev_demo_bench.py`` prints the real numbers for a demo on
its ``scene`` line: vertices, geometries, nodes, materials, and the primitives
drawn per frame (see :doc:`demo_benchmark`).


Loading materials
-----------------

Default materials
^^^^^^^^^^^^^^^^^

Most demos start by loading a default texture/material set:

.. code-block:: python

    from tt3de.asset_fastloader import MaterialPerfab

    self.rc.texture_buffer, self.rc.material_buffer = MaterialPerfab.rust_set_0()

Then assign ``material_id`` on each node/mesh.

For transparency layers, see ``source/low_level_api.rst`` (canonical two-pass
model and blend semantics).


Custom materials
^^^^^^^^^^^^^^^^

You can create material entries dynamically via ``material_buffer``:

.. code-block:: python

    from tt3de.tt3de import materials, find_glyph_indices_py

    half_block = find_glyph_indices_py("▀")
    mat_id = self.rc.material_buffer.add_base_texture(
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
            back_uv_0=False,
            glyph_method=...,
            blend_mode="alpha_blend",
            glyph_policy="preserve_existing",
        )
    )

To route geometry to the transparent pass, set ``node.transparent = True`` on
``TT2D*`` / ``TT3D*`` primitives before inserting them in the render context.


TTSL ``ShaderPy`` materials
---------------------------

Custom per-pixel shading uses **TTSL** (Python-syntax shaders compiled to bytecode)
and ``materials.ShaderPy``, which the renderer runs like any other material. See
:doc:`ttsl` for builtins and uniforms; :doc:`ttsl_compiler` covers compilation and
register wiring in depth.

Typical flow:

1. Put shader source in a string and call ``all_passes_compilation(...)`` once.
2. Keep **material slot 0** as a plain static fill (sentinel / cleared depth uses
   ``material_id=0``; putting ``ShaderPy`` there would shade the whole canvas).
3. Build ``ShaderPy`` with the bytecode, ``register_seed=reg_settings.get_register_list()``
   and ``ssa_json=reg_settings.ssa_json()``. The engine uniforms the shader declares
   (``tt_Time``, ``tt_Resolution``, …) are found by their name: no ``*_reg`` field is needed.
4. ``add_shader(...)`` returns a material id; assign it on 2D nodes or 3D meshes.

.. code-block:: python

    from tt3de.tt3de import find_glyph_indices_py, materials
    from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

    SHADER_SRC = """
    def my_shader(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
        rgb = vec4(tt_TexCoord0.x, tt_TexCoord0.y, 0.5 + 0.5 * glm.sin(tt_Time), 1.0)
        return (rgb, rgb, 0)
    """

    bytecode, reg_settings = all_passes_compilation(
        SHADER_SRC, "my_shader", {GLOBAL_VAR_TT_TIME: float}
    )

    self.rc.material_buffer.add_static(
        (0, 0, 0), (0, 0, 0), find_glyph_indices_py(" ")
    )
    shader_mat = materials.ShaderPy(
        bytecode,
        default_glyph=find_glyph_indices_py("█"),
        register_seed=reg_settings.get_register_list(),
        ssa_json=reg_settings.ssa_json(),
    )
    shader_mat_id = self.rc.material_buffer.add_shader(shader_mat)
    # … attach shader_mat_id on TT2DUnitSquare(..., material_id=shader_mat_id), etc.

The shader reads ``tt_Time``, so it is in the ``globals_dict``. Nothing else is
needed: the view gives the time to every shader before each frame (see
`The clock of the shaders`_).

Working references: ``demos/2d/ttsl_square.py``, ``demos/3d/ttsl_texture_cube.py``,
``demos/3d/ttsl_fog.py``, ``demos/3d/ttsl_lighting.py``, and the compiler playground
``demos/ttsl.py``. For sprite-sheet glyph text, prefer ``RasterFont`` (see
`Raster sprite-sheet fonts`_ under 2D world) instead of repeating per-glyph
texture and ``ShaderPy`` wiring.

One shader, several materials
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

A scene usually needs the same shader with different settings: one color per
wall, one palette per planet. Compile **once**, then build one ``ShaderPy`` per
variant. ``reg_settings.fork()`` gives each variant its own copy of the uniform
values, so setting a uniform for one material does not change the others.

.. code-block:: python

    from pyglm import glm

    SHADER_SRC = """
    def tinted(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
        k: float = 0.5 + 0.5 * sin(tt_TexCoord0.y * u_bands + tt_Time)
        rgb: vec3 = u_color * k
        c: vec4 = vec4(rgb.x, rgb.y, rgb.z, 1.0)
        return (c, c, 0)
    """

    bytecode, reg_template = all_passes_compilation(
        SHADER_SRC,
        "tinted",
        {GLOBAL_VAR_TT_TIME: float, "u_color": glm.vec3, "u_bands": float},
    )

    def make_material(color, bands: float) -> int:
        reg = reg_template.fork()
        reg.set_variable("u_color", glm.vec3(color))
        reg.set_variable("u_bands", bands)
        return self.rc.material_buffer.add_shader(
            materials.ShaderPy(
                bytecode,
                default_glyph=find_glyph_indices_py("█"),
                register_seed=reg.get_register_list(),
                ssa_json=reg.ssa_json(),
            )
        )

    self.shader_ids = [
        make_material((0.9, 0.3, 0.2), 12.0),
        make_material((0.2, 0.4, 0.9), 4.0),
    ]

Three rules:

- Every uniform the shader reads must be in the ``globals_dict`` given to
  ``all_passes_compilation``, with its type (``float``, ``int``, ``glm.vec2``,
  ``glm.vec3``, ``glm.vec4``). ``set_variable`` raises ``ValueError`` for a name
  that is not in that dictionary.
- ``set_variable`` gives the **starting** value: it is copied when ``add_shader``
  is called. To change a uniform afterwards, see
  `Changing a uniform at run time`_.
- ``tt_Time`` needs no code: every material gets it from the view (see
  `The clock of the shaders`_).

To give the objects of **one** material different values, a material per object
is not needed: see `One value for one node`_.

Working references: ``demos/3d/ttsl_fog.py`` (one color per wall) and
``demos/3d/ttsl_planet.py`` (four bodies, one shader).

Changing a uniform at run time
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Any uniform of a shader material can be changed after ``add_shader``, by the
name it has in the shader source. Nothing is compiled again, and the new value
is used from the next frame:

.. code-block:: python

    def before_render_step(self) -> None:
        mb = self.rc.material_buffer
        t = float(self.time_since_start())
        mb.set_shader_uniform(self.shader_ids[0], "u_bands", 4.0 + 8.0 * glm.sin(t))
        mb.set_shader_uniform(self.shader_ids[0], "u_color", glm.vec3(0.9, 0.3, 0.2))

- ``set_shader_uniform(material_id, name, value)`` takes a ``bool``, an
  ``int``, a ``float``, or a ``glm.vec2`` / ``vec3`` / ``vec4`` (a tuple or a
  list of floats also works). The value must match the type declared in
  ``globals_dict``; an ``int`` is accepted for a ``float`` uniform.
- ``get_shader_uniform(material_id, name)`` returns the current value: a
  ``bool``, an ``int``, a ``float``, or a tuple of floats.
- ``shader_uniforms(material_id)`` returns a dictionary of every name the
  material accepts with its type, for example
  ``{"u_color": "vec3", "u_bands": "float", "tt_Time": "float"}``.
- The value belongs to **one material**. Two materials built from the same
  bytecode keep separate values.
- A uniform that was never set reads as zero (``False`` for a ``bool``), so
  ``reg.set_variable`` before ``add_shader`` is optional when the value is set
  every frame.
- The engine uniforms the shader was compiled with (``tt_Time``,
  ``tt_Resolution``, …) are in the same list. The engine sets them; see
  `The clock of the shaders`_.
- For a value that is the same in every shader, see
  `One value for every shader`_; for a value of one object, see
  `One value for one node`_.

Errors:

.. list-table::
   :header-rows: 1
   :widths: 25 75

   * - Exception
     - Cause
   * - ``KeyError``
     - The shader does not declare this name. The message lists the names it has.
   * - ``TypeError``
     - The value has the wrong type, for example a ``float`` for a ``vec3``.
   * - ``ValueError``
     - The material id is out of range, or is not a shader material.

Working references: ``demos/2d/clockwork.py`` (angles and the time of day) and
``demos/2d/dune_caravan.py`` (about 120 uniforms set every frame).

One value for every shader
^^^^^^^^^^^^^^^^^^^^^^^^^^

Some values are the same in the whole scene: the fog distance, the color of
the night, a flash. Give them once to the render context, not to each material:

.. code-block:: python

    def initialize(self) -> None:
        self.rc.set_global_uniform("u_fog", 14.0)
        self.rc.set_global_uniform("u_night", glm.vec3(0.02, 0.03, 0.08))
        # … add the shaders: each one that declares u_fog or u_night gets the value

    def before_render_step(self) -> None:
        self.rc.set_global_uniform("u_flash", self.flash)

- ``rc.set_global_uniform(name, value)`` writes the value in every shader that
  declares ``name``, and returns how many it wrote. A shader that does not
  declare the name is left alone.
- **The shaders added later get it too**, in place of the value they were
  compiled with. So the call can come before or after ``add_shader``.
- The name is an ordinary uniform of the shader: it must be in the
  ``globals_dict`` of each shader that reads it.
- Between a global value and a value given to one material with
  ``set_shader_uniform``, **the last call wins**. To make an exception for one
  material, call ``set_shader_uniform`` after ``set_global_uniform``.
- ``TypeError`` when a shader declares the name with another type: no shader is
  changed. ``add_shader`` raises the same error for a new shader that does not
  agree with a global value.
- ``rc.material_buffer.get_global_uniform(name)``, ``global_uniforms()`` and
  ``remove_global_uniform(name)`` read and forget them. Forgetting a global
  value leaves the shaders as they are.

Working reference: ``demos/3d/sprite_wood.py`` (fog, night color, and the
lightning of the ``l`` key).

The clock of the shaders
^^^^^^^^^^^^^^^^^^^^^^^^

A shader that declares one of these names gets its value from the engine at
each frame. No ``*_reg`` field and no call per material:

.. list-table::
   :header-rows: 1
   :widths: 25 75

   * - Uniform
     - Value
   * - ``tt_Time``
     - Seconds since the view started (``time_since_start()``).
   * - ``tt_DeltaTime``
     - Seconds since the previous frame.
   * - ``tt_Frame``
     - Number of the frame, from 0.
   * - ``tt_Resolution``
     - Size of the view in cells.
   * - ``tt_Near``, ``tt_Far``
     - Clip distances of the camera given to ``render``.

- ``TT3DViewStandAlone`` calls ``self.rc.set_clock(self.time_since_start())``
  before each frame. With your own loop around a ``RustRenderContext``, call
  ``rc.set_clock(time)`` once per frame before ``rc.render(camera)``;
  ``delta_time`` and ``frame`` are computed when they are not given.
- A shader added while the scene runs (an effect that starts) is drawn with
  the clock of the current frame from its first frame.
- The name must still be in the ``globals_dict`` given to
  ``all_passes_compilation``, as for any uniform.
- **A material on its own clock**: ``material_buffer.set_shader_time(material, t)``
  (and ``set_shader_delta_time``, ``set_shader_frame``, ``set_shader_near``,
  ``set_shader_far``) still work, and a material set this way keeps its value:
  the engine does not write over it. Use it for a paused object or a
  slow-motion effect.

One value for one node
^^^^^^^^^^^^^^^^^^^^^^

Many objects often share a material and differ by one value: the frame of an
animation, a tint, a flash when an enemy is hit. Give that value to the node:

.. code-block:: python

    for enemy in self.enemies:           # all drawn with self.guard_material
        enemy.set_uniform("u_tint", enemy.color)

    def on_hit(self, enemy) -> None:
        enemy.set_uniform("u_flash", 1.0)     # this enemy only

    def on_recover(self, enemy) -> None:
        enemy.clear_uniform("u_flash")        # the value of the material again

- ``node.set_uniform(name, value)`` works on every node that has a material, in
  2D and in 3D. The shader of the material must declare ``name``; the value has
  the same types as for ``set_shader_uniform``.
- The other nodes keep the value of the material. **The value of a node always
  comes first**, before the value of the material and before a global value.
- It can be called before the node is added to the scene, and the value
  follows the node when ``set_material_id`` gives it another material.
- A node that is removed keeps its values, and has them again when it is added
  back. The node that takes its place in the buffers does not get them.
- ``node.get_uniform(name)`` returns the value of the node, or ``None`` when
  the node uses the value of the material. ``node.clear_uniform()`` without a
  name removes all the values of the node.
- The children of the node do not get the value: set it on each node.
- The errors are the ones of ``set_shader_uniform`` (``KeyError``,
  ``TypeError``, ``ValueError``). For a node that is not in the scene yet, they
  are raised when it is added.
- Cost: a few register writes for each cell drawn by a node that has values.
  The nodes without values cost nothing more.

Working reference: ``demos/3d/sprite_wood.py``: 120 trees on 3 materials, each
tree with its own tint.

One helper for every shader of a scene
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

A scene with several **different** shaders (a sky, a floor, some objects)
repeats the same steps for each of them. Put them in one method of the view.
It compiles the source, sets the uniforms given as keyword arguments and adds
the material:

.. code-block:: python

    def add_shader(self, src: str, entry: str, blend_mode=None, **uniforms) -> int:
        # Uniform types come from the values: 1.5 -> float, glm.vec3(...) -> vec3.
        types = {name: type(value) for name, value in uniforms.items()}
        bytecode, regs = all_passes_compilation(
            src, entry, {GLOBAL_VAR_TT_TIME: float, **types}
        )
        for name, value in uniforms.items():
            regs.set_variable(name, value)
        shader = materials.ShaderPy(
            bytecode,
            default_glyph=find_glyph_indices_py("▀"),
            register_seed=regs.get_register_list(),
            ssa_json=regs.ssa_json(),
            blend_mode=blend_mode,
        )
        return self.rc.material_buffer.add_shader(shader)

    def initialize(self) -> None:
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)  # slot 0
        sky_mat = self.add_shader(SKY_SRC, "sky")
        red_mat = self.add_shader(WALL_SRC, "wall", u_color=glm.vec3(0.9, 0.2, 0.2))
        water_mat = self.add_shader(WATER_SRC, "water", blend_mode="alpha_blend")

Notes:

- Add the static material of slot 0 **before** the first call.
- Pass uniform values with their exact type: ``2.0`` and not ``2`` for a
  ``float``, ``glm.vec3(...)`` and not a tuple for a ``vec3``.
- Each call compiles the source again. This is fine for a few materials; for
  many variants of one shader, compile once and use ``fork()`` as shown above.
- Every shader declares ``tt_Time``, whether it reads it or not; the view
  feeds it (see `The clock of the shaders`_).

Working references: ``demos/3d/lantern_lake.py`` and ``demos/3d/neon_drive.py``.


Switching between double and single rendering
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

*Double* rendering draws a cell with ``▀`` and one color per half (``tt_TexCoord0``
and ``tt_TexCoord1``); *single* rendering draws it with ``█`` and one color. To let
the user compare them while the scene runs, derive the view from
``DualRenderingView`` and declare both versions of each material:

.. code-block:: python

    from tt3de.textual.rendering_switch import DualRenderingView

    class MyView(DualRenderingView):  # or (DualRenderingView, TT3DFpsView)
        def initialize(self) -> None:
            ...
            mesh.material_id = self.add_rendering_pair(
                double_id=self.add_version(DOUBLE_SRC, "▀"),
                single_id=self.add_version(SINGLE_SRC, "█"),
            )

The view gets an overlay with the frame time of each mode; clicking it or pressing
``m`` switches. Update uniforms such as the time on both materials. Complete example:
``demos/3d/neon_drive.py``.


Lighting
--------

``RustRenderContext`` owns a ``LightBufferPy`` (default empty, capacity 16, max 32).
Author lights in **world space**; each frame ``render()`` transforms them to
**view space** with the active 3D view matrix (OpenGL ``glLightfv`` convention).
TTSL shaders then query slots with ``tt_lightCount``, ``tt_lightType``,
``tt_lightColor``, ``tt_lightDirection``, ``tt_lightPosition``, and
``tt_lightAttenuation``. Direction is **toward** the light, so a surface is lit
when ``dot(n, L)`` is positive, with ``n`` the **outward** normal. ``tt_Normal``
points the other way on visible faces: use ``n: vec3 = -normalize(tt_Normal)``
(see `Culling, winding, and normals`_). Lighting is shader-only: StaticColor /
texture materials are unchanged.

.. code-block:: python

    from tt3de.tt3de import LightBufferPy

    lights = self.rc.light_buffer  # or LightBufferPy(capacity=16)
    lights.set_ambient(0, color=(0.15, 0.15, 0.15))
    lights.set_directional(
        1,
        color=(0.8, 0.8, 0.7),
        direction=(0.0, -1.0, -0.5),
    )
    lights.set_point(
        2,
        color=(1.0, 0.6, 0.3),
        position=(3.0, 2.0, 0.0),
        attenuation=(1.0, 0.09, 0.032),
    )

Pair accessors with ``tt_Normal`` and ``tt_ViewPos`` for Lambert + point
attenuation. See ``demos/3d/ttsl_lighting.py`` and :doc:`ttsl`.


2D world
--------

.. figure:: _static/screenshots/primitives_2d.svg
   :width: 100%
   :align: center
   :alt: 2D primitives: points, lines, polygon, and textured unit squares

   Points, lines, a triangle polygon, and unit squares with different materials
   (:source:`source <scripts/screenshot_apps/primitives_2d.py>`).

Core classes
^^^^^^^^^^^^

- ``TT2DNode``: scene graph container node
- ``TT2DPoints``: points
- ``TT2DLines``: line segments
- ``TT2DPolygon``: polygon mesh + triangle index list
- ``TT2DRect``: axis-aligned rectangle given by two corners
- ``TT2DUnitSquare``: utility quad primitive

Adding points and lines
^^^^^^^^^^^^^^^^^^^^^^^

.. code-block:: python

    from tt3de.points import Point3D
    from tt3de.textual_standalone import TT3DViewStandAlone
    from tt3de.tt_2dnodes import TT2DNode, TT2DPoints, TT2DLines

    class PointsAndLinesView(TT3DViewStandAlone):
        def initialize(self) -> None:
            root = TT2DNode()
            root.add_child(TT2DPoints(point_list=[Point3D(0.0, 0.0, 0.0)], material_id=1))
            root.add_child(
                TT2DLines(
                    point_list=[Point3D(-0.5, -0.5, 0.0), Point3D(0.5, 0.5, 0.0)],
                    material_id=2,
                )
            )
            self.rc.append_root(root)

Adding polygons
^^^^^^^^^^^^^^^

``TT2DPolygon`` expects vertices, triangle indices, and optionally UVs.

.. code-block:: python

    from tt3de.points import Point2D, Point3D
    from tt3de.textual_standalone import TT3DViewStandAlone
    from tt3de.tt_2dnodes import TT2DNode, TT2DPolygon

    class TexturedTriangleView(TT3DViewStandAlone):
        def initialize(self) -> None:
            poly = TT2DPolygon(
                point_list=[
                    Point3D(-0.5, -0.5, 0.0),
                    Point3D(0.0, 0.5, 0.0),
                    Point3D(0.5, -0.5, 0.0),
                ],
                triangles=[(0, 1, 2)],
                uvmap=[(Point2D(0.0, 0.0), Point2D(0.5, 1.0), Point2D(1.0, 0.0))],
                material_id=7,
            )
            root = TT2DNode()
            root.add_child(poly)
            self.rc.append_root(root)

Animating 2D nodes
^^^^^^^^^^^^^^^^^^

Use ``update_step`` on the same view class to update transforms or materials each frame.

.. code-block:: python

    from pyglm import glm

    from tt3de.textual_standalone import TT3DViewStandAlone

    class OrbitingGlyphView(TT3DViewStandAlone):
        def initialize(self) -> None:
            # Build self.some_node (for example a TT2DUnitSquare) and append its root here.
            ...

        def update_step(self, delta_time: float) -> None:
            t = self.time_since_start()
            x = glm.sin(t)
            y = glm.cos(t)
            self.some_node.set_local_transform(glm.translate(glm.vec3(x, y, 0.0)))

Adding and removing nodes at run time
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

A scene can change after ``initialize``. This works the same way for 2D and 3D
nodes.

.. code-block:: python

    def on_event(self, event) -> None:
        if isinstance(event, events.Click):
            spark = TT2DPoints(point_list=[Point3D(0.0, 0.0, 0.0)], material_id=1)
            self.root.add_child(spark)      # drawn from the next frame
            self.sparks.append(spark)
        elif isinstance(event, events.Key) and event.key == "c":
            for spark in self.sparks:
                spark.remove()              # no longer drawn
            self.sparks.clear()

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - Call
     - Effect
   * - ``parent.add_child(node)``
     - Adds the node. When the parent is already in the scene, the node and
       its children are drawn from the next frame.
   * - ``node.remove()``
     - Removes the node and its children, from its parent or from the roots.
   * - ``parent.remove_child(node)``
     - Same, called on the parent.
   * - ``self.rc.remove_root(node)``
     - Removes a node that was added with ``append_root``.

- A removed node keeps its children and its settings. It can be added again,
  to the same parent or to another one.
- A removed node gives back its vertices, UVs, geometry slots and transform
  slots. Nodes added later reuse them, so a scene that adds and removes nodes
  all the time does not fill the buffers.
- A node can be in the scene only once. Adding it a second time raises
  ``ValueError``.
- **Draw order:** a new node may take the slot of a removed one, so two shapes
  at the same depth are not always drawn in the order they were added. Give
  them different ``z`` values to fix which one is in front.

The buffers grow when a new node needs more room (see `Buffer sizes`_). With
``auto_grow_buffers=False`` they keep the size chosen when the view is created:

.. code-block:: python

    view = MyView(
        auto_grow_buffers=False,
        vertex_buffer_size=4096,      # 3D vertices
        vertex_2d_buffer_size=4096,   # 2D vertices
        uv_buffer_size=4096,          # one entry per triangle or segment with UVs
        geometry_buffer_size=1024,    # one entry per drawable node
        transform_buffer_size=512,    # one entry per node
    )

When a node does not fit in such a view, ``add_child`` or ``append_root`` raises
``RuntimeError`` or ``ValueError`` with the name of the full buffer, and the
scene is left as it was before the call. A removed node frees one block of
vertices; after many removals of different sizes the free space can be in
several small blocks, so keep some margin above the largest number of vertices
in use.

To replace most of a scene at once (as ``demos/2d/spirograph.py`` does on
resize), it is simpler to clear the buffers and insert the nodes again.

Filling the whole view
^^^^^^^^^^^^^^^^^^^^^^

A ``TT2DPolygon`` or a ``TT2DRect`` that covers the view, or extends past it,
fills every cell, including the last row and the last column. A background
needs no extra row or column and no change to the size of the canvas.
Points and lines are different: they are drawn **in** a cell, so their
coordinates stop at the last cell.

Raster sprite-sheet fonts
^^^^^^^^^^^^^^^^^^^^^^^^^

``RasterFont`` loads a chroma-keyed glyph atlas, uploads one texture per
tile, and builds one ``ShaderPy`` material per glyph. It is an asset-loading
helper, not a text layout engine (no kerning, wrapping, baseline, or shaping).

The bundled example sheet is ``models/fonts/default_32px.png`` with layout
in ``models/fonts/default_32px.json``. The JSON ``grid`` is row-major: first
row digits ``0``–``7``, then ``8`` / ``9`` and pointer sprites, then
``space`` / ``.`` / ``:``. Pure blue ``(0, 0, 255)`` is transparent. Add a
new glyph by drawing a tile and naming that cell in the JSON; no Python
enum edit is required. Named sprites (``mouse_pointer``, ``cross``, …)
are looked up with ``material_named``. Pass ``char_to_tile`` only to
override the sidecar.

Reserve material slot 0 as a static fill before loading the font (cleared
depth samples use ``material_id=0``). Advanced users can still upload tiles
and create materials by hand; see :doc:`ttsl` for the two-UV key-color
shader pattern.

.. code-block:: python

    from pathlib import Path
    from tt3de.raster_font import RasterFont
    from tt3de.tt3de import find_glyph_indices_py

    self.rc.material_buffer.add_static(
        (0, 0, 0), (0, 0, 0), find_glyph_indices_py(" ")
    )
    font = RasterFont.load(
        self.rc.texture_buffer,
        self.rc.material_buffer,
        Path("models/fonts/default_32px.png"),
    )
    mat_ids = font.material_ids("12:34")
    cursor_mat = font.material_named("mouse_pointer")
    # assign mat_ids[i] on each TT2DUnitSquare; set ``node.transparent = True``
    # so keyed (blue) half-cells composite over the background.

Working reference: ``demos/2d/bouncing_clock.py``.


3D world
--------

.. figure:: _static/screenshots/primitives_3d.svg
   :width: 100%
   :align: center
   :alt: 3D primitives: triangle, square, circle, gizmo lines, and loaded OBJ model

   Prefab triangle, square, circle, axis gizmo, and a loaded OBJ cube
   (:source:`source <scripts/screenshot_apps/primitives_3d.py>`).

Core classes
^^^^^^^^^^^^

- ``TT3DNode``: 3D scene graph container
- ``Prefab3D``: helper constructors for test geometry (triangle, square, gizmos, circle, cube, lat-long sphere)
- ``TT3DSprite``: a picture on one quad that faces the camera (see `A sprite on one quad`_)
- ``fast_load(...)``: loads meshes/textures from files

Adding primitive meshes
^^^^^^^^^^^^^^^^^^^^^^^

.. code-block:: python

    from pyglm import glm

    from tt3de.prefab3d import Prefab3D
    from tt3de.textual_standalone import TT3DViewStandAlone
    from tt3de.tt_3dnodes import TT3DNode

    class ElevatedTriangleView(TT3DViewStandAlone):
        def initialize(self) -> None:
            root = TT3DNode()
            tri = Prefab3D.unitary_triangle()
            tri.material_id = 6
            tri.local_transform = glm.translate(glm.vec3(0.0, 1.0, 0.0))
            root.add_child(tri)
            self.rc.append_root(root)

Prefab shapes: size, position and UV
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

To place a prefab, or to draw a pattern on it from a shader, you need to know
where it sits before any transform and how its texture coordinates run.

.. list-table::
   :header-rows: 1
   :widths: 24 38 38

   * - Prefab
     - Shape before any transform
     - Texture coordinates
   * - ``unitary_triangle()``
     - Corners ``(0,0,0)``, ``(1,0,0)``, ``(1,1,0)``, in the XY plane
     - ``U = x``, ``V = y``
   * - ``unitary_square()``
     - ``x`` and ``y`` from 0 to 1, ``z = 0``. One **corner** is at the origin,
       not the center
     - ``U = x``, ``V = y``: U grows towards +X, V towards +Y
   * - ``unitary_circle(n)``
     - Disc of radius 0.5 centered on the origin, in the XY plane, ``n`` segments
     - ``U = 0.5 + x``, ``V = 0.5 + y``
   * - ``unitary_cube(half_extent=0.5)``
     - Centered on the origin, from ``-half_extent`` to ``+half_extent`` on each
       axis
     - Each face has the full 0 to 1 square. On the four side faces V is 0 at
       the bottom and 1 at the top
   * - ``latlong_uv_sphere(radius, ...)``
     - Centered on the origin, poles on the Y axis
     - U goes once around the Y axis. V is 0 at the +Y pole and 1 at the -Y pole
   * - ``unitary_Point()``
     - One point at the origin
     - Not used
   * - ``unitary_line(axis)``
     - From the origin to 1 on the chosen axis (0 = X, 1 = Y, 2 = Z)
     - From ``(0, 0)`` to ``(1, 1)`` along the line

The triangle, the square and the circle are flat and visible from the ``-Z``
side only (see `Culling, winding, and normals`_). The cube and the sphere are
visible from the outside.

**A backdrop** facing a camera that looks towards +Z needs no rotation. Move
the corner and scale; V goes up:

.. code-block:: python

    sky = Prefab3D.unitary_square()
    sky.material_id = sky_mat
    # 240 wide, 60 high, centered on x = 0, standing on y = 0, at z = 60
    sky.local_transform = glm.translate(glm.vec3(-120, 0, 60)) * glm.scale(
        glm.vec3(240, 60, 1)
    )

**A floor** is the same square laid down with a quarter turn around X. It is
then visible from above; U still follows +X and V now follows +Z:

.. code-block:: python

    floor = Prefab3D.unitary_square()
    floor.material_id = floor_mat
    # x from -80 to 80, z from -10 to 60, at y = 0
    floor.local_transform = (
        glm.translate(glm.vec3(-80, 0, -10))
        * glm.rotate(glm.radians(90.0), glm.vec3(1, 0, 0))
        * glm.scale(glm.vec3(160, 70, 1))
    )

In the shader, ``tt_TexCoord0.x * 160.0`` is then a distance in world units
across the floor, and ``tt_TexCoord0.y * 70.0`` along it.

**Reshaping a prefab.** A prefab is a plain list of vertices until it is added
to the render context, so you can move them first. Texture coordinates are not
changed. Collapsing the top of a cube gives a pyramid:

.. code-block:: python

    pyramid = Prefab3D.unitary_cube()
    for p in pyramid.vertex_list:
        # top corners go to the apex; the base moves from y = -0.5 to y = 0
        p.x, p.y, p.z = (0.0, 1.0, 0.0) if p.y > 0 else (p.x, 0.0, p.z)

Each side is now a triangle whose base runs from UV ``(0, 0)`` to ``(1, 0)``
and whose apex is at ``(0, 1)``. V is still the height, so
``fract(tt_TexCoord0.y * 5.0)`` draws horizontal bands, and the distance to the
closest edge is the smallest of ``u``, ``v`` and ``1 - u - v``. Working
references: ``demos/3d/neon_drive.py`` (pyramids) and
``demos/3d/lantern_lake.py`` (narrowed base).

Glyph points over a shaded background
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

A point drawn with ``add_static(front, back, glyph)`` fills its whole cell: the
glyph takes the front color and the rest of the cell takes the back color. Over
a black background this is invisible. Over a shaded sky, each snowflake or star
sits in a black box.

To keep what is behind, the point must write only its glyph and its front
color, and be drawn in the transparent pass, after the background:

.. code-block:: python

    from tt3de.tt3de import find_glyph_indices_py, materials

    def glyph_material(self, glyph: str, rgb) -> int:
        cell = materials.StaticColorPy(
            True,   # front: write the glyph color
            False,  # back: keep the color already in the cell
            True,   # glyph: write the glyph
            (*rgb, 255),
            (0, 0, 0, 0),
            find_glyph_indices_py(glyph),
            blend_mode="alpha_blend",
            glyph_policy="replace_from_shader",
        )
        return self.rc.material_buffer.add_static_color(cell)

    flake = Prefab3D.unitary_Point()
    flake.material_id = self.glyph_material("*", (255, 255, 255))
    flake.transparent = True  # before append_root / add_child
    self.rc.append_root(flake)

Three details:

- ``transparent = True`` is required. In the opaque pass only one node is
  shaded per cell, so the background behind the point would not be drawn at
  all.
- Behind a ``▀`` half-block shader, the cell keeps its **lower** sample as
  background; the upper one is replaced by the glyph color.
- ``find_glyph_indices_py`` raises ``ValueError`` for a glyph that is not in
  the table: choose another one. ``get_glyph_set()`` returns the whole table,
  and ``glyph_indices(" .:-=+*#%@")`` looks up several glyphs at once.

One point is one node: with fixed buffers, a few hundred of them need a larger
``transform_buffer_size`` (see `Buffer sizes`_). Working reference:
``demos/3d/winter_night.py`` (snowflakes and the star).

A sprite on one quad
^^^^^^^^^^^^^^^^^^^^

A sprite is a picture with empty texels around the drawing: an enemy, a tree,
a pickup. ``TT3DSprite`` is a node for it: **one quad** that turns to the camera
by itself, with a size, an anchor and a frame of a sprite sheet.

.. code-block:: python

    from pyglm import glm
    from tt3de.tt_3dnodes import TT3DSprite

    def initialize(self):
        # pixels: (r, g, b, a) tuples, the top row of the picture first;
        # a = 0 where the picture is empty. Here a sheet of 4 x 2 pictures.
        texture = self.rc.texture_buffer.add_texture(
            width, height, pixels, False, False, "nearest"
        )
        guard_material = TT3DSprite.texture_material(self.rc, texture)

        self.enemy = TT3DSprite(
            material_id=guard_material,
            size=(1.0, 1.6),              # world units
            frames=(4, 2),                # columns and rows of the sheet
        )
        self.rc.append_root(self.enemy)

    def update_step(self, delta_time):
        self.enemy.position = glm.vec3(x, 0.0, z)     # where its feet are
        self.enemy.frame = int(self.time_since_start() * 8) % 8

.. list-table::
   :header-rows: 1
   :widths: 22 78

   * - Argument
     - Meaning
   * - ``material_id``
     - The material that draws the picture. Several sprites can share it.
   * - ``size``
     - Width and height in world units. Can be changed later (``sprite.size``).
   * - ``position``
     - Where the anchor is. Can be changed later (``sprite.position``).
   * - ``anchor``
     - The point of the picture that is at ``position``: ``(0, 0)`` is the
       bottom left, ``(1, 1)`` the top right. Default ``(0.5, 0)``, the middle
       of the bottom edge: the sprite stands on its position. Fixed when the
       sprite is created.
   * - ``frames``, ``frame``
     - Columns and rows of the sheet, and the picture shown. Frame 0 is the top
       left picture, then row by row. ``sprite.frame = n`` changes it;
       ``ValueError`` for a frame that is not in the sheet.
   * - ``flip_x``
     - ``True`` mirrors the picture, for a character that walks the other way.
   * - ``billboard``
     - ``"upright"`` (default), ``"screen"`` or ``None``, see below.
   * - ``transparent``
     - ``True`` (default) draws the sprite in the transparent pass: outlines of
       half a cell.

What to know:

- **The material decides what is drawn, and it must be a cutout.**
  ``TT3DSprite.texture_material(rc, texture)`` adds one without a shader: two
  texels per cell, and the texels with alpha 0 hide nothing. For your own
  shader, give ``ShaderPy`` the arguments ``cutout=True``,
  ``blend_mode="alpha_blend"`` and ``glyph_policy="replace_from_shader"``, and
  sample the texture at ``tt_TexCoord0`` and ``tt_TexCoord1``: they cover the
  current frame only, so the shader does not need the frame number.
- **The first row of the texture is the top of the picture**, as in an image
  file. (A plain quad such as ``Prefab3D.unitary_square`` has the first row at
  the bottom.)
- ``position`` and ``size`` write the transform of the node. Use them, or
  ``set_local_transform``, not both.
- One value for one sprite (a tint, a flash): ``sprite.set_uniform``, see
  `One value for one node`_.
- A cutout shader runs once more on the cells of the quad that nothing hides
  yet, to know if they are empty. Keep it short when many sprites cover each
  other.
- Two sprites of the transparent pass that overlap: the nearest one wins each
  cell it draws in. On the cells of its outline, its empty half shows the
  opaque scene, not the sprite behind.
- ``self.rc.material_buffer.set_cutout(material, False)`` turns the flag off for
  a material that is already in the buffer.

The rules of the rasterizer are in *Cutout materials* in :doc:`low_level_api`.
Working reference: ``demos/3d/sprite_wood.py``, a wood of 120 sprite nodes on
three tree drawings, where ``c`` turns the cutout off and on.

Nodes that face the camera
^^^^^^^^^^^^^^^^^^^^^^^^^^

Every 3D node has a ``billboard`` property. With it, the engine replaces the
rotation of the node at each render: nothing is computed in Python, and the
node keeps facing the camera when the camera moves.

.. code-block:: python

    halo = Prefab3D.unitary_square()
    halo.billboard = "screen"
    self.rc.append_root(halo)

.. list-table::
   :header-rows: 1
   :widths: 20 80

   * - Value
     - Effect
   * - ``"upright"``
     - The node turns around its Y axis only, and stays vertical when the
       camera looks up or down: characters, trees, pickups on a floor.
   * - ``"screen"``
     - The node is always parallel to the screen: particles, halos, labels.
   * - ``None``
     - Default: the node follows its transform.

- The position and the scale of the transform are kept; only its rotation is
  replaced.
- The geometry turns around the origin of the node. Build it around the point
  that must not move: a quad from ``(-0.5, 0)`` to ``(0.5, 1)`` stands on its
  position. ``TT3DSprite`` does this from its ``anchor``.
- The children of the node are not turned: give each its own ``billboard``.
- The property can be changed at any time, before or after the node is added.

Lat-long UV sphere
^^^^^^^^^^^^^^^^^^

``Prefab3D.latlong_uv_sphere(radius=1.0, stacks=4, slices=10)`` returns a
faceted (flat-shaded) ``TT3DPolygon`` with a latitude–longitude tessellation
and per-triangle UVs in [0, 1].  Y-up, poles on ±Y.  Useful for ``tt_Normal``
lighting demos where per-face normals are expected.

.. code-block:: python

    from tt3de.prefab3d import Prefab3D

    sphere = Prefab3D.latlong_uv_sphere(0.5, stacks=6, slices=12)
    sphere.material_id = shader_mat_id
    root.add_child(sphere)

Culling, winding, and normals
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

3D triangles are **one-sided**: a triangle seen from behind is not drawn, and there
is no switch to disable this. If a mesh is invisible, look at it from the other side
first.

The normal of a triangle ``(a, b, c)`` is ``cross(b - a, c - a)``. The triangle is
drawn only when that normal points **away from the camera**. With the default
left-handed camera, its vertices then appear counter-clockwise on screen. For
example ``Prefab3D.unitary_square()`` is visible from the ``-Z`` side only.

Two consequences:

- On every visible face, ``tt_Normal`` points away from the camera. Shaders must
  negate it to get the outward normal used for lighting.
- ``mesh.flipped_normals = True``, set **before** ``append_root``, selects the other
  side. Visible faces still have a normal pointing away from the camera, so shaders
  do not change. ``fast_load(..., flip_triangles=True)`` sets this for loaded models.

**Seeing a flat mesh from both sides** takes two copies, one of them flipped:

.. code-block:: python

    for flipped in (False, True):
        quad = Prefab3D.unitary_square()
        quad.material_id = material_id
        quad.flipped_normals = flipped
        self.rc.append_root(quad)

**Seeing a sphere from the inside**, for a sky around the camera:

.. code-block:: python

    sky = Prefab3D.latlong_uv_sphere(90.0, stacks=10, slices=16)
    sky.material_id = sky_material_id
    sky.flipped_normals = True
    self.rc.append_root(sky)

Loading models
^^^^^^^^^^^^^^

.. code-block:: python

    from tt3de.asset_fastloader import fast_load
    from tt3de.textual_standalone import TT3DViewStandAlone
    from tt3de.tt_3dnodes import TT3DNode

    class ObjCubeRootView(TT3DViewStandAlone):
        def initialize(self) -> None:
            self.root3Dnode = TT3DNode()
            mesh = fast_load("models/cube.obj", reverse_uv_v=False, flip_triangles=True)
            mesh.material_id = 11
            self.root3Dnode.add_child(mesh)
            self.rc.append_root(self.root3Dnode)

Animating 3D nodes
^^^^^^^^^^^^^^^^^^

.. code-block:: python

    from pyglm import glm

    from tt3de.textual_standalone import TT3DViewStandAlone

    class SpinningCubeView(TT3DViewStandAlone):
        def initialize(self) -> None:
            # Load or build self.cube and append a 3D root in this method.
            ...

        def update_step(self, delta_time: float) -> None:
            self.cube.apply_transform(glm.rotate(delta_time, glm.vec3(0, 1, 0)))


Text over the picture
---------------------

``self.rc.draw_text`` writes text on the canvas, one character per cell. Call it
in ``post_render_step``: the next frame clears the canvas, so write the text
again every frame.

.. code-block:: python

    def post_render_step(self) -> None:
        last_row = self.rc.height - 1
        self.rc.draw_text(last_row, 1, "space: next palette")
        self.rc.draw_text(0, 1, " PAUSED ", front=(0, 0, 0), back=(255, 200, 0))

- Row 0 is the top row, column 0 is the left column.
- Without ``back``, each cell keeps its back color.
- ``"\n"`` goes to the next row, back at the starting column.
- Text outside of the view is cut. The call returns the number of cells written.
- ``skip_spaces=True`` leaves the picture visible behind the spaces. Use it for
  ASCII art.
- A character that is not in the glyph table raises ``ValueError``, and nothing
  is written.


Camera, debug view, and events
------------------------------

Every view owns a camera, ``self.camera`` (a ``GLMCamera``). It is created
before ``initialize`` runs.

The 3D camera
^^^^^^^^^^^^^

By default the camera is at ``(0, 2, -7)`` and looks along ``+Z``. On screen,
``+X`` is to the right and ``+Y`` is up (left-handed projection).

.. code-block:: python

    def initialize(self) -> None:
        self.camera.set_projectioninfo(
            fov_radians=glm.radians(60.0), dist_min=0.1, dist_max=100.0
        )
        self.camera.move_at(glm.vec3(0.0, 1.5, -5.0))
        self.camera.point_at(glm.vec3(0.0, 0.0, 0.0))

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Method
     - Effect
   * - ``move_at(pos)``
     - Place the camera at a world position
   * - ``point_at(pos)``
     - Turn the camera toward a world position. Call it **after** ``move_at``:
       it uses the current position.
   * - ``move(delta)``, ``move_forward(dist)``, ``move_side(dist)``
     - Move relative to the current position or direction
   * - ``set_yaw_pitch(yaw, pitch)``, ``rotate_left_right(angle)``, ``rotate_up_down(angle)``
     - Set or change the orientation, in radians
   * - ``set_projectioninfo(fov_radians, dist_min, dist_max)``
     - Field of view and clip distances. Every argument is optional.

Projection defaults are an 80° field of view (measured across the width of the
view), ``dist_min=1`` and ``dist_max=100``. Anything closer than ``dist_min`` or
farther than ``dist_max`` is clipped: lower ``dist_min`` when the camera gets
close to a mesh. Shaders that read ``tt_Near`` / ``tt_Far`` must be given the
same two values (``material_buffer.set_shader_near`` / ``set_shader_far``).

The camera does not look at a target by itself. To orbit, move it and aim it
again every frame:

.. code-block:: python

    def update_step(self, delta_time: float) -> None:
        angle = self.time_since_start() * 0.2
        self.camera.move_at(
            glm.vec3(math.sin(angle) * 5.0, 1.5, -math.cos(angle) * 5.0)
        )
        self.camera.point_at(glm.vec3(0.0, 0.0, 0.0))

Lights are given in world space and follow the camera automatically (see
`Lighting`_).

The 2D camera
^^^^^^^^^^^^^

2D nodes use ``set_zoom_2D(zoom)``, ``set_position_2d(glm.vec2(...))`` and
``set_viewport_scale_mode(mode)``. The mode decides how the 2D unit square maps
to a view that is not square:

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - ``ViewportScaleMode``
     - Effect
   * - ``FIT`` (default)
     - Keep proportions; the whole unit square stays visible
   * - ``FILL``
     - Keep proportions; cover the whole view and crop what does not fit
   * - ``STRETCH``
     - Ignore proportions; the unit square is stretched to the view
   * - ``SCREEN_FILL``
     - No fitting: 2D units are scaled to terminal cells

``ViewportScaleMode`` has **no effect on 3D** rendering; the 3D projection
always keeps proportions.

Debug view and events
^^^^^^^^^^^^^^^^^^^^^

- ``DebuggedView(...)`` wraps a view and displays useful debug state.
- ``TT3DFpsView`` provides FPS-like navigation behavior: click to capture the
  mouse, move with the keyboard, ``escape`` to release.
- You can override ``on_event`` in your view for keyboard/mouse interactions.


Recommended reading order
-------------------------

1. ``demos/2d/standalone.py`` (smallest setup)
2. ``demos/2d/material_test.py`` (materials and geometry variety)
3. ``demos/2d/ttsl_square.py`` (compiled TTSL + ``ShaderPy`` on a quad)
4. ``demos/2d/bouncing_clock.py`` (``RasterFont`` glyph sprites)
5. ``demos/3d/triangle_test.py`` (basic 3D primitives)
6. ``demos/3d/some_models.py`` (assets, texture materials, interaction)

The full list, with what each demo shows, is in :doc:`demo_gallery`.
