# -*- coding: utf-8 -*-
"""
Dev-only helper: capture Textual Apps as SVG via headless run_test.

Default: one screenshot with two TT3DE demos side-by-side (see
`screenshot_apps.dual_panel:DualPanelDemoApp`). Use `--app` for a single App
or any other module:Class / path.py:Class.

This file lives under scripts/ — it is NOT installed via the published wheel.

Example:

    uv run python scripts/dev_tt3de_screenshot.py -o artifacts/out.svg

    uv run python scripts/dev_tt3de_screenshot.py -o artifacts/single.svg \\
        --app screenshot_apps.red_triangle:TexturedCubeDemoApp

    uv run python scripts/dev_tt3de_screenshot.py -o artifacts/planet.svg \\
        --app demos/3d/ttsl_planet.py:PlanetApp --width 120 --height 40 --time 9
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import importlib.util
import os
import re
import sys
import uuid
from pathlib import Path

from textual.app import App


DEFAULT_APP_REF = "screenshot_apps.dual_panel:DualPanelDemoApp"


# JetBrains Mono webfonts are served by jsDelivr (cdnjs does not host this
# package). We pin to the @2.304 tag for reproducible documentation builds.
_JETBRAINS_FONT_FACE_BLOCKS = """\
    @font-face {
        font-family: "JetBrains Mono";
        src: local("JetBrainsMono-Regular"),
                url("https://cdn.jsdelivr.net/gh/JetBrains/JetBrainsMono@2.304/web/woff2/JetBrainsMono-Regular.woff2") format("woff2"),
                url("https://cdn.jsdelivr.net/gh/JetBrains/JetBrainsMono@2.304/web/woff/JetBrainsMono-Regular.woff") format("woff");
        font-style: normal;
        font-weight: 400;
    }
    @font-face {
        font-family: "JetBrains Mono";
        src: local("JetBrainsMono-Bold"),
                url("https://cdn.jsdelivr.net/gh/JetBrains/JetBrainsMono@2.304/web/woff2/JetBrainsMono-Bold.woff2") format("woff2"),
                url("https://cdn.jsdelivr.net/gh/JetBrains/JetBrainsMono@2.304/web/woff/JetBrainsMono-Bold.woff") format("woff");
        font-style: normal;
        font-weight: 700;
    }"""


_FIRA_FONT_FACE_RE = re.compile(
    r'@font-face\s*\{[^}]*font-family:\s*"Fira Code"[^}]*\}'
)


def swap_font_to_jetbrains_mono(svg: str) -> str:
    """
    Rewrite Rich's default Fira Code SVG font hooks to JetBrains Mono.

    Textual's ``App.export_screenshot`` does not forward Rich's ``code_format``
    or ``font_aspect_ratio`` parameters, so we post-process the SVG: replace the
    two contiguous Fira Code ``@font-face`` blocks and the matrix
    ``font-family`` declaration. If the upstream template ever changes shape,
    no replacement happens and we keep the original SVG unchanged.
    """
    matches = list(_FIRA_FONT_FACE_RE.finditer(svg))
    if not matches:
        return svg
    first = matches[0].start()
    last = matches[-1].end()
    rewritten = svg[:first] + _JETBRAINS_FONT_FACE_BLOCKS + svg[last:]
    return rewritten.replace("Fira Code, monospace", "JetBrains Mono, monospace")


def repo_root_from_script() -> Path:
    return Path(__file__).resolve().parent.parent


def scripts_dir() -> Path:
    return Path(__file__).resolve().parent


def load_app_class(ref: str) -> type[App]:
    left, sep, right = ref.rpartition(":")
    left, right = left.strip(), right.strip()
    if not sep or not left or not right:
        raise SystemExit(
            f"Invalid --app {ref!r}; expected MODULE_OR_PATH:CLASS (use rpartition-safe paths)."
        )

    candidate = Path(left)
    if not candidate.is_absolute():
        candidate = (Path.cwd() / candidate).resolve()
    else:
        candidate = candidate.resolve()

    if candidate.suffix == ".py" and candidate.is_file():
        mod_name = f"_tt3de_scr_{uuid.uuid4().hex}"
        spec = importlib.util.spec_from_file_location(mod_name, candidate)
        if spec is None or spec.loader is None:
            raise SystemExit(f"Could not load app module from {candidate}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    else:
        try:
            mod = importlib.import_module(left)
        except ModuleNotFoundError as e:
            raise SystemExit(
                f"Could not import module {left!r} (cwd={Path.cwd()}). {e}"
            ) from e

    try:
        obj = getattr(mod, right)
    except AttributeError as e:
        raise SystemExit(
            f"No attribute {right!r} in module loaded from {ref!r}."
        ) from e

    if not isinstance(obj, type):
        raise SystemExit(f"{ref!r} does not resolve to a class.")

    if not issubclass(obj, App):
        raise SystemExit(
            f"{ref!r} resolves to {obj!r}, which is not a subclass of textual.app.App."
        )

    return obj


async def capture_screenshot_svg(
    AppClass: type[App],
    width: int,
    height: int,
    *,
    delay: float,
    screenshot_title: str,
    scene_time: float | None = None,
    press: list[str] | None = None,
) -> str:
    if scene_time is not None:
        # Freeze the scene clock so the capture shows one chosen moment. Only
        # views that read time through ``time_since_start()`` are affected.
        from tt3de.textual_standalone import TT3DViewStandAlone

        TT3DViewStandAlone.time_since_start = lambda self: scene_time  # type: ignore[method-assign]
    app = AppClass()
    if hasattr(app, "_disable_tooltips"):
        app._disable_tooltips = True

    async with app.run_test(size=(width, height), tooltips=False) as pilot:
        await pilot.pause()
        await pilot.pause()
        await pilot.pause(0.05)
        if press:
            await pilot.press(*press)
            # Longer than a frame of the default 24 FPS, so the capture shows the result.
            await pilot.pause(0.2)
        if delay > 0:
            await asyncio.sleep(delay)
        svg = app.export_screenshot(title=screenshot_title)
        return swap_font_to_jetbrains_mono(svg)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Headless Textual screenshot of a TT3DE / Textual App (SVG). Dev-only tool."
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        required=True,
        help="SVG output path.",
    )
    parser.add_argument(
        "--app",
        type=str,
        default=DEFAULT_APP_REF,
        help=(
            "Textual App as MODULE:Class or path/to/file.py:Class "
            f"(default: {DEFAULT_APP_REF})."
        ),
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.0,
        help="Seconds to wait after paint stabilization before export (default: 0).",
    )
    parser.add_argument(
        "--time",
        type=float,
        default=None,
        help=(
            "Freeze the scene clock at this many seconds, so the capture shows a "
            "chosen moment of the animation (views using time_since_start())."
        ),
    )
    parser.add_argument(
        "--press",
        action="append",
        metavar="KEY",
        help="Key to press before the capture (Textual key name); repeat for several.",
    )
    parser.add_argument(
        "--title",
        type=str,
        default="tt3de_dev_screenshot",
        help="Title passed to export_screenshot (default: tt3de_dev_screenshot).",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=200,
        help="Synthetic terminal width (cols); default 200 fits the dual-panel default app.",
    )
    parser.add_argument(
        "--height",
        type=int,
        default=56,
        help="Synthetic terminal height (rows) for Textual snapshot.",
    )
    parser.add_argument(
        "--chdir",
        type=Path,
        default=None,
        help="Optional working directory (defaults to tt3de repo root).",
    )

    ns = parser.parse_args(argv)

    cwd = Path(ns.chdir).resolve() if ns.chdir else repo_root_from_script()
    if not cwd.is_dir():
        raise SystemExit(f"--chdir is not a directory: {cwd}")

    # Force Rich/Textual to always render with 24-bit color regardless of
    # how this script is invoked (direct, subprocess, CI, etc.).
    os.environ["COLORTERM"] = "truecolor"
    os.environ.pop("NO_COLOR", None)

    scripts_insert = str(scripts_dir())
    prev_cwd = Path.cwd()
    try:
        sys.path.insert(0, scripts_insert)
        os.chdir(cwd)
        AppClass = load_app_class(ns.app)
        svg = asyncio.run(
            capture_screenshot_svg(
                AppClass,
                ns.width,
                ns.height,
                delay=ns.delay,
                screenshot_title=ns.title,
                scene_time=ns.time,
                press=ns.press,
            )
        )
    finally:
        try:
            sys.path.remove(scripts_insert)
        except ValueError:
            pass
        os.chdir(prev_cwd)

    Path(ns.output).parent.mkdir(parents=True, exist_ok=True)
    Path(ns.output).write_text(svg, encoding="utf-8")
    print(f"wrote SVG ({len(svg)} bytes): {Path(ns.output).resolve()}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
