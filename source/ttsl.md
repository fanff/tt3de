---
hide-toc: true
---

Tiny Tiny Shader Language (TTSL)
=================================

Built-in variables
------------------

**Implicit inputs (per cell)** — `tt_FragCoord`, `tt_FragPos`, `tt_Normal`, `tt_ViewPos`, `tt_TexCoord0`, `tt_TexCoord1`, `tt_FrontFacing`, `tt_FragDepth`, `tt_LineCoord`, `tt_PointCoord`, `tt_PrimitiveID` are built into the compiler and filled by the material bridge each shaded cell; they are **not** `globals_dict` keys.

**Engine uniforms** — `tt_Time`, `tt_DeltaTime`, `tt_Frame`, `tt_Resolution`, `tt_Near`, and `tt_Far` are **host uniforms**: for each name the shader references, pass that key in `globals_dict` with the type shown below so compilation allocates the matching register. The engine finds the register by the name and writes the value for every shader at each frame: no `*_reg` argument of `ShaderPy` and no call per material are needed.

**User-defined uniforms** — Any other global you read in TTSL (for example ``u_color`` as ``glm.vec3``, ``u_uv_bias`` as ``glm.vec2``) must also appear in ``globals_dict`` with the correct **type object**. After ``all_passes_compilation``, call ``RegisterSettings.set_variable(name, value)`` and pass ``register_seed=reg_settings.get_register_list()`` plus ``ssa_json=reg_settings.ssa_json()`` into ``ShaderPy`` so the material snapshot and Cranelift use the same register indices. These are the starting values; to change one while the scene runs, call ``material_buffer.set_shader_uniform(material_id, name, value)``. See [TTSL Compiler](ttsl_compiler.md) for a full example.

A user-defined uniform can get its value from three places. For each shaded cell the first one that exists is used: the value of the **node** (``node.set_uniform(name, value)``, for one object among many that share the material), then the value of the **material** (``set_shader_uniform``) or the **global** value (``rc.set_global_uniform(name, value)``, for every shader that declares the name), where the last call of the two wins. See *One value for every shader* and *One value for one node* in [High Level API](high_level_api.rst).

**Availability** for built-ins is **Shipped** (compiler + material bridge), **Planned** (roadmap intent), or **Missing** (specified below for depth workflows but **not** implemented in the compiler or Rust renderer yet—no registers or setters today).

| Name               | Type  | Range / Units                          | Description | Availability |
|--------------------|-------|----------------------------------------|-------------|--------------|
| tt_FragCoord       | vec2  | x:[0..res.x-1], y:[0..res.y-1]         | Window-space cell coordinate of the current shaded cell. Equivalent to gl_FragCoord.xy (cell-level, integer-like). ``x`` is the column and ``y`` the row, with **row 0 at the top** of the view. With ``tt_Resolution`` it gives a screen UV: ``(tt_FragCoord.x + 0.5) / tt_Resolution.x``. | Shipped |
| tt_FragPos         | vec2  | [-1..1]                                | Normalized device-space position of the cell center. Equivalent to gl_Position → NDC mapping for fragments. Distinct from ``tt_ViewPos`` (view-space ``vec3`` surface point). | Shipped |
| tt_Normal          | vec3  | view space (engine-defined length)     | Interpolated geometric normal after the normal matrix / vertex stage. For typical ``TriangleBuffer`` 3D submission each corner carries the same triangle normal, so interpolation matches **flat** shading until per-vertex normals vary in mesh data. **Points away from the camera on visible faces**, so lighting needs ``n: vec3 = -normalize(tt_Normal)``; see *Lighting* below. Shaders should call ``normalize(tt_Normal)`` when a unit vector is required. Filled from ``PixInfo::normal`` / ``set_depth_content``; compiler seeds ``(0, 0, 1)`` like ``PixInfo`` default. Register: ``v3[2]`` (``v3[0..1]`` UV bridge, ``tt_ViewPos`` at ``v3[3]``). | Shipped |
| tt_ViewPos         | vec3  | view space (eye at origin)             | Interpolated fragment position after the model-view transform, perspective-correct like texture coordinates. Filled from raster for 3D triangles; ``(0, 0, 0)`` when the engine does not supply view-space varyings (2D / rect / line paths). Use with ``tt_FragDepth`` / clip uniforms for fog; depth remains authoritative for the depth test. Optional host override: ``DrawingBufferPy.set_depth_content(..., view_pos=...)``. Register bank: ``v3[3]`` (``v3[0..1]`` UV bridge, ``tt_Normal`` at ``v3[2]``). | Shipped |
| tt_Resolution      | vec2  | (width_cells, height_cells)            | Size of the render target in cells. Pass ``'tt_Resolution': glm.vec2`` in ``globals_dict`` when referenced. **Set by the renderer**: it is the size of the buffer being drawn, with nothing to bind and nothing to update on resize. ``MaterialBufferPy.set_shader_resolution`` replaces it with a value of your choice (non-positive dimensions are clamped to 1); after that call the renderer no longer changes it for this material. | Shipped |
| tt_PrimitiveID     | int   | [0..N-1]                               | Index of the primitive that generated this cell (depth winner). Mirrors gl_PrimitiveID. | Shipped |
| tt_FrontFacing     | bool  | true / false                           | Front-facing under current winding rules. Mirrors gl_FrontFacing; optional ``ShaderPy.front_facing_bool_reg`` binds the bool register the runtime fills each pixel. | Shipped |
| tt_TexCoord0       | vec2  | typically [0..1] (convention-defined)  | First interpolated texture coordinate set. Equivalent to a user-defined in vec2 or legacy gl_TexCoord[0]. | Shipped |
| tt_TexCoord1       | vec2  | typically [0..1] (convention-defined)  | Second interpolated texture coordinate set. Equivalent to gl_TexCoord[1] / multi-UV workflows. | Shipped |
| tt_Time            | float | seconds (>= 0)                         | Elapsed engine time. Pass ``'tt_Time': float`` in ``globals_dict`` when referenced. **Set by the engine** for every shader at each frame (``RustRenderContext.set_clock``, called by ``TT3DViewStandAlone``). ``MaterialBufferPy.set_shader_time`` gives one material its own time, which the engine then leaves alone. | Shipped |
| tt_DeltaTime       | float | seconds (>= 0)                         | Frame delta seconds. Pass ``'tt_DeltaTime': float`` when referenced. **Set by the engine** with ``tt_Time``; ``MaterialBufferPy.set_shader_delta_time`` for one material. | Shipped |
| tt_Frame           | int   | [0..]                                  | Frame counter. Pass ``'tt_Frame': int`` when referenced. Compiler seeds ``0``; **set by the engine** with ``tt_Time``, counted from 0; ``MaterialBufferPy.set_shader_frame`` for one material; values saturate at ``i32::MAX`` (no wrap). | Shipped |
| tt_FragDepth       | float | engine-defined (depth buffer units)    | Depth value for the shaded depth layer at this cell. Compiler seeds ``0.0``; ``ShaderMaterial`` writes ``ShaderPy.frag_depth_f32_reg`` from that layer each pixel when set (same pattern as ``tt_FrontFacing``). | Shipped |
| tt_Near            | float | (> 0), engine clip distance            | **Near clip distance** for the active projection (same units as depth buffering). Pass ``'tt_Near': float`` in ``globals_dict`` when referenced; compiler seeds ``0.1``; **set by the engine** from the camera given to ``RustRenderContext.render``. ``MaterialBufferPy.set_shader_near`` gives one material its own value. Use values consistent with the projection that produces ``tt_FragDepth``. | Shipped |
| tt_Far             | float | (> ``tt_Near``), engine clip distance    | **Far clip distance** for the active projection. Pass ``'tt_Far': float`` when referenced; compiler seeds ``100.0``; **set by the engine** like ``tt_Near``; ``MaterialBufferPy.set_shader_far`` for one material. Enables portable fog and linear depth without literals when paired with a documented ``tt_FragDepth`` mapping. | Shipped |
| tt_LineCoord       | float | [0..1] along line segments             | Parametric coordinate from the line start toward the end for pixels produced by line rasterization; ``0.0`` for non-line primitives and when not supplied. Compiler seeds ``0.0``; optional ``ShaderPy.line_coord_f32_reg`` matches compilation (same pattern as ``tt_FragDepth``). Hosts may pass an explicit value through ``DrawingBufferPy.set_depth_content(..., line_coord=...)``. | Shipped |
| tt_PointCoord      | vec2  | [0..1] typical                         | Coordinates within a rasterized point sprite. Mirrors ``gl_PointCoord``. Compiler seeds ``(0, 0)``; optional ``ShaderPy.point_coord_v2_reg`` matches compilation. Non-point raster paths leave ``(0, 0)`` unless the host sets ``DrawingBufferPy.set_depth_content(..., point_coord=...)``. Point rasterization sets ``(0.5, 0.5)`` for the single-cell path. | Shipped |

### Texture sampling (`tt_texture`, `tt_texel`)

GLSL selects a bound sampler and passes normalized **fragment coordinates** into **`texture`**:

```glsl
vec4 texture(sampler2D sampler, vec2 P);
```

TTSL names kernel operations with the **`tt_`** prefix (same convention as `tt_FragCoord`, `tt_TexCoord0`). There are no separate sampler objects on the surface—you pick a **texture slot** with an integer index, in the same spirit as binding `sampler2D` units on the host. TTSL does not expose **`textureLod`** / explicit mip selection; sampling uses the engine’s single resolved image for that slot.

**Tests** follows the same rule as built-ins: **yes** if pytest under `tests/` exercises the TTSL call or opcode path.

| TTSL (specified) | OpenGL / GLSL analogue | Result | Tests |
|------------------|------------------------|--------|-------|
| `tt_texture(texture_index: int, coord: vec2) -> vec4` | `texture(sampler2D, vec2 P)` | Filtered RGBA sample at **normalized** `coord` (typically \([0,1]^2\); behavior outside the volume is engine-defined: clamp, repeat, or border). | yes |
| `tt_texel(texture_index: int, col: int, row: int) -> vec4` | `texelFetch(sampler2D, ivec2 P, 0)` | One texel at an exact column and row, without filtering. | yes |

**Semantics**

- **`texture_index`**: unsigned logical slot into the engine texture store (the same indexing family used when materials reference `albedo_texture_idx` / texture ids on the host). Out-of-range indices yield an engine-defined color (often opaque black).
- **Combining with varyings**: Using `tt_texture(albedo_ix, tt_TexCoord0)` is the direct analogue of sampling in a fragment shader with an interpolated `in vec2 texcoord` and a bound `sampler2D`.
- **Channels**: Return type is **`vec4`** with RGBA in **linear** float components.

**Reading one texel (`tt_texel`)**

`tt_texel` takes texel positions, so the shader does not need the size of the texture:

```python
here: vec4 = tt_texel(u_map, col, row)
right: vec4 = tt_texel(u_map, col + 1, row)
glyph: int = int(tt_texel(u_text, col, row).w * 255.0 + 0.5)
```

- Row 0 is the first row of the pixels given to `add_texture`, or the first line given to `add_text_texture`. Column 0 is the first pixel of a row.
- `col` and `row` are ints. A float also works: its fraction is dropped, toward zero.
- Outside the texture, the position wraps on an axis that repeats (`repeat_width`, `repeat_height`) and stops at the edge on the others. Negative positions are allowed. `add_texture` repeats by default, `add_text_texture` does not.
- The filter mode of the texture is ignored. Channels are in 0..1, as with `tt_texture`.
- For an atlas, the position is in the whole image. A noise texture has no texels: it gives opaque black, like an index without a texture.

### Reading the previous frame (`tt_previous*`)

A shader can read the picture of the previous frame. The state then lives in the
renderer: trails, fog of war, cellular automata, with no Python per cell.

| TTSL | Result | Tests |
|------|--------|-------|
| `tt_previousFront(uv: vec2) -> vec4` | Front color of a cell, 0..1 per channel | yes |
| `tt_previousBack(uv: vec2) -> vec4` | Back color of a cell | yes |
| `tt_previousGlyph(uv: vec2) -> int` | Glyph index of a cell | yes |
| `tt_previousFrontAt(cell: vec2) -> vec4` | Same, by column and row | yes |
| `tt_previousBackAt(cell: vec2) -> vec4` | Same, by column and row | yes |
| `tt_previousGlyphAt(cell: vec2) -> int` | Same, by column and row | yes |

- `uv` goes from 0 to 1 over the canvas, with `v = 0` at the **top** row. The cell that contains the point is read, without filtering. The current cell is `vec2((tt_FragCoord.x + 0.5) / tt_Resolution.x, (tt_FragCoord.y + 0.5) / tt_Resolution.y)`.
- `cell` counts like `tt_FragCoord`: `tt_previousFrontAt(tt_FragCoord)` is the current cell, and `vec2(tt_FragCoord.x + 1.0, tt_FragCoord.y)` its right neighbour.
- Outside the canvas, the nearest edge cell is read.
- The previous frame is the whole canvas after all the materials, not only the cells of this shader. Text written after the render (`draw_text` in `post_render_step`) is part of it.
- There is no previous frame on the first frame, on the first frame that draws after such a shader is added, and after a resize. Colors are then `(0, 0, 0, 0)` and the glyph is the space.
- There is nothing to call from Python. The finished frame is set aside by `RustRenderContext.clear_canvas()`, which the widgets call before each render. This happens only when a material reads it; two buffers are swapped, so no cell is copied.

**Precision.** The canvas stores each channel on 8 bits. A returned value `x` is stored
as `floor(x * 256)`, at most 255, and a stored byte `b` is read as `b / 256`. So:

- returning a color that was read keeps it exactly;
- adding `1.0 / 256.0` adds exactly one step, up to 255;
- multiplying by any factor below 1 fades to 0: each frame loses at least one step;
- full white reads as `255 / 256` (about `0.996`), not `1.0`. Test `> 0.99`, not `== 1.0`.

A trail behind a moving dot. The host moves `u_x`:

```python
def trail(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    old: vec4 = tt_previousFrontAt(tt_FragCoord)
    level: float = old.x * 0.9
    if abs(tt_FragCoord.x - u_x) < 0.5:
        level = 1.0
    c: vec4 = vec4(level, level, level, 1.0)
    return (c, c, 1)
```

Conway's Life. A cell is alive when its red channel is 1. Python writes the lines
of the eight neighbours:

```python
NEIGHBOURS = "\n".join(
    f"    n = n + tt_previousFrontAt(vec2(x + {dx:.1f}, y + {dy:.1f})).x"
    for dx in (-1, 0, 1)
    for dy in (-1, 0, 1)
    if (dx, dy) != (0, 0)
)
LIFE = f"""
def life(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    x: float = tt_FragCoord.x
    y: float = tt_FragCoord.y
    n: float = 0.0
{NEIGHBOURS}
    alive: float = 0.0
    if n > 2.5 and n < 3.5:
        alive = 1.0
    if n > 1.5 and n < 2.5:
        alive = tt_previousFrontAt(tt_FragCoord).x
    c: vec4 = vec4(alive, 0.0, 0.0, 1.0)
    return (c, c, 1)
"""
```

To start a pattern, render one frame, then write the living cells with
`rc.drawing_buffer.set_canvas_cell(row, col, (255, 0, 0, 255), (0, 0, 0, 255), 1)`.

### Lighting (`tt_light*`)

Lights live in a host **`LightBuffer`**. Author them in **world space**; the engine
transforms directions (`w=0`) and positions (`w=1`) by `view_matrix_3d` each frame.
Shaders read **view-space** values, matching `tt_Normal` and `tt_ViewPos` (OpenGL
`glLightfv` convention). `tt_lightDirection` points **toward** the light.

On visible faces `tt_Normal` points **away from the camera** (into a closed mesh),
the opposite of the usual GLSL convention. Negate it before any lighting term, or
the unlit side will be the bright one:

```python
n: vec3 = -normalize(tt_Normal)
diffuse: float = max(dot(n, tt_lightDirection(0)), 0.0)
```

The reason is the culling rule, described under *Culling, winding, and normals* in
the [High-Level API](high_level_api.rst).

These are global built-ins, not `globals_dict` uniforms. An empty or unbound buffer
returns zero / type `0` (empty).

| TTSL | Signature | Result | Tests |
|------|-----------|--------|-------|
| `tt_lightCount()` | `() → int` | Dense prefix of occupied slots | yes |
| `tt_lightType(i)` | `(int) → int` | `0` empty, `1` ambient, `2` directional, `3` point | yes |
| `tt_lightColor(i)` | `(int) → vec3` | RGB intensity | yes |
| `tt_lightDirection(i)` | `(int) → vec3` | View-space direction toward the light (unit) | yes |
| `tt_lightPosition(i)` | `(int) → vec3` | View-space position | yes |
| `tt_lightAttenuation(i)` | `(int) → vec3` | `(constant, linear, quadratic)` | yes |

Spot lights, shadows, and engine-side Phong are out of scope; implement extra
terms in TTSL if needed.

## Syntax and functions

[What you can write in TTSL](ttsl_authoring.md) lists the statements, operators
and functions that work today, with replacements for the missing ones. When a
shader does not compile, see the [error guide](ttsl_errors.md). Functions that
are not available yet are on the [roadmap](ttsl_roadmap.md).

ABI: Opcode Reference
---------------------

The compiler-explorer dump uses a fixed set of typed opcodes (ISA reference, not an execute format).
The full list of opcodes with their numeric values, types, and input signatures
is maintained in the [Opcode Reference](opcode_reference.md).

This reference is auto-generated from the opcode definitions in
`python/tt3de/ttsl/ttisa/low_level_def.py` by running `bash scripts/gen_opcodes.sh`
(or `powershell -ExecutionPolicy Bypass -File scripts/gen_opcodes.ps1` on Windows).

Low-Level Runtime/Material Bridge
---------------------------------

This section documents how compiled TTSL output is consumed by the Rust renderer.

### Shader return contract

Compiled shaders (Cranelift) return **three values**:

- `front: vec4`
- `back: vec4`
- `glyph: i32`

`ShaderPy` compiles that IR with Cranelift; during material apply the native
function writes the three values into the cell.

In practice today, most demos pass `ssa_json` and `register_seed` into
`ShaderPy` and let `apply_material` drive the cell.

### How rendering applies materials

Material application happens after rasterization:

1. raster stage writes per-pixel `PixInfo` (`uv`, `uv_1`, normal, `material_id`, etc.)
2. draw stage resolves each pixel layer and calls `apply_material(...)`
3. material writes `CanvasCell` output (`front_color`, `back_color`, `glyph`)

The final terminal cell is produced by material logic. In particular, when the
material mode is `Shader`, the material compiles the post-SSA TTSL IR with
Cranelift and runs that native function during material application so shader
output directly drives final cell channels (`front_color`, `back_color`,
`glyph`).

### Transparency in TTSL shaders

Shader materials write ``(front, back, glyph)`` per cell. On the **opaque**
pass those values replace the destination. On the **transparent** pass they
are blended with the opaque canvas (front *and* back halves), so keyed texels
must return **alpha 0** rather than painting the sheet's key color.

Put sprite quads on the transparent pass (``node.transparent = True``) and
use ``ShaderPy(..., blend_mode="alpha_blend", glyph_policy="replace_from_shader")``.
``RasterFont`` does this for glyph materials.

Alpha 0 shows the opaque canvas, but the quad still takes the cell: another
transparent shape behind it is hidden, as each pass keeps one surface per cell.
With ``ShaderPy(..., cutout=True)`` a cell where the shader returns alpha 0 for
**both** halves is dropped by the rasterizer, and what is behind shows there.
The shader then runs twice on the cells it draws: once for this test and once
for the picture. See *A sprite on one quad* in [High Level API](high_level_api.rst)
and *Cutout materials* in [Low Level API](low_level_api.rst).

#### 1) Single raster path (one UV, no double raster)

Use one sampled texel and apply one alpha test. If transparent, return zero
alpha on both halves.

```python
def sprite_single(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    sampled: vec4 = tt_texture(u_TextureIndex, tt_TexCoord0)
    if sampled.w < 0.5:
        return (vec4(0.0, 0.0, 0.0, 0.0), vec4(0.0, 0.0, 0.0, 0.0), 0)
    rgb: vec4 = vec4(sampled.x, sampled.y, sampled.z, 1.0)
    return (rgb, rgb, 0)
```

This is the safest default for normal sprite quads where one sample drives both
foreground/background halves of the terminal cell.

#### 2) Double raster path (two UVs, like the bouncing clock demo)

When top and bottom halves come from different UV interpolations (`tt_TexCoord0`
and `tt_TexCoord1`), mask each half independently. Do not only test the combined
condition, or key-color fringes can appear at transparent boundaries.

```python
def clock_tex(tt_TexCoord0: vec2, tt_TexCoord1: vec2) -> tuple[vec4, vec4, int]:
    sampled_top: vec4 = tt_texture(u_TextureIndex, tt_TexCoord0)
    sampled_bottom: vec4 = tt_texture(u_TextureIndex, tt_TexCoord1)
    if sampled_top.w < 0.5:
        top_rgb: vec4 = vec4(0.0, 0.0, 0.0, 0.0)
    else:
        top_rgb: vec4 = vec4(sampled_top.x, sampled_top.y, sampled_top.z, 1.0)
    if sampled_bottom.w < 0.5:
        bottom_rgb: vec4 = vec4(0.0, 0.0, 0.0, 0.0)
    else:
        bottom_rgb: vec4 = vec4(sampled_bottom.x, sampled_bottom.y, sampled_bottom.z, 1.0)
    return (top_rgb, bottom_rgb, 0)
```

This is the recommended pattern whenever your material uses two raster samples
per terminal cell. Upload chroma-keyed glyph tiles with ``filter_mode="nearest"``
so bilinear filtering does not mix the key color into opaque texels.

### TTSL Python compiler surface syntax

The TTSL compiler requires the shader to ``return`` a 3-tuple ``(front, back, glyph)``
with types ``(vec4, vec4, int)``, matching ``OP_RET`` above. Annotate as
``tuple[vec4, vec4, int]`` (or ``typing.Tuple[...]``). See the [TTSL Compiler](ttsl_compiler.md) example.
