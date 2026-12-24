# -*- coding: utf-8 -*-
"""Glyph well: a tube shooter. Things climb a bottomless well of code to get you.

- **left / right**, or the **mouse** around the center: change lane;
- **space**, or a **click** (hold it to keep firing): fire;
- **x**: superzapper, clears the well once per wave;
- **p**: pause, **r**: restart.

Red ones climb, then walk along the rim towards you. Yellow ones split in two. Green ones
come and go, and leave a spike in their lane: it only hurts when you dive to the next
wave, so shoot it down before, or dive in another lane. Hits in a row are worth up to
eight times more, until two seconds go by without one.

How it works: the well is one tube and one shader, which reads the lane and the depth
from the UV: borders, rings, letters, spikes, and the light of your lane. Enemies are
octahedra of eight triangles; shots and sparks are points moved by a formula.

Run:
    uv run python demos/3d/glyph_well.py

Expected performance (``scripts/dev_demo_bench.py``, release build, Apple silicon):
median 0.86 ms and p99 1.35 ms per frame at 120x40, 1.20 ms and 1.70 ms at 200x56.
The budget is a p99 of 2 ms at 120x40.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import atan, atan2, cos, pi, sin, tan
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

DEMO_TAGS = (
    "game",
    "interactive",
    "ttsl",
    "glyphs",
    "textures",
    "transparency",
    "text",
)

# --- Shaders -------------------------------------------------------------------------

TUBE_SRC = """
def tube(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    z: float = tt_TexCoord0.y
    d: float = length(tt_ViewPos)
    f: float = 1.0 / (1.0 + 0.0016 * d * d)
    a: float = tt_TexCoord0.x
    lane: float = floor(a)
    e: float = abs(a - lane - 0.5)
    hot: float = 0.0
    if abs(lane - u_lane) < 0.5 and z > 0.0:
        hot = 0.75
    # A bright ring runs down the well at each hit; the superzapper is a stronger one.
    ring: float = max(0.0, 1.0 - abs(z - u_pulse.x) * 0.3) * u_pulse.y
    k: float = (0.60 + hot) * f + ring
    if z < 0.0:
        k = k * 0.5
    c: vec3 = mix(u_near, u_far, clamp(z * 0.04, 0.0, 1.0)) * k
    m: float = 0.10 + 0.22 * hot + 0.3 * ring
    b: vec4 = vec4(c.x * m, c.y * m, c.z * m + 0.03 * f, 1.0)
    front: vec4 = vec4(c.x, c.y, c.z, 1.0)
    if e < 0.09:
        tip: float = 999.0
        for i in range(16):
            if abs(lane - float(i)) < 0.5:
                tip = u_spike[i]
        if z > tip:
            s: float = 0.35 + 0.65 * f
            return (vec4(0.45 * s, s, 0.5 * s, 1.0), vec4(0.05, 0.30 * s, 0.08, 1.0), u_bar)
    if abs(z) < 0.35:
        return (vec4(0.9, 0.85, 1.0, 1.0), b, u_ring)
    if e > 0.455:
        return (front, b, u_edge)
    y: float = z * 0.25 + u_scroll
    if fract(y) < 0.13:
        return (front, b, u_ring)
    h: float = fract(sin(dot(vec2(lane + floor(a * 4.0) * 3.0, floor(y * 7.0)), vec2(12.9898, 78.233))) * 43758.547)
    if h > 0.76:
        return (vec4(c.x * 0.5, c.y * 0.5, c.z * 0.5, 1.0), b, u_zero + int(fract(h * 37.0) * 74.0))
    return (front, b, u_space)
"""

ENEMY_SRC = """
def enemy(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    n: vec3 = normalize(tt_Normal)
    l: float = clamp(0.55 + 0.55 * abs(n.y) + 0.12 * sin(tt_Time * 9.0), 0.0, 0.99)
    s: vec4 = tt_texture(u_ramp, vec2(l, 0.5))
    k: float = 0.65 + 0.45 * l
    b: float = 0.22 + 0.25 * l
    return (vec4(u_color.x * k, u_color.y * k, u_color.z * k, 1.0), vec4(u_color.x * b, u_color.y * b, u_color.z * b, 1.0), int(s.w * 255.0 + 0.5))
"""

SHIP_SRC = """
def ship(tt_TexCoord0: vec2) -> tuple[vec4, vec4, int]:
    c: vec3 = mix(vec3(0.25, 0.85, 1.0), vec3(1.0, 1.0, 0.75), tt_TexCoord0.x)
    # Blinks while nothing can hurt it.
    k: float = 1.0 - 0.6 * u_blink * clamp(sin(tt_Time * 25.0) * 4.0, 0.0, 1.0)
    front: vec4 = vec4(c.x * k, c.y * k, c.z * k, 1.0)
    return (front, vec4(c.x * 0.7 * k, c.y * 0.7 * k, c.z * 0.7 * k, 1.0), u_plate)
"""
OVERLAY = {"blend_mode": "alpha_blend", "glyph_policy": "replace_from_shader"}

# --- Rules ---------------------------------------------------------------------------

LANES = 16
DEPTH = 44.0  # the bottom, where enemies appear
LIVES = 3
CLIMBER, SPLITTER, WEAVER = range(3)
POINTS = (150, 100, 200)
MAX_SHOTS, SHOT_SPEED, FIRE_EVERY = 10, 75.0, 0.12
RIM_STEP = 0.55  # seconds to walk one lane along the rim
CHAIN_TIME = 2.0
DIVE_TIME = 2.6
SAFE_TIME = 1.6  # after losing a life


@dataclass
class Enemy:
    kind: int
    lane: int
    z: float
    came_from: float  # lane it walks from
    walk: float = 1.0  # 1 when it stands in its lane
    wait: float = 0.0
    back: bool = False  # weavers: on the way down

    @property
    def place(self) -> float:
        """Lane where it is drawn, between two of them while it walks."""
        step = (self.lane - self.came_from + LANES / 2) % LANES - LANES / 2
        return self.came_from + step * self.walk


def lane_gap(a: float, b: float) -> float:
    """Signed number of lanes from ``a`` to ``b``, the short way round."""
    return (b - a + LANES / 2) % LANES - LANES / 2


class Game:
    """The rules, without any drawing. ``events`` tells what happened in a step."""

    def __init__(self, seed: int, wave: int = 1) -> None:
        self.rng = Random(seed)
        self.score, self.lives = 0, LIVES
        self.chain, self.chain_left = 0, 0.0
        self.lane = 12  # at the bottom of the screen
        self.safe = 0.0
        self.over = False
        self.events: list[tuple[str, float, float, int]] = []  # name, lane, z, kind
        self.start_wave(wave)

    def start_wave(self, wave: int) -> None:
        self.wave = wave
        self.to_come = 7 + 3 * wave
        self.next_in = 0.3
        self.enemies: list[Enemy] = []
        self.shots: list[list[float]] = []  # lane, depth
        self.spikes = [DEPTH + 9.0] * LANES  # depth of the tip
        self.zapper = True
        self.dive: float | None = None  # 0 to 1 on the way to the next wave

    @property
    def multiplier(self) -> int:
        return min(8, max(1, self.chain))

    @property
    def speed(self) -> float:
        return 6.5 + 1.1 * min(self.wave, 12)

    def fire(self) -> None:
        if len(self.shots) < MAX_SHOTS and not self.over:
            depth = 0.0 if self.dive is None else self.ship_z
            self.shots.append([self.lane, depth])

    def zap(self) -> bool:
        if not self.zapper or self.over or self.dive is not None:
            return False
        self.zapper = False
        self.events.append(("zap", self.lane, 0.0, 0))
        for enemy in self.enemies:
            self.score += POINTS[enemy.kind]
            self.events.append(("hit", enemy.place, enemy.z, enemy.kind))
        self.enemies.clear()
        return True

    @property
    def ship_z(self) -> float:
        return 0.0 if self.dive is None else self.dive**2.2 * (DEPTH + 4)

    def step(self, dt: float) -> None:
        self.safe = max(0.0, self.safe - dt)
        self.chain_left -= dt
        if self.chain_left <= 0:
            self.chain = 0
        if self.over:
            return
        if self.dive is None:
            self.spawn(dt)
            for enemy in list(self.enemies):
                self.move(enemy, dt)
        self.move_shots(dt)
        if self.dive is not None:
            self.dive += dt / DIVE_TIME
            if self.ship_z > self.spikes[self.lane] and self.safe <= 0:
                self.spikes[self.lane] = DEPTH + 9
                self.lose_life()
            if self.dive >= 1 and not self.over:
                self.score += 500 * self.wave
                self.start_wave(self.wave + 1)
                self.events.append(("wave", 0, 0.0, 0))
        elif not self.to_come and not self.enemies and not self.over:
            self.dive = 0.0
            self.events.append(("dive", 0, 0.0, 0))

    def spawn(self, dt: float) -> None:
        self.next_in -= dt
        if self.next_in > 0 or not self.to_come or len(self.enemies) >= 14:
            return
        self.next_in = max(0.32, 1.0 - 0.09 * self.wave) * self.rng.uniform(0.6, 1.4)
        self.to_come -= 1
        kind = CLIMBER
        if self.wave > 1:
            kind = self.rng.choice((CLIMBER, CLIMBER, SPLITTER, WEAVER))
        lane = self.rng.randrange(LANES)
        self.enemies.append(Enemy(kind, lane, DEPTH, lane))

    def move(self, enemy: Enemy, dt: float) -> None:
        if enemy.walk < 1:
            enemy.walk = min(1.0, enemy.walk + dt / RIM_STEP)
            if enemy.z > 0:
                enemy.z = max(0.0, enemy.z - self.speed * dt * 0.5)
            return
        if enemy.kind == WEAVER:
            enemy.z += self.speed * 1.5 * dt * (1 if enemy.back else -1)
            self.spikes[enemy.lane] = min(self.spikes[enemy.lane], enemy.z)
            if enemy.back and enemy.z >= DEPTH:
                enemy.kind, enemy.back = CLIMBER, False
            elif not enemy.back and enemy.z < 14:
                enemy.back = True
                self.walk(enemy, self.rng.choice((-1, 1)))
            return
        enemy.z = max(0.0, enemy.z - self.speed * dt)
        if enemy.z > 0:
            return
        if enemy.kind == SPLITTER:
            self.enemies.remove(enemy)
            self.split(enemy)
        elif enemy.lane == self.lane:
            if self.safe <= 0:
                self.lose_life()
        else:
            enemy.wait += dt
            if enemy.wait > 0.25:
                enemy.wait = 0.0
                self.walk(enemy, 1 if lane_gap(enemy.lane, self.lane) > 0 else -1)

    def walk(self, enemy: Enemy, way: int) -> None:
        enemy.came_from, enemy.walk = enemy.lane, 0.0
        enemy.lane = (enemy.lane + way) % LANES

    def split(self, enemy: Enemy) -> None:
        for way in (-1, 1):
            child = Enemy(CLIMBER, enemy.lane, enemy.z, enemy.lane)
            self.walk(child, way)
            self.enemies.append(child)

    def move_shots(self, dt: float) -> None:
        travel = SHOT_SPEED * dt
        for shot in list(self.shots):
            lane, start = shot
            shot[1] += travel
            targets = [
                e
                for e in self.enemies
                if e.lane == lane and start - 1.5 <= e.z <= shot[1] + 1
            ]
            if targets:
                self.shots.remove(shot)
                self.hit(min(targets, key=lambda e: e.z))
            elif shot[1] >= self.spikes[lane]:
                self.shots.remove(shot)
                self.score += 10
                self.events.append(("spike", lane, self.spikes[lane], WEAVER))
                self.spikes[lane] += 9
            elif shot[1] > DEPTH:
                self.shots.remove(shot)

    def hit(self, enemy: Enemy) -> None:
        self.chain += 1
        self.chain_left = CHAIN_TIME
        self.score += POINTS[enemy.kind] * self.multiplier
        self.enemies.remove(enemy)
        self.events.append(("hit", enemy.place, enemy.z, enemy.kind))
        if enemy.kind == SPLITTER:
            self.split(enemy)

    def lose_life(self) -> None:
        self.lives -= 1
        self.safe, self.chain = SAFE_TIME, 0
        self.events.append(("death", self.lane, self.ship_z, 0))
        self.over = self.lives == 0
        # The others start again from the bottom.
        self.to_come += len(self.enemies)
        self.enemies.clear()
        self.next_in = 1.0


# --- View ----------------------------------------------------------------------------

RADIUS = 5.0
MOUTH = -5.0  # the tube starts behind the ship
EYE = -7.0
FOV = glm.radians(75)
ENEMY_POOL, SPARKS = 28, 60
IDLE = 20.0
WHITE, GREY, GOLD, RED = (
    (240, 240, 245),
    (140, 140, 165),
    (255, 225, 120),
    (255, 95, 95),
)
BACK = (6, 4, 14)  # behind the texts
AWAY = glm.translate(glm.vec3(0, 0, -200))
ENEMY_COLORS = ((1.0, 0.30, 0.22), (1.0, 0.88, 0.2), (0.35, 1.0, 0.45))
# Colors of the walls, at the rim and in the depth, one pair for each wave.
PALETTES = (
    ((0.95, 0.25, 0.9), (0.2, 0.8, 1.0)),
    ((0.25, 0.55, 1.0), (0.3, 1.0, 0.8)),
    ((0.65, 0.35, 1.0), (1.0, 0.35, 0.6)),
    ((0.15, 0.8, 0.75), (0.35, 0.4, 1.0)),
    ((0.95, 0.45, 0.25), (0.75, 0.25, 1.0)),
)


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


class GlyphWell(TT3DViewStandAlone):
    BINDINGS = [
        Binding("left", "step(-1)", "Left"),
        Binding("right", "step(1)", "Right"),
        Binding("space", "fire", "Fire"),
        Binding("x", "zap", "Superzapper"),
        Binding("p", "pause", "Pause"),
        Binding("r", "restart", "Restart"),
    ]

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, transform_buffer_size=256, **kwargs)

    def compose(self) -> ComposeResult:
        yield GameFooter(show_command_palette=False)

    def initialize(self) -> None:
        # Slot 0 is what empty cells sample, so it must stay a plain static fill.
        space = find_glyph_indices_py(" ")
        self.rc.material_buffer.add_static((0, 0, 0), (0, 0, 0), space)
        self.tube = self.add_shader(
            *(TUBE_SRC, "tube"),
            arrays={"u_spike": [DEPTH + 9.0] * LANES},
            u_lane=0.0,
            u_scroll=0.0,
            u_pulse=glm.vec2(0),
            u_near=glm.vec3(PALETTES[0][0]),
            u_far=glm.vec3(PALETTES[0][1]),
            u_edge=find_glyph_indices_py("║"),
            u_ring=find_glyph_indices_py("═"),
            u_bar=find_glyph_indices_py("│"),
            u_zero=find_glyph_indices_py("0"),
            u_space=space,
        )
        self.add(tube_mesh(), self.tube)
        ramp = self.rc.texture_buffer.add_text_texture(["-=+*#%@"])
        self.enemy_materials = [
            self.add_shader(ENEMY_SRC, "enemy", u_ramp=ramp, u_color=glm.vec3(color))
            for color in ENEMY_COLORS
        ]
        self.pool = [
            self.add(Prefab3D.latlong_uv_sphere(0.85, 2, 4), self.enemy_materials[0])
            for _ in range(ENEMY_POOL)
        ]
        self.ship_material = self.add_shader(
            SHIP_SRC, "ship", u_blink=0.0, u_plate=find_glyph_indices_py("=")
        )
        self.ship = self.add(ship_mesh(), self.ship_material)
        shot = self.point_material("♦", (255, 255, 170))
        self.shot_points = [self.add_point(shot) for _ in range(MAX_SHOTS)]
        self.spark_materials = [
            [
                self.point_material(glyph, tuple(int(255 * v) for v in color))
                for glyph in "*+."
            ]
            for color in (*ENEMY_COLORS, (0.6, 0.95, 1.0))
        ]
        self.spark_points = [
            self.add_point(self.spark_materials[0][0]) for _ in range(SPARKS)
        ]

        self.view_size = (0, 0)
        self.rng = Random(3)
        self.best = 0
        self.last_input = 0.0
        self.new_game(auto=True)

    def new_game(self, auto: bool) -> None:
        self.auto = auto
        # The attract mode shows a wave with every kind of enemy.
        self.game = Game(self.rng.randrange(10**6), wave=3 if auto else 1)
        self.clock = 0.0  # time of the game: stops with the pause
        self.paused = False
        self.firing = False  # mouse button down
        self.next_fire = 0.0
        self.next_think = 0.0
        self.turn = float(self.game.lane)  # where the ship is drawn, in lanes
        self.scroll = 0.0
        self.pulse, self.pulse_power = 0.0, 0.0
        self.shake = 0.0
        self.sparks: list[tuple[glm.vec3, glm.vec3, float, int]] = []
        self.message, self.message_until = "", 0.0
        self.over_at = 0.0
        if not auto:
            self.say("WAVE 1")

    def add(self, shape: TT3DPolygon, material: int) -> TT3DPolygon:
        shape.material_id = material
        self.rc.append_root(shape)
        return shape

    def add_point(self, material: int):
        point = Prefab3D.unitary_Point()
        point.material_id, point.transparent = material, True
        point.local_transform = AWAY
        self.rc.append_root(point)
        return point

    def point_material(self, glyph: str, color) -> int:
        """Colored glyph over the scene: the cell keeps its background color."""
        cell = materials.StaticColorPy(
            *(True, False, True, (*color, 255), (0, 0, 0, 0)),
            find_glyph_indices_py(glyph),
            **OVERLAY,
        )
        return self.rc.material_buffer.add_static_color(cell)

    def add_shader(self, src: str, entry: str, arrays=None, **uniforms) -> int:
        types: dict = {name: type(value) for name, value in uniforms.items()}
        for name, values in (arrays or {}).items():
            types[name] = (type(values[0]), len(values))
        bytecode, regs = all_passes_compilation(
            src, entry, {GLOBAL_VAR_TT_TIME: float, **types}
        )
        for name, value in {**uniforms, **(arrays or {})}.items():
            regs.set_variable(name, value)
        shader = materials.ShaderPy(
            bytecode,
            default_glyph=0,
            time_f32_reg=regs.var_name_to_registers[GLOBAL_VAR_TT_TIME][1],
            register_seed=regs.get_register_list(),
            ssa_json=regs.ssa_json(),
        )
        return self.rc.material_buffer.add_shader(shader)

    # --- Input ------------------------------------------------------------------------

    def wake(self) -> bool:
        """Note an input. The first one only starts a game."""
        self.last_input = self.time_since_start()
        if self.auto:
            self.new_game(auto=False)
            return False
        return not self.paused

    def action_step(self, way: int) -> None:
        if self.wake():
            self.game.lane = (self.game.lane + way) % LANES

    def action_fire(self) -> None:
        if self.wake():
            # Not at once: the last shots of a lost game must not start a new one.
            if self.game.over and self.clock - self.over_at > 1.0:
                self.new_game(auto=False)
            self.game.fire()

    def action_zap(self) -> None:
        if self.wake():
            self.game.zap()

    def action_pause(self) -> None:
        paused = self.paused
        self.wake()
        self.paused = not paused and not self.game.over
        self.firing = False

    def action_restart(self) -> None:
        self.wake()
        self.new_game(auto=False)

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, events.MouseMove):
            self.last_input = self.time_since_start()
            if not self.auto and not self.paused:
                self.aim(event.x + 0.5, event.y + 0.5)
        elif isinstance(event, events.MouseDown):
            self.action_fire()
            self.aim(event.x + 0.5, event.y + 0.5)
            self.firing, self.next_fire = True, self.clock + FIRE_EVERY
            self.capture_mouse()
        elif isinstance(event, events.MouseUp):
            self.firing = False
            self.release_mouse()

    def aim(self, x: float, y: float) -> None:
        """Take the lane that the mouse points at, around the center of the rim."""
        column, row = self.cell_of(glm.vec3(0, 0, self.game.ship_z))
        right = (x - column) / self.camera.character_factor
        if abs(right) + abs(row - y) > 1.5:
            angle = atan2(row - y, right) / (2 * pi)
            self.game.lane = (
                int(angle * LANES) % LANES
                if angle >= 0
                else (int((angle + 1) * LANES) % LANES)
            )

    def cell_of(self, place: glm.vec3) -> tuple[float, float]:
        clip = self.camera.perspective_matrix * self.camera.view_matrix_3D()
        at = clip * glm.vec4(place, 1.0)
        w, h = self.view_size
        return (at.x / at.w + 1) * w / 2, (1 - at.y / at.w) * h / 2

    # --- Attract mode -----------------------------------------------------------------

    def play_alone(self) -> None:
        """Go to the most urgent lane, one step at a time, and shoot."""
        game = self.game
        if self.clock < self.next_think:
            return
        self.next_think = self.clock + 0.10
        if game.over:
            if self.clock - self.over_at > 4:
                self.new_game(auto=True)
            return
        if game.dive is not None:
            if game.spikes[game.lane] < DEPTH:
                game.fire()
            return
        near = [e for e in game.enemies if e.z < 26]
        if not near:
            return
        if len(near) >= 5 and self.clock > 5:
            game.zap()
            return
        goal = min(near, key=lambda e: e.z + 3 * abs(lane_gap(game.lane, e.lane)))
        gap = lane_gap(game.lane, goal.lane)
        if gap:
            game.lane = (game.lane + (1 if gap > 0 else -1)) % LANES
        if abs(gap) <= 1:
            game.fire()

    # --- Frame ------------------------------------------------------------------------

    def update_step(self, delta_time: float) -> None:
        dt = 0.0 if self.paused else min(delta_time, 0.1)
        self.clock += dt
        if not self.auto and self.time_since_start() - self.last_input > IDLE:
            self.new_game(auto=True)
        if self.auto:
            self.play_alone()
        elif self.firing and self.clock >= self.next_fire:
            self.last_input = self.time_since_start()
            self.next_fire = self.clock + FIRE_EVERY
            self.game.fire()
        self.game.step(dt)
        self.show_events()
        self.move_camera(dt)
        self.move_shapes(dt)

    def say(self, text: str, seconds: float = 1.6) -> None:
        self.message, self.message_until = text, self.clock + seconds

    def show_events(self) -> None:
        for name, lane, z, kind in self.game.events:
            if name in ("hit", "spike"):
                self.burst(self.place(lane, z), 12 if name == "hit" else 4, kind)
                if self.pulse_power < 1:
                    self.pulse, self.pulse_power = z, 0.35
            elif name == "zap":
                self.pulse, self.pulse_power = 0.0, 3.0
                self.shake = 0.3
            elif name == "death":
                self.burst(self.place(lane, z), 24, 3)
                self.pulse, self.pulse_power = z, 1.5
                self.shake = 0.5
                if self.game.over:
                    self.over_at = self.clock
                    if not self.auto:
                        self.best = max(self.best, self.game.score)
            elif name == "dive":
                self.say("DIVE!", 1.2)
            elif name == "wave":
                self.say(f"WAVE {self.game.wave}")
        self.game.events.clear()

    def burst(self, place: glm.vec3, count: int, color: int) -> None:
        for _ in range(count):
            speed = glm.vec3(*(self.rng.gauss(0, 1) for _ in range(3)))
            self.sparks.append((place, speed * 5, self.clock, color))
        del self.sparks[:-SPARKS]

    def place(self, lane: float, z: float, height: float = 0.9) -> glm.vec3:
        """Middle of a lane, at some height over the wall."""
        angle, r = (lane + 0.5) * 2 * pi / LANES, RADIUS - height
        return glm.vec3(cos(angle) * r, sin(angle) * r, z)

    def move_camera(self, dt: float) -> None:
        game = self.game
        self.turn += lane_gap(self.turn, game.lane) * min(1.0, dt * 18)
        w, h = max(self.size.width, 3), max(self.size.height, 3)
        self.view_size = (w, h)
        # The view opens wide in a dive: this gives the speed.
        dive = sin(pi * min(1.0, game.dive or 0.0))
        aspect = w / (h * self.camera.character_factor)
        fov = FOV + 0.55 * dive
        # A narrow view must still show the whole rim.
        fov = 2 * atan(tan(fov / 2) * max(1.0, 1.05 / aspect))
        self.camera.set_projectioninfo(
            fov_radians=fov * aspect, dist_min=0.3, dist_max=90
        )
        self.shake = max(0.0, self.shake - dt)
        shake = (
            glm.vec3(sin(self.clock * 71), cos(self.clock * 59), 0) * self.shake * 0.7
        )
        lean = self.place(self.turn, 0, RADIUS - 0.7)
        eye = glm.vec3(lean.x, lean.y, EYE + game.ship_z) + shake
        self.camera.move_at(eye)
        self.camera.point_at(glm.vec3(0, 0, eye.z + 30))

    def move_shapes(self, dt: float) -> None:
        game = self.game
        self.scroll = (self.scroll + dt * 0.5) % 1000
        self.pulse += dt * 55
        self.pulse_power = max(0.0, self.pulse_power - dt * 1.6)
        near, far = PALETTES[(game.wave - 1) % len(PALETTES)]
        self.set_uniforms(
            self.tube,
            u_lane=float(game.lane),
            u_scroll=self.scroll,
            u_pulse=glm.vec2(self.pulse, self.pulse_power),
            u_near=glm.vec3(near),
            u_far=glm.vec3(far),
            u_spike=[float(z) for z in game.spikes],
        )
        upright = glm.vec3(0, 0, 1)
        for i, shape in enumerate(self.pool):
            if i >= len(game.enemies):
                shape.set_local_transform(AWAY)
                continue
            enemy = game.enemies[i]
            shape.set_material_id(self.enemy_materials[enemy.kind])
            spin = self.clock * 3 + enemy.came_from
            pose = glm.translate(self.place(enemy.place, enemy.z, 1.0))
            pose = (
                pose * glm.rotate(spin, upright) * glm.rotate(spin, glm.vec3(1, 0, 0))
            )
            # Larger in the depth: a target must cover at least one cell.
            size = glm.vec3(1 + enemy.z * 0.03)
            shape.set_local_transform(pose * glm.scale(size))
        pose = AWAY
        if not game.over:
            angle = (self.turn + 0.5) * 2 * pi / LANES
            pose = glm.translate(self.place(self.turn, game.ship_z, 0.15))
            pose = pose * glm.rotate(angle + pi / 2, upright)
        self.ship.set_local_transform(pose)
        self.set_uniforms(self.ship_material, u_blink=float(game.safe > 0))
        for i, point in enumerate(self.shot_points):
            pose = AWAY
            if i < len(game.shots):
                pose = glm.translate(self.place(*game.shots[i], 0.9))
            point.set_local_transform(pose)
        for i, point in enumerate(self.spark_points):
            pose = AWAY
            if i < len(self.sparks):
                start, speed, born, color = self.sparks[i]
                age = self.clock - born
                if age < 0.8:
                    pose = glm.translate(start + speed * age * (1 - 0.4 * age))
                    point.set_material_id(self.spark_materials[color][int(age * 3.7)])
            point.set_local_transform(pose)

    def set_uniforms(self, material: int, **uniforms) -> None:
        for name, value in uniforms.items():
            self.rc.material_buffer.set_shader_uniform(material, name, value)

    def before_render_step(self) -> None:
        # Done every frame as a resize replaces the buffer.
        self.rc.drawing_buffer.set_bit_size_front(6, 6, 6)
        self.rc.drawing_buffer.set_bit_size_back(6, 6, 6)
        for material in (*self.enemy_materials, self.ship_material):
            self.rc.material_buffer.set_shader_time(material, self.clock)

    def post_render_step(self) -> None:
        # From row 1: the frame rate bar of the launcher covers row 0.
        game, h = self.game, self.view_size[1]
        if self.auto:
            self.write(1, ("GLYPH WELL  ", GOLD), ("press a key to play", WHITE))
            return
        self.write(
            1,
            (f"WAVE {game.wave}  ", GOLD),
            ("♥" * game.lives + " " * (LIVES - game.lives) + "  ", RED),
            (f"SCORE {game.score:06d}  ", WHITE),
            (f"x{game.multiplier}  ", GOLD if game.multiplier > 1 else GREY),
            ("ZAPPER" if game.zapper else "", (150, 255, 160)),
        )
        if game.over:
            self.center(h // 2 - 2, "GAME OVER", RED)
            self.center(h // 2, f"wave {game.wave}   score {game.score}", WHITE)
            self.center(h // 2 + 1, f"best {self.best}", GOLD)
            self.center(h // 2 + 3, "space: play again", GREY)
        elif self.paused:
            self.center(h // 2, "PAUSE", GOLD)
        elif self.clock < self.message_until:
            self.center(h // 2 - 3, self.message, GOLD)

    def center(self, row: int, text: str, color) -> None:
        column = (self.view_size[0] - len(text)) // 2 - 1
        self.rc.draw_text(row, max(0, column), f" {text} ", color, BACK)

    def write(self, row: int, *parts) -> None:
        """Write ``(text, color)`` parts one after the other."""
        column = 1
        for text, color in parts:
            if text:
                self.rc.draw_text(row, column, text, color, BACK)
            column += len(text)


def mesh_of(quads) -> TT3DPolygon:
    """Mesh from ``(corners, uvs)``, seen from where the corners are counter-clockwise."""
    mesh = TT3DPolygon()
    for corners, uvs in quads:
        first = len(mesh.vertex_list)
        mesh.vertex_list += [Point3D(*p) for p in corners]
        uv = [Point2D(*p) for p in uvs]
        for a, b, c in ((0, 1, 2), (0, 2, 3))[: len(corners) - 2]:
            mesh.triangles.append((first + a, first + b, first + c))
            mesh.uvmap.append((uv[a], uv[b], uv[c]))
    return mesh


def tube_mesh() -> TT3DPolygon:
    """The well, seen from the inside. UVs are the lane and the depth."""
    rings = [MOUTH, 0, 4, 10, 18, 28, 40, DEPTH + 8]
    quads = []
    for i in range(LANES * 2):
        a, b = i / 2, (i + 1) / 2
        (xa, ya), (xb, yb) = (
            (RADIUS * cos(v * 2 * pi / LANES), RADIUS * sin(v * 2 * pi / LANES))
            for v in (a, b)
        )
        for z0, z1 in zip(rings, rings[1:]):
            corners = ((xa, ya, z0), (xb, yb, z0), (xb, yb, z1), (xa, ya, z1))
            quads.append((corners, ((a, z0), (b, z0), (b, z1), (a, z1))))
    return mesh_of(quads)


def ship_mesh() -> TT3DPolygon:
    """A claw that fills its lane, flat, facing the camera; +y is towards the axis."""
    wing = [(-0.95, 0.0), (-0.3, -0.05), (-0.25, 0.4), (-0.85, 0.75)]
    hull = [(-0.3, -0.05), (0.3, -0.05), (0.12, 0.95), (-0.12, 0.95)]
    other = [(-x, y) for x, y in reversed(wing)]
    return mesh_of(
        ([(x, y, 0) for x, y in part], [(tone, 0.5)] * 4)
        for part, tone in ((wing, 0.0), (hull, 1.0), (other, 0.0))
    )


class GlyphWellApp(App):
    TITLE = "tt3de glyph well"
    SUB_TITLE = "left / right or mouse: aim · space or click: fire · x: superzapper"

    def compose(self) -> ComposeResult:
        yield Header()
        yield GlyphWell()


if __name__ == "__main__":
    app = GlyphWellApp()
    app._disable_tooltips = True
    app.run()
