---
hide-toc: true
---

Tiny Tiny Shader Language (TTSL)
=================================

Built-in variables
------------------

**Implicit inputs (per cell)** — `tt_FragCoord`, `tt_FragPos`, `tt_Normal`, `tt_ViewPos`, `tt_TexCoord0`, `tt_TexCoord1`, `tt_FrontFacing`, `tt_FragDepth`, `tt_LineCoord`, `tt_PointCoord`, `tt_PrimitiveID` are built into the compiler and filled by the material bridge each shaded cell; they are **not** `globals_dict` keys.

**Engine uniforms** — `tt_Time`, `tt_DeltaTime`, `tt_Frame`, `tt_Resolution`, `tt_Near`, and `tt_Far` are **host uniforms**: for each name the shader references, pass that key in `globals_dict` with the type shown below so compilation allocates the matching register and `ShaderPy` / `MaterialBufferPy` setters stay aligned.

**User-defined uniforms** — Any other global you read in TTSL (for example ``u_color`` as ``glm.vec3``, ``u_uv_bias`` as ``glm.vec2``) must also appear in ``globals_dict`` with the correct **type object**. After ``all_passes_compilation``, call ``RegisterSettings.set_variable(name, value)`` and pass ``register_seed=reg_settings.get_register_list()`` plus ``ssa_json=reg_settings.ssa_json()`` into ``ShaderPy`` so the material snapshot and Cranelift use the same register indices. See [TTSL Compiler](ttsl_compiler.md) for a full example and for how this differs from per-frame engine uniform setters.

**Availability** for built-ins is **Shipped** (compiler + material bridge), **Planned** (roadmap intent), or **Missing** (specified below for depth workflows but **not** implemented in the compiler or Rust renderer yet—no registers or setters today).

| Name               | Type  | Range / Units                          | Description | Availability |
|--------------------|-------|----------------------------------------|-------------|--------------|
| tt_FragCoord       | vec2  | x:[0..res.x-1], y:[0..res.y-1]         | Window-space cell coordinate of the current shaded cell. Equivalent to gl_FragCoord.xy (cell-level, integer-like). | Shipped |
| tt_FragPos         | vec2  | [-1..1]                                | Normalized device-space position of the cell center. Equivalent to gl_Position → NDC mapping for fragments. Distinct from ``tt_ViewPos`` (view-space ``vec3`` surface point). | Shipped |
| tt_Normal          | vec3  | view space (engine-defined length)     | Interpolated geometric normal after the normal matrix / vertex stage. For typical ``TriangleBuffer`` 3D submission each corner carries the same triangle normal, so interpolation matches **flat** shading until per-vertex normals vary in mesh data. **Points away from the camera on visible faces**, so lighting needs ``n: vec3 = -normalize(tt_Normal)``; see *Lighting* below. Shaders should call ``normalize(tt_Normal)`` when a unit vector is required. Filled from ``PixInfo::normal`` / ``set_depth_content``; compiler seeds ``(0, 0, 1)`` like ``PixInfo`` default. Register: ``v3[2]`` (``v3[0..1]`` UV bridge, ``tt_ViewPos`` at ``v3[3]``). | Shipped |
| tt_ViewPos         | vec3  | view space (eye at origin)             | Interpolated fragment position after the model-view transform, perspective-correct like texture coordinates. Filled from raster for 3D triangles; ``(0, 0, 0)`` when the engine does not supply view-space varyings (2D / rect / line paths). Use with ``tt_FragDepth`` / clip uniforms for fog; depth remains authoritative for the depth test. Optional host override: ``DrawingBufferPy.set_depth_content(..., view_pos=...)``. Register bank: ``v3[3]`` (``v3[0..1]`` UV bridge, ``tt_Normal`` at ``v3[2]``). | Shipped |
| tt_Resolution      | vec2  | (width_cells, height_cells)            | Size of the render target in cells. Pass ``'tt_Resolution': glm.vec2`` in ``globals_dict`` when referenced. Compiler seeds ``(1, 1)`` until the host writes via ``register_seed`` / ``ShaderPy.resolution_v2_reg`` or ``MaterialBufferPy.set_shader_resolution``. Non-positive dimensions are clamped to 1 in the Rust setter. On resize, ``tt_FragCoord`` and ``tt_Resolution`` may briefly disagree unless the host refreshes both together. | Shipped |
| tt_PrimitiveID     | int   | [0..N-1]                               | Index of the primitive that generated this cell (depth winner). Mirrors gl_PrimitiveID. | Shipped |
| tt_FrontFacing     | bool  | true / false                           | Front-facing under current winding rules. Mirrors gl_FrontFacing; optional ``ShaderPy.front_facing_bool_reg`` binds the bool register the runtime fills each pixel. | Shipped |
| tt_TexCoord0       | vec2  | typically [0..1] (convention-defined)  | First interpolated texture coordinate set. Equivalent to a user-defined in vec2 or legacy gl_TexCoord[0]. | Shipped |
| tt_TexCoord1       | vec2  | typically [0..1] (convention-defined)  | Second interpolated texture coordinate set. Equivalent to gl_TexCoord[1] / multi-UV workflows. | Shipped |
| tt_Time            | float | seconds (>= 0)                         | Elapsed engine time. Pass ``'tt_Time': float`` in ``globals_dict`` when referenced; host updates via ``MaterialBufferPy.set_shader_time`` (and ``ShaderPy.time_f32_reg`` from compilation). | Shipped |
| tt_DeltaTime       | float | seconds (>= 0)                         | Frame delta seconds. Pass ``'tt_DeltaTime': float`` when referenced; ``MaterialBufferPy.set_shader_delta_time``. | Shipped |
| tt_Frame           | int   | [0..]                                  | Frame counter. Pass ``'tt_Frame': int`` when referenced. Compiler seeds ``0``; host uses ``MaterialBufferPy.set_shader_frame``; values saturate at ``i32::MAX`` (no wrap). | Shipped |
| tt_FragDepth       | float | engine-defined (depth buffer units)    | Depth value for the shaded depth layer at this cell. Compiler seeds ``0.0``; ``ShaderMaterial`` writes ``ShaderPy.frag_depth_f32_reg`` from that layer each pixel when set (same pattern as ``tt_FrontFacing``). | Shipped |
| tt_Near            | float | (> 0), engine clip distance            | **Near clip distance** for the active projection (same units as depth buffering). Pass ``'tt_Near': float`` in ``globals_dict`` when referenced; compiler seeds ``0.1`` until the host writes via ``register_seed`` / ``ShaderPy.near_f32_reg`` or ``MaterialBufferPy.set_shader_near``. Use values consistent with the projection that produces ``tt_FragDepth``. | Shipped |
| tt_Far             | float | (> ``tt_Near``), engine clip distance    | **Far clip distance** for the active projection. Pass ``'tt_Far': float`` when referenced; compiler seeds ``100.0``; ``MaterialBufferPy.set_shader_far`` and ``ShaderPy.far_f32_reg`` mirror ``tt_Near``. Enables portable fog and linear depth without literals when paired with a documented ``tt_FragDepth`` mapping. | Shipped |
| tt_LineCoord       | float | [0..1] along line segments             | Parametric coordinate from the line start toward the end for pixels produced by line rasterization; ``0.0`` for non-line primitives and when not supplied. Compiler seeds ``0.0``; optional ``ShaderPy.line_coord_f32_reg`` matches compilation (same pattern as ``tt_FragDepth``). Hosts may pass an explicit value through ``DrawingBufferPy.set_depth_content(..., line_coord=...)``. | Shipped |
| tt_PointCoord      | vec2  | [0..1] typical                         | Coordinates within a rasterized point sprite. Mirrors ``gl_PointCoord``. Compiler seeds ``(0, 0)``; optional ``ShaderPy.point_coord_v2_reg`` matches compilation. Non-point raster paths leave ``(0, 0)`` unless the host sets ``DrawingBufferPy.set_depth_content(..., point_coord=...)``. Point rasterization sets ``(0.5, 0.5)`` for the single-cell path. | Shipped |

### Texture sampling (`tt_texture`, `tt_texelFetch`)

GLSL selects a bound sampler and passes normalized **fragment coordinates** into **`texture`**:

```glsl
vec4 texture(sampler2D sampler, vec2 P);
```

TTSL names kernel operations with the **`tt_`** prefix (same convention as `tt_FragCoord`, `tt_TexCoord0`). There are no separate sampler objects on the surface—you pick a **texture slot** with an integer index, in the same spirit as binding `sampler2D` units on the host. TTSL does not expose **`textureLod`** / explicit mip selection; sampling uses the engine’s single resolved image for that slot.

**Tests** follows the same rule as built-ins: **yes** if pytest under `tests/` exercises the TTSL call or opcode path.

| TTSL (specified) | OpenGL / GLSL analogue | Result | Tests |
|------------------|------------------------|--------|-------|
| `tt_texture(texture_index: int, coord: vec2) -> vec4` | `texture(sampler2D, vec2 P)` | Filtered RGBA sample at **normalized** `coord` (typically \([0,1]^2\); behavior outside the volume is engine-defined: clamp, repeat, or border). | yes |
| `tt_texelFetch(texture_index: int, texel: vec2) -> vec4` | `texelFetch(gsampler2D, ivec2 P, int lod)` with **fixed lod** | **Unfiltered** lookup at integer texel coordinates \((x, y)\) passed as `texel` (integral values in a `vec2` carrier), always at the texture’s **base mip** (same idea as GLSL `texelFetch` with `lod == 0`; TTSL has no lod argument). | no |

**Semantics**

- **`texture_index`**: unsigned logical slot into the engine texture store (the same indexing family used when materials reference `albedo_texture_idx` / texture ids on the host). Out-of-range indices yield an engine-defined color (often opaque black).
- **Combining with varyings**: Using `tt_texture(albedo_ix, tt_TexCoord0)` is the direct analogue of sampling in a fragment shader with an interpolated `in vec2 texcoord` and a bound `sampler2D`.
- **Channels**: Return type is **`vec4`** with RGBA in **linear** float components.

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

## Primitives

The table below is the intended GLSL-style surface for math and utilities. **Texture lookups use TTSL-prefixed names** (`tt_texture`, `tt_texelFetch`) even though most scalar/vector helpers mirror bare GLSL (`mix`, `clamp`, …). See [TTSL Compiler](ttsl_compiler.md) for what actually compiles and [Opcode Reference](opcode_reference.md) for the ISA dump.

**Availability** is **Shipped**, **Planned**, or **Missing** on the TTSL compiler surface. **Shipped** means at least one spelling in the row is accepted by `all_passes_compilation` today (see **Notes / ranges** for the subset). **Planned** names may still have dump opcodes reserved—check the opcode reference—but they are not wired through this language surface yet. **Missing** rows describe intended builtins that are **not** parsed, lowered, or opcode-backed yet (often paired with engine work in Rust).

| Availability | Function (GLSL-style) | Typical signatures (examples) | What it’s for | Notes / ranges |
|---|---|---|---|---|
| Shipped | tt_texture | `tt_texture(tex_index: int, coord: vec2) -> vec4` | 2D texture sample (filtered) | OpenGL **`texture(sampler2D, vec2)`**; pair `coord` with **`tt_TexCoord0`** / **`tt_TexCoord1`** like a varying |
| Shipped | tt_lightCount / tt_lightType / tt_lightColor / tt_lightDirection / tt_lightPosition / tt_lightAttenuation | see **Lighting** above | Scene lights from `LightBuffer` | View-space after host `update_view_space`; not `globals_dict` keys |
| Planned | tt_texelFetch | `tt_texelFetch(tex_index: int, texel: vec2) -> vec4` | Integer texel read (base mip) | Same role as **`texelFetch(..., ivec2 P, 0)`**; no lod parameter in TTSL; not implemented end-to-end in the compiler yet |
| Planned | mix | mix(a, b, t) -> T | Linear interpolation (lerp) | Neither **`mix`** nor **`glm.mix`** compiles yet (`Cannot determine type of node`). Write **`a + (b - a) * t`** instead; it works on float/vec2/vec3/vec4 with a float `t`. |
| Shipped | clamp | clamp(x, lo, hi) -> T | Clamp into a range | Bare **`clamp`** and **`glm.clamp`**; works on float/vec2/vec3/vec4 |
| Shipped | min / max | min(a,b)->T, max(a,b)->T | Bounds / compare | **`max`** shipped (bare and **`glm.max`**); works on float/vec2/vec3/vec4. `min` deferred (not needed for lighting) |
| Planned | smoothstep | smoothstep(e0, e1, x) -> T | Smooth threshold | Hermite curve; output in [0..1] when e0<e1 |
| Planned | step | step(edge, x) -> T | Hard threshold | Returns 0 or 1 (component-wise) |
| Shipped | abs / sign | abs(x)->T, sign(x)->T | Magnitude / sign | TTSL: **`abs`** only (unary opcode lowering). **`sign`** not implemented; GLSL defines `sign(0)=0` |
| Shipped | floor / ceil / fract | floor(x)->T, ceil(x)->T, fract(x)->T | Tiling, patterns, quantization | Bare **`floor`** / **`ceil`** / **`fract`** and **`glm.floor`** / **`glm.ceil`** / **`glm.fract`**; works on float/vec2/vec3/vec4. `fract(x)=x-floor(x)` in [0..1) |
| Shipped | mod | mod(x, y) -> T | Periodic wrap | Bare **`mod`** and **`glm.mod`**; GLSL-style `x - y * floor(x/y)` for float/vec2/vec3/vec4 (component-wise on vectors) |
| Planned | pow | pow(x, y) -> T | Curves / gamma-like shaping | Be careful with negative bases |
| Planned | sqrt / inversesqrt | sqrt(x)->T, inversesqrt(x)->T | Lengths, normalization helpers | `x` should be >= 0 for real sqrt |
| Planned | exp / log | exp(x)->T, log(x)->T | Exponential / logarithmic shaping | Useful for tone mapping-ish curves |
| Shipped | sin | sin(x)->T | Oscillation / waves | Bare **`sin`** and **`glm.sin`**; works on float/vec2/vec3/vec4; input in radians |
| Planned | cos | cos(x)->T | Oscillation / waves | Fails to compile (`Unsupported unary operation: cos`). Use **`sin(x + 1.570796)`** on a float |
| Planned | tan | tan(x)->T | Slopes / projections | Not recognized by the compiler |
| Planned | asin / acos / atan | asin(x)->T, acos(x)->T, atan(y,x)->T | Angles from values | `asin/acos` domain [-1..1] |
| Planned | radians / degrees | radians(deg)->T, degrees(rad)->T | Unit conversion | Convenience |
| Shipped | dot | dot(a,b)->float | Lighting, projections | Bare **`dot`** and **`glm.dot`**; works on vec2/vec3/vec4 |
| Planned | cross | cross(a,b)->vec3 | Perpendicular vector | Only vec3 |
| Shipped | length | length(v)->float | Vector magnitude | Bare **`length`** and **`glm.length`**; works on vec2/vec3/vec4 |
| Shipped | normalize | normalize(v)->T | Unit-length vector | Bare **`normalize`** and **`glm.normalize`**; works on vec2/vec3/vec4. Zero-length input returns zero vector (guarded in the Cranelift lowerer) |
| Planned | distance | distance(a,b)->float | Metric distance | |
| Missing | tt_linear_depth | ``tt_linear_depth(z: float) -> float`` | Linear eye-space / clip-distance factor for fog and depth grading | Intended to convert a **stored depth** (e.g. ``tt_FragDepth`` or a reconstructed linear depth in engine units) into a stable **[0..1]** scalar using the active **``tt_Near``** / **``tt_Far``** uniforms supplied by Rust—so shaders avoid ad‑hoc formulas that duplicate projection constants. Exact mapping (hyperbolic vs linear clip space) will match whatever the renderer documents for ``tt_FragDepth`` once ``tt_Near`` / ``tt_Far`` ship; until then demos keep manual math. Not in the compiler or runtime. |
| Planned | reflect | reflect(I, N)->T | Reflection vector | `N` should be normalized |
| Planned | refract | refract(I, N, eta)->T | Refraction vector | `eta` is n1/n2; returns 0-vector on total internal reflection (GLSL behavior) |
| Planned | faceforward | faceforward(N, I, Nref)->T | Choose normal orientation | Helps ensure N faces viewer/light |
| Planned | any / all | any(bvec)->bool, all(bvec)->bool | Boolean reductions | For vector bools if you have them (or emulate) |
| Planned | lessThan / greaterThan / equal / notEqual | lessThan(a,b)->bvec, equal(a,b)->bvec | Vector comparisons | If you don’t have bvec types, you can omit or return bool via `all()` patterns |
| Planned | isnan / isinf | isnan(x)->bvec/bool, isinf(x)->bvec/bool | Robustness / debugging | Optional but handy in shader languages |
| Planned | fma | fma(a,b,c)->T | Fused multiply-add | If available, improves precision/perf |
| Planned | dFdx / dFdy | dFdx(x)->T, dFdy(x)->T | Screen-space derivatives | Niche but powerful; needs neighbor access (per 2x2 quad concept) |
| Planned | fwidth | fwidth(x)->T | `abs(dFdx)+abs(dFdy)` | Great for anti-aliased lines/signed-distance fields (SDF) style edges |
| Planned | round / trunc | round(x)->T, trunc(x)->T | Quantization | Optional; useful for glyph selection / palette quantization |
| Planned | frexp / ldexp | frexp(x, out exp)->T, ldexp(x, exp)->T | Mantissa/exponent ops | Very niche; can skip unless you want full GLSL parity |
| Planned | bitwise (int) | & \| ^ ~ << >> | Masks, packing, hashing | If your “int” is real int, these are very useful for RNG/patterns |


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
