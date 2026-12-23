# -*- coding: utf-8 -*-
"""Switch between double (half block) and single (full block) rendering."""

import asyncio

from pyglm import glm
from textual import events
from textual.app import App, ComposeResult

from tt3de.prefab3d import Prefab3D
from tt3de.textual.rendering_switch import DualRenderingView, RenderingSwitch
from tt3de.tt3de import find_glyph_indices_py
from tt3de.tt_3dnodes import TT3DNode


class _View(DualRenderingView):
    def initialize(self) -> None:
        self.clicks = 0
        add = self.rc.material_buffer.add_static
        add((0, 0, 0), (0, 0, 0), 0)
        double_id = add((255, 0, 0), (0, 0, 255), find_glyph_indices_py("▀"))
        single_id = add((255, 0, 0), (255, 0, 0), find_glyph_indices_py("█"))
        self.plain_id = add((9, 9, 9), (9, 9, 9), find_glyph_indices_py("*"))
        self.pair = (self.add_rendering_pair(double_id, single_id), single_id)

        root = TT3DNode()
        self.nested = Prefab3D.unitary_square()
        self.nested.material_id = double_id
        self.nested.local_transform = glm.scale(glm.vec3(4.0))
        self.plain = Prefab3D.unitary_square()
        self.plain.material_id = self.plain_id
        root.add_child(self.nested)
        self.nested.add_child(self.plain)
        self.rc.append_root(root)

    def update_step(self, delta_time: float) -> None:
        pass

    def post_render_step(self) -> None:
        pass

    async def on_event(self, event: events.Event) -> None:
        await super().on_event(event)
        if isinstance(event, (events.Click, events.MouseDown)):
            self.clicks += 1


class _App(App):
    def compose(self) -> ComposeResult:
        yield _View()


def test_switch_with_key_and_click():
    async def run() -> None:
        async with _App().run_test(size=(60, 20)) as pilot:
            view = pilot.app.query_one(_View)
            double_id, single_id = view.pair
            await pilot.pause(0.1)
            assert view.double_rendering
            assert view.median_frame_ms(True) is not None
            assert view.median_frame_ms(False) is None

            await pilot.press("m")
            await pilot.pause(0.2)
            assert not view.double_rendering
            assert view.nested.material_id == single_id
            assert view.plain.material_id == view.plain_id
            assert view.median_frame_ms(False) is not None

            await pilot.click(RenderingSwitch)
            await pilot.pause()
            assert view.double_rendering
            assert view.nested.material_id == double_id
            # the scene must not see the pointer events aimed at the switch
            assert view.clicks == 0

    asyncio.run(run())
