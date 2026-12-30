# -*- coding: utf-8 -*-
"""Orrery: a clockwork solar system, drawn with four dots per cell.

- **drag**: move the divider; on its left there is only one dot per cell;
- **scroll**: zoom on the cursor;
- **click** on a body: follow it from close by; click on the empty space to let it go;
- **[** and **]**: slower, faster; **space**: stop the clock, or start it again.

The quadrant blocks (``▘▝▖▗▀▄▌▐▚▞▛▜▙▟``) cut a cell in four. The TTSL shader works out
the color of the scene at the middle of each quarter, takes the brightest and the darkest
as the two colors of the cell, and gives each quarter to one of them. The four answers
make a number from 0 to 15 that reads the glyph in a table. Left of the divider the four
points are the same one, and so is the code.

Python only moves the bodies. The lit side of the planets, the trails on the orbits, the
arms and the ring of the last planet are all worked out in the shader. No asset.

Run:
    uv run python demos/2d/orrery.py
"""

from dataclasses import dataclass
from math import cos, exp, sin, tau

from pyglm import glm
from textual import events
from textual.app import App, ComposeResult
from textual.widgets import Header

from tt3de.glm_camera import ViewportScaleMode
from tt3de.textual_standalone import TT3DViewStandAlone
from tt3de.tt3de import (  # type: ignore[reportMissingImports]
    find_glyph_indices_py,
    materials,
)
from tt3de.tt_2dnodes import TT2DUnitSquare
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

DEMO_TAGS = ("scene", "interactive", "ttsl", "glyphs", "textures", "text")

# Glyph for each group of quarters: top left 1, top right 2, bottom left 4, right 8.
QUADRANTS = " ▘▝▀▖▌▞▛▗▚▐▜▄▙▟█"


@dataclass
class Body:
    name: str
    orbit: float  # distances are in columns, and a row is as high as two columns
    size: float
    days: float  # for one turn
    tint: tuple[float, float, float]
    bands: float = 0.0  # stripes
    around: int = 0  # index of the body in the middle of the orbit
    start: float = 0.0  # part of a turn


SUN = Body("Sun", 0.0, 5.2, 1.0, (1.0, 0.80, 0.36))
PLANETS = [
    Body("Pico", 11.0, 1.7, 44, (0.80, 0.70, 0.62), start=0.1),
    Body("Vesna", 16.5, 2.5, 80, (0.98, 0.80, 0.50), start=0.45),
    Body("Maren", 23.5, 3.1, 130, (0.34, 0.62, 1.00), start=0.93),
    Body("Rusk", 31.0, 2.4, 210, (0.98, 0.44, 0.28), start=0.62),
    Body("Goliat", 41.5, 5.2, 430, (0.92, 0.70, 0.50), bands=9.0, start=0.18),
    Body("Halo", 56.0, 3.6, 800, (0.92, 0.84, 0.62), bands=7.0, start=0.07),
]
MOONS = [
    Body("Mina", 5.0, 0.85, 17, (0.86, 0.86, 0.90), around=3),
    Body("Tic", 3.7, 0.7, 9, (0.80, 0.72, 0.66), around=4),
    Body("Tac", 5.2, 0.7, 15, (0.70, 0.66, 0.66), around=4, start=0.5),
    Body("Una", 7.0, 0.9, 16, (0.98, 0.88, 0.56), around=5),
    Body("Dva", 8.6, 1.0, 29, (0.80, 0.90, 1.00), around=5, start=0.3),
    Body("Tria", 10.4, 0.9, 52, (0.76, 0.70, 0.66), around=5, start=0.7),
    Body("Kvar", 10.2, 0.9, 40, (0.96, 0.74, 0.44), around=6, start=0.6),
]
BODIES = [SUN, *PLANETS, *MOONS]
RINGED = 6  # the planet with a ring
COUNT, ORBITS, LOOPS = len(BODIES), len(PLANETS), len(MOONS)
REACH = 61.0  # the scene fits in this radius
LOOPS_FROM = 1.6  # scale from which the orbits of the moons are drawn

DAYS = 9.0  # days per second, at speed 1
SPEEDS = [0.125, 0.25, 0.5, 1.0, 2.0, 4.0, 8.0]
ZOOM_STEP, ZOOM_MIN, ZOOM_MAX = 1.25, 0.6, 16.0
ZOOM_CLICK = 4.0  # at least, on the body that was clicked
STEP = 1.0 / 24.0

# All positions are in columns from the top left corner of the view.
ORRERY_SRC = f"""
def orrery(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    middle: vec2 = vec2(tt_FragCoord.x + 0.5, tt_FragCoord.y * 2.0 + 1.0)
    sun: vec2 = vec2(u_body[0].x, u_body[0].y)

    # What is near this cell? The later bodies pass in front of the others.
    first: vec4 = vec4(0.0, 0.0, 0.0, 0.0)
    second: vec4 = vec4(0.0, 0.0, 0.0, 0.0)
    first_tint: vec3 = vec3(0.0, 0.0, 0.0)
    second_tint: vec3 = vec3(0.0, 0.0, 0.0)
    for i in range({COUNT}):
        if length(middle - vec2(u_body[i].x, u_body[i].y)) < u_body[i].z + 1.3:
            second = first
            second_tint = first_tint
            first = u_body[i]
            first_tint = u_tint[i]

    # The orbit in this cell, with the trail that the planet leaves behind it.
    away: vec2 = middle - sun
    far: float = length(away)
    orbit: float = 0.0
    orbit_rgb: vec3 = vec3(0.0, 0.0, 0.0)
    arm: vec3 = vec3(0.0, 0.0, 0.0)
    for i in range({ORBITS}):
        ahead: float = dot(away, vec2(u_orbit[i].y, u_orbit[i].z))
        side: float = away.x * u_orbit[i].z - away.y * u_orbit[i].y
        if abs(far - u_orbit[i].x) < 1.6:
            orbit = u_orbit[i].x
            trail: float = clamp(0.55 + 0.5 * ahead / far, 0.0, 1.0)
            if side < 0.0:
                trail = 0.0
            orbit_rgb = mix(vec3(0.30, 0.24, 0.15), u_tint[i + 1] * 0.9, trail * trail)
        if abs(side) < 1.6 and ahead > 0.0 and ahead < u_orbit[i].x:
            arm = vec3(u_orbit[i].y, u_orbit[i].z, 1.0)
    loop: vec3 = vec3(0.0, 0.0, 0.0)
    for i in range({LOOPS}):
        if u_loop[i].z > 0.0 and abs(length(middle - vec2(u_loop[i].x, u_loop[i].y)) - u_loop[i].z) < 1.6:
            loop = u_loop[i]

    glow: float = 1.0 / (1.0 + far * far / (u_body[0].z * u_body[0].z * 3.0))
    space: vec3 = vec3(0.012, 0.016, 0.040) + vec3(0.62, 0.30, 0.08) * glow * glow

    # The color of the scene at four points.
    c0: vec3 = space
    c1: vec3 = space
    c2: vec3 = space
    c3: vec3 = space
    for s in range(4):
        at: vec2 = middle
        if tt_FragCoord.x >= u_split:
            at = middle + u_dot[s]
        rgb: vec3 = space
        off: vec2 = at - sun
        if arm.z > 0.5:
            if abs(off.x * arm.y - off.y * arm.x) < 0.52:
                rgb = rgb + vec3(0.13, 0.10, 0.05)
        if orbit > 0.0 and abs(length(off) - orbit) < 0.52:
            rgb = orbit_rgb
        if loop.z > 0.0 and abs(length(at - vec2(loop.x, loop.y)) - loop.z) < 0.5:
            rgb = vec3(0.20, 0.22, 0.30)

        # The ring of the last planet: its far half is behind the ball.
        d: vec2 = at - vec2(u_body[{RINGED}].x, u_body[{RINGED}].y)
        size: float = u_body[{RINGED}].z
        flat_: float = length(vec2(d.x + d.y * 0.35, d.y * 2.9 - d.x * 0.5)) / size
        in_ring: int = 0
        if flat_ > 1.35 and flat_ < 2.25 and abs(flat_ - 1.86) > 0.07:
            in_ring = 1
            rgb = vec3(0.80, 0.70, 0.50) * (1.25 - 0.3 * flat_)

        for k in range(2):
            ball: vec4 = second
            tint: vec3 = second_tint
            if k == 1:
                ball = first
                tint = first_tint
            if ball.z > 0.0:
                o: vec2 = (at - vec2(ball.x, ball.y)) / ball.z
                r: float = length(o)
                if r < 1.0:
                    if ball.w < 0.0:
                        rgb = mix(vec3(1.0, 0.97, 0.80), tint, r * r)
                    else:
                        # Half of a planet is lit, the half that faces the sun.
                        to_sun: vec2 = sun - vec2(ball.x, ball.y)
                        light: float = dot(o, to_sun) / length(to_sun)
                        land: float = sin(o.x * 4.0 + tt_Time * 0.4) * cos(o.y * 5.0 + o.x)
                        paint: float = 0.92 + 0.16 * sin(o.y * ball.w) + 0.10 * land
                        rgb = tint * paint * clamp(light * 2.2 + 0.5, 0.2, 1.0)
        if in_ring == 1 and d.y - d.x * 0.17 > 0.0:
            rgb = vec3(0.80, 0.70, 0.50) * (1.25 - 0.3 * flat_)

        if s == 0:
            c0 = rgb
        if s == 1:
            c1 = rgb
        if s == 2:
            c2 = rgb
        if s == 3:
            c3 = rgb

    # The brightest and the darkest are the two colors of the cell.
    grey: vec3 = vec3(0.35, 0.45, 0.20)
    g: vec4 = vec4(dot(c0, grey), dot(c1, grey), dot(c2, grey), dot(c3, grey))
    high: float = g.x
    low: float = g.x
    front: vec3 = c0
    back: vec3 = c0
    if g.y > high:
        high = g.y
        front = c1
    if g.z > high:
        high = g.z
        front = c2
    if g.w > high:
        high = g.w
        front = c3
    if g.y < low:
        low = g.y
        back = c1
    if g.z < low:
        low = g.z
        back = c2
    if g.w < low:
        low = g.w
        back = c3

    mask: int = 0
    if high - low > 0.012:
        half: float = (high + low) * 0.5
        if g.x > half:
            mask = mask + 1
        if g.y > half:
            mask = mask + 2
        if g.z > half:
            mask = mask + 4
        if g.w > half:
            mask = mask + 8
    glyph: int = int(tt_texel(u_table, mask, 0).w * 255.0 + 0.5)

    # Stars, in the cells that stay empty.
    if mask == 0 and high < 0.05:
        cx: float = mod(tt_FragCoord.x, 97.0)
        h: float = fract(sin(cx * 12.9898 + tt_FragCoord.y * 78.233) * 437.585)
        if h > 0.985:
            shine: float = 0.42 + 0.22 * sin(tt_Time * 1.7 + h * 9000.0)
            front = vec3(shine, shine, shine * 1.15)
            glyph = u_star
    return (vec4(front.x, front.y, front.z, 1.0), vec4(back.x, back.y, back.z, 1.0), glyph)
"""


class Orrery(TT3DViewStandAlone):
    def initialize(self) -> None:
        # One world unit is one cell; the square is larger than any terminal.
        self.camera.set_character_factor(1.0)
        self.camera.set_viewport_scale_mode(ViewportScaleMode.SCREEN_FILL)
        self.camera.set_zoom_2D(2.0)

        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), 0)
        self.orrery_mat = self.add_orrery_shader()
        self.rc.append_root(
            TT2DUnitSquare(
                transform=glm.scale(glm.vec3(4000.0, 4000.0, 1.0)),
                material_id=self.orrery_mat,
                centered=True,
            )
        )
        self.days = 0.0
        self.speed = SPEEDS.index(1.0)
        self.stopped = False
        self.steps = 0
        self.split = 0.40  # the divider, as a part of the width
        self.zoom = self.zoom_wanted = 1.0
        self.aim = glm.vec2(0.0, 0.0)  # what is in the middle of the view
        self.aim_wanted = glm.vec2(0.0, 0.0)
        self.followed: int | None = None
        self.pressed: tuple[int, int] | None = None  # where the button went down
        self.dragged = False
        self.pointer: tuple[int, int] | None = None

    def add_orrery_shader(self) -> int:
        values = {
            "u_table": self.rc.texture_buffer.add_text_texture([QUADRANTS]),
            "u_star": find_glyph_indices_py("."),
        }
        types = {name: int for name in values}
        types |= {"u_split": float, GLOBAL_VAR_TT_TIME: float}
        types |= {"u_body": (glm.vec4, COUNT), "u_tint": (glm.vec3, COUNT)}
        types |= {"u_orbit": (glm.vec3, ORBITS), "u_loop": (glm.vec3, LOOPS)}
        types |= {"u_dot": (glm.vec2, 4)}
        bytecode, regs = all_passes_compilation(ORRERY_SRC, "orrery", types)
        for name, value in values.items():
            regs.set_variable(name, value)
        regs.set_variable("u_tint", [glm.vec3(*body.tint) for body in BODIES])
        # Middle of each quarter, from the middle of the cell.
        quarters = [(-0.25, -0.5), (0.25, -0.5), (-0.25, 0.5), (0.25, 0.5)]
        regs.set_variable("u_dot", [glm.vec2(*quarter) for quarter in quarters])
        return self.rc.material_buffer.add_shader(
            materials.ShaderPy(
                bytecode,
                register_seed=regs.get_register_list(),
                ssa_json=regs.ssa_json(),
            )
        )

    @staticmethod
    def places(days: float) -> list[glm.vec2]:
        """Where the bodies are, in columns from the sun."""
        found: list[glm.vec2] = []
        for body in BODIES:
            turn = (days / body.days + body.start) * tau
            step = glm.vec2(cos(turn), -sin(turn)) * body.orbit
            found.append(found[body.around] + step if found else step)
        return found

    def scale(self) -> float:
        """Columns of the view for one of the scene."""
        return self.zoom * min(self.rc.width / 2.0, float(self.rc.height)) / REACH

    def to_view(self, place: glm.vec2) -> glm.vec2:
        middle = glm.vec2(self.rc.width / 2.0, float(self.rc.height))
        return (place - self.aim) * self.scale() + middle

    def to_scene(self, col: float, row: float) -> glm.vec2:
        middle = glm.vec2(self.rc.width / 2.0, float(self.rc.height))
        at = glm.vec2(col + 0.5, row * 2.0 + 1.0)
        return (at - middle) / self.scale() + self.aim

    def size_of(self, body: Body) -> float:
        # Small ones never get smaller than a dot or two.
        return max(0.8, body.size * self.scale())

    def body_at(self, col: float, row: float) -> int | None:
        at = glm.vec2(col + 0.5, row * 2.0 + 1.0)
        best, found = 2.5, None
        for i, place in enumerate(self.places(self.days)):
            gap = glm.length(self.to_view(place) - at) - self.size_of(BODIES[i])
            if gap < best:
                best, found = max(gap, 0.0), i
        return found

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseDown):
            self.pressed, self.dragged = (event.x, event.y), False
        elif isinstance(event, events.MouseMove):
            self.pointer = (event.x, event.y)
            if self.pressed and (self.dragged or self.pointer != self.pressed):
                self.dragged = True
                self.split = event.x / max(1, self.rc.width - 1)
        elif isinstance(event, events.MouseUp):
            if self.pressed and not self.dragged:
                self.followed = self.body_at(event.x, event.y)
                if self.followed is not None:
                    self.zoom_wanted = max(self.zoom_wanted, ZOOM_CLICK)
            self.pressed = None
        elif isinstance(event, events.Leave):
            self.pointer = None
        elif isinstance(event, events.MouseScrollUp):
            self.zoom_at(event.x, event.y, ZOOM_STEP)
        elif isinstance(event, events.MouseScrollDown):
            self.zoom_at(event.x, event.y, 1.0 / ZOOM_STEP)
        elif isinstance(event, events.Key):
            if event.key == "space":
                self.stopped = not self.stopped
            elif event.character == "[":
                self.speed = max(0, self.speed - 1)
            elif event.character == "]":
                self.speed = min(len(SPEEDS) - 1, self.speed + 1)

    def zoom_at(self, col: float, row: float, factor: float) -> None:
        """Zoom, with the point under the cursor staying where it is."""
        wanted = min(ZOOM_MAX, max(ZOOM_MIN, self.zoom_wanted * factor))
        factor, self.zoom_wanted = wanted / self.zoom_wanted, wanted
        if self.followed is None:
            at = self.to_scene(col, row)
            self.aim_wanted = at + (self.aim_wanted - at) / factor
            if self.zoom_wanted <= 1.0:  # far away: the sun in the middle again
                self.aim_wanted = glm.vec2(0.0, 0.0)

    def update_step(self, delta_time: float) -> None:
        # The days come from fixed steps, so a given time is always the same.
        wanted = int(self.time_since_start() / STEP)
        if not self.stopped:
            self.days += (wanted - self.steps) * STEP * DAYS * SPEEDS[self.speed]
        self.steps = wanted
        # The view slides to what it follows.
        slide = 1.0 - exp(-6.0 * delta_time)
        self.zoom += (self.zoom_wanted - self.zoom) * slide
        if self.followed is not None:
            self.aim_wanted = self.places(self.days)[self.followed]
        self.aim = self.aim + (self.aim_wanted - self.aim) * slide

    def before_render_step(self) -> None:
        # 7 bits per channel, for the glow of the sun.
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(7, 7, 7)
        self.rc.drawing_buffer.set_bit_size_back(7, 7, 7)
        scale = self.scale()
        places = self.places(self.days)
        at = [self.to_view(place) for place in places]
        bodies = [
            glm.vec4(p.x, p.y, self.size_of(body), body.bands if i else -1.0)
            for i, (body, p) in enumerate(zip(BODIES, at))
        ]
        orbits = []
        for body, place in zip(PLANETS, places[1:]):
            way = glm.normalize(place)
            orbits.append(glm.vec3(body.orbit * scale, way.x, way.y))
        shown = scale if scale > LOOPS_FROM else 0.0
        loops = [
            glm.vec3(at[moon.around].x, at[moon.around].y, moon.orbit * shown)
            for moon in MOONS
        ]
        values = {
            GLOBAL_VAR_TT_TIME: self.time_since_start() % 3600.0,
            "u_split": self.split * self.rc.width,
            "u_body": bodies,
            "u_orbit": orbits,
            "u_loop": loops,
        }
        for name, value in values.items():
            self.rc.material_buffer.set_shader_uniform(self.orrery_mat, name, value)

    def post_render_step(self) -> None:
        text = self.rc.drawing_buffer.draw_text
        width, height = self.rc.width, self.rc.height
        col = round(self.split * width) - 1
        for row in range(height):
            text(row, col, "│", (120, 130, 160), None)
        if self.pressed and self.dragged:
            text(height // 2, col - 1, "◄║►", (255, 230, 160), None)
        text(1, col - 15, "one dot a cell", (120, 130, 160))
        text(1, col + 2, "four dots a cell", (120, 130, 160))

        named = {self.followed}
        if self.pointer and not self.dragged:
            named.add(self.body_at(*self.pointer))
        places = self.places(self.days)
        for i in named - {None}:
            at = self.to_view(places[i])
            x = round(at.x + self.size_of(BODIES[i]) + 1.0)
            text(int(at.y / 2.0), x, BODIES[i].name, (255, 240, 200), None, True)

        speed = "stopped" if self.stopped else f"x{SPEEDS[self.speed]:g}"
        line = f"day {int(self.days)}  {speed}"
        if self.followed is not None:
            body = BODIES[self.followed]
            line += f"  {body.name}"
            if self.followed:
                around = BODIES[body.around].name
                line += f": {body.days:g} days around {around}"
        text(height - 1, 2, line, (200, 176, 120), None)


class OrreryApp(App):
    TITLE = "tt3de orrery"
    SUB_TITLE = (
        "drag: divider · scroll: zoom · click: follow · [ ]: speed · space: stop"
    )

    def compose(self) -> ComposeResult:
        yield Header()
        yield Orrery()


if __name__ == "__main__":
    app = OrreryApp()
    app._disable_tooltips = True
    app.run()
