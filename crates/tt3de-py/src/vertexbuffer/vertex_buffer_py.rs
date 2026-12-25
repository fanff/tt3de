use nalgebra_glm::{Mat4, Vec2, Vec3, Vec4};
use pyo3::{exceptions::PyValueError, prelude::*, types::PyTuple};

use crate::{
    utils::{convert_glm_vec2, convert_glm_vec3},
    vertexbuffer::transform_pack_py::TransformPackPy,
};
use tt3de_core::vertexbuffer::{
    transform_pack::TransformPack,
    uv_buffer::UVBuffer,
    vertex_buffer::{TriangleBuffer, VertexBuffer},
};

#[pyclass]
pub struct VertexBufferPy {
    pub buffer3d: VertexBuffer<Vec4>,
    pub triangle_buffer3d: TriangleBuffer,
    pub uv_array: UVBuffer<f32>,
    pub buffer2d: VertexBuffer<Vec4>,
}
impl VertexBufferPy {
    /// Function to return the internal Buffers as tuple of mutable references
    pub fn get_internal_buffers_mut(
        &mut self,
    ) -> (
        &mut VertexBuffer<Vec4>,
        &mut UVBuffer<f32>,
        &mut VertexBuffer<Vec4>,
    ) {
        (&mut self.buffer3d, &mut self.uv_array, &mut self.buffer2d)
    }
}
/// Reserves a range in `buffer` and writes `points` in it.
fn add_vertices(
    buffer: &mut VertexBuffer<Vec4>,
    points: &[(f32, f32, f32)],
    what: &str,
) -> PyResult<usize> {
    let start = buffer.alloc(points.len()).ok_or_else(|| {
        PyValueError::new_err(format!(
            "the {what} vertex buffer is full: {} vertices do not fit ({} of {} used, {} of them free but scattered); create it with a larger size, or let it grow (growable=True)",
            points.len(),
            buffer.len(),
            buffer.capacity(),
            buffer.free_count(),
        ))
    })?;
    for (offset, &(x, y, z)) in points.iter().enumerate() {
        buffer.set_vertex(&Vec4::new(x, y, z, 1.0), start + offset);
    }
    Ok(start)
}

/// Error when a fixed UV buffer cannot take `count` more contiguous triplets.
fn check_uv_room(uv_array: &UVBuffer<f32>, count: usize) -> PyResult<()> {
    if uv_array.has_room(count) {
        return Ok(());
    }
    Err(PyValueError::new_err(format!(
        "the UV buffer is full: {count} UV triplets do not fit ({} of {} used); create it with a larger size, or let it grow (growable=True)",
        uv_array.uv_size,
        uv_array.capacity(),
    )))
}

/// Error when a fixed vertex buffer cannot take one more vertex at its end.
fn check_vertex_room(buffer: &VertexBuffer<Vec4>, what: &str) -> PyResult<()> {
    if !buffer.is_full() {
        return Ok(());
    }
    Err(PyValueError::new_err(format!(
        "the {what} vertex buffer is full ({} vertices); create it with a larger size, or let it grow (growable=True)",
        buffer.capacity(),
    )))
}

type UvTriplet = ((f32, f32), (f32, f32), (f32, f32));

#[pymethods]
impl VertexBufferPy {
    /// Add contiguous UV triplets and return the index of the first one. Released
    /// triplets are reused when a range of that size is free.
    ///
    /// Raises ``ValueError`` when the buffer is not growable and they do not fit.
    fn add_uvs(&mut self, uvs: Vec<UvTriplet>) -> PyResult<usize> {
        check_uv_room(&self.uv_array, uvs.len())?;
        let start = self.uv_array.alloc(uvs.len());
        for (offset, (a, b, c)) in uvs.iter().enumerate() {
            self.uv_array.set_uv_triplet(
                start + offset,
                &Vec2::new(a.0, a.1),
                &Vec2::new(b.0, b.1),
                &Vec2::new(c.0, c.1),
            );
        }
        Ok(start)
    }

    /// Replace UV triplets that are already in the buffer, from index ``start``: for
    /// example the ones of a quad, to show another frame of a sprite sheet. The new
    /// values are used from the next render.
    ///
    /// Raises ``ValueError`` when the range is not inside the buffer.
    fn set_uvs(&mut self, start: usize, uvs: Vec<UvTriplet>) -> PyResult<()> {
        if start + uvs.len() > self.uv_array.uv_size {
            return Err(PyValueError::new_err(format!(
                "UV triplets {start} to {} are not in the buffer: it holds {}",
                start + uvs.len(),
                self.uv_array.uv_size
            )));
        }
        for (offset, (a, b, c)) in uvs.iter().enumerate() {
            self.uv_array.set_uv_triplet(
                start + offset,
                &Vec2::new(a.0, a.1),
                &Vec2::new(b.0, b.1),
                &Vec2::new(c.0, c.1),
            );
        }
        Ok(())
    }

    /// Release ``count`` UV triplets from ``start``. Returns False, and does nothing,
    /// for a range that is out of the buffer or already released.
    fn free_uvs(&mut self, start: usize, count: usize) -> bool {
        self.uv_array.release(start, count)
    }

    /// Add contiguous 2D vertices ``(x, y, z)`` and return the index of the first one.
    /// Released vertices are reused when a range of that size is free.
    fn add_2d_vertices(&mut self, points: Vec<(f32, f32, f32)>) -> PyResult<usize> {
        add_vertices(&mut self.buffer2d, &points, "2D")
    }

    /// Release ``count`` 2D vertices from ``start``. Returns False, and does nothing,
    /// for a range that is out of the buffer or already released.
    fn free_2d_vertices(&mut self, start: usize, count: usize) -> bool {
        self.buffer2d.release(start, count)
    }

    /// Add contiguous 3D vertices ``(x, y, z)`` and return the index of the first one.
    /// Released vertices are reused when a range of that size is free.
    fn add_3d_vertices(&mut self, points: Vec<(f32, f32, f32)>) -> PyResult<usize> {
        add_vertices(&mut self.buffer3d, &points, "3D")
    }

    /// Release ``count`` 3D vertices from ``start``. Returns False, and does nothing,
    /// for a range that is out of the buffer or already released.
    fn free_3d_vertices(&mut self, start: usize, count: usize) -> bool {
        self.buffer3d.release(start, count)
    }

    /// Add contiguous triangles, each with its UV triplet and its normal.
    ///
    /// ``triangles`` holds vertex indices (2D or 3D, depending on the polygon that will
    /// use them). Returns ``(uv_start, triangle_start)``.
    fn add_triangles(
        &mut self,
        triangles: Vec<(usize, usize, usize)>,
        uvs: Vec<UvTriplet>,
        normals: Vec<(f32, f32, f32)>,
    ) -> PyResult<(usize, usize)> {
        if triangles.len() != uvs.len() || triangles.len() != normals.len() {
            return Err(PyValueError::new_err(format!(
                "add_triangles needs one UV triplet and one normal per triangle: got {} triangles, {} UV triplets, {} normals",
                triangles.len(),
                uvs.len(),
                normals.len()
            )));
        }
        // Checked first: nothing is taken when the UVs of the triangles do not fit.
        check_uv_room(&self.uv_array, uvs.len())?;
        let triangle_start = self.triangle_buffer3d.alloc(triangles.len());
        for (offset, (&(v0, v1, v2), &(nx, ny, nz))) in
            triangles.iter().zip(normals.iter()).enumerate()
        {
            self.triangle_buffer3d.set_triangle(
                triangle_start + offset,
                v0,
                v1,
                v2,
                Vec3::new(nx, ny, nz),
            );
        }
        Ok((self.add_uvs(uvs)?, triangle_start))
    }

    /// Release ``count`` triangles from ``triangle_start`` and their UV triplets from
    /// ``uv_start``, as returned by ``add_triangles``.
    fn free_triangles(&mut self, uv_start: usize, triangle_start: usize, count: usize) -> bool {
        let triangles = self.triangle_buffer3d.release(triangle_start, count);
        let uvs = self.uv_array.release(uv_start, count);
        triangles && uvs
    }

    fn get_triangle_count(&self) -> usize {
        self.triangle_buffer3d.len()
    }

    /// Buffers with room for ``buffer3d_size`` 3D vertices, ``uv_array_size`` UV triplets
    /// and ``buffer2d_size`` 2D vertices. They grow when they are full, unless
    /// ``growable`` is False: the ``add_*`` methods then raise ``ValueError``. A triangle
    /// takes one UV triplet, so the size of the UV buffer limits the triangles as well.
    #[new]
    #[pyo3(signature = (buffer3d_size, uv_array_size, buffer2d_size, growable=true))]
    fn new(
        buffer3d_size: usize,
        uv_array_size: usize,
        buffer2d_size: usize,
        growable: bool,
    ) -> VertexBufferPy {
        let mut buffer3d = VertexBuffer::with_capacity(buffer3d_size);
        let mut uv_array = UVBuffer::new(uv_array_size);
        let mut buffer2d = VertexBuffer::with_capacity(buffer2d_size);
        buffer3d.set_growable(growable);
        uv_array.set_growable(growable);
        buffer2d.set_growable(growable);
        VertexBufferPy {
            buffer3d,
            uv_array,
            buffer2d,
            triangle_buffer3d: TriangleBuffer::new(buffer3d_size / 3),
        }
    }

    /// True when the buffers take more room instead of getting full.
    #[getter]
    fn growable(&self) -> bool {
        self.buffer3d.is_growable()
    }

    fn add_uv(
        &mut self,
        py: Python,
        uva: Py<PyAny>,
        uvb: Py<PyAny>,
        uvc: Py<PyAny>,
    ) -> PyResult<usize> {
        check_uv_room(&self.uv_array, 1)?;
        let va: Vec2 = convert_glm_vec2(py, uva);
        let vb: Vec2 = convert_glm_vec2(py, uvb);
        let vc: Vec2 = convert_glm_vec2(py, uvc);
        Ok(self.uv_array.add_uv(&va, &vb, &vc))
    }

    /// Number of UV triplets the buffer was created for: the limit of a buffer that is
    /// not growable.
    fn get_uv_capacity(&self) -> usize {
        self.uv_array.capacity()
    }
    fn get_uv_size(&self, _py: Python) -> usize {
        self.uv_array.uv_size
    }

    fn get_uv(&self, py: Python, index: usize) -> Py<PyTuple> {
        let (ra, rb, rc) = self.uv_array.get_uv(index);

        let ta = PyTuple::new(py, [ra.x, ra.y]).unwrap();
        let tb = PyTuple::new(py, [rb.x, rb.y]).unwrap();
        let tc = PyTuple::new(py, [rc.x, rc.y]).unwrap();

        let tt = PyTuple::new(py, [ta, tb, tc]).unwrap();
        tt.into()
    }

    fn get_uv_max_content(&self, _py: Python) -> usize {
        self.uv_array.uv_array.capacity()
    }
    // 2d section
    fn add_2d_vertex(&mut self, x: f32, y: f32, z: f32) -> PyResult<usize> {
        check_vertex_room(&self.buffer2d, "2D")?;
        let ve = Vec4::new(x, y, z, 1.0);
        Ok(self.buffer2d.add_vertex(&ve))
    }
    fn get_2d_vertex_tuple(&self, py: Python, idx: usize) -> Py<PyTuple> {
        let result = self.buffer2d.get_vertex(idx);
        let t = PyTuple::new(py, [result.x, result.y, result.z, result.w]).unwrap();
        t.into()
    }
    fn get_2d_calculated_tuple(&self, py: Python, idx: usize) -> Py<PyTuple> {
        let result = self.buffer2d.get_calculated(idx);
        let t = PyTuple::new(py, [result.x, result.y, result.z, result.w]);
        t.unwrap().into()
    }
    fn get_2d_len(&self, _py: Python) -> usize {
        self.buffer2d.len()
    }
    fn get_2d_capacity(&self, _py: Python) -> usize {
        self.buffer2d.capacity()
    }
    fn apply_2d_mv(
        &mut self,
        py: Python,
        t: Py<TransformPackPy>,
        node_id: usize,
        start: usize,
        end: usize,
    ) {
        // Step 1: Borrow the TransformPackPy object using Bound stuff (magic!)
        let thething: &Bound<TransformPackPy> = t.bind(py);

        // Step 2: Access the `data` attribute safely  (magic!)
        let inner_data: &TransformPack = &thething.borrow().data;
        let mv = inner_data.get_node_transform(node_id) * &inner_data.view_matrix_2d;
        self.buffer2d.apply_mv(&mv, start, end)
    }

    // 3d section
    fn get_3d_capacity(&self, _py: Python) -> usize {
        self.buffer3d.capacity()
    }
    fn get_3d_len(&self, _py: Python) -> usize {
        self.buffer3d.len()
    }

    fn add_3d_vertex(&mut self, x: f32, y: f32, z: f32) -> PyResult<usize> {
        check_vertex_room(&self.buffer3d, "3D")?;
        let ve = Vec4::new(x, y, z, 1.0);
        Ok(self.buffer3d.add_vertex(&ve))
    }

    fn add_3d_triangle(
        &mut self,
        py: Python,
        v0: usize,
        v1: usize,
        v2: usize,
        uva: Py<PyAny>,
        uvb: Py<PyAny>,
        uvc: Py<PyAny>,
        normal: Py<PyAny>,
    ) -> PyResult<(usize, usize)> {
        check_uv_room(&self.uv_array, 1)?;
        let va: Vec2 = convert_glm_vec2(py, uva);
        let vb: Vec2 = convert_glm_vec2(py, uvb);
        let vc: Vec2 = convert_glm_vec2(py, uvc);

        let normal_vec: Vec3 = convert_glm_vec3(py, normal);
        let uv_index = self.uv_array.add_uv(&va, &vb, &vc);
        let triangle_index = self.triangle_buffer3d.add_triangle(v0, v1, v2, normal_vec);
        Ok((uv_index, triangle_index))
    }

    fn get_3d_vertex_tuple(&self, py: Python, idx: usize) -> Py<PyTuple> {
        let result = self.buffer3d.get_vertex(idx);
        let t = PyTuple::new(py, [result.x, result.y, result.z, result.w]).unwrap();
        t.into()
    }

    fn get_3d_calculated_tuple(&self, py: Python, idx: usize) -> Py<PyTuple> {
        let result = self.buffer3d.get_calculated(idx);
        let t = PyTuple::new(py, [result.x, result.y, result.z, result.w]);
        t.unwrap().into()
    }

    fn apply_mv(
        &mut self,
        py: Python,
        t: Py<TransformPackPy>,
        node_id: usize,
        start: usize,
        end: usize,
    ) {
        // Step 1: Borrow the TransformPackPy object using Bound stuff (magic!)
        let thething: &Bound<TransformPackPy> = t.bind(py);

        // Step 2: Access the `data` attribute safely  (magic!)
        let inner_data: &TransformPack = &thething.borrow().data;
        let mv = inner_data.get_node_transform(node_id) * &inner_data.view_matrix_3d;
        self.buffer3d.apply_mv(&mv, start, end)
    }

    pub fn apply_mvp(
        &mut self,
        py: Python,
        t: Py<TransformPackPy>,
        node_id: usize,
        start: usize,
        end: usize,
    ) {
        let thething: &Bound<TransformPackPy> = t.bind(py);
        let inner_data: &TransformPack = &thething.borrow().data;
        let model_matrix: &Mat4 = inner_data.get_node_transform(node_id);
        let view_matrix: &Mat4 = &inner_data.view_matrix_3d;
        let projection_matrix: &Mat4 = &inner_data.projection_matrix_3d;
        self.buffer3d
            .apply_mvp(model_matrix, view_matrix, projection_matrix, start, end)
    }
}
