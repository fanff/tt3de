//! Text stored in a texture: one texel per character, the alpha of a texel being the
//! index of its glyph.

use std::fmt;

use super::RGBA;
use crate::drawbuffer::glyphset::{find_glyph_index, SPACE};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TextTextureError {
    /// The glyph table does not have this character.
    UnknownGlyph(char),
    /// The text does not fit in `width` x `height` texels.
    TooLarge {
        text: (usize, usize),
        texture: (usize, usize),
    },
    /// `line_colors` does not have one color per line.
    ColorCount { lines: usize, colors: usize },
}

impl fmt::Display for TextTextureError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::UnknownGlyph(glyph) => write!(
                f,
                "{glyph:?} is not in the glyph table (see get_glyph_set())"
            ),
            Self::TooLarge { text, texture } => write!(
                f,
                "the text is {}x{} characters, larger than the {}x{} texture",
                text.0, text.1, texture.0, texture.1
            ),
            Self::ColorCount { lines, colors } => write!(
                f,
                "colors must have one color per line: got {colors} colors for {lines} lines"
            ),
        }
    }
}

/// Size of a text in characters: `(longest line, number of lines)`.
pub fn text_size<S: AsRef<str>>(lines: &[S]) -> (usize, usize) {
    let width = lines
        .iter()
        .map(|line| line.as_ref().chars().count())
        .max()
        .unwrap_or(0);
    (width, lines.len())
}

/// Texels of a `width` x `height` texture holding `lines`; the first line is the first row.
///
/// The missing characters and lines are spaces. `line_colors` gives one color per line and
/// takes the place of `color`, which is then only used for the missing lines.
pub fn text_texels<S: AsRef<str>>(
    lines: &[S],
    width: usize,
    height: usize,
    color: (u8, u8, u8),
    line_colors: Option<&[(u8, u8, u8)]>,
) -> Result<Vec<RGBA>, TextTextureError> {
    let text = text_size(lines);
    if text.0 > width || text.1 > height {
        return Err(TextTextureError::TooLarge {
            text,
            texture: (width, height),
        });
    }
    if let Some(colors) = line_colors {
        if colors.len() != lines.len() {
            return Err(TextTextureError::ColorCount {
                lines: lines.len(),
                colors: colors.len(),
            });
        }
    }

    let mut texels = Vec::with_capacity(width * height);
    for (row, line) in lines.iter().enumerate() {
        let (r, g, b) = line_colors.map_or(color, |colors| colors[row]);
        for glyph in line.as_ref().chars() {
            let index = find_glyph_index(glyph).ok_or(TextTextureError::UnknownGlyph(glyph))?;
            texels.push(RGBA::new(r, g, b, index));
        }
        texels.resize((row + 1) * width, RGBA::new(r, g, b, SPACE));
    }
    texels.resize(width * height, RGBA::new(color.0, color.1, color.2, SPACE));
    Ok(texels)
}

#[cfg(test)]
mod tests {
    use super::*;

    const WHITE: (u8, u8, u8) = (255, 255, 255);

    fn glyph(c: char) -> u8 {
        find_glyph_index(c).unwrap()
    }

    #[test]
    fn size_counts_characters_not_bytes() {
        assert_eq!(text_size(&["ab", "╭─╮", ""]), (3, 3));
        assert_eq!(text_size::<&str>(&[]), (0, 0));
    }

    #[test]
    fn first_line_is_the_first_row_and_short_lines_are_padded() {
        let texels = text_texels(&["A", "╭─╮"], 3, 3, (1, 2, 3), None).unwrap();
        let alphas: Vec<u8> = texels.iter().map(|t| t.a).collect();
        let expected: Vec<u8> = "A  ╭─╮   ".chars().map(glyph).collect();
        assert_eq!(alphas, expected);
        assert!(texels.iter().all(|t| (t.r, t.g, t.b) == (1, 2, 3)));
    }

    #[test]
    fn one_color_per_line() {
        let colors = [(10, 0, 0), (0, 20, 0)];
        let texels = text_texels(&["a", "b"], 1, 2, WHITE, Some(&colors)).unwrap();
        assert_eq!(
            texels,
            vec![
                RGBA::new(10, 0, 0, glyph('a')),
                RGBA::new(0, 20, 0, glyph('b'))
            ]
        );
    }

    #[test]
    fn bad_input_is_refused() {
        assert_eq!(
            text_texels(&["aé"], 2, 1, WHITE, None),
            Err(TextTextureError::UnknownGlyph('é'))
        );
        assert_eq!(
            text_texels(&["abc"], 2, 1, WHITE, None),
            Err(TextTextureError::TooLarge {
                text: (3, 1),
                texture: (2, 1)
            })
        );
        assert_eq!(
            text_texels(&["a", "b"], 1, 2, WHITE, Some(&[WHITE])),
            Err(TextTextureError::ColorCount {
                lines: 2,
                colors: 1
            })
        );
    }
}
