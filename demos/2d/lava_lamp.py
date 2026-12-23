# -*- coding: utf-8 -*-
"""Lava lamp: blobs of wax that rise, merge and split in a glowing liquid.

One square covers the view and one TTSL shader paints everything: there is no
geometry, only math per cell (metaballs). Two controls:

- **space**: next palette (orange on purple, green on navy, pink on teal);
- **g**: switch between color only (``▀``, two samples per cell) and glyph
  shading, where the strength of the field picks one of `` .oO@``.

The six materials are built at the start and the keys only swap the material of
the square, so nothing is compiled while the lamp runs.

Run:
    uv run python demos/2d/lava_lamp.py
"""

import re

from pyglm import glm
from textual import events
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.glm_camera import ViewportScaleMode
from tt3de.textual_standalone import TT3DViewStandAlone
from tt3de.tt3de import find_glyph_indices_py, materials  # type: ignore[reportMissingImports]
from tt3de.tt_2dnodes import TT2DUnitSquare
from tt3de.ttsl.compiler import (
    GLOBAL_VAR_TT_RESOLUTION,
    GLOBAL_VAR_TT_TIME,
    all_passes_compilation,
)

# Each palette: liquid at the top, liquid at the bottom, wax, wax near the bulb.
PALETTES = [
    ((0.09, 0.02, 0.20), (0.40, 0.09, 0.42), (0.90, 0.22, 0.04), (1.0, 0.72, 0.20)),
    ((0.01, 0.03, 0.14), (0.04, 0.20, 0.44), (0.10, 0.62, 0.22), (0.75, 0.95, 0.30)),
    ((0.01, 0.13, 0.17), (0.04, 0.42, 0.42), (0.86, 0.16, 0.48), (1.0, 0.66, 0.68)),
]
COLOR_NAMES = ("u_top", "u_low", "u_wax", "u_hot")

# Each blob: radius (in view heights), sway and rise speeds, their phases, and home
# column (in view widths from the middle). The speeds share no simple ratio, so the
# lamp does not visibly repeat.
BLOBS = [
    (0.150, (0.17, 0.31), (0.4, 0.0), -0.10),
    (0.115, (0.23, 0.43), (1.9, 2.1), 0.13),
    (0.130, (0.13, 0.37), (3.1, 4.0), 0.30),
    (0.095, (0.19, 0.53), (5.0, 1.2), -0.31),
    (0.075, (0.29, 0.61), (0.9, 5.2), 0.02),
]
CELL_ASPECT = 2.0  # height of a terminal cell over its width


def unroll(body: str, count: int = 2, mark: str = "@") -> str:
    """Repeat shader lines ``count`` times, replacing ``mark`` with the index."""
    return "".join(body.replace(mark, str(i)) for i in range(count))


# Positions are in view heights on both axes, so a blob is round in any view.
# A register is never reused and a shader has 255 floats, which two samples of five
# blobs nearly fill: the motion is computed on vectors, which have their own
# registers, and each constant is named once.
HEAD = """
    wide: float = tt_Resolution.x / (tt_Resolution.y * u_cell)
    # Less wax in a view narrower than high, or it would fill it.
    fit: float = clamp(wide, 0.2, 1.0)
    fit4: vec4 = vec4(fit, fit, fit, fit)
    middle: vec2 = vec2(0.0, 0.5)
    across: vec2 = vec2(wide, 0.0)
    sway: vec2 = across * 0.09
    rise: vec2 = vec2(0.0, 0.47)
""" + unroll(
    """
    s@: vec2 = sin(u_speed@ * tt_Time + u_phase@)
    c@: vec2 = middle + across * u_column@ + sway * s@.x + rise * s@.y
""",
    len(BLOBS),
)


BLOB = """
    d#_@: vec2 = c# - p@
    w#_@: float = u_area# / (dot(d#_@, d#_@) + u_tiny)
"""

# ``rgb@`` is the wax or the liquid, ``f@`` the field: above 1 is wax.
SAMPLE = (
    """
    x@: float = (tt_TexCoord@.x - 0.5) * wide
    y@: float = tt_TexCoord@.y
    warm@: float = 1.0 - y@
    p@: vec2 = vec2(x@, y@)
    # The wax resting on the bulb and the wax cooling under the cap.
    v@: vec2 = sin(vec2(5.0, 6.0) * x@ + vec2(0.4, 0.3) * tt_Time) * 0.01
    lo@: float = 0.06 / (y@ + 0.03 + v@.x)
    hi@: float = 0.04 / (warm@ + 0.03 + v@.y)
"""
    + unroll(BLOB, len(BLOBS), "#")
    + """
    # A dot product adds four numbers for the price of one register.
    k@: vec4 = vec4(w0_@, w1_@, w2_@, w3_@)
    pool@: vec2 = vec2(lo@, hi@)
    f@: float = dot(k@, fit4) + w4_@ * fit + dot(pool@, pool@)
    # Which way the field rises: into the wax.
    g@: vec2 = d0_@ * (w0_@ * w0_@) + d1_@ * (w1_@ * w1_@) + d2_@ * (w2_@ * w2_@) + d3_@ * (w3_@ * w3_@) + d4_@ * (w4_@ * w4_@) + vec2(0.0, (hi@ * hi@ - lo@ * lo@) * 0.1)
    # For a lone blob 1 / f is (distance / radius) squared: 0 at the center, 1 on
    # the edge. With the slope, that is enough to light it like a ball.
    e@: float = clamp(1.0 / f@, 0.0, 1.0)
    # The added length fades the light where two slopes cancel: no crease in a neck.
    under@: float = g@.y * e@ * 1.4 / (length(g@) + 0.05)
    liquid@: vec3 = u_top + (u_low - u_top) * (warm@ * warm@) + u_wax * clamp(f@ * f@ * 0.16, 0.0, 0.16)
    heat@: float = clamp(warm@ * 0.65 + under@ * 0.45, 0.0, 1.0)
    wax@: vec3 = (u_wax + (u_hot - u_wax) * heat@) * (0.85 + 0.25 * under@) + u_hot * (e@ * e@ * e@ * 0.22)
"""
)

HALF_BLOCK_SRC = (
    "def lamp(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:"
    + HEAD
    + unroll(
        SAMPLE
        + """
    # The soft edge hides the steps of the half cells.
    rgb@: vec3 = liquid@ + (wax@ - liquid@) * clamp((f@ - 0.9) * 5.0, 0.0, 1.0)
"""
    )
    + "    return (vec4(rgb0.x, rgb0.y, rgb0.z, 1.0), vec4(rgb1.x, rgb1.y, rgb1.z, 1.0), u_g0)\n"
)

GLYPH_SRC = (
    "def lamp(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:"
    + HEAD
    + unroll(SAMPLE, 1)
    + """
    ink: vec4 = vec4(wax0.x, wax0.y, wax0.z, 1.0)
    back: vec4 = vec4(liquid0.x * 0.5, liquid0.y * 0.5, liquid0.z * 0.5, 1.0)
    if f0 > 2.6:
        return (ink, back, u_g4)
    if f0 > 1.5:
        return (ink, back, u_g3)
    if f0 > 1.0:
        return (ink, back, u_g2)
    if f0 > 0.6:
        return (ink, back, u_g1)
    return (ink, back, u_g0)
"""
)

STYLES = [(HALF_BLOCK_SRC, "▀"), (GLYPH_SRC, " .oO@")]  # source, glyphs it returns


class LavaLamp(TT3DViewStandAlone):
    def initialize(self) -> None:
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        self.palette = 0
        self.style = 0
        # lamp_ids[style][palette]
        self.lamp_ids = [self.add_lamps(src, glyphs) for src, glyphs in STYLES]

        # STRETCH ignores the shape of the view: the square always covers it all.
        self.camera.set_viewport_scale_mode(ViewportScaleMode.STRETCH)
        cover = glm.scale(glm.vec3(2.0, 2.0 * self.camera.character_factor, 1.0))
        self.square = TT2DUnitSquare(
            transform=cover, material_id=self.lamp_ids[0][0], centered=True
        )
        self.rc.append_root(self.square)

    def add_lamps(self, src: str, glyphs: str) -> list[int]:
        """One material per palette. They share one compilation: colors are uniforms."""
        uniforms = {"u_cell": CELL_ASPECT, "u_tiny": 1e-4}
        for i, (radius, speed, phase, column) in enumerate(BLOBS):
            uniforms[f"u_area{i}"] = radius * radius
            uniforms[f"u_speed{i}"] = glm.vec2(*speed)
            uniforms[f"u_phase{i}"] = glm.vec2(*phase)
            uniforms[f"u_column{i}"] = column
        for i, glyph in enumerate(glyphs):
            uniforms[f"u_g{i}"] = find_glyph_indices_py(glyph)
        # Every literal of a shader takes a float register, even a repeated one. As a
        # uniform, a value is stored once.
        literals = sorted(set(re.findall(r"\b\d+\.\d+\b", src)))
        for i, literal in enumerate(literals):
            uniforms[f"u_n{i}"] = float(literal)
        src = re.sub(r"\b\d+\.\d+\b", lambda m: f"u_n{literals.index(m.group())}", src)
        types = {name: type(value) for name, value in uniforms.items()}
        types |= {name: glm.vec3 for name in COLOR_NAMES}
        types |= {GLOBAL_VAR_TT_TIME: float, GLOBAL_VAR_TT_RESOLUTION: glm.vec2}
        bytecode, regs = all_passes_compilation(src, "lamp", types)
        for name, value in uniforms.items():
            regs.set_variable(name, value)
        registers = regs.var_name_to_registers
        ids = []
        for colors in PALETTES:
            for name, color in zip(COLOR_NAMES, colors):
                regs.set_variable(name, glm.vec3(*color))
            shader = materials.ShaderPy(
                bytecode,
                default_glyph=find_glyph_indices_py(glyphs[0]),
                time_f32_reg=registers[GLOBAL_VAR_TT_TIME][1],
                resolution_v2_reg=registers[GLOBAL_VAR_TT_RESOLUTION][1],
                register_seed=regs.get_register_list(),
                ssa_json=regs.ssa_json(),
            )
            ids.append(self.rc.material_buffer.add_shader(shader))
        return ids

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.Resize):
            # Triangles never reach the last row and column of the canvas: with one
            # more of each than the view shows, no black border is visible.
            self.rc.update_wh(self.size.width + 1, self.size.height + 1)
        elif isinstance(event, events.Key):
            if event.key == "space":
                self.palette = (self.palette + 1) % len(PALETTES)
            elif event.key == "g":
                self.style = (self.style + 1) % len(STYLES)
            self.square.set_material_id(self.lamp_ids[self.style][self.palette])

    def update_step(self, delta_time: float) -> None:
        pass

    def before_render_step(self) -> None:
        # Full color depth: with fewer bits the dark liquid shows bands of other hues.
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(8, 8, 8)
        self.rc.drawing_buffer.set_bit_size_back(8, 8, 8)
        lamp, buffer = self.square.material_id, self.rc.material_buffer
        buffer.set_shader_time(lamp, self.time_since_start())
        buffer.set_shader_resolution(lamp, self.rc.width, self.rc.height)

    def post_render_step(self) -> None:
        pass


class LavaLampApp(App):
    TITLE = "tt3de lava lamp"
    SUB_TITLE = "space: next palette · g: color / glyphs"

    def compose(self) -> ComposeResult:
        yield Header()
        yield LavaLamp()


if __name__ == "__main__":
    app = LavaLampApp()
    app._disable_tooltips = True
    app.run()
