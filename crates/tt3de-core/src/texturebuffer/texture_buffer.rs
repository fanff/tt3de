use std::fmt;

use nalgebra_glm::{Vec2, Vec4};

use crate::texturebuffer::UvMapper;

use super::{FilterMode, NoiseTexture, Texture, TextureAtlas, TextureCustom, TextureType, RGBA};

pub struct TextureBuffer<const SIZE: usize> {
    pub max_size: usize,
    pub current_size: usize,
    pub textures: Box<[TextureType<SIZE>]>,
}

/// Why a texture slot cannot be updated in place.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TextureUpdateError {
    /// No texture was added at this index.
    OutOfRange { idx: usize, count: usize },
    /// The slot holds an atlas or a noise texture.
    NotPlain { idx: usize },
    /// The number of texels is not the one of the slot.
    SizeMismatch {
        width: usize,
        height: usize,
        got: usize,
    },
}

impl fmt::Display for TextureUpdateError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::OutOfRange { idx, count } => write!(
                f,
                "texture index {idx} is out of range: the buffer has {count} textures"
            ),
            Self::NotPlain { idx } => write!(
                f,
                "texture {idx} is an atlas or a noise texture: only a plain texture can be updated"
            ),
            Self::SizeMismatch { width, height, got } => write!(
                f,
                "the texture is {width}x{height}: expected {} pixels, got {got}",
                width * height
            ),
        }
    }
}

fn make_texture<const SIZE: usize>(
    width: usize,
    height: usize,
    input: impl IntoIterator<Item = RGBA>,
    repeat_width: bool,
    repeat_height: bool,
    filter_mode: FilterMode,
) -> TextureType<SIZE> {
    let texture_type = if width == SIZE && height == SIZE {
        TextureType::Fixed(Texture::<SIZE>::from_iter(
            input,
            repeat_width,
            repeat_height,
            filter_mode,
        ))
    } else {
        TextureType::Custom(TextureCustom::<SIZE>::new(
            input,
            width,
            height,
            repeat_width,
            repeat_height,
            filter_mode,
        ))
    };
    texture_type
}
impl<const SIZE: usize> TextureBuffer<SIZE> {
    pub fn new(max_size: usize) -> TextureBuffer<SIZE> {
        let init_color = RGBA {
            r: 0,
            g: 0,
            b: 0,
            a: 255,
        };
        let init_texture = TextureType::Fixed(Texture::<SIZE>::new(
            init_color,
            true,
            true,
            FilterMode::Bilinear,
        ));
        // Create a fixed-size array of None values
        let textures = vec![init_texture; max_size].into_boxed_slice();

        TextureBuffer {
            max_size,
            current_size: 0,
            textures,
        }
    }

    pub fn get_rgba_at(&self, texture_idx: usize, u: f32, v: f32, uv_idx: usize) -> RGBA {
        let atexture = &self.textures[texture_idx];

        atexture.uv_map(u, v, uv_idx)
    }

    pub fn get_rgba_at_v(&self, idx: usize, uv: &Vec2, uv_idx: usize) -> RGBA {
        let atexture = &self.textures[idx];

        atexture.uv_map(uv.x, uv.y, uv_idx)
    }

    pub fn get_wh_of(&self, idx: usize) -> (usize, usize) {
        let atext = &self.textures[idx];

        match atext {
            TextureType::Custom(t) => (t.width, t.height),
            TextureType::Fixed(_) => (SIZE, SIZE),
            TextureType::Atlas(_) => (SIZE, SIZE),
            TextureType::Noise(_) => (SIZE, SIZE),
            TextureType::AtlasCustom(_texture_atlas) => todo!(),
        }
    }
    pub fn add_texture_from_iter<I: IntoIterator<Item = RGBA>>(
        &mut self,
        width: usize,
        height: usize,
        input: I,
        repeat_width: bool,
        repeat_height: bool,
        filter_mode: FilterMode,
    ) -> usize {
        if self.current_size >= self.max_size {
            panic!("Texture buffer is full");
        }

        let texture_type = make_texture::<SIZE>(
            width,
            height,
            input,
            repeat_width,
            repeat_height,
            filter_mode,
        );

        self.textures[self.current_size] = texture_type;
        self.current_size += 1;

        self.current_size - 1
    }

    /// Size and filter of a texture that [`Self::update_texture`] accepts.
    pub fn plain_texture_info(
        &self,
        idx: usize,
    ) -> Result<(usize, usize, FilterMode), TextureUpdateError> {
        if idx >= self.current_size {
            return Err(TextureUpdateError::OutOfRange {
                idx,
                count: self.current_size,
            });
        }
        match &self.textures[idx] {
            TextureType::Custom(t) => Ok((t.width, t.height, t.filter_mode)),
            TextureType::Fixed(t) => Ok((SIZE, SIZE, t.filter_mode)),
            _ => Err(TextureUpdateError::NotPlain { idx }),
        }
    }

    /// Replace the texels of a plain texture, keeping its size, repeat and filter. Copies
    /// into the memory of the slot; nothing is allocated.
    pub fn update_texture(
        &mut self,
        idx: usize,
        texels: &[RGBA],
    ) -> Result<(), TextureUpdateError> {
        let (width, height, _) = self.plain_texture_info(idx)?;
        if texels.len() != width * height {
            return Err(TextureUpdateError::SizeMismatch {
                width,
                height,
                got: texels.len(),
            });
        }
        match &mut self.textures[idx] {
            TextureType::Custom(t) => t.texture.data.copy_from_slice(texels),
            TextureType::Fixed(t) => t.data.copy_from_slice(texels),
            _ => return Err(TextureUpdateError::NotPlain { idx }),
        }
        Ok(())
    }

    pub fn add_noise_texture(&mut self, seed: i32, int_config: i32) -> usize {
        if self.current_size >= self.max_size {
            panic!("Texture buffer is full");
        }

        let noise_texture = NoiseTexture::new(seed, int_config);

        self.textures[self.current_size] = TextureType::Noise(noise_texture);
        self.current_size += 1;
        self.current_size - 1
    }
    pub fn add_atlas_texture_from_iter<I: IntoIterator<Item = RGBA>>(
        &mut self,
        width: usize,
        height: usize,
        pix_size_width: usize,
        pix_size_height: usize,
        input: I,
        filter_mode: FilterMode,
    ) -> usize {
        if self.current_size >= self.max_size {
            panic!("Texture buffer is full");
        }

        if width == SIZE && height == SIZE {
            let text = TextureType::Atlas(TextureAtlas {
                texture: Texture::<SIZE>::from_iter(input, false, false, filter_mode),
                pix_size_width,
                pix_size_height,
            });
            self.textures[self.current_size] = text;
        } else {
            let text = TextureType::AtlasCustom(TextureAtlas {
                texture: TextureCustom::<SIZE>::new(
                    input,
                    width,
                    height,
                    false,
                    false,
                    filter_mode,
                ),
                pix_size_width,
                pix_size_height,
            });

            self.textures[self.current_size] = text;
        }
        self.current_size += 1;
        self.current_size - 1
    }
}

impl<const SIZE: usize> crate::ttsl::TtslTextureEnv for TextureBuffer<SIZE> {
    fn sample_tt_texture(&self, idx: i32, uv: Vec2) -> Vec4 {
        if idx < 0 {
            return Vec4::new(0.0, 0.0, 0.0, 1.0);
        }
        let ui = idx as usize;
        if ui >= self.current_size || ui >= self.max_size {
            return Vec4::new(0.0, 0.0, 0.0, 1.0);
        }
        let rgba = self.get_rgba_at_v(ui, &uv, 0);
        Vec4::new(
            rgba.r as f32 / 255.0,
            rgba.g as f32 / 255.0,
            rgba.b as f32 / 255.0,
            rgba.a as f32 / 255.0,
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn texels(count: usize, r: u8) -> Vec<RGBA> {
        vec![RGBA::new(r, 0, 0, 255); count]
    }

    #[test]
    fn update_replaces_the_texels_of_custom_and_fixed_textures() {
        let mut buffer = TextureBuffer::<4>::new(4);
        for (width, height) in [(3, 2), (4, 4)] {
            let count = width * height;
            let idx = buffer.add_texture_from_iter(
                width,
                height,
                texels(count, 1),
                false,
                false,
                FilterMode::Nearest,
            );
            let mut updated = texels(count, 2);
            updated[count - 1] = RGBA::new(9, 8, 7, 6);
            assert_eq!(buffer.update_texture(idx, &updated), Ok(()));
            assert_eq!(buffer.get_rgba_at(idx, 0.01, 0.01, 0), updated[0]);
            assert_eq!(buffer.get_rgba_at(idx, 0.99, 0.99, 0), updated[count - 1]);
            assert_eq!(buffer.get_wh_of(idx), (width, height));
        }
        assert_eq!(buffer.current_size, 2);
    }

    #[test]
    fn update_refuses_bad_slots_and_sizes() {
        let mut buffer = TextureBuffer::<4>::new(4);
        let idx = buffer.add_texture_from_iter(
            2,
            2,
            texels(4, 1),
            false,
            false,
            FilterMode::Nearest,
        );
        assert_eq!(
            buffer.update_texture(idx, &texels(5, 2)),
            Err(TextureUpdateError::SizeMismatch {
                width: 2,
                height: 2,
                got: 5
            })
        );
        assert_eq!(
            buffer.update_texture(1, &texels(4, 2)),
            Err(TextureUpdateError::OutOfRange { idx: 1, count: 1 })
        );
        let noise = buffer.add_noise_texture(1, 0);
        assert_eq!(
            buffer.update_texture(noise, &texels(16, 2)),
            Err(TextureUpdateError::NotPlain { idx: noise })
        );
        let atlas =
            buffer.add_atlas_texture_from_iter(4, 4, 2, 2, texels(16, 1), FilterMode::Nearest);
        assert_eq!(
            buffer.update_texture(atlas, &texels(16, 2)),
            Err(TextureUpdateError::NotPlain { idx: atlas })
        );
        assert_eq!(buffer.get_rgba_at(idx, 0.5, 0.5, 0), RGBA::new(1, 0, 0, 255));
    }
}
