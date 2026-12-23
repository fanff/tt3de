use nalgebra_glm::{Vec2, Vec3};
use pyo3::types::PyDict;
use pyo3::{
    exceptions::PyValueError,
    intern,
    prelude::*,
    types::{PyList, PyTuple},
};
use rayon::ThreadPool;
use std::sync::Arc;
use tt3de_core::drawbuffer::drawbuffer::*;
use tt3de_core::drawbuffer::glyphset::*;
pub mod segment_cache;
pub mod textual_export;
use crate::utils::{convert_glm_vec2, convert_glm_vec3};
use segment_cache::*;
use textual_export::TextualExporter;

#[pyclass]
pub struct DrawingBufferPy {
    pub opaque_db: DrawBuffer<1, f32>,
    pub transparent_db: DrawBuffer<1, f32>,
    max_row: usize,
    max_col: usize,

    /// When `Some(n)`, parallel material shading uses `n` Rayon threads; `None` means serial-only.
    #[pyo3(get)]
    pub material_parallel_threads: Option<usize>,
    pub(crate) material_pool: Option<Arc<ThreadPool>>,

    segment_class: Py<PyAny>,
    style_class: Py<PyAny>,
    color_class: Py<PyAny>,
    color_triplet_class: Py<PyAny>,

    seg_cache: SegmentCache,
    /// State of the run-merging export used by the Textual widgets (`to_textual_strips`).
    textual_exporter: TextualExporter,

    pub default_segment: Py<PyAny>,
}

fn build_material_thread_pool(num_threads: usize) -> Arc<ThreadPool> {
    Arc::new(
        rayon::ThreadPoolBuilder::new()
            .num_threads(num_threads)
            .build()
            .expect("Failed to build material thread pool"),
    )
}

/// Interprets optional kwarg from Python: omitted → 8 threads; explicit `None` → serial;
/// `0` → serial; `n >= 1` → pool with `n` threads.
fn material_parallelism_from_py(
    spec: Option<Option<usize>>,
) -> (Option<usize>, Option<Arc<ThreadPool>>) {
    match spec {
        None => {
            let n = 8;
            (Some(n), Some(build_material_thread_pool(n)))
        }
        Some(None) => (None, None),
        Some(Some(0)) => (None, None),
        Some(Some(n)) => (Some(n), Some(build_material_thread_pool(n))),
    }
}

#[pymethods]
impl DrawingBufferPy {
    #[new]
    #[pyo3(signature = (max_row, max_col, flip_x=false, flip_y=true, material_parallel_threads=-1))]
    fn new(
        py: Python<'_>,
        max_row: usize,
        max_col: usize,
        flip_x: bool,
        flip_y: bool,
        material_parallel_threads: i64,
    ) -> PyResult<Self> {
        let spec = match material_parallel_threads {
            -1 => None,
            0 => Some(None),
            n if n > 0 => Some(Some(n as usize)),
            _ => {
                return Err(PyValueError::new_err(
                    "material_parallel_threads must be -1 (default 8 threads), 0 (serial), or a positive count",
                ));
            }
        };
        let rich_style_module = py.import("rich.style").unwrap();
        let rich_color_module = py.import("rich.color").unwrap();
        let rich_text_module = py.import("rich.text").unwrap();
        let rich_color_triplet_module = py.import("rich.color_triplet").unwrap();

        let segment_class = rich_text_module.getattr("Segment").unwrap();
        let style_class = rich_style_module.getattr("Style").unwrap();
        let color_class = rich_color_module.getattr("Color").unwrap();
        let color_triplet_class = rich_color_triplet_module.getattr("ColorTriplet").unwrap();

        let segment_cache = SegmentCache::new_iso(4);
        let default_segment = create_textual_segment(
            py,
            [0, 0, 0, 0, 0, 0, 1],
            &color_triplet_class,
            &color_class,
            &segment_class,
            &style_class,
        );
        let textual_exporter = TextualExporter::new(
            py,
            4,
            segment_class.clone().unbind(),
            style_class.clone().unbind(),
            color_class.clone().unbind(),
            default_segment.getattr(py, "style")?,
        );
        let (material_parallel_threads, material_pool) = material_parallelism_from_py(spec);
        Ok(DrawingBufferPy {
            opaque_db: DrawBuffer::new(max_row, max_col, 10.0, flip_x, flip_y),
            transparent_db: DrawBuffer::new(max_row, max_col, 10.0, flip_x, flip_y),
            max_row,
            max_col,
            material_parallel_threads,
            material_pool,
            segment_class: segment_class.into(),
            style_class: style_class.into(),
            color_class: color_class.into(),
            color_triplet_class: color_triplet_class.into(),
            seg_cache: segment_cache,
            textual_exporter,
            default_segment,
        })
    }

    pub fn get_cache_size(&self) -> usize {
        self.seg_cache.get_cache_size()
    }
    pub fn layer_count(&self) -> usize {
        1
    }
    pub fn get_flip_x(&self) -> bool {
        self.opaque_db.flip_x
    }
    pub fn set_flip_x(&mut self, v: bool) {
        self.opaque_db.set_flip_x(v);
        self.transparent_db.set_flip_x(v);
    }
    pub fn get_flip_y(&self) -> bool {
        self.opaque_db.flip_y
    }

    pub fn set_flip_y(&mut self, v: bool) {
        self.opaque_db.set_flip_y(v);
        self.transparent_db.set_flip_y(v);
    }

    pub fn get_row_count(&self) -> usize {
        self.opaque_db.row_count
    }
    pub fn get_col_count(&self) -> usize {
        self.opaque_db.col_count
    }
    //set the number of bit for every channel of the front color.
    pub fn set_bit_size_front(&mut self, r: u8, g: u8, b: u8) {
        self.seg_cache.set_bit_size_front(r, g, b);
        self.textual_exporter.set_bit_size_front(r, g, b);
    }
    // set the number of bit for every channel of the back color.
    pub fn set_bit_size_back(&mut self, r: u8, g: u8, b: u8) {
        self.seg_cache.set_bit_size_back(r, g, b);
        self.textual_exporter.set_bit_size_back(r, g, b);
    }

    fn hard_clear(&mut self, init_value: f32) {
        self.opaque_db.clear_depth(init_value);
        self.opaque_db.clear_pixinfo();
        // keeps the finished frame when a shader reads it (tt_previousFront, ...)
        self.opaque_db.clear_canvas();
        self.transparent_db.clear_depth(init_value);
        self.transparent_db.clear_pixinfo();
        self.transparent_db.canvas.fill(CANVAS_CELL_INIT);
    }

    fn get_min_max_depth(&self, py: Python, _layer: usize) -> Py<PyTuple> {
        let mima = self.opaque_db.get_min_max_depth(0);
        let tt = PyTuple::new(py, [mima.0, mima.1]).unwrap();
        tt.into()
    }

    #[pyo3(signature = (row, col, normal_py, depth, uv_py, uv_1_py, node_id, geom_id, material_id, primitive_id, front_facing=true, line_coord=0.0, point_coord=None, view_pos=None))]
    fn set_depth_content(
        &mut self,
        py: Python,
        row: usize,
        col: usize,
        normal_py: Py<PyAny>,
        depth: f32,
        uv_py: Py<PyAny>,
        uv_1_py: Py<PyAny>,
        node_id: usize,
        geom_id: usize,
        material_id: usize,
        primitive_id: usize,
        front_facing: bool,
        line_coord: f32,
        point_coord: Option<Py<PyAny>>,
        view_pos: Option<Py<PyAny>>,
    ) {
        let uv: Vec2 = convert_glm_vec2(py, uv_py);
        let uv_1: Vec2 = convert_glm_vec2(py, uv_1_py);

        let normal: Vec3 = convert_glm_vec3(py, normal_py);
        let point_coord_v = point_coord
            .map(|p| convert_glm_vec2(py, p))
            .unwrap_or_else(Vec2::zeros);
        let view_pos_v = view_pos
            .map(|p| convert_glm_vec3(py, p))
            .unwrap_or_else(Vec3::zeros);

        self.opaque_db.set_depth_content(
            row,
            col,
            depth,
            normal,
            view_pos_v,
            uv,
            uv_1,
            node_id,
            geom_id,
            material_id,
            primitive_id,
            front_facing,
            line_coord,
            point_coord_v,
        );
    }

    fn get_pix_info_element(&self, py: Python, idx: usize) -> Py<PyDict> {
        let pix_info_element = self.opaque_db.pixbuffer[idx];
        let dict = PyDict::new(py);

        let wslice = pix_info_element.uv.as_slice();
        let w_1_slice = pix_info_element.uv_1.as_slice();
        dict.set_item("uv", wslice).unwrap();
        dict.set_item("uv_1", w_1_slice).unwrap();
        dict.set_item("frag_pos", pix_info_element.frag_pos.as_slice())
            .unwrap();
        dict.set_item("normal", pix_info_element.normal.as_slice())
            .unwrap();
        dict.set_item("view_pos", pix_info_element.view_pos.as_slice())
            .unwrap();

        dict.set_item("material_id", pix_info_element.material_id)
            .unwrap();
        dict.set_item("primitive_id", pix_info_element.primitive_id)
            .unwrap();
        dict.set_item("node_id", pix_info_element.node_id).unwrap();
        dict.set_item("geometry_id", pix_info_element.geometry_id)
            .unwrap();
        dict.set_item("front_facing", pix_info_element.front_facing)
            .unwrap();
        dict.set_item("line_coord", pix_info_element.line_coord)
            .unwrap();
        dict.set_item("point_coord", pix_info_element.point_coord.as_slice())
            .unwrap();
        dict.into()
    }

    fn get_depth_buffer_cell(
        &self,
        py: Python,
        row: usize,
        col: usize,
        layer: usize,
    ) -> Py<PyDict> {
        if layer > 0 {
            return PyDict::new(py).into();
        }
        let cell = self.opaque_db.get_depth_buffer_cell(row, col);
        let dict = PyDict::new(py);

        let pix_info_element = self.opaque_db.pixbuffer[cell.pixinfo[0]];

        // Assuming DepthBufferCell has some fields `field1` and `field2`
        dict.set_item("depth", cell.depth[0]).unwrap();
        dict.set_item("pix_info", cell.pixinfo[0]).unwrap();

        dict.set_item("uv", pix_info_element.uv.as_slice()).unwrap();
        dict.set_item("uv_1", pix_info_element.uv_1.as_slice())
            .unwrap();

        dict.set_item("frag_pos", pix_info_element.frag_pos.as_slice())
            .unwrap();

        dict.set_item("material_id", pix_info_element.material_id)
            .unwrap();
        dict.set_item("primitive_id", pix_info_element.primitive_id)
            .unwrap();
        dict.set_item("node_id", pix_info_element.node_id).unwrap();
        dict.set_item("geometry_id", pix_info_element.geometry_id)
            .unwrap();
        dict.set_item("front_facing", pix_info_element.front_facing)
            .unwrap();
        dict.set_item("line_coord", pix_info_element.line_coord)
            .unwrap();
        dict.set_item("point_coord", pix_info_element.point_coord.as_slice())
            .unwrap();
        dict.into()
    }

    fn set_canvas_cell(
        &mut self,
        row: usize,
        col: usize,
        front_color_tuple: [u8; 4],
        back_color_tuple: [u8; 4],
        glyph: u8,
    ) {
        let frontc = Color {
            r: front_color_tuple[0],
            g: front_color_tuple[1],
            b: front_color_tuple[2],
            a: front_color_tuple[3],
        };
        let backc = Color {
            r: back_color_tuple[0],
            g: back_color_tuple[1],
            b: back_color_tuple[2],
            a: back_color_tuple[3],
        };

        self.opaque_db
            .set_canvas_content(row, col, frontc, backc, glyph)
    }

    /// Write `text` on the canvas from the cell (`row`, `col`); see `DrawBuffer::draw_text`.
    /// Colors are `(r, g, b)` or `(r, g, b, a)`. Returns the number of cells written.
    #[pyo3(
        signature = (row, col, text, front=vec![255, 255, 255], back=None, skip_spaces=false),
        text_signature = "($self, row, col, text, front=(255, 255, 255), back=None, skip_spaces=False)"
    )]
    fn draw_text(
        &mut self,
        row: i64,
        col: i64,
        text: &str,
        front: Vec<u8>,
        back: Option<Vec<u8>>,
        skip_spaces: bool,
    ) -> PyResult<usize> {
        let front = color_from_channels(&front)?;
        let back = back.as_deref().map(color_from_channels).transpose()?;
        self.opaque_db
            .draw_text(row, col, text, front, back, skip_spaces)
            .map_err(unknown_glyph_error)
    }

    fn get_canvas_cell(&self, py: Python, r: usize, c: usize) -> Py<PyDict> {
        let cell = self.opaque_db.get_canvas_cell(r, c);
        let dict = PyDict::new(py); // this will be super slow
        dict.set_item("f_r", cell.front_color.r).unwrap();
        dict.set_item("f_g", cell.front_color.g).unwrap();
        dict.set_item("f_b", cell.front_color.b).unwrap();

        dict.set_item("b_r", cell.back_color.r).unwrap();
        dict.set_item("b_g", cell.back_color.g).unwrap();
        dict.set_item("b_b", cell.back_color.b).unwrap();

        dict.set_item("glyph", cell.glyph).unwrap();

        dict.into()
    }

    // bound the output to a list of list of segment.
    // this is the way textual UI expect the output to be provided
    // a pixel size reduction is applied inside this function using the cache.
    // see set_bit_size_front , set_bit_size_back methods
    fn to_textual_2(
        &mut self,
        py: Python,
        min_x: usize,
        max_x: usize,
        min_y: usize,
        max_y: usize,
    ) -> Py<PyList> {
        let canvas = &self.opaque_db.canvas;
        let dict = PyDict::new(py);

        let ncols = max_x.saturating_sub(min_x);
        let nrows = max_y.saturating_sub(min_y);
        let mut outer_rows: Vec<Py<PyAny>> = Vec::with_capacity(nrows);

        for row_idx in min_y..max_y {
            let mut row_segments: Vec<Py<PyAny>> = Vec::with_capacity(ncols);

            if row_idx < self.max_row {
                for col_idx in min_x..max_x {
                    if col_idx < self.max_col {
                        let idx = row_idx * self.max_col + col_idx;
                        let cell = &canvas[idx];

                        let reduced_hash = self.seg_cache.get_reduced(
                            &cell.front_color,
                            &cell.back_color,
                            cell.glyph,
                        );
                        let hash_value = self.seg_cache.reduced_tuple_to_int(reduced_hash);

                        match self.seg_cache.get_with_hash(hash_value) {
                            Some(value) => {
                                row_segments.push(value.clone_ref(py));
                            }
                            None => {
                                let (front_col, back_col, glyph) =
                                    self.seg_cache.reduced_to_triplet(reduced_hash);
                                let f_triplet = self
                                    .color_triplet_class
                                    .call1(py, (front_col[0], front_col[1], front_col[2]))
                                    .unwrap();
                                let b_triplet = self
                                    .color_triplet_class
                                    .call1(py, (back_col[0], back_col[1], back_col[2]))
                                    .unwrap();
                                dict.set_item(
                                    intern!(py, "color"),
                                    self.color_class
                                        .call_method1(py, intern!(py, "from_triplet"), (f_triplet,))
                                        .unwrap(),
                                )
                                .unwrap();

                                dict.set_item(
                                    intern!(py, "bgcolor"),
                                    self.color_class
                                        .call_method1(py, intern!(py, "from_triplet"), (b_triplet,))
                                        .unwrap(),
                                )
                                .unwrap();

                                let theglyph = GLYPH_STATIC_STR[glyph as usize];

                                let anewseg = self
                                    .segment_class
                                    .call1(
                                        py,
                                        (
                                            theglyph,
                                            &self.style_class.call(py, (), Some(&dict)).unwrap(),
                                        ),
                                    )
                                    .unwrap();

                                self.seg_cache
                                    .insert_with_hash(hash_value, anewseg.clone_ref(py));
                                row_segments.push(anewseg.clone_ref(py));
                            }
                        }
                    } else {
                        row_segments.push(self.default_segment.clone_ref(py));
                    }
                }
            } else {
                row_segments.extend(
                    std::iter::repeat_with(|| self.default_segment.clone_ref(py)).take(ncols),
                );
            }

            let row_list = PyList::new(py, row_segments).unwrap();
            outer_rows.push(row_list.into_any().unbind());
        }

        PyList::new(py, outer_rows).unwrap().into()
    }

    /// Same picture as `to_textual_2`, built for speed on the Textual side: cells that
    /// share the same reduced colours are merged into one `Segment` per run.
    /// Returns one list of segments per row; every row is `max_x - min_x` cells wide.
    fn to_textual_strips<'py>(
        &mut self,
        py: Python<'py>,
        min_x: usize,
        max_x: usize,
        min_y: usize,
        max_y: usize,
    ) -> PyResult<Bound<'py, PyList>> {
        self.textual_exporter.export_rows(
            py,
            &self.opaque_db.canvas,
            self.max_row,
            self.max_col,
            min_x,
            max_x,
            min_y,
            max_y,
        )
    }

    /// Same picture again, as one string per row: the text Textual's `Strip.render`
    /// produces for that row on a truecolor console. Creates no segment and no style.
    fn to_textual_ansi<'py>(
        &self,
        py: Python<'py>,
        min_x: usize,
        max_x: usize,
        min_y: usize,
        max_y: usize,
    ) -> PyResult<Bound<'py, PyList>> {
        self.textual_exporter.export_ansi_rows(
            py,
            &self.opaque_db.canvas,
            self.max_row,
            self.max_col,
            min_x,
            max_x,
            min_y,
            max_y,
        )
    }

    /// Number of `Style` objects held by the `to_textual_strips` cache.
    pub fn get_style_cache_size(&self) -> usize {
        self.textual_exporter.style_count()
    }
}

fn unknown_glyph_error(glyph: char) -> PyErr {
    PyValueError::new_err(format!(
        "{glyph:?} is not in the glyph table (see get_glyph_set())"
    ))
}

/// `(r, g, b)` is opaque; `(r, g, b, a)` is taken as is.
fn color_from_channels(channels: &[u8]) -> PyResult<Color> {
    match *channels {
        [r, g, b] => Ok(Color::new(r, g, b, 255)),
        [r, g, b, a] => Ok(Color::new(r, g, b, a)),
        _ => Err(PyValueError::new_err(format!(
            "a color is (r, g, b) or (r, g, b, a), got {} values",
            channels.len()
        ))),
    }
}

fn glyph_index_or_error(glyph: char) -> PyResult<u8> {
    find_glyph_index(glyph).ok_or_else(|| unknown_glyph_error(glyph))
}

/// Index of a character in the glyph table, from 0 to 255.
///
/// Raises ``ValueError`` for a character the table does not have.
#[pyfunction(text_signature = "(input)")]
pub fn find_glyph_indices_py(input: char) -> PyResult<u8> {
    glyph_index_or_error(input)
}

/// Indices in the glyph table of every character of ``text``, in order.
///
/// Raises ``ValueError`` for a character the table does not have.
#[pyfunction(text_signature = "(text)")]
pub fn glyph_indices(text: &str) -> PyResult<Vec<usize>> {
    text.chars()
        .map(|glyph| glyph_index_or_error(glyph).map(usize::from))
        .collect()
}

#[pyfunction(text_signature = "(input)")]
pub fn get_glyph_set() -> String {
    GLYPH_STATIC_STR.join("")
}
