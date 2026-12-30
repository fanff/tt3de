use crate::{
    drawbuffer::DrawingBufferPy, lightbuffer::LightBufferPy, material::MaterialBufferPy,
    primitivbuffer::PrimitiveBufferPy, texturebuffer::TextureBufferPy,
    vertexbuffer::VertexBufferPy,
};
use pyo3::{exceptions::PyValueError, pyfunction, PyRefMut, PyResult, Python};
use tt3de_core::lightbuffer::{bind_frame_lights, LightBuffer};
use tt3de_core::raster::{raster_all, raster_all_cutout, CutoutShading, PassTag};

/// Rasterize the primitives of a pass (``"opaque"``, the default, or ``"transparent"``)
/// in the drawing buffer.
///
/// With ``material_buffer`` and ``texture_buffer``, the cutout materials are taken into
/// account: a cell such a material leaves empty is dropped, and what is behind stays
/// visible. Give ``light_buffer`` too when the cutout shaders read lights. Without the
/// two buffers every material is drawn as a full shape.
#[pyfunction]
#[pyo3(signature = (pb, vbuffpy, db, pass_filter=None, material_buffer=None, texture_buffer=None, light_buffer=None))]
pub fn raster_all_py(
    _py: Python,
    pb: &PrimitiveBufferPy,
    vbuffpy: &VertexBufferPy,
    mut db: PyRefMut<'_, DrawingBufferPy>,
    pass_filter: Option<&str>,
    material_buffer: Option<&MaterialBufferPy>,
    texture_buffer: Option<&TextureBufferPy>,
    light_buffer: Option<&LightBufferPy>,
) -> PyResult<()> {
    let primitivbuffer = &pb.content;
    let db: &mut DrawingBufferPy = &mut db;

    let pass = match pass_filter {
        Some("transparent") => PassTag::Transparent,
        _ => PassTag::Opaque,
    };
    let (materials, textures) = match (material_buffer, texture_buffer) {
        (Some(materials), Some(textures)) => (materials, textures),
        (None, None) => {
            let target = match pass {
                PassTag::Transparent => &mut db.transparent_db,
                PassTag::Opaque => &mut db.opaque_db,
            };
            raster_all(primitivbuffer, &vbuffpy.buffer3d, target, Some(pass));
            return Ok(());
        }
        _ => {
            return Err(PyValueError::new_err(
                "material_buffer and texture_buffer must be given together",
            ))
        }
    };

    let empty = LightBuffer::new();
    let lights = light_buffer.map(|b| &b.data).unwrap_or(&empty);
    let _lights = bind_frame_lights(lights);
    // The previous frame belongs to the opaque buffer, which the opaque pass writes: it
    // is taken out for the time of the pass.
    let previous_frame = db.opaque_db.take_previous_canvas();
    let shading = CutoutShading {
        materials: &materials.content,
        textures: &textures.data,
        uvs: &vbuffpy.uv_array,
        previous_frame: previous_frame.as_deref(),
    };
    let target = match pass {
        PassTag::Transparent => &mut db.transparent_db,
        PassTag::Opaque => &mut db.opaque_db,
    };
    raster_all_cutout(
        primitivbuffer,
        &vbuffpy.buffer3d,
        target,
        Some(pass),
        &shading,
    );
    db.opaque_db.restore_previous_canvas(previous_frame);
    Ok(())
}
