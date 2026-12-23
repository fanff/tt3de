# TTSL roadmap

**Nothing on this page works yet.** It lists the features planned for TTSL, using
GLSL as the reference. For what works today, and for replacements, see
[What you can write in TTSL](ttsl_authoring.md).

## Language

| Feature | Current state |
|---|---|
| `while` loops | Parsed, but the compiler crashes |
| `for` loops | Not supported |
| Local `int` and `bool` variables, `int` arithmetic and comparisons | Not supported |
| `==`, `!=`, `not` | Not supported |
| Component-wise `vec * vec` and `vec / vec` | Not supported |
| Writing to a component (`v.x = 1.0`) | Accepted, but has no effect |
| Swizzles (`v.xy`), `vec4(rgb, 1.0)` | Not supported |

## Functions

| Function | Signature | Purpose | Notes |
|---|---|---|---|
| `mix` | mix(a, b, t) -> T | Linear interpolation (lerp) | `t` usually [0..1]. `glm.mix` can be lowered but does not type-check yet |
| `min` | min(a, b) -> T | Bounds / compare | |
| `cos` / `tan` | cos(x) -> T, tan(x) -> T | Oscillation / waves | |
| `sign` | sign(x) -> T | Sign | GLSL defines `sign(0)=0` |
| tt_texelFetch | `tt_texelFetch(tex_index: int, texel: vec2) -> vec4` | Integer texel read (base mip) | Same role as **`texelFetch(..., ivec2 P, 0)`**; no lod parameter in TTSL; not implemented end-to-end in the compiler yet |
| smoothstep | smoothstep(e0, e1, x) -> T | Smooth threshold | Hermite curve; output in [0..1] when e0<e1 |
| step | step(edge, x) -> T | Hard threshold | Returns 0 or 1 (component-wise) |
| pow | pow(x, y) -> T | Curves / gamma-like shaping | Be careful with negative bases |
| sqrt / inversesqrt | sqrt(x)->T, inversesqrt(x)->T | Lengths, normalization helpers | `x` should be >= 0 for real sqrt |
| exp / log | exp(x)->T, log(x)->T | Exponential / logarithmic shaping | Useful for tone mapping-ish curves |
| asin / acos / atan | asin(x)->T, acos(x)->T, atan(y,x)->T | Angles from values | `asin/acos` domain [-1..1] |
| radians / degrees | radians(deg)->T, degrees(rad)->T | Unit conversion | Convenience |
| cross | cross(a,b)->vec3 | Perpendicular vector | Only vec3 |
| distance | distance(a,b)->float | Metric distance | |
| tt_linear_depth | ``tt_linear_depth(z: float) -> float`` | Linear eye-space / clip-distance factor for fog and depth grading | Intended to convert a **stored depth** (e.g. ``tt_FragDepth`` or a reconstructed linear depth in engine units) into a stable **[0..1]** scalar using the active **``tt_Near``** / **``tt_Far``** uniforms supplied by Rust—so shaders avoid ad‑hoc formulas that duplicate projection constants. Exact mapping (hyperbolic vs linear clip space) will match whatever the renderer documents for ``tt_FragDepth`` once ``tt_Near`` / ``tt_Far`` ship; until then demos keep manual math. Not in the compiler or runtime. |
| reflect | reflect(I, N)->T | Reflection vector | `N` should be normalized |
| refract | refract(I, N, eta)->T | Refraction vector | `eta` is n1/n2; returns 0-vector on total internal reflection (GLSL behavior) |
| faceforward | faceforward(N, I, Nref)->T | Choose normal orientation | Helps ensure N faces viewer/light |
| any / all | any(bvec)->bool, all(bvec)->bool | Boolean reductions | For vector bools if you have them (or emulate) |
| lessThan / greaterThan / equal / notEqual | lessThan(a,b)->bvec, equal(a,b)->bvec | Vector comparisons | If you don’t have bvec types, you can omit or return bool via `all()` patterns |
| isnan / isinf | isnan(x)->bvec/bool, isinf(x)->bvec/bool | Robustness / debugging | Optional but handy in shader languages |
| fma | fma(a,b,c)->T | Fused multiply-add | If available, improves precision/perf |
| dFdx / dFdy | dFdx(x)->T, dFdy(x)->T | Screen-space derivatives | Niche but powerful; needs neighbor access (per 2x2 quad concept) |
| fwidth | fwidth(x)->T | `abs(dFdx)+abs(dFdy)` | Great for anti-aliased lines/signed-distance fields (SDF) style edges |
| round / trunc | round(x)->T, trunc(x)->T | Quantization | Optional; useful for glyph selection / palette quantization |
| frexp / ldexp | frexp(x, out exp)->T, ldexp(x, exp)->T | Mantissa/exponent ops | Very niche; can skip unless you want full GLSL parity |
| bitwise (int) | & \| ^ ~ << >> | Masks, packing, hashing | If your “int” is real int, these are very useful for RNG/patterns |
