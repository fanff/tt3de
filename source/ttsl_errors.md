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
| `No free registers available for type ...` | The shader is too big | [Make it smaller](#shader-size) |
| `'Temp' object has no attribute 'index'` | A `while` loop | [Repeat the lines from Python](#loops) |
| `No matching form found for instruction: ... STORE ... I32` (or `BOOL`) | A local `int` or `bool` variable | Use a `float`, or a uniform directly |
| `No matching form found for instruction: ... MUL` / `DIV` ... `V3` | Multiplying or dividing two vectors | Work on each component |
| `No matching form found for instruction: ... ADD ... V3` | Adding a float to a vector | `v + vec3(x, x, x)` |
| `No matching form found for instruction: ... ADD ... I32` | Arithmetic on `int` | Use a `float` uniform |
| `TTSL JIT: ... Verifier errors` | Comparing `int` values, for example `tt_PrimitiveID < 5` | Compare floats |
| `AssertionError` with no message | A chained comparison, `0.0 < x < 1.0` | `x > 0.0 and x < 1.0` |
| `Block ... has no terminator` | A path that ends without `return` | Finish the function with a `return` |
| `Could not find function node in AST` | The name given to `all_passes_compilation` is not the name of the function | Make them match |
| `IndentationError: unexpected indent` | The source is indented before `def` | `textwrap.dedent(...)` |

## Unsupported syntax

| Message | Cause |
|---|---|
| `<class 'ast.For'>` | `for` loop |
| `<class 'ast.AugAssign'>` | `+=`, `*=`, ... |
| `<class 'ast.FunctionDef'>` | A function inside the shader |
| `<class 'ast.Expr'>` | A docstring; use a `#` comment |
| `<class 'ast.Pass'>` | `pass` |
| `Cannot determine type of node: Attribute(... attr='mix' ...)` | A `glm.` function that is not available, such as `glm.mix`, `glm.min` or `glm.abs` |
| `Cannot determine type of node: Attribute(... attr='xy' ...)` | A swizzle; only `.x` `.y` `.z` `.w` work |
| `Cannot determine type of node: IfExp(...)` | `a if test else b` |
| `Cannot determine type of node: Tuple(...)` | `a, b = x, y` |
| `Unsupported unary operation: cos` | `cos`; use `sin(x + 1.5707964)` |
| `Unsupported unary operation Not()` | `not`; reverse the comparison |
| `Unsupported comparison operator Eq()` / `NotEq()` | `==` / `!=`; test a range |
| `Unsupported binary operation Mod()` / `Pow()` | `%` / `**`; use `mod(x, y)` / `x * x` |
| `Unsupported function call 'float'` / `'int'` | Type conversion does not exist |

## Names and types

| Message | Cause |
|---|---|
| `Unknown variable 'tt_Time'` (or your own uniform) | Missing from `globals_dict`: pass `{"tt_Time": float}` |
| `Unknown variable 'min'` (or `mix`, `sqrt`, `pow`, ...) | The function does not exist; see the [replacements](ttsl_authoring.md) |
| `Type mismatch in binary operation: ... F32 vs ... I32` | `x + 1` instead of `x + 1.0` |
| `Type mismatch for variable ...` | A variable cannot change type |
| `max arguments must have the same type` (also `mod`, `clamp`) | Mixed vector and float: `max(v, vec3(0.0, 0.0, 0.0))` |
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
| The shader also covers the empty background | Material `0` is used for empty cells: add a static material first |
