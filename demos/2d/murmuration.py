# -*- coding: utf-8 -*-
"""Murmuration: a flock of starlings folding over the hills at dusk.

- **move the mouse**: the flock is drawn to the cursor; leave it still for a few
  seconds and the birds go back to roaming;
- **click**: a hawk dives at the cursor, the flock bursts open and reforms;
- **scroll**: more or fewer birds (50 to 250).

Every bird is one ``TT2DPoints`` glyph drawn over the sky in the transparent
pass, and its glyph follows its heading (``set_material_id``). Nothing scripts
the shape of the flock: it comes out of three rules between neighbours (keep
apart, stay close, fly the same way), computed in plain Python in ``update_step``.
The sky is one TTSL shader with two samples per cell (``▀``). No asset.

Run:
    uv run python demos/2d/murmuration.py
"""

from math import atan2, ceil, cos, exp, pi, sin, sqrt

from pyglm import glm
from textual import events
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.glm_camera import ViewportScaleMode
from tt3de.points import Point2D, Point3D
from tt3de.textual_standalone import TT3DViewStandAlone
from tt3de.tt3de import find_glyph_indices_py, materials  # type: ignore[reportMissingImports]
from tt3de.tt_2dnodes import TT2DLines, TT2DNode, TT2DPoints, TT2DUnitSquare
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

MIN_BIRDS, START_BIRDS, MAX_BIRDS, SCROLL_STEP = 50, 150, 250, 10
GOLDEN = 0.618034  # golden-ratio steps spread values evenly, without a random state

# Distances are in world units: the view is 2 units high, whatever its size.
SIGHT = 0.12  # birds closer than this fly together; also the size of a grid bucket
SPACE = 0.095  # birds closer than this push each other away
APART, TOGETHER, ALIGN = 14.0, 2.5, 0.7  # strength of the three rules, per neighbour
GATHER = 1.25  # pull that brings back the birds left alone
WIND = 0.55  # slow winds, different from place to place, that fold the flock
WALL = 20.0  # push back into the view, per unit past the margin
SLOW, CRUISE, FAST, PANIC = 0.45, 0.75, 1.05, 1.9  # speeds
MAX_STEP = 0.06  # longest simulated step, in seconds: the rules stay stable below it
MAX_STEPS = 2  # a slow terminal gets a slower flock rather than an ever longer frame

CURSOR_REST = 5.0  # seconds without a move before the flock forgets the cursor
DIVE, CLIMB = 0.55, 0.9  # seconds for the hawk to reach its target, then to leave
FEAR = 0.5  # how far from the hawk the birds flee

HEADINGS = ">/^\\</v\\"  # one glyph per 45 degrees, counterclockwise from the right
# Near birds are almost black, far ones take some of the sky: the flock gets depth.
TINTS = [(4, 3, 10), (16, 11, 24), (34, 24, 42)]
HIDDEN = glm.translate(glm.vec3(0.0, 99.0, 0.0))


def two_samples(body: str) -> str:
    """Repeat shader lines for the upper then the lower half of the cell."""
    return body.replace("@", "0") + body.replace("@", "1")


SKY_SRC = (
    """
def sky(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    one: float = 1.0
    zero: float = 0.0
    # What depends on x alone is the same for both samples: computed once, as a
    # shader has few registers. x is in view heights, so the sun stays round.
    x: float = (tt_TexCoord0.x - 0.5) * tt_Resolution.x / (tt_Resolution.y * 1.8)
    drift: float = tt_Time * 0.02
    bend: float = 1.6 * sin(x * 2.6 + drift)
    patch: float = x * 3.1 + drift
    far: float = 0.15 + 0.03 * sin(x * 4.3 + 2.0) + 0.012 * sin(x * 11.0)
    near: float = 0.085 + 0.028 * sin(x * 3.1) + 0.01 * sin(x * 13.0)
    low: vec3 = vec3(1.0, 0.56, 0.22)
    mid: vec3 = vec3(0.68, 0.36, 0.46)
    high: vec3 = vec3(0.18, 0.29, 0.60)
"""
    + two_samples(
        """
    y@: float = tt_TexCoord@.y
    a@: float = clamp((y@ - 0.08) * 2.6, zero, one)
    b@: float = clamp((y@ - 0.4) * 1.7, zero, one)
    sun@: vec2 = vec2(x + 0.36, y@ - 0.2)
    d@: float = dot(sun@, sun@)
    # Long thin clouds, lit from below, fading out in the upper sky.
    c@: float = max(sin(y@ * 46.0 + bend) * sin(patch - y@ * 9.0) - 0.25, zero) * (one - b@)
    rgb@: vec3 = (low + (mid - low) * a@) * (one - b@) + high * b@ + vec3(0.3, 0.13, 0.07) * c@
    rgb@ = rgb@ + vec3(0.42, 0.26, 0.08) * (one / (one + d@ * 22.0))
    if d@ < 0.0056:
        rgb@ = vec3(1.0, 0.9, 0.62)
    if y@ < far:
        rgb@ = vec3(0.42, 0.22, 0.27)
    if y@ < near:
        rgb@ = vec3(0.13, 0.08, 0.15)
"""
    )
    + """
    return (vec4(rgb0.x, rgb0.y, rgb0.z, 1.0), vec4(rgb1.x, rgb1.y, rgb1.z, 1.0), 0)
"""
)


class Murmuration(TT3DViewStandAlone):
    def __init__(self) -> None:
        # One node per bird: far more than the default 64 transforms.
        super().__init__(transform_buffer_size=320, geometry_buffer_size=320)

    def initialize(self) -> None:
        self.camera.set_viewport_scale_mode(ViewportScaleMode.FIT)
        self.camera.set_zoom_2D(1.0)
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        self.root2d = TT2DNode()

        self.sky = TT2DUnitSquare(material_id=self.add_sky_shader(), centered=True)
        # A 2D polygon never fills the last column and the last row of the view, but a
        # line does: this one follows both edges with the same shader.
        self.sky.add_child(
            TT2DLines(
                point_list=[
                    Point3D(0.5, 0.5, 0.0),
                    Point3D(0.5, -0.5, 0.0),
                    Point3D(-0.5, -0.5, 0.0),
                ],
                segment_uv=[
                    (Point2D(1.0, 1.0), Point2D(1.0, 0.0)),
                    (Point2D(1.0, 0.0), Point2D(0.0, 0.0)),
                ],
                material_id=self.sky_shader,
            )
        )
        self.root2d.add_child(self.sky)

        self.bird_mats = [
            [self.glyph_material(glyph, tint) for glyph in HEADINGS] for tint in TINTS
        ]
        self.birds = [
            self.add_point(self.bird_mats[i % len(TINTS)][0], depth=0.3)
            for i in range(MAX_BIRDS)
        ]
        # The hawk is five cells wide, pale as it catches the last light.
        self.hawk = [
            self.add_point(self.glyph_material(glyph, (255, 236, 190)), depth=0.1)
            for glyph in "\\_V_/"
        ]
        self.rc.append_root(self.root2d)

        # State of the flock, one entry per bird; only the first ``count`` fly.
        self.count = START_BIRDS
        self.px, self.py = [0.0] * MAX_BIRDS, [0.0] * MAX_BIRDS
        self.vx, self.vy = [0.0] * MAX_BIRDS, [0.0] * MAX_BIRDS
        for i in range(self.count):  # a loose disc, all flying the same way
            r, angle = 0.6 * sqrt((i + 0.5) / self.count), i * 2.4
            self.px[i], self.py[i] = r * cos(angle), 0.15 + r * sin(angle)
            self.vx[i] = CRUISE

        self.clock = 0.0  # simulated seconds
        self.cursor = (0.0, 0.0)
        self.cursor_until = 0.0  # the cursor attracts until this moment
        self.dive: tuple[float, float, float, float] | None = None
        self.last_dive = -10.0
        self.measure()

    def add_sky_shader(self) -> int:
        bytecode, regs = all_passes_compilation(
            SKY_SRC, "sky", {GLOBAL_VAR_TT_TIME: float, "tt_Resolution": glm.vec2}
        )
        registers = regs.var_name_to_registers
        shader = materials.ShaderPy(
            bytecode,
            default_glyph=find_glyph_indices_py("▀"),
            time_f32_reg=registers[GLOBAL_VAR_TT_TIME][1],
            resolution_v2_reg=registers["tt_Resolution"][1],
            register_seed=regs.get_register_list(),
            ssa_json=regs.ssa_json(),
        )
        self.sky_shader = self.rc.material_buffer.add_shader(shader)
        return self.sky_shader

    def glyph_material(self, glyph: str, rgb) -> int:
        """Colored glyph that keeps the sky already in the cell as its background."""
        cell = materials.StaticColorPy(
            True,
            False,
            True,
            (*rgb, 255),
            (0, 0, 0, 0),
            find_glyph_indices_py(glyph) % 256,
            blend_mode="alpha_blend",
            glyph_policy="replace_from_shader",
        )
        return self.rc.material_buffer.add_static_color(cell)

    def add_point(self, material_id: int, depth: float) -> TT2DPoints:
        point = TT2DPoints(
            transform=HIDDEN,
            point_list=[Point3D(0.0, 0.0, depth)],
            material_id=material_id,
        )
        point.transparent = True  # glyphs go over the sky
        self.root2d.add_child(point)
        return point

    def measure(self) -> None:
        """Half size of the view in world units, which changes with the terminal."""
        view = self.camera.view_matrix_2D
        self.half_w, self.half_h = 1.0 / view[0].x, 1.0 / view[1].y

    def to_world(self, x: float, y: float) -> tuple[float, float]:
        """World position of the center of a cell of the view."""
        clip = glm.vec4(
            (x + 0.5) / max(self.size.width, 1) * 2.0 - 1.0,
            1.0 - (y + 0.5) / max(self.size.height, 1) * 2.0,
            0.0,
            1.0,
        )
        world = glm.inverse(self.camera.view_matrix_2D) * clip
        return world.x, world.y

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseMove):
            self.cursor = self.to_world(event.x, event.y)
            self.cursor_until = self.clock + CURSOR_REST
        elif isinstance(event, events.Leave):
            self.cursor_until = self.clock
        elif isinstance(event, events.MouseDown):
            self.release_hawk(*self.to_world(event.x, event.y))
        elif isinstance(event, events.MouseScrollUp):
            self.resize_flock(self.count + SCROLL_STEP)
        elif isinstance(event, events.MouseScrollDown):
            self.resize_flock(self.count - SCROLL_STEP)

    def resize_flock(self, wanted: int) -> None:
        wanted = max(MIN_BIRDS, min(MAX_BIRDS, wanted))
        for i in range(wanted, self.count):
            self.birds[i].set_local_transform(HIDDEN)
        for i in range(self.count, wanted):  # newcomers join from the sides
            side = 1.0 if i % 2 else -1.0
            self.px[i] = side * (self.half_w + 0.3 * (i * 0.37 % 1.0))
            self.py[i] = self.half_h * ((i * GOLDEN) % 1.0 - 0.2)
            self.vx[i], self.vy[i] = -side * CRUISE, 0.0
        self.count = wanted

    def release_hawk(self, x: float, y: float) -> None:
        # It flies towards the middle of the view, where there is room to see it.
        self.dive = (self.clock, x, y, -1.0 if x > 0.0 else 1.0)

    def move_hawk(self) -> tuple[float, float] | None:
        """Place the hawk on its swoop: a parabola whose lowest point is the target."""
        if self.dive is None:
            return None
        start, x, y, side = self.dive
        age = self.clock - start - DIVE
        if age > CLIMB:
            self.dive = None
            for part in self.hawk:
                part.set_local_transform(HIDDEN)
            return None
        s = age / DIVE if age < 0.0 else age / CLIMB
        hawk = x + side * s, y + s * s * (self.half_h - y + 0.1)
        cell = 2.0 * self.half_w / max(self.size.width, 1)
        for k, part in enumerate(self.hawk):
            place = glm.vec3(hawk[0] + (k - 2) * cell, hawk[1], 0.0)
            part.set_local_transform(glm.translate(place))
        self.last_dive = self.clock
        return hawk

    def update_step(self, delta_time: float) -> None:
        self.measure()
        steps = max(1, min(MAX_STEPS, ceil(delta_time / MAX_STEP)))
        dt = min(delta_time / steps, MAX_STEP)
        for _ in range(steps):
            self.clock += dt
            self.fly(dt, self.move_hawk())
        self.place_birds()

    def fly(self, dt: float, hawk: tuple[float, float] | None) -> None:
        """Advance the flock by one step."""
        n, px, py, vx, vy = self.count, self.px, self.py, self.vx, self.vy
        ax, ay = [0.0] * n, [0.0] * n

        # The three rules, between birds that see each other. Buckets as large as
        # the sight distance: only the birds of adjacent buckets can be neighbours.
        # Each pair is met once, and pushes both birds in opposite directions.
        buckets: dict[int, list[int]] = {}
        for i in range(n):
            key = int(px[i] / SIGHT + 500.0) * 1000 + int(py[i] / SIGHT + 500.0)
            if key in buckets:
                buckets[key].append(i)
            else:
                buckets[key] = [i]
        sight2, space2 = SIGHT * SIGHT, SPACE * SPACE
        touch = 0.03 * space2  # keeps the push finite when two birds meet
        nobody: list[int] = []
        find = buckets.get
        for key, here in buckets.items():
            # Half of the adjacent buckets: the other half meets this one from there.
            around = (
                find(key + 1, nobody)
                + find(key + 999, nobody)
                + find(key + 1000, nobody)
                + find(key + 1001, nobody)
            )
            for rank, i in enumerate(here, 1):
                x, y, u, v = px[i], py[i], vx[i], vy[i]
                fx = fy = 0.0
                for j in here[rank:] + around:
                    dx = x - px[j]
                    dy = y - py[j]
                    d2 = dx * dx + dy * dy
                    if d2 < sight2:
                        k = -TOGETHER
                        if d2 < space2:
                            k += APART * (space2 / (d2 + touch) - 1.0)
                        gx = k * dx + ALIGN * (vx[j] - u)
                        gy = k * dy + ALIGN * (vy[j] - v)
                        fx += gx
                        fy += gy
                        ax[j] -= gx
                        ay[j] -= gy
                ax[i] += fx
                ay[i] += fy

        # What the whole flock is after: the cursor, or a spot that wanders.
        t = self.clock
        if t < self.cursor_until:
            goal_x, goal_y = self.cursor
            pull = 2.2
        else:
            goal_x = self.half_w * 0.62 * sin(t * 0.37)
            goal_y = self.half_h * (0.2 + 0.4 * sin(t * 0.53 + 1.0))
            pull = 1.3
        # Most of the pull is the same for every bird, from the center of the flock:
        # pulling each bird on its own would squeeze the flock into a ball.
        dx, dy = goal_x - sum(px[:n]) / n, goal_y - sum(py[:n]) / n
        k = pull / (0.35 + sqrt(dx * dx + dy * dy))
        lead_x, lead_y = k * dx, k * dy
        # A scare lets the birds fly faster for a while.
        top = FAST + (PANIC - FAST) * exp(-1.5 * (t - self.last_dive))
        edge_x, edge_y = self.half_w - 0.4, self.half_h - 0.35
        floor = -0.35 * self.half_h  # the hills
        dangers = [] if hawk is None else [hawk, self.dive[1:3]]

        for i in range(n):
            x, y, u, v = px[i], py[i], vx[i], vy[i]
            dx, dy = goal_x - x, goal_y - y
            k = GATHER / (0.35 + sqrt(dx * dx + dy * dy))
            fx = ax[i] + lead_x + k * dx + WIND * sin(2.3 * y + 0.7 * t)
            fy = ay[i] + lead_y + k * dy + WIND * sin(2.9 * x - 0.9 * t + i * 0.002)
            for hx, hy in dangers:
                dx, dy = x - hx, y - hy
                d = sqrt(dx * dx + dy * dy)
                if d < FEAR:
                    k = 16.0 * (1.0 - d / FEAR) / (d + 0.02)
                    fx += k * dx
                    fy += k * dy
            if x > edge_x:
                fx -= WALL * (x - edge_x)
            elif x < -edge_x:
                fx -= WALL * (x + edge_x)
            if y > edge_y:
                fy -= WALL * (y - edge_y)
            elif y < floor:
                fy -= WALL * (y - floor)
            u += fx * dt
            v += fy * dt
            # Clamp the speed: this bounds every force above, so nothing can blow up.
            speed = sqrt(u * u + v * v) + 1e-9
            wanted = speed + (CRUISE - speed) * dt
            k = max(SLOW, min(top, wanted)) / speed
            vx[i], vy[i] = u, v = u * k, v * k
            px[i], py[i] = x + u * dt, y + v * dt

    def place_birds(self) -> None:
        translate, vec3 = glm.translate, glm.vec3
        mats, tints = self.bird_mats, len(TINTS)
        for i, bird, x, y, u, v in zip(
            range(self.count), self.birds, self.px, self.py, self.vx, self.vy
        ):
            bird.set_local_transform(translate(vec3(x, y, 0.0)))
            heading = int(atan2(v, u) * 4.0 / pi + 8.5) & 7
            bird.set_material_id(mats[i % tints][heading])

    def before_render_step(self) -> None:
        # 5 bits per channel: a smoother gradient than the default 4.
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(5, 5, 5)
        self.rc.drawing_buffer.set_bit_size_back(5, 5, 5)
        self.sky.set_local_transform(
            glm.translate(glm.vec3(0.0, 0.0, 0.9))
            * glm.scale(glm.vec3(2.0 * self.half_w, 2.0 * self.half_h, 1.0))
        )
        buffer = self.rc.material_buffer
        buffer.set_shader_time(self.sky_shader, self.time_since_start())
        buffer.set_shader_resolution(
            self.sky_shader, float(self.size.width), float(self.size.height)
        )

    def post_render_step(self) -> None:
        pass


class MurmurationApp(App):
    TITLE = "tt3de murmuration"
    SUB_TITLE = "move: lead the flock · click: hawk · scroll: number of birds"

    def compose(self) -> ComposeResult:
        yield Header()
        yield Murmuration()


if __name__ == "__main__":
    app = MurmurationApp()
    app._disable_tooltips = True
    app.run()
