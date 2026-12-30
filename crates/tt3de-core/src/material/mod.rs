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
    /// Uniforms given to every shader that declares them: see
    /// [`MaterialBuffer::set_global_uniform`].
    globals: Vec<(String, UniformValue)>,
    /// Last clock given by [`MaterialBuffer::set_clock`], for the shaders added later.
    clock: Option<(f32, f32, u32)>,
    /// Last clip distances given by [`MaterialBuffer::set_camera_clip`], for the shaders
    /// added later.
    camera_clip: Option<(f32, f32)>,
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
            globals: Vec::new(),
            clock: None,
            camera_clip: None,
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

    /// Adds a material. A shader gets the global uniforms it declares with a type that
    /// fits (see [`MaterialBuffer::set_global_uniform`]); use
    /// [`MaterialBuffer::global_uniform_mismatch`] before to refuse the others.
    ///
    /// The material takes the next slot, which grows a growable buffer when needed.
    /// Panics when a fixed buffer is full: check [`MaterialBuffer::is_full`] first.
    pub fn add_material(&mut self, mut mat: Material) -> usize {
        if self.current_size >= self.max_size {
            assert!(
                self.growable,
                "material buffer is full ({} slots)",
                self.max_size
            );
            self.max_size = grown_capacity(self.max_size, self.current_size + 1);
            self.mats.resize(self.max_size, Material::DoNothing {});
        }
        if let Material::Shader(shader) = &mut mat {
            for (name, value) in &self.globals {
                let _ = shader.set_uniform(name, *value);
            }
            // A shader added in the middle of a frame is drawn with the time of that
            // frame, not with the value it was compiled with.
            if let Some((seconds, dt_seconds, frame)) = self.clock {
                shader.set_clock(seconds, dt_seconds, frame);
            }
            if let Some((near, far)) = self.camera_clip {
                shader.set_camera_clip(near, far);
            }
        }
        self.mats[self.current_size] = mat;

        self.current_size += 1;
        self.current_size - 1
    }

    fn shaders_mut(&mut self) -> impl Iterator<Item = &mut ShaderMaterial> {
        self.mats[..self.current_size]
            .iter_mut()
            .filter_map(|mat| match mat {
                Material::Shader(shader) => Some(shader),
                _ => None,
            })
    }

    /// Gives `value` to the uniform `name` of every shader of the buffer that declares
    /// it, and of every shader added later. Returns the number of shaders written now.
    ///
    /// It is the value of the material of each of them: a later
    /// [`ShaderMaterial::set_uniform`] on one material replaces it there, and a value of a
    /// node ([`ShaderMaterial::set_node_uniform`]) still comes first.
    ///
    /// When a shader declares `name` with another type, nothing is written and the error
    /// is returned.
    pub fn set_global_uniform(
        &mut self,
        name: &str,
        value: UniformValue,
    ) -> Result<usize, UniformError> {
        // Checked on every shader first: all of them are written, or none.
        for shader in self.shaders_mut() {
            if let Some(&(ty, _)) = shader.uniforms.get(name) {
                if value.as_type(ty).is_none() {
                    return Err(UniformError::TypeMismatch {
                        name: name.to_string(),
                        expected: ty,
                        got: value.ty(),
                    });
                }
            }
        }
        let mut written = 0;
        for shader in self.shaders_mut() {
            if shader.set_uniform(name, value).is_ok() {
                written += 1;
            }
        }
        match self.globals.iter_mut().find(|(known, _)| known == name) {
            Some(global) => global.1 = value,
            None => self.globals.push((name.to_string(), value)),
        }
        Ok(written)
    }

    /// The value given by [`MaterialBuffer::set_global_uniform`], if any.
    pub fn get_global_uniform(&self, name: &str) -> Option<UniformValue> {
        self.globals
            .iter()
            .find(|(known, _)| known == name)
            .map(|(_, value)| *value)
    }

    /// Forgets a global uniform: shaders added later do not get it. The shaders of the
    /// buffer keep the value they have. Returns `false` for an unknown name.
    pub fn remove_global_uniform(&mut self, name: &str) -> bool {
        let before = self.globals.len();
        self.globals.retain(|(known, _)| known != name);
        self.globals.len() != before
    }

    /// The global uniforms, in the order they were first set.
    pub fn global_uniforms(&self) -> &[(String, UniformValue)] {
        &self.globals
    }

    /// The first global uniform that `shader` declares with a type its value does not
    /// fit: adding this shader would leave that uniform without the global value.
    pub fn global_uniform_mismatch(&self, shader: &ShaderMaterial) -> Option<UniformError> {
        self.globals.iter().find_map(|(name, value)| {
            let &(ty, _) = shader.uniforms.get(name)?;
            match value.as_type(ty) {
                Some(_) => None,
                None => Some(UniformError::TypeMismatch {
                    name: name.clone(),
                    expected: ty,
                    got: value.ty(),
                }),
            }
        })
    }

    /// The clock of the frame for every shader: ``tt_Time`` (seconds), ``tt_DeltaTime``
    /// (seconds since the previous frame) and ``tt_Frame``. A shader whose host set one of
    /// them itself keeps that one (see [`ShaderMaterial::set_clock`]). The shaders added
    /// later get the same clock when they are added.
    pub fn set_clock(&mut self, seconds: f32, dt_seconds: f32, frame: u32) {
        self.clock = Some((seconds, dt_seconds, frame));
        for shader in self.shaders_mut() {
            shader.set_clock(seconds, dt_seconds, frame);
        }
    }

    /// The clip distances of the camera for every shader: ``tt_Near`` and ``tt_Far`` (see
    /// [`ShaderMaterial::set_camera_clip`]). The shaders added later get the same
    /// distances when they are added.
    pub fn set_camera_clip(&mut self, near: f32, far: f32) {
        self.camera_clip = Some((near, far));
        for shader in self.shaders_mut() {
            shader.set_camera_clip(near, far);
        }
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

#[cfg(test)]
mod test_global_uniforms {
    use nalgebra_glm::vec4;

    use super::shader_material::{ShaderMaterial, UniformError, UniformValue};
    use super::*;
    use crate::ttsl::ir::IrTy;

    fn shader(buffer: &MaterialBuffer, idx: usize) -> &ShaderMaterial {
        match &buffer.mats[idx] {
            Material::Shader(shader) => shader,
            _ => panic!("material {idx} is not a shader"),
        }
    }

    /// Two passthrough shaders (uniforms `front`, `back`, `glyph`) around a static color.
    fn buffer_with_two_shaders() -> (MaterialBuffer, usize, usize) {
        let mut buffer = MaterialBuffer::new(8);
        let first = buffer.add_material(Material::Shader(ShaderMaterial::passthrough_ret(7, 8, 9)));
        buffer.add_static(RGBA::new(0, 0, 0, 255), RGBA::new(0, 0, 0, 255), 0);
        let second =
            buffer.add_material(Material::Shader(ShaderMaterial::passthrough_ret(1, 2, 3)));
        (buffer, first, second)
    }

    #[test]
    fn a_global_uniform_is_written_in_every_shader_that_declares_it() {
        let (mut buffer, first, second) = buffer_with_two_shaders();
        let green = UniformValue::V4(vec4(0.0, 1.0, 0.0, 1.0));

        assert_eq!(buffer.set_global_uniform("front", green), Ok(2));
        assert_eq!(shader(&buffer, first).get_uniform("front"), Some(green));
        assert_eq!(shader(&buffer, second).get_uniform("front"), Some(green));
        assert_eq!(buffer.get_global_uniform("front"), Some(green));

        // a name that no shader declares is kept for the shaders to come
        assert_eq!(
            buffer.set_global_uniform("u_fog", UniformValue::F32(14.0)),
            Ok(0)
        );
        assert_eq!(buffer.global_uniforms().len(), 2);
    }

    #[test]
    fn a_shader_added_later_gets_the_global_uniforms() {
        let mut buffer = MaterialBuffer::new(4);
        buffer
            .set_global_uniform("glyph", UniformValue::I32(65))
            .unwrap();
        let idx = buffer.add_material(Material::Shader(ShaderMaterial::passthrough_ret(7, 8, 9)));
        assert_eq!(
            shader(&buffer, idx).get_uniform("glyph"),
            Some(UniformValue::I32(65))
        );

        // once removed, the shaders to come keep their own value
        assert!(buffer.remove_global_uniform("glyph"));
        assert!(!buffer.remove_global_uniform("glyph"));
        let idx = buffer.add_material(Material::Shader(ShaderMaterial::passthrough_ret(7, 8, 9)));
        assert_eq!(
            shader(&buffer, idx).get_uniform("glyph"),
            Some(UniformValue::I32(0))
        );
    }

    #[test]
    fn the_last_value_written_for_a_material_wins() {
        let (mut buffer, first, second) = buffer_with_two_shaders();
        buffer
            .set_global_uniform("glyph", UniformValue::I32(65))
            .unwrap();
        if let Material::Shader(shader) = &mut buffer.mats[first] {
            shader.set_uniform("glyph", UniformValue::I32(70)).unwrap();
        }
        assert_eq!(
            shader(&buffer, first).get_uniform("glyph"),
            Some(UniformValue::I32(70))
        );
        assert_eq!(
            shader(&buffer, second).get_uniform("glyph"),
            Some(UniformValue::I32(65))
        );

        buffer
            .set_global_uniform("glyph", UniformValue::I32(66))
            .unwrap();
        assert_eq!(
            shader(&buffer, first).get_uniform("glyph"),
            Some(UniformValue::I32(66))
        );
    }

    #[test]
    fn a_global_uniform_of_the_wrong_type_writes_nothing() {
        let (mut buffer, first, _second) = buffer_with_two_shaders();
        let mismatch = UniformError::TypeMismatch {
            name: "glyph".to_string(),
            expected: IrTy::I32,
            got: IrTy::F32,
        };
        assert_eq!(
            buffer.set_global_uniform("glyph", UniformValue::F32(1.5)),
            Err(mismatch.clone())
        );
        assert_eq!(
            shader(&buffer, first).get_uniform("glyph"),
            Some(UniformValue::I32(0))
        );
        assert_eq!(buffer.get_global_uniform("glyph"), None);

        // A global that was set before a shader existed: the mismatch is found before
        // the shader is added.
        let mut buffer = MaterialBuffer::new(4);
        buffer
            .set_global_uniform("glyph", UniformValue::F32(1.5))
            .unwrap();
        let candidate = ShaderMaterial::passthrough_ret(7, 8, 9);
        assert_eq!(buffer.global_uniform_mismatch(&candidate), Some(mismatch));
        buffer
            .set_global_uniform("glyph", UniformValue::I32(3))
            .unwrap();
        assert_eq!(buffer.global_uniform_mismatch(&candidate), None);
    }

    #[test]
    fn the_clock_and_the_clip_distances_reach_every_shader() {
        // Passthrough shaders do not declare the engine uniforms: nothing to write, and
        // nothing breaks. The shaders that declare them are tested in `shader_material`.
        let (mut buffer, first, _second) = buffer_with_two_shaders();
        buffer.set_clock(1.0, 0.1, 3);
        buffer.set_camera_clip(0.1, 100.0);
        assert_eq!(shader(&buffer, first).get_uniform("tt_Time"), None);
    }
}
