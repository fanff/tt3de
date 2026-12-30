# -*- coding: utf-8 -*-
"""Storm keeper: night, rain, a black sea full of rocks. You hold the only light.

- **move the mouse**: aim the beam at a point of the sea; **left / right** turn it;
- **space**: narrow the beam, it reaches further and burns oil; again to widen it;
- **h**: foghorn, every ship stops for three seconds;
- **r**: start again.

A captain only sees what is lit. A ship in the light goes around the rocks towards the
harbour, and its lantern turns green. In the dark it goes straight on, whatever is
ahead; a red ``!`` warns you. Three ships lost, and the night is over.

How it works: the sea is one quad and one shader. The light is three lines of maths, and
the same text runs in the shader and in the rules of the game: what looks lit is lit. The
beam in the sky is drawn in screen space, from the lamp and one point of the beam. Ships
are ASCII sprites written on the canvas, cell by cell, where the depth buffer lets them.

Run:
    uv run python demos/3d/storm_keeper.py

Expected performance (``scripts/dev_demo_bench.py``, release build, Apple silicon):
median 0.71 ms and p99 0.87 ms per frame at 120x40, 1.26 ms and 1.42 ms at 200x56.
The budget is a p99 of 2 ms at 120x40.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import atan, atan2, cos, hypot, pi, sin, tan
from random import Random

from pyglm import glm
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import Footer, Header

from tt3de.points import Point2D, Point3D
from tt3de.prefab3d import Prefab3D
from tt3de.textual_standalone import TT3DViewStandAlone
from tt3de.tt3de import find_glyph_indices_py, materials  # type: ignore[reportMissingImports]
from tt3de.tt_3dnodes import TT3DPolygon
from tt3de.ttsl.compiler import GLOBAL_VAR_TT_TIME, all_passes_compilation

DEMO_TAGS = ("game", "interactive", "ttsl", "glyphs", "textures", "text")

# --- The light: the same text for the shader and for the rules -----------------------

BEAM_SRC = """
    d: vec2 = p - u_tower
    r: float = length(d)
    along: float = dot(d, u_dir) / max(r, 0.01)
    beam: float = clamp((along - u_cone) / (1.0 - u_cone) * 2.0, 0.0, 1.0) * clamp((u_reach - r) * 0.15, 0.0, 1.0)
"""
_scope = {"vec2": glm.vec2, "length": glm.length, "dot": glm.dot, "max": max}
_scope["clamp"] = lambda x, low, high: min(high, max(low, x))
exec(
    f"def beam_at(p, u_tower, u_dir, u_cone, u_reach):{BEAM_SRC}    return beam", _scope
)
beam_at = _scope["beam_at"]

# --- Shaders -------------------------------------------------------------------------

RAIN_SRC = """
    q: float = fract(sin(dot(vec2(floor(tt_FragCoord.x + tt_FragCoord.y * 0.5), 1.0), vec2(12.9898, 78.233))) * 43758.547)
    rain: float = fract(q * q * 311.0 + tt_FragCoord.y * 0.11 - tt_Time * (1.5 + q))
"""

SEA_SRC = f"""
def sea(tt_TexCoord0: vec2, tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    p: vec2 = tt_TexCoord0
{BEAM_SRC}
    w: float = sin(p.x * 0.9 + tt_Time * 1.7) + sin(p.y * 1.3 - tt_Time * 2.1 + p.x * 0.4) + 0.8 * sin((p.x + p.y) * 2.1 + tt_Time * 3.0)
    level: float = clamp(w * 0.18 + 0.5, 0.0, 0.99)
    s: vec4 = tt_texture(u_ramp, vec2(level, 0.5))
    glyph: int = int(s.w * 255.0 + 0.5)
    # Crests catch more light than troughs: the beam lies on the waves.
    lit: float = beam * (0.35 + 0.65 * level) + u_glare * 0.12
    k: float = 0.6 + 1.4 * level + u_flash * 5.0
    c: vec3 = vec3(0.05 * k + lit, 0.10 * k + 0.85 * lit, 0.18 * k + 0.5 * lit)
    if p.y < -3.2:
        # The quay of the harbour.
        stone: float = 0.13 + 0.05 * sin(floor(p.x * 0.7) * 2.3) + 0.4 * lit + 0.3 * u_flash
        c = vec3(stone, stone, stone * 1.15)
        glyph = u_stone
{RAIN_SRC}
    if rain < 0.05:
        return (vec4(0.24 + lit, 0.30 + lit, 0.42 + lit, 1.0), vec4(c.x * 0.45, c.y * 0.45, c.z * 0.45, 1.0), u_drop)
    return (vec4(c.x * 1.6, c.y * 1.6, c.z * 1.6, 1.0), vec4(c.x * 0.45, c.y * 0.45, c.z * 0.45, 1.0), glyph)
"""

SKY_SRC = f"""
def sky(tt_FragCoord: vec2) -> tuple[vec4, vec4, int]:
    y: float = tt_FragCoord.y / tt_Resolution.y
    f: vec2 = tt_FragCoord - u_lamp
    v: vec2 = vec2(f.x * 0.5, f.y) * (40.0 / tt_Resolution.y)
    r: float = max(length(v), 0.01)
    # The shaft of light, then the halo of the lamp.
    b: float = max(dot(v, u_shaft) / r, 0.0)
    g: float = clamp((b - u_edge) / (1.0 - u_edge) * 1.4, 0.0, 1.0) * u_side / (1.0 + r * 0.035)
    g = g * 0.8 + (0.6 + 2.5 * u_glare) / (1.0 + r * r * 0.12) + u_glare * 0.25
    n: float = sin(tt_FragCoord.x * 0.07 + tt_Time * 0.2 + 2.0 * sin(y * 9.0)) * sin(y * 17.0 + tt_Time * 0.1)
    k: float = 1.0 + y * 2.0 + n
    c: vec3 = vec3(0.02 * k + g + 0.5 * u_flash, 0.03 * k + 0.85 * g + 0.55 * u_flash, 0.07 * k + 0.5 * g + 0.8 * u_flash)
    back: vec4 = vec4(c.x, c.y, c.z, 1.0)
{RAIN_SRC}
    if rain < 0.10:
        return (vec4(0.35 + g, 0.4 + g, 0.55 + g, 1.0), back, u_drop)
    return (back, back, u_space)
"""

TOWER_SRC = """
def tower(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    n: vec3 = -normalize(tt_Normal)
    l: float = 0.22 + 0.6 * max(n.x * -0.6 + n.y * 0.5, 0.0) + 0.6 * u_flash + 0.25 * u_glare
    c: vec3 = vec3(0.9, 0.9, 0.95) * l
    if fract(tt_TexCoord0.y * 3.0 + tt_TexCoord0.x) < 0.5:
        c = vec3(0.95, 0.15, 0.12) * l
    s: vec4 = tt_texture(u_ramp, vec2(clamp(l * 1.2, 0.0, 0.99), 0.5))
    return (vec4(c.x * 1.4, c.y * 1.4, c.z * 1.4, 1.0), vec4(c.x * 0.6, c.y * 0.6, c.z * 0.6, 1.0), int(s.w * 255.0 + 0.5))
"""

ROCK_SRC = """
def rock(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    n: vec3 = normalize(tt_Normal)
    face: float = 0.35 + 0.65 * abs(n.x)
    l: float = u_light * face
    k: float = 0.13 + 0.05 * abs(n.x) + 0.45 * u_flash * face
    s: vec4 = tt_texture(u_ramp, vec2(clamp(0.15 + l + 0.3 * abs(n.y), 0.0, 0.99), 0.5))
    # White foam at the foot.
    if tt_TexCoord0.y < 0.16 + 0.07 * sin(tt_TexCoord0.x * 40.0 + tt_Time * 3.0):
        k = k + 0.22
    front: vec4 = vec4(k * 1.6 + 1.0 * l, k * 1.7 + 0.85 * l, k * 2.0 + 0.5 * l, 1.0)
    return (front, vec4(k * 0.55 + 0.5 * l, k * 0.6 + 0.42 * l, k * 0.75 + 0.25 * l, 1.0), int(s.w * 255.0 + 0.5))
"""

# --- Ships ---------------------------------------------------------------------------

BOAT, SAILING, LINER = range(3)
WORTH = (1, 2, 3)
SPEED = (2.4, 2.9, 4.0)  # units per second
TURN = (1.0, 0.75, 0.42)  # radians per second
# From far to near. Drawn going to the right.
SPRITES = (
    (r"\_|", "|\\\n\\_/", " |\\\n_|_\\_\n\\___/", "  |\\\n  | \\\n__|__\\_\n\\_____/"),
    (
        r"\A/",
        "/|\\\n\\_/",
        " /|\\\n/_|_\\\n\\___/",
        "   |\\\n  /| \\\n /_|__\\\n___|____\n\\______/",
    ),
    (
        r"\ii/",
        "_ii_\n\\__/",
        " _ii_i_\n_|oooo|_\n\\______/",
        "   ii ii\n __||_||__\n_|o o o o|__\n\\__________/",
    ),
)
MIRROR = str.maketrans("/\\", "\\/")


def mirrored(art: str) -> str:
    lines = art.split("\n")
    width = max(map(len, lines))
    return "\n".join(line.ljust(width)[::-1].translate(MIRROR) for line in lines)


@dataclass
class Ship:
    kind: int
    x: float
    z: float
    heading: float  # angle on the sea; -pi/2 comes towards the harbour
    sees: float = 0.0  # seconds left of what the captain remembers
    speed: float = 0.0
    state: str = "sails"  # then "saved" or "lost"
    since: float = 0.0

    @property
    def place(self) -> glm.vec2:
        return glm.vec2(self.x, self.z)


# --- Rules ---------------------------------------------------------------------------

TOWER = glm.vec2(0.0, 14.0)
ISLE = 3.4  # radius of the rock that carries the lighthouse
HORIZON, HARBOUR = 56.0, -2.5
SIDE = 27.0
WIDE, NARROW = (0.956, 34.0), (0.9945, 62.0)  # cosine of the half angle, reach
MEMORY = 1.3
LOOK_AHEAD, MARGIN = 15.0, 1.9
MAX_LOST = 3
HORN_TIME, HORN_WAIT = 3.0, 10.0
BEAM_TURN = 3.2  # radians per second


def turn_to(angle: float, goal: float, step: float) -> float:
    gap = (goal - angle + pi) % (2 * pi) - pi
    return angle + min(step, max(-step, gap))


class Night:
    """The rules, without any drawing. ``events`` tells what happened in a step."""

    def __init__(self, seed: int, number: int = 1, score: int = 0) -> None:
        self.rng = Random(seed)
        self.number, self.score = number, score
        self.time = 0.0
        self.angle = self.goal = pi / 4  # of the beam
        self.focus, self.oil = False, 1.0
        self.horn, self.horn_ready = 0.0, 0.0  # seconds left
        self.saved = self.lost = 0
        self.ships: list[Ship] = []
        self.to_come = 3 + 2 * number
        self.next_ship = 0.5
        self.flash, self.next_flash = 0.0, 5.0
        self.events: list[tuple[str, Ship | None]] = []
        self.rocks: list[tuple[float, float, float]] = []  # x, z, radius
        while len(self.rocks) < min(14, 6 + 2 * number):
            x, z = self.rng.uniform(-23, 23), self.rng.uniform(3, 40)
            r = self.rng.uniform(1.1, 2.0)
            far = all(hypot(x - a, z - b) > 6.8 for a, b, _ in self.rocks)
            if far and hypot(x - TOWER.x, z - TOWER.y) > 8:
                self.rocks.append((x, z, r))
        self.dangers = [*self.rocks, (TOWER.x, TOWER.y, ISLE)]

    @property
    def beam(self) -> tuple[glm.vec2, glm.vec2, float, float]:
        """What the shader and ``beam_at`` need to know."""
        direction = glm.vec2(cos(self.angle), sin(self.angle))
        return TOWER, direction, *(NARROW if self.focus else WIDE)

    @property
    def over(self) -> bool:
        return self.lost >= MAX_LOST

    @property
    def dawn(self) -> bool:
        return not self.over and not self.to_come and not self.ships

    def light(self, place: glm.vec2) -> float:
        return beam_at(place, *self.beam)

    def toggle_focus(self) -> None:
        self.focus = not self.focus and self.oil > 0.05

    def blow_horn(self) -> bool:
        if self.horn_ready > 0 or self.over:
            return False
        self.horn, self.horn_ready = HORN_TIME, HORN_WAIT
        return True

    def step(self, dt: float) -> None:
        self.time += dt
        self.angle = turn_to(self.angle, self.goal, BEAM_TURN * dt)
        self.oil += dt * (-1 / 7 if self.focus else 1 / 18)
        self.oil = min(1.0, max(0.0, self.oil))
        if self.oil == 0:
            self.focus = False
        self.horn = max(0.0, self.horn - dt)
        self.horn_ready = max(0.0, self.horn_ready - dt)
        self.flash = max(0.0, self.flash - dt * 2.2)
        self.next_flash -= dt
        if self.next_flash <= 0:
            self.flash = 1.0
            self.next_flash = self.rng.uniform(7, 15) / (0.8 + 0.2 * self.number)
            self.events.append(("lightning", None))
        self.next_ship -= dt
        sailing = sum(ship.state == "sails" for ship in self.ships)
        if self.next_ship <= 0 and self.to_come and sailing < 6 and not self.over:
            self.to_come -= 1
            self.next_ship = max(3.0, 8.0 - self.number) * self.rng.uniform(0.7, 1.3)
            self.ships.append(self.new_ship())
        for ship in list(self.ships):
            if ship.state == "sails":
                self.sail(ship, dt)
            elif self.time - ship.since > 2.2:
                self.ships.remove(ship)

    def new_ship(self) -> Ship:
        kind = BOAT
        if self.number > 1:
            kind = self.rng.choice((BOAT, SAILING, LINER))
        x = self.rng.uniform(-20, 20)
        ship = Ship(kind, x, HORIZON, -pi / 2, speed=SPEED[kind])
        # In the dark, most of them go straight to a rock.
        ahead = [r for r in self.rocks if abs(r[0] - x) < 0.7 * (HORIZON - r[1])]
        if ahead and self.rng.random() < 0.85:
            rock = self.rng.choice(ahead)
            ship.heading = atan2(rock[1] - ship.z, rock[0] - x)
        return ship

    def time_to_rock(self, ship: Ship, heading: float, margin: float = 0.7) -> float:
        """Distance to the first rock on a straight course, or infinity."""
        dx, dz = cos(heading), sin(heading)
        first = float("inf")
        for x, z, r in self.dangers:
            x, z, reach = x - ship.x, z - ship.z, r + margin
            along, aside = x * dx + z * dz, x * dz - z * dx
            if abs(aside) < reach and along > 0:
                first = min(first, along - (reach * reach - aside * aside) ** 0.5)
        return first

    def course(self, ship: Ship) -> float:
        """What a captain who sees does: the clear heading nearest to the harbour."""
        goal = atan2(HARBOUR - 6 - ship.z, min(12, max(-12, ship.x)) - ship.x)
        for i in range(25):
            heading = goal + (i + 1) // 2 * (-1 if i % 2 else 1) * pi / 18
            if self.time_to_rock(ship, heading, MARGIN) > LOOK_AHEAD:
                return heading
        return goal

    def sail(self, ship: Ship, dt: float) -> None:
        ship.sees = max(0.0, ship.sees - dt)
        if self.light(ship.place) > 0.25:
            ship.sees = MEMORY
        turn = TURN[ship.kind] * dt
        if ship.sees > 0:
            ship.heading = turn_to(ship.heading, self.course(ship), turn)
        elif abs(ship.x) > SIDE:
            # The current brings back those that get lost.
            ship.heading = turn_to(ship.heading, atan2(-1.0, -ship.x / SIDE), turn)
        wanted = 0.0 if self.horn > 0 else SPEED[ship.kind]
        ship.speed += (wanted - ship.speed) * min(1.0, dt * 3)
        drift = 0.35 * sin(self.time * 0.4) if ship.kind == SAILING else 0.0
        ship.x += (cos(ship.heading) * ship.speed + drift) * dt
        ship.z += sin(ship.heading) * ship.speed * dt
        if any(hypot(x - ship.x, z - ship.z) < r + 0.5 for x, z, r in self.dangers):
            ship.state, ship.since = "lost", self.time
            self.lost += 1
            self.events.append(("lost", ship))
        elif ship.z < HARBOUR:
            ship.state, ship.since = "saved", self.time
            self.saved += 1
            self.score += WORTH[ship.kind]
            self.events.append(("saved", ship))

    def aim(self, place: glm.vec2) -> None:
        self.goal = atan2(place.y - TOWER.y, place.x - TOWER.x)

    def keep(self) -> None:
        """A decent keeper: light the ship that is the closest to a rock."""

        def danger(ship: Ship) -> float:
            ahead = self.time_to_rock(ship, ship.heading, 1.0) / SPEED[ship.kind]
            return ahead + 2 * ship.sees

        ships = [ship for ship in self.ships if ship.state == "sails"]
        if not ships:
            return
        ship = min(ships, key=danger)
        self.aim(ship.place)
        far = glm.length(ship.place - TOWER) > WIDE[1] - 5
        if far != self.focus and (not far or self.oil > 0.4):
            self.toggle_focus()
        if danger(ship) < 1.2 and ship.sees <= 0:
            self.blow_horn()


# --- View ----------------------------------------------------------------------------

EYE, LOOK_AT = glm.vec3(0, 9.5, -17), glm.vec3(0, 5.2, 14)
FOV = glm.radians(62)
LAMP = glm.vec3(TOWER.x, 13.0, TOWER.y)
ROCKS = 14
IDLE = 20.0
WHITE, GREY, GOLD = (240, 240, 245), (130, 140, 165), (255, 225, 120)
GREEN, RED = (110, 255, 140), (255, 90, 80)
BACK = (6, 8, 18)  # behind the texts
AWAY = glm.translate(glm.vec3(0, 0, -200))


class GameFooter(Footer):
    """Footer that keeps its mouse events: the scene below must not see them."""

    def on_mouse_down(self, event: events.MouseDown) -> None:
        event.stop()

    def on_mouse_up(self, event: events.MouseUp) -> None:
        event.stop()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        event.stop()

    def on_click(self, event: events.Click) -> None:
        event.stop()


class StormKeeper(TT3DViewStandAlone):
    BINDINGS = [
        Binding("left", "turn(1)", "Turn left"),
        Binding("right", "turn(-1)", "Turn right"),
        Binding("space", "focus", "Focus"),
        Binding("h", "horn", "Foghorn"),
        Binding("r", "restart", "Restart"),
    ]

    def compose(self) -> ComposeResult:
        yield GameFooter(show_command_palette=False)

    def initialize(self) -> None:
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        space = find_glyph_indices_py(" ")
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), space)
        textures = self.rc.texture_buffer
        ramp = textures.add_text_texture([".:-=+*#%@"])
        rain = find_glyph_indices_py("/")
        self.sea = self.add_shader(
            *(SEA_SRC, "sea"),
            u_tower=TOWER,
            u_dir=glm.vec2(1, 0),
            u_cone=WIDE[0],
            u_reach=WIDE[1],
            u_ramp=textures.add_text_texture(["  ..--~~==^"]),
            u_flash=0.0,
            u_glare=0.0,
            u_drop=rain,
            u_stone=find_glyph_indices_py("▒"),
        )
        self.sky = self.add_shader(
            *(SKY_SRC, "sky"),
            u_lamp=glm.vec2(0),
            u_shaft=glm.vec2(1, 0),
            u_edge=0.97,
            u_side=1.0,
            u_glare=0.0,
            u_flash=0.0,
            u_drop=rain,
            u_space=space,
        )
        self.tower = self.add_shader(
            TOWER_SRC, "tower", u_ramp=ramp, u_flash=0.0, u_glare=0.0
        )
        self.add(sea_mesh(), self.sea)
        wall = glm.translate(glm.vec3(-160, -10, 95)) * glm.scale(glm.vec3(320, 140, 1))
        self.add(Prefab3D.unitary_square(), self.sky, wall)
        on_isle = glm.translate(glm.vec3(TOWER.x, 0, TOWER.y))
        for bottom, top, low, high in ((1.6, 0.9, 0, 11.8), (1.5, 0.0, 14.2, 15.8)):
            self.add(cone(bottom, top, low, high, 12), self.tower, on_isle)
        # One material for each rock: its light is computed once, in Python.
        self.rock_materials = [
            self.add_shader(ROCK_SRC, "rock", u_ramp=ramp, u_light=0.0, u_flash=0.0)
            for _ in range(ROCKS + 1)
        ]
        self.rocks = [
            self.add(cone(1.0, 0.12, 0.0, 1.0, 5), material, AWAY)
            for material in self.rock_materials
        ]
        isle = on_isle * glm.scale(glm.vec3(ISLE, 1.9, ISLE))
        self.rocks[-1].set_local_transform(isle)
        self.sprites = [[(art, mirrored(art)) for art in sizes] for sizes in SPRITES]

        self.view_size = (0, 0)
        self.rng = Random(12)
        self.best = 0
        self.last_input = 0.0
        self.bolt: list[tuple[int, int, str]] = []
        self.start_attract()

    def start_attract(self) -> None:
        self.auto = True
        self.start_night(Night(self.rng.randrange(10**6), number=3))
        # The show starts in the middle of the action.
        for _ in range(300):
            self.night.keep()
            self.night.step(1 / 20)
        self.night.next_flash = 1.0

    def start_night(self, night: Night) -> None:
        self.night = night
        self.ended_at: float | None = None
        self.message, self.message_until = f"NIGHT {night.number}", night.time + 2.5
        for i, rock in enumerate(self.rocks[:-1]):
            pose = AWAY
            if i < len(night.rocks):
                x, z, r = night.rocks[i]
                pose = glm.translate(glm.vec3(x, -0.1, z))
                pose = pose * glm.rotate(x * 7, glm.vec3(0, 1, 0))
                pose = pose * glm.scale(glm.vec3(r * 1.1, 1.2 + r * 0.9, r * 1.1))
            rock.set_local_transform(pose)

    def add(self, shape: TT3DPolygon, material: int, pose=None) -> TT3DPolygon:
        shape.material_id = material
        shape.local_transform = pose or glm.mat4(1)
        self.rc.append_root(shape)
        return shape

    def add_shader(self, src: str, entry: str, **uniforms) -> int:
        types: dict = {name: type(value) for name, value in uniforms.items()}
        if "tt_Resolution" in src:
            types["tt_Resolution"] = glm.vec2
        bytecode, regs = all_passes_compilation(
            src, entry, {GLOBAL_VAR_TT_TIME: float, **types}
        )
        for name, value in uniforms.items():
            regs.set_variable(name, value)
        registers = regs.var_name_to_registers
        extra = {}
        if "tt_Resolution" in registers:
            extra["resolution_v2_reg"] = registers["tt_Resolution"][1]
        shader = materials.ShaderPy(
            bytecode,
            default_glyph=0,
            time_f32_reg=registers[GLOBAL_VAR_TT_TIME][1],
            register_seed=regs.get_register_list(),
            ssa_json=regs.ssa_json(),
            **extra,
        )
        return self.rc.material_buffer.add_shader(shader)

    # --- Input ------------------------------------------------------------------------

    def wake(self) -> bool:
        """Note an input. The first one only starts the first night."""
        self.last_input = self.time_since_start()
        if self.auto:
            self.action_restart()
            return False
        return True

    def action_turn(self, way: int) -> None:
        if self.wake():
            self.night.goal += way * glm.radians(12)

    def action_focus(self) -> None:
        if self.wake():
            if self.night.over:
                self.action_restart()
            else:
                self.night.toggle_focus()

    def action_horn(self) -> None:
        if self.wake() and self.night.blow_horn():
            self.say("HOOOOOOONK")

    def action_restart(self) -> None:
        self.last_input = self.time_since_start()
        self.auto = False
        self.start_night(Night(self.rng.randrange(10**6)))

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseMove):
            self.last_input = self.time_since_start()
            if not self.auto:
                self.night.aim(self.sea_under(event.x + 0.5, event.y + 0.5))
        elif isinstance(event, events.MouseDown):
            self.wake()

    def sea_under(self, x: float, y: float) -> glm.vec2:
        """Point of the sea drawn in a cell; above the horizon, a far one."""
        w, h = self.view_size
        clip = self.camera.perspective_matrix * self.camera.view_matrix_3D()
        at = glm.inverse(clip) * glm.vec4(2 * x / w - 1, 1 - 2 * y / h, 0.5, 1)
        ray = glm.normalize(glm.vec3(at.xyz) / at.w - EYE)
        far = 90.0 if ray.y > -0.02 else min(90.0, EYE.y / -ray.y)
        return glm.vec2(EYE.x + ray.x * far, EYE.z + ray.z * far)

    def say(self, text: str) -> None:
        self.message, self.message_until = text, self.night.time + 1.6

    # --- Frame ------------------------------------------------------------------------

    def update_step(self, delta_time: float) -> None:
        t, night = self.time_since_start(), self.night
        if not self.auto and t - self.last_input > IDLE:
            self.start_attract()
        if self.auto:
            night.keep()
        self.move_camera()
        night.step(min(delta_time, 0.1))
        self.show_events()
        self.check_end()
        self.show_light()

    def check_end(self) -> None:
        night = self.night
        if not (night.over or night.dawn):
            return
        if self.ended_at is None:
            self.ended_at = night.time
            if not self.auto:
                self.best = max(self.best, night.score)
        if night.time - self.ended_at > 3.5:
            if self.auto:
                self.start_attract()
            elif night.dawn:
                seed = self.rng.randrange(10**6)
                self.start_night(Night(seed, night.number + 1, night.score))

    def show_events(self) -> None:
        for name, ship in self.night.events:
            if name == "lightning":
                self.strike()
            elif not self.auto:
                self.say("a ship is lost" if name == "lost" else f"+{WORTH[ship.kind]}")
        self.night.events.clear()

    def strike(self) -> None:
        """A bolt: a broken line of characters, from the top to the horizon."""
        w = self.view_size[0]
        column, self.bolt = self.rng.randrange(w // 8, w - w // 8), []
        for row in range(self.horizon_row):
            way = self.rng.choice((-1, 0, 1, 1) if row % 5 < 3 else (-1, -1, 0))
            self.bolt.append((row, column, "╱│╲"[way + 1]))
            column += way

    def move_camera(self) -> None:
        size = (max(self.size.width, 3), max(self.size.height, 3))
        if size != self.view_size:
            self.view_size = w, h = size
            aspect = w / (h * self.camera.character_factor)
            # A narrow view must still show most of the sea.
            fov = 2 * atan(tan(FOV / 2) * max(1.0, 1.35 / aspect))
            self.camera.set_projectioninfo(
                fov_radians=fov * aspect, dist_min=0.3, dist_max=400
            )
            self.camera.move_at(EYE)
            self.camera.point_at(LOOK_AT)
            far = self.project(glm.vec3(0, 0, 95))
            self.horizon_row = min(h, max(2, int(far[1])))

    def project(self, place: glm.vec3) -> tuple[float, float, float]:
        """Column, row and depth."""
        clip = self.camera.perspective_matrix * self.camera.view_matrix_3D()
        at = clip * glm.vec4(place, 1.0)
        w, h = self.view_size
        column, row = (at.x / at.w + 1) * w / 2, (1 - at.y / at.w) * h / 2
        return column, row, at.z / at.w

    def show_light(self) -> None:
        night, h = self.night, self.view_size[1]
        tower, direction, cone_cos, reach = night.beam
        flash = night.flash**2 * (0.6 + 0.4 * sin(night.flash * 40))
        x, y, _ = self.project(LAMP)
        along = LAMP + glm.vec3(direction.x, 0, direction.y) * 3
        shaft = glm.vec2(*self.project(along)[:2]) - glm.vec2(x, y)
        shaft = glm.vec2(shaft.x * 0.5, shaft.y) * (40 / h)
        # Seen from the front, the shaft shrinks to a glare.
        side = min(1.0, glm.length(shaft) * 0.7)
        towards = max(0.0, glm.dot(direction, glm.normalize(EYE.xz - tower)))
        glare = towards ** (90 if night.focus else 40)
        self.set_uniforms(
            self.sea,
            u_dir=direction,
            u_cone=cone_cos,
            u_reach=reach,
            u_flash=flash,
            u_glare=glare,
        )
        self.set_uniforms(
            self.sky,
            u_lamp=glm.vec2(x, y),
            u_shaft=glm.normalize(shaft + glm.vec2(1e-4, 0)),
            u_edge=0.995 if night.focus else 0.97,
            u_side=side,
            u_flash=flash * 0.8,
            u_glare=glare,
        )
        self.set_uniforms(self.tower, u_flash=flash, u_glare=glare)
        for material, (x, z, r) in zip(self.rock_materials, night.rocks):
            self.set_uniforms(
                material, u_flash=flash, u_light=night.light(glm.vec2(x, z))
            )
        self.set_uniforms(self.rock_materials[-1], u_flash=flash, u_light=0.12)

    def set_uniforms(self, material: int, **uniforms) -> None:
        for name, value in uniforms.items():
            self.rc.material_buffer.set_shader_uniform(material, name, value)

    def before_render_step(self) -> None:
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(6, 6, 6)
        self.rc.drawing_buffer.set_bit_size_back(6, 6, 6)
        for material in (self.sea, self.sky, *self.rock_materials):
            self.rc.material_buffer.set_shader_time(material, self.time_since_start())

    # --- On the canvas ----------------------------------------------------------------

    def put(self, row: int, column: int, glyph: str, color, depth=0.0, dim=1.0) -> None:
        """Write one character over the scene, unless something nearer is there."""
        w, h = self.view_size
        if not (0 <= row < h and 0 <= column < w):
            return
        buffer = self.rc.drawing_buffer
        if buffer.get_depth_buffer_cell(row, column, 0)["depth"] < depth:
            return
        cell = buffer.get_canvas_cell(row, column)
        back = (*(int(cell[c] * dim) for c in ("b_r", "b_g", "b_b")), 255)
        buffer.set_canvas_cell(
            row, column, (*color, 255), back, find_glyph_indices_py(glyph)
        )

    def draw_ship(self, ship: Ship) -> None:
        night = self.night
        column, row, depth = self.project(glm.vec3(ship.x, 0.0, ship.z))
        # Rows covered by one unit: chooses the size of the sprite.
        unit = row - self.project(glm.vec3(ship.x, 1.0, ship.z))[1]
        sizes = self.sprites[ship.kind]
        size = sum(unit > limit for limit in (0.42, 0.75, 1.25))
        art = sizes[size][cos(ship.heading) < 0].split("\n")
        light = max(night.light(ship.place), 0.9 * night.flash**2)
        tone = 0.5 + 0.5 * light
        color = tuple(int(v * tone) for v in (255, 240, 205))
        sunk = int((night.time - ship.since) * 2.5) if ship.state == "lost" else 0
        # Ships sit on the sea, which is as deep as they are.
        depth -= 0.0008
        width = max(map(len, art))
        left, top = round(column - width / 2), int(row) - len(art) + 1 + sunk
        for r, line in enumerate(art[: max(0, len(art) - sunk)]):
            for c, char in enumerate(line):
                # Inside the outline, the ship hides the waves.
                if line[: c + 1].strip() and line[c:].strip():
                    self.put(top + r, left + c, char, color, depth, 0.6)
        middle = int(column)
        if ship.state == "lost":
            for i in range(5):
                glyph = "*+."[(int(night.time * 8) + i) % 3]
                self.put(int(row), middle + 2 * i - 4, glyph, RED, depth)
            return
        if ship.state == "saved":
            self.put(top - 1, middle, "♥", GREEN)
            return
        lantern = GREEN if ship.sees > 0 else GOLD
        near = night.time_to_rock(ship, ship.heading) / SPEED[ship.kind] < 4
        if ship.sees <= 0 and near and night.time % 0.5 < 0.3:
            self.put(top - 1, middle, "!", RED)
        else:
            self.put(top - 1, middle, "•", lantern, depth)

    def post_render_step(self) -> None:
        night, h = self.night, self.view_size[1]
        if night.flash > 0.45:
            for row, column, glyph in self.bolt:
                self.put(row, column, glyph, (255, 255, 255), 0.9)
        x, y, depth = self.project(LAMP)
        self.put(int(y), int(x), "*", (255, 245, 200), depth)
        for ship in sorted(night.ships, key=lambda s: -s.z):
            self.draw_ship(ship)
        # Texts from row 1: the frame rate bar of the launcher covers row 0.
        if self.auto:
            self.write(
                1, ("STORM KEEPER  ", GOLD), ("press a key to keep the light", WHITE)
            )
            return
        oil = round(night.oil * 6)
        horn = "HORN" if night.horn_ready <= 0 else f"horn {night.horn_ready:.0f}"
        self.write(
            1,
            (f"NIGHT {night.number}  ", GOLD),
            (f"SAVED {night.saved}  ", GREEN),
            (f"LOST {night.lost}/{MAX_LOST}  ", RED if night.lost else GREY),
            ("OIL ", WHITE),
            ("▓" * oil + "░" * (6 - oil) + "  ", GOLD if night.focus else GREY),
            (horn, WHITE if night.horn_ready <= 0 else GREY),
        )
        if night.over:
            self.center(h // 2 - 1, "THE NIGHT IS OVER", RED)
            self.center(h // 2 + 1, f"score {night.score}   best {self.best}", WHITE)
            self.center(h // 2 + 2, "space: start again", GREY)
        elif night.dawn:
            self.center(h // 2 - 1, "DAWN", GOLD)
            self.center(h // 2 + 1, f"{night.saved} ships in the harbour", WHITE)
        elif night.time < self.message_until:
            self.center(3, self.message, GOLD)

    def center(self, row: int, text: str, color) -> None:
        column = (self.view_size[0] - len(text)) // 2 - 1
        self.rc.draw_text(row, max(0, column), f" {text} ", color, BACK)

    def write(self, row: int, *parts) -> None:
        """Write ``(text, color)`` parts one after the other."""
        column = 1
        for text, color in parts:
            self.rc.draw_text(row, column, text, color, BACK)
            column += len(text)


# --- Meshes --------------------------------------------------------------------------


def mesh_of(quads) -> TT3DPolygon:
    """Mesh from ``(corners, uvs)``, seen from where the corners are counter-clockwise."""
    mesh = TT3DPolygon()
    for corners, uvs in quads:
        first = len(mesh.vertex_list)
        mesh.vertex_list += [Point3D(*p) for p in corners]
        uv = [Point2D(*p) for p in uvs]
        for a, b, c in ((0, 1, 2), (0, 2, 3)):
            mesh.triangles.append((first + a, first + b, first + c))
            mesh.uvmap.append((uv[a], uv[b], uv[c]))
    return mesh


def sea_mesh() -> TT3DPolygon:
    """The sea, flat. Its UVs are the coordinates of the game."""
    x, near, far = 110.0, -16.0, 95.0
    flat = ((-x, near), (x, near), (x, far), (-x, far))
    return mesh_of([([(a, 0, b) for a, b in flat], flat)])


def cone(bottom: float, top: float, low: float, high: float, sides: int) -> TT3DPolygon:
    """The side of a cut cone, seen from the outside."""
    quads = []
    for i in range(sides):
        u0, u1 = i / sides, (i + 1) / sides
        corners = [
            (r * cos(-2 * pi * u), y, r * sin(-2 * pi * u))
            for u, r, y in (
                (u0, bottom, low),
                (u1, bottom, low),
                (u1, top, high),
                (u0, top, high),
            )
        ]
        quads.append((corners[::-1], ((u0, 1), (u1, 1), (u1, 0), (u0, 0))))
    return mesh_of(quads)


class StormKeeperApp(App):
    TITLE = "tt3de storm keeper"
    SUB_TITLE = "mouse: aim the beam · space: focus · h: foghorn"

    def compose(self) -> ComposeResult:
        yield Header()
        yield StormKeeper()


if __name__ == "__main__":
    app = StormKeeperApp()
    app._disable_tooltips = True
    app.run()
