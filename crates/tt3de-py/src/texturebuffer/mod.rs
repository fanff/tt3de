use crate::utils::convert_tuple_texture_rgba;
use pyo3::{
    exceptions::{PyTypeError, PyValueError},
    pyclass, pymethods,
    types::{PyAnyMethods, PyByteArray, PyByteArrayMethods, PyBytes, PyBytesMethods, PyList},
    Bound, Py, PyAny, PyErr, PyResult, Python,
};
use tt3de_core::texturebuffer::{
    text_texture::{text_size, text_texels},
    texture_buffer::TextureBuffer,
    FilterMode, RGBA,
};
pub mod toglyph_methods_py;

fn parse_filter_mode(mode: &str) -> PyResult<FilterMode> {
    match mode.to_lowercase().as_str() {
        "nearest" => Ok(FilterMode::Nearest),
        "bilinear" => Ok(FilterMode::Bilinear),
        _ => Err(PyValueError::new_err(format!(
            "Unknown filter_mode: '{mode}'. Expected 'nearest' or 'bilinear'."
        ))),
    }
}

pub struct TextureIterator<'a> {
    py: Python<'a>,
    pix_list: &'a Bound<'a, PyList>,
    index: usize,
}

impl<'a> TextureIterator<'a> {
    fn new(py: Python<'a>, pix_list: &'a Bound<'a, PyList>) -> Self {
        TextureIterator {
            py,
            pix_list,
            index: 0,
        }
    }
}

impl<'a> Iterator for TextureIterator<'a> {
    type Item = RGBA;

    fn next(&mut self) -> Option<Self::Item> {
        if self.index < self.pix_list.len().ok().unwrap() {
            let item: &Bound<PyAny> = &self.pix_list.get_item(self.index).ok().unwrap();
            self.index += 1;
            let tuple = item.extract().ok()?;
            convert_tuple_texture_rgba(self.py, tuple)
        } else {
            None
        }
    }
}

fn texels_from_raw(raw: &[u8]) -> PyResult<Vec<RGBA>> {
    if raw.len() % 4 != 0 {
        return Err(PyValueError::new_err(format!(
            "pixels given as bytes must have 4 bytes (RGBA) per pixel, got {} bytes",
            raw.len()
        )));
    }
    Ok(raw
        .chunks_exact(4)
        .map(|p| RGBA::new(p[0], p[1], p[2], p[3]))
        .collect())
}

/// Pixels given as a list of ``(r, g, b)`` / ``(r, g, b, a)`` tuples, or as RGBA bytes.
fn texels_from_py(pixels: &Bound<'_, PyAny>) -> PyResult<Vec<RGBA>> {
    if let Ok(bytes) = pixels.cast::<PyBytes>() {
        return texels_from_raw(bytes.as_bytes());
    }
    if let Ok(bytes) = pixels.cast::<PyByteArray>() {
        return texels_from_raw(&bytes.to_vec());
    }
    let list = pixels.cast::<PyList>().map_err(|_| {
        PyTypeError::new_err("pixels must be a list of tuples, bytes or a bytearray")
    })?;
    Ok(TextureIterator::new(pixels.py(), list).collect())
}

fn value_error(err: impl std::fmt::Display) -> PyErr {
    PyValueError::new_err(err.to_string())
}

#[pyclass]
pub struct TextureBufferPy {
    pub data: TextureBuffer<256>,

    #[pyo3(get)]
    pub max_texture_size: usize,
}

#[pymethods]
impl TextureBufferPy {
    /// A buffer with room for ``max_size`` textures. It grows when it is full, unless
    /// ``growable`` is False: the ``add_*`` methods then raise ``ValueError``.
    #[new]
    #[pyo3(signature = (max_size, growable=true))]
    fn new(max_size: usize, growable: bool) -> TextureBufferPy {
        let mut tb = TextureBuffer::new(max_size);
        tb.set_growable(growable);
        TextureBufferPy {
            data: tb,
            max_texture_size: 256,
        }
    }

    /// True when the buffer takes more room instead of getting full.
    #[getter]
    fn growable(&self) -> bool {
        self.data.is_growable()
    }

    /// Number of textures that fit before the buffer grows or gets full.
    fn capacity(&self) -> usize {
        self.data.max_size
    }
    fn size(&self) -> usize {
        self.data.current_size
    }
    fn get_wh_of(&self, idx: usize) -> (usize, usize) {
        self.data.get_wh_of(idx)
    }

    #[pyo3(signature = (width,height,pixels,repeat_width=true,repeat_height=true,filter_mode="bilinear"))]
    fn add_texture(
        &mut self,
        width: usize,
        height: usize,
        pixels: &Bound<'_, PyAny>,
        repeat_width: bool,
        repeat_height: bool,
        filter_mode: &str,
    ) -> PyResult<usize> {
        let fm = parse_filter_mode(filter_mode)?;
        let texels = texels_from_py(pixels)?;
        if texels.len() != width * height {
            return Err(PyValueError::new_err(format!(
                "a {width}x{height} texture needs {} pixels, got {}",
                width * height,
                texels.len()
            )));
        }

        self.data
            .add_texture_from_iter(width, height, texels, repeat_width, repeat_height, fm)
            .map_err(value_error)
    }

    /// Add a texture holding text: one texel per character, whose alpha is the index of
    /// the glyph and whose rgb is the color. The first line is the first row of the texture.
    ///
    /// Short lines are padded with spaces. ``colors`` gives one color per line and takes
    /// the place of ``color``. The texture uses the nearest filter.
    ///
    /// Raises ``ValueError`` for a character the glyph table does not have, no text, or a
    /// full buffer.
    #[pyo3(signature = (lines, color=(255, 255, 255), colors=None, repeat_width=false, repeat_height=false))]
    fn add_text_texture(
        &mut self,
        lines: Vec<String>,
        color: (u8, u8, u8),
        colors: Option<Vec<(u8, u8, u8)>>,
        repeat_width: bool,
        repeat_height: bool,
    ) -> PyResult<usize> {
        let (width, height) = text_size(&lines);
        if width == 0 {
            return Err(PyValueError::new_err(
                "lines must have at least one character",
            ));
        }
        let texels =
            text_texels(&lines, width, height, color, colors.as_deref()).map_err(value_error)?;

        self.data
            .add_texture_from_iter(
                width,
                height,
                texels,
                repeat_width,
                repeat_height,
                FilterMode::Nearest,
            )
            .map_err(value_error)
    }

    /// Replace the pixels of a texture, keeping its size, repeat and filter mode.
    ///
    /// ``pixels`` has the format of ``add_texture``. Raises ``ValueError`` for an index
    /// without a texture, an atlas or noise texture, or another number of pixels.
    fn update_texture(&mut self, idx: usize, pixels: &Bound<'_, PyAny>) -> PyResult<()> {
        let texels = texels_from_py(pixels)?;
        self.data.update_texture(idx, &texels).map_err(value_error)
    }

    /// Replace the text of a texture, keeping its size.
    ///
    /// Same arguments as ``add_text_texture``. What the text does not fill becomes spaces.
    /// Raises ``ValueError`` when the text is larger than the texture, or when the texture
    /// does not use the nearest filter.
    #[pyo3(signature = (idx, lines, color=(255, 255, 255), colors=None))]
    fn update_text_texture(
        &mut self,
        idx: usize,
        lines: Vec<String>,
        color: (u8, u8, u8),
        colors: Option<Vec<(u8, u8, u8)>>,
    ) -> PyResult<()> {
        let (width, height, filter) = self.data.plain_texture_info(idx).map_err(value_error)?;
        if filter != FilterMode::Nearest {
            return Err(PyValueError::new_err(format!(
                "texture {idx} must use the 'nearest' filter to hold text"
            )));
        }
        let texels =
            text_texels(&lines, width, height, color, colors.as_deref()).map_err(value_error)?;
        self.data.update_texture(idx, &texels).map_err(value_error)
    }

    #[pyo3(signature = (width, height, pixels, pix_size_width, pix_size_height, filter_mode="bilinear"))]
    fn add_atlas_texture_from_iter(
        &mut self,
        py: Python,
        width: usize,
        height: usize,
        pixels: Py<PyList>,
        pix_size_width: usize,
        pix_size_height: usize,
        filter_mode: &str,
    ) -> PyResult<usize> {
        let fm = parse_filter_mode(filter_mode)?;
        let pixel_iter = pixels.bind(py).cast::<PyList>().unwrap();
        let texture_iter = TextureIterator::new(py, pixel_iter);

        self.data
            .add_atlas_texture_from_iter(
                width,
                height,
                pix_size_width,
                pix_size_height,
                texture_iter,
                fm,
            )
            .map_err(value_error)
    }
    fn add_noise_texture(&mut self, seed: i32, int_config: i32) -> PyResult<usize> {
        self.data
            .add_noise_texture(seed, int_config)
            .map_err(value_error)
    }

    fn get_rgba_at(&self, idx: usize, u: f32, v: f32) -> (u8, u8, u8, u8) {
        let c = self.data.get_rgba_at(idx, u, v, 0);
        (c.r, c.g, c.b, c.a)
    }
}
