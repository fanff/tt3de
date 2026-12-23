# -*- coding: utf-8 -*-
"""Clockwork: a train of meshing gears, a pendulum and a dial that tells the time.

- **scroll**: speed the mechanism up, or slow it down; past zero it runs backwards;
- **click**: stop it, or let it go again from where it was;
- **r**: back to real time, the hands wind to the current hour.

Everything follows one number, the ``clock`` (in seconds): the train advances by
one tooth per second, and the hands read the same clock. Each gear is placed and
phased from its parent only, so a tooth always meets a gap.

The nodes (``TT2DPolygon`` discs and strips) say which cells a part covers, and
carry its rotation. The outline inside those cells is cut by a TTSL shader, at two
samples per cell (``▀``): the engine rounds 2D vertices to whole cells, which would
make teeth made of triangles wobble as they turn.

Run:
    uv run python demos/2d/clockwork.py
"""

from collections import Counter
from datetime import datetime
from math import cos, exp, pi, radians, sin
from re import compile as compile_re

from pyglm import glm
from textual import events
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.glm_camera import ViewportScaleMode
from tt3de.points import Point2D, Point3D
from tt3de.prefab3d import Prefab3D
from tt3de.textual_standalone import TT3DViewStandAlone
from tt3de.tt3de import find_glyph_indices_py, materials  # type: ignore[reportMissingImports]
from tt3de.tt_2dnodes import TT2DNode, TT2DPolygon
from tt3de.ttsl.compiler import all_passes_compilation

MODULE = 0.05  # pitch diameter / teeth: two gears mesh only if they share it
RECESS = "0.045, 0.05, 0.065"  # color of the plate under the gears
BRASS, COPPER, STEEL = (0.95, 0.70, 0.28), (0.90, 0.47, 0.27), (0.68, 0.76, 0.86)
# (teeth, spokes, tint, parent, direction from the parent in degrees). A gear and its
# parent are always drawn in different passes (see ``initialize``).
TRAIN = (
    (24, False, BRASS, None, 0),  # the wheel that carries the dial
    (12, True, STEEL, 0, 200),
    (16, True, BRASS, 1, 205),
    (8, False, STEEL, 2, 145),
    (12, True, STEEL, 0, 150),
    (16, True, COPPER, 4, 185),
    (8, False, STEEL, 0, 295),
)
DIAL_HUB = glm.vec2(0.79, 0.117)
DIAL_EDGE = 0.515  # between the bezel and the teeth of the wheel
PIVOT, ROD, BOB, SWING = glm.vec2(-0.69, 0.88), 1.36, 0.13, 0.14
HANDS = ((0.24, 0.022), (0.37, 0.015), (0.40, 0.007))  # hour, minute, second
FRAME = glm.vec2(1.47, 1.0)  # half size of the area that must stay visible

SPEEDS = (0.0, 0.5, 1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 60.0)
REAL_TIME = SPEEDS.index(1.0)
HALF_DAY = 43200.0
FPS = 24


def time_of_day() -> float:
    """Local time, in seconds since midnight."""
    now = datetime.now()
    return now.hour * 3600 + now.minute * 60 + now.second + now.microsecond / 1e6


def layout() -> list[glm.vec2]:
    """Hub of every gear: two meshing pitch circles touch."""
    hubs: list[glm.vec2] = []
    for teeth, _, _, parent, direction in TRAIN:
        if parent is None:
            hubs.append(DIAL_HUB)
            continue
        distance = (teeth + TRAIN[parent][0]) * MODULE / 2
        a = radians(direction)
        hubs.append(hubs[parent] + distance * glm.vec2(cos(a), sin(a)))
    return hubs


def train_angles(teeth_moved: float) -> list[float]:
    """Rotation of every gear once the train has advanced by ``teeth_moved``.

    The ratio alone is not enough: along the line of the two hubs, the child must
    show the middle of a gap where the parent shows the middle of a tooth.
    """
    angles: list[float] = []
    for teeth, _, _, parent, direction in TRAIN:
        if parent is None:
            angles.append(-2 * pi * teeth_moved / teeth)
            continue
        a = radians(direction)
        ratio = TRAIN[parent][0] / teeth
        angles.append(a + pi - pi / teeth + (a - angles[parent]) * ratio)
    return angles


def disc(sides: int = 25) -> tuple[list, list]:
    """Unit disc: a fan around the origin, then a second one around a point of the rim.

    The rasterizer sometimes leaves a hole of one cell along the edge between two
    triangles. The two fans have no edge in common inside the disc (the number of
    sides must be odd for that), so each one fills the holes of the other.
    """
    turn = [2 * pi * k / sides for k in range(sides)]
    points = [Point3D(0, 0, 0)] + [Point3D(cos(a), sin(a), 0) for a in turn]
    fan = [(0, k + 1, (k + 1) % sides + 1) for k in range(sides)]
    return points, fan + [(1, k, k + 1) for k in range(2, sides)]


def strip() -> tuple[list, list]:
    """Strip of half width 1 along +y, from the origin to 1."""
    corners = [Point3D(-1, 0, 0), Point3D(1, 0, 0), Point3D(1, 1, 0), Point3D(-1, 1, 0)]
    return corners, [(0, 1, 2), (0, 2, 3)]


# --- Shaders ------------------------------------------------------------------
# The engine can change only its own uniforms once a material exists, so they carry
# the moving values here:
#   tt_Resolution  half size of the view, in scene units
#   tt_Near        a quarter of the height of a cell, in scene units
#   tt_Time        angle of the part
#   tt_Far         motion blur of the teeth, in teeth per frame
# ``@`` is the half of the cell: 0 is the upper one, 1 the lower one.


def halves(body: str) -> str:
    upper = body.replace("@", "0").replace("SIDE", "+")
    return upper + body.replace("@", "1").replace("SIDE", "-")


def share_constants(source: str) -> str:
    """Declare the numbers used often only once.

    A shader has 255 float registers, and each literal takes one per use.
    """
    head, _, body = source.partition("\n")
    number = compile_re(r"(?<![\w.])\d+\.\d+")
    uses = Counter(number.findall(body))
    names = {value: f"n{i}_" for i, value in enumerate(uses) if uses[value] > 2}
    body = number.sub(lambda m: names.get(m[0], m[0]), body)
    lines = [f"    {name}: float = {value}" for value, name in names.items()]
    return "\n".join([head, *lines, body])


HEAD = """def shade(tt_FragPos: vec2) -> tuple[vec4, vec4, int]:
    aa: float = tt_Near * 2.0
    at: vec2 = vec2(tt_FragPos.x * tt_Resolution.x, tt_FragPos.y * tt_Resolution.y)
"""
OPAQUE = """
    return (vec4(rgb0.x, rgb0.y, rgb0.z, 1.0), vec4(rgb1.x, rgb1.y, rgb1.z, 1.0), 0)
"""
SEE_THROUGH = """
    return (vec4(rgb0.x, rgb0.y, rgb0.z, c0), vec4(rgb1.x, rgb1.y, rgb1.z, c1), 0)
"""


def plate_source(hubs: list[glm.vec2]) -> str:
    """Striped plate, with a dark flat recess under every gear."""
    source = HEAD + "    lit: float = 1.0\n"
    for (teeth, *_), hub in zip(TRAIN, hubs):
        radius = (teeth / 2 + 1) * MODULE
        source += f"""
    lit = lit * clamp((length(at - vec2({hub.x:.4f}, {hub.y:.4f})) - {radius:.4f}) * 6.0 - 0.15, 0.0, 1.0)
"""
    source += halves(
        """
    s@: float = fract(dot(at SIDE vec2(0.0, tt_Near), vec2(2.2, 1.3)))
    rgb@: vec3 = vec3(RECESS) + vec3(0.10, 0.14, 0.19) * (lit * (0.45 + 0.8 * s@ * s@))
"""
    )
    return source.replace("RECESS", RECESS) + OPAQUE


# Metal turned on a lathe: rings, and a sheen that stays put while the gear turns.
METAL = """
    p: vec2 = at - u_hub
    r: float = length(p) + 0.0001
    n: float = dot(p, vec2(0.5, -0.866)) / r
    metal: vec3 = u_tint * (0.42 + 0.55 * n * n * n * n + 0.06 * sin(r * 90.0))
"""
# Every tooth count is a multiple of 4: seen from the gear, all the eighths of a turn
# are alike, so the angle is measured from the nearest axis, with a short arctangent.
TEETH = """
    f@: vec2 = abs(vec2(dot(p SIDE half, ux), dot(p SIDE half, uy)))
    r@: float = length(f@)
    hi@: float = max(f@.x, f@.y)
    lo@: float = dot(f@, vec2(1.0, 1.0)) - hi@
    k@: float = lo@ / hi@
    kk@: float = k@ * k@
    # Distance to the flank of the nearest tooth, whose sides lean like a real one's.
    c@: float = u_flank - r@ * 0.364 - abs(fract(k@ * (0.99921 - kk@ * (0.32118 - kk@ * (0.14626 - kk@ * 0.03899))) * u_teeth + 0.5) - 0.5) * r@ / u_teeth
    c@ = max(clamp(0.5 + c@ / blur, 0.0, 1.0), clamp(0.5 + (u_root - r@) / aa, 0.0, 1.0)) * clamp(0.5 + (u_tip - r@) / aa, 0.0, 1.0)
"""
SPOKES = """
    c@ = c@ - clamp(0.5 + (lo@ - 0.03) / blur, 0.0, 1.0) * clamp(0.5 - max(0.09 - r@, r@ - u_open) / aa, 0.0, 1.0)
"""
JEWEL = """
    m@: vec3 = worn + (vec3(0.85, 0.10, 0.22) - worn) * clamp(0.5 + (0.042 - r@) / aa, 0.0, 1.0)
"""
ON_PLATE = "    rgb@: vec3 = vec3(RECESS) + (m@ - vec3(RECESS)) * c@\n"
ALONE = "    rgb@: vec3 = m@\n"


def gear_source(spokes: bool, see_through: bool) -> str:
    turned = """
    ux: vec2 = vec2(sin(tt_Time + 1.5707963), sin(tt_Time))
    uy: vec2 = vec2(-ux.y, ux.x)
    half: vec2 = vec2(0.0, tt_Near)
    blur: float = aa + tt_Far * r / u_teeth
    # The teeth are darker than the body.
    worn: vec3 = metal * (0.72 + 0.28 * clamp((u_root - r) * 40.0 + 0.6, 0.0, 1.0))
"""
    each = TEETH + (SPOKES if spokes else "") + JEWEL
    each += ALONE if see_through else ON_PLATE
    source = HEAD + METAL + turned + halves(each)
    source += SEE_THROUGH if see_through else OPAQUE
    return source.replace("RECESS", RECESS)


# Outside its bezel the dial shows the wheel under it, so its edge stays smooth.
DIAL = """
    f@: vec2 = abs(p SIDE vec2(0.0, tt_Near))
    r@: float = length(f@)
    # Distance to the quarter marks, then to the other hours: a quarter of a turn is enough.
    quarter@: float = max(-max(-f@.x, -f@.y) - 0.017, 0.33 - r@)
    hour@: float = -max(-abs(dot(f@, vec2(0.5, -0.8660254))), -abs(dot(f@, vec2(0.8660254, -0.5))))
    hour@ = max(hour@ - 0.013, 0.36 - r@)
    ink@: float = clamp(0.5 + max(-max(r@ - 0.43, quarter@), -max(r@ - 0.43, hour@)) / aa, 0.0, 1.0)
    rgb@: vec3 = vec3(0.95, 0.92, 0.82) * ((0.8 + 0.2 * clamp((0.47 - r@) * 9.0, 0.0, 1.0)) * (1.0 - 0.88 * ink@))
    rgb@ = rgb@ + (bezel - rgb@) * clamp(0.5 + (r@ - 0.455) / aa, 0.0, 1.0)
    rgb@ = rgb@ + (metal - rgb@) * clamp(0.5 + (r@ - 0.485) / aa, 0.0, 1.0)
"""


def dial_source() -> str:
    bezel = "    bezel: vec3 = u_tint * (0.5 + 0.5 * n * n)\n"
    return HEAD + METAL + bezel + halves(DIAL) + OPAQUE


def hands_source() -> str:
    """The three hands and their cap.

    A single see-through node is shaded per cell. So every hand draws all of them,
    and it does not matter which one wins where they cross.
    """
    source = HEAD
    for i, angle in enumerate(("tt_Time", "tt_DeltaTime", "tt_Far")):
        source += f"""
    d{i}: vec2 = vec2(sin({angle}), sin({angle} + 1.5707963))
    e{i}: vec2 = vec2(d{i}.y, -d{i}.x)
"""
    body = f"    p@: vec2 = vec2(at.x - {DIAL_HUB.x:.4f}, at.y SIDE tt_Near - {DIAL_HUB.y:.4f})\n"
    for i, (length, width) in enumerate(HANDS):
        body += f"""
    u{i}@: float = dot(p@, d{i})
    v{i}@: float = max(abs(dot(p@, e{i})) - {width}, max(u{i}@ - {length}, -0.08 - u{i}@))
"""
    body += """
    dark@: float = clamp(0.5 + max(-v0@, -v1@) / aa, 0.0, 1.0)
    red@: float = clamp(0.5 - v2@ / aa, 0.0, 1.0)
    cap@: float = clamp(0.5 + (0.034 - length(p@)) / aa, 0.0, 1.0)
    keep@: float = dark@ * (1.0 - red@)
    c@: float = keep@ + red@
    rgb@: vec3 = (vec3(0.05, 0.09, 0.22) * keep@ + vec3(0.85, 0.10, 0.08) * red@) / max(c@, 0.001)
    rgb@ = rgb@ + (vec3(0.95, 0.72, 0.30) - rgb@) * cap@
    c@ = max(c@, cap@)
"""
    return source + halves(body) + SEE_THROUGH


def pendulum_source() -> str:
    body = f"""
    p@: vec2 = vec2(at.x - ({PIVOT.x:.4f}), at.y SIDE tt_Near - {PIVOT.y:.4f})
    u@: float = dot(p@, d)
    e@: vec2 = p@ - d * {ROD}
    r@: float = length(e@)
    bob@: float = clamp(0.5 + ({BOB} - r@) / aa, 0.0, 1.0)
    v@: float = max(abs(dot(p@, vec2(d.y, -d.x))) - 0.013, max(u@ - {ROD}, -u@))
    c@: float = max(bob@, clamp(0.5 - v@ / aa, 0.0, 1.0))
    c@ = max(c@, clamp(0.5 + (0.035 - length(p@)) / aa, 0.0, 1.0))
    # A polished lens: bright towards the light, with a darker edge.
    shine@: float = 0.62 + 2.6 * (e@.y - e@.x) + 0.12 * sin(r@ * 95.0)
    gold@: vec3 = vec3(1.0, 0.78, 0.36) * (shine@ * (0.45 + 0.55 * clamp(({BOB} - r@) * 40.0, 0.0, 1.0)))
    rgb@: vec3 = vec3(0.78, 0.82, 0.88)
    rgb@ = rgb@ + (gold@ - rgb@) * bob@
"""
    swing = "    d: vec2 = vec2(sin(tt_Time), -sin(tt_Time + 1.5707963))\n"
    return HEAD + swing + halves(body) + SEE_THROUGH


class Clockwork(TT3DViewStandAlone):
    def initialize(self) -> None:
        self.camera.set_viewport_scale_mode(ViewportScaleMode.FIT)
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        self.shader_ids: list[int] = []
        # (node, half width, length or None for a disc): sized in ``fit``.
        self.shapes: list[tuple[TT2DPolygon, float, float | None]] = []
        hubs = layout()
        # The plate is a 3D square, as 2D polygons never reach the last row and column.
        backdrop = Prefab3D.unitary_square()
        backdrop.material_id = self.add_shader(plate_source(hubs))
        self.camera.move_at(glm.vec3(0, 0, 0))
        self.camera.set_projectioninfo(dist_min=0.1, dist_max=100.0)
        backdrop.local_transform = glm.translate(glm.vec3(-500, -500, 50)) * glm.scale(
            glm.vec3(1000, 1000, 1)
        )
        self.rc.append_root(backdrop)

        # One opaque and one transparent node are shaded per cell. Neighbours share
        # cells where they mesh, so the train alternates: a gear on the plate (it
        # draws the plate between its teeth), then a see-through one over it.
        root = TT2DNode()
        self.gears: list[tuple[TT2DPolygon, int]] = []
        see_through: list[bool] = []
        for i, (teeth, spokes, tint, parent, _) in enumerate(TRAIN):
            over = parent is not None and not see_through[parent]
            see_through.append(over)
            pitch = teeth * MODULE / 2
            uniforms = {
                "u_hub": hubs[i],
                "u_teeth": teeth / (2 * pi),
                "u_tint": glm.vec3(*tint),
                # Half thickness of a tooth at the center of the gear, if its flanks
                # went on: 0.74 modules on the pitch circle, which leaves some play.
                "u_flank": 0.74 * MODULE + 0.364 * pitch,
                "u_tip": pitch + 0.92 * MODULE,
                "u_root": pitch - 1.08 * MODULE,
            }
            if spokes:
                uniforms["u_open"] = pitch - 2.1 * MODULE
            mat = self.add_shader(gear_source(spokes, over), over, **uniforms)
            # Nearer than the opaque discs, whose margin covers part of its cells.
            depth = 0.45 if over else 0.5
            node = self.add(root, disc(), mat, hubs[i], depth, over)
            self.shapes.append((node, pitch + MODULE, None))
            self.gears.append((node, mat))

        # The dial and its three hands.
        tint = glm.vec3(*BRASS)
        mat = self.add_shader(dial_source(), u_hub=DIAL_HUB, u_tint=tint)
        self.dial = TT2DNode(transform=glm.translate(glm.vec3(DIAL_HUB, 0.0)))
        root.add_child(self.dial)
        face = self.add(self.dial, disc(), mat, glm.vec2(0), 0.4, False)
        face.scale = glm.vec2(DIAL_EDGE)
        self.hands_mat = self.add_shader(hands_source(), True)
        self.hands = []
        for length, half_width in HANDS:
            hand = self.add(self.dial, strip(), self.hands_mat, glm.vec2(0), 0.2, True)
            self.shapes.append((hand, half_width, length))
            self.hands.append(hand)

        # The pendulum: turning the arm moves the rod and the bob it carries.
        self.arm = TT2DNode(transform=glm.translate(glm.vec3(PIVOT, 0.0)))
        root.add_child(self.arm)
        self.pendulum_mat = self.add_shader(pendulum_source(), True)
        rod = self.add(self.arm, strip(), self.pendulum_mat, glm.vec2(0), 0.3, True)
        rod.rotation = pi
        self.shapes.append((rod, 0.035, ROD))
        bob_at = glm.vec2(0, -ROD)
        bob = self.add(self.arm, disc(), self.pendulum_mat, bob_at, 0.3, True)
        self.shapes.append((bob, BOB, None))
        self.rc.append_root(root)

        self.base = time_of_day()  # runs at ``speed``
        self.lag = 0.0  # what is left to wind after a reset; shown = base + lag
        self.level, self.running = REAL_TIME, True
        self.speed = 1.0
        self.phase = self.base % 2.0  # of the pendulum, one swing per unit
        self.last_time = 0.0
        self.fit()

    # --- Building ---------------------------------------------------------------
    def add(self, parent, mesh, mat, position, depth, see_through) -> TT2DPolygon:
        points, triangles = mesh
        blank = (Point2D(0, 0),) * 3  # the shaders use tt_FragPos: UVs are not needed
        node = TT2DPolygon(
            point_list=points,
            triangles=triangles,
            uvmap=[blank] * len(triangles),
            material_id=mat,
        )
        node.transparent = see_through
        node.position = glm.vec3(position, depth)
        parent.add_child(node)
        return node

    def add_shader(self, source: str, see_through: bool = False, **uniforms) -> int:
        types = {name: type(value) for name, value in uniforms.items()}
        engine = {
            "tt_Time": float,
            "tt_DeltaTime": float,
            "tt_Near": float,
            "tt_Far": float,
            "tt_Resolution": glm.vec2,
        }
        engine = {name: ty for name, ty in engine.items() if name in source}
        bytecode, regs = all_passes_compilation(
            share_constants(source), "shade", {**engine, **types}
        )
        for name, value in uniforms.items():
            regs.set_variable(name, value)

        def register(name: str) -> int | None:
            return regs.var_name_to_registers[name][1] if name in engine else None

        shader = materials.ShaderPy(
            bytecode,
            default_glyph=find_glyph_indices_py("▀"),
            time_f32_reg=register("tt_Time"),
            delta_time_f32_reg=register("tt_DeltaTime"),
            near_f32_reg=register("tt_Near"),
            far_f32_reg=register("tt_Far"),
            resolution_v2_reg=register("tt_Resolution"),
            register_seed=regs.get_register_list(),
            ssa_json=regs.ssa_json(),
            blend_mode="alpha_blend" if see_through else "replace",
            glyph_policy="replace_from_shader" if see_through else "preserve_existing",
        )
        self.shader_ids.append(self.rc.material_buffer.add_shader(shader))
        return self.shader_ids[-1]

    def fit(self) -> None:
        """Zoom so that the whole mechanism is visible, and size the parts to the cells."""
        camera = self.camera
        camera.set_zoom_2D(1.0)
        # Half size of the view in scene units, for a zoom of 1.
        view = glm.vec2(1 / camera.view_matrix_2D[0].x, 1 / camera.view_matrix_2D[1].y)
        zoom = min(view.x / FRAME.x, view.y / FRAME.y)
        camera.set_zoom_2D(zoom)
        view /= zoom
        cell = 2 * view.y / max(camera.screen_height, 1)
        for shader_id in self.shader_ids:
            self.rc.material_buffer.set_shader_resolution(shader_id, view.x, view.y)
            self.rc.material_buffer.set_shader_near(shader_id, cell / 4)
        # Vertices are rounded to cells: a margin keeps every cell the outline touches.
        margin = 1.3 * cell
        for node, half_width, length in self.shapes:
            tall = half_width * 1.02 if length is None else length
            node.scale = glm.vec2(half_width + margin, tall + margin)

    # --- Running ----------------------------------------------------------------
    @property
    def clock(self) -> float:
        """Seconds since midnight, as shown by the hands."""
        return self.base + self.lag

    def reset(self) -> None:
        """Run at real time again, and wind the hands to it the shortest way."""
        shown, self.base = self.clock, time_of_day()
        self.lag = (shown - self.base + HALF_DAY / 2) % HALF_DAY - HALF_DAY / 2
        self.level, self.running, self.speed = REAL_TIME, True, 1.0

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.Resize):
            self.fit()
        elif isinstance(event, (events.MouseScrollUp, events.MouseScrollDown)):
            step = 1 if isinstance(event, events.MouseScrollUp) else -1
            top = len(SPEEDS) - 1
            self.level = max(-top, min(top, self.level + step))
        elif isinstance(event, events.MouseDown):
            self.running = not self.running
        elif isinstance(event, events.Key) and event.key == "r":
            self.reset()

    def update_step(self, delta_time: float) -> None:
        now = self.time_since_start()
        dt, self.last_time = max(0.0, now - self.last_time), now

        # The wheels have some inertia: the speed eases to the one asked for.
        wanted = SPEEDS[abs(self.level)] * (1 if self.level > 0 else -1)
        wanted = wanted if self.running else 0.0
        self.speed += (wanted - self.speed) * (1.0 - exp(-7.0 * dt))
        if abs(wanted - self.speed) < 0.01:
            self.speed = wanted
        self.base += self.speed * dt
        self.lag *= exp(-4.0 * dt)
        if abs(self.lag) < 0.02:
            self.lag = 0.0
        self.swing(dt)
        self.pose(self.speed - 4.0 * self.lag)

    def swing(self, dt: float) -> None:
        """Advance the pendulum: one swing per second, and at most three."""
        rate = max(-3.0, min(3.0, self.speed))
        self.phase += rate * dt
        if self.speed == 1.0:  # drift back in step with the ticks
            late = (self.base - self.phase + 1.0) % 2.0 - 1.0
            self.phase += late * (1.0 - exp(-dt))
        self.phase %= 2.0

    def pose(self, rate: float) -> None:
        """Turn every part to the current clock; ``rate`` is its speed right now."""
        # At low speed the train ticks: it moves, then waits for the next second.
        clock = self.clock
        part = min(1.0, (clock % 1.0) / 0.6)
        tick = clock // 1.0 + part * part * (3.0 - 2.0 * part)
        smooth = max(0.0, min(1.0, (abs(rate) - 2.0) / 2.0))
        clock = tick + (clock - tick) * smooth

        buffer = self.rc.material_buffer
        blur = min(4.0, max(0.0, abs(rate) / FPS - 0.1))
        for (node, mat), angle in zip(self.gears, train_angles(clock)):
            node.rotation = angle
            buffer.set_shader_time(mat, angle % (2 * pi))
            buffer.set_shader_far(mat, blur)

        hour, minute, second = (
            2 * pi * (clock % period) / period for period in (HALF_DAY, 3600.0, 60.0)
        )
        for hand, angle in zip(self.hands, (hour, minute, second)):
            hand.rotation = -angle  # clockwise
        buffer.set_shader_time(self.hands_mat, hour)
        buffer.set_shader_delta_time(self.hands_mat, minute)
        buffer.set_shader_far(self.hands_mat, second)

        lean = SWING * sin(pi * self.phase)
        self.arm.rotation = lean
        buffer.set_shader_time(self.pendulum_mat, lean)

    def before_render_step(self) -> None:
        # 5 bits per channel: smoother metal than the default 4.
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(5, 5, 5)
        self.rc.drawing_buffer.set_bit_size_back(5, 5, 5)

    def post_render_step(self) -> None:
        pass


class ClockworkApp(App):
    TITLE = "tt3de clockwork"
    SUB_TITLE = "scroll: speed · click: stop / go · r: real time"

    def compose(self) -> ComposeResult:
        yield Header()
        yield Clockwork()


if __name__ == "__main__":
    app = ClockworkApp()
    app._disable_tooltips = True
    app.run()
