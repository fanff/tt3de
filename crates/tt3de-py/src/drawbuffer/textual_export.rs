//! Canvas -> Textual export.
//!
//! Turns the canvas into what Textual draws: one row = a list of Rich `Segment`.
//! Neighbouring cells that share the same (reduced) front and back colours are merged
//! into a single segment, so the amount of Python objects follows the complexity of
//! the picture and not the number of cells.

use std::collections::HashMap;

use pyo3::{
    intern,
    prelude::*,
    types::{PyList, PyString},
};
use tt3de_core::drawbuffer::drawbuffer::CanvasCell;
use tt3de_core::drawbuffer::glyphset::{GLYPH_STATIC_STR, SPACE};

/// Key of a cell that is outside of the canvas.
const OUTSIDE_KEY: u64 = u64::MAX;

/// Entries kept per cache generation. Two generations are alive at most.
const GENERATION_SIZE: usize = 16384;

/// Bounded cache of Python objects. An entry that is used again moves to the young
/// generation; when the young generation is full, the old one is dropped. A frame
/// never starts from an empty cache, and the memory stays bounded.
struct GenerationCache<K> {
    young: HashMap<K, Py<PyAny>>,
    old: HashMap<K, Py<PyAny>>,
}

impl<K: std::hash::Hash + Eq + Copy> GenerationCache<K> {
    fn new() -> Self {
        GenerationCache {
            young: HashMap::new(),
            old: HashMap::new(),
        }
    }

    fn clear(&mut self) {
        self.young.clear();
        self.old.clear();
    }

    fn len(&self) -> usize {
        self.young.len() + self.old.len()
    }

    fn get_or_insert_with(
        &mut self,
        py: Python<'_>,
        key: K,
        make: impl FnOnce() -> PyResult<Py<PyAny>>,
    ) -> PyResult<Py<PyAny>> {
        if let Some(value) = self.young.get(&key) {
            return Ok(value.clone_ref(py));
        }
        let value = match self.old.remove(&key) {
            Some(value) => value,
            None => make()?,
        };
        if self.young.len() >= GENERATION_SIZE {
            self.old = std::mem::take(&mut self.young);
        }
        self.young.insert(key, value.clone_ref(py));
        Ok(value)
    }
}

fn channel_mask(bit_size: u8) -> u8 {
    match bit_size {
        0 => 0,
        1..=7 => 0xFFu8 << (8 - bit_size),
        _ => 0xFF,
    }
}

pub struct TextualExporter {
    /// Bits kept per channel: front r, g, b then back r, g, b.
    masks: [u8; 6],
    /// Rich `Style` per reduced colour pair.
    styles: GenerationCache<u64>,
    /// Rich `Color` per drawn colour (r, g, b), shared by front and back.
    colors: GenerationCache<[u8; 3]>,
    /// One Python string per glyph, for the runs of a single cell.
    glyph_strs: Vec<Py<PyString>>,
    outside_style: Py<PyAny>,

    segment_class: Py<PyAny>,
    style_class: Py<PyAny>,
    color_class: Py<PyAny>,
}

impl TextualExporter {
    pub fn new(
        py: Python<'_>,
        bit_size: u8,
        segment_class: Py<PyAny>,
        style_class: Py<PyAny>,
        color_class: Py<PyAny>,
        outside_style: Py<PyAny>,
    ) -> Self {
        let glyph_strs = GLYPH_STATIC_STR
            .iter()
            .map(|g| PyString::new(py, g).unbind())
            .collect();
        TextualExporter {
            masks: [channel_mask(bit_size); 6],
            styles: GenerationCache::new(),
            colors: GenerationCache::new(),
            glyph_strs,
            outside_style,
            segment_class,
            style_class,
            color_class,
        }
    }

    pub fn set_bit_size_front(&mut self, r: u8, g: u8, b: u8) {
        self.set_masks(0, [channel_mask(r), channel_mask(g), channel_mask(b)]);
    }

    pub fn set_bit_size_back(&mut self, r: u8, g: u8, b: u8) {
        self.set_masks(3, [channel_mask(r), channel_mask(g), channel_mask(b)]);
    }

    /// Demos set the depth every frame: the cache only goes when the depth changes.
    fn set_masks(&mut self, offset: usize, masks: [u8; 3]) {
        if self.masks[offset..offset + 3] != masks {
            self.masks[offset..offset + 3].copy_from_slice(&masks);
            self.styles.clear();
        }
    }

    pub fn style_count(&self) -> usize {
        self.styles.len()
    }

    /// Reduced colour pair of a cell, 8 bits per channel.
    #[inline]
    fn key_of(&self, cell: &CanvasCell) -> u64 {
        let m = &self.masks;
        let f = &cell.front_color;
        let b = &cell.back_color;
        ((f.r & m[0]) as u64) << 40
            | ((f.g & m[1]) as u64) << 32
            | ((f.b & m[2]) as u64) << 24
            | ((b.r & m[3]) as u64) << 16
            | ((b.g & m[4]) as u64) << 8
            | ((b.b & m[5]) as u64)
    }

    /// Colours drawn for a key: the dropped low bits are filled with ones.
    fn key_to_colors(&self, key: u64) -> [u8; 6] {
        let mut out = [0u8; 6];
        for (i, value) in out.iter_mut().enumerate() {
            let reduced = (key >> (40 - 8 * i)) as u8;
            *value = reduced | !self.masks[i];
        }
        out
    }

    fn color_for(&mut self, py: Python<'_>, rgb: [u8; 3]) -> PyResult<Py<PyAny>> {
        let color_class = &self.color_class;
        self.colors.get_or_insert_with(py, rgb, || {
            color_class.call_method1(py, intern!(py, "from_rgb"), (rgb[0], rgb[1], rgb[2]))
        })
    }

    fn style_for(&mut self, py: Python<'_>, key: u64) -> PyResult<Py<PyAny>> {
        if key == OUTSIDE_KEY {
            return Ok(self.outside_style.clone_ref(py));
        }
        if let Some(style) = self.styles.young.get(&key) {
            return Ok(style.clone_ref(py));
        }
        let c = self.key_to_colors(key);
        let front = self.color_for(py, [c[0], c[1], c[2]])?;
        let back = self.color_for(py, [c[3], c[4], c[5]])?;
        let style_class = &self.style_class;
        self.styles.get_or_insert_with(py, key, || {
            style_class.call_method1(py, intern!(py, "from_color"), (front, back))
        })
    }

    /// Colours drawn for any key, the outside of the canvas included.
    fn drawn_colors(&self, key: u64) -> [u8; 6] {
        if key == OUTSIDE_KEY {
            [0; 6]
        } else {
            self.key_to_colors(key)
        }
    }

    /// Rows `min_y..max_y`, columns `min_x..max_x`, as a list of lists of `Segment`.
    /// Cells outside of the canvas are drawn as spaces with the default style.
    #[allow(clippy::too_many_arguments)]
    pub fn export_rows<'py>(
        &mut self,
        py: Python<'py>,
        canvas: &[CanvasCell],
        canvas_rows: usize,
        canvas_cols: usize,
        min_x: usize,
        max_x: usize,
        min_y: usize,
        max_y: usize,
    ) -> PyResult<Bound<'py, PyList>> {
        let rows = PyList::empty(py);
        let mut text = String::with_capacity(max_x.saturating_sub(min_x) * 3);

        for row_idx in min_y..max_y {
            let segments = PyList::empty(py);
            let row_cells: &[CanvasCell] = if row_idx < canvas_rows {
                &canvas[row_idx * canvas_cols..(row_idx + 1) * canvas_cols]
            } else {
                &[]
            };

            let mut run_key = OUTSIDE_KEY;
            let mut run_len = 0usize;
            let mut run_glyph = SPACE;
            text.clear();

            for col_idx in min_x..max_x {
                let (key, glyph) = match row_cells.get(col_idx) {
                    Some(cell) => (self.key_of(cell), cell.glyph),
                    None => (OUTSIDE_KEY, SPACE),
                };
                if run_len > 0 && key != run_key {
                    self.push_segment(py, &segments, run_key, run_len, run_glyph, &text)?;
                    text.clear();
                    run_len = 0;
                }
                run_key = key;
                run_glyph = glyph;
                run_len += 1;
                text.push_str(GLYPH_STATIC_STR[glyph as usize]);
            }
            if run_len > 0 {
                self.push_segment(py, &segments, run_key, run_len, run_glyph, &text)?;
            }
            rows.append(segments)?;
        }
        Ok(rows)
    }

    /// Rows `min_y..max_y`, columns `min_x..max_x`, as a list of strings: each row as
    /// Textual's `Strip.render` writes it for a truecolor console, that is one
    /// `ESC[38;2;r;g;b;48;2;r;g;bm<glyphs>ESC[0m` per run of cells of the same
    /// colours. No other Python object is created.
    #[allow(clippy::too_many_arguments)]
    pub fn export_ansi_rows<'py>(
        &self,
        py: Python<'py>,
        canvas: &[CanvasCell],
        canvas_rows: usize,
        canvas_cols: usize,
        min_x: usize,
        max_x: usize,
        min_y: usize,
        max_y: usize,
    ) -> PyResult<Bound<'py, PyList>> {
        let rows = PyList::empty(py);
        let mut ansi = String::with_capacity(max_x.saturating_sub(min_x) * 16);

        for row_idx in min_y..max_y {
            let row_cells: &[CanvasCell] = if row_idx < canvas_rows {
                &canvas[row_idx * canvas_cols..(row_idx + 1) * canvas_cols]
            } else {
                &[]
            };
            ansi.clear();
            let mut run_key = OUTSIDE_KEY;
            let mut in_run = false;

            for col_idx in min_x..max_x {
                let (key, glyph) = match row_cells.get(col_idx) {
                    Some(cell) => (self.key_of(cell), cell.glyph),
                    None => (OUTSIDE_KEY, SPACE),
                };
                if !in_run || key != run_key {
                    if in_run {
                        ansi.push_str(ANSI_RESET);
                    }
                    push_ansi_colors(&mut ansi, self.drawn_colors(key));
                    run_key = key;
                    in_run = true;
                }
                ansi.push_str(GLYPH_STATIC_STR[glyph as usize]);
            }
            if in_run {
                ansi.push_str(ANSI_RESET);
            }
            rows.append(ansi.as_str())?;
        }
        Ok(rows)
    }

    fn push_segment(
        &mut self,
        py: Python<'_>,
        segments: &Bound<'_, PyList>,
        key: u64,
        run_len: usize,
        last_glyph: u8,
        text: &str,
    ) -> PyResult<()> {
        let style = self.style_for(py, key)?;
        let segment = if run_len == 1 {
            self.segment_class
                .call1(py, (&self.glyph_strs[last_glyph as usize], style))?
        } else {
            self.segment_class.call1(py, (text, style))?
        };
        segments.append(segment)
    }
}

const ANSI_RESET: &str = "\x1b[0m";

#[inline]
fn push_decimal(out: &mut String, value: u8) {
    if value >= 100 {
        out.push((b'0' + value / 100) as char);
    }
    if value >= 10 {
        out.push((b'0' + (value / 10) % 10) as char);
    }
    out.push((b'0' + value % 10) as char);
}

/// Start of a run, as Textual writes a truecolor front and back colour.
fn push_ansi_colors(out: &mut String, c: [u8; 6]) {
    out.push_str("\x1b[38;2;");
    push_decimal(out, c[0]);
    out.push(';');
    push_decimal(out, c[1]);
    out.push(';');
    push_decimal(out, c[2]);
    out.push_str(";48;2;");
    push_decimal(out, c[3]);
    out.push(';');
    push_decimal(out, c[4]);
    out.push(';');
    push_decimal(out, c[5]);
    out.push('m');
}

#[cfg(test)]
mod tests {
    use super::{channel_mask, push_ansi_colors, push_decimal};

    #[test]
    fn ansi_colors_format() {
        let mut out = String::new();
        push_ansi_colors(&mut out, [1, 20, 255, 0, 7, 100]);
        assert_eq!(out, "\x1b[38;2;1;20;255;48;2;0;7;100m");
    }

    #[test]
    fn decimal_matches_format() {
        for value in 0..=255u8 {
            let mut out = String::new();
            push_decimal(&mut out, value);
            assert_eq!(out, value.to_string());
        }
    }

    #[test]
    fn channel_mask_keeps_high_bits() {
        assert_eq!(channel_mask(8), 0xFF);
        assert_eq!(channel_mask(4), 0xF0);
        assert_eq!(channel_mask(1), 0x80);
        assert_eq!(channel_mask(0), 0x00);
        assert_eq!(channel_mask(12), 0xFF);
    }
}
