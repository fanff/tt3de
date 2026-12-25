# Demo index

Every demo is one file. Run it from the repository root, for example
`uv run python demos/3d/ttsl_planet.py`, or pick it in the launcher:

```bash
uv run python demos/all.py
```

Run from the repository root: demos that load files look for `models/` there.

The launcher shows each demo with its title, a one-line summary and its
[tags](#tags). Type in the search box (`/`) to filter by name, description or
tag. Click a tag, or press `t`, move with the arrows and press `space`: only the
demos that carry every selected tag stay. `Enter` runs the highlighted demo,
`Escape` comes back to the menu, or clears the filters.

```bash
uv run python demos/all.py --tag game --tag 3d   # start with tags selected
uv run python demos/all.py --list --tag lights   # print the matching demos, no menu
```

The 3D demos that draw two colors per cell (`▀`, *double* rendering) carry a
switch at the bottom left: click it or press `m` to compare with *single*
rendering (`█`, one color per cell). It shows the time a frame takes in each
mode. A new demo gets it by deriving from `DualRenderingView`; `3d/neon_drive.py`
is the example to copy, and `3d/ttsl_texture_cube_modes.py` has its own buttons.

When you add a demo, add a row here and give the file its [tags](#tags). Look at
this page first, to avoid writing a scene that already exists.

## Tags

A demo describes itself; the launcher reads this from the source text, and
imports the file only when you run it:

```python
"""Lava lamp: blobs of wax that rise, merge and split in a glowing liquid.

- **space**: next palette;
- **g**: switch between color and glyphs.
"""

from tt3de.textual_standalone import TT3DViewStandAlone

DEMO_TAGS = ("scene", "interactive", "ttsl", "glyphs", "half-block")
```

- The first line of the docstring is `Title: summary`. Without a `:`, the file
  name is the title. The rest of the docstring is shown in the details pane:
  put the keys and the mouse actions there.
- `DEMO_TAGS` is a tuple of strings at module level, written as a literal (the
  launcher does not run the file to read it).
- The folder gives the first tag, `2d` or `3d`: do not write it.

Use exactly one of the three *kind* tags, then every other tag that applies:

| Tag | Group | Meaning |
|-----|-------|---------|
| `2d`, `3d` | dimension | The folder of the demo (automatic) |
| `basics` | kind | Small, one feature at a time: read these first |
| `scene` | kind | A complete scene to watch or to play with |
| `game` | kind | Rules, a goal and a way to lose or win |
| `interactive` | input | Reacts to the mouse or to the keyboard |
| `ttsl` | technique | A TTSL shader written in the demo |
| `glyphs` | technique | Characters carry the picture, not only colored blocks |
| `half-block` | technique | Two colors per cell with the half block `▀` |
| `lights` | technique | Lights from the `LightBuffer` |
| `textures` | technique | A texture, loaded from a file or made in code |
| `transparency` | technique | Shapes drawn over the scene in the transparent pass |
| `text` | technique | Text written over the picture with `draw_text` |
| `assets` | technique | Needs files from `models/` (or a download) |

The list of tags is `TAG_GROUPS` in `demos/all.py`. A test
(`tests/tt3de/test_demo_launcher.py`) fails when a demo has no docstring, no
kind tag, or a tag that is not in this list. To add a tag, add it to
`TAG_GROUPS` and to this table; a tag is worth adding when at least three demos
can carry it.

## 2D

| Demo | What it shows | Features | Assets |
|------|---------------|----------|--------|
| `2d/standalone.py` | Three points: the smallest possible view | `TT2DPoints`, default materials | none |
| `2d/anim_points.py` | The same points, one of them moving | `update_step`, `time_since_start` | none |
| `2d/material_test.py` | Lines, a polygon and squares with several materials | `TT2DLines`, `TT2DPolygon`, `TT2DUnitSquare`, default materials | none |
| `2d/ttsl_square.py` | An animated UV pattern on a square | TTSL, `tt_TexCoord0`, `tt_Time` | none |
| `2d/concentric_waves.py` | Water ripples drawn with glyphs | TTSL, `tt_Time`, glyph chosen by the shader | none |
| `2d/bouncing_clock.py` | A digital clock bouncing around the view | `RasterFont`, transparency | font sheet in `models/` |
| `2d/mouse_pointer.py` | A sprite that follows the mouse | `RasterFont`, transparency, `on_event` | font sheet in `models/` |
| `2d/clockwork.py` | Meshing gears, a pendulum and a dial that tells the time; the wheel changes the speed (past zero it runs backwards), a click stops it, `r` returns to real time | `TT2DPolygon` from generated vertices, node hierarchy, `rotation`, TTSL outlines from `tt_FragPos`, `set_shader_uniform` at run time, transparency, half block, `on_event` (mouse and keys) | none |
| `2d/lava_lamp.py` | Wax blobs rising, merging and splitting in a lava lamp; `space` changes the palette, `g` switches between color and glyphs | TTSL metaballs, `tt_Time`, `tt_Resolution`, half block, glyph chosen by the shader, `on_event` (keys), `set_material_id` | none |
| `2d/murmuration.py` | A flock of glyph birds folding over a dusk sky: it follows the mouse, a click sends a hawk that splits it, the wheel changes the number of birds | `TT2DPoints` pool, `set_material_id` by heading, glyph points drawn over a shaded background (transparent pass), `on_event` (move, click, wheel), `delta_time` simulation with a neighbour grid, TTSL sky, `tt_Resolution`, half block | none |
| `2d/spirograph.py` | A spirograph drawing rosettes with its wheels turning: left / right change the lobes, up / down the pen, `space` clears, the wheel zooms | `TT2DLines`, `segment_uv` as data for the shader (progress, half cell), TTSL on lines, transparency, buffers rebuilt at run time, 2D zoom, `on_event` (keys and scroll) | none |
| `2d/dune_caravan.py` | A camel caravan crossing a layered desert you travel through: arrows or drag move, the wheel zooms, `m` changes the scale mode, `t` the time of day | 2D camera position, zoom and scale modes, parallax layers in one TTSL shader, many uniforms set every frame with `set_shader_uniform`, transparency, distance-field texture made in code, half block, `on_event` (mouse and keys) | none |
| `2d/fireworks.py` | Fireworks over a city skyline mirrored in the water, with a finale every 20 seconds | TTSL, `TT2DPoints` scaled by their transform, `TT2DLines` trails, `TT2DPolygon` discs, one material per firework with `tt_Time` as its age, glyph chosen by the shader, additive glow (transparent pass), half block, 7-bit color | none |
| `2d/wind_map.py` | A wind map drawn with strokes that follow the flow: a whirl follows the mouse, a click pins it, the wheel changes its strength, `g` changes the stroke family, `space` holds the weather | TTSL, glyph read from a direction table (`tt_texel`, `int(x)`), `for` over a uniform array of twelve whirls set every frame, dashes made of noise averaged along the flow, table changed at run time through an `int` uniform, nodes added and removed at run time, `on_event` (mouse and keys) | none |
| `2d/dungeon_torch.py` | A roguelike map lit by the torch you carry: walls and pillars cast shadows, a click moves a second light, doors open, explored places stay dimly drawn, the torch burns down; the hero walks alone until the first key | TTSL, map in a texture (`tt_texel`), shadows of two lights walked in the shader, look table (tile, light) to (glyph, color), `update_texture` for doors and explored cells, map and table changed through `int` uniforms, nodes added and removed at run time, `draw_text`, `on_event` (keys and mouse) | none |
| `2d/aquarium.py` | ASCII fish typed in the source swim, turn and pass in front of each other; a click drops food, `space` lowers a hook, `s` calls the shark | TTSL, text stored in a texture (alpha = glyph), twenty sprites composed in one shader from uniform arrays, see-through spaces, bodies filled from the outline, a quad sprite and a line on the transparent pass, nodes added and removed at run time, `on_event` (keys and mouse) | none |
| `2d/glyph_rain.py` | Falling characters that develop a picture or decode a text, then wash it away; the mouse is a lens through the rain, `space` goes to the next page, `c` and `m` change the characters and the tones | TTSL, glyph computed from families that sit side by side in the glyph table, tone ramp and text read from textures (`add_text_texture`, `tt_texel`), pages changed through `int` uniforms, `tt_Resolution`, 7-bit color, `on_event` (keys and mouse) | none |
| `2d/pipes.py` | Pipes grow, turn and fill the screen; the shader works out each corner from the neighbor cells; `g` switches between ASCII and box-drawing characters, `p` runs water, scroll below zero shrinks the pipes | TTSL, junction table (16 glyphs per character set), neighbor cells read with `tt_texel` in a loop, `int` arithmetic, a layout texture replaced with `update_texture`, `on_event` (keys and mouse) | none |
| `2d/tide_tank.py` | A tank of water you throw stones into: the waves bounce off the walls and carry a paper boat, and the surface moves in eighths of a cell; `w` wind, `t` tide, `b` compares with full blocks | TTSL, partial block glyphs computed with `int` arithmetic, front and back colors in one cell, heights written in a one-row texture each frame with `update_texture`, a bottom bent by the slope of the water, text and meters drawn over the picture with `draw_text`, `on_event` (keys, click, drag) | none |
| `2d/orrery.py` | A clockwork solar system drawn with quadrant blocks, four dots per cell, with a divider to drag that shows the one-dot version; a click follows a planet from close by, `[` and `]` change the speed of the clock | TTSL, four samples per cell turned into two colors, a mask and a glyph read with `tt_texel`, `for` over uniform arrays (`vec4`, `vec3`), lit side and trails worked out in the shader, names drawn with `draw_text`, `on_event` (drag, scroll, click, keys) | none |
| `2d/contour_island.py` | The survey map of an island, in contour lines made of box-drawing characters: raise hills and dig bays with the mouse, bring the tide in with `t`; a walker goes round on a path of constant height | TTSL, four corner heights per cell turned into a line glyph (marching squares) read with `tt_texel`, `for` over uniform arrays, slope shading, the same ground computed in Python for the summits and the walker, labels with `draw_text`, `on_event` (mouse held, scroll, keys) | none |
| `2d/wildfire.py` | A forest that burns and grows back: light fires, cut firebreaks, plant trees, turn the wind, call lightning with `l`; the characters on the screen are the only memory of the world | TTSL cellular automaton whose state is the glyph of the previous frame (`tt_previousGlyphAt`), light that spreads and fades in the previous back color (`tt_previousBackAt`), `for` over the eight neighbors, uniforms for wind, brush and lightning, trees counted from the canvas with `get_canvas_cell`, a graph with `draw_text`, `on_event` (buttons, scroll, keys) | none |

## 3D

| Demo | What it shows | Features | Assets |
|------|---------------|----------|--------|
| `3d/triangle_test.py` | A few triangles and a point gizmo | `Prefab3D.unitary_triangle`, `gizmo_points` | none |
| `3d/polygon_visualizer.py` | Square, circle and axis gizmos | `Prefab3D.unitary_square`, `unitary_circle`, `gizmo_lines` | none |
| `3d/some_models.py` | Textured cubes and a car model | `fast_load`, texture materials, `on_event` | `models/` |
| `3d/city_01.py`, `3d/city_02.py` | A rotating town model you can walk through | `fast_load`, `TT3DFpsView` | `models/cities/` |
| `3d/dust.py` | A large game level you can walk through, with sun, haze and sky | `load_obj`, `TT3DFpsView`, large buffers, one TTSL shader for many textures, `LightBuffer`, sky sphere, `set_material_id`, `tt_FragPos` / `tt_Resolution` dither | downloaded on first run |
| `3d/ttsl_texture_cube.py` | A textured rotating cube | TTSL, `tt_texture` | `models/test_screen32.bmp` |
| `3d/ttsl_texture_half_block_cube.py` | The same cube with twice the vertical detail | TTSL, `tt_TexCoord1`, `▀` half block | `models/test_screen32.bmp` |
| `3d/ttsl_texture_cube_modes.py` | Full block vs half block, nearest vs bilinear | TTSL, texture filter modes | `models/test_screen32.bmp` |
| `3d/ttsl_fog.py` | A room whose walls fade with distance | TTSL, `tt_FragDepth`, `tt_Near` / `tt_Far`, one shader for several materials | none |
| `3d/ttsl_fog_glyph_shadows.py` | The same room, with depth shown by glyphs | TTSL, `tt_FragDepth`, glyph chosen by the shader | none |
| `3d/ttsl_lighting.py` | A sphere lit by three lights | TTSL, `LightBuffer`, `tt_Normal`, `tt_ViewPos` | none |
| `3d/ttsl_normal_viewpos.py` | Two spheres: color shading and glyph shading | TTSL, `tt_Normal`, `tt_ViewPos`, glyph ramp | none |
| `3d/ttsl_planet.py` | A small solar system from one shader | TTSL, one shader for several materials, `tt_Time`, `LightBuffer`, half block, glyph points, orbiting camera | none |
| `3d/ringed_planet.py` | A gas giant with rings and eclipses | TTSL, analytic shadows, smooth sphere normals, transparency, `LightBuffer` | none |
| `3d/lantern_lake.py` | Lanterns rising over a lake that mirrors them | TTSL, procedural sky, transparency, `LightBuffer`, `tt_FragCoord` | none |
| `3d/neon_drive.py` | An endless neon road towards a striped sunset | TTSL, three shaders through one helper, half block, reshaped cube prefab, `tt_ViewPos` fog, `LightBuffer` | none |
| `3d/winter_night.py` | A pine tree with a twinkling garland under an aurora, in falling snow | TTSL, cones from `unitary_circle`, `LightBuffer` (one light per bulb), glyph points drawn over the scene (transparent pass), half block | none |
| `3d/crystal_cave.py` | A dark cave of crystals lit by a wisp that follows the mouse; a click leaves a colored ember, the wheel changes the height, `c` clears | TTSL, `on_event` (mouse and keys), cursor unprojected to a 3D ray, `LightBuffer` lights moved at run time, specular highlight, spikes from `unitary_circle`, glyph points, half block | none |
| `3d/fireworks.py` | Fireworks over a night skyline: a click sends a rocket to the cursor, `space` fires a salvo; each burst lights the towers and the water | TTSL, `on_event` (mouse and keys), cursor unprojected to a 3D ray, pools of glyph points, `set_material_id` at run time, one `LightBuffer` light per burst, hashed windows on cubes, half block | none |
| `3d/cipher_cube.py` | A playable Rubik's cube with ASCII stickers: `u d l r f b` turn a face as you see it, drag orbits, `h` gives a hint, `x` solves it; three levels against the clock | Atlas texture of glyphs, one material for 26 pieces, `TT3DNode` as a common parent, turns animated then applied with integers, text texture read with `tt_texel`, mouse capture, attract mode | none |
| `3d/deep_tank.py` | A first-person dive in a flooded crater full of ASCII fish, with a camera and 12 photos: arrows swim and turn, `w` / `s` rise and sink, the mouse looks around and aims, a click shoots; `f` throws food (the small fish come, then the shark), `l` lamp, `n` night, `a` album | A first-person camera in a world of meshes (height field, rock stacks, temple, kelp) whose shaders choose the characters, hand-drawn sprites in four sizes and four sides chosen by distance and heading, placed on whole cells at their real depth so that a rock hides them, one atlas and a pool of quads per drawing, `tt_ViewPos` fog and lamp cone, relief in a bilinear texture, blob shadows from a uniform array, `get_canvas_cell` / `set_canvas_cell` for the photos, glyph points, sonar, attract mode | none |
| `3d/contour_glider.py` | Fly a paper plane over an endless map drawn with contour lines, and drop the mail in nine villages: arrows, or hold the mouse; `space` drops a letter, `t` sunset, night, dawn, noon, `c` shows the map from above | Height and light written in the UVs, contour lines in four directions from the plane of each triangle, a world that repeats itself in 16 tiles with no visible border, fog that melts into the sky, sprites hidden by the depth buffer, a glider with lift and stall, attract mode with an autopilot | none |
| `3d/cryptex.py` | A word-guessing game on a cylinder of five rings: type, use the arrows, or throw a ring with the mouse; `enter` tries the word, the metal turns green or yellow ring by ring, and the cylinder opens | A 26-letter font rolled around the rings and drawn with its own letters, one 5x26 texture for the color of every letter, a magnifier placed on whole terminal cells, spring and friction for heavy rings, attract mode with a solver | none |
| `3d/domino_mural.py` | 180 dominoes in rows: push one with a click, the wave reveals a picture or a word you type (`w`), `r` runs time backwards; `g` for ten puzzle levels with splitters, heavy and slow dominoes | One texture for the picture and the fronts, one material for all, a fall that is a formula of the age, transforms only for the pieces that move, mouse picking with a ray, levels as strings with a stored answer | none |
| `3d/cube_snake.py` | Snake on a small cube planet: `left` / `right` turn, `up` dashes, over an edge the whole world rolls; stars, ponds, rocks and holes to the other side, an arrow points to the fruit | The whole board in one 72x12 texture written with `update_texture`, tile drawings in an atlas, twelve triangles, edges crossed with vectors and no special case, `glm.slerp` for the rolling view, nebula in screen space, attract mode with a path finder | none |
| `3d/storm_keeper.py` | A lighthouse in a storm: aim the beam with the mouse and bring the ships home between the rocks, `space` narrows the beam, `h` is the foghorn, lightning shows the whole sea | Sea on one quad with a light computed by a dot product, the same text of the formula run by the shader and by the rules, beam and rain drawn in screen space from projected points, one material per rock, ASCII sprites written on the canvas with `get_depth_buffer_cell` for occlusion, ray through a cell for the mouse, attract mode | none |
| `3d/glyph_well.py` | A tube shooter: climbers, splitters and weavers come up a well of code, `left` / `right` or the mouse choose the lane, `space` or a held click fires, `x` is the superzapper, and a dive leads to the next wave | One tube and one shader that reads lane and depth from the UV, uniform array for the spikes, a ring of light driven by a uniform, pools of meshes and glyph points with `set_material_id`, field of view that opens in the dive, rules in a class without drawing, projection by hand for the mouse, attract mode played by an autopilot | none |
| `3d/popup_book.py` | A paper pop-up book in five spreads: `right` / `left` or a drag turn the page and the ASCII cut-outs unfold, `space` pulls the tab, `n` night, 12 hidden notes to click | Hinged cards made of runs of characters, one character per cell on every terminal size, a page of eight strips that bends, two textures on a two-sided page, shadows from an array uniform, pieces hidden under the page by the depth buffer, atlas texture, projection by hand for the clicks, attract mode | none |
| `3d/glyph_lens.py` | The spinning ASCII donut, and a lens that redraws it in another of six ASCII styles: spin it, sweep the lens and change styles to find a hidden word | TTSL glyph matcap (color and glyph read from one texture by surface normal), normals baked in a bilinear texture, `update_texture`, uniforms set every frame, `draw_text` HUD and lens outline, meshes from parametric surfaces, `BINDINGS` with a footer inside the view, attract mode, `on_event` (mouse and keys) | none |
| `3d/engraving.py` | Solid shapes drawn with a pen: an outline that follows the edges, also where a part passes in front of another, and hatching that goes round the volumes; `s` changes the style (ink, hatching, blueprint), `o` the shape, `[` and `]` the outline | TTSL, depth of each cell hidden in the back color and read back by its neighbors with `tt_previousBackAt`, stroke directions and tone ramp read with `tt_texel`, smooth normals from a texture, generated `TT3DPolygon` meshes, `tt_ViewPos`, a frame and a title with `draw_text`, `on_event` (drag, scroll, keys) | none |
| `3d/sprite_wood.py` | A night walk through a wood where every tree is one flat quad with a picture typed in the source: `c` turns the cutout off and on, `l` is lightning, `left` / `right` turn, `space` stops | Sprite nodes (`TT3DSprite`: one quad that faces the camera by itself, no facing matrix in Python), cutout materials (`cutout=True`: the cells a sprite leaves empty hide nothing), one material per drawing and the tint of each tree as a uniform of its node (`set_uniform`), fog, night color and lightning as global uniforms (`rc.set_global_uniform`), pictures typed as text and stored in textures, `tt_ViewPos` fog, `set_cutout` at run time, a wood that repeats itself around a camera that does not move | none |

## Tools

| File | What it is |
|------|------------|
| `demos/all.py` | Launcher: lists every demo above, filters them by [tag](#tags) or by words, and shows the frame rate while one runs |
| `demos/ttsl.py` | TTSL explorer: edit a shader, see the compiler output and a live preview |

## Which demo shows...

| I want to see | Look at |
|---------------|---------|
| The least code that draws something | `2d/standalone.py`, `3d/triangle_test.py` |
| A first TTSL shader | `2d/ttsl_square.py` |
| One shader shared by several materials | `3d/ttsl_fog.py`, `3d/ttsl_planet.py` |
| Uniforms changed while the scene runs | `2d/clockwork.py`, `2d/dune_caravan.py`, `2d/wind_map.py` (an array) |
| Lights | `3d/ttsl_lighting.py`, then `3d/ttsl_planet.py`; `3d/crystal_cave.py` to move them yourself |
| Four dots per cell in 2D, with the quadrant blocks | `2d/orrery.py` |
| Twice the vertical resolution | `3d/ttsl_texture_half_block_cube.py` |
| Single against double rendering, live | `3d/neon_drive.py`, or any 3D half block demo (switch with `m`) |
| The shader choosing the glyph | `2d/concentric_waves.py`, `2d/lava_lamp.py`, `2d/fireworks.py`, `3d/ttsl_fog_glyph_shadows.py`, `2d/wind_map.py` (from a table), `2d/glyph_rain.py` (computed), `3d/glyph_lens.py` (from a texture), `2d/pipes.py` (from the neighbor cells), `2d/contour_island.py` (from the corners of the cell) |
| Text over the scene, a footer, a small game | `3d/glyph_lens.py`, `3d/cipher_cube.py`, `3d/deep_tank.py`, `3d/popup_book.py`, `3d/glyph_well.py`, `3d/storm_keeper.py`, `3d/cube_snake.py`, `3d/domino_mural.py`, `3d/cryptex.py`, `3d/contour_glider.py`, `2d/dungeon_torch.py`, `2d/tide_tank.py` (text only) |
| Hand-drawn ASCII sprites in 3D | `3d/deep_tank.py`, `3d/popup_book.py`, `3d/storm_keeper.py` |
| A sprite on one quad, whose empty part hides nothing (cutout) | `3d/sprite_wood.py` |
| A node that faces the camera by itself (`TT3DSprite`, `billboard`) | `3d/sprite_wood.py` |
| One material for many objects, a value per node (`node.set_uniform`) | `3d/sprite_wood.py` |
| One value for every shader (`rc.set_global_uniform`) | `3d/sprite_wood.py` |
| Smooth shading on a coarse mesh | `3d/glyph_lens.py` and `3d/engraving.py` (normals in a texture), `3d/ringed_planet.py` |
| Shadows computed in a shader, a map in a texture | `2d/dungeon_torch.py` |
| Data computed in Python for each frame, read by a shader | `2d/tide_tank.py` (a texture), `2d/wind_map.py` (a uniform array) |
| State kept in the previous frame | `2d/wildfire.py` (glyphs and colors), `3d/engraving.py` (depth, for the outlines) |
| Drawings or text stored in a texture | `2d/aquarium.py`, `2d/glyph_rain.py` |
| Lines with a shader | `2d/spirograph.py` |
| The 2D camera (position, zoom, scale modes) | `2d/dune_caravan.py` |
| Many moving nodes | `2d/murmuration.py` |
| Nodes added and removed while the scene runs | `2d/wind_map.py`, `2d/dungeon_torch.py`, `2d/aquarium.py` |
| A node hierarchy in motion | `2d/clockwork.py`, `3d/cipher_cube.py` |
| A complete 2D scene | `2d/aquarium.py`, `2d/fireworks.py`, `2d/dune_caravan.py`, `2d/murmuration.py` |
| Transparency | `2d/bouncing_clock.py`, `3d/ringed_planet.py` |
| Loading a model file | `3d/some_models.py`, `3d/city_01.py` |
| Lighting a loaded, textured model | `3d/dust.py` |
| Keyboard and mouse | `2d/mouse_pointer.py`, `2d/murmuration.py`, `2d/dune_caravan.py`, `2d/wind_map.py`, `3d/city_01.py`, `3d/crystal_cave.py`, `3d/fireworks.py` |
| The mouse acting on a 3D scene | `3d/crystal_cave.py` (cursor to a ray, then to the floor), `3d/fireworks.py` |
| A complete procedural scene | `3d/lantern_lake.py`, `3d/ringed_planet.py`, `3d/ttsl_planet.py`, `3d/neon_drive.py`, `3d/winter_night.py`, `3d/crystal_cave.py`, `3d/fireworks.py` |
| Glyphs drawn over a shaded background | `3d/winter_night.py` (snowflakes), `3d/fireworks.py` (sparks) |
| A prefab reshaped into another mesh | `3d/neon_drive.py` (cube to pyramid), `3d/lantern_lake.py` |
