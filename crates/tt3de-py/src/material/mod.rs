use crate::{material::materials_py::*, utils::convert_tuple_rgba};
use nalgebra_glm::{Vec2, Vec3, Vec4};
use pyo3::{
    exceptions::{PyKeyError, PyTypeError, PyValueError},
    prelude::*,
    types::{PyBool, PyDict, PyFloat, PyInt, PyTuple},
};
use tt3de_core::material::{
    materials::Material,
    shader_material::{ShaderMaterial, UniformError, UniformValue},
    MaterialBuffer,
};
use tt3de_core::ttsl::ir::IrTy;
pub mod materials_py;

#[pyclass]
pub struct MaterialBufferPy {
    pub content: MaterialBuffer,
}

fn uniform_type_name(ty: IrTy) -> &'static str {
    match ty {
        IrTy::Bool => "bool",
        IrTy::I32 => "int",
        IrTy::F32 => "float",
        IrTy::V2 => "vec2",
        IrTy::V3 => "vec3",
        IrTy::V4 => "vec4",
    }
}

/// A Python bool, int, float, or a sequence of 2, 3 or 4 floats (``glm.vec*``, tuple, list).
fn uniform_value_from_py(value: &Bound<'_, PyAny>) -> PyResult<UniformValue> {
    // bool first: a Python bool is also an int
    if value.is_instance_of::<PyBool>() {
        return Ok(UniformValue::Bool(value.extract()?));
    }
    if value.is_instance_of::<PyInt>() {
        return Ok(UniformValue::I32(value.extract()?));
    }
    if value.is_instance_of::<PyFloat>() {
        return Ok(UniformValue::F32(value.extract()?));
    }
    let bad = || {
        PyTypeError::new_err(
            "a uniform value must be a bool, an int, a float, or 2 to 4 floats (glm.vec2, glm.vec3, glm.vec4, tuple or list)",
        )
    };
    let len = value.len().map_err(|_| bad())?;
    let mut items = [0.0f32; 4];
    if !(2..=4).contains(&len) {
        return Err(bad());
    }
    for (i, item) in items.iter_mut().enumerate().take(len) {
        *item = value.get_item(i)?.extract().map_err(|_| bad())?;
    }
    Ok(match len {
        2 => UniformValue::V2(Vec2::new(items[0], items[1])),
        3 => UniformValue::V3(Vec3::new(items[0], items[1], items[2])),
        _ => UniformValue::V4(Vec4::new(items[0], items[1], items[2], items[3])),
    })
}

fn set_named_uniform(shader: &mut ShaderMaterial, name: &str, value: UniformValue) -> PyResult<()> {
    shader.set_uniform(name, value).map_err(|err| match err {
        UniformError::Unknown(_) => {
            let mut names: Vec<&str> = shader.uniforms.keys().map(String::as_str).collect();
            names.sort_unstable();
            PyKeyError::new_err(format!("{err}; it has: {}", names.join(", ")))
        }
        UniformError::TypeMismatch {
            name,
            expected,
            got,
        } => PyTypeError::new_err(format!(
            "uniform '{name}' is declared as {}, got a {} value",
            uniform_type_name(expected),
            uniform_type_name(got)
        )),
    })
}

/// Number of elements of the uniform array ``name`` (its elements are the uniforms
/// ``name[0]``, ``name[1]``, ...); 0 when it is not an array.
fn uniform_array_len(shader: &ShaderMaterial, name: &str) -> usize {
    (0..)
        .take_while(|index| shader.uniforms.contains_key(&format!("{name}[{index}]")))
        .count()
}

impl MaterialBufferPy {
    /// Error for an `add_*` call on a fixed buffer that is full.
    fn check_room(&self) -> PyResult<()> {
        if self.content.is_full() {
            return Err(PyValueError::new_err(format!(
                "the material buffer is full ({} materials): create it with a larger size, or let it grow (growable=True)",
                self.content.max_size
            )));
        }
        Ok(())
    }

    fn shader(&self, material_idx: usize) -> PyResult<&ShaderMaterial> {
        if material_idx >= self.content.current_size {
            return Err(PyValueError::new_err("material_idx out of range"));
        }
        match &self.content.mats[material_idx] {
            Material::Shader(shader) => Ok(shader),
            _ => Err(PyValueError::new_err(
                "material at material_idx is not a Shader material",
            )),
        }
    }

    fn shader_mut(&mut self, material_idx: usize) -> PyResult<&mut ShaderMaterial> {
        if material_idx >= self.content.current_size {
            return Err(PyValueError::new_err("material_idx out of range"));
        }
        match &mut self.content.mats[material_idx] {
            Material::Shader(shader) => Ok(shader),
            _ => Err(PyValueError::new_err(
                "material at material_idx is not a Shader material",
            )),
        }
    }
}

#[pymethods]
impl MaterialBufferPy {
    /// Change the value of a uniform of a shader material, by its name in the source.
    ///
    /// ``value`` is a bool, an int, a float, or a ``glm.vec2`` / ``vec3`` / ``vec4``
    /// (a tuple or list of floats works too), matching the declared type; an int is
    /// accepted for a ``float`` uniform. The new value is used from the next render,
    /// and nothing is recompiled.
    ///
    /// For a uniform array, give a list with one value per element to ``"u_points"``, or
    /// one value to ``"u_points[2]"``.
    ///
    /// Raises ``KeyError`` for a name the shader does not declare, ``TypeError`` for a
    /// value of the wrong type, ``ValueError`` when the material is not a shader or a list
    /// does not have the length of the array.
    fn set_shader_uniform(
        &mut self,
        material_idx: usize,
        name: &str,
        value: &Bound<'_, PyAny>,
    ) -> PyResult<()> {
        let shader = self.shader_mut(material_idx)?;
        let array_len = uniform_array_len(shader, name);
        if array_len == 0 {
            return set_named_uniform(shader, name, uniform_value_from_py(value)?);
        }
        let got = value.len()?;
        if got != array_len {
            return Err(PyValueError::new_err(format!(
                "uniform array '{name}' has {array_len} elements, got {got}"
            )));
        }
        let mut items = Vec::with_capacity(array_len);
        for index in 0..array_len {
            items.push(uniform_value_from_py(&value.get_item(index)?)?);
        }
        for (index, item) in items.into_iter().enumerate() {
            set_named_uniform(shader, &format!("{name}[{index}]"), item)?;
        }
        Ok(())
    }

    /// Current value of a uniform of a shader material: a bool, an int, a float, or a
    /// tuple of floats. Raises ``KeyError`` for a name the shader does not declare.
    fn get_shader_uniform(
        &self,
        py: Python<'_>,
        material_idx: usize,
        name: &str,
    ) -> PyResult<Py<PyAny>> {
        let value = self.shader(material_idx)?.get_uniform(name).ok_or_else(|| {
            PyKeyError::new_err(format!("the shader has no uniform named '{name}'"))
        })?;
        Ok(match value {
            UniformValue::Bool(v) => v.into_pyobject(py)?.to_owned().into_any().unbind(),
            UniformValue::I32(v) => v.into_pyobject(py)?.into_any().unbind(),
            UniformValue::F32(v) => v.into_pyobject(py)?.into_any().unbind(),
            UniformValue::V2(v) => (v.x, v.y).into_pyobject(py)?.into_any().unbind(),
            UniformValue::V3(v) => (v.x, v.y, v.z).into_pyobject(py)?.into_any().unbind(),
            UniformValue::V4(v) => (v.x, v.y, v.z, v.w).into_pyobject(py)?.into_any().unbind(),
        })
    }

    /// Names and types (``"bool"``, ``"int"``, ``"float"``, ``"vec2"``, ``"vec3"``,
    /// ``"vec4"``) of the inputs of a shader material: its uniforms and the ``tt_*``
    /// built-ins it was compiled with.
    fn shader_uniforms<'py>(
        &self,
        py: Python<'py>,
        material_idx: usize,
    ) -> PyResult<Bound<'py, PyDict>> {
        let dict = PyDict::new(py);
        for (name, (ty, _reg)) in self.shader(material_idx)?.uniforms.iter() {
            dict.set_item(name, uniform_type_name(*ty))?;
        }
        Ok(dict)
    }

    /// A buffer with room for ``max_size`` materials. It grows when it is full, unless
    /// ``growable`` is False: the ``add_*`` methods then raise ``ValueError``.
    #[new]
    #[pyo3(signature = (max_size=64, growable=true))]
    fn new(max_size: usize, growable: bool) -> Self {
        let mut content = MaterialBuffer::new(max_size);
        content.set_growable(growable);
        MaterialBufferPy { content }
    }

    /// True when the buffer takes more room instead of getting full.
    #[getter]
    fn growable(&self) -> bool {
        self.content.is_growable()
    }

    /// Number of materials that fit before the buffer grows or gets full.
    fn capacity(&self) -> usize {
        self.content.max_size
    }

    fn add_material(&mut self, _py: Python, _mat: Bound<'_, MaterialPy>) -> usize {
        panic!("Not implemented");
    }

    fn set_material(&mut self, _py: Python, _idx: usize, _mat: Bound<'_, MaterialPy>) {
        panic!("Not implemented");
    }

    fn add_base_texture<'py>(&mut self, _py: Python<'py>, mat: &BaseTexturePy) -> PyResult<usize> {
        self.check_room()?;
        Ok(self
            .content
            .add_material(Material::BaseTexture(mat.to_native())))
    }

    fn add_static_color(&mut self, _py: Python, mat: &StaticColorPy) -> PyResult<usize> {
        self.check_room()?;
        Ok(self.content.add_material(mat.to_native()))
    }

    fn add_shader(&mut self, py: Python<'_>, mat: &Bound<'_, ShaderPy>) -> PyResult<usize> {
        self.check_room()?;
        let native = mat.borrow().build_native(py)?;
        Ok(self.content.add_material(Material::Shader(native)))
    }

    fn clear(&mut self) {
        self.content.clear()
    }
    fn count(&self) -> usize {
        self.content.current_size
    }

    fn add_textured(
        &mut self,
        _py: Python,
        albedo_texture_idx: usize,
        glyph_idx: u8,
    ) -> PyResult<usize> {
        self.check_room()?;
        Ok(self.content.add_textured(albedo_texture_idx, glyph_idx))
    }

    fn add_static(
        &mut self,
        _py: Python,
        front_rgba: &Bound<PyTuple>,
        back_rgba: &Bound<PyTuple>,
        glyph_idx: u8,
    ) -> PyResult<usize> {
        self.check_room()?;
        let fr = convert_tuple_rgba(front_rgba).unwrap();
        let bg = convert_tuple_rgba(back_rgba).unwrap();
        Ok(self.content.add_static(fr, bg, glyph_idx))
    }

    fn add_debug_depth(&mut self, _py: Python, glyph_idx: u8) -> PyResult<usize> {
        self.check_room()?;
        Ok(self.content.add_debug_depth(glyph_idx))
    }

    fn add_debug_uv(&mut self, _py: Python, glyph_idx: u8) -> PyResult<usize> {
        self.check_room()?;
        Ok(self.content.add_debug_uv(glyph_idx))
    }

    fn set_shader_time(&mut self, material_idx: usize, time_seconds: f32) -> PyResult<()> {
        if material_idx >= self.content.current_size {
            return Err(PyValueError::new_err("material_idx out of range"));
        }

        match &mut self.content.mats[material_idx] {
            Material::Shader(shader) => {
                shader.set_time_seconds(time_seconds);
                Ok(())
            }
            _ => Err(PyValueError::new_err(
                "material at material_idx is not a Shader material",
            )),
        }
    }

    fn set_shader_delta_time(&mut self, material_idx: usize, dt_seconds: f32) -> PyResult<()> {
        if material_idx >= self.content.current_size {
            return Err(PyValueError::new_err("material_idx out of range"));
        }

        match &mut self.content.mats[material_idx] {
            Material::Shader(shader) => {
                shader.set_delta_time_seconds(dt_seconds);
                Ok(())
            }
            _ => Err(PyValueError::new_err(
                "material at material_idx is not a Shader material",
            )),
        }
    }

    fn set_shader_frame(&mut self, material_idx: usize, frame: u32) -> PyResult<()> {
        if material_idx >= self.content.current_size {
            return Err(PyValueError::new_err("material_idx out of range"));
        }

        match &mut self.content.mats[material_idx] {
            Material::Shader(shader) => {
                shader.set_frame_counter(frame);
                Ok(())
            }
            _ => Err(PyValueError::new_err(
                "material at material_idx is not a Shader material",
            )),
        }
    }

    fn set_shader_resolution(
        &mut self,
        material_idx: usize,
        width_cells: f32,
        height_cells: f32,
    ) -> PyResult<()> {
        if material_idx >= self.content.current_size {
            return Err(PyValueError::new_err("material_idx out of range"));
        }

        match &mut self.content.mats[material_idx] {
            Material::Shader(shader) => {
                shader.set_resolution_cells(width_cells, height_cells);
                Ok(())
            }
            _ => Err(PyValueError::new_err(
                "material at material_idx is not a Shader material",
            )),
        }
    }

    fn set_shader_near(&mut self, material_idx: usize, near_clip_distance: f32) -> PyResult<()> {
        if material_idx >= self.content.current_size {
            return Err(PyValueError::new_err("material_idx out of range"));
        }

        match &mut self.content.mats[material_idx] {
            Material::Shader(shader) => {
                shader.set_near_clip_distance(near_clip_distance);
                Ok(())
            }
            _ => Err(PyValueError::new_err(
                "material at material_idx is not a Shader material",
            )),
        }
    }

    fn set_shader_far(&mut self, material_idx: usize, far_clip_distance: f32) -> PyResult<()> {
        if material_idx >= self.content.current_size {
            return Err(PyValueError::new_err("material_idx out of range"));
        }

        match &mut self.content.mats[material_idx] {
            Material::Shader(shader) => {
                shader.set_far_clip_distance(far_clip_distance);
                Ok(())
            }
            _ => Err(PyValueError::new_err(
                "material at material_idx is not a Shader material",
            )),
        }
    }
}
