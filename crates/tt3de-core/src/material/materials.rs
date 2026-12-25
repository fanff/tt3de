use crate::drawbuffer::blend::{BlendMode, GlyphPolicy};
use crate::drawbuffer::drawbuffer::{CanvasCell, DepthBufferCell, PixInfo};
use crate::material::textured::BaseTexture;
use crate::primitivbuffer::primitivbuffer::PrimitiveElements;
use crate::texturebuffer::texture_buffer::TextureBuffer;

use crate::vertexbuffer::uv_buffer::UVBuffer;

use super::super::texturebuffer::RGBA;

use super::{apply_noise, noise_mat::*, DebugDepth, DebugUV, ShaderMaterial, Textured};

#[derive(Clone)]
pub enum Material<T = ()> {
    DoNothing {},
    Texture(Textured),
    BaseTexture(BaseTexture),
    StaticColor {
        front: bool,
        back: bool,
        glyph: bool,
        front_color: RGBA,
        back_color: RGBA,
        glyph_idx: u8,
        blend_mode: BlendMode,
        glyph_policy: GlyphPolicy,
    },

    StaticGlyph {
        glyph_idx: u8,
    },
    Noise {
        noise: NoiseMaterial,
        glyph_idx: u8,
    },

    DebugDepth(DebugDepth),
    DebugUV(DebugUV),
    Shader(ShaderMaterial),
    Custom(T),
}
impl Material {
    pub fn set_glyph_texture_subid(&mut self, _subid: usize) {
        match self {
            Material::BaseTexture(t) => {
                t.glyph_texture_subid = _subid;
            }
            _ => {}
        }
    }
    pub fn set_albedo_texture_subid(&mut self, _subid: usize) {
        match self {
            Material::BaseTexture(t) => {
                t.albedo_texture_subid = _subid;
            }
            _ => {}
        }
    }

    pub fn blend_mode(&self) -> BlendMode {
        match self {
            Material::Texture(t) => t.blend_mode,
            Material::BaseTexture(t) => t.blend_mode,
            Material::StaticColor { blend_mode, .. } => *blend_mode,
            Material::Shader(s) => s.blend_mode,
            _ => BlendMode::Replace,
        }
    }

    pub fn glyph_policy(&self) -> GlyphPolicy {
        match self {
            Material::Texture(t) => t.glyph_policy,
            Material::BaseTexture(t) => t.glyph_policy,
            Material::StaticColor { glyph_policy, .. } => *glyph_policy,
            Material::Shader(s) => s.glyph_policy,
            _ => GlyphPolicy::PreserveExisting,
        }
    }

    /// `true` for a material whose empty fragments are dropped by the rasterizer (alpha
    /// test), instead of hiding what is behind them: see
    /// [`crate::raster::raster_all_cutout`]. A fragment is empty when the material gives
    /// alpha 0 to both the front and the back colors of the cell.
    pub fn cutout(&self) -> bool {
        match self {
            Material::BaseTexture(t) => t.cutout,
            Material::Shader(s) => s.cutout,
            _ => false,
        }
    }

    /// Changes [`Self::cutout`]. Returns `false` for a material that has no such flag.
    pub fn set_cutout(&mut self, cutout: bool) -> bool {
        match self {
            Material::BaseTexture(t) => t.cutout = cutout,
            Material::Shader(s) => s.cutout = cutout,
            _ => return false,
        }
        true
    }
}
pub trait RenderMaterial<const TEXTURE_BUFFER_SIZE: usize, const DEPTHLAYER: usize> {
    fn render_mat(
        &self,
        cell: &mut CanvasCell,
        depth_cell: &DepthBufferCell<f32, DEPTHLAYER>,
        depth_layer: usize,
        pixinfo: &PixInfo<f32>,
        primitive_element: &PrimitiveElements,
        texture_buffer: &TextureBuffer<TEXTURE_BUFFER_SIZE>,
        uv_buffer: &UVBuffer<f32>,
    );
}

impl<const TEXTURE_BUFFER_SIZE: usize, const DEPTHLAYER: usize>
    RenderMaterial<TEXTURE_BUFFER_SIZE, DEPTHLAYER> for ()
{
    fn render_mat(
        &self,
        _cell: &mut CanvasCell,
        _depth_cell: &DepthBufferCell<f32, DEPTHLAYER>,
        _depth_layer: usize,
        _pixinfo: &PixInfo<f32>,
        _primitive_element: &PrimitiveElements,
        _texture_buffer: &TextureBuffer<TEXTURE_BUFFER_SIZE>,
        _uv_buffer: &UVBuffer<f32>,
    ) {
    }
}

impl<
        const TEXTURE_BUFFER_SIZE: usize,
        const DEPTHLAYER: usize,
        T: RenderMaterial<TEXTURE_BUFFER_SIZE, DEPTHLAYER>,
    > RenderMaterial<TEXTURE_BUFFER_SIZE, DEPTHLAYER> for Material<T>
{
    fn render_mat(
        &self,
        cell: &mut CanvasCell,
        depth_cell: &DepthBufferCell<f32, DEPTHLAYER>,
        depth_layer: usize,
        pixinfo: &PixInfo<f32>,
        primitive_element: &PrimitiveElements,
        texture_buffer: &TextureBuffer<TEXTURE_BUFFER_SIZE>,
        uv_buffer: &UVBuffer<f32>,
    ) {
        match self {
            Material::DoNothing {} => {}
            Material::Texture(t) => t.render_mat(
                cell,
                depth_cell,
                depth_layer,
                pixinfo,
                primitive_element,
                texture_buffer,
                uv_buffer,
            ),
            Material::Noise { noise, glyph_idx } => {
                let uv = pixinfo.uv.xy();

                let valuefront = apply_noise(noise, pixinfo, uv.x, uv.y);

                cell.glyph = *glyph_idx;

                let front_rgba = RGBA {
                    r: (valuefront * 255.0) as u8,
                    g: (valuefront * 255.0) as u8,
                    b: (valuefront * 255.0) as u8,
                    a: 255,
                };
                cell.front_color.copy_from(&front_rgba);
                cell.back_color.copy_from(&front_rgba);
            }
            Material::DebugDepth(m) => m.render_mat(
                cell,
                depth_cell,
                depth_layer,
                pixinfo,
                primitive_element,
                texture_buffer,
                uv_buffer,
            ),
            Material::DebugUV(m) => m.render_mat(
                cell,
                depth_cell,
                depth_layer,
                pixinfo,
                primitive_element,
                texture_buffer,
                uv_buffer,
            ),
            Material::Shader(m) => m.render_mat(
                cell,
                depth_cell,
                depth_layer,
                pixinfo,
                primitive_element,
                texture_buffer,
                uv_buffer,
            ),
            Material::Custom(t) => t.render_mat(
                cell,
                depth_cell,
                depth_layer,
                pixinfo,
                primitive_element,
                texture_buffer,
                uv_buffer,
            ),
            Material::StaticColor {
                front,
                back,
                glyph,
                front_color,
                back_color,
                glyph_idx,
                blend_mode: _,
                glyph_policy: _,
            } => {
                if *front {
                    cell.front_color.copy_from(front_color);
                }
                if *back {
                    cell.back_color.copy_from(back_color);
                }
                if *glyph {
                    cell.glyph = *glyph_idx;
                }
            }
            Material::BaseTexture(textured_front) => textured_front.render_mat(
                cell,
                depth_cell,
                depth_layer,
                pixinfo,
                primitive_element,
                texture_buffer,
                uv_buffer,
            ),
            Material::StaticGlyph { glyph_idx: _ } => todo!(),
        }
    }
} // juste un maxi match pour l'implem
