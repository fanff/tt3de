.. tt3de documentation master file

tt3de documentation
===================

TT3DE is a 3D engine built on top of the Textual library, designed to provide a simple and efficient way to render 3D graphics in Python applications.
It is particularly well-suited for creating interactive 3D visualizations and games running in a terminal environment.
The engine is designed to be easy to use and integrate into existing Textual applications,
allowing developers to create rich 3D experiences with minimal effort.

Engine Status & Roadmap Overview
======================================


This project is a deliberately CPU-only, software-based 3D rendering engine designed around a classical rasterization pipeline.
Its current architecture is built on triangle-based geometry,
with the additional constraint that total scene complexity remains intentionally small—typically dozens of triangles per object,
and a modest number of objects.

Quick start
===========

Run one of the demos from the project root (with ``PYTHONPATH=python`` set):

.. code-block:: bash

   uv run python demos/2d/standalone.py
   uv run python demos/2d/material_test.py
   uv run python demos/3d/triangle_test.py
   uv run python demos/3d/some_models.py

For a smooth experience, prefer terminals that handle high refresh well (see project README terminal notes).

To measure how long a demo takes per frame, see :doc:`demo_benchmark`.
To record a demo as a video and a GIF, see :doc:`demo_video`.

Screenshot examples (Textual SVG capture)
=========================================

The composite below shows two TT3DE panels in one terminal capture (taxi car
model and city block, top-down). Generated via ``make regen-doc-screenshot`` or
``bash scripts/regen_doc_screenshot.sh`` (default ``DualPanelDemoApp``).

.. figure:: _static/screenshots/dual_panel.svg
   :width: 100%
   :align: center
   :alt: Two TT3DE Textual panels in one terminal capture

   Regenerate with ``make regen-doc-screenshot`` or ``bash scripts/regen_doc_screenshot.sh`` after editing ``scripts/screenshot_apps/`` (see Agent guidelines).


How to use the engine
=====================

User can load and build the scene using specific python class and methods.
Those classes will take care of the buffer management and the rendering process.

The application is built using the Textual library, so the 3D engine is integrated into a Textual application as a widget.


Simple example on how to use the engine:


.. code-block:: python


    from pyglm import glm
    from textual.app import App, ComposeResult
    from textual.widgets import Header

    from tt3de.asset_fastloader import MaterialPerfab
    from tt3de.prefab3d import Prefab3D
    from tt3de.textual_standalone import TT3DViewStandAlone
    from tt3de.tt_3dnodes import TT3DNode


    class CubeView(TT3DViewStandAlone):
        def initialize(self):
            # load a default set of textures and materials
            self.rc.texture_buffer, self.rc.material_buffer = MaterialPerfab.rust_set_0()

            # place the camera and point it at the scene
            self.camera.move_at(glm.vec3(0, 1.5, -4))
            self.camera.point_at(glm.vec3(0, 0, 0))

            # create a root 3D node that will contain all the 3D objects
            self.root = TT3DNode()
            self.cube = Prefab3D.unitary_cube()
            self.cube.material_id = 11
            self.root.add_child(self.cube)

            # attach the scene to the render context
            self.rc.append_root(self.root)

        def update_step(self, delta_time):
            # executed every frame before rendering
            angle = self.time_since_start()
            self.cube.set_local_transform(glm.rotate(angle, glm.vec3(0, 1, 0)))

        def post_render_step(self):
            pass  # executed after each frame


    # define the Textual main application
    class CubeApp(App):
        def compose(self) -> ComposeResult:
            yield Header()
            yield CubeView()


    if __name__ == "__main__":
        CubeApp().run()


.. toctree::
   :maxdepth: 3
   :caption: Contents:
   :hidden:

   high_level_api
   low_level_api
   ttsl
   ttsl_authoring
   ttsl_errors
   ttsl_roadmap
   ttsl_compiler
   opcode_reference
   demo_gallery
   demo_preview
   demo_benchmark
   demo_video
