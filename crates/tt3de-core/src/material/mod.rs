use super::texturebuffer::texture_buffer::TextureBuffer;
use super::texturebuffer::RGBA;
use crate::vertexbuffer::uv_buffer::UVBuffer;
use crate::{
    drawbuffer::blend::{BlendMode, GlyphPolicy},
    drawbuffer::drawbuffer::{CanvasCell, DepthBufferCell, PixInfo},
    primitivbuffer::primitivbuffer::PrimitiveBuffer,
};

use nalgebra_glm::Number;
pub mod debug_mat;
use debug_mat::*;

pub mod materials;
use materials::*;
pub mod shader_material;
use shader_material::*;

/// Invalidate thread-local TTSL register caches for a new full-buffer material pass.
pub fn bump_material_apply_generation_for_pass() {
    shader_material::bump_material_apply_generation();
}

/// Size of the buffer being shaded, in cells: the value of ``tt_Resolution`` for the
/// shaders run by the calling thread. Call it on every thread that shades, before the
/// first cell of a pass.
pub fn set_material_pass_resolution(col_count: usize, row_count: usize) {
    shader_material::set_pass_resolution(col_count, row_count);
}

pub mod textured;

use textured::*;
pub mod noise_mat;
use noise_mat::*;

pub struct MaterialBuffer {
    pub max_size: usize,
    pub current_size: usize,
    pub mats: Box<[Material]>,
}

impl MaterialBuffer {
    pub fn new(max_size: usize) -> Self {
        let mats = vec![Material::DoNothing {}; max_size].into_boxed_slice();
        MaterialBuffer {
            max_size,
            current_size: 0,
            mats,
        }
    }
    pub fn clear(&mut self) {
        self.current_size = 0;
    }
    pub fn add_material(&mut self, mat: Material) -> usize {
        self.mats[self.current_size] = mat;

        self.current_size += 1;
        self.current_size - 1
    }
    /// `true` when a shader of the buffer calls a TTSL ``tt_previous*`` function.
    pub fn reads_previous_frame(&self) -> bool {
        self.mats
            .iter()
            .any(|mat| matches!(mat, Material::Shader(shader) if shader.reads_previous_frame))
    }
    /// `true` when a material of the buffer is a cutout (see [`Material::cutout`]).
    pub fn has_cutout(&self) -> bool {
        self.mats[..self.current_size].iter().any(Material::cutout)
    }
    pub fn set_material(&mut self, idx: usize, mat: Material) {
        self.mats[idx] = mat;
    }

    pub fn add_static(&mut self, front_color: RGBA, back_color: RGBA, glyph_idx: u8) -> usize {
        let retur = self.current_size;
        self.mats[self.current_size] = Material::StaticColor {
            front: true,
            back: true,
            glyph: true,
            front_color,
            back_color,
            glyph_idx,
            blend_mode: BlendMode::Replace,
            glyph_policy: GlyphPolicy::PreserveExisting,
        };

        self.current_size += 1;
        retur
    }
    pub fn add_textured(&mut self, albedo_texture_idx: usize, glyph_idx: u8) -> usize {
        self.mats[self.current_size] =
            Material::Texture(Textured::new(albedo_texture_idx, glyph_idx));

        self.current_size += 1;
        self.current_size - 1
    }

    #[allow(dead_code)]
    fn add_noop(&mut self) -> usize {
        let retur = self.current_size;
        self.mats[self.current_size] = Material::DoNothing {};

        self.current_size += 1;
        retur
    }

    pub fn add_debug_depth(&mut self, glyph_idx: u8) -> usize {
        let retur = self.current_size;
        self.mats[self.current_size] = Material::DebugDepth(DebugDepth::new(glyph_idx));

        self.current_size += 1;
        retur
    }

    pub fn add_debug_uv(&mut self, glyph_idx: u8) -> usize {
        let retur = self.current_size;
        self.mats[self.current_size] = Material::DebugUV(DebugUV::new(glyph_idx));

        self.current_size += 1;
        retur
    }
}

pub fn apply_material<const SIZE: usize, const DEPTHLAYER: usize>(
    pixinfo: PixInfo<f32>,
    material_buffer: &MaterialBuffer,
    texture_buffer: &TextureBuffer<SIZE>,
    uv_buffer: &UVBuffer<f32>,
    primitive_buffer: &PrimitiveBuffer,
    depth_cell: &DepthBufferCell<f32, DEPTHLAYER>,
    depth_layer: usize,
    cell: &mut CanvasCell,
) {
    let primitive_element = &primitive_buffer.content[pixinfo.primitive_id];
    let mat = &material_buffer.mats[pixinfo.material_id];
    mat.render_mat(
        cell,
        depth_cell,
        depth_layer,
        &pixinfo,
        primitive_element,
        texture_buffer,
        uv_buffer,
    );
}

/// `true` when `material` draws something for a fragment: shaded on an empty cell, it
/// gives an alpha above 0 to the front or to the back color.
///
/// This is the test of the cutout materials (see [`Material::cutout`]). The material
/// runs on the calling thread, as in a material pass: start the pass first with
/// [`bump_material_apply_generation_for_pass`], or a shader may run with the uniforms it
/// had the last time.
pub fn material_draws_fragment<const SIZE: usize, const DEPTHLAYER: usize>(
    material: &Material,
    pixinfo: &PixInfo<f32>,
    primitive_element: &crate::primitivbuffer::primitivbuffer::PrimitiveElements,
    texture_buffer: &TextureBuffer<SIZE>,
    uv_buffer: &UVBuffer<f32>,
    depth_cell: &DepthBufferCell<f32, DEPTHLAYER>,
    depth_layer: usize,
) -> bool {
    let mut cell = CanvasCell::default();
    material.render_mat(
        &mut cell,
        depth_cell,
        depth_layer,
        pixinfo,
        primitive_element,
        texture_buffer,
        uv_buffer,
    );
    cell.front_color.a > 0 || cell.back_color.a > 0
}

pub fn apply_noise<T: Number>(noise: &NoiseMaterial, _pixinfo: &PixInfo<T>, u: f32, v: f32) -> f32 {
    let noise = noise.make_instance();
    let noise_val = noise.get_noise_2d(u, v);

    (noise_val + 1.0) / 2.0
}
