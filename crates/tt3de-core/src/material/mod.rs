use super::texturebuffer::texture_buffer::TextureBuffer;
use super::texturebuffer::RGBA;
use crate::growth::grown_capacity;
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
    /// Number of materials that fit; it changes when a growable buffer grows.
    pub max_size: usize,
    pub current_size: usize,
    pub mats: Vec<Material>,
    /// Take more room when full.
    growable: bool,
}

impl MaterialBuffer {
    /// A buffer with room for `max_size` materials. It grows when it is full, unless
    /// [`Self::set_growable`] says otherwise.
    pub fn new(max_size: usize) -> Self {
        let mats = vec![Material::DoNothing {}; max_size];
        MaterialBuffer {
            max_size,
            current_size: 0,
            mats,
            growable: true,
        }
    }

    /// `false` keeps the capacity as it is: adding to a full buffer then panics, so
    /// check [`Self::is_full`] first.
    pub fn set_growable(&mut self, growable: bool) {
        self.growable = growable;
    }

    pub fn is_growable(&self) -> bool {
        self.growable
    }

    /// `true` when the `add_*` methods have no slot left, which only happens to a fixed
    /// buffer.
    pub fn is_full(&self) -> bool {
        !self.growable && self.current_size >= self.max_size
    }

    pub fn clear(&mut self) {
        self.current_size = 0;
    }

    /// Stores `mat` in the next slot, growing a growable buffer when needed.
    ///
    /// Panics when a fixed buffer is full.
    pub fn add_material(&mut self, mat: Material) -> usize {
        if self.current_size >= self.max_size {
            assert!(
                self.growable,
                "material buffer is full ({} slots)",
                self.max_size
            );
            self.max_size = grown_capacity(self.max_size, self.current_size + 1);
            self.mats.resize(self.max_size, Material::DoNothing {});
        }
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
    pub fn set_material(&mut self, idx: usize, mat: Material) {
        self.mats[idx] = mat;
    }

    pub fn add_static(&mut self, front_color: RGBA, back_color: RGBA, glyph_idx: u8) -> usize {
        self.add_material(Material::StaticColor {
            front: true,
            back: true,
            glyph: true,
            front_color,
            back_color,
            glyph_idx,
            blend_mode: BlendMode::Replace,
            glyph_policy: GlyphPolicy::PreserveExisting,
        })
    }
    pub fn add_textured(&mut self, albedo_texture_idx: usize, glyph_idx: u8) -> usize {
        self.add_material(Material::Texture(Textured::new(
            albedo_texture_idx,
            glyph_idx,
        )))
    }

    #[allow(dead_code)]
    fn add_noop(&mut self) -> usize {
        self.add_material(Material::DoNothing {})
    }

    pub fn add_debug_depth(&mut self, glyph_idx: u8) -> usize {
        self.add_material(Material::DebugDepth(DebugDepth::new(glyph_idx)))
    }

    pub fn add_debug_uv(&mut self, glyph_idx: u8) -> usize {
        self.add_material(Material::DebugUV(DebugUV::new(glyph_idx)))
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

pub fn apply_noise<T: Number>(noise: &NoiseMaterial, _pixinfo: &PixInfo<T>, u: f32, v: f32) -> f32 {
    let noise = noise.make_instance();
    let noise_val = noise.get_noise_2d(u, v);

    (noise_val + 1.0) / 2.0
}

#[cfg(test)]
mod test_capacity {
    use super::{Material, MaterialBuffer};

    #[test]
    fn a_growable_buffer_takes_more_materials_than_its_first_capacity() {
        let mut buffer = MaterialBuffer::new(2);
        let first = buffer.add_debug_uv(7);
        for expected in 1..20 {
            assert!(!buffer.is_full());
            assert_eq!(buffer.add_textured(0, 1), expected);
        }
        assert_eq!(buffer.current_size, 20);
        assert!(buffer.max_size >= 20);
        assert!(matches!(buffer.mats[first], Material::DebugUV(_)));
    }

    #[test]
    fn a_fixed_buffer_gets_full() {
        let mut buffer = MaterialBuffer::new(2);
        buffer.set_growable(false);
        buffer.add_debug_uv(7);
        assert!(!buffer.is_full());
        buffer.add_debug_uv(7);
        assert!(buffer.is_full());
        assert_eq!(buffer.max_size, 2);
    }

    #[test]
    #[should_panic(expected = "material buffer is full (1 slots)")]
    fn adding_to_a_full_fixed_buffer_panics() {
        let mut buffer = MaterialBuffer::new(1);
        buffer.set_growable(false);
        buffer.add_debug_uv(7);
        buffer.add_debug_uv(7);
    }
}
