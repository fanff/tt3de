# What you can write in TTSL

TTSL looks like Python, but only a small subset compiles. This page lists what
works today, and how to work around what does not. Everything listed as working
was compiled **and executed**.

See also: [built-in variables, textures and lights](ttsl.md),
[error guide](ttsl_errors.md), [roadmap](ttsl_roadmap.md).

## A complete shader

```python
def shade(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    # Local variables are typed on first use.
    d: float = length(tt_TexCoord0 - vec2(0.5, 0.5))
    rgb: vec3 = vec3(0.1, 0.2, 0.4)
    if d < 0.3:
        rgb = vec3(1.0, 0.8, 0.3) * (1.0 - d)
    color: vec4 = vec4(rgb.x, rgb.y, rgb.z, 1.0)
    return (color, color, 0)
```

A shader is **one function** that returns `(front, back, glyph)`, typed
`(vec4, vec4, int)`. It is passed to `all_passes_compilation` as a string, with
no indentation before `def` (use `textwrap.dedent` if needed).

## Statements

| Works | Example |
|---|---|
| Typed assignment | `x: float = 1.0` |
| Assignment | `x = x * 2.0` |
| `if` / `elif` / `else`, nested | `if x > 0.5:` |
| `return`, including early returns | `return (c, c, 0)` |
| Comments | `# like this` |

| Does not work | Write this instead |
|---|---|
| `for`, `while` | Repeat the lines: see [Loops](#loops) |
| `x += 1.0` | `x = x + 1.0` |
| `a, b = x, y` | Two assignments |
| `y = a if test else b` | An `if` / `else` block |
| `v.x = 1.0` | `v = vec3(1.0, v.y, v.z)` |
| Helper functions, `lambda`, lists, `pass`, docstrings | Inline the code; use `#` comments |

```{warning}
`v.x = 1.0` compiles without any error but **does nothing**. Always rebuild the
whole vector.
```

## Types and operators

Local variables can be `float`, `vec2`, `vec3` or `vec4`. Write float literals
with a dot: `1.0`, not `1`.

| Works | Notes |
|---|---|
| `float + - * / float` | |
| `vec + vec`, `vec - vec` | Same size on both sides |
| `vec * float`, `float * vec`, `vec / float` | |
| `-x`, `-v` | |
| `>` `>=` `<` `<=` | On `float` only |
| `and` | Between comparisons |
| `v.x` `v.y` `v.z` `v.w` | Reading only |
| `vec3(x, y, z)`, `glm.vec3(x, y, z)` | One `float` per component; same for `vec2`, `vec4` |

| Does not work | Write this instead |
|---|---|
| `a * b` or `a / b` on two vectors | `vec3(a.x * b.x, a.y * b.y, a.z * b.z)` |
| `v + 0.5` | `v + vec3(0.5, 0.5, 0.5)` |
| `vec4(rgb, 1.0)`, `vec3(0.5)` | `vec4(rgb.x, rgb.y, rgb.z, 1.0)` |
| `v.xy`, `v.r` | `vec2(v.x, v.y)`, `v.x` |
| `==`, `!=` | A range: `if x > 2.5 and x < 3.5:` |
| `not (x > 1.0)` | `if x <= 1.0:` |
| `if a > 0.5 or b > 0.5:` | Two `if` blocks, one per test. `or` compiles but gives a wrong result: see [Known issues](#known-issues) |
| `0.0 < x < 1.0` | `x > 0.0 and x < 1.0` |
| `x % y`, `x ** 2.0` | `mod(x, y)`, `x * x` |

### `int` and `bool` are very limited

An `int` can be a uniform, a built-in, a texture or light index, or the returned
glyph. You **cannot** store it in a local variable, do arithmetic on it, compare
it, or convert it with `float(...)`. A `bool` uniform or built-in can be used
directly (`if tt_FrontFacing:`) but cannot be stored in a local variable either.

- To compute with a whole number, keep it in a `float` and convert it where the
  `int` is needed: `int(x)` drops the fraction (`int(41.99)` is `41`), so write
  `int(x + 0.5)` to round a positive value.
- A computed glyph is one line: `return (front, back, int(level * 9.0) + ...)`
  does not work (no `int` arithmetic), `return (front, back, int(33.0 + level * 9.0))`
  does.
- A glyph read from a texture: store the glyph index in the alpha channel and
  return `int(s.w * 255.0 + 0.5)`. `glyph_indices("text")` gives the indices of
  a whole string on the Python side.
- A few glyphs only: one `return` per branch also works, as in
  {source}`demos/3d/ttsl_fog_glyph_shadows.py`.

## Functions

All arguments of `max`, `mod` and `clamp` must have the same type:
`max(v, 0.0)` fails on a vector, `max(v, vec3(0.0, 0.0, 0.0))` works.

| Function | Arguments | Notes |
|---|---|---|
| `sin(x)` | float, vec2, vec3, vec4 | Radians |
| `abs(x)` | float, vec2, vec3, vec4 | No `glm.abs` |
| `floor(x)`, `ceil(x)`, `fract(x)` | float, vec2, vec3, vec4 | `fract(-0.25)` is `0.75` |
| `max(a, b)` | float, vec2, vec3, vec4 | |
| `mod(x, y)` | float, vec2, vec3, vec4 | `mod(-0.3, 1.0)` is `0.7` |
| `clamp(x, low, high)` | float, vec2, vec3, vec4 | |
| `int(x)` | float, int | Returns an int; drops the fraction, toward zero. No `glm.` prefix |
| `dot(a, b)` | vec2, vec3, vec4 | Returns a float |
| `length(v)` | vec2, vec3, vec4 | Returns a float |
| `normalize(v)` | vec2, vec3, vec4 | |
| `tt_texture(index, uv)` | int, vec2 | [Texture sampling](ttsl.md) |
| `tt_lightColor(i)` and other `tt_light*` | int | [Lighting](ttsl.md) |

Except for `abs`, `int` and the `tt_*` functions, each one also accepts the `glm.`
prefix: `glm.sin(x)`.

### Replacements for missing functions

| You want | Write |
|---|---|
| `cos(x)` | `sin(x + 1.5707964)` |
| `min(a, b)` | `-max(-a, -b)` |
| `mix(a, b, t)`, `glm.mix(a, b, t)` | `a + (b - a) * t` |
| `smoothstep(e0, e1, x)` | `t: float = clamp((x - e0) / (e1 - e0), 0.0, 1.0)`, then `t * t * (3.0 - 2.0 * t)` |
| `step(edge, x)`, `sign(x)` | An `if` block |
| `round(x)` | `floor(x + 0.5)` |
| `pow(x, 3.0)` | `x * x * x` |
| `distance(a, b)` | `length(b - a)` |
| `sqrt(a * a + b * b)` | `length(vec2(a, b))` |
| `reflect(i, n)` | `i - n * (2.0 * dot(i, n))` |
| `cross(a, b)` | `vec3(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x)` |

There is no general replacement for `sqrt` of a single value. Compare squared
distances when you can.

(loops)=
## Loops

Loops do not compile, but a shader is a string, so Python can repeat the lines
for you. This adds up three lights:

```python
LIGHT = """
    to@: vec3 = tt_lightPosition(@) - tt_ViewPos
    lit = lit + tt_lightColor(@) * (1.0 / (1.0 + dot(to@, to@)))
"""

SHADER_SRC = (
    """
def lights(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    lit: vec3 = vec3(0.0, 0.0, 0.0)
"""
    + "".join(LIGHT.replace("@", str(i)) for i in range(3))
    + """
    c: vec4 = vec4(lit.x, lit.y, lit.z, 1.0)
    return (c, c, 0)
"""
)
```

(shader-size)=
## Shader size limit

Each type has at most 255 registers. Every constant and every intermediate
result takes one, and they are **never reused**, even after a variable is no
longer needed. In practice, about 80 statements like `x = x * 1.5` fill the
`float` registers. Unrolled loops get there quickly.

To make a shader smaller:

- write one longer expression rather than many small assignments;
- put a constant you use often in a variable: each literal `1.5` costs a register;
- compute repeated sub-expressions once;
- compute values that are the same for every pixel in Python, and pass them as
  uniforms.
