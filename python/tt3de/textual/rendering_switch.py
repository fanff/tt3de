# -*- coding: utf-8 -*-
"""
A view that can be switched between double and single rendering while it runs.

- **double** rendering draws a cell with the ``▀`` half block: the material gives one
  color for the upper half and one for the lower half, so the image has twice as many
  rows as the terminal.
- **single** rendering draws a cell with the ``█`` full block: one color per cell.

The view builds both versions of its materials and declares them with
``add_rendering_pair``. The switch, laid over the bottom left corner of the view, shows
the time a frame takes in each mode.
"""

from __future__ import annotations

from collections import deque
from statistics import median
from time import perf_counter
from typing import Iterable

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.geometry import Region
from textual.strip import Strip
from textual.widgets import Static

from tt3de.textual_standalone import TT3DViewStandAlone


class RenderingSwitch(Static, can_focus=False):
    """One-row overlay: the two modes, their frame time, the active one highlighted."""

    DEFAULT_CSS = """
    RenderingSwitch {
        dock: bottom;
        width: auto;
        height: 1;
        background: $surface;
        color: $text-muted;
    }
    """

    def __init__(self, view: DualRenderingView) -> None:
        super().__init__(markup=False)
        self.view = view

    def on_mount(self) -> None:
        self.refresh_label()
        self.set_interval(0.5, self.refresh_label)

    def refresh_label(self) -> None:
        label = Text(" m ", style="bold")
        for double, name in ((True, "▀ double"), (False, "█ single")):
            ms = self.view.median_frame_ms(double)
            cost = "  --  ms" if ms is None else f"{ms:6.2f} ms"
            active = double == self.view.double_rendering
            label.append(f" {name} {cost} ", style="bold reverse" if active else "")
        self.update(label)

    async def on_event(self, event: events.Event) -> None:
        if isinstance(event, events.Click):
            self.view.action_toggle_rendering()
        if isinstance(event, events.MouseEvent):
            # Never let the scene below react to the pointer being on the switch.
            event.stop()
        await super().on_event(event)


class DualRenderingView(TT3DViewStandAlone):
    """
    A ``TT3DViewStandAlone`` with a switch between double and single rendering.

    Press ``m`` or click the overlay to switch. In ``initialize``, build both versions
    of each material and declare them with ``add_rendering_pair``; give the nodes the
    double one. Combine it with another view class by listing it first:
    ``class MyView(DualRenderingView, TT3DFpsView)``.
    """

    BINDINGS = [Binding("m", "toggle_rendering", "Single / double rendering")]

    def __init__(self, *args, **kwargs) -> None:
        # Set first: the base constructor calls ``initialize``.
        self.double_rendering = True
        self._single_by_double: dict[int, int] = {}
        self._frame_ms = {mode: deque(maxlen=48) for mode in (True, False)}
        super().__init__(*args, **kwargs)

    def compose(self) -> ComposeResult:
        yield from super().compose()
        yield RenderingSwitch(self)

    def add_rendering_pair(self, double_id: int, single_id: int) -> int:
        """Declare two versions of one material; returns ``double_id``."""
        self._single_by_double[double_id] = single_id
        return double_id

    def set_double_rendering(self, double: bool) -> None:
        """Give every node of the scene the material of the requested mode."""
        if double == self.double_rendering:
            return
        self.double_rendering = double
        swap = self._single_by_double
        if double:
            swap = {single_id: double_id for double_id, single_id in swap.items()}
        self._swap_materials(self.rc.roots_nodes, swap)

    def _swap_materials(self, nodes: Iterable, swap: dict[int, int]) -> None:
        for node in nodes:
            material_id = getattr(node, "material_id", None)
            if material_id in swap:
                node.set_material_id(swap[material_id])
            self._swap_materials(node.elements, swap)

    def action_toggle_rendering(self) -> None:
        self.set_double_rendering(not self.double_rendering)
        for switch in self.query(RenderingSwitch):
            switch.refresh_label()

    def median_frame_ms(self, double: bool) -> float | None:
        """Median time of the last frames drawn in that mode, None before the first."""
        samples = self._frame_ms[double]
        return median(samples) if samples else None

    def render_lines(self, crop: Region) -> list[Strip]:
        # Covers the whole frame: scene update, render and conversion to Textual.
        frame = self.frame_idx
        start = perf_counter()
        strips = super().render_lines(crop)
        if self.frame_idx != frame:
            elapsed = (perf_counter() - start) * 1000.0
            self._frame_ms[self.double_rendering].append(elapsed)
        return strips
