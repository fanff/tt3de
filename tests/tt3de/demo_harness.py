# -*- coding: utf-8 -*-
"""Play a demo in a headless app, with a simulated clock."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path

from textual.app import App

import tt3de.textual_standalone as standalone

DEMOS = Path(__file__).resolve().parents[2] / "demos"
DT = 1 / 24


def load_demo(name: str):
    """Import ``demos/<name>.py``, for example ``3d/glyph_lens``."""
    module_name = f"tt3de_demo_under_test.{name.replace('/', '.')}"
    if module_name in sys.modules:
        return sys.modules[module_name]
    spec = importlib.util.spec_from_file_location(module_name, DEMOS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


def play(monkeypatch, view_class, scenario, size=(100, 36)) -> None:
    """Run ``await scenario(pilot, view, step)`` on a mounted view.

    ``step(seconds)`` plays the frames of that time, at 24 frames per second.
    """
    clock = Clock()
    monkeypatch.setattr(standalone, "time", clock)

    class Host(App):
        def compose(self):
            yield view_class()

    async def main():
        app = Host()
        async with app.run_test(size=size) as pilot:
            view = app.query_one(view_class)
            view.focus()

            def step(seconds: float = DT) -> None:
                for _ in range(max(1, round(seconds / DT))):
                    clock.now += DT
                    view.update_frame()
                    view.last_frame_time = clock.now

            step()
            await scenario(pilot, view, step)

    asyncio.run(main())


def picture(view) -> list:
    """Every cell of the canvas: front color, back color, glyph."""
    buffer = view.rc.drawing_buffer
    rows, columns = view.size.height, view.size.width
    return [buffer.get_canvas_cell(r, c) for r in range(rows) for c in range(columns)]
