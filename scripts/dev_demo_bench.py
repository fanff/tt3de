# -*- coding: utf-8 -*-
"""
Dev-only helper: benchmark one demo frame by frame, without displaying it.

The demo is loaded the same way ``demos/all.py`` does (exactly one
``TT3DViewStandAlone`` subclass in the file, or a ``build_demo_widget``
factory), mounted in a headless Textual app of a chosen size, and then driven
frame by frame with a simulated clock. Each frame is split into phases so you
can see where the time goes, not just how long the frame took.

Examples (repo root):

    uv run python scripts/dev_demo_bench.py demos/3d/lantern_lake.py
    uv run python scripts/dev_demo_bench.py 3d/lantern_lake --seconds 30
    uv run python scripts/dev_demo_bench.py 3d/city_02 --size 80x24 --size 200x56
    uv run python scripts/dev_demo_bench.py 3d/dust --frames 500 --json artifacts/dust.json

What is measured: the scene code (``update_step`` and the two render hooks),
the engine (``rc.render``, broken down by stage) and the conversion of the
canvas to Textual strips. What is *not* measured: Textual's compositor and the
terminal write, which come on top in a real run.

This file lives under scripts/ — it is NOT installed via the published wheel.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import inspect
import json
import math
import os
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter, perf_counter_ns
from typing import Callable

from textual.app import App, ComposeResult
from textual.geometry import Region
from textual.widget import Widget

import tt3de.render_context_rust as rc_module
from tt3de.textual.rendering_switch import DualRenderingView
from tt3de.textual_standalone import TT3DViewStandAlone


REPO_ROOT = Path(__file__).resolve().parent.parent

# Stages timed inside ``rc.render``; "render_other" is what is left over
# (camera matrices, light update).
RENDER_STAGES = (
    "scene_sync",
    "primitives",
    "raster_opaque",
    "shade_opaque",
    "raster_transp",
    "shade_transp",
    "render_other",
)
# Top-level phases, in frame order. They add up to "frame".
FRAME_PHASES = (
    "update_step",
    "before_render",
    "clear",
    "render",
    "post_render",
    "to_textual",
)

PHASE_HINTS = {
    "update_step": "your update_step (Python): cache what does not change, "
    "avoid rebuilding nodes or buffers every frame",
    "before_render": "your before_render_step (Python): keep per-frame uniform / "
    "buffer updates minimal",
    "post_render": "your post_render_step (Python)",
    "clear": "canvas clear: scales with the view size only",
    "scene_sync": "Python walk of the whole node tree every frame: use fewer or "
    "flatter nodes, and only set transforms that really change",
    "primitives": "vertex transform and clipping: scales with the triangle count, "
    "so reduce geometry or drop meshes that are off screen",
    "raster_opaque": "opaque rasterization: scales with covered cells and overdraw",
    "shade_opaque": "opaque shading (multi-threaded): scales with the view size and "
    "shader cost, so simplify shaders, lights and texture lookups",
    "raster_transp": "transparent rasterization: scales with covered cells and the "
    "number of transparent layers",
    "shade_transp": "transparent shading runs on a single thread: shrink the "
    "transparent area or simplify its shader",
    "render_other": "camera matrices and light update",
    "to_textual": "canvas to Textual strips: scales with the view size and with the "
    "number of color changes along the rows (a higher set_bit_size depth makes more)",
}


# --------------------------------------------------------------------------
# Loading the demo (same conventions as demos/all.py)
# --------------------------------------------------------------------------


def load_launcher():
    """Import ``demos/all.py`` so the benchmark resolves demos exactly like it."""
    name = "tt3de_demo_launcher_host"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / "demos" / "all.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # dataclasses resolve ``__module__`` during exec
    spec.loader.exec_module(mod)
    return mod


def resolve_demo_path(ref: str) -> Path:
    """Accept ``demos/3d/x.py``, ``3d/x.py`` or ``3d/x``."""
    tried = []
    for base in (Path.cwd(), REPO_ROOT, REPO_ROOT / "demos"):
        for suffix in ("", ".py"):
            candidate = (base / (ref + suffix)).resolve()
            tried.append(candidate)
            if candidate.is_file():
                return candidate
    raise SystemExit(
        f"Demo not found: {ref!r}. Tried:\n  "
        + "\n  ".join(dict.fromkeys(map(str, tried)))
    )


@dataclass
class LoadedDemo:
    label: str
    module: object
    factory: Callable[[], Widget]
    import_seconds: float


def load_demo(path: Path, view_name: str | None) -> LoadedDemo:
    launcher = load_launcher()
    label = f"{path.parent.name}/{path.name}"
    t0 = perf_counter()
    module = launcher.load_demo_module(path.parent.name, path)
    import_seconds = perf_counter() - t0

    if view_name is not None:
        cls = getattr(module, view_name, None)
        if not (inspect.isclass(cls) and issubclass(cls, TT3DViewStandAlone)):
            raise SystemExit(
                f"{label}: --view {view_name!r} is not a TT3DViewStandAlone class."
            )
        return LoadedDemo(label, module, cls, import_seconds)

    factory, factory_err = launcher.find_launcher_widget_factory(module)
    if factory_err:
        raise SystemExit(f"{label}: {factory_err}")
    if factory is not None:
        return LoadedDemo(label, module, factory, import_seconds)
    cls, err = launcher.find_standalone_view_class(module)
    if cls is None:
        raise SystemExit(f"{label}: {err} Use --view ClassName to pick one.")
    return LoadedDemo(label, module, cls, import_seconds)


# --------------------------------------------------------------------------
# Instrumentation
# --------------------------------------------------------------------------


class SimClock:
    """Simulated time, so frame N always shows the same moment of the scene."""

    def __init__(self) -> None:
        self.t = 0.0


@contextmanager
def simulated_time(module, view: TT3DViewStandAlone, clock: SimClock):
    """
    Make the demo read the simulated clock.

    Covers ``view.time_since_start()`` and clock functions the demo imported by
    name (``from time import time``). ``time.time()`` through the module object
    is not redirected.
    """
    saved = {}
    for name, value in list(vars(module).items()):
        if value in (time.time, time.perf_counter, time.monotonic):
            saved[name] = value
            base = value()
            setattr(module, name, lambda base=base: base + clock.t)
    view.time_since_start = lambda: clock.t  # type: ignore[method-assign]
    try:
        yield
    finally:
        for name, value in saved.items():
            setattr(module, name, value)
        del view.time_since_start


class StageProbe:
    """Accumulates nanoseconds spent in the stages of ``rc.render``."""

    def __init__(self) -> None:
        self.ns: dict[str, int] = dict.fromkeys(RENDER_STAGES[:-1], 0)

    def reset(self) -> None:
        for key in self.ns:
            self.ns[key] = 0

    def timed(self, fn, stage: str, per_pass: bool = False):
        ns = self.ns

        def wrapper(*args, **kwargs):
            key = stage
            if per_pass:
                transparent = kwargs.get("pass_filter") == "transparent"
                key = f"{stage}_{'transp' if transparent else 'opaque'}"
            t0 = perf_counter_ns()
            try:
                return fn(*args, **kwargs)
            finally:
                ns[key] += perf_counter_ns() - t0

        return wrapper


@contextmanager
def instrumented_render(view: TT3DViewStandAlone, probe: StageProbe):
    """Time the engine calls ``RustRenderContext.render`` makes, stage by stage."""
    targets = {
        "build_primitives_py": ("primitives", False),
        "raster_all_py": ("raster", True),
        "apply_material_py": ("shade", True),
        "apply_material_py_parallel": ("shade", True),
    }
    saved = {name: getattr(rc_module, name) for name in targets}
    for name, (stage, per_pass) in targets.items():
        setattr(rc_module, name, probe.timed(saved[name], stage, per_pass))
    view.rc.process_dirty = probe.timed(view.rc.process_dirty, "scene_sync")
    try:
        yield
    finally:
        for name, fn in saved.items():
            setattr(rc_module, name, fn)
        del view.rc.process_dirty


# --------------------------------------------------------------------------
# Running
# --------------------------------------------------------------------------


@dataclass
class RunResult:
    label: str
    view_name: str
    terminal_size: tuple[int, int]
    view_size: tuple[int, int]
    frames: int
    warmup: int
    dt: float
    target_dt: float | None
    import_seconds: float
    build_seconds: float
    wall_seconds: float
    scene: dict[str, int]
    # phase name -> one duration in milliseconds per measured frame
    samples: dict[str, list[float]] = field(default_factory=dict)
    primitives: list[int] = field(default_factory=list)


class BenchHostApp(App[None]):
    """Minimal host: the demo widget fills the (headless) terminal."""

    def __init__(self, factory: Callable[[], Widget]) -> None:
        super().__init__()
        self._factory = factory
        self.build_seconds = 0.0

    def compose(self) -> ComposeResult:
        t0 = perf_counter()
        widget = self._factory()
        self.build_seconds = perf_counter() - t0
        yield widget


def scene_counts(rc) -> dict[str, int]:
    return {
        "vertices_3d": rc.vertex_buffer.get_3d_len(),
        "vertices_2d": rc.vertex_buffer.get_2d_len(),
        "geometries": rc.geometry_buffer.geometry_count(),
        "nodes": rc.transform_buffer.node_count(),
        "materials": rc.material_buffer.count(),
        "textures": rc.texture_buffer.size(),
        "lights": rc.light_buffer.count(),
    }


def drive_frames(
    view: TT3DViewStandAlone,
    clock: SimClock,
    probe: StageProbe,
    frames: int,
    warmup: int,
    dt: float,
    progress: bool,
) -> tuple[dict[str, list[float]], list[int]]:
    """Run ``warmup + frames`` frames back to back; record the last ``frames``."""
    rc = view.rc
    region = Region(0, 0, view.size.width, view.size.height)
    names = FRAME_PHASES + RENDER_STAGES + ("frame",)
    samples: dict[str, list[float]] = {name: [] for name in names}
    primitives: list[int] = []
    now = perf_counter_ns

    for i in range(warmup + frames):
        clock.t = i * dt
        probe.reset()

        t0 = now()
        view.update_step(dt)
        t1 = now()
        view.before_render_step()
        t2 = now()
        rc.clear_canvas()
        t3 = now()
        rc.render(view.camera)
        t4 = now()
        view.post_render_step()
        t5 = now()
        # As on a truecolor terminal (the headless console only reports 16 colours).
        rc.to_textual_2(region, prerender=True)
        t6 = now()
        view.frame_idx += 1

        if i < warmup:
            continue
        marks = (t0, t1, t2, t3, t4, t5, t6)
        for name, start, end in zip(FRAME_PHASES, marks, marks[1:]):
            samples[name].append((end - start) / 1e6)
        staged = 0
        for stage, ns in probe.ns.items():
            samples[stage].append(ns / 1e6)
            staged += ns
        samples["render_other"].append(max(t4 - t3 - staged, 0) / 1e6)
        samples["frame"].append((t6 - t0) / 1e6)
        primitives.append(rc.primitive_buffer.primitive_count())
        if progress and (i % 20 == 0 or i == warmup + frames - 1):
            done = i - warmup + 1
            print(f"\r  frame {done}/{frames}", end="", file=sys.stderr, flush=True)
    if progress:
        print("\r" + " " * 30 + "\r", end="", file=sys.stderr, flush=True)
    return samples, primitives


async def run_benchmark(
    demo: LoadedDemo,
    size: tuple[int, int],
    frames: int | None,
    seconds: float | None,
    warmup: int,
    dt: float | None,
    progress: bool,
    single: bool = False,
) -> RunResult:
    app = BenchHostApp(demo.factory)
    async with app.run_test(size=size, tooltips=False) as pilot:
        # Composite demos mount their view from on_mount, so give it a few turns.
        view = None
        for _ in range(20):
            await pilot.pause()
            found = list(app.query(TT3DViewStandAlone))
            if found and found[0].size.width > 1 and found[0].size.height > 1:
                view = found[0]
                break
        if view is None:
            raise SystemExit(
                f"{demo.label}: no laid-out TT3DViewStandAlone found at {size[0]}x{size[1]}."
            )
        if single:
            if not isinstance(view, DualRenderingView):
                raise SystemExit(
                    f"{demo.label}: --single needs a view with a rendering switch."
                )
            view.set_double_rendering(False)
        view.auto_refresh = None  # the benchmark drives the frames itself

        target_dt = view.target_dt
        step = dt if dt is not None else (target_dt or 1 / 24)
        count = frames if frames is not None else math.ceil((seconds or 10.0) / step)
        count = max(count, 1)

        clock = SimClock()
        probe = StageProbe()
        with simulated_time(demo.module, view, clock), instrumented_render(view, probe):
            t0 = perf_counter()
            samples, primitives = drive_frames(
                view, clock, probe, count, warmup, step, progress
            )
            wall = perf_counter() - t0

        return RunResult(
            label=demo.label,
            view_name=type(view).__name__,
            terminal_size=size,
            view_size=(view.size.width, view.size.height),
            frames=count,
            warmup=warmup,
            dt=step,
            target_dt=target_dt,
            import_seconds=demo.import_seconds,
            build_seconds=app.build_seconds,
            wall_seconds=wall,
            scene=scene_counts(view.rc),
            samples=samples,
            primitives=primitives,
        )


# --------------------------------------------------------------------------
# Statistics and report
# --------------------------------------------------------------------------


def percentile(ordered: list[float], q: float) -> float:
    """Linear-interpolated percentile of an already sorted list (``q`` in 0..1)."""
    if not ordered:
        return float("nan")
    k = (len(ordered) - 1) * q
    lo = math.floor(k)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def summarize(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    n = len(ordered)
    mean = sum(ordered) / n
    var = sum((v - mean) ** 2 for v in ordered) / (n - 1) if n > 1 else 0.0
    return {
        "mean": mean,
        "std": math.sqrt(var),
        "min": ordered[0],
        "p25": percentile(ordered, 0.25),
        "p50": percentile(ordered, 0.50),
        "p75": percentile(ordered, 0.75),
        "p95": percentile(ordered, 0.95),
        "p99": percentile(ordered, 0.99),
        "max": ordered[-1],
        "total": sum(ordered),
    }


STAT_COLUMNS = ("mean", "std", "min", "p25", "p50", "p75", "p95", "p99", "max")


def fps(ms: float) -> str:
    return f"{1000.0 / ms:.0f} FPS" if ms > 0 else "inf FPS"


def sparkline(values: list[float], columns: int = 64) -> str:
    """Max frame time per time bucket, scaled from zero."""
    bars = "▁▂▃▄▅▆▇█"
    columns = min(columns, len(values))
    top = max(values) or 1.0
    out = []
    for c in range(columns):
        chunk = values[c * len(values) // columns : (c + 1) * len(values) // columns]
        out.append(bars[min(int(max(chunk) / top * len(bars)), len(bars) - 1)])
    return "".join(out)


def dominant_stage(result: RunResult, index: int | None = None) -> tuple[str, float]:
    """Heaviest leaf phase, for one frame or (``index=None``) over the whole run."""
    leaves = [p for p in FRAME_PHASES if p != "render"] + list(RENDER_STAGES)

    def cost(name: str) -> float:
        data = result.samples[name]
        return data[index] if index is not None else sum(data)

    best = max(leaves, key=cost)
    return best, cost(best)


def print_report(result: RunResult, top: int) -> dict[str, dict[str, float]]:
    stats = {name: summarize(values) for name, values in result.samples.items()}
    frame = stats["frame"]
    vw, vh = result.view_size
    tw, th = result.terminal_size
    title = f"{result.label} · {result.view_name} · view {vw}x{vh} ({vw * vh} cells)"
    if (vw, vh) != (tw, th):
        title += f" in a {tw}x{th} terminal"
    print("=" * len(title))
    print(title)
    print("=" * len(title))

    s = result.scene
    print(
        f"load    import {result.import_seconds * 1000:.0f} ms · "
        f"build widget {result.build_seconds * 1000:.0f} ms"
    )
    print(
        f"scene   {s['vertices_3d']} vertices 3D · {s['vertices_2d']} vertices 2D · "
        f"{s['geometries']} geometries · {s['nodes']} nodes · {s['materials']} materials · "
        f"{s['textures']} textures · {s['lights']} lights"
    )
    prims = sorted(result.primitives)
    print(
        f"        primitives drawn per frame: min {prims[0]} · "
        f"median {prims[len(prims) // 2]} · max {prims[-1]}"
    )
    print(
        f"run     {result.frames} frames (+{result.warmup} warm-up) · simulated step "
        f"{result.dt * 1000:.2f} ms ({result.frames * result.dt:.1f} s of scene time) · "
        f"wall {result.wall_seconds:.2f} s"
    )
    print()
    print(
        f"frame   median {frame['p50']:.2f} ms ({fps(frame['p50'])}) · "
        f"mean {frame['mean']:.2f} ms ({fps(frame['mean'])}) · "
        f"p99 {frame['p99']:.2f} ms ({fps(frame['p99'])}) · max {frame['max']:.2f} ms"
    )
    if result.target_dt:
        budget = result.target_dt * 1000
        over = sum(1 for v in result.samples["frame"] if v > budget)
        print(
            f"budget  {1 / result.target_dt:.0f} FPS target = {budget:.2f} ms per frame: "
            f"{over}/{result.frames} frames over ({100 * over / result.frames:.1f}%), "
            f"median uses {100 * frame['p50'] / budget:.0f}% of it"
        )
    print()

    header = f"{'phase (ms)':<18}{'share':>7}" + "".join(
        f"{c:>8}" for c in STAT_COLUMNS
    )
    print(header)
    print("-" * len(header))
    rows = []
    for phase in FRAME_PHASES:
        rows.append((phase, phase))
        if phase == "render":
            rows.extend((f"  {stage}", stage) for stage in RENDER_STAGES)
    rows.append(("frame", "frame"))
    for shown, name in rows:
        st = stats[name]
        if name == "frame":
            print("-" * len(header))
        share = 100 * st["total"] / frame["total"] if frame["total"] else 0.0
        print(
            f"{shown:<18}{share:>6.1f}%"
            + "".join(f"{st[c]:>8.3f}" for c in STAT_COLUMNS)
        )
    print()

    values = result.samples["frame"]
    first = result.warmup * result.dt
    last = (result.warmup + result.frames) * result.dt
    print(
        f"timeline  frame time over scene time {first:.1f} s → {last:.1f} s "
        f"(bar height: 0 → {frame['max']:.2f} ms)"
    )
    print(f"  {sparkline(values)}")
    print()

    worst = sorted(range(len(values)), key=values.__getitem__, reverse=True)[:top]
    if worst:
        print(
            f"slowest frames  {'frame':>6}{'scene t':>10}{'ms':>9}{'prims':>8}  heaviest phase"
        )
        for i in worst:
            stage, cost = dominant_stage(result, i)
            t = (result.warmup + i) * result.dt
            print(
                f"                {i:>6}{t:>9.2f}s{values[i]:>9.2f}{result.primitives[i]:>8}"
                f"  {stage} ({cost:.2f} ms)"
            )
        print()

    leaves = [p for p in FRAME_PHASES if p != "render"] + list(RENDER_STAGES)
    leaves.sort(key=lambda n: stats[n]["total"], reverse=True)
    print("where the time goes")
    for name in leaves[:3]:
        share = 100 * stats[name]["total"] / frame["total"] if frame["total"] else 0.0
        if share < 5:
            break
        print(f"  {share:4.0f}%  {name}: {PHASE_HINTS[name]}")
    print()
    return stats


def print_comparison(results: list[RunResult], all_stats: list[dict]) -> None:
    print("size comparison")
    print(
        f"  {'view':>9}{'cells':>8}{'median':>9}{'p95':>9}{'max':>9}{'FPS':>7}  heaviest phase"
    )
    for result, stats in zip(results, all_stats):
        frame = stats["frame"]
        stage, _ = dominant_stage(result)
        vw, vh = result.view_size
        print(
            f"  {f'{vw}x{vh}':>9}{vw * vh:>8}{frame['p50']:>9.2f}{frame['p95']:>9.2f}"
            f"{frame['max']:>9.2f}{1000 / frame['p50']:>7.0f}  {stage}"
        )
    print()


def to_json(result: RunResult, stats: dict[str, dict[str, float]]) -> dict:
    return {
        "demo": result.label,
        "view": result.view_name,
        "terminal_size": list(result.terminal_size),
        "view_size": list(result.view_size),
        "frames": result.frames,
        "warmup": result.warmup,
        "dt_seconds": result.dt,
        "target_fps": (1 / result.target_dt) if result.target_dt else None,
        "import_seconds": result.import_seconds,
        "build_seconds": result.build_seconds,
        "wall_seconds": result.wall_seconds,
        "scene": result.scene,
        "stats_ms": stats,
        "samples_ms": result.samples,
        "primitives": result.primitives,
    }


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def parse_size(text: str) -> tuple[int, int]:
    try:
        w, h = (int(part) for part in text.lower().split("x"))
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected COLSxROWS, got {text!r}") from None
    if w < 4 or h < 4:
        raise argparse.ArgumentTypeError("size must be at least 4x4")
    return w, h


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Headless per-frame benchmark of a TT3DE demo. Dev-only tool.",
    )
    parser.add_argument(
        "demo",
        help="Demo file: demos/3d/lantern_lake.py, 3d/lantern_lake.py or 3d/lantern_lake.",
    )
    parser.add_argument(
        "--size",
        type=parse_size,
        action="append",
        metavar="COLSxROWS",
        help="Headless terminal size (default 120x40). Repeat to compare sizes.",
    )
    length = parser.add_mutually_exclusive_group()
    length.add_argument("--frames", type=int, help="Number of measured frames.")
    length.add_argument(
        "--seconds",
        type=float,
        help="Scene time to cover, in simulated seconds (default 10).",
    )
    parser.add_argument(
        "--warmup",
        type=int,
        default=10,
        help="Frames run before measuring, not counted (default 10).",
    )
    parser.add_argument(
        "--dt",
        type=float,
        help="Simulated seconds between frames (default: the view's target frame time).",
    )
    parser.add_argument(
        "--view",
        help="TT3DViewStandAlone class to run when the file defines several.",
    )
    parser.add_argument(
        "--single",
        action="store_true",
        help="Measure single rendering, for a demo with a rendering switch.",
    )
    parser.add_argument(
        "--top", type=int, default=5, help="Slowest frames to list (default 5)."
    )
    parser.add_argument(
        "--json",
        type=Path,
        help="Also write statistics and raw per-frame samples to this JSON file.",
    )
    ns = parser.parse_args(argv)
    if ns.frames is not None and ns.frames < 1:
        parser.error("--frames must be at least 1")
    if ns.warmup < 0:
        parser.error("--warmup cannot be negative")

    demo_path = resolve_demo_path(ns.demo)
    os.chdir(REPO_ROOT)  # demos load models/ and other assets relative to the repo root
    demo = load_demo(demo_path, ns.view)

    results, all_stats = [], []
    for size in ns.size or [(120, 40)]:
        result = asyncio.run(
            run_benchmark(
                demo,
                size,
                ns.frames,
                ns.seconds,
                ns.warmup,
                ns.dt,
                progress=sys.stderr.isatty(),
                single=ns.single,
            )
        )
        results.append(result)
        all_stats.append(print_report(result, ns.top))
    if len(results) > 1:
        print_comparison(results, all_stats)

    if ns.json is not None:
        ns.json.parent.mkdir(parents=True, exist_ok=True)
        payload = [to_json(r, s) for r, s in zip(results, all_stats)]
        ns.json.write_text(json.dumps(payload, indent=1), encoding="utf-8")
        print(f"wrote {ns.json.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
