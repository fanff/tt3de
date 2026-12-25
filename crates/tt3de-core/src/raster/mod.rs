use nalgebra_glm::{TVec2, Vec2, Vec3, Vec4};
use primitivbuffer::{PointInfo, PrimitivReferences, PrimitiveBuffer, PrimitiveElements};

use crate::{
    drawbuffer::{
        drawbuffer::{CanvasCell, DrawBuffer},
        previous_frame::bind_previous_frame,
    },
    material::{
        bump_material_apply_generation_for_pass, material_draws_fragment, materials::Material,
        set_material_pass_resolution, MaterialBuffer,
    },
    primitivbuffer::*,
    texturebuffer::texture_buffer::TextureBuffer,
    vertexbuffer::{uv_buffer::UVBuffer, vertex_buffer::VertexBuffer},
};

pub mod raster_line;
use raster_line::*;

pub mod raster_point;
use raster_point::*;

pub mod raster_rect;
use raster_rect::*;
pub mod raster_triangle_tomato;
use raster_triangle_tomato::*;

pub mod vertex;
use vertex::*;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PassTag {
    Opaque,
    Transparent,
}

fn primitive_references(element: &PrimitiveElements) -> &PrimitivReferences {
    match element {
        PrimitiveElements::Line { fds, .. } => fds,
        PrimitiveElements::Point { fds, .. } => fds,
        PrimitiveElements::Static { fds, .. } => fds,
        PrimitiveElements::Triangle3D(t) => &t.primitive_reference,
        PrimitiveElements::Rect(r) => &r.primitive_reference,
    }
}

fn primitive_matches_pass(element: &PrimitiveElements, pass: Option<PassTag>) -> bool {
    let is_transparent = primitive_references(element).transparent;
    match pass {
        None => true,
        Some(PassTag::Opaque) => !is_transparent,
        Some(PassTag::Transparent) => is_transparent,
    }
}

/// Where the rasterizers write the fragments of a primitive: the cells it covers, with
/// their depth and what a material needs to shade them.
///
/// A [`DrawBuffer`] keeps every fragment that passes its depth test. [`CutoutSink`] first
/// asks the material of the primitive if the fragment draws anything.
pub trait FragmentSink {
    fn row_count(&self) -> usize;
    fn col_count(&self) -> usize;
    /// See [`DrawBuffer::set_depth_content`].
    fn set_depth_content(
        &mut self,
        row: usize,
        col: usize,
        depth: f32,
        normal: Vec3,
        view_pos: Vec3,
        uv: Vec2,
        uv_1: Vec2,
        node_id: usize,
        geom_id: usize,
        material_id: usize,
        primitive_id: usize,
        front_facing: bool,
        line_coord: f32,
        point_coord: Vec2,
    );
}

impl<const DEPTHCOUNT: usize> FragmentSink for DrawBuffer<DEPTHCOUNT, f32> {
    #[inline]
    fn row_count(&self) -> usize {
        self.row_count
    }

    #[inline]
    fn col_count(&self) -> usize {
        self.col_count
    }

    #[inline]
    fn set_depth_content(
        &mut self,
        row: usize,
        col: usize,
        depth: f32,
        normal: Vec3,
        view_pos: Vec3,
        uv: Vec2,
        uv_1: Vec2,
        node_id: usize,
        geom_id: usize,
        material_id: usize,
        primitive_id: usize,
        front_facing: bool,
        line_coord: f32,
        point_coord: Vec2,
    ) {
        // the method of the buffer, not this one: an inherent method comes first
        DrawBuffer::set_depth_content(
            self,
            row,
            col,
            depth,
            normal,
            view_pos,
            uv,
            uv_1,
            node_id,
            geom_id,
            material_id,
            primitive_id,
            front_facing,
            line_coord,
            point_coord,
        );
    }
}

/// What the rasterizer needs to shade a fragment before it is written: see
/// [`raster_all_cutout`].
pub struct CutoutShading<'a, const TEXTURESIZE: usize> {
    pub materials: &'a MaterialBuffer,
    pub textures: &'a TextureBuffer<TEXTURESIZE>,
    pub uvs: &'a UVBuffer<f32>,
    /// Canvas of the previous frame, for the shaders that read it (``tt_previous*``).
    pub previous_frame: Option<&'a [CanvasCell]>,
}

/// The fragments of one primitive whose material is a cutout: a fragment the material
/// leaves empty is not written, so it hides nothing.
struct CutoutSink<'a, const DEPTHCOUNT: usize, const TEXTURESIZE: usize> {
    buffer: &'a mut DrawBuffer<DEPTHCOUNT, f32>,
    material: &'a Material,
    primitive: &'a PrimitiveElements,
    textures: &'a TextureBuffer<TEXTURESIZE>,
    uvs: &'a UVBuffer<f32>,
}

impl<const DEPTHCOUNT: usize, const TEXTURESIZE: usize> FragmentSink
    for CutoutSink<'_, DEPTHCOUNT, TEXTURESIZE>
{
    fn row_count(&self) -> usize {
        self.buffer.row_count
    }

    fn col_count(&self) -> usize {
        self.buffer.col_count
    }

    fn set_depth_content(
        &mut self,
        row: usize,
        col: usize,
        depth: f32,
        normal: Vec3,
        view_pos: Vec3,
        uv: Vec2,
        uv_1: Vec2,
        node_id: usize,
        geom_id: usize,
        material_id: usize,
        primitive_id: usize,
        front_facing: bool,
        line_coord: f32,
        point_coord: Vec2,
    ) {
        let (material, primitive, textures, uvs) =
            (self.material, self.primitive, self.textures, self.uvs);
        self.buffer.set_depth_content_if(
            row,
            col,
            depth,
            normal,
            view_pos,
            uv,
            uv_1,
            node_id,
            geom_id,
            material_id,
            primitive_id,
            front_facing,
            line_coord,
            point_coord,
            |pixinfo, depth_cell, depth_layer| {
                material_draws_fragment(
                    material,
                    pixinfo,
                    primitive,
                    textures,
                    uvs,
                    depth_cell,
                    depth_layer,
                )
            },
        );
    }
}

// function that "set stuff" in the drawing buffer; assuming its a double raster
fn set_pixel_double_weights<S: FragmentSink>(
    prim_ref: &PrimitivReferences,
    drawing_buffer: &mut S,
    depth: f32,
    normal: Vec3,
    col: usize,
    row: usize,
    u0: f32,
    v0: f32,
    u1: f32,
    v1: f32,
    point_coord: Vec2,
) {
    let w = TVec2::new(u0, v0);
    let w_alt = TVec2::new(u1, v1);
    drawing_buffer.set_depth_content(
        row,
        col,
        depth,
        normal,
        Vec3::zeros(),
        w,
        w_alt,
        prim_ref.node_id,
        prim_ref.geometry_id,
        prim_ref.material_id,
        prim_ref.primitive_id,
        true,
        0.0,
        point_coord,
    );
}

#[allow(dead_code)]
fn barycentric_coord(
    pa: &PointInfo<f32>,
    pb: &PointInfo<f32>,
    pc: &PointInfo<f32>,
    row: usize,
    col: usize,
) -> (f32, f32, f32) {
    let pa_col = pa.p.y;
    let pa_row = pa.p.x;
    let pb_col = pb.p.y;
    let pb_row = pb.p.x;
    let x3 = pc.p.y;
    let y3 = pc.p.x;
    let p_col = col as f32;
    let p_row = row as f32;

    // calculate the bar
    let denom = (pb_row - y3) * (pa_col - x3) + (x3 - pb_col) * (pa_row - y3);
    let w1 = ((pb_row - y3) * (p_col - x3) + (x3 - pb_col) * (p_row - y3)) / denom;
    let w2 = ((y3 - pa_row) * (p_col - x3) + (pa_col - x3) * (p_row - y3)) / denom;

    // that way of doing the calculation might be more stable on the edges
    let w3 = 1.0 - w1 - w2;
    //let w3 = ((pa_row - pb_row) * (p_col - pa_col) + (pb_col - pa_col) * (p_row - pa_row)) / denom;

    (w1, w2, w3)
}
#[allow(dead_code)]
fn barycentric_coord_shift(
    pa: &PointInfo<f32>,
    pb: &PointInfo<f32>,
    pc: &PointInfo<f32>,
    lower_shift: f32,
    row: usize,
    col: usize,
) -> (f32, f32, f32) {
    let x1 = pa.p.y;
    let y1 = pa.p.x;
    let x2 = pb.p.y;
    let y2 = pb.p.x;
    let x3 = pc.p.y;
    let y3 = pc.p.x;
    let px = col as f32;
    let py = (row as f32) + lower_shift;

    let denom = (y2 - y3) * (x1 - x3) + (x3 - x2) * (y1 - y3);
    let w1 = ((y2 - y3) * (px - x3) + (x3 - x2) * (py - y3)) / denom;
    let w2 = ((y3 - y1) * (px - x3) + (x1 - x3) * (py - y3)) / denom;
    let w3 = 1.0 - w1 - w2;

    (w1, w2, w3)
}

pub fn raster_element<S: FragmentSink>(
    element: &PrimitiveElements,
    _vertexbuffer: &VertexBuffer<Vec4>,
    drawing_buffer: &mut S,
) {
    match element {
        PrimitiveElements::Line { fds, pa, pb } => {
            raster_line(drawing_buffer, fds, pa, pb);
        }
        PrimitiveElements::Point { fds, point, uv: _ } => {
            raster_point_info(drawing_buffer, fds, point);
        }
        PrimitiveElements::Triangle3D(t) => {
            // raster_triangle(drawing_buffer, &t.primitive_reference, &t.pa, &t.pb, &t.pc);
            tomato_draw_triangle(drawing_buffer, &t.primitive_reference, &t.pa, &t.pb, &t.pc)
        }
        PrimitiveElements::Rect(rect) => {
            raster_prect(drawing_buffer, &rect);
        }

        PrimitiveElements::Static { fds: _, index: _ } => todo!(),
    }
}

/// Rasterize the primitives of a pass. Every fragment that passes the depth test is
/// written: the cutout flag of the materials is ignored (see [`raster_all_cutout`]).
pub fn raster_all<const DEPTHCOUNT: usize>(
    primitivbuffer: &PrimitiveBuffer,
    vertexbuffer: &VertexBuffer<Vec4>,
    drawing_buffer: &mut DrawBuffer<DEPTHCOUNT, f32>,
    pass_filter: Option<PassTag>,
) {
    for primitiv_idx in 0..primitivbuffer.current_size {
        let element = primitivbuffer.content[primitiv_idx];
        if primitive_matches_pass(&element, pass_filter) {
            raster_element(&element, vertexbuffer, drawing_buffer)
        }
    }
}

/// [`raster_all`] with the cutout materials (see [`Material::cutout`]) taken into account.
///
/// A fragment of a cutout material is shaded before it is written. When the material
/// leaves it empty (alpha 0 for the front and the back colors), the fragment is dropped:
/// it does not take the depth of the cell, and what is behind stays visible. This is the
/// alpha test of a sprite, a fence or a leaf drawn on one quad.
///
/// The material runs on the calling thread, once for each fragment that passes the depth
/// test, and again for the visible ones in the material pass. Other materials cost
/// nothing more than with [`raster_all`]. Shaders that read lights need them bound (see
/// [`crate::lightbuffer::bind_frame_lights`]), like in a material pass.
pub fn raster_all_cutout<const DEPTHCOUNT: usize, const TEXTURESIZE: usize>(
    primitivbuffer: &PrimitiveBuffer,
    vertexbuffer: &VertexBuffer<Vec4>,
    drawing_buffer: &mut DrawBuffer<DEPTHCOUNT, f32>,
    pass_filter: Option<PassTag>,
    shading: &CutoutShading<TEXTURESIZE>,
) {
    if !shading.materials.has_cutout() {
        return raster_all(primitivbuffer, vertexbuffer, drawing_buffer, pass_filter);
    }
    // Shaders run here like in a material pass: fresh uniforms, the size of the buffer
    // and the previous frame.
    bump_material_apply_generation_for_pass();
    set_material_pass_resolution(drawing_buffer.col_count, drawing_buffer.row_count);
    let _previous = bind_previous_frame(
        shading.previous_frame,
        drawing_buffer.col_count,
        drawing_buffer.row_count,
    );
    for element in &primitivbuffer.content[..primitivbuffer.current_size] {
        if !primitive_matches_pass(element, pass_filter) {
            continue;
        }
        let material_id = primitive_references(element).material_id;
        match shading.materials.mats.get(material_id) {
            Some(material) if material.cutout() => {
                let mut sink = CutoutSink {
                    buffer: &mut *drawing_buffer,
                    material,
                    primitive: element,
                    textures: shading.textures,
                    uvs: shading.uvs,
                };
                raster_element(element, vertexbuffer, &mut sink)
            }
            _ => raster_element(element, vertexbuffer, drawing_buffer),
        }
    }
}

#[cfg(test)]
mod test_cutout {
    use nalgebra_glm::{vec2, vec3, vec4};

    use super::*;
    use crate::{
        drawbuffer::{
            blend::{BlendMode, GlyphPolicy},
            drawbuffer::{
                apply_material_on, apply_material_transparent_on, Color, DepthBufferCell, PixInfo,
            },
        },
        material::{
            shader_material::{ShaderMaterial, UniformValue},
            textured::BaseTexture,
        },
        primitivbuffer::primitiv_triangle::PTriangle3D,
        texturebuffer::{toglyph_methods::ToGlyphMethod, FilterMode, RGBA},
    };

    const SIZE: usize = 4;
    const FAR: f32 = 10.0;
    const WALL: usize = 1;
    const SPRITE: usize = 2;
    const WALL_COLOR: Color = Color {
        r: 0,
        g: 0,
        b: 200,
        a: 255,
    };
    const SPRITE_COLOR: Color = Color {
        r: 250,
        g: 10,
        b: 20,
        a: 255,
    };

    /// A quad over the whole view; `u` goes from 0 on the left to 1 on the right.
    fn add_quad(
        primitives: &mut PrimitiveBuffer,
        material_id: usize,
        depth: f32,
        transparent: bool,
    ) {
        let size = SIZE as f32;
        let corner = |x: f32, y: f32| {
            Vertex::new(
                vec4(x * size, y * size, depth, 1.0),
                vec3(0.0, 0.0, 1.0),
                vec2(x, y),
                Vec3::zeros(),
            )
        };
        let (a, b, c, d) = (
            corner(0.0, 0.0),
            corner(1.0, 0.0),
            corner(1.0, 1.0),
            corner(0.0, 1.0),
        );
        primitives.add_triangle(0, 0, material_id, a, b, c, transparent);
        primitives.add_triangle(0, 0, material_id, c, d, a, transparent);
    }

    /// One texture, two texels wide: the left half of a quad is drawn, the right half is
    /// empty.
    fn textures() -> TextureBuffer<16> {
        let mut textures = TextureBuffer::new(1);
        textures
            .add_texture_from_iter(
                2,
                1,
                vec![
                    RGBA::new(SPRITE_COLOR.r, SPRITE_COLOR.g, SPRITE_COLOR.b, 255),
                    RGBA::new(0, 255, 0, 0),
                ],
                false,
                false,
                FilterMode::Nearest,
            )
            .unwrap();
        textures
    }

    fn sprite_material(cutout: bool) -> Material {
        Material::BaseTexture(
            BaseTexture::new(
                0,
                0,
                0,
                0,
                true,
                true,
                true,
                true,
                true,
                true,
                ToGlyphMethod::Static(3),
                BlendMode::AlphaBlend,
                GlyphPolicy::ReplaceFromShader,
            )
            .with_cutout(cutout),
        )
    }

    /// Material 0 is what an empty cell shows, `WALL` a plain color, `SPRITE` the texture.
    fn materials(sprite: Material) -> MaterialBuffer {
        let mut materials = MaterialBuffer::new(4);
        materials.add_static(RGBA::new(0, 0, 0, 255), RGBA::new(0, 0, 0, 255), 0);
        let wall = RGBA::new(WALL_COLOR.r, WALL_COLOR.g, WALL_COLOR.b, 255);
        assert_eq!(materials.add_static(wall, wall, 1), WALL);
        assert_eq!(materials.add_material(sprite), SPRITE);
        materials
    }

    fn raster(
        buffer: &mut DrawBuffer<1, f32>,
        primitives: &PrimitiveBuffer,
        materials: &MaterialBuffer,
        textures: &TextureBuffer<16>,
        pass: Option<PassTag>,
    ) {
        let shading = CutoutShading {
            materials,
            textures,
            uvs: &UVBuffer::new(1),
            previous_frame: None,
        };
        let vertices = VertexBuffer::<Vec4>::with_capacity(1);
        raster_all_cutout(primitives, &vertices, buffer, pass, &shading);
    }

    /// The material and the depth of each cell of the second row.
    fn row(buffer: &DrawBuffer<1, f32>) -> Vec<(usize, f32)> {
        (0..SIZE)
            .map(|col| {
                (
                    buffer
                        .get_pix_buffer_content_at_row_col(1, col, 0)
                        .material_id,
                    buffer.get_depth(1, col, 0),
                )
            })
            .collect()
    }

    /// The material of every cell, row by row.
    fn drawn_materials(buffer: &DrawBuffer<1, f32>) -> Vec<usize> {
        (0..SIZE * SIZE)
            .map(|idx| {
                buffer
                    .get_pix_buffer_content_at_row_col(idx / SIZE, idx % SIZE, 0)
                    .material_id
            })
            .collect()
    }

    #[test]
    fn the_empty_part_of_a_cutout_quad_shows_what_is_behind() {
        let textures = textures();
        // whatever the order of the primitives
        for sprite_first in [false, true] {
            let mut primitives = PrimitiveBuffer::new(8);
            if sprite_first {
                add_quad(&mut primitives, SPRITE, 0.2, false);
            }
            add_quad(&mut primitives, WALL, 0.5, false);
            if !sprite_first {
                add_quad(&mut primitives, SPRITE, 0.2, false);
            }

            let materials = materials(sprite_material(true));
            let mut buffer = DrawBuffer::<1, f32>::new(SIZE, SIZE, FAR, false, false);
            raster(&mut buffer, &primitives, &materials, &textures, None);
            assert_eq!(
                row(&buffer),
                [(SPRITE, 0.2), (SPRITE, 0.2), (WALL, 0.5), (WALL, 0.5)],
                "sprite first: {sprite_first}"
            );

            apply_material_on(
                &mut buffer,
                &materials,
                &textures,
                &UVBuffer::new(1),
                &primitives,
            );
            for (col, expected) in [SPRITE_COLOR, SPRITE_COLOR, WALL_COLOR, WALL_COLOR]
                .into_iter()
                .enumerate()
            {
                let cell = buffer.get_canvas_cell(1, col);
                assert_eq!(cell.front_color, expected, "col {col}");
                assert_eq!(cell.back_color, expected, "col {col}");
            }
        }
    }

    #[test]
    fn without_the_flag_the_whole_quad_takes_the_depth() {
        let textures = textures();
        let mut primitives = PrimitiveBuffer::new(8);
        add_quad(&mut primitives, WALL, 0.5, false);
        add_quad(&mut primitives, SPRITE, 0.2, false);
        let everywhere = [(SPRITE, 0.2); SIZE];

        // the material is not a cutout
        let plain = materials(sprite_material(false));
        let mut buffer = DrawBuffer::<1, f32>::new(SIZE, SIZE, FAR, false, false);
        raster(&mut buffer, &primitives, &plain, &textures, None);
        assert_eq!(row(&buffer), everywhere);

        // `raster_all` does not look at the materials
        let mut buffer = DrawBuffer::<1, f32>::new(SIZE, SIZE, FAR, false, false);
        let vertices = VertexBuffer::<Vec4>::with_capacity(1);
        raster_all(&primitives, &vertices, &mut buffer, None);
        assert_eq!(row(&buffer), everywhere);
    }

    #[test]
    fn transparent_cutout_quads_show_each_other_and_the_opaque_picture() {
        let textures = textures();
        let far_sprite = SPRITE + 1;
        let far_color = Color::new(240, 230, 0, 255);
        let mut materials = materials(sprite_material(true));
        // the far sprite is drawn everywhere
        let color = RGBA::new(far_color.r, far_color.g, far_color.b, 255);
        materials.add_material(Material::StaticColor {
            front: true,
            back: true,
            glyph: true,
            front_color: color,
            back_color: color,
            glyph_idx: 5,
            blend_mode: BlendMode::AlphaBlend,
            glyph_policy: GlyphPolicy::ReplaceFromShader,
        });

        let mut primitives = PrimitiveBuffer::new(8);
        add_quad(&mut primitives, WALL, 0.9, false);
        add_quad(&mut primitives, SPRITE, 0.2, true);
        add_quad(&mut primitives, far_sprite, 0.5, true);

        let mut opaque = DrawBuffer::<1, f32>::new(SIZE, SIZE, FAR, false, false);
        let mut transparent = DrawBuffer::<1, f32>::new(SIZE, SIZE, FAR, false, false);
        raster(
            &mut opaque,
            &primitives,
            &materials,
            &textures,
            Some(PassTag::Opaque),
        );
        raster(
            &mut transparent,
            &primitives,
            &materials,
            &textures,
            Some(PassTag::Transparent),
        );
        assert_eq!(
            row(&transparent),
            [
                (SPRITE, 0.2),
                (SPRITE, 0.2),
                (far_sprite, 0.5),
                (far_sprite, 0.5)
            ]
        );

        let uvs = UVBuffer::new(1);
        apply_material_on(&mut opaque, &materials, &textures, &uvs, &primitives);
        apply_material_transparent_on(
            &transparent,
            &mut opaque,
            &materials,
            &textures,
            &uvs,
            &primitives,
        );
        for (col, (color, glyph)) in [
            (SPRITE_COLOR, 3),
            (SPRITE_COLOR, 3),
            (far_color, 5),
            (far_color, 5),
        ]
        .into_iter()
        .enumerate()
        {
            let cell = opaque.get_canvas_cell(1, col);
            assert_eq!(cell.front_color, color, "col {col}");
            assert_eq!(cell.glyph, glyph, "col {col}");
        }
    }

    /// A shader that returns its uniforms `front`, `back` and `glyph`.
    fn shader(front_alpha: f32, back_alpha: f32) -> ShaderMaterial {
        let mut shader = ShaderMaterial::passthrough_ret(7, 8, 9).with_cutout(true);
        shader
            .set_uniform("front", UniformValue::V4(vec4(1.0, 1.0, 1.0, front_alpha)))
            .unwrap();
        shader
            .set_uniform("back", UniformValue::V4(vec4(1.0, 1.0, 1.0, back_alpha)))
            .unwrap();
        shader
    }

    #[test]
    fn a_fragment_is_empty_when_both_halves_of_the_cell_are() {
        let textures = textures();
        let draws = |front_alpha: f32, back_alpha: f32| {
            // each call is a pass of its own, with its own shader
            bump_material_apply_generation_for_pass();
            material_draws_fragment(
                &Material::Shader(shader(front_alpha, back_alpha)),
                &PixInfo::new(),
                &PrimitiveElements::Triangle3D(PTriangle3D::zero()),
                &textures,
                &UVBuffer::new(1),
                &DepthBufferCell::<f32, 1>::new(),
                0,
            )
        };
        assert!(!draws(0.0, 0.0));
        assert!(draws(1.0, 0.0));
        assert!(draws(0.0, 1.0));
        // any alpha that is not zero draws
        assert!(draws(0.1, 0.0));
    }

    #[test]
    fn a_cutout_shader_runs_with_the_uniforms_of_the_frame() {
        let textures = textures();
        let mut primitives = PrimitiveBuffer::new(8);
        add_quad(&mut primitives, WALL, 0.5, false);
        add_quad(&mut primitives, SPRITE, 0.2, false);
        let mut materials = materials(Material::Shader(shader(0.0, 0.0)));

        let mut buffer = DrawBuffer::<1, f32>::new(SIZE, SIZE, FAR, false, false);
        raster(&mut buffer, &primitives, &materials, &textures, None);
        assert_eq!(drawn_materials(&buffer), [WALL; SIZE * SIZE]);

        // No material pass in between: the first fragment must not run with the registers
        // the last frame left.
        let Material::Shader(shader) = &mut materials.mats[SPRITE] else {
            unreachable!()
        };
        shader
            .set_uniform("back", UniformValue::V4(vec4(1.0, 1.0, 1.0, 1.0)))
            .unwrap();
        let mut buffer = DrawBuffer::<1, f32>::new(SIZE, SIZE, FAR, false, false);
        raster(&mut buffer, &primitives, &materials, &textures, None);
        assert_eq!(drawn_materials(&buffer), [SPRITE; SIZE * SIZE]);
    }
}
