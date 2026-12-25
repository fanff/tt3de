use nalgebra_glm::{vec2, vec3, vec4, Vec3};
use pyo3::{prelude::*, pyclass, pymethods, types::PyDict, Py, Python};
use tt3de_core::primitivbuffer::primitivbuffer::{
    PointInfo, PrimitivReferences, PrimitiveBuffer, PrimitiveElements,
};

use crate::utils::{
    convert_glm_vec2, convert_glm_vec3, convert_glm_vec4, vec2_as_pylist, vec3_as_pylist,
    vec4_as_pylist,
};
use tt3de_core::raster::vertex::Vertex;

#[pyclass]
pub struct PrimitiveBufferPy {
    pub content: PrimitiveBuffer,
}

#[pymethods]
impl PrimitiveBufferPy {
    /// A buffer with room for ``max_size`` primitives, the ones drawn in one frame. It
    /// grows when it is full, unless ``growable`` is False: the primitives that do not
    /// fit are then dropped and counted (``dropped_count``), and ``build_primitives_py``
    /// raises ``RuntimeError``.
    #[new]
    #[pyo3(signature = (max_size=64, growable=true))]
    fn new(max_size: usize, growable: bool) -> Self {
        let mut content = PrimitiveBuffer::new(max_size);
        content.set_growable(growable);
        PrimitiveBufferPy { content }
    }

    /// True when the buffer takes more room instead of dropping primitives.
    #[getter]
    fn growable(&self) -> bool {
        self.content.is_growable()
    }

    fn capacity(&self) -> usize {
        self.content.max_size
    }

    /// Number of primitives refused since the last ``clear`` because the buffer was full.
    fn dropped_count(&self) -> usize {
        self.content.dropped_count()
    }
    fn clear(&mut self) {
        self.content.clear();
    }
    fn primitive_count(&self) -> usize {
        self.content.current_size
    }

    #[pyo3(signature = (node_id, geometry_id, material_id, row, col, depth, uv, transparent=false))]
    fn add_point(
        &mut self,
        node_id: usize,
        geometry_id: usize,
        material_id: usize,
        row: f32,
        col: f32,
        depth: f32,
        uv: usize,
        transparent: bool,
    ) -> usize {
        self.content.add_point(
            node_id,
            geometry_id,
            material_id,
            row,
            col,
            depth,
            uv,
            transparent,
        )
    }
    #[pyo3(signature = (node_id, geometry_id, material_id, pa, normal_a, uv_a, pb, normal_b, uv_b, transparent=false))]
    fn add_line(
        &mut self,
        py: Python,
        node_id: usize,
        geometry_id: usize,
        material_id: usize,
        pa: Py<PyAny>,
        normal_a: Py<PyAny>,
        uv_a: Py<PyAny>,
        pb: Py<PyAny>,
        normal_b: Py<PyAny>,
        uv_b: Py<PyAny>,
        transparent: bool,
    ) -> usize {
        self.content.add_line(
            node_id,
            geometry_id,
            material_id,
            convert_glm_vec4(py, pa),
            convert_glm_vec3(py, normal_a),
            convert_glm_vec2(py, uv_a),
            convert_glm_vec4(py, pb),
            convert_glm_vec3(py, normal_b),
            convert_glm_vec2(py, uv_b),
            transparent,
        )
    }

    #[pyo3(signature = (node_id, geometry_id, material_id, p_a_row, p_a_col, p_a_depth, p_b_row, p_b_col, p_b_depth, p_c_row, p_c_col, p_c_depth, transparent=false))]
    fn add_triangle(
        &mut self,
        node_id: usize,
        geometry_id: usize,
        material_id: usize,
        p_a_row: f32,
        p_a_col: f32,
        p_a_depth: f32,
        p_b_row: f32,
        p_b_col: f32,
        p_b_depth: f32,
        p_c_row: f32,
        p_c_col: f32,
        p_c_depth: f32,
        transparent: bool,
    ) -> usize {
        let va = Vertex::new(
            vec4(p_a_col, p_a_row, p_a_depth, 1.0),
            vec3(1.0, 0.0, 0.0),
            vec2(0.0, 0.0),
            Vec3::zeros(),
        );
        let vb = Vertex::new(
            vec4(p_b_col, p_b_row, p_b_depth, 1.0),
            vec3(0.0, 1.0, 0.0),
            vec2(1.0, 0.0),
            Vec3::zeros(),
        );
        let vc = Vertex::new(
            vec4(p_c_col, p_c_row, p_c_depth, 1.0),
            vec3(0.0, 0.0, 1.0),
            vec2(1.0, 1.0),
            Vec3::zeros(),
        );

        self.content
            .add_triangle(node_id, geometry_id, material_id, va, vb, vc, transparent)
    }

    #[pyo3(signature = ( node_id, geometry_id, material_id, top, left, top_left_depth, bottom, right, bottom_right_depth,
        top_left_uv= (0.0, 0.0), bottom_right_uv= (1.0, 1.0), transparent=false ))]
    fn add_rect(
        &mut self,
        node_id: usize,
        geometry_id: usize,
        material_id: usize,
        top: f32,
        left: f32,
        top_left_depth: f32,
        bottom: f32,
        right: f32,
        bottom_right_depth: f32,
        top_left_uv: (f32, f32),
        bottom_right_uv: (f32, f32),
        transparent: bool,
    ) -> usize {
        let top_left = Vertex::new(
            vec4(left, top, top_left_depth, 1.0),
            vec3(1.0, 0.0, 0.0),
            vec2(top_left_uv.0, top_left_uv.1),
            Vec3::zeros(),
        );
        let bottom_right = Vertex::new(
            vec4(right, bottom, bottom_right_depth, 1.0),
            vec3(0.0, 1.0, 0.0),
            vec2(bottom_right_uv.0, bottom_right_uv.1),
            Vec3::zeros(),
        );
        self.content.add_rect(
            node_id,
            geometry_id,
            material_id,
            top_left,
            bottom_right,
            transparent,
        )
    }

    fn get_primitive(&self, py: Python, idx: usize) -> Py<PyDict> {
        to_dict(py, &self.content.content[idx])
    }
    fn get_all_as_dicts(&self, py: Python) -> Vec<Py<PyDict>> {
        let box_content = &self.content.content;
        // iterate only up to current_size
        box_content[0..self.content.current_size]
            .iter()
            .map(|p| to_dict(py, p))
            .collect()
    }
}

fn to_dict(py: Python, primitive: &PrimitiveElements) -> Py<PyDict> {
    let dict = PyDict::new(py);

    match primitive {
        &PrimitiveElements::Point { fds, uv, point } => {
            into_dict(py, &fds, &dict);
            dict.set_item("_type", "point").unwrap();
            dict.set_item("row", point.row).unwrap();
            dict.set_item("col", point.col).unwrap();
            dict.set_item("depth", point.depth()).unwrap();
            dict.set_item("uv_idx", uv).unwrap();
        }
        &PrimitiveElements::Line { fds, pa, pb } => {
            into_dict(py, &fds, &dict);
            dict.set_item("_type", "line").unwrap();
            dict.set_item("pa", vertex_into_dict(py, &pa)).unwrap();
            dict.set_item("pb", vertex_into_dict(py, &pb)).unwrap();
        }
        &PrimitiveElements::Static { fds, index } => {
            into_dict(py, &fds, &dict);
            dict.set_item("index", index).unwrap();
            dict.set_item("_type", "static").unwrap();
        }

        &PrimitiveElements::Triangle3D(t) => {
            into_dict(py, &t.primitive_reference, &dict);
            dict.set_item("_type", "triangle").unwrap();
            dict.set_item("pa", vertex_into_dict(py, &t.pa)).unwrap();
            dict.set_item("pb", vertex_into_dict(py, &t.pb)).unwrap();
            dict.set_item("pc", vertex_into_dict(py, &t.pc)).unwrap();
        }
        &PrimitiveElements::Rect(rect) => {
            into_dict(py, &rect.primitive_reference, &dict);
            dict.set_item("_type", "rect").unwrap();
            dict.set_item("pa", vertex_into_dict(py, &rect.top_left))
                .unwrap();
            dict.set_item("pb", vertex_into_dict(py, &rect.bottom_right))
                .unwrap();
        }
    }

    dict.into()
}

fn into_dict(_py: Python, primitive_ref: &PrimitivReferences, dict: &Bound<PyDict>) {
    dict.set_item("node_id", primitive_ref.node_id).unwrap();
    dict.set_item("geometry_id", primitive_ref.geometry_id)
        .unwrap();
    dict.set_item("material_id", primitive_ref.material_id)
        .unwrap();
    dict.set_item("primitive_id", primitive_ref.primitive_id)
        .unwrap();
    dict.set_item("transparent", primitive_ref.transparent)
        .unwrap();
}

#[allow(dead_code)]
fn point_info_into_dict(py: Python, pi: &PointInfo<f32>) -> Py<PyDict> {
    let dict = PyDict::new(py);
    dict.set_item("row", pi.row).unwrap();
    dict.set_item("col", pi.col).unwrap();
    dict.set_item("depth", pi.p.z).unwrap();
    dict.into()
}

fn vertex_into_dict(py: Python, pi: &Vertex) -> Py<PyDict> {
    let dict = PyDict::new(py);
    dict.set_item("pos", vec4_as_pylist(py, pi.pos)).unwrap();
    dict.set_item("normal", vec3_as_pylist(py, pi.normal))
        .unwrap();
    dict.set_item("uv", vec2_as_pylist(py, pi.uv)).unwrap();
    dict.set_item("view_pos", vec3_as_pylist(py, pi.view_pos))
        .unwrap();

    dict.into()
}
