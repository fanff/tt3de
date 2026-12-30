use pyo3::{exceptions::PyRuntimeError, prelude::*, types::PyDict};
use tt3de_core::geombuffer::*;

#[pyclass]
pub struct GeometryBufferPy {
    pub buffer: GeometryBuffer,
}

impl GeometryBufferPy {
    /// Error for an `add_*` call on a fixed buffer that is full.
    fn check_room(&self) -> PyResult<()> {
        if self.buffer.is_full() {
            return Err(PyRuntimeError::new_err(format!(
                "the geometry buffer is full ({} geometries): create it with a larger size, or let it grow (growable=True)",
                self.buffer.max_size
            )));
        }
        Ok(())
    }
}

#[pymethods]
impl GeometryBufferPy {
    /// A buffer with room for ``max_size`` geometries. It grows when it is full, unless
    /// ``growable`` is False: the ``add_*`` methods then raise ``RuntimeError``.
    #[new]
    #[pyo3(signature = (max_size=64, growable=true))]
    fn new(max_size: usize, growable: bool) -> Self {
        let mut buffer = GeometryBuffer::new(max_size);
        buffer.set_growable(growable);
        GeometryBufferPy { buffer }
    }

    /// True when the buffer takes more room instead of getting full.
    #[getter]
    fn growable(&self) -> bool {
        self.buffer.is_growable()
    }
    #[pyo3(signature = (p_start, point_count, uv_start, node_id, material_id, transparent=false))]
    fn add_line2d(
        &mut self,
        p_start: usize,
        point_count: usize,
        uv_start: usize,
        node_id: usize,
        material_id: usize,
        transparent: bool,
    ) -> PyResult<usize> {
        self.check_room()?;
        Ok(self.buffer.add_line2d(
            p_start,
            point_count,
            uv_start,
            node_id,
            material_id,
            transparent,
        ))
    }
    #[pyo3(signature = (top_left, uv_start, node_id, material_id, transparent=false))]
    fn add_rect2d(
        &mut self,
        top_left: usize,
        uv_start: usize,
        node_id: usize,
        material_id: usize,
        transparent: bool,
    ) -> PyResult<usize> {
        self.check_room()?;
        Ok(self
            .buffer
            .add_rect2d(top_left, uv_start, node_id, material_id, transparent))
    }
    fn get_element(&self, py: Python, idx: usize) -> Py<PyDict> {
        geometry_into_dict(py, &self.buffer.content[idx])
    }

    fn clear(&mut self) {
        self.buffer.clear();
    }

    /// Number of slots in use or freed below the last used one: the valid ids are
    /// ``0 .. geometry_count()``.
    fn geometry_count(&self) -> usize {
        self.buffer.current_size
    }

    /// Number of geometries in use (removed ones are not counted).
    fn used_count(&self) -> usize {
        self.buffer.used_count()
    }

    fn capacity(&self) -> usize {
        self.buffer.max_size
    }

    /// True when the ``add_*`` methods have no slot left: they then raise. Only a
    /// buffer that is not growable gets full.
    fn is_full(&self) -> bool {
        self.buffer.is_full()
    }

    /// Remove a geometry: it is not drawn any more, and the next ``add_*`` call may
    /// reuse its id. Returns False when ``geom_idx`` is not a geometry in use.
    ///
    /// The vertices and UVs it used are not released: see ``VertexBufferPy.free_*``.
    fn remove_geometry(&mut self, geom_idx: usize) -> bool {
        self.buffer.remove(geom_idx)
    }
    #[pyo3(signature = (p_idx, uv_idx, node_id, material_id, transparent=false))]
    fn add_point_3d(
        &mut self,
        _py: Python,
        p_idx: usize,
        uv_idx: usize,
        node_id: usize,
        material_id: usize,
        transparent: bool,
    ) -> PyResult<usize> {
        self.check_room()?;
        Ok(self
            .buffer
            .add_point_3d(p_idx, uv_idx, node_id, material_id, transparent))
    }
    #[pyo3(signature = (p_idx, point_count, uv_idx, node_id, material_id, transparent=false))]
    fn add_points_2d(
        &mut self,
        _py: Python,
        p_idx: usize,
        point_count: usize,
        uv_idx: usize,
        node_id: usize,
        material_id: usize,
        transparent: bool,
    ) -> PyResult<usize> {
        self.check_room()?;
        Ok(self.buffer.add_points_2d(
            p_idx,
            point_count,
            uv_idx,
            node_id,
            material_id,
            transparent,
        ))
    }
    #[pyo3(signature = (p_start, p_count, uv_start, triangle_start, triangle_count, node_id, material_id, transparent=false))]
    fn add_polygon2d(
        &mut self,
        p_start: usize,
        p_count: usize,
        uv_start: usize,
        triangle_start: usize,
        triangle_count: usize,
        node_id: usize,
        material_id: usize,
        transparent: bool,
    ) -> PyResult<usize> {
        self.check_room()?;
        Ok(self.buffer.add_polygon2d(
            p_start,
            p_count,
            uv_start,
            triangle_start,
            triangle_count,
            node_id,
            material_id,
            transparent,
        ))
    }

    #[pyo3(signature = (p_start, p_count, uv_start, triangle_start, triangle_count, node_id, material_id, transparent=false))]
    fn add_polygon_3d(
        &mut self,
        p_start: usize,
        p_count: usize,
        uv_start: usize,
        triangle_start: usize,
        triangle_count: usize,
        node_id: usize,
        material_id: usize,
        transparent: bool,
    ) -> PyResult<usize> {
        self.check_room()?;
        Ok(self.buffer.add_polygon_3d(
            p_start,
            p_count,
            uv_start,
            triangle_start,
            triangle_count,
            node_id,
            material_id,
            transparent,
        ))
    }

    /// Add a 3D line to the geometry buffer
    #[pyo3(signature = (p_start, point_count, uv_start, node_id, material_id, transparent=false))]
    fn add_line3d(
        &mut self,
        p_start: usize,
        point_count: usize,
        uv_start: usize,
        node_id: usize,
        material_id: usize,
        transparent: bool,
    ) -> PyResult<usize> {
        self.check_room()?;
        Ok(self.buffer.add_line3d(
            p_start,
            point_count,
            node_id,
            material_id,
            uv_start,
            transparent,
        ))
    }

    pub fn update_geometry_material(&mut self, geom_idx: usize, new_material_id: usize) {
        if geom_idx >= self.buffer.current_size {
            return;
        }

        match &mut self.buffer.content[geom_idx] {
            GeomElement::Rect2D(pi) => {
                pi.geom_ref.material_id = new_material_id;
            }
            GeomElement::Points2D(pi) => {
                pi.geom_ref.material_id = new_material_id;
            }
            GeomElement::Point3D(pi) => {
                pi.geom_ref.material_id = new_material_id;
            }
            GeomElement::Line3D(l) => {
                l.geom_ref.material_id = new_material_id;
            }
            GeomElement::Polygon2D(p) => {
                p.geom_ref.material_id = new_material_id;
            }
            GeomElement::Polygon3D(p) => {
                p.geom_ref.material_id = new_material_id;
            }
            GeomElement::Line2D(points) => {
                points.geom_ref.material_id = new_material_id;
            }
            GeomElement::Empty => {}
        }
    }
}

fn geometry_into_dict(py: Python, pi: &GeomElement) -> Py<PyDict> {
    let dict = PyDict::new(py);

    match pi {
        GeomElement::Empty => {
            dict.set_item("_type", "Empty").unwrap();
        }
        GeomElement::Rect2D(pi) => {
            dict.set_item("_type", "Rect2D").unwrap();
            dict.set_item("geom_ref", geometry_ref_into_dict(py, &pi.geom_ref))
                .unwrap();
            dict.set_item("point_start", pi.point_start).unwrap();
            dict.set_item("point_count", pi.point_count).unwrap();
            dict.set_item("uv_idx", pi.uv_idx).unwrap();
        }
        GeomElement::Points2D(pi) => {
            dict.set_item("_type", "Points2D").unwrap();
            dict.set_item("geom_ref", geometry_ref_into_dict(py, &pi.geom_ref))
                .unwrap();
            dict.set_item("point_start", pi.point_start).unwrap();
            dict.set_item("point_count", pi.point_count).unwrap();
            dict.set_item("uv_idx", pi.uv_idx).unwrap();
        }
        GeomElement::Point3D(pi) => {
            dict.set_item("_type", "Point3D").unwrap();
            dict.set_item("p_start", pi.point_start).unwrap();
            dict.set_item("geom_ref", geometry_ref_into_dict(py, &pi.geom_ref))
                .unwrap();
        }
        GeomElement::Line3D(l) => {
            dict.set_item("_type", "Line3D").unwrap();
            dict.set_item("geom_ref", geometry_ref_into_dict(py, &l.geom_ref))
                .unwrap();
            dict.set_item("point_start", l.point_start).unwrap();
            dict.set_item("point_count", l.point_count).unwrap();
            dict.set_item("uv_idx", l.uv_idx).unwrap();
        }
        GeomElement::Polygon2D(p) => {
            dict.set_item("_type", "Polygon2D").unwrap();
            dict.set_item("geom_ref", geometry_ref_into_dict(py, &p.geom_ref))
                .unwrap();
            dict.set_item("p_start", p.p_start).unwrap();
            dict.set_item("triangle_count", p.triangle_count).unwrap();
            dict.set_item("uv_start", p.uv_start).unwrap();
        }

        GeomElement::Polygon3D(p) => {
            dict.set_item("_type", "Polygon3D").unwrap();
            dict.set_item("geom_ref", geometry_ref_into_dict(py, &p.geom_ref))
                .unwrap();
            dict.set_item("p_start", p.p_start).unwrap();
            dict.set_item("triangle_count", p.triangle_count).unwrap();
            dict.set_item("uv_start", p.uv_start).unwrap();
        }
        GeomElement::Line2D(points) => {
            dict.set_item("_type", "Line2D").unwrap();
            dict.set_item("geom_ref", geometry_ref_into_dict(py, &points.geom_ref))
                .unwrap();
            dict.set_item("point_start", points.point_start).unwrap();
            dict.set_item("point_count", points.point_count).unwrap();
            dict.set_item("uv_idx", points.uv_idx).unwrap();
        }
    }
    dict.into()
}
fn geometry_ref_into_dict(py: Python, pi: &GeomReferences) -> Py<PyDict> {
    let dict = PyDict::new(py);

    dict.set_item("node_id", pi.node_id).unwrap();
    dict.set_item("material_id", pi.material_id).unwrap();
    dict.set_item("transparent", pi.transparent).unwrap();

    dict.into()
}
