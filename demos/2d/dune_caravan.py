# -*- coding: utf-8 -*-
"""Dune caravan: a paper-theatre desert you travel through with the 2D camera.

- **left / right** (or drag with the mouse): travel; every layer slides at its
  own speed, and the caravan turns round and hurries to keep up with you;
- **scroll**: zoom in on the caravan, or out to the whole landscape;
- **m**: next ``ViewportScaleMode`` (FIT, FILL, STRETCH);
- **t**: time of day (sunset, night, dawn).

Left alone, the caravan and the camera drift along together.

How it is layered: the engine keeps one transparent surface per cell, so five
see-through sheets would hide each other. The sky, the mesas and the dunes are
painted back to front by one opaque shader instead (``desert``), each layer with
its own scroll and zoom. The camels are 2D nodes on the transparent pass.

Values that change at run time (scroll, palette, legs) reach the shaders through
the ``LightBuffer``: a point light is nine floats that any shader can read, and
custom uniforms cannot be changed once the material exists. Nothing is lit by them.

Run:
    uv run python demos/2d/dune_caravan.py
"""

import re
from math import atan, copysign, cos, exp, hypot, log2, pi, sin, sqrt, tau

from pyglm import glm
from textual import events
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.glm_camera import ViewportScaleMode
from tt3de.textual_standalone import TT3DViewStandAlone
from tt3de.tt3de import (  # type: ignore[reportMissingImports]
    LightBufferPy,
    find_glyph_indices_py,
    materials,
)
from tt3de.tt_2dnodes import TT2DUnitSquare
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

MODES = (ViewportScaleMode.FIT, ViewportScaleMode.FILL, ViewportScaleMode.STRETCH)
HORIZON = 0.04  # height of the horizon on the screen (-1 bottom, 1 top)
ZOOM_MIN, ZOOM_MAX = 0.55, 3.6
DRIFT = 0.1  # speed of the caravan when nobody touches anything, world units/s
SKY_DEPTH = 0.15  # the sun and the moon: see ``depth`` below

# Layers back to front. ``depth`` drives both the parallax and how much the layer
# grows with the zoom (1 = exactly the camera). A ridge is made of two sines, of
# frequencies f1 and f2 and heights a1 and a2.
LAYERS = {
    "mesa": dict(depth=0.30, base=-0.05, f1=0.85, a1=0.20, f2=3.1, a2=0.12),
    "far": dict(depth=0.45, base=0.05, f1=1.3, a1=-0.15, f2=3.1, a2=0.02),
    "mid": dict(depth=0.68, base=-0.12, f1=1.0, a1=-0.19, f2=2.3, a2=0.03),
    "front": dict(depth=1.0, base=0.0, f1=1.7, a1=0.085, f2=3.9, a2=0.03),
}
FRONT = LAYERS["front"]

# The caravan. Lengths are in camel units: 1 is about the height of the hump.
CAMELS = 5
CAMEL = 0.34  # world size of one camel unit
SPACING = 0.52  # world distance between camels, also the width of each quad
STRIDE, STANCE = 0.62, 0.62  # length of a cycle, part of it with the foot down
HIPS = (-0.21, 0.23)
HIP_Y, BONE = 0.56, 0.278
# (hip, phase): both legs of a side almost together, the ambling walk of a camel.
LEGS = ((0, 0.0), (1, 0.12), (0, 0.5), (1, 0.62))

# The three times of day, as vec3 in the order of COLORS, so that they can be mixed.
COLORS = (
    "sky_high sky_mid sky_low halo night camel rim cloth "
    "mesa_lit mesa_shade mesa_foot far_lit far_shade far_foot "
    "mid_lit mid_shade mid_foot front_lit front_shade front_foot"
).split()
PALETTES = {
    "sunset": (
        ((0.14, 0.09, 0.30), (0.72, 0.25, 0.38), (1.00, 0.58, 0.26)),
        ((0.45, 0.20, 0.06), (0.0, 0.0, 0.0)),  # night holds: stars, lamps, unused
        ((0.09, 0.03, 0.07), (0.95, 0.42, 0.16), (0.62, 0.09, 0.13)),
        ((0.62, 0.27, 0.34), (0.45, 0.18, 0.33), (0.95, 0.50, 0.32)),
        ((0.95, 0.52, 0.28), (0.62, 0.25, 0.30), (0.88, 0.46, 0.32)),
        ((0.88, 0.40, 0.19), (0.47, 0.16, 0.23), (0.72, 0.32, 0.24)),
        ((0.66, 0.26, 0.13), (0.38, 0.12, 0.14), (0.13, 0.04, 0.09)),
    ),
    "night": (
        ((0.01, 0.015, 0.06), (0.03, 0.05, 0.15), (0.10, 0.15, 0.30)),
        ((0.05, 0.07, 0.11), (1.0, 1.0, 0.0)),
        ((0.01, 0.01, 0.03), (0.25, 0.32, 0.50), (0.22, 0.05, 0.10)),
        ((0.07, 0.10, 0.22), (0.04, 0.06, 0.16), (0.12, 0.17, 0.31)),
        ((0.16, 0.21, 0.38), (0.07, 0.10, 0.22), (0.12, 0.16, 0.30)),
        ((0.13, 0.17, 0.32), (0.05, 0.07, 0.17), (0.08, 0.11, 0.22)),
        ((0.10, 0.13, 0.25), (0.05, 0.06, 0.14), (0.01, 0.015, 0.04)),
    ),
    "dawn": (
        ((0.30, 0.47, 0.74), (0.78, 0.68, 0.76), (1.00, 0.86, 0.66)),
        ((0.35, 0.24, 0.12), (0.0, 0.0, 0.0)),
        ((0.20, 0.12, 0.13), (0.95, 0.70, 0.48), (0.10, 0.36, 0.42)),
        ((0.72, 0.60, 0.70), (0.58, 0.49, 0.64), (0.95, 0.80, 0.70)),
        ((0.98, 0.80, 0.60), (0.72, 0.54, 0.58), (0.95, 0.77, 0.64)),
        ((0.95, 0.70, 0.46), (0.62, 0.42, 0.45), (0.85, 0.62, 0.50)),
        ((0.84, 0.56, 0.35), (0.56, 0.34, 0.32), (0.34, 0.19, 0.21)),
    ),
}
# What hangs in the sky: position and radius, color, (bands of haze, crescent, unused).
DISCS = {
    "sunset": ((0.42, 0.36, 0.31), (1.00, 0.86, 0.46), (1.0, 0.0, 0.0)),
    "night": ((-0.72, 0.64, 0.14), (0.88, 0.92, 1.00), (0.0, 1.0, 0.0)),
    "dawn": ((-0.62, 0.25, 0.17), (1.00, 0.97, 0.82), (0.0, 0.0, 0.0)),
}
DISC_DOWN = -0.7  # height that hides a disc behind the dunes

# Run-time values shared by the shaders, three per slot of the light buffer.
SHARED = (
    "view sky extra disc disc_color disc_style "
    "freq1 phase1 freq2 phase2 front_freq front_phase "
    "mesa_top far_top mid_top front_top"
).split() + COLORS
ACCESSORS = ("tt_lightColor", "tt_lightPosition", "tt_lightAttenuation")
CAMEL0 = (len(SHARED) + 2) // 3  # first slot of the camels, which take four each


def ridge_height(x: float) -> float:
    """Height of the front ridge; must stay the same curve as in ``RIDGE_SRC``."""
    return FRONT["a1"] * sin(x * FRONT["f1"]) + FRONT["a2"] * sin(x * FRONT["f2"])


# ---------------------------------------------------------------- shaders ----
#
# A TTSL shader has 255 registers per type and reuses none, so the code below
# leans on the vector types: ``vec2`` values hold the upper and lower half of the
# cell, ``vec3`` ones the three layers behind the front ridge.
#
# Everything starts from tt_FragPos, the exact center of the cell: the rasterizer
# snaps the corners of a 2D polygon to whole cells, so its UVs wobble.
#
# Marks replaced from Python: ``@`` and ``&`` by ``halves``, ``%`` by the number of the
# leg, ``$`` by the name of the layer, and the words in capitals by numbers.


def bind(body: str, names) -> str:
    """Connect the shared values a shader names to the light buffer.

    A value used once is read in place, which saves the register of a variable.
    """
    header = ""
    for name in names:
        slot, part = divmod(SHARED.index(name), 3)
        read, word = f"{ACCESSORS[part]}({slot})", rf"\b{name}\b"
        if len(re.findall(word, body)) == 1:
            body = re.sub(word, read, body)
        else:
            header += f"    {name}: vec3 = {read}\n"
    return header + body


def halves(body: str) -> str:
    """Repeat shader lines for the upper (``0``, ``.x``) and lower half of the cell."""
    return "".join(body.replace("@", s).replace("&", c) for s, c in ("0x", "1y"))


HEAD_SRC = "def NAME(tt_FragPos: vec2) -> tuple[vec4, vec4, int]:\n"
START_SRC = """
    x: float = tt_FragPos.x
    z: float = 0.0
    h: float = 0.5
    o: float = 1.0
    zero: vec2 = vec2(z, z)
    one: vec2 = vec2(o, o)
    half: vec2 = vec2(h, h)
    ndc: vec2 = vec2(tt_FragPos.y + view.z, tt_FragPos.y - view.z)
    sharp: float = h / view.z
"""
# Same curve as ridge_height, already scaled to the screen.
RIDGE_SRC = """
    front_wave: vec3 = sin(front_freq * x + front_phase)
    front_y: float = dot(front_top, vec3(o, front_wave.x, front_wave.y))
    front_under: vec2 = one * front_y - ndc
"""

SKY_SRC = """
    up: vec2 = ndc - half * 0.08
    up1: vec2 = clamp(up * 2.4, zero, one)
    up2: vec2 = clamp(up * 1.5 - half * 0.7, zero, one)
    # The disc is the sun or the moon. Bands of haze cut the sun, thicker at its foot;
    # the moon loses a shifted disc.
    dx: float = x * sky.x - disc.x
    dy: vec2 = ndc * sky.y - one * disc.y
    soft: float = sharp / sky.y
    bite: vec2 = one * disc.z
    away: vec2 = vec2(length(vec2(dx, dy.x)), length(vec2(dx, dy.y)))
    full: vec2 = clamp((bite - away) * soft + half, zero, one)
    glare: vec2 = clamp(one - away * 0.8, zero, one)
    dx2: float = dx - disc.z * 0.6
    dy2: vec2 = dy - bite * 0.35
    gone: vec2 = clamp((bite - vec2(length(vec2(dx2, dy2.x)), length(vec2(dx2, dy2.y)))) * soft + half, zero, one) * disc_style.y
    fall: vec2 = dy * (-o / disc.z)
    bands: vec2 = clamp(sin(fall * 17.0 - one) * 2.5 + fall * 2.5 - one * 2.0, zero, one) * (disc_style.x * 0.75)
    red: vec2 = clamp(fall + half, zero, one) * disc_style.x
    # One star per cell at most, twinkling.
    seed: float = fract(sin(dot(tt_FragPos, vec2(127.1, 311.7))) * 43758.547)
    star: float = clamp(seed * 40.0 - 39.0, z, o) * night.x * (h + h * sin(tt_Time * 1.7 + seed * 9000.0)) * up1.x
    # A star is a speck of the color of the moon.
    seen: vec2 = clamp(full - gone - bands, zero, one) + vec2(star, z)
"""
SKY_SAMPLE_SRC = """
    rgb@: vec3 = sky_low + (sky_mid - sky_low) * up1.&
    rgb@ = rgb@ + (sky_high - rgb@) * up2.& + halo * glare.&
    rgb@ = rgb@ + (disc_color - reddish * red.& - rgb@) * seen.&
"""
# The outlines behind the front ridge: flat-topped mesas, then dunes, whose sharp
# crests are those of 1 - |sin|.
BACK_SRC = """
    wave1: vec3 = freq1 * x + phase1
    round1: vec3 = abs(sin(wave1))
    round2: vec3 = sin(freq2 * x + phase2)
"""
# ``face`` is 1 on the side of a dune turned to the light. The depth under the ridge
# is added to the angle, which bends the limit between faces as it runs down.
FACES = {
    "mesa": "sin(mesa_under * 60.0) * 0.7",
    "far": "sin(one * (wave1.y * 2.0) + far_under * 11.0) * 2.5",
    "mid": "sin(one * (wave1.z * 2.0) + mid_under * 8.0) * 2.5",
    "front": "sin(one * (x * front_freq.z + front_phase.z) + deep * 5.0) * 1.2 + sin(deep * 150.0 + one * (front_wave.z * 5.0)) * extra.z",
}
FEET = {"mesa": 2.6, "far": 3.4, "mid": 2.4, "front": 1.2}
HEIGHTS = {
    "mesa": "dot(mesa_top, vec3(o, clamp(round1.x * 9.0 - 5.4, z, o), clamp(round2.x * 7.0 - 1.4, z, o)))",
    "far": "dot(far_top, vec3(o, round1.y, round2.y))",
    "mid": "dot(mid_top, vec3(o, round1.z, round2.z))",
}
LAYER_SRC = """
    $_under: vec2 = one * $HEIGHT - ndc
    $_cover: vec2 = clamp($_under * sharp + half, zero, one)
    $_face: vec2 = clamp($FACE + half, zero, one)
    $_fade: vec2 = clamp($_under * $FOOT, zero, one)
    $_turn: vec3 = $_lit - $_shade
"""
LAYER_SAMPLE_SRC = """
    $@: vec3 = $_shade + $_turn * $_face.&
    $@ = $@ + ($_foot - $@) * $_fade.&
"""
MIX_SRC = """
    rgb@ = rgb@ + ($@ - rgb@) * $_cover.&
"""
# Pools of lamp light on the sand, under every other camel.
POOL_SRC = """
    deep: vec2 = front_under * view.y
    away2: float = x * view.x - extra.y
    near: float = mod(away2 + SPACING, PERIOD) - SPACING
    pool: float = night.y * clamp(6.0 - abs(away2) * REACH, z, o)
    lamp: vec3 = vec3(0.75, 0.38, 0.10)
"""
POOL_SAMPLE_SRC = """
    front@ = front@ + lamp * (pool / (o + near * near * 45.0 + deep.& * deep.& * 70.0))
"""
RETURN_SRC = """
    return (vec4(rgb0.x, rgb0.y, rgb0.z, ALPHA0), vec4(rgb1.x, rgb1.y, rgb1.z, ALPHA1), 0)
"""


def desert_source() -> str:
    names = [name for name in SHARED if name not in ("camel", "rim", "cloth")]
    source = START_SRC + "    reddish: vec3 = vec3(z, 0.34, 0.2)\n"
    source += SKY_SRC + halves(SKY_SAMPLE_SRC) + BACK_SRC + RIDGE_SRC
    for name in LAYERS:
        paint, samples = LAYER_SRC, LAYER_SAMPLE_SRC
        if name == "front":
            paint, samples = POOL_SRC + paint, samples + POOL_SAMPLE_SRC
            paint = paint.replace("    $_under: vec2 = one * $HEIGHT - ndc\n", "")
        else:
            paint = paint.replace("$HEIGHT", HEIGHTS[name])
        paint += halves(samples + MIX_SRC)
        paint = paint.replace("$FACE", FACES[name]).replace("$FOOT", str(FEET[name]))
        source += paint.replace("$", name)
    source = source.replace("SPACING", str(SPACING)).replace("PERIOD", str(2 * SPACING))
    source = source.replace("REACH", f"{2 / SPACING:.4f}")
    source += RETURN_SRC.replace("ALPHA0", "o").replace("ALPHA1", "o")
    return HEAD_SRC.replace("NAME", "desert") + bind(source, names)


# One camel. The body comes from a small distance field in a texture (red: outline,
# green: cloth); the legs are capsules between joints computed in Python.
CAMEL_SRC = """
    place: vec3 = tt_lightColor(u_slot0)
    lean: vec3 = tt_lightPosition(u_slot0)
    look: vec3 = tt_lightAttenuation(u_slot0)
    lx: float = (x * view.x - place.x) * place.z
    side: float = lx * lean.x
    drop: float = lx * lean.y
    deep: vec2 = front_under * view.y
    # Below the ridge the same drawing is read upside down, flatter and slanted: it is
    # the shadow of the camel on the sand.
    high: vec2 = (max(-deep, deep * 2.0) + one * (front_y * view.y - place.y)) * lean.z
    tall: vec2 = high * lean.x - one * drop
    wide: vec2 = high * lean.y + one * side + clamp(deep, zero, one) * (lean.z * 0.3)
    bone: float = BONE
    thin: vec2 = one * 0.031
    thick: vec2 = one * 0.052
"""
CAMEL_SAMPLE_SRC = """
    p@: vec3 = vec3(wide.&, tall.&, z)
    tex@: vec4 = tt_texture(u_body, vec2(p@.x * TEXX + h, p@.y * TEXY))
"""
# Most of a quad is empty: leave early, this pass runs on a single thread.
SKIP_SRC = """
    if max(tex0.x, tex1.x) < 0.005 and tall.y > 0.66 and length(p0 - bulb) > 0.33:
        return (vec4(z, z, z, z), vec4(z, z, z, z), 0)
"""
FIELD_SRC = """
    hip0to0: vec3 = p0 - hip0
    hip0to1: vec3 = p1 - hip0
    hip1to0: vec3 = p0 - hip1
    hip1to1: vec3 = p1 - hip1
    near: vec2 = (vec2(tex0.x, tex1.x) - half) * RANGE
    # The low sun lights a thin border of the body.
    edge: vec2 = clamp(one - abs(near) * 32.0, zero, one) * look.y
    woven: vec2 = (vec2(tex0.y, tex1.y) - half) * RANGE
    far: vec2 = -one
"""
# Distance to the thigh and to the shank, for both halves of the cell at once.
LEG_SRC = """
    knee%: vec3 = $KNEE
    thigh%: vec3 = knee% - $HIP
    shank%: vec3 = $FOOT - knee%
    k%0: vec3 = p0 - knee%
    k%1: vec3 = p1 - knee%
    s%: vec2 = clamp(vec2(dot($HIPto0, thigh%), dot($HIPto1, thigh%)) * bone, zero, one)
    t%: vec2 = clamp(vec2(dot(k%0, shank%), dot(k%1, shank%)) * bone, zero, one)
    $SIDE = max($SIDE, thick - vec2(length($HIPto0 - thigh% * s%.x), length($HIPto1 - thigh% * s%.y)))
    $SIDE = max($SIDE, thin - vec2(length(k%0 - shank% * t%.x), length(k%1 - shank% * t%.y)))
"""
CAMEL_COLOR_SRC = """
    solid: vec2 = clamp(near * look.x + half, zero, one)
    alpha: vec2 = max(solid, clamp(far * look.x + half, zero, one))
    dye: vec2 = clamp(woven * look.x + half, zero, one)
    # 1 on the ground, where the shadow is. This would be an ``if``, but a jump cannot
    # go past 255 instructions.
    sand: vec2 = clamp(deep * 1000.0, zero, one)
    shadow: vec2 = clamp(half * 1.1 - deep * 2.0, zero, one)
"""
CAMEL_COLOR_SAMPLE_SRC = """
    glow@: float = clamp(o - length(p@ - bulb) * 3.6, z, o)
    glow@ = clamp(glow@ * glow@ * look.z, z, o) * (o - sand.&)
    rgb@: vec3 = camel + (cloth - camel) * dye.&
    rgb@ = rgb@ + (rim - rgb@) * edge.&
    rgb@ = behind + (rgb@ - behind) * solid.&
    rgb@ = rgb@ + (camel - rgb@) * sand.&
    alpha@: float = max(alpha.& * (o + (shadow.& - o) * sand.&), glow@)
    rgb@ = rgb@ + (flame - rgb@) * glow@
"""


def camel_source() -> str:
    names = ("view", "front_freq", "front_phase", "front_top", "camel", "rim", "cloth")
    source = START_SRC + RIDGE_SRC + CAMEL_SRC
    source += "    behind: vec3 = camel * 1.9\n"
    source += (
        "    bulb: vec3 = vec3(0.31, 1.08, z)\n    flame: vec3 = vec3(o, 0.74, 0.32)\n"
    )
    source += "".join(
        f"    hip{i}: vec3 = vec3({x}, {HIP_Y}, z)\n" for i, x in enumerate(HIPS)
    )
    source += halves(CAMEL_SAMPLE_SRC) + SKIP_SRC + FIELD_SRC
    for leg, (hip, _) in enumerate(LEGS):
        (knee_slot, knee), (foot_slot, foot) = (
            divmod(3 + 2 * leg + i, 3) for i in (0, 1)
        )
        source += (
            LEG_SRC.replace("$KNEE", f"{ACCESSORS[knee]}(u_slot{knee_slot})")
            .replace("$FOOT", f"{ACCESSORS[foot]}(u_slot{foot_slot})")
            .replace("$HIP", f"hip{hip}")
            .replace("$SIDE", "near" if leg < 2 else "far")
            .replace("%", str(leg))
        )
    source += CAMEL_COLOR_SRC + halves(CAMEL_COLOR_SAMPLE_SRC)
    source = source.replace("BONE", f"{BONE**-2:.4f}")  # 1 / squared length of a bone
    source = source.replace("RANGE", str(2 * FIELD_RANGE))
    source = source.replace("TEXX", f"{1 / FIELD_W:.5f}").replace(
        "TEXY", f"{1 / FIELD_H:.5f}"
    )
    source += RETURN_SRC.replace("ALPHA", "alpha")
    return HEAD_SRC.replace("NAME", "camel_puppet") + bind(source, names)


# ------------------------------------------------------------- camel body ----

FIELD_W, FIELD_H = 1.5, 1.5  # camel units covered by the texture
FIELD_SIZE = 96  # texels per side
FIELD_RANGE = 0.1  # the texture stores distances from -0.1 to 0.1

# Rounded sticks (x0, y0, x1, y1, radius at each end); the camel looks to +x.
BODY = (
    (-0.23, 0.63, 0.24, 0.64, 0.115, 0.125),  # trunk
    (-0.12, 0.74, 0.08, 0.74, 0.08, 0.08),
    (-0.03, 0.75, -0.02, 0.88, 0.12, 0.05),  # hump
    (0.26, 0.66, 0.42, 0.62, 0.11, 0.075),  # neck: down, then up
    (0.42, 0.62, 0.50, 0.74, 0.075, 0.06),
    (0.50, 0.74, 0.52, 0.93, 0.06, 0.048),
    (0.51, 0.95, 0.65, 0.91, 0.05, 0.032),  # head
    (0.50, 0.98, 0.475, 1.02, 0.018, 0.010),  # ear
    (-0.33, 0.68, -0.38, 0.47, 0.018, 0.014),  # tail
)
RIDER = (
    (-0.06, 0.90, -0.02, 1.09, 0.095, 0.055),  # robe
    (0.02, 0.86, 0.11, 0.72, 0.05, 0.035),  # leg
    (-0.01, 1.19, 0.0, 1.21, 0.055, 0.05),  # head
    (0.0, 1.07, 0.16, 1.03, 0.028, 0.022),  # arm, then the pole of the lamp
    (0.14, 0.98, 0.31, 1.20, 0.012, 0.010),
    (0.31, 1.20, 0.31, 1.12, 0.008, 0.008),
    (0.31, 1.08, 0.31, 1.07, 0.034, 0.034),
)
RIDER_CLOTH = (
    (-0.10, 0.80, 0.06, 0.80, 0.055, 0.055),
    (-0.10, 0.80, -0.12, 0.62, 0.05, 0.04),
    (0.04, 0.80, 0.04, 0.62, 0.05, 0.04),
    (-0.06, 1.24, 0.03, 1.24, 0.025, 0.025),  # turban
)
CARGO = (
    (-0.17, 0.78, 0.12, 0.78, 0.10, 0.10),
    (-0.12, 0.95, 0.07, 0.95, 0.075, 0.075),
    (-0.03, 1.05, -0.02, 1.05, 0.04, 0.04),
)
CARGO_CLOTH = (
    (-0.17, 0.72, -0.14, 0.70, 0.085, 0.085),
    (0.10, 0.72, 0.12, 0.70, 0.085, 0.085),
    (-0.10, 0.95, 0.05, 0.95, 0.045, 0.045),
)


def sticks_distance(sticks, x: float, y: float) -> float:
    """Distance from (x, y) to the border of the sticks, positive inside."""
    best = -FIELD_RANGE
    for x0, y0, x1, y1, r0, r1 in sticks:
        dx, dy = x1 - x0, y1 - y0
        k = ((x - x0) * dx + (y - y0) * dy) / (dx * dx + dy * dy)
        k = min(1.0, max(0.0, k))
        best = max(best, r0 + (r1 - r0) * k - hypot(x - x0 - dx * k, y - y0 - dy * k))
    return min(best, FIELD_RANGE)


def body_texture(outline, cloth) -> list[tuple[int, int, int, int]]:
    """Distance field of a body: sharp at any zoom, unlike a picture of it."""

    def encode(sticks, x, y):
        return round((sticks_distance(sticks, x, y) / FIELD_RANGE + 1) * 127.5)

    spots = [(i + 0.5) / FIELD_SIZE for i in range(FIELD_SIZE)]
    return [
        (
            encode(outline, (u - 0.5) * FIELD_W, v * FIELD_H),
            encode(cloth, (u - 0.5) * FIELD_W, v * FIELD_H),
            0,
            255,
        )
        for v in spots
        for u in spots
    ]


# ------------------------------------------------------------------- view ----


class DuneCaravan(TT3DViewStandAlone):
    def initialize(self) -> None:
        # The 3D camera stays at the origin: light positions are then passed as is.
        self.camera.move_at(glm.vec3(0.0, 0.0, 0.0))
        self.rc.light_buffer = LightBufferPy(32)
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)

        self.desert_mat = self.add_shader(
            desert_source(), "desert", time=True, blend_mode="replace"
        )
        self.desert = TT2DUnitSquare(material_id=self.desert_mat, centered=True)
        self.rc.append_root(self.desert)

        kinds = [
            self.rc.texture_buffer.add_texture(
                FIELD_SIZE, FIELD_SIZE, body_texture(outline, cloth), False, False
            )
            for outline, cloth in (
                (BODY + RIDER + RIDER_CLOTH, RIDER_CLOTH),
                (BODY + CARGO + CARGO_CLOTH, CARGO_CLOTH),
            )
        ]
        source = camel_source()
        self.quads = []
        for i in range(CAMELS):
            slots = {f"u_slot{k}": CAMEL0 + 4 * i + k for k in range(4)}
            mat = self.add_shader(
                source, "camel_puppet", "alpha_blend", u_body=kinds[i % 2], **slots
            )
            quad = TT2DUnitSquare(material_id=mat, centered=True)
            quad.transparent = True
            self.rc.append_root(quad)
            self.quads.append(quad)

        self.camera_x = self.caravan_x = 0.0
        self.push = 0.0  # speed added by the keys
        self.zoom = self.zoom_target = 1.0
        self.ground = ridge_height(0.0)
        self.walked = 0.0
        self.facing, self.heading = 1.0, 1.0  # turned from -1 to 1, wanted side
        self.grabbed: float | None = None  # column of the last drag event
        self.time_of_day = 0
        self.palette_age = 1.0  # 0 when a change of the time of day starts, then to 1
        self.palette = self.palette_from = self.wanted_palette()
        self.disc = self.disc_from = DISCS["sunset"]
        self.camera.set_viewport_scale_mode(MODES[0])
        self.place_camera()

    def add_shader(self, src: str, entry: str, blend_mode: str, time=False, **uniforms):
        types: dict = {name: type(value) for name, value in uniforms.items()}
        if time:
            types[GLOBAL_VAR_TT_TIME] = float
        bytecode, regs = all_passes_compilation(src, entry, types)
        for name, value in uniforms.items():
            regs.set_variable(name, value)
        shader = materials.ShaderPy(
            bytecode,
            default_glyph=find_glyph_indices_py("▀"),
            time_f32_reg=regs.var_name_to_registers[GLOBAL_VAR_TT_TIME][1]
            if time
            else None,
            register_seed=regs.get_register_list(),
            ssa_json=regs.ssa_json(),
            blend_mode=blend_mode,
            glyph_policy="replace_from_shader",
        )
        return self.rc.material_buffer.add_shader(shader)

    # ---------------------------------------------------------- interaction --

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.Resize):
            # The rasterizer never fills the last row and column with 2D polygons:
            # give it one more of each, outside of what is shown.
            w, h = max(self.size.width, 3) + 1, max(self.size.height, 3) + 1
            self.rc.update_wh(w, h)
            self.camera.recalc_fov_h(w, h)
        elif isinstance(event, events.MouseDown):
            self.grabbed = event.x
            self.push = 0.0
            self.capture_mouse()
        elif isinstance(event, events.MouseUp):
            self.grabbed = None
            self.release_mouse()
        elif isinstance(event, events.MouseMove) and self.grabbed is not None:
            # The front ridge stays under the cursor.
            cells = event.x - self.grabbed
            self.camera_x -= cells * 2.0 * self.half_width() / self.rc.width
            self.grabbed = event.x
        elif isinstance(event, (events.MouseScrollUp, events.MouseScrollDown)):
            step = 1.18 if isinstance(event, events.MouseScrollUp) else 1 / 1.18
            self.zoom_target = min(ZOOM_MAX, max(ZOOM_MIN, self.zoom_target * step))
        elif isinstance(event, events.Key):
            match event.key:
                case "left" | "right":
                    # Terminals send no key release: each press is a push that fades.
                    side = 1.0 if event.key == "right" else -1.0
                    if self.push * side < 0.0:
                        self.push = 0.0
                    self.push = min(1.3, max(-1.3, self.push + side * 0.45))
                case "m":
                    mode = MODES[(MODES.index(self.scale_mode()) + 1) % len(MODES)]
                    self.camera.set_viewport_scale_mode(mode)
                    self.notify(f"Scale mode: {mode.name}", timeout=1.5)
                case "t":
                    self.time_of_day = (self.time_of_day + 1) % len(PALETTES)
                    self.palette_from, self.disc_from = self.palette, self.disc
                    self.palette_age = 0.0

    def scale_mode(self) -> ViewportScaleMode:
        return self.camera.get_viewport_scale_mode()

    def half_width(self) -> float:
        """World units between the center and the side of the screen."""
        return 1.0 / self.camera.view_matrix_2D[0][0]

    # ----------------------------------------------------------- simulation --

    def update_step(self, delta_time: float) -> None:
        dt = min(delta_time, 0.1)
        self.travel(dt)
        # Zooming keeps the caravan at the same place of the screen.
        before = self.zoom
        self.zoom += (self.zoom_target - self.zoom) * (1.0 - exp(-7.0 * dt))
        lead = (self.camera_x - self.caravan_x) * before / self.zoom
        self.camera_x = self.caravan_x + lead
        self.ground += (ridge_height(self.caravan_x) - self.ground) * min(1.0, 4 * dt)
        self.place_camera()

        if self.palette_age < 1.0:
            self.change_sky(dt)

    def wanted_palette(self) -> list[glm.vec3]:
        rows = list(PALETTES.values())[self.time_of_day]
        return [glm.vec3(color) for row in rows for color in row]

    def change_sky(self, dt: float) -> None:
        self.palette_age = min(1.0, self.palette_age + dt / 3.0)

        def ease(k: float) -> float:
            k = min(1.0, max(0.0, k))
            return k * k * (3.0 - 2.0 * k)

        k = ease(self.palette_age)
        self.palette = [
            a + (b - a) * k for a, b in zip(self.palette_from, self.wanted_palette())
        ]
        # The old disc sets behind the dunes, then the new one rises.
        setting = 1.0 - ease(self.palette_age * 2.0)
        rising = ease(self.palette_age * 2.0 - 1.0)
        new = list(DISCS.values())[self.time_of_day]
        (x, y, r), *look = new if rising > 0.0 else self.disc_from
        self.disc = ((x, DISC_DOWN + (y - DISC_DOWN) * (rising or setting), r), *look)

    def travel(self, dt: float) -> None:
        self.push *= exp(-2.2 * dt)
        if self.grabbed is None:
            self.camera_x += (DRIFT + self.push) * dt
            if abs(self.push) < 0.1:  # the camera slowly comes back to the caravan
                self.camera_x += (self.caravan_x - self.camera_x) * 0.35 * dt
        # The caravan walks at the pace of the drift, and hurries when it is late.
        half, lead = self.half_width(), self.camera_x - self.caravan_x
        late = copysign(max(0.0, abs(lead) - 0.35 * half), lead)
        speed = min(1.2, max(-1.2, DRIFT + 1.8 * late))
        if abs(speed) > 0.03:
            self.heading = copysign(1.0, speed)
        turn = self.heading - self.facing
        self.facing += copysign(min(abs(turn), 5.0 * dt), turn)
        self.caravan_x += speed * dt
        self.walked += speed * self.facing * dt
        # Left far behind by a long drag: it waits just outside of the screen.
        hidden = half + (CAMELS + 1) * SPACING / 2
        self.caravan_x = min(
            self.camera_x + hidden, max(self.camera_x - hidden, self.caravan_x)
        )

    def place_camera(self) -> None:
        self.camera.set_zoom_2D(self.zoom)
        # The feet go lower on the screen as the camels get bigger.
        scale_y = self.camera.view_matrix_2D[1][1]
        feet = 0.44 + 0.34 * min(1.0, max(0.0, log2(scale_y) / 1.85))
        self.camera.set_position_2d(
            glm.vec2(self.camera_x, self.ground + feet / scale_y)
        )

    # ------------------------------------------------------------- uniforms --

    def write(self, slot: int, values) -> None:
        """Store vec3 values, three per slot, in the order of ``ACCESSORS``."""
        values = list(values)
        while len(values) % 3:
            values.append((0.0, 0.0, 0.0))
        for i in range(0, len(values), 3):
            color, position, attenuation = (glm.vec3(v) for v in values[i : i + 3])
            self.rc.light_buffer.set_point(
                slot + i // 3, color=color, position=position, attenuation=attenuation
            )

    def before_render_step(self) -> None:
        # Smooth skies need more than the default 4 bits. A resize replaces the
        # buffer, so this is done every frame.
        self.rc.drawing_buffer.set_bit_size_front(6, 6, 6)
        self.rc.drawing_buffer.set_bit_size_back(6, 6, 6)
        self.rc.material_buffer.set_shader_time(
            self.desert_mat, self.time_since_start() % 1000.0
        )
        matrix, camera = self.camera.view_matrix_2D, self.camera.position_2d
        half_w, half_h = 1.0 / matrix[0][0], 1.0 / matrix[1][1]
        half_row = 0.5 / self.rc.height  # center of the cell to center of each half

        shared = dict(zip(COLORS, self.palette))
        shared["view"] = (half_w, half_h, half_row)
        far = self.zoom ** (1.0 - SKY_DEPTH)
        shared["sky"] = (half_w * far, half_h * far, 0.0)
        shared["disc"], shared["disc_color"], shared["disc_style"] = self.disc
        ripples = 0.5 * min(1.0, max(0.0, (self.zoom - 1.2) / 1.5))
        # The first component is spare; then the caravan, for its lamps, and the ripples.
        shared["extra"] = (0.0, self.caravan_x - camera.x, ripples)

        angles = {}
        for name, layer in LAYERS.items():
            depth = layer["depth"]
            size = self.zoom ** (1.0 - depth)  # far layers grow less with the zoom
            unit = 1.0 / (half_h * size)
            if name == "front":
                bottom = -camera.y * unit
            else:
                bottom = HORIZON + (layer["base"] - self.ground * depth) * unit
            shared[f"{name}_top"] = (bottom, layer["a1"] * unit, layer["a2"] * unit)
            angles[name] = [
                (layer[f] * half_w * size, layer[f] * camera.x * depth % tau)
                for f in ("f1", "f2")
            ]
        (f1, p1), (f2, p2) = angles.pop("front")
        # The third wave turns the faces of the front dune.
        shared["front_freq"] = (f1, f2, 2.6 * half_w)
        shared["front_phase"] = (p1, p2, 2.6 * camera.x % tau)
        for i, wave in enumerate(("1", "2")):
            shared["freq" + wave] = [angles[name][i][0] for name in angles]
            shared["phase" + wave] = [angles[name][i][1] for name in angles]
        self.write(0, (shared[name] for name in SHARED))

        # The desert always covers the screen, whatever the camera does.
        self.desert.set_local_transform(
            glm.translate(glm.vec3(camera.x, camera.y, 0.5))
            * glm.scale(glm.vec3(3.0 * half_w, 3.0 * half_h, 1.0))
        )
        texel = min(0.19, 2.0 * half_row * half_h / CAMEL)
        for i in range(CAMELS):
            self.pose_camel(i, camera, texel)

    def pose_camel(self, i: int, camera: glm.vec2, texel: float) -> None:
        x = self.caravan_x + ((CAMELS - 1) / 2 - i) * SPACING
        slot = CAMEL0 + 4 * i
        # A turning puppet gets thin, but never flat: the shader divides by this.
        facing = copysign(max(0.12, abs(self.facing)), self.facing)
        walk = self.walked / (CAMEL * STRIDE) + i * 0.37
        y = ridge_height(x) + CAMEL * 0.012 * sin(2 * tau * walk)
        reach = 0.22 * CAMEL
        slope = (ridge_height(x + reach) - ridge_height(x - reach)) / (2 * reach)
        lean = atan(0.65 * slope) * facing
        c, s = cos(lean), sin(lean)
        # Lean around the hips and not the ground: the head stays inside of the quad.
        shift_x, shift_y = HIP_Y * s, HIP_Y * (1.0 - c)

        joints = []
        for hip, phase in LEGS:
            step = (walk + phase) % 1.0
            # Foot down: it moves back exactly as fast as the body moves forward,
            # so it stays on one spot of the ridge. Then it swings to the front.
            along, lift = STRIDE * (STANCE / 2 - step), 0.0
            if step > STANCE:
                swing = (step - STANCE) / (1.0 - STANCE)
                ease = swing * swing * (3.0 - 2.0 * swing)
                along, lift = STRIDE * STANCE * (ease - 0.5), 0.10 * sin(pi * swing)
            fx = HIPS[hip] + along
            fy = (ridge_height(x + facing * CAMEL * fx) - y) / CAMEL + lift + 0.02
            fx, fy = fx - shift_x, fy - shift_y
            foot = (c * fx + s * fy, c * fy - s * fx)  # in the leaning body
            # Two bones: the knee is off the middle of the line from hip to foot.
            dx, dy = foot[0] - HIPS[hip], foot[1] - HIP_Y
            span = hypot(dx, dy)
            bend = sqrt(max(0.0, BONE * BONE - span * span / 4)) / span
            bend = min(bend, 0.35) * (1.0 if hip else -1.0)
            knee = (HIPS[hip] + dx / 2 - dy * bend, HIP_Y + dy / 2 + dx * bend)
            joints += [(*knee, 0.0), (*foot, 0.0)]

        # Rim light needs room: at low zoom it would lighten the whole silhouette.
        rim = min(0.85, 0.03 / texel)
        lamp = 2.0 * self.palette[COLORS.index("night")].y * (1 - i % 2)
        place = (
            x + CAMEL * facing * shift_x - camera.x,
            y + CAMEL * shift_y - camera.y,
            1.0 / (CAMEL * facing),
        )
        self.write(
            slot, (place, (c, s, 1.0 / CAMEL), (1.0 / texel, rim, lamp), *joints)
        )
        # Quads touch but never overlap: only one transparent surface per cell.
        self.quads[i].set_local_transform(
            glm.translate(glm.vec3(x, y + 0.3 * CAMEL, 0.1))
            * glm.scale(glm.vec3(SPACING, 2.4 * CAMEL, 1.0))
        )

    def post_render_step(self) -> None:
        pass


class DuneCaravanApp(App):
    TITLE = "tt3de dune caravan"
    SUB_TITLE = "←/→ travel · wheel zoom · m mode · t sky"

    def compose(self) -> ComposeResult:
        yield Header()
        yield DuneCaravan()


if __name__ == "__main__":
    app = DuneCaravanApp()
    app._disable_tooltips = True
    app.run()
