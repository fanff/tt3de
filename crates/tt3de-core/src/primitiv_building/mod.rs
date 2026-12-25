use nalgebra_glm::{vec3, vec4, Number, Vec3, Vec4};
use primitivbuffer::PrimitiveBuffer;

use crate::{
    drawbuffer::drawbuffer::DrawBuffer,
    geombuffer::GeometryBuffer,
    primitiv_building::triangle_3d::polygon3d_as_primitive_triangles,
    primitivbuffer::*,
    raster::vertex::Vertex,
    vertexbuffer::{
        transform_pack::TransformPack,
        uv_buffer::UVBuffer,
        vertex_buffer::{TriangleBuffer, VertexBuffer},
    },
};

pub mod line_clipping_2d;
pub mod tomato_triangle_clipping;
pub mod triangle_clipping;
use line_clipping_2d::*;
pub mod point_clipping;
use point_clipping::*;

pub mod line_clipping;
use line_clipping::*;

pub mod triangle_3d;

fn perspective_divide(v: &Vec4) -> Vec3 {
    Vec3::new(v.x / v.w, v.y / v.w, v.z / v.w)
}

fn perspective_divide_v4_v4(v: &Vec4) -> Vec4 {
    Vec4::new(v.x / v.w, v.y / v.w, v.z / v.w, 1.0 / v.w)
}

fn perspective_divide_triplet(va: &Vec4, vb: &Vec4, vc: &Vec4) -> (Vec4, Vec4, Vec4) {
    let wa_inv = 1.0 / va.w;
    let wb_inv = 1.0 / vb.w;
    let wc_inv = 1.0 / vc.w;
    (
        Vec4::new(va.x * wa_inv, va.y * wa_inv, va.z * wa_inv, wa_inv),
        Vec4::new(vb.x * wb_inv, vb.y * wb_inv, vb.z * wb_inv, wb_inv),
        Vec4::new(vc.x * wc_inv, vc.y * wc_inv, vc.z * wc_inv, wc_inv),
    )
}

/// `false` when a filled 2D shape with these corners cannot cover a cell of the view: all
/// the corners are beyond the same border, or a coordinate is not finite.
fn may_cover_view(corners: &[&Vec4]) -> bool {
    corners.iter().all(|c| c.x.is_finite() && c.y.is_finite())
        && corners.iter().any(|c| c.x >= -c.w)
        && corners.iter().any(|c| c.x <= c.w)
        && corners.iter().any(|c| c.y >= -c.w)
        && corners.iter().any(|c| c.y <= c.w)
}

pub fn build_primitives<const PIXCOUNT: usize, DEPTHACC: Number>(
    geombuffer: &GeometryBuffer,
    vertex_buffer_3d: &mut VertexBuffer<Vec4>,
    vertex_buffer_2d: &mut VertexBuffer<Vec4>,
    triangle_buffer: &TriangleBuffer,
    transform_pack: &TransformPack,
    uv_array_input: &UVBuffer<f32>,
    drawbuffer: &DrawBuffer<PIXCOUNT, DEPTHACC>,
    primitivbuffer: &mut PrimitiveBuffer,
) {
    for geometry_id in 1..geombuffer.current_size {
        let geom_element = geombuffer.content.get(geometry_id).unwrap();
        match geom_element {
            // slot of a removed geometry
            crate::geombuffer::GeomElement::Empty => {}
            crate::geombuffer::GeomElement::Rect2D(p) => {
                let model_matrix = transform_pack.get_node_transform(p.geom_ref.node_id);
                let view_matrix = &transform_pack.view_matrix_2d;

                vertex_buffer_2d.apply_mv(
                    &(view_matrix * model_matrix),
                    p.point_start,
                    p.point_start + p.point_count,
                );

                // get the two points that make the rectangle
                let top_left = vertex_buffer_2d.get_calculated(p.point_start);
                let bottom_right = vertex_buffer_2d.get_calculated(p.point_start + 1);
                // get the uv coordinates
                let (uv_start, uv_end, _uv) = uv_array_input.get_uv(p.uv_idx);

                if may_cover_view(&[top_left, bottom_right]) {
                    let mut in_screen_space_tl = drawbuffer.ndc_to_screen_edge(&top_left.xy());
                    let mut in_screen_space_br = drawbuffer.ndc_to_screen_edge(&bottom_right.xy());
                    let (mut uv_start, mut uv_end) = (*uv_start, *uv_end);
                    // The rasterizer fills from the smaller to the larger row and column.
                    // On screen the two corners can come in the other order: rows grow
                    // downwards while the y of the scene grows upwards, and the camera
                    // can flip either axis.
                    if in_screen_space_tl.x > in_screen_space_br.x {
                        std::mem::swap(&mut in_screen_space_tl.x, &mut in_screen_space_br.x);
                        std::mem::swap(&mut uv_start.x, &mut uv_end.x);
                    }
                    if in_screen_space_tl.y > in_screen_space_br.y {
                        std::mem::swap(&mut in_screen_space_tl.y, &mut in_screen_space_br.y);
                        std::mem::swap(&mut uv_start.y, &mut uv_end.y);
                    }
                    let top_left_vertex = Vertex::new(
                        Vec4::new(
                            in_screen_space_tl.x,
                            in_screen_space_tl.y,
                            top_left.z,
                            top_left.w,
                        ),
                        vec3(0.0, 0.0, 1.0),
                        uv_start,
                        Vec3::zeros(),
                    );
                    let bottom_right_vertex = Vertex::new(
                        Vec4::new(
                            in_screen_space_br.x,
                            in_screen_space_br.y,
                            bottom_right.z,
                            bottom_right.w,
                        ),
                        vec3(0.0, 0.0, 1.0),
                        uv_end,
                        Vec3::zeros(),
                    );

                    // add two triangles to make the rectangle
                    primitivbuffer.add_rect(
                        p.geom_ref.node_id,
                        geometry_id,
                        p.geom_ref.material_id,
                        top_left_vertex,
                        bottom_right_vertex,
                        p.geom_ref.transparent,
                    );
                };
            }
            crate::geombuffer::GeomElement::Points2D(p) => {
                let model_matrix = transform_pack.get_node_transform(p.geom_ref.node_id);
                let view_matrix = &transform_pack.view_matrix_2d;

                vertex_buffer_2d.apply_mv(
                    &(view_matrix * model_matrix),
                    p.point_start,
                    p.point_start + p.point_count,
                );

                for point_idx in 0..p.point_count {
                    let point_vertex_idx = p.point_start + point_idx;
                    let point_clip_space = vertex_buffer_2d.get_calculated(point_vertex_idx);
                    // clip the point to the clip frustum
                    if clip_point_to_clip_space(point_clip_space) {
                        // convert from clip to screen space
                        let screen_ccord =
                            drawbuffer.ndc_to_screen_floating_with_clamp(&point_clip_space.xy());
                        let _ = primitivbuffer.add_point(
                            p.geom_ref.node_id,
                            geometry_id,
                            p.geom_ref.material_id,
                            screen_ccord.y,
                            screen_ccord.x,
                            point_clip_space.z,
                            p.uv_idx + point_idx,
                            p.geom_ref.transparent,
                        );
                    }
                }
            }
            crate::geombuffer::GeomElement::Line2D(p) => {
                let model_matrix = transform_pack.get_node_transform(p.geom_ref.node_id);
                let view_matrix = &transform_pack.view_matrix_2d;

                vertex_buffer_2d.apply_mv(
                    &(view_matrix * model_matrix),
                    p.point_start,
                    p.point_start + p.point_count,
                );

                for segment_idx in 0..(p.point_count - 1) {
                    let point_vertex_idx = p.point_start + segment_idx;
                    let pa = vertex_buffer_2d.get_calculated(point_vertex_idx);
                    let pb = vertex_buffer_2d.get_calculated(point_vertex_idx + 1);

                    let (uva, uvb, _uvc) = uv_array_input.get_uv(p.uv_idx + segment_idx);

                    // clip the segment
                    let clipped = clip_line2d(pa, pb, uva, uvb);
                    if let Some((a_clip, b_clip, uva_clip, uvb_clip)) = clipped {
                        // convert from homogeneous coordinates to NDC

                        let point_a = drawbuffer.ndc_to_screen_floating_with_clamp(&a_clip.xy());
                        let point_b = drawbuffer.ndc_to_screen_floating_with_clamp(&b_clip.xy());
                        let pa_pos = vec4(point_a.x, point_a.y, a_clip.z, a_clip.w);
                        let pb_pos = vec4(point_b.x, point_b.y, b_clip.z, b_clip.w);

                        let normal_a = vec3(0.0, 0.0, 1.0);
                        let normal_b = vec3(0.0, 0.0, 1.0);

                        primitivbuffer.add_line(
                            p.geom_ref.node_id,
                            geometry_id,
                            p.geom_ref.material_id,
                            pa_pos,
                            normal_a,
                            uva_clip,
                            pb_pos,
                            normal_b,
                            uvb_clip,
                            p.geom_ref.transparent,
                        );
                    }
                }
            }
            crate::geombuffer::GeomElement::Point3D(p) => {
                //grab the vertex idx
                let point_vertex_idx = p.point_start;
                let (model, view) = transform_pack.model_and_view_3d(p.geom_ref.node_id);
                vertex_buffer_3d.apply_mvp(
                    &model,
                    &view,
                    &transform_pack.projection_matrix_3d,
                    point_vertex_idx,
                    point_vertex_idx + 1,
                );

                let point_clip_space = vertex_buffer_3d.get_calculated(point_vertex_idx);
                // clip the point to the clip frustum
                if clip_point_to_clip_space(point_clip_space) {
                    // perform the perspective division
                    let v = perspective_divide(point_clip_space);
                    // convert from clip to screen space
                    let screen_ccord = drawbuffer.ndc_to_screen_floating_with_clamp(&v.xy());
                    let _ = primitivbuffer.add_point(
                        p.geom_ref.node_id,
                        geometry_id,
                        p.geom_ref.material_id,
                        screen_ccord.y,
                        screen_ccord.x,
                        v.z,
                        0,
                        p.geom_ref.transparent,
                    );
                }
            }
            crate::geombuffer::GeomElement::Line3D(points) => {
                let (model, view) = transform_pack.model_and_view_3d(points.geom_ref.node_id);
                vertex_buffer_3d.apply_mvp(
                    &model,
                    &view,
                    &transform_pack.projection_matrix_3d,
                    points.point_start,
                    points.point_start + points.point_count,
                );

                for segment_idx in 0..(points.point_count - 1) {
                    let point_vertex_idx = points.point_start + segment_idx;
                    let pa = vertex_buffer_3d.get_calculated(point_vertex_idx);
                    let pb = vertex_buffer_3d.get_calculated(point_vertex_idx + 1);

                    let (uva, uvb, _uvc) = uv_array_input.get_uv(points.uv_idx + segment_idx);
                    line3d_as_primitive(
                        &pa,
                        &pb,
                        (uva, uvb, _uvc),
                        &points.geom_ref,
                        geometry_id,
                        vertex_buffer_3d,
                        uv_array_input,
                        drawbuffer,
                        primitivbuffer,
                    )
                }
            }
            crate::geombuffer::GeomElement::Polygon2D(polygon) => {
                let model_matrix = transform_pack.get_node_transform(polygon.geom_ref.node_id);
                let view_matrix = &transform_pack.view_matrix_2d;

                let p_start = polygon.p_start;
                let p_end = polygon.p_count + polygon.p_start;

                let t_start = polygon.triangle_start;
                vertex_buffer_2d.apply_mv(&(view_matrix * model_matrix), p_start, p_end);
                // for every triangle in the polygon
                for triangle_id in 0..polygon.triangle_count {
                    let (pa_idx, pb_idx, pc_idx, normal) =
                        triangle_buffer.get_triangle(t_start + triangle_id);

                    let va = vertex_buffer_2d.get_calculated(pa_idx);
                    let vb = vertex_buffer_2d.get_calculated(pb_idx);
                    let vc = vertex_buffer_2d.get_calculated(pc_idx);

                    // get the uv coordinates
                    let uvs = uv_array_input.get_uv(polygon.uv_start + triangle_id);
                    let normal_vec: Vec3 = *normal;
                    if !may_cover_view(&[va, vb, vc]) {
                        continue;
                    }

                    // Not clipped here: the rasterizer skips the cells outside of the view.
                    // The corners are rounded to the cell grid. Clipping first would create
                    // corners in the middle of an edge, and rounding those without their UV
                    // shifts the texture of the visible part.
                    let [pa, pb, pc] = [va, vb, vc].map(|v| {
                        let edge = drawbuffer.ndc_to_screen_edge(&v.xy());
                        vec4(edge.x, edge.y, v.z, v.w)
                    });

                    primitivbuffer.add_triangle(
                        polygon.geom_ref.node_id,
                        geometry_id,
                        polygon.geom_ref.material_id,
                        Vertex::new(pa, normal_vec, *uvs.0, Vec3::zeros()),
                        Vertex::new(pb, normal_vec, *uvs.1, Vec3::zeros()),
                        Vertex::new(pc, normal_vec, *uvs.2, Vec3::zeros()),
                        polygon.geom_ref.transparent,
                    );
                }
            }
            crate::geombuffer::GeomElement::Polygon3D(polygon) => polygon3d_as_primitive_triangles(
                polygon,
                geometry_id,
                transform_pack,
                vertex_buffer_3d,
                triangle_buffer,
                uv_array_input,
                drawbuffer,
                primitivbuffer,
            ),
        }
    }
}

#[cfg(test)]
mod test_2d_shapes_across_the_view_border {
    use nalgebra_glm::{vec2, vec3, vec4, Vec4};

    use super::build_primitives;
    use crate::{
        drawbuffer::drawbuffer::DrawBuffer,
        geombuffer::GeometryBuffer,
        primitivbuffer::primitivbuffer::PrimitiveBuffer,
        raster::raster_all,
        vertexbuffer::{
            transform_pack::TransformPack,
            uv_buffer::UVBuffer,
            vertex_buffer::{TriangleBuffer, VertexBuffer},
        },
    };

    const ROWS: usize = 8;
    const COLS: usize = 12;
    const FAR: f32 = 10.0;

    #[derive(Clone, Copy, Debug)]
    enum Shape {
        /// two triangles, like `TT2DUnitSquare`
        Quad,
        Rect,
    }

    /// Draws a shape from the screen position `(x0, y0)`, uv (0, 0), to `(x1, y1)`, uv (1, 1).
    fn draw(shape: Shape, (x0, y0): (f32, f32), (x1, y1): (f32, f32)) -> DrawBuffer<2, f32> {
        let mut buffer = DrawBuffer::<2, f32>::new(ROWS, COLS, FAR, false, false);
        let corner = |x: f32, y: f32| {
            let half = buffer.half_size;
            vec4(x / half.x - 1.0, y / half.y - 1.0, 0.5, 1.0)
        };
        let mut vertices = VertexBuffer::<Vec4>::with_capacity(4);
        let mut triangles = TriangleBuffer::new(2);
        let mut uvs = UVBuffer::<f32>::new(2);
        let mut transforms = TransformPack::new(1);
        let node = transforms.add_node_transform(nalgebra_glm::Mat4::identity());
        let mut geometry = GeometryBuffer::new(2);
        geometry.add_polygon2d(0, 0, 0, 0, 0, node, 0, false); // geometry 0 is never drawn
        match shape {
            Shape::Quad => {
                for (x, y) in [(x0, y0), (x1, y0), (x1, y1), (x0, y1)] {
                    vertices.add_vertex(&corner(x, y));
                }
                let normal = vec3(0.0, 0.0, 1.0);
                triangles.add_triangle(0, 1, 2, normal);
                triangles.add_triangle(2, 3, 0, normal);
                uvs.add_uv(&vec2(0.0, 0.0), &vec2(1.0, 0.0), &vec2(1.0, 1.0));
                uvs.add_uv(&vec2(1.0, 1.0), &vec2(0.0, 1.0), &vec2(0.0, 0.0));
                geometry.add_polygon2d(0, 4, 0, 0, 2, node, 0, false);
            }
            Shape::Rect => {
                vertices.add_vertex(&corner(x0, y0));
                vertices.add_vertex(&corner(x1, y1));
                uvs.add_uv(&vec2(0.0, 0.0), &vec2(1.0, 1.0), &vec2(0.0, 0.0));
                geometry.add_rect2d(0, 0, node, 0, false);
            }
        }
        let mut vertices_3d = VertexBuffer::<Vec4>::with_capacity(1);
        let mut primitives = PrimitiveBuffer::new(4);
        build_primitives(
            &geometry,
            &mut vertices_3d,
            &mut vertices,
            &triangles,
            &transforms,
            &uvs,
            &buffer,
            &mut primitives,
        );
        raster_all(&primitives, &vertices_3d, &mut buffer, None);
        buffer
    }

    /// Every cell of the view must get the uv that its place in the whole shape gives.
    fn check(shape: Shape, (x, y): (i32, i32), (w, h): (i32, i32), nudge: f32, mirror: bool) {
        let low = (x as f32 + nudge, y as f32 + nudge);
        let high = (low.0 + w as f32, low.1 + h as f32);
        let buffer = if mirror {
            draw(shape, high, low)
        } else {
            draw(shape, low, high)
        };
        // a quad samples the upper part of the cell, a rect its center
        let v_offset = match shape {
            Shape::Quad => 0.25,
            Shape::Rect => 0.5,
        };
        for row in 0..ROWS as i32 {
            for col in 0..COLS as i32 {
                let context = format!(
                    "{shape:?} {w}x{h} at ({x}, {y}) nudge {nudge} mirror {mirror}, row {row} col {col}"
                );
                let (r, c) = (row as usize, col as usize);
                let touched = buffer.get_depth(r, c, 0) < FAR;
                let inside = (x..x + w).contains(&col) && (y..y + h).contains(&row);
                assert_eq!(touched, inside, "{context}");
                if !inside {
                    continue;
                }
                let mut u = ((col - x) as f32 + 0.5) / w as f32;
                let mut v = ((row - y) as f32 + v_offset) / h as f32;
                if mirror {
                    (u, v) = (1.0 - u, 1.0 - v);
                }
                let uv = buffer.get_pix_buffer_content_at_row_col(r, c, 0).uv;
                assert!(
                    (uv.x - u).abs() < 1e-4 && (uv.y - v).abs() < 1e-4,
                    "{context}: uv ({}, {}), expected ({u}, {v})",
                    uv.x,
                    uv.y
                );
            }
        }
    }

    fn sweep(shape: Shape) {
        // the second size is larger than the view: it crosses opposite borders at once
        for (w, h, step) in [(5, 3, 1), (20, 13, 3)] {
            for y in (-h..=ROWS as i32).step_by(step) {
                for x in (-w..=COLS as i32).step_by(step) {
                    for nudge in [0.0, 0.3, -0.3] {
                        for mirror in [false, true] {
                            check(shape, (x, y), (w, h), nudge, mirror);
                        }
                    }
                }
            }
        }
    }

    #[test]
    fn quad_keeps_its_uv_across_every_border_and_corner() {
        sweep(Shape::Quad);
    }

    #[test]
    fn rect_keeps_its_uv_across_every_border_and_corner() {
        sweep(Shape::Rect);
    }

    #[test]
    fn a_shape_without_finite_corners_draws_nothing() {
        for shape in [Shape::Quad, Shape::Rect] {
            let buffer = draw(shape, (f32::NAN, 0.0), (4.0, 4.0));
            assert_eq!(buffer.get_depth(1, 1, 0), FAR);
        }
    }
}
