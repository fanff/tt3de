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

Local variables can be `float`, `int`, `vec2`, `vec3` or `vec4`. Write float literals
with a dot: `1.0`, not `1`.

| Works | Notes |
|---|---|
| `float + - * / float` | |
| `vec + vec`, `vec - vec` | Same size on both sides |
| `vec * float`, `float * vec`, `vec / float` | |
| `-x`, `-v` | |
| `>` `>=` `<` `<=` | On two `float` or two `int` |
| `==` `!=` | On two `int` only |
| `and` | Between comparisons |
| `v.x` `v.y` `v.z` `v.w` | Reading only |
| `vec3(x, y, z)`, `glm.vec3(x, y, z)` | One `float` per component; same for `vec2`, `vec4` |

| Does not work | Write this instead |
|---|---|
| `a * b` or `a / b` on two vectors | `vec3(a.x * b.x, a.y * b.y, a.z * b.z)` |
| `v + 0.5` | `v + vec3(0.5, 0.5, 0.5)` |
| `vec4(rgb, 1.0)`, `vec3(0.5)` | `vec4(rgb.x, rgb.y, rgb.z, 1.0)` |
| `v.xy`, `v.r` | `vec2(v.x, v.y)`, `v.x` |
| `==`, `!=` on `float` | A range: `if x > 2.5 and x < 3.5:` |
| `not (x > 1.0)` | `if x <= 1.0:` |
| `if a > 0.5 or b > 0.5:` | Two `if` blocks, one per test. `or` compiles but gives a wrong result: see [Known issues](#known-issues) |
| `0.0 < x < 1.0` | `x > 0.0 and x < 1.0` |
| `x % y`, `x ** 2.0` | `mod(x, y)`, `x * x` |

### `int` values

An `int` can be a local variable, a uniform, a built-in, a texture or light
index, or the returned glyph. Write int literals without a dot: `1`, not `1.0`.

| Works | Example |
|---|---|
| Local variable | `g: int = int(u)` |
| `+` `-` `*`, and `-g` | `g * 2 + u_base` |
| `<` `<=` `>` `>=` `==` `!=` | `if g == 3:` |
| `int(x)`: float to int | `int(41.99)` is `41`; write `int(x + 0.5)` to round a positive value |
| `float(i)`: int to float | `float(i) / 10.0` |

| Does not work | Write this instead |
|---|---|
| `x + i`, `x * 2`, `v * 2` (int with a float or a vector) | `x + float(i)`, `x * 2.0`, `v * 2.0` |
| `i / 2` | `int(float(i) / 2.0)` |
| `i % 2` | `int(mod(float(i), 2.0))` |
| `min`, `max`, `clamp`, `abs` on `int` | An `if` block, or convert with `float(i)` |

Two ways to choose a glyph:

- Compute it: `return (front, back, u_first + int(level * 9.0))`.
- Read it from a texture: store the glyph index in the alpha channel and return
  `int(s.w * 255.0 + 0.5)`. `glyph_indices("text")` gives the indices of a whole
  string on the Python side.

### `bool` is very limited

A `bool` uniform or built-in can be used directly (`if tt_FrontFacing:`), but a
`bool` cannot be stored in a local variable.

## Functions

All arguments of `min`, `max`, `mod` and `clamp` must have the same type:
`max(v, 0.0)` fails on a vector, `max(v, vec3(0.0, 0.0, 0.0))` works.

| Function | Arguments | Notes |
|---|---|---|
| `sin(x)`, `cos(x)` | float, vec2, vec3, vec4 | Radians |
| `abs(x)` | float, vec2, vec3, vec4 | No `glm.abs` |
| `floor(x)`, `ceil(x)`, `fract(x)` | float, vec2, vec3, vec4 | `fract(-0.25)` is `0.75` |
| `min(a, b)`, `max(a, b)` | float, vec2, vec3, vec4 | |
| `mix(a, b, t)` | `a`, `b`: float, vec2, vec3, vec4; `t`: float | `a + (b - a) * t`; `t` is not clamped |
| `mod(x, y)` | float, vec2, vec3, vec4 | `mod(-0.3, 1.0)` is `0.7` |
| `clamp(x, low, high)` | float, vec2, vec3, vec4 | |
| `int(x)` | float, int | Returns an int; drops the fraction, toward zero. No `glm.` prefix |
| `float(i)` | int, float | Returns a float. No `glm.` prefix |
| `dot(a, b)` | vec2, vec3, vec4 | Returns a float |
| `length(v)` | vec2, vec3, vec4 | Returns a float |
| `normalize(v)` | vec2, vec3, vec4 | |
| `tt_texture(index, uv)` | int, vec2 | [Texture sampling](ttsl.md) |
| `tt_lightColor(i)` and other `tt_light*` | int | [Lighting](ttsl.md) |

Except for `abs`, `int`, `float` and the `tt_*` functions, each one also accepts the `glm.`
prefix: `glm.sin(x)`.

### Replacements for missing functions

| You want | Write |
|---|---|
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
