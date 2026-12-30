# TTSL Compiler

This project contains a full compiler pipeline for Tiny Tiny Shader Language (TTSL).
The main implementation is in `python/tt3de/ttsl/compiler.py`, and the IR/CFG data model is in `python/tt3de/ttsl/ttsl_assembly.py`.

## Example TTSL source

Built-in names follow the OpenGL/GLSL `gl_<CamelCase>` convention as `tt_<CamelCase>`
(see the [TTSL spec](ttsl.md)). For the supported syntax and functions, see
[What you can write in TTSL](ttsl_authoring.md); for failures, the [error guide](ttsl_errors.md).

### `globals_dict`: what goes in it

`globals_dict` is the **compile-time declaration map** for **host uniforms**: keys are identifier strings, and each value must be a supported **Python type** object (`float`, `int`, `bool`, `glm.vec2`, `glm.vec3`, `glm.vec4`, …—the compiler rejects any other mapping target). The compiler uses those entries only for typing and register allocation; it does **not** accept arbitrary literal initializer values in this dict. `all_passes_compilation` returns `RegisterSettings` after seeding documented defaults (`apply_engine_uniform_register_defaults`); the engine then overwrites registers each frame or each shaded cell via `ShaderPy.*_reg` and the material bridge.

**Implicit per-cell inputs** — **omit from `globals_dict`**. The compiler already knows these names and types; the material bridge fills them **per shaded cell** (not as globals):

- `tt_FragCoord`, `tt_FragPos`, `tt_TexCoord0`, `tt_TexCoord1` (`vec2`)
- `tt_Normal`, `tt_ViewPos` (`vec3`)
- `tt_FrontFacing` (`bool`)
- `tt_FragDepth` (`float`)
- `tt_LineCoord` (`float`)
- `tt_PointCoord` (`vec2`)
- `tt_PrimitiveID` (`int`)

The shader entry function may still list `tt_FragCoord` (or other builtins above) as parameters; that pins them to explicit parameter slots instead of the default implicit mapping.

**Engine uniforms** — **include in `globals_dict` for each name the shader reads**. If the source references `tt_Time` but `globals_dict` omits `tt_Time`, compilation does not treat it as a declared uniform. When present, the entry maps the name to the host type. The engine finds the register by the name and writes the value at each frame; the calls below give one material its own value, which the engine then leaves alone:

| Name | `globals_dict` value (type) | Set by the engine from / own value of one material |
|------|----------------------------|---------------------------|
| `tt_Time` | `float` | `RustRenderContext.set_clock` (called by the view at each frame) / `MaterialBufferPy.set_shader_time` |
| `tt_DeltaTime` | `float` | `set_clock` / `set_shader_delta_time` |
| `tt_Frame` | `int` | compiler seeds `0`; `set_clock` / `set_shader_frame` (saturates at `i32::MAX`) |
| `tt_Resolution` | `glm.vec2` | set by the renderer to the size of the drawn buffer; `set_shader_resolution` replaces it |
| `tt_Near` | `float` | seeds `0.1`; the camera given to `RustRenderContext.render` / `set_shader_near` |
| `tt_Far` | `float` | seeds `100.0`; the camera given to `render` / `set_shader_far` |

**User uniforms** — any other name referenced from shader code is declared the same way (string key → type in `globals_dict`). They use the **same register banks** as engine uniforms; the compiler picks concrete indices, and you must **seed** those slots before Cranelift runs.

**Uniform arrays** — declare `(type, length)`, for example `{"u_centers": (glm.vec3, 8)}`. The compiler turns it into the uniforms `u_centers[0]` … `u_centers[7]`, each with its own register, and `u_centers[i]` in the source reads one of them, so the index must be a compile-time constant. `reg_settings.set_variable("u_centers", [...])` seeds all the elements, `set_variable("u_centers[2]", ...)` one of them. `set_shader_uniform` accepts the same two forms at run time; `get_shader_uniform` and `shader_uniforms` only know the element names.

**Wiring user uniforms after `all_passes_compilation`**

1. Put each uniform name and its **type object** in `globals_dict` (for example `{"u_color": glm.vec3, "u_uv_bias": glm.vec2}`).
2. Call `reg_settings.set_variable("u_color", glm.vec3(0.2, 0.4, 0.6))` (and likewise for every uniform register you care about). Uniforms you never seed read as **numeric zero** / **false** (Rust register banks start cleared).
3. Pass the snapshot into the renderer: `register_seed=reg_settings.get_register_list()` and `ssa_json=reg_settings.ssa_json()` on `ShaderPy`.
4. **Engine** uniforms (`tt_Time`, …) need no wiring: the engine finds them by name and feeds them at each frame (the `ShaderPy.*_reg` arguments are optional). User uniforms are set by name: `add_shader` copies the seed banks once as starting values, then `MaterialBufferPy.set_shader_uniform(material_id, "u_color", glm.vec3(...))` changes one for the next frame, with no rebuild. `get_shader_uniform` reads a value back and `shader_uniforms` lists the names and types a material accepts. `rc.set_global_uniform(name, value)` sets a name in every shader that declares it, and `node.set_uniform(name, value)` gives one node its own value.

```python
from pyglm import glm
from tt3de.tt3de import find_glyph_indices_py, materials
from tt3de.ttsl.compiler import all_passes_compilation

SRC = """
def shade(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    # u_color / u_uv_bias are ordinary globals — declare types in globals_dict
    c: vec4 = vec4(u_color.x + u_uv_bias.x, u_color.y + u_uv_bias.y, u_color.z, 1.0)
    return (c, c, 0)
"""

bytecode, reg_settings = all_passes_compilation(
    SRC,
    "shade",
    globals_dict={
        "u_color": glm.vec3,
        "u_uv_bias": glm.vec2,
    },
)
reg_settings.set_variable("u_color", glm.vec3(0.1, 0.2, 0.3))
reg_settings.set_variable("u_uv_bias", glm.vec2(0.25, 0.5))

shader = materials.ShaderPy(
    bytecode,
    default_glyph=find_glyph_indices_py("█"),
    register_seed=reg_settings.get_register_list(),
    ssa_json=reg_settings.ssa_json(),
)
```

**Minimal compile example** (per-cell builtins need no `globals_dict` entry; only `tt_Time` is declared because the shader reads it):

```python
from pyglm import glm
from tt3de.ttsl.compiler import all_passes_compilation

SRC = """
def shade(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    # tt_FragCoord: implicit — do not put in globals_dict
    c: vec4 = glm.vec4(tt_Time, tt_FragCoord.x * 0.01, 0.5, 1.0)
    return (c, c, 0)
"""

bytecode, reg_settings = all_passes_compilation(
    SRC,
    "shade",
    globals_dict={
        "tt_Time": float,
        # "tt_Resolution": glm.vec2,  # add only if the shader references tt_Resolution
        # "u_gain": float,             # user uniform: same pattern (name → type)
    },
)
# reg_settings holds register ids + defaults; pass into ShaderPy as elsewhere in the docs
```

Per-pixel depth: `tt_FragDepth` is always predeclared as `float`. After compilation, set `ShaderPy.frag_depth_f32_reg` from `RegisterSettings` so `ShaderMaterial` writes the active depth layer’s stored depth into that register each pixel (see [TTSL](ttsl.md) builtins table).

Line interpolation: `tt_LineCoord` is always predeclared as `float` (compiler seeds `0.0`). Set `ShaderPy.line_coord_f32_reg` from `RegisterSettings` so `ShaderMaterial` writes `PixInfo.line_coord` each pixel (line rasterization fills `0.0`…`1.0` along the segment; see `DrawingBufferPy.set_depth_content(..., line_coord=...)`).

Point sprites: `tt_PointCoord` is always predeclared as `vec2` (compiler seeds `(0, 0)`). Set `ShaderPy.point_coord_v2_reg` from `RegisterSettings` so `ShaderMaterial` writes `PixInfo.point_coord` each pixel (point rasterization sets `(0.5, 0.5)` for the single-cell path; see `DrawingBufferPy.set_depth_content(..., point_coord=...)`).

Shader functions must **return a 3-tuple** `(front, back, glyph)` with types `(vec4, vec4, int)`:
front/back are RGBA vectors (or any per-channel `vec4` payload); `glyph` is a glyph index carried as a 32-bit integer (non-negative by convention). If you annotate the function’s return type, use `tuple[vec4, vec4, int]` or `typing.Tuple[vec4, vec4, int]`.

```python
def shade(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    pulse: float = sin(tt_Time)
    color: vec4 = glm.vec4(tt_TexCoord0.x, tt_TexCoord0.y, pulse, 1.0)
    if tt_TexCoord0.x > tt_TexCoord0.y:
        return (color, color, 0)
    else:
        dark: vec4 = glm.vec4(color.x * 0.75, color.y * 0.75, color.z * 0.75, 1.0)
        return (dark, dark, 0)
```

Compile it with the same `globals_dict={"tt_Time": float}` shape as the minimal example (no alternate `"time"` key).

**Texture sampling:** `tt_texture(tex_index: int, coord: vec2) -> vec4` is lowered in the SSA IR. In `Shader` materials the Rust runtime passes the live `TextureBuffer` into the compiled function. `tt_texel(tex_index: int, col: int, row: int) -> vec4` reads one exact texel the same way.

**Light accessors:** `tt_lightCount()`, `tt_lightType(i)`, `tt_lightColor(i)`, `tt_lightDirection(i)`, `tt_lightPosition(i)`, and `tt_lightAttenuation(i)` are compiler built-ins (not `globals_dict` keys). Cranelift lowers them to libcalls against the bound `LightBuffer`. `RustRenderContext.render` updates view-space fields before material apply.

## Where compilation starts

The public entry point is:

- `all_passes_compilation(src, func_name, globals_dict)`

This function runs the whole pipeline and returns:

- compiled bytecode as `bytes` (compiler-explorer / ISA dump)
- `RegisterSettings` preloaded with variable/register mapping, constants, and
  the SSA snapshot (`ssa_json()`) used by `ShaderPy` / Cranelift

## High-level pipeline

The compiler transforms Python-like TTSL source in several stages:

1. Parse source to Python AST
2. Compile AST nodes into typed IR instructions (`IRProgram`)
3. Build a Control Flow Graph (CFG)
4. Convert named variables to SSA form (`PassSSARenamer`). The SSA CFG is
   snapshotted here (`CompilationStateResult.ssa_module` /
   `RegisterSettings.ssa_json()`) and Cranelift compiles it for
   `ShaderMaterial`. The bytecode pipeline continues for the
   compiler explorer and opcode dumps:
5. Lower phi nodes into explicit copies (`PassPhiNodeLowering`)
6. Allocate typed virtual-machine registers (`RegisterAllocatorPass`)
7. Normalize terminators / block layout
8. Encode IR into final bytecode (`PassToByteCode`)

## Stage-to-source references

- Pipeline orchestrator: `python/tt3de/ttsl/compiler.py` (`all_passes_compilation(...)`)
- Front-end parsing/AST cleanup and IR generation:
  - `python/tt3de/ttsl/compiler.py` (`compile_ttsl(...)`, `compile_ttsl_function(...)`)
  - `python/tt3de/ttsl/compiler.py` (`CleanPythonTreePass`, `TTSLCompilerContext.compile_stmt(...)`, `TTSLCompilerContext.compile_expr(...)`, `TTSLCompilerContext.type_of(...)`)
- CFG construction:
  - `python/tt3de/ttsl/ttsl_assembly.py` (`build_cfg_from_ir(...)`)
- SSA conversion:
  - `python/tt3de/ttsl/compiler.py` (`PassSSARenamer`, `SSARenamer`)
  - `python/tt3de/ttsl/ssa_dump.py` (`snapshot_ssa_cfg`, attached after register allocation)
  - `crates/tt3de-core/src/ttsl/ir.rs` (`TtslSsaModule`)
  - `crates/tt3de-core/src/ttsl/jit/ir_lower.rs` (`compile_ttsl`)
- Phi lowering:
  - `python/tt3de/ttsl/compiler.py` (`PassPhiNodeLowering`)
- Register allocation:
  - `python/tt3de/ttsl/compiler.py` (`RegisterAllocatorPass`)
- Terminator normalization:
  - `python/tt3de/ttsl/compiler.py` (`PassNormalizeTerminators`)
- Bytecode lowering:
  - `python/tt3de/ttsl/compiler.py` (`PassToByteCode`)

## Front-end: AST to IR

`TTSLCompilerContext` is the core front-end object.

It tracks:

- the IR program (`code`)
- known variables and their types (`named_variables`)
- temporary values (`Temp`)
- constants (`const_pool`)

Important methods:

- `compile_stmt(...)`: compiles statements (`Assign`, `AnnAssign`, `If`, `Return`, etc.)
- `compile_for(...)`: unrolls `for i in range(...)`; `IntConstantFolder` replaces the loop variable by its value and computes int constants
- `compile_expr(...)`: compiles expressions (`BinOp`, `Call`, `Compare`, vector member access, ...)
- `type_of(...)`: enforces type rules and resolves expression result types

The compiler is strongly typed at IR level (`IRType`): `F32`, `I32`, `BOOL`, `V2`, `V3`, `V4`.

## Supported language features (current code)

[What you can write in TTSL](ttsl_authoring.md) is the reference for users.
Implementation notes on the gaps:

- `while` crashes in `compile_while`, which reads `Temp.index` (no such attribute).
- Local `bool` variables fail at bytecode emission: there is no `STORE_BOOL` form.
- `abs`, `sin` and the other unary functions accept an `int` in `type_of`, but have
  no `I32` form, so they fail at bytecode emission.
- Assigning to a component (`v.x = ...`) is accepted but has no effect.

When unsupported syntax is encountered, the compiler usually raises `CompileError` or `NotImplementedError`; the [error guide](ttsl_errors.md) lists the exceptions.

## Middle-end: CFG and SSA

After front-end IR generation:

- `build_cfg_from_ir(...)` creates basic blocks and control-flow arcs
- variable definition sites are collected
- dominance analysis is run on CFG
- phi nodes are inserted using a Cytron-style algorithm
- `SSARenamer` rewrites variable uses/defs into SSA temps

This gives a cleaner representation for optimization/lowering and for deterministic register assignment.

## Phi lowering and register allocation

`PassPhiNodeLowering` removes SSA phi instructions by inserting edge copies.
It handles critical edges by splitting them when needed.

`RegisterAllocatorPass` then gives a register number to each typed temp. Only the
**inputs** (uniforms, built-ins, parameters) use a real register when the shader runs: they
are allocated first, in the banks `[T; 256]` of Rust, and more than 255 per type is an
error. Slots that would alias material-bridge inputs, such as the default UV extrusion
`v3` indices, are reserved.

Constants and temporaries live in Cranelift values. Their numbers only appear in the
bytecode dump and have no upper bound, so the length of a shader is not limited by registers.

## Back-end: bytecode emission

`PassToByteCode` converts each typed IR instruction to a concrete opcode form (explorer dump only):

- picks an opcode form from `ttisa.low_level_def.generate_all_forms()`
- rewrites operands from temps to register ids
- resolves block labels to instruction addresses for jumps
- outputs fixed-width instruction words (6 integers each)

Finally, `pack_bytecode` packs the instructions into a `bytes` object, one byte per number.
A jump address or register above 255 does not fit and is written as `255`; the exact numbers
are in `CompilationStateResult.final_byte_code`. Nothing executes these bytes.

## Key files

- `python/tt3de/ttsl/compiler.py`: pipeline passes and orchestration
- `python/tt3de/ttsl/ttsl_assembly.py`: IR types, instructions, CFG, analysis helpers
- `python/tt3de/ttsl/ssa_dump.py`: post-SSA JSON snapshot for Cranelift
- `tests/tt3de/ttsl/test_compiler.py`: tests for compiler behavior
- `tests/tt3de/ttsl/test_ssa_dump.py`: SSA snapshot shape

## Quick extension guide

To add a new language/operator feature:

1. Add type inference support in `type_of(...)`
2. Add IR emission in `compile_expr(...)` or `compile_stmt(...)`
3. Ensure SSA op mapping exists (or add one) and lower it in `crates/tt3de-core/src/ttsl/jit/ir_lower.rs` (and `libcalls.rs` if needed)
4. Ensure a bytecode form exists in low-level op definitions if the explorer dump should show it
5. Add tests in `tests/tt3de/ttsl/test_compiler.py` and a Cranelift path (`test_e2e.py` / `test_shader_run.py`)

This order keeps front-end typing, IR generation, Cranelift lowering, and the dump encoder consistent.
