# TTSL error guide

Some compiler messages do not point at the real cause. Search this page for the
message you got. [What you can write in TTSL](ttsl_authoring.md) has the full
list of supported syntax.

Errors appear in two places:

1. `all_passes_compilation(...)` reports most of them.
2. `material_buffer.add_shader(...)` compiles to native code and reports the
   rest, as `TTSL JIT: ...`. A `ShaderPy` that was created without error can
   still fail here.

## Misleading messages

| Message | Likely cause | Fix |
|---|---|---|
| `Too many uniforms of type ...` | More than about 250 uniforms of one type; each element of an array counts | Shorten the arrays, or store the data in a texture and read it with `tt_texel` |
| `'Temp' object has no attribute 'index'` | A `while` loop | Use [`for` over a fixed range](#loops) |
| `No matching form found for instruction: ... STORE ... BOOL` | A local `bool` variable | Put the test in the `if`, or use a uniform directly |
| `No matching form found for instruction: ... MUL` / `DIV` ... `V3` | Multiplying or dividing two vectors | Work on each component |
| `No matching form found for instruction: ... ADD ... V3` | Adding a float to a vector | `v + vec3(x, x, x)` |
| `No matching form found for instruction: ... ABS ... I32` (or `SIN`, `FLOOR`, ...) | A math function on an `int` | Convert first: `abs(float(i))` |
| `AssertionError` with no message | A chained comparison, `0.0 < x < 1.0` | `x > 0.0 and x < 1.0` |
| `Block ... has no terminator` | A path that ends without `return` | Finish the function with a `return` |
| `Could not find function node in AST` | The name given to `all_passes_compilation` is not the name of the function | Make them match |
| `IndentationError: unexpected indent` | The source is indented before `def` | `textwrap.dedent(...)` |

## Unsupported syntax

| Message | Cause |
|---|---|
| `A for loop must go over range(...)` | `for x in something:`; only `range` works |
| `The arguments of range must be int literals` | `range(u_count)`; loop over the maximum and test `if i < u_count:` |
| `Loop variable ... is already the name of a variable` | Use another name for the loop variable |
| `Loop variable ... cannot be assigned inside its loop` | `i = ...`, or a nested loop that uses the same name |
| `The loops of this shader make more than 4096 steps` | Fewer steps; nested loops multiply |
| `'break' is not supported` (also `continue`) | Put the rest of the body in an `if` |
| `The index of ... must be known when compiling` | `u_points[k]` with a computed `k`; use a loop variable or a literal |
| `Index ... is out of range for ...` | The array is shorter; an `if i > 0:` around `u_points[i - 1]` is enough |
| `... is a uniform array: read one element` | `u_points` without an index |
| `Uniform array ... must be declared as (type, length)` | `{"u_points": (glm.vec2, 8)}` |
| `<class 'ast.AugAssign'>` | `+=`, `*=`, ... |
| `<class 'ast.FunctionDef'>` | A function inside the shader |
| `<class 'ast.Expr'>` | A docstring; use a `#` comment |
| `<class 'ast.Pass'>` | `pass` |
| `Cannot determine type of node: Attribute(... attr='mix' ...)` | A `glm.` function that is not available, such as `glm.tan`, `glm.sqrt` or `glm.abs` |
| `Cannot determine type of node: Attribute(... attr='xy' ...)` | A swizzle; only `.x` `.y` `.z` `.w` work |
| `Cannot determine type of node: IfExp(...)` | `a if test else b` |
| `Cannot determine type of node: Tuple(...)` | `a, b = x, y` |
| `Unsupported unary operation Not()` | `not`; reverse the comparison |
| `Unsupported comparison operator Eq()` / `NotEq()` | `==` / `!=` on floats; test a range. They work between two `int` |
| `Unsupported binary operation Mod()` / `Pow()` | `%` / `**`; use `mod(x, y)` / `x * x` |
| `Division of two int is not supported` | `i / 2`; write `int(float(i) / 2.0)` |
| `int expects a float or an int, got ...` (also `float`) | `int(v)` on a vector; give one component |

## Names and types

| Message | Cause |
|---|---|
| `Unknown variable 'tt_Time'` (or your own uniform) | Missing from `globals_dict`: pass `{"tt_Time": float}` |
| `Unknown variable 'i'` | A loop variable does not exist after its loop |
| `Unknown variable 'sqrt'` (or `tan`, `pow`, ...) | The function does not exist; see the [replacements](ttsl_authoring.md) |
| `Type mismatch in binary operation: ... F32 vs ... I32` | `x + 1` instead of `x + 1.0`, or a float with an `int` variable: convert with `float(i)` |
| `Type mismatch in comparison: ... I32 vs ... F32` | `i < 0.5`; write `float(i) < 0.5` or `i < 1` |
| `Type mismatch for variable ...` | A variable cannot change type |
| `max arguments must have the same type` (also `min`, `mod`, `clamp`) | Mixed vector and float: `max(v, vec3(0.0, 0.0, 0.0))` |
| `max expects float or vector arguments` (also `min`, `mix`) | Called on `int`; use an `if`, or convert with `float(i)` |
| `mix expects a and b of the same type` | `mix(v, 0.0, t)`; write `mix(v, vec3(0.0, 0.0, 0.0), t)` |
| `mix expects a float as third argument` | `t` is a vector or an `int` |
| `Function 'glm.vec4' expects 4 arguments` | `vec4(rgb, 1.0)`; pass each component |
| `Function 'glm.vec3' expects f32 arguments` | `vec3(1, 0, 0)`; write `vec3(1.0, 0.0, 0.0)` |
| `If condition must be of type BOOL` | `if x:`; write `if x > 0.0:` |
| `TTSL shader must return a 3-tuple` | Return `(front, back, glyph)` |
| `TTSL return element types must be (vec4, vec4, int)` | Often a float glyph: `0.0` instead of `0` |

In these messages, `F32` is `float`, `I32` is `int`, and `V2`, `V3`, `V4` are the
vectors.

## No error, but the result is wrong

| Symptom | Cause |
|---|---|
| `v.x = 1.0` has no effect | Not supported, and not reported. Rebuild the vector |
| The animation is frozen | Pass `time_f32_reg` to `ShaderPy`, and call `material_buffer.set_shader_time(...)` every frame |
| A uniform is always zero | `reg_settings.set_variable(...)` must be called before `get_register_list()` |
| A uniform does not change while the scene runs | `set_variable` only gives the starting value. Call `material_buffer.set_shader_uniform(material_id, name, value)` |
| `KeyError: ... no uniform named ...` | The name is not read by the shader, or is missing from `globals_dict`. `shader_uniforms(material_id)` lists the names |
| The shader also covers the empty background | Material `0` is used for empty cells: add a static material first |
| Part of a surface is black | An `if` test written with `or`: see [Known issues](#known-issues) |

(known-issues)=
## Known issues

These are bugs of the compiler, not rules of the language. They are listed here
so that you do not lose time on them.

### `or` in an `if` test gives black

```python
rgb: vec3 = base
if edge < 0.03 or stripe < 0.1:
    rgb = u_neon
```

When one of the tests is true the result is right. When **both are false**,
every variable assigned inside the `if` reads as zero after it, instead of
keeping its earlier value: here `rgb` is black, not `base`. Adding an `else`
does not help. There is no error message.

Write one `if` per test:

```python
rgb: vec3 = base
if edge < 0.03:
    rgb = u_neon
if stripe < 0.1:
    rgb = u_neon
```

`and` is not affected.

(debugging)=
## Debugging a shader that draws the wrong thing

A shader has no `print`. To see a value, **draw it as a color**.

### Show one value at a time

Replace the end of the shader with a `return` of the value you doubt. Keep the
rest of the code above it: unused lines do no harm.

| To check | Return this color | What you should see |
|---|---|---|
| Texture coordinates | `vec4(tt_TexCoord0.x, tt_TexCoord0.y, 0.0, 1.0)` | Black where UV is `(0, 0)`, red towards U = 1, green towards V = 1 |
| Normals | `n: vec3 = abs(normalize(tt_Normal))`, then `vec4(n.x, n.y, n.z, 1.0)` | One flat color per face; red faces look along X, green along Y, blue along Z (view space) |
| Distance to the camera | `d: float = clamp(length(tt_ViewPos) / 50.0, 0.0, 1.0)`, then `vec4(d, d, d, 1.0)` | Dark near, bright far |
| A light | `c: vec3 = tt_lightColor(0)`, then `vec4(c.x, c.y, c.z, 1.0)` | The color you gave to `set_point` / `set_directional` |
| Any `float` of yours | `vec4(x, x, x, 1.0)`, after bringing it between 0 and 1 | Black for 0, white for 1 |
| A test | `if test:` return red, otherwise return blue | Where the test is true |

Then move down the shader, one value after the other, until a picture is not
what you expect. The mistake is between the last good value and the first bad
one.

If every input looks right and the final color is still wrong, the cause is
often the control flow: check the [known issues](#known-issues) and the table
above.

### Look at the picture without a terminal

Capture the same moment before and after each change, into `artifacts/`:

```bash
uv run python scripts/dev_tt3de_screenshot.py -o artifacts/debug_uv.svg \
    --app demos/3d/neon_drive.py:NeonDriveApp --width 160 --height 48 --time 7
```

[Previewing a demo without a terminal](demo_preview.md) describes the options
and how to get a PNG.

To keep the demo file clean, put the debug variant in a small script in
`artifacts/` that imports the demo, replaces its shader source, and exposes the
same `App` class.

### Run a shader on chosen numbers

For a pure calculation, you do not need a scene. `ShaderPy.run_seeded()` runs
the shader once and returns its three results:

```python
from tt3de.tt3de import materials
from tt3de.ttsl.compiler import all_passes_compilation

SRC = """
def f() -> tuple[vec4, vec4, int]:
    c: vec4 = vec4(0.2, 0.4, 0.6, 1.0)
    if u_a > 0.5 and u_b > 0.5:
        c = vec4(1.0, 1.0, 1.0, 1.0)
    return (c, c, 0)
"""

bytecode, regs = all_passes_compilation(SRC, "f", {"u_a": float, "u_b": float})
regs.set_variable("u_a", 1.0)
regs.set_variable("u_b", 0.0)
shader = materials.ShaderPy(
    bytecode,
    register_seed=regs.get_register_list(),
    ssa_json=regs.ssa_json(),
    default_glyph=None,
)
front, back, glyph = shader.run_seeded()
print(front)  # vec4( 0.2, 0.4, 0.6, 1 ): one test is false, so the first color is kept
```

Give the values to test as uniforms, and call it again with other values. This
is how the `or` issue above was narrowed down to four runs.
