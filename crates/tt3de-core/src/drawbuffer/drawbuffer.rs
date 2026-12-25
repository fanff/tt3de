use nalgebra_glm::clamp_vec;
use nalgebra_glm::floor;
use nalgebra_glm::max;
use nalgebra_glm::round;
use nalgebra_glm::vec2;
use nalgebra_glm::Number;
use nalgebra_glm::TVec2;
use nalgebra_glm::Vec2;
use nalgebra_glm::Vec3;
use nalgebra_glm::Vec4;

use super::super::texturebuffer::texture_buffer::TextureBuffer;
use super::blend::{blend_front, BlendMode, GlyphPolicy};
use super::glyphset::{find_glyph_index, SPACE};
use super::previous_frame::bind_previous_frame;
use crate::material::MaterialBuffer;
use crate::material::{
    apply_material, bump_material_apply_generation_for_pass, set_material_pass_resolution,
};
use crate::primitivbuffer::primitivbuffer::PrimitiveBuffer;
use crate::texturebuffer::RGBA;
use crate::vertexbuffer::uv_buffer::UVBuffer;

/// Twice the signed area of triangle `(a,b,c)` in the plane with **X = column**, **Y = row**
/// (same axes as vertex `pos.x` / `pos.y` during rasterization).
///
/// Positive ⇒ walking `a → b → c` is **counter-clockwise** in standard math with **Y increasing downward**
/// (typical image / row index coordinates).
#[inline]
pub fn oriented_area_2d_xy(ax: f32, ay: f32, bx: f32, by: f32, cx: f32, cy: f32) -> f32 {
    (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
}

/// Winding rule for [`PixInfo::front_facing`] on **triangles**: `true` iff
/// [`oriented_area_2d_xy`] for `(pa,pb,pc)` in **submission order**, using projected
/// screen positions, is strictly positive.
///
/// Vertex positions must already be in the same space as the rasterizer (`pos.x`, `pos.y`
/// after [`DrawBuffer::ndc_to_screen_floating`]). Because that mapping applies
/// [`DrawBuffer::scale`] from flip flags, this handedness **tracks buffer flip_x / flip_y**
/// without an extra special case.
#[inline]
pub fn triangle_front_facing_submission_order_xy(
    ax: f32,
    ay: f32,
    bx: f32,
    by: f32,
    cx: f32,
    cy: f32,
) -> bool {
    oriented_area_2d_xy(ax, ay, bx, by, cx, cy) > 0.0
}

/// Represents information about a pixel with variable accuracy.
///
/// # Type Parameters
///
/// - `T`: A scalar type that implements the `nalgebra_glm::Scalar` trait. This allows the vectors to have variable precision.
///
/// # Fields
///
/// - `uv`: A 2D vector representing the primary texture coordinates of the pixel.
/// - `uv_1`: A 2D vector representing secondary texture coordinates of the pixel
/// - `material_id`: An identifier for the material, typically used to reference a material in a materials database or array.
/// - `primitive_id`: An identifier for the primitive (e.g., a geometric primitive like a triangle or sphere).
/// - `node_id`: An identifier for the node, possibly in a scene graph or spatial partitioning structure.
/// - `geometry_id`: An identifier for the geometry, which could refer to a specific geometric object or model.
/// - `frag_pos`: Cell-center position in normalized device coordinates [-1, 1] (see [`DrawBuffer::cell_center_to_ndc`]).
/// - `frag_coord`: Cell of the pixel as `(column, row)`, row 0 at the top (TTSL ``tt_FragCoord``).
/// - `view_pos`: Interpolated fragment position in **view (eye) space** (Cartesian `vec3`); see TTSL ``tt_ViewPos``.
/// - `front_facing`: Per-cell flag from rasterization; triangles use winding in projected screen space
///   (see [`triangle_front_facing_submission_order`]). Non-triangle paths use an engine-defined
///   deterministic default (`true`).
/// - `line_coord`: Parametric coordinate in \[0, 1\] along a rasterized line segment (TTSL ``tt_LineCoord``);
///   ``0.0`` when the primitive is not a line or the engine does not define an interpolation.
/// - `point_coord`: Coordinates within a rasterized point sprite (TTSL ``tt_PointCoord``), typically in \[0, 1\];
///   ``(0, 0)`` when the primitive is not a point or the engine does not define coordinates.
#[derive(Clone, Copy, Debug)]
pub struct PixInfo<InfoAccuracy: nalgebra_glm::Number> {
    pub uv: TVec2<InfoAccuracy>,
    pub uv_1: TVec2<InfoAccuracy>,
    pub frag_pos: Vec2,
    pub frag_coord: Vec2,
    pub normal: Vec3,
    pub view_pos: Vec3,
    pub front_facing: bool,
    pub line_coord: f32,
    pub point_coord: Vec2,
    pub material_id: usize,
    pub primitive_id: usize,
    pub node_id: usize,
    pub geometry_id: usize,
}

impl<T: nalgebra_glm::Number> Default for PixInfo<T> {
    fn default() -> Self {
        Self::new()
    }
}

impl<T: nalgebra_glm::Number> PixInfo<T> {
    pub fn new() -> Self {
        PixInfo {
            uv: TVec2::zeros(),
            uv_1: TVec2::zeros(),
            frag_pos: Vec2::zeros(),
            frag_coord: Vec2::zeros(),
            normal: Vec3::new(0.0, 0.0, 1.0),
            view_pos: Vec3::zeros(),
            front_facing: true,
            line_coord: 0.0,
            point_coord: Vec2::zeros(),
            material_id: 0,
            primitive_id: 0,
            node_id: 0,
            geometry_id: 0,
        }
    }
    fn clear(&mut self) {
        self.material_id = 0;
        self.primitive_id = 0;
        self.node_id = 0;
        self.geometry_id = 0;
        self.front_facing = true;
        self.line_coord = 0.0;
        self.point_coord = Vec2::zeros();
    }
    pub fn set_uv(&mut self, uv: TVec2<T>) {
        self.uv = uv;
    }
    pub fn set_uv_1(&mut self, uv: TVec2<T>) {
        self.uv_1 = uv;
    }
}

#[derive(Clone, Copy, PartialEq, Debug)]
pub struct Color {
    pub r: u8,
    pub g: u8,
    pub b: u8,
    pub a: u8,
}

impl Color {
    pub fn new(r: u8, g: u8, b: u8, a: u8) -> Self {
        Color { r, g, b, a }
    }

    pub fn new_opaque_from_vec3(color_vec: &Vec3) -> Self {
        let w = max(&floor(&(color_vec * 256.0)), 0.0);
        Color::new(w.x as u8, w.y as u8, w.z as u8, 255)
    }

    pub fn new_from_vec4(color_vec: &Vec4) -> Self {
        let w = max(&floor(&(color_vec * 256.0)), 0.0);
        Color::new(w.x as u8, w.y as u8, w.z as u8, w.w as u8)
    }

    pub fn new_opaque_from_vec2(color_vec: &Vec2) -> Self {
        let w = max(&floor(&(color_vec * 256.0)), 0.0);
        Color::new(w.x as u8, w.y as u8, 0, 255)
    }

    pub fn copy_from(&mut self, rgba: &RGBA) {
        self.r = rgba.r;
        self.g = rgba.g;
        self.b = rgba.b;
        self.a = rgba.a;
    }
}

#[cfg(test)]
mod test_drawbuffer_color {
    use super::*;
    #[test]
    pub fn test_new_color() {
        let color = Color::new(255, 0, 0, 255);
        assert_eq!(color.r, 255);
        assert_eq!(color.g, 0);
        assert_eq!(color.b, 0);
        assert_eq!(color.a, 255);
    }
    #[test]
    pub fn test_new_opaque_from_vec3() {
        let color = Color::new_opaque_from_vec3(&Vec3::new(1.0, 0.0, 0.0));
        assert_eq!(color.r, 255);
        assert_eq!(color.g, 0);
        assert_eq!(color.b, 0);
        assert_eq!(color.a, 255);
    }
    #[test]
    pub fn test_copy_from() {
        let mut color: Color = Color::new(0, 0, 0, 0);
        color.copy_from(&RGBA::new(255, 0, 0, 255));
        assert_eq!(color.r, 255);
        assert_eq!(color.g, 0);
        assert_eq!(color.b, 0);
        assert_eq!(color.a, 255);
    }
}

#[cfg(test)]
mod test_frag_pos_ndc {
    use super::*;

    #[test]
    fn cell_center_ndc_matches_inverse_of_ndc_to_screen() {
        let db = DrawBuffer::<2, f32>::new(10, 20, 1.0, false, false);
        for col in [0usize, 5, 9] {
            for row in [0usize, 10, 19] {
                let ndc = db.cell_center_to_ndc(col, row);
                let back = db.ndc_to_screen_floating(&ndc);
                assert!((back.x - (col as f32 + 0.5)).abs() < 1e-4);
                assert!((back.y - (row as f32 + 0.5)).abs() < 1e-4);
            }
        }
    }

    #[test]
    fn set_depth_content_sets_pix_frag_pos_ndc() {
        let mut db = DrawBuffer::<1, f32>::new(4, 4, 9999.0, false, false);
        db.set_depth_content(
            1,
            2,
            0.5,
            Vec3::new(0.0, 0.0, 1.0),
            Vec3::zeros(),
            vec2(0.0, 0.0),
            vec2(0.0, 0.0),
            0,
            0,
            0,
            0,
            true,
            0.0,
            vec2(0.0, 0.0),
        );
        let p = db.get_pix_buffer_content_at_row_col(1, 2, 0);
        let expected = db.cell_center_to_ndc(2, 1);
        // tt_FragCoord: (column, row)
        assert_eq!(p.frag_coord, vec2(2.0, 1.0));
        assert!((p.frag_pos.x - expected.x).abs() < 1e-4);
        assert!((p.frag_pos.y - expected.y).abs() < 1e-4);
    }
}

#[cfg(test)]
mod test_front_facing_winding {
    //! Documents the engine winding convention for [`super::triangle_front_facing_submission_order_xy`]:
    //! submission-order winding in **screen space** (after [`super::DrawBuffer::ndc_to_screen_floating`])
    //! matches NDC winding up to the sign of `scale.x * scale.y` from flip flags.

    use nalgebra_glm::vec2;

    use super::{oriented_area_2d_xy, triangle_front_facing_submission_order_xy, DrawBuffer};

    /// CCW triangle in NDC when **Y increases upward** (standard math view of clip XY).
    fn ndc_ccw_triangle() -> [(f32, f32); 3] {
        [(-0.5, -0.5), (0.5, -0.5), (0.0, 0.5)]
    }

    #[test]
    fn ndc_ccw_has_positive_xy_area_in_ndc_plane() {
        let [(ax, ay), (bx, by), (cx, cy)] = ndc_ccw_triangle();
        let ndc_cross = oriented_area_2d_xy(ax, ay, bx, by, cx, cy);
        assert!(
            ndc_cross > 0.0,
            "reference triangle must be CCW in NDC with Y-up interpretation (cross_z > 0)"
        );
    }

    #[test]
    fn screen_space_area_sign_matches_scale_x_times_scale_y_times_ndc() {
        let [(ax, ay), (bx, by), (cx, cy)] = ndc_ccw_triangle();
        let ndc_cross = oriented_area_2d_xy(ax, ay, bx, by, cx, cy);

        for (flip_x, flip_y) in [(false, false), (false, true), (true, false), (true, true)] {
            let db = DrawBuffer::<1, f32>::new(16, 16, 1.0, flip_x, flip_y);
            let sa = db.ndc_to_screen_floating(&vec2(ax, ay));
            let sb = db.ndc_to_screen_floating(&vec2(bx, by));
            let sc = db.ndc_to_screen_floating(&vec2(cx, cy));
            let screen_cross = oriented_area_2d_xy(sa.x, sa.y, sb.x, sb.y, sc.x, sc.y);
            let expected_sign = ndc_cross * db.scale.x * db.scale.y;
            assert!(
                screen_cross * expected_sign > 0.0,
                "flip_x={flip_x} flip_y={flip_y}: screen_cross={screen_cross} expected_sign={expected_sign}"
            );
            assert_eq!(
                triangle_front_facing_submission_order_xy(sa.x, sa.y, sb.x, sb.y, sc.x, sc.y),
                screen_cross > 0.0
            );
        }
    }

    #[test]
    fn flip_y_default_buffer_negates_area_sign_vs_no_flip() {
        let [(ax, ay), (bx, by), (cx, cy)] = ndc_ccw_triangle();
        let db_no = DrawBuffer::<1, f32>::new(16, 16, 1.0, false, false);
        let db_flipy = DrawBuffer::<1, f32>::new(16, 16, 1.0, false, true);
        let sa_n = db_no.ndc_to_screen_floating(&vec2(ax, ay));
        let sb_n = db_no.ndc_to_screen_floating(&vec2(bx, by));
        let sc_n = db_no.ndc_to_screen_floating(&vec2(cx, cy));
        let sa_f = db_flipy.ndc_to_screen_floating(&vec2(ax, ay));
        let sb_f = db_flipy.ndc_to_screen_floating(&vec2(bx, by));
        let sc_f = db_flipy.ndc_to_screen_floating(&vec2(cx, cy));
        let cross_no = oriented_area_2d_xy(sa_n.x, sa_n.y, sb_n.x, sb_n.y, sc_n.x, sc_n.y);
        let cross_flipy = oriented_area_2d_xy(sa_f.x, sa_f.y, sb_f.x, sb_f.y, sc_f.x, sc_f.y);
        assert!(cross_no * cross_flipy < 0.0);
        assert_ne!(
            triangle_front_facing_submission_order_xy(
                sa_n.x, sa_n.y, sb_n.x, sb_n.y, sc_n.x, sc_n.y
            ),
            triangle_front_facing_submission_order_xy(
                sa_f.x, sa_f.y, sb_f.x, sb_f.y, sc_f.x, sc_f.y
            )
        );
    }

    #[test]
    fn set_depth_content_records_front_facing_flag() {
        let mut db = DrawBuffer::<1, f32>::new(4, 4, 9.0, false, false);
        db.set_depth_content(
            0,
            1,
            0.1,
            nalgebra_glm::Vec3::new(0.0, 0.0, 1.0),
            nalgebra_glm::Vec3::zeros(),
            vec2(0.0, 0.0),
            vec2(0.0, 0.0),
            0,
            0,
            0,
            0,
            false,
            0.0,
            vec2(0.0, 0.0),
        );
        assert!(!db.get_pix_buffer_content_at_row_col(0, 1, 0).front_facing);
    }
}

#[derive(Clone, Copy)]
pub struct CanvasCell {
    pub front_color: Color,
    pub back_color: Color,
    pub glyph: u8,
}

impl CanvasCell {
    pub fn new(front_color: Color, back_color: Color, glyph: u8) -> Self {
        Self {
            front_color,
            back_color,
            glyph,
        }
    }
    pub fn default() -> Self {
        Self {
            front_color: Color::new(0, 0, 0, 0),
            back_color: Color::new(0, 0, 0, 0),
            glyph: 0,
        }
    }
    pub fn set_front(&mut self, color: Color) {
        self.front_color = color;
    }
    pub fn set_back(&mut self, color: Color) {
        self.back_color = color;
    }
    pub fn set_glyph(&mut self, glyph: u8) {
        self.glyph = glyph;
    }
}

#[derive(Clone, Copy)]
pub struct DepthBufferCell<A: Number, const L: usize> {
    pub pixinfo: [usize; L], // referencing pixel info per index
    pub depth: [A; L],
}
impl<DepthAccuracy: Number, const DEPTHLAYERCOUNT: usize> Default
    for DepthBufferCell<DepthAccuracy, DEPTHLAYERCOUNT>
{
    fn default() -> Self {
        Self::new()
    }
}

impl<DepthAccuracy: Number, const DEPTHLAYERCOUNT: usize>
    DepthBufferCell<DepthAccuracy, DEPTHLAYERCOUNT>
{
    pub fn new() -> Self {
        DepthBufferCell {
            pixinfo: [0; DEPTHLAYERCOUNT],
            depth: [DepthAccuracy::zero(); DEPTHLAYERCOUNT],
        }
    }

    pub fn get_depth(&self, layer: usize) -> DepthAccuracy {
        self.depth[layer]
    }

    fn new_set(value: DepthAccuracy) -> Self {
        DepthBufferCell {
            pixinfo: [0; DEPTHLAYERCOUNT],
            depth: [value; DEPTHLAYERCOUNT],
        }
    }
    fn clear(&mut self, value: DepthAccuracy, idx: usize) {
        for (layeridx, (d, p)) in self
            .depth
            .iter_mut()
            .zip(self.pixinfo.iter_mut())
            .enumerate()
        {
            *d = value;
            *p = idx + layeridx;
        }
    }

    fn set_init_pix_ref(&mut self, idx: usize) {
        for layer in 0..DEPTHLAYERCOUNT {
            let lol = &mut (self.pixinfo[layer]);
            *(lol) = idx + layer
        }
    }
}

pub const CANVAS_CELL_INIT: CanvasCell = CanvasCell {
    back_color: Color {
        r: 0,
        g: 0,
        b: 0,
        a: 0,
    },
    front_color: Color {
        r: 0,
        g: 0,
        b: 0,
        a: 0,
    },
    glyph: 0,
};
/// Stores the depth buffer, canvas, and pixel information for a drawing buffer.
/// Template parameters are used to specify the number of depth layers and the accuracy of the depth buffer.
pub struct DrawBuffer<const DEPTH_LAYER_COUNT: usize, DepthBufferAccuracy: Number> {
    pub depthbuffer: Box<[DepthBufferCell<DepthBufferAccuracy, DEPTH_LAYER_COUNT>]>,
    pub canvas: Box<[CanvasCell]>,
    /// Canvas of the previous frame, for the TTSL ``tt_previous*`` functions; see
    /// [`DrawBuffer::clear_canvas`]. `None` when there is none, or when no shader reads it.
    previous_canvas: Option<Box<[CanvasCell]>>,
    /// A material of the last pass reads the previous frame.
    keep_previous: bool,
    /// A material pass ran since the last [`DrawBuffer::clear_canvas`].
    shaded: bool,
    pub pixbuffer: Box<[PixInfo<f32>]>,
    pub row_count: usize,
    pub col_count: usize,
    #[allow(dead_code)]
    size: Vec2,
    pub half_size: Vec2,
    pub flip_x: bool,
    pub flip_y: bool,
    scale: Vec2,
}
fn flip_to_vec(flip_x: bool, flip_y: bool) -> Vec2 {
    let x = if flip_x { -1.0 } else { 1.0 };
    let y = if flip_y { -1.0 } else { 1.0 };
    vec2(x, y)
}

// here theL ( layer) are like.. bounded; A is accuracy of the depth buffer (f32 usually)
impl<const L: usize, DEPTHACC: Number> DrawBuffer<L, DEPTHACC> {
    pub fn new(
        row_count: usize,
        col_count: usize,
        default_depth: DEPTHACC,
        flip_x: bool,
        flip_y: bool,
    ) -> Self {
        // this store the depth for every cell, for every "layer" + and index
        let mut depthbuffer =
            vec![DepthBufferCell::new_set(default_depth); row_count * col_count].into_boxed_slice();

        // this store specific propertiees in RxCxL. The index inside the depth buffer is actually pointing into this
        // array.
        // reason is that we will often do "compare and move/swap"; by using the index I guess the swap is just "swaping u8, instead of swapping the whole struc";

        let inipix: PixInfo<f32> = PixInfo::new();
        let pixbuffer = vec![inipix; row_count * col_count * L].into_boxed_slice();

        // we init the depth buffer with the pixel info.
        // each cell has L layers of depth,
        // and the info of the layers are within "pixbuffer"
        // the pix
        for row in 0..row_count {
            for col in 0..col_count {
                let idx = row * col_count + col;

                depthbuffer[idx].set_init_pix_ref(idx * L);
            }
        }

        // this stores the actually pixel "color pair + glyph"
        let canvas = vec![CANVAS_CELL_INIT; row_count * col_count].into_boxed_slice();

        DrawBuffer {
            depthbuffer,
            canvas,
            previous_canvas: None,
            keep_previous: false,
            shaded: false,
            pixbuffer,
            col_count,
            row_count,
            size: Vec2::new(col_count as f32, row_count as f32),
            half_size: Vec2::new(col_count as f32 / 2.0, row_count as f32 / 2.0),
            flip_x: flip_x,
            flip_y: flip_y,
            scale: flip_to_vec(flip_x, flip_y),
        }
    }
    pub fn set_flip_x(&mut self, v: bool) {
        self.flip_x = v;
        self.scale = flip_to_vec(self.flip_x, self.flip_y);
    }
    pub fn set_flip_y(&mut self, v: bool) {
        self.flip_y = v;
        self.scale = flip_to_vec(self.flip_x, self.flip_y);
    }
    pub fn clear_depth(&mut self, value: DEPTHACC) {
        for (idx, depth_cell) in self.depthbuffer.iter_mut().enumerate() {
            depth_cell.clear(value, idx * L);
        }
    }
    /// Start a new frame: empty the canvas.
    ///
    /// When a shader of the finished frame reads the previous one, the finished canvas is
    /// kept as the new previous frame. The two buffers are swapped, so nothing is copied.
    /// Clearing again before the next material pass keeps the same previous frame.
    pub fn clear_canvas(&mut self) {
        if self.shaded {
            self.shaded = false;
            if self.keep_previous {
                let len = self.canvas.len();
                let mut finished = self
                    .previous_canvas
                    .take()
                    .unwrap_or_else(|| vec![CANVAS_CELL_INIT; len].into_boxed_slice());
                std::mem::swap(&mut finished, &mut self.canvas);
                self.previous_canvas = Some(finished);
            } else {
                self.previous_canvas = None;
            }
        }
        self.canvas.fill(CANVAS_CELL_INIT);
    }

    /// Canvas of the previous frame, row by row, or `None` (see [`Self::clear_canvas`]).
    pub fn previous_canvas(&self) -> Option<&[CanvasCell]> {
        self.previous_canvas.as_deref()
    }

    /// Takes the previous frame out of the buffer, so that it can be read while the buffer
    /// is written. Give it back with [`Self::restore_previous_canvas`].
    pub fn take_previous_canvas(&mut self) -> Option<Box<[CanvasCell]>> {
        self.previous_canvas.take()
    }

    /// Puts back what [`Self::take_previous_canvas`] returned.
    pub fn restore_previous_canvas(&mut self, previous: Option<Box<[CanvasCell]>>) {
        self.previous_canvas = previous;
    }

    /// Record that a material pass writes the canvas, and if the next frame needs it.
    fn begin_material_pass(&mut self, materials: &MaterialBuffer) {
        self.shaded = true;
        self.keep_previous = materials.reads_previous_frame();
    }

    pub fn clear_pixinfo(&mut self) {
        for pixinfo in self.pixbuffer.iter_mut() {
            pixinfo.clear();
        }
    }

    /// Cell-center `(col + 0.5, row + 0.5)` as normalized device coordinates [-1, 1].
    /// Inverse of [`Self::ndc_to_screen_floating`] for that convention, honoring [`Self::scale`].
    pub fn cell_center_to_ndc(&self, col: usize, row: usize) -> Vec2 {
        let screen = vec2(col as f32 + 0.5, row as f32 + 0.5);
        let h = self.half_size;
        let s = self.scale;
        vec2((screen.x / h.x - 1.0) / s.x, (screen.y / h.y - 1.0) / s.y)
    }

    /// Converts a normalized device coordinate (NDC) to a screen coordinate. (col, row)
    /// This does NOT apply clamping to the screen boundaries.
    pub fn ndc_to_screen_floating(&self, v: &Vec2) -> Vec2 {
        let mut sumoftwovec: Vec2 = v.component_mul(&self.scale) + vec2(1.0, 1.0);
        // vectorial summ and multiplication; component wise
        sumoftwovec.component_mul_assign(&self.half_size);
        sumoftwovec
    }
    /// Converts a normalized device coordinate (NDC) to the edge of a cell: the corner of
    /// a filled shape (triangle, rectangle), rounded to the cell grid.
    ///
    /// A shape that reaches the right or bottom border of the view has its corner *after*
    /// the last cell (`col_count` / `row_count`), so the rasterizer, which fills the cells
    /// whose center is inside the shape, fills that cell.
    /// [`Self::ndc_to_screen_floating_with_clamp`] is for cell indices and stops one before.
    ///
    /// The result is **not** clamped to the view: moving a corner without its UV would shift
    /// the texture. The rasterizer skips the cells outside of the view.
    ///
    /// Halves round up on both sides of zero, so a shape keeps its size in cells when it
    /// moves across the left or top border (`f32::round` would go away from zero).
    pub fn ndc_to_screen_edge(&self, v: &Vec2) -> Vec2 {
        self.ndc_to_screen_floating(v).map(|e| (e + 0.5).floor())
    }

    /// Converts a normalized device coordinate (NDC) to the index of a cell (col, row),
    /// for points and line ends.
    /// This does apply clamping to the screen boundaries: the last cell is `count - 1`.
    pub fn ndc_to_screen_floating_with_clamp(&self, v: &Vec2) -> Vec2 {
        let as_screen = self.ndc_to_screen_floating(v);

        clamp_vec(
            &round(&as_screen),
            &Vec2::zeros(),
            &vec2(self.col_count as f32 - 1.0, self.row_count as f32 - 1.0),
        )
    }

    pub fn get_depth(&self, r: usize, c: usize, l: usize) -> DEPTHACC {
        let x = self.depthbuffer[r * self.col_count + c];

        x.depth[l]
    }

    pub fn get_depth_buffer_cell(&self, row: usize, col: usize) -> DepthBufferCell<DEPTHACC, L> {
        self.depthbuffer[row * self.col_count + col]
    }

    pub fn get_pix_buffer_content_at_row_col(
        &self,
        row: usize,
        col: usize,
        layer_idx: usize,
    ) -> &PixInfo<f32> {
        let depth_buffer_cell = self.depthbuffer[row * self.col_count + col];

        (&self.pixbuffer[depth_buffer_cell.pixinfo[layer_idx]]) as _
    }
    pub fn get_canvas_cell(&self, row: usize, col: usize) -> CanvasCell {
        self.canvas[row * self.col_count + col]
    }

    pub fn get_min_max_depth(&self, layer: usize) -> (DEPTHACC, DEPTHACC) {
        let mut min_value: DEPTHACC = DEPTHACC::max_value();
        let mut max_value: DEPTHACC = DEPTHACC::min_value();

        for depth_cell in self.depthbuffer.iter() {
            let content = depth_cell.depth[layer];

            if content < min_value {
                min_value = content;
            }
            if content > max_value {
                max_value = content;
            }
        }

        (min_value, max_value)
    }

    pub fn set_canvas_content(
        &mut self,
        r: usize,
        c: usize,
        front_color: Color,
        back_color: Color,
        glyph: u8,
    ) {
        let idx = r * self.col_count + c;
        let stuff = &mut self.canvas[idx];
        stuff.front_color = front_color;
        stuff.back_color = back_color;
        stuff.glyph = glyph;
    }

    /// Writes `text` on the canvas, left to right from the cell (`row`, `col`); row 0 is
    /// the top row. `'\n'` goes to the next row, back at column `col`.
    ///
    /// Cells outside of the canvas are skipped. `back: None` keeps the back color of each
    /// cell. With `skip_spaces`, a space leaves its cell untouched.
    ///
    /// Returns the number of cells written, or the first character that is not in the
    /// glyph table; in that case nothing is written.
    pub fn draw_text(
        &mut self,
        row: i64,
        col: i64,
        text: &str,
        front: Color,
        back: Option<Color>,
        skip_spaces: bool,
    ) -> Result<usize, char> {
        // every character is looked up before the first write; `None` is a line break
        let glyphs = text
            .chars()
            .map(|ch| match ch {
                '\n' => Ok(None),
                _ => find_glyph_index(ch).map(Some).ok_or(ch),
            })
            .collect::<Result<Vec<Option<u8>>, char>>()?;

        let rows = 0..self.row_count as i64;
        let cols = 0..self.col_count as i64;
        let (mut r, mut c) = (row, col);
        let mut written = 0;
        for glyph in glyphs {
            let Some(glyph) = glyph else {
                r = r.saturating_add(1);
                c = col;
                continue;
            };
            let skipped = skip_spaces && glyph == SPACE;
            if !skipped && rows.contains(&r) && cols.contains(&c) {
                let idx = r as usize * self.col_count + c as usize;
                let cell = &mut self.canvas[idx];
                cell.front_color = front;
                if let Some(back) = back {
                    cell.back_color = back;
                }
                cell.glyph = glyph;
                written += 1;
            }
            c = c.saturating_add(1);
        }
        Ok(written)
    }

    /// The set_depth_content function is responsible for setting a new depth value into a
    /// layered depth buffer while ensuring that the existing values are correctly shifted to
    /// maintain the order.
    /// This function updates both the depth buffer and the associated pixel information.
    pub fn set_depth_content(
        &mut self,
        row: usize,
        col: usize,
        depth: DEPTHACC,
        normal: Vec3,
        view_pos: Vec3,
        uv: Vec2,
        uv_1: Vec2,
        node_id: usize,
        geom_id: usize,
        material_id: usize,
        primitive_id: usize,
        front_facing: bool,
        line_coord: f32,
        point_coord: Vec2,
    ) {
        self.set_depth_content_if(
            row,
            col,
            depth,
            normal,
            view_pos,
            uv,
            uv_1,
            node_id,
            geom_id,
            material_id,
            primitive_id,
            front_facing,
            line_coord,
            point_coord,
            |_, _, _| true,
        );
    }

    /// [`Self::set_depth_content`] for a fragment that may be empty, like the texel of a
    /// sprite outside of its drawing.
    ///
    /// `keep` is called only when the fragment passes the depth test, with what a material
    /// gets to shade it: its pixel information, the depth cell as it would be with the
    /// fragment in it, and the layer the fragment would take. When it returns `false`
    /// nothing is written, so what is behind the fragment stays visible.
    ///
    /// Returns `true` when the fragment is written.
    pub fn set_depth_content_if(
        &mut self,
        row: usize,
        col: usize,
        depth: DEPTHACC,
        normal: Vec3,
        view_pos: Vec3,
        uv: Vec2,
        uv_1: Vec2,
        node_id: usize,
        geom_id: usize,
        material_id: usize,
        primitive_id: usize,
        front_facing: bool,
        line_coord: f32,
        point_coord: Vec2,
        keep: impl FnOnce(&PixInfo<f32>, &DepthBufferCell<DEPTHACC, L>, usize) -> bool,
    ) -> bool {
        let the_point = row * self.col_count + col;
        let the_cell = &self.depthbuffer[the_point];
        // The fragment takes the first layer it is closer than. Further than every layer,
        // it is hidden.
        let Some(the_layer) = (0..L).find(|&layer| depth < the_cell.depth[layer]) else {
            return false;
        };

        let pixinfo = PixInfo {
            uv,
            uv_1,
            frag_pos: self.cell_center_to_ndc(col, row),
            frag_coord: vec2(col as f32, row as f32),
            normal,
            view_pos,
            front_facing,
            line_coord,
            point_coord,
            material_id,
            primitive_id,
            node_id,
            geometry_id: geom_id,
        };
        let mut cell_with_fragment = *the_cell;
        cell_with_fragment.depth[the_layer] = depth;
        if !keep(&pixinfo, &cell_with_fragment, the_layer) {
            return false;
        }

        // The layers behind move one step back, like a shift of +1 index. The last one is
        // dropped: its pixel information slot is the one the new fragment takes. The depth
        // cell stores indices in `pixbuffer`, so only indices move.
        let the_cell = &mut self.depthbuffer[the_point];
        let free_pix_index = the_cell.pixinfo[L - 1];
        for moving_layer_idx in (the_layer + 1..L).rev() {
            the_cell.pixinfo[moving_layer_idx] = the_cell.pixinfo[moving_layer_idx - 1];
            the_cell.depth[moving_layer_idx] = the_cell.depth[moving_layer_idx - 1];
        }
        the_cell.pixinfo[the_layer] = free_pix_index;
        the_cell.depth[the_layer] = depth;
        self.pixbuffer[free_pix_index] = pixinfo;
        true
    }
}

// will apply the material for every pixel.
pub fn apply_material_on<const TEXTURESIZE: usize, const DEPTHLAYER: usize>(
    draw_buffer: &mut DrawBuffer<DEPTHLAYER, f32>,
    material_buffer: &MaterialBuffer,
    texture_buffer: &TextureBuffer<TEXTURESIZE>,
    uv_buffer: &UVBuffer<f32>,
    primitive_buffer: &PrimitiveBuffer,
) {
    bump_material_apply_generation_for_pass();
    set_material_pass_resolution(draw_buffer.col_count, draw_buffer.row_count);
    draw_buffer.begin_material_pass(material_buffer);
    let _previous = bind_previous_frame(
        draw_buffer.previous_canvas.as_deref(),
        draw_buffer.col_count,
        draw_buffer.row_count,
    );
    for (depth_cell, canvascell) in draw_buffer
        .depthbuffer
        .iter()
        .zip(draw_buffer.canvas.iter_mut())
    {
        for depth_layer in (0..DEPTHLAYER).rev() {
            let pixinfo = draw_buffer.pixbuffer[depth_cell.pixinfo[depth_layer]];

            apply_material(
                pixinfo,
                material_buffer,
                texture_buffer,
                uv_buffer,
                primitive_buffer,
                depth_cell,
                depth_layer,
                canvascell,
            );
        }
    }
}

use rayon::prelude::*;

/// Applies the material to every pixel in parallel using the given Rayon pool.
pub fn apply_material_on_parallel<const TEXTURESIZE: usize, const DEPTHLAYER: usize>(
    pool: &rayon::ThreadPool,
    draw_buffer: &mut DrawBuffer<DEPTHLAYER, f32>,
    material_buffer: &MaterialBuffer,
    texture_buffer: &TextureBuffer<TEXTURESIZE>,
    uv_buffer: &UVBuffer<f32>,
    primitive_buffer: &PrimitiveBuffer,
) {
    bump_material_apply_generation_for_pass();
    draw_buffer.begin_material_pass(material_buffer);
    pool.install(|| {
        let row_count = draw_buffer.row_count;
        let col_count = draw_buffer.col_count;
        let len = draw_buffer.depthbuffer.len();
        if len == 0 {
            return;
        }

        let threads = pool.current_num_threads().max(1);
        let chunk_rows = (row_count + threads - 1) / threads;
        let chunk_size = chunk_rows.saturating_mul(col_count).max(1);

        let pixbuffer = &draw_buffer.pixbuffer;
        let depth_sl = draw_buffer.depthbuffer.as_ref();
        let canvas_sl = draw_buffer.canvas.as_mut();
        let previous = draw_buffer.previous_canvas.as_deref();

        depth_sl
            .par_chunks(chunk_size)
            .zip(canvas_sl.par_chunks_mut(chunk_size))
            .for_each(|(depth_chunk, canvas_chunk)| {
                // per thread: each worker shades with its own register scratch
                set_material_pass_resolution(col_count, row_count);
                let _previous = bind_previous_frame(previous, col_count, row_count);
                for (depth_cell, canvas_cell) in depth_chunk.iter().zip(canvas_chunk.iter_mut()) {
                    for depth_layer in (0..DEPTHLAYER).rev() {
                        let pixinfo = pixbuffer[depth_cell.pixinfo[depth_layer]];

                        apply_material(
                            pixinfo,
                            material_buffer,
                            texture_buffer,
                            uv_buffer,
                            primitive_buffer,
                            depth_cell,
                            depth_layer,
                            canvas_cell,
                        );
                    }
                }
            });
    });
}

fn color_to_vec4(color: &Color) -> Vec4 {
    Vec4::new(
        color.r as f32 / 255.0,
        color.g as f32 / 255.0,
        color.b as f32 / 255.0,
        color.a as f32 / 255.0,
    )
}

/// Composite a transparent shader/material cell onto the opaque canvas.
///
/// Both half-block channels (front = top, back = bottom) use the same
/// ``BlendMode``. ``ReplaceFromShader`` copies the source glyph only when
/// either half is mostly opaque, so fully keyed sprite cells leave the
/// destination glyph in place.
pub fn composite_transparent_cell(
    dst: &mut CanvasCell,
    src: &CanvasCell,
    mode: BlendMode,
    glyph_policy: GlyphPolicy,
) {
    let src_front = color_to_vec4(&src.front_color);
    let src_back = color_to_vec4(&src.back_color);
    dst.front_color = blend_front(&dst.front_color, &src_front, mode);
    dst.back_color = blend_front(&dst.back_color, &src_back, mode);
    if glyph_policy == GlyphPolicy::ReplaceFromShader
        && (src_front.w > 0.5 || src_back.w > 0.5)
    {
        dst.glyph = src.glyph;
    }
}

pub fn apply_material_transparent_on<const TEXTURESIZE: usize, const DEPTHLAYER: usize>(
    transparent_buffer: &DrawBuffer<DEPTHLAYER, f32>,
    opaque_buffer: &mut DrawBuffer<1, f32>,
    material_buffer: &MaterialBuffer,
    texture_buffer: &TextureBuffer<TEXTURESIZE>,
    uv_buffer: &UVBuffer<f32>,
    primitive_buffer: &PrimitiveBuffer,
) {
    bump_material_apply_generation_for_pass();
    set_material_pass_resolution(opaque_buffer.col_count, opaque_buffer.row_count);
    opaque_buffer.begin_material_pass(material_buffer);
    let _previous = bind_previous_frame(
        opaque_buffer.previous_canvas.as_deref(),
        opaque_buffer.col_count,
        opaque_buffer.row_count,
    );
    for idx in 0..transparent_buffer.depthbuffer.len() {
        let trans_cell = transparent_buffer.depthbuffer[idx];
        let opaque_depth = opaque_buffer.depthbuffer[idx].depth[0];
        let dst_cell = &mut opaque_buffer.canvas[idx];

        for depth_layer in (0..DEPTHLAYER).rev() {
            let pixinfo = transparent_buffer.pixbuffer[trans_cell.pixinfo[depth_layer]];
            let trans_depth = trans_cell.depth[depth_layer];
            if trans_depth >= opaque_depth {
                continue;
            }

            let mut src_cell = CanvasCell::default();
            apply_material(
                pixinfo,
                material_buffer,
                texture_buffer,
                uv_buffer,
                primitive_buffer,
                &trans_cell,
                depth_layer,
                &mut src_cell,
            );
            let mat = &material_buffer.mats[pixinfo.material_id];
            composite_transparent_cell(
                dst_cell,
                &src_cell,
                mat.blend_mode(),
                mat.glyph_policy(),
            );
        }
    }
}

#[cfg(test)]
mod test_set_depth_content_if {
    use super::*;

    fn write(
        buffer: &mut DrawBuffer<2, f32>,
        depth: f32,
        material_id: usize,
        keep: impl FnOnce(&PixInfo<f32>, &DepthBufferCell<f32, 2>, usize) -> bool,
    ) -> bool {
        buffer.set_depth_content_if(
            1,
            2,
            depth,
            Vec3::zeros(),
            Vec3::zeros(),
            vec2(0.25, 0.75),
            Vec2::zeros(),
            0,
            0,
            material_id,
            0,
            true,
            0.0,
            Vec2::zeros(),
            keep,
        )
    }

    #[test]
    fn a_refused_fragment_leaves_the_cell_as_it_was() {
        let mut buffer = DrawBuffer::<2, f32>::new(4, 4, 10.0, false, false);
        assert!(write(&mut buffer, 0.5, 7, |_, _, _| true));
        let before = buffer.get_depth_buffer_cell(1, 2);

        assert!(!write(&mut buffer, 0.2, 9, |_, _, _| false));
        let after = buffer.get_depth_buffer_cell(1, 2);
        assert_eq!(after.depth, before.depth);
        assert_eq!(after.pixinfo, before.pixinfo);
        let pixinfo = buffer.get_pix_buffer_content_at_row_col(1, 2, 0);
        assert_eq!(pixinfo.material_id, 7);
    }

    #[test]
    fn the_test_sees_the_fragment_in_the_layer_it_would_take() {
        let mut buffer = DrawBuffer::<2, f32>::new(4, 4, 10.0, false, false);
        assert!(write(&mut buffer, 0.5, 7, |_, _, _| true));

        // behind the first fragment: second layer
        let kept = write(&mut buffer, 0.8, 9, |pixinfo, cell, layer| {
            assert_eq!(layer, 1);
            assert_eq!(cell.depth, [0.5, 0.8]);
            assert_eq!(pixinfo.material_id, 9);
            assert_eq!(pixinfo.uv, vec2(0.25, 0.75));
            assert_eq!(pixinfo.frag_coord, vec2(2.0, 1.0));
            true
        });
        assert!(kept);
        assert_eq!(buffer.get_depth_buffer_cell(1, 2).depth, [0.5, 0.8]);
        let pixinfo = buffer.get_pix_buffer_content_at_row_col(1, 2, 1);
        assert_eq!(pixinfo.material_id, 9);
    }

    #[test]
    fn a_hidden_fragment_is_not_tested() {
        let mut buffer = DrawBuffer::<2, f32>::new(4, 4, 10.0, false, false);
        let kept = write(&mut buffer, 10.0, 7, |_, _, _| {
            panic!("further than every layer")
        });
        assert!(!kept);
    }
}

#[cfg(test)]
mod test_previous_canvas {
    use super::*;
    use crate::material::materials::Material;
    use crate::material::shader_material::ShaderMaterial;

    /// A shader that returns the front, back and glyph the same cell had.
    const KEEP_CELL: &str = r#"{
        "version": 1,
        "entry": 0,
        "inputs": [{"name": "tt_FragCoord", "ty": "V2", "temp": 1, "reg": 1}],
        "temps": {"1": "V2", "2": "V4", "3": "V4", "4": "I32"},
        "consts": [],
        "blocks": [{
            "id": 0,
            "name": "entry",
            "instrs": [
                {"op": "tt_previousFrontAt", "ty": "V4", "dst": 2, "src": [1]},
                {"op": "tt_previousBackAt", "ty": "V4", "dst": 3, "src": [1]},
                {"op": "tt_previousGlyphAt", "ty": "I32", "dst": 4, "src": [1]},
                {"op": "ret", "src": [2, 3, 4]}
            ]
        }]
    }"#;

    fn materials(reads_previous: bool) -> MaterialBuffer {
        let mut materials = MaterialBuffer::new(2);
        materials.add_static(RGBA::new(1, 2, 3, 255), RGBA::new(4, 5, 6, 255), 7);
        if reads_previous {
            let shader = ShaderMaterial::from_ssa_json(KEEP_CELL).expect("shader compiles");
            materials.add_material(Material::Shader(shader));
        }
        materials
    }

    fn drawn_buffer() -> DrawBuffer<1, f32> {
        let mut db = DrawBuffer::<1, f32>::new(2, 3, 10.0, false, false);
        db.set_canvas_content(
            1,
            2,
            Color::new(10, 20, 30, 255),
            Color::new(40, 50, 60, 70),
            42,
        );
        db
    }

    #[test]
    fn the_finished_canvas_becomes_the_previous_one() {
        let mut db = drawn_buffer();
        db.begin_material_pass(&materials(true));
        assert!(db.previous_canvas().is_none(), "first frame");

        db.clear_canvas();
        assert_eq!(db.get_canvas_cell(1, 2).glyph, 0);
        let kept = db.previous_canvas().expect("kept")[5];
        assert_eq!(kept.front_color, Color::new(10, 20, 30, 255));
        assert_eq!(kept.back_color, Color::new(40, 50, 60, 70));
        assert_eq!(kept.glyph, 42);

        // no pass since: clearing again does not lose it
        db.clear_canvas();
        assert_eq!(db.previous_canvas().expect("kept")[5].glyph, 42);
    }

    #[test]
    fn nothing_is_kept_when_no_shader_reads_it() {
        let mut db = drawn_buffer();
        db.begin_material_pass(&materials(false));
        db.clear_canvas();
        assert!(db.previous_canvas().is_none());
    }

    #[test]
    fn a_pass_reads_the_previous_canvas_on_every_thread() {
        let mut materials = materials(true);
        materials.mats.swap(0, 1); // material 0 is the one of the untouched pixels
        let textures: TextureBuffer<16> = TextureBuffer::new(1);
        let uvs: UVBuffer<f32> = UVBuffer::new(4);
        let primitives = PrimitiveBuffer::new(4);
        let pool = rayon::ThreadPoolBuilder::new()
            .num_threads(2)
            .build()
            .expect("pool");

        for parallel in [false, true] {
            let mut db = drawn_buffer();
            db.begin_material_pass(&materials);
            // set tt_FragCoord on every cell
            for row in 0..2 {
                for col in 0..3 {
                    db.set_depth_content(
                        row,
                        col,
                        0.5,
                        Vec3::zeros(),
                        Vec3::zeros(),
                        Vec2::zeros(),
                        Vec2::zeros(),
                        0,
                        0,
                        0,
                        0,
                        true,
                        0.0,
                        Vec2::zeros(),
                    );
                }
            }
            db.clear_canvas();
            if parallel {
                apply_material_on_parallel(
                    &pool, &mut db, &materials, &textures, &uvs, &primitives,
                );
            } else {
                apply_material_on(&mut db, &materials, &textures, &uvs, &primitives);
            }
            let cell = db.get_canvas_cell(1, 2);
            assert_eq!(cell.front_color, Color::new(10, 20, 30, 255));
            assert_eq!(cell.back_color, Color::new(40, 50, 60, 70));
            assert_eq!(cell.glyph, 42, "parallel: {parallel}");
        }
    }
}

#[cfg(test)]
mod test_transparent_composite {
    use super::*;
    use crate::drawbuffer::blend::{BlendMode, GlyphPolicy};

    #[test]
    fn alpha_zero_keeps_both_halves_and_glyph() {
        let mut dst = CanvasCell::new(
            Color::new(10, 20, 30, 255),
            Color::new(40, 50, 60, 255),
            7,
        );
        let src = CanvasCell::new(
            Color::new(255, 0, 0, 0),
            Color::new(0, 0, 255, 0),
            219,
        );
        composite_transparent_cell(
            &mut dst,
            &src,
            BlendMode::AlphaBlend,
            GlyphPolicy::ReplaceFromShader,
        );
        assert_eq!(dst.front_color, Color::new(10, 20, 30, 255));
        assert_eq!(dst.back_color, Color::new(40, 50, 60, 255));
        assert_eq!(dst.glyph, 7);
    }

    #[test]
    fn opaque_top_blends_front_and_replaces_glyph() {
        let mut dst = CanvasCell::new(
            Color::new(255, 255, 255, 255),
            Color::new(0, 0, 0, 255),
            32,
        );
        let src = CanvasCell::new(
            Color::new(0, 255, 0, 255),
            Color::new(0, 0, 0, 0),
            219,
        );
        composite_transparent_cell(
            &mut dst,
            &src,
            BlendMode::AlphaBlend,
            GlyphPolicy::ReplaceFromShader,
        );
        assert_eq!(dst.front_color, Color::new(0, 255, 0, 255));
        assert_eq!(dst.back_color, Color::new(0, 0, 0, 255));
        assert_eq!(dst.glyph, 219);
    }
}

#[cfg(test)]
mod test_ndc_to_screen_edge {
    use nalgebra_glm::vec2;

    use super::DrawBuffer;

    #[test]
    fn edges_reach_one_past_the_last_cell_and_cell_indices_do_not() {
        let buffer = DrawBuffer::<2, f32>::new(8, 10, 10.0, false, true);
        let low = buffer.ndc_to_screen_edge(&vec2(-1.0, -1.0));
        let high = buffer.ndc_to_screen_edge(&vec2(1.0, 1.0));
        // whatever the direction of the axes, the two corners span the whole grid
        assert_eq!(low.x.min(high.x), 0.0);
        assert_eq!(low.x.max(high.x), 10.0);
        assert_eq!(low.y.min(high.y), 0.0);
        assert_eq!(low.y.max(high.y), 8.0);

        // corners outside of the view stay where they are
        let far = buffer.ndc_to_screen_edge(&vec2(3.0, 3.0));
        assert_eq!((far.x, far.y), (20.0, -8.0));

        let low = buffer.ndc_to_screen_floating_with_clamp(&vec2(-1.0, -1.0));
        let high = buffer.ndc_to_screen_floating_with_clamp(&vec2(1.0, 1.0));
        assert_eq!(low.x.max(high.x), 9.0);
        assert_eq!(low.y.max(high.y), 7.0);
    }

    #[test]
    fn halves_round_the_same_way_on_both_sides_of_the_border() {
        let buffer = DrawBuffer::<2, f32>::new(8, 8, 10.0, false, false);
        // 8 cells: screen = (ndc + 1) * 4, exact in f32
        let edge = |screen: f32| buffer.ndc_to_screen_edge(&vec2(screen / 4.0 - 1.0, 0.0)).x;
        assert_eq!(edge(-2.5), -2.0);
        assert_eq!(edge(-0.5), 0.0);
        assert_eq!(edge(2.5), 3.0);
    }
}

#[cfg(test)]
mod test_draw_text {
    use super::*;

    const FRONT: Color = Color {
        r: 200,
        g: 100,
        b: 50,
        a: 255,
    };
    const BACK: Color = Color {
        r: 1,
        g: 2,
        b: 3,
        a: 255,
    };
    const OLD: Color = Color {
        r: 9,
        g: 8,
        b: 7,
        a: 255,
    };

    /// 3 rows of 5 cells, all `'.'` in the `OLD` color.
    fn buffer() -> DrawBuffer<1, f32> {
        let mut buffer = DrawBuffer::new(3, 5, 10.0, false, true);
        let dot = find_glyph_index('.').unwrap();
        buffer.canvas.fill(CanvasCell::new(OLD, OLD, dot));
        buffer
    }

    fn rows(buffer: &DrawBuffer<1, f32>) -> Vec<String> {
        buffer
            .canvas
            .chunks(buffer.col_count)
            .map(|row| {
                row.iter()
                    .map(|cell| crate::drawbuffer::glyphset::GLYPH_STATIC_STR[cell.glyph as usize])
                    .collect()
            })
            .collect()
    }

    #[test]
    fn writes_from_the_start_cell_and_keeps_the_back_color() {
        let mut buffer = buffer();
        assert_eq!(buffer.draw_text(1, 2, "ab", FRONT, None, false), Ok(2));
        assert_eq!(rows(&buffer), [".....", "..ab.", "....."]);
        let cell = buffer.get_canvas_cell(1, 2);
        assert_eq!(cell.front_color, FRONT);
        assert_eq!(cell.back_color, OLD);
        assert_eq!(buffer.get_canvas_cell(1, 1).front_color, OLD);
    }

    #[test]
    fn sets_the_back_color_when_given() {
        let mut buffer = buffer();
        assert_eq!(buffer.draw_text(0, 0, "a", FRONT, Some(BACK), false), Ok(1));
        assert_eq!(buffer.get_canvas_cell(0, 0).back_color, BACK);
        assert_eq!(buffer.get_canvas_cell(0, 1).back_color, OLD);
    }

    #[test]
    fn clips_on_the_four_sides() {
        let mut buffer = buffer();
        // left and right: no wrap to the neighbour rows
        assert_eq!(buffer.draw_text(1, -1, "abcdefgh", FRONT, None, false), Ok(5));
        // top and bottom
        assert_eq!(buffer.draw_text(-1, 0, "x\ny", FRONT, None, false), Ok(1));
        assert_eq!(buffer.draw_text(2, 0, "z\nw", FRONT, None, false), Ok(1));
        assert_eq!(rows(&buffer), ["y....", "bcdef", "z...."]);
        // far away
        for far in [i64::MIN, i64::MAX] {
            assert_eq!(buffer.draw_text(far, far, "a\nb", FRONT, None, false), Ok(0));
        }
    }

    #[test]
    fn a_line_break_returns_to_the_start_column() {
        let mut buffer = buffer();
        assert_eq!(buffer.draw_text(0, 1, "ab\n\nc", FRONT, None, false), Ok(3));
        assert_eq!(rows(&buffer), [".ab..", ".....", ".c..."]);
    }

    #[test]
    fn spaces_are_written_or_skipped() {
        let mut buffer = buffer();
        assert_eq!(buffer.draw_text(0, 0, "a b", FRONT, None, false), Ok(3));
        assert_eq!(buffer.draw_text(1, 0, "a b", FRONT, Some(BACK), true), Ok(2));
        assert_eq!(rows(&buffer), ["a b..", "a.b..", "....."]);
        assert_eq!(buffer.get_canvas_cell(1, 1).front_color, OLD);
        assert_eq!(buffer.get_canvas_cell(1, 1).back_color, OLD);
    }

    #[test]
    fn an_unknown_character_writes_nothing() {
        let mut buffer = buffer();
        assert_eq!(buffer.draw_text(0, 0, "abé", FRONT, None, false), Err('é'));
        assert_eq!(rows(&buffer), [".....", ".....", "....."]);
    }
}
