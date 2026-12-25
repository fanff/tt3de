use pyo3::{exceptions::PyRuntimeError, prelude::*, types::PyTuple};

use crate::utils::{convert_pymat4, mat4_to_pyglm, mat4_to_slicelist};
use tt3de_core::vertexbuffer::transform_pack::TransformPack;

#[pyclass]
pub struct TransformPackPy {
    pub data: TransformPack,
}

#[pymethods]
impl TransformPackPy {
    /// A pack with room for ``max_node`` transforms. It grows when it is full, unless
    /// ``growable`` is False: ``add_node_transform`` then raises ``RuntimeError``.
    #[new]
    #[pyo3(signature = (max_node, growable=true))]
    fn new(max_node: usize, growable: bool) -> TransformPackPy {
        let mut data = TransformPack::new(max_node);
        data.set_growable(growable);
        TransformPackPy { data }
    }

    /// True when the pack takes more room instead of getting full.
    #[getter]
    fn growable(&self) -> bool {
        self.data.is_growable()
    }
    fn clear(&mut self) {
        self.data.clear()
    }
    /// Number of slots in use or freed below the last used one: the valid ids are
    /// ``0 .. node_count()``.
    fn node_count(&self) -> usize {
        self.data.current_count
    }

    /// Number of transforms in use (removed ones are not counted).
    fn used_count(&self) -> usize {
        self.data.used_count()
    }

    fn capacity(&self) -> usize {
        self.data.max_node_count
    }

    /// True when ``add_node_transform`` has no slot left. Only a pack that is not
    /// growable gets full.
    fn is_full(&self) -> bool {
        self.data.is_full()
    }

    /// Free the transform of a removed node; the next ``add_node_transform`` may reuse
    /// its id. Returns False when ``idx`` is not a transform in use.
    fn remove_node_transform(&mut self, idx: usize) -> bool {
        self.data.remove_node_transform(idx)
    }
    fn add_node_transform(&mut self, py: Python, value: Py<PyAny>) -> PyResult<usize> {
        if self.data.is_full() {
            return Err(PyRuntimeError::new_err(format!(
                "the transform buffer is full ({} nodes): create it with a larger size, or let it grow (growable=True)",
                self.data.max_node_count
            )));
        }
        let m4 = convert_pymat4(py, &value);
        Ok(self.data.add_node_transform(m4))
    }
    fn set_node_transform(&mut self, py: Python, idx: usize, value: Py<PyAny>) {
        let m4 = convert_pymat4(py, &value);
        self.data.set_node_transform(idx, m4);
    }

    fn get_node_transform(&self, py: Python, idx: usize) -> Py<PyTuple> {
        let t = PyTuple::new(py, self.data.get_node_transform(idx).as_slice()).unwrap();
        t.into()
    }

    fn set_view_matrix_glm(&mut self, py: Python, value_glm: Py<PyAny>) {
        self.data.view_matrix_2d = convert_pymat4(py, &value_glm)
    }
    fn get_view_matrix(&self, py: Python) -> Py<PyAny> {
        mat4_to_pyglm(py, self.data.view_matrix_2d).into()
    }

    fn set_view_matrix_3d(&mut self, py: Python, value: Py<PyAny>) {
        self.data.view_matrix_3d = convert_pymat4(py, &value)
    }
    fn get_view_matrix_3d(&self, py: Python) -> Py<PyAny> {
        mat4_to_slicelist(py, self.data.view_matrix_2d)
    }

    /// set the projection matrix
    fn set_projection_matrix(&mut self, py: Python, value: Py<PyAny>) {
        self.data.projection_matrix_3d = convert_pymat4(py, &value)
    }
    /// get the projection matrix
    fn get_projection_matrix(&self, py: Python) -> Py<PyAny> {
        mat4_to_slicelist(py, self.data.projection_matrix_3d)
    }
}
