use std::fmt;

use nalgebra_glm::{Vec2, Vec4};

use crate::{growth::grown_capacity, texturebuffer::UvMapper};

use super::{FilterMode, NoiseTexture, Texture, TextureAtlas, TextureCustom, TextureType, RGBA};

pub struct TextureBuffer<const SIZE: usize> {
    /// Number of textures that fit; it changes when a growable buffer grows.
    pub max_size: usize,
    pub current_size: usize,
    pub textures: Vec<TextureType<SIZE>>,
    /// Take more room when full.
    growable: bool,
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

/// Every slot of the buffer already holds a texture.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct TextureBufferFull {
    pub max_size: usize,
}

impl fmt::Display for TextureBufferFull {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "texture buffer is full ({} slots)", self.max_size)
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
/// What a slot holds before a texture is added to it: opaque black.
fn empty_slot<const SIZE: usize>() -> TextureType<SIZE> {
    let init_color = RGBA {
        r: 0,
        g: 0,
        b: 0,
        a: 255,
    };
    TextureType::Fixed(Texture::<SIZE>::new(
        init_color,
        true,
        true,
        FilterMode::Bilinear,
    ))
}

impl<const SIZE: usize> TextureBuffer<SIZE> {
    /// A buffer with room for `max_size` textures. It grows when it is full, unless
    /// [`Self::set_growable`] says otherwise.
    pub fn new(max_size: usize) -> TextureBuffer<SIZE> {
        let textures = vec![empty_slot(); max_size];

        TextureBuffer {
            max_size,
            current_size: 0,
            textures,
            growable: true,
        }
    }

    /// `false` keeps the capacity as it is: a full buffer then refuses new textures.
    pub fn set_growable(&mut self, growable: bool) {
        self.growable = growable;
    }

    pub fn is_growable(&self) -> bool {
        self.growable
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

    /// Index of the next free slot. A growable buffer that is full grows first.
    fn free_slot(&mut self) -> Result<usize, TextureBufferFull> {
        if self.current_size >= self.max_size {
            if !self.growable {
                return Err(TextureBufferFull {
                    max_size: self.max_size,
                });
            }
            self.max_size = grown_capacity(self.max_size, self.current_size + 1);
            self.textures.resize_with(self.max_size, empty_slot);
        }
        Ok(self.current_size)
    }

    /// Texel at an exact column and row, without filtering. Row 0 is the first row of the
    /// pixels. Out of range values wrap on a repeated axis and clamp on the others.
    ///
    /// An atlas gives the texels of its whole image. `None` for a slot without a texture
    /// and for a noise texture, which has no texels.
    pub fn texel(&self, idx: usize, col: i32, row: i32) -> Option<RGBA> {
        if idx >= self.current_size {
            return None;
        }
        match self.textures.get(idx)? {
            TextureType::Custom(t) => t.texel(col, row),
            TextureType::Fixed(t) => t.texel(col, row),
            TextureType::AtlasCustom(atlas) => atlas.texture.texel(col, row),
            TextureType::Atlas(atlas) => atlas.texture.texel(col, row),
            TextureType::Noise(_) => None,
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
    ) -> Result<usize, TextureBufferFull> {
        let slot = self.free_slot()?;

        let texture_type = make_texture::<SIZE>(
            width,
            height,
            input,
            repeat_width,
            repeat_height,
            filter_mode,
        );

        self.textures[slot] = texture_type;
        self.current_size += 1;

        Ok(slot)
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

    pub fn add_noise_texture(
        &mut self,
        seed: i32,
        int_config: i32,
    ) -> Result<usize, TextureBufferFull> {
        let slot = self.free_slot()?;

        let noise_texture = NoiseTexture::new(seed, int_config);

        self.textures[slot] = TextureType::Noise(noise_texture);
        self.current_size += 1;
        Ok(slot)
    }
    pub fn add_atlas_texture_from_iter<I: IntoIterator<Item = RGBA>>(
        &mut self,
        width: usize,
        height: usize,
        pix_size_width: usize,
        pix_size_height: usize,
        input: I,
        filter_mode: FilterMode,
    ) -> Result<usize, TextureBufferFull> {
        let slot = self.free_slot()?;

        if width == SIZE && height == SIZE {
            let text = TextureType::Atlas(TextureAtlas {
                texture: Texture::<SIZE>::from_iter(input, false, false, filter_mode),
                pix_size_width,
                pix_size_height,
            });
            self.textures[slot] = text;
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

            self.textures[slot] = text;
        }
        self.current_size += 1;
        Ok(slot)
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
        rgba_to_vec4(rgba)
    }

    fn fetch_tt_texel(&self, idx: i32, col: i32, row: i32) -> Vec4 {
        usize::try_from(idx)
            .ok()
            .and_then(|idx| self.texel(idx, col, row))
            .map_or_else(|| Vec4::new(0.0, 0.0, 0.0, 1.0), rgba_to_vec4)
    }
}

fn rgba_to_vec4(rgba: RGBA) -> Vec4 {
    Vec4::new(
        rgba.r as f32 / 255.0,
        rgba.g as f32 / 255.0,
        rgba.b as f32 / 255.0,
        rgba.a as f32 / 255.0,
    )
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
            let idx = idx.unwrap();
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
        let idx = buffer
            .add_texture_from_iter(2, 2, texels(4, 1), false, false, FilterMode::Nearest)
            .unwrap();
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
        let noise = buffer.add_noise_texture(1, 0).unwrap();
        assert_eq!(
            buffer.update_texture(noise, &texels(16, 2)),
            Err(TextureUpdateError::NotPlain { idx: noise })
        );
        let atlas = buffer
            .add_atlas_texture_from_iter(4, 4, 2, 2, texels(16, 1), FilterMode::Nearest)
            .unwrap();
        assert_eq!(
            buffer.update_texture(atlas, &texels(16, 2)),
            Err(TextureUpdateError::NotPlain { idx: atlas })
        );
        assert_eq!(
            buffer.get_rgba_at(idx, 0.5, 0.5, 0),
            RGBA::new(1, 0, 0, 255)
        );
    }

    /// `count` texels whose red is their position in the data.
    fn numbered(count: usize) -> Vec<RGBA> {
        (0..count).map(|i| RGBA::new(i as u8, 0, 0, 255)).collect()
    }

    fn add_numbered(
        buffer: &mut TextureBuffer<4>,
        (width, height): (usize, usize),
        repeat_x: bool,
        repeat_y: bool,
    ) -> usize {
        buffer
            .add_texture_from_iter(
                width,
                height,
                numbered(width * height),
                repeat_x,
                repeat_y,
                FilterMode::Bilinear,
            )
            .unwrap()
    }

    #[test]
    fn texel_reads_each_position_exactly() {
        let mut buffer = TextureBuffer::<4>::new(4);
        for (width, height) in [(3, 2), (4, 4)] {
            let idx = add_numbered(&mut buffer, (width, height), false, false);
            for (i, expected) in numbered(width * height).into_iter().enumerate() {
                let (col, row) = ((i % width) as i32, (i / width) as i32);
                assert_eq!(buffer.texel(idx, col, row), Some(expected));
            }
        }
    }

    #[test]
    fn texel_out_of_range_wraps_or_clamps_per_axis() {
        let mut buffer = TextureBuffer::<4>::new(8);
        let coords = [i32::MIN, -5, -1, 0, 3, 4, 9, i32::MAX];
        for (width, height) in [(3, 2), (4, 4)] {
            for (repeat_x, repeat_y) in [(false, false), (true, false), (false, true), (true, true)]
            {
                buffer.current_size = 0;
                let idx = add_numbered(&mut buffer, (width, height), repeat_x, repeat_y);
                let resolve = |value: i32, size: usize, repeat: bool| {
                    let (value, size) = (value as i64, size as i64);
                    if repeat {
                        value.rem_euclid(size)
                    } else {
                        value.clamp(0, size - 1)
                    }
                };
                for col in coords {
                    for row in coords {
                        let x = resolve(col, width, repeat_x);
                        let y = resolve(row, height, repeat_y);
                        let expected = (y * width as i64 + x) as u8;
                        assert_eq!(buffer.texel(idx, col, row).unwrap().r, expected);
                    }
                }
            }
        }
    }

    #[test]
    fn texel_of_other_slots_does_not_panic() {
        use crate::ttsl::TtslTextureEnv;

        let black = Vec4::new(0.0, 0.0, 0.0, 1.0);
        let mut buffer = TextureBuffer::<4>::new(8);
        let empty = add_numbered(&mut buffer, (0, 0), true, false);
        let noise = buffer.add_noise_texture(1, 0).unwrap();
        for (width, height) in [(4, 4), (4, 2)] {
            let atlas = buffer
                .add_atlas_texture_from_iter(
                    width,
                    height,
                    2,
                    2,
                    numbered(width * height),
                    FilterMode::Nearest,
                )
                .unwrap();
            assert_eq!(buffer.texel(atlas, 1, 1).unwrap().r, 5);
            assert_eq!(buffer.texel(atlas, -1, -1).unwrap().r, 0);
        }
        for idx in [-1, empty as i32, noise as i32, 4, 8, i32::MAX] {
            assert_eq!(buffer.fetch_tt_texel(idx, 0, 0), black);
        }
    }

    #[test]
    fn a_growable_buffer_takes_more_textures_than_its_first_capacity() {
        let mut buffer = TextureBuffer::<4>::new(1);
        let first = add_numbered(&mut buffer, (2, 2), false, false);
        for expected in 1..12 {
            assert_eq!(buffer.add_noise_texture(1, 0), Ok(expected));
        }
        assert_eq!(buffer.current_size, 12);
        assert!(buffer.max_size >= 12);
        // the texture added before the growth is kept
        assert_eq!(buffer.texel(first, 1, 1), Some(RGBA::new(3, 0, 0, 255)));
    }

    #[test]
    fn adding_to_a_full_buffer_is_an_error() {
        let mut buffer = TextureBuffer::<4>::new(1);
        buffer.set_growable(false);
        let idx = add_numbered(&mut buffer, (2, 2), false, false);
        let full = Err(TextureBufferFull { max_size: 1 });
        for (width, height) in [(2, 2), (4, 4)] {
            let texels = numbered(width * height);
            assert_eq!(
                buffer.add_texture_from_iter(
                    width,
                    height,
                    texels.clone(),
                    false,
                    false,
                    FilterMode::Nearest
                ),
                full
            );
            assert_eq!(
                buffer.add_atlas_texture_from_iter(
                    width,
                    height,
                    1,
                    1,
                    texels,
                    FilterMode::Nearest
                ),
                full
            );
        }
        assert_eq!(buffer.add_noise_texture(1, 0), full);
        assert_eq!(
            full.unwrap_err().to_string(),
            "texture buffer is full (1 slots)"
        );
        assert_eq!(buffer.current_size, 1);
        assert_eq!(buffer.texel(idx, 1, 1), Some(RGBA::new(3, 0, 0, 255)));
    }
}
