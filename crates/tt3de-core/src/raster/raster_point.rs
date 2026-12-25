use nalgebra_glm::{vec2, Vec3};

use super::{
    primitivbuffer::{PointInfo, PrimitivReferences},
    set_pixel_double_weights, FragmentSink,
};

pub fn raster_point_info<S: FragmentSink>(
    drawing_buffer: &mut S,
    prim_ref: &PrimitivReferences,
    point: &PointInfo<f32>,
) {
    if point.row >= drawing_buffer.row_count() || point.col >= drawing_buffer.col_count() {
        return;
    }
    set_pixel_double_weights(
        prim_ref,
        drawing_buffer,
        point.depth(),
        Vec3::new(0.0, 0.0, 1.0),
        point.col,
        point.row,
        1.0,
        0.0,
        0.5,
        0.5,
        vec2(0.5, 0.5),
    )
}
