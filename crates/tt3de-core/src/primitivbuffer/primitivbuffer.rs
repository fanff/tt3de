use std::ops::{AddAssign, Div, Mul, Sub};

use nalgebra_glm::{vec3, RealNumber, TVec3, Vec2, Vec3, Vec4};

use crate::{growth::grown_capacity, raster};
use raster::vertex::Vertex;

use super::{PRect, PTriangle3D};

#[derive(Clone, Copy)]
pub struct PointInfo<DEPTHACC: RealNumber> {
    pub row: usize,
    pub col: usize,
    pub p: TVec3<DEPTHACC>,
}

impl PointInfo<f32> {
    pub fn zero() -> Self {
        PointInfo {
            row: 0,
            col: 0,
            p: vec3(0.0, 0.0, 0.0),
        }
    }

    pub fn new(row_f: f32, col_f: f32, depth: f32) -> Self {
        PointInfo {
            row: row_f as usize,
            col: col_f as usize,
            p: vec3(row_f, col_f, depth),
        }
    }
    pub fn new_from_interpolate(
        pa: &PointInfo<f32>,
        pb: &PointInfo<f32>,
        t: f32,
    ) -> PointInfo<f32> {
        let vout = pa.p + (pb.p - pa.p) * t;
        PointInfo::new(vout.x, vout.y, vout.z)
    }
    pub fn f32_row(&self) -> f32 {
        self.p.x
    }
    pub fn f32_col(&self) -> f32 {
        self.p.y
    }

    pub fn as_f32_row_col(&self) -> (f32, f32) {
        (self.p.x, self.p.y)
    }
    pub fn as_vec2_row_col(&self) -> Vec2 {
        self.p.xy()
    }

    pub fn depth(&self) -> f32 {
        self.p.z
    }

    pub fn divide_in_place_by(&mut self, divisor: f32) -> Self {
        self.p /= divisor;
        *self
    }
}
impl Sub for PointInfo<f32> {
    type Output = PointInfo<f32>;
    fn sub(self, rhs: Self) -> Self::Output {
        let v = self.p - rhs.p;
        PointInfo::new(v.y, v.x, v.z)
    }
}

impl Mul<f32> for PointInfo<f32> {
    type Output = PointInfo<f32>;
    fn mul(self, rhs: f32) -> Self::Output {
        let v = self.p * rhs;
        PointInfo::new(v.y, v.x, v.z)
    }
}
impl Div<f32> for PointInfo<f32> {
    type Output = PointInfo<f32>;
    fn div(self, rhs: f32) -> Self::Output {
        let v = self.p / rhs;
        PointInfo::new(v.y, v.x, v.z)
    }
}
impl AddAssign for PointInfo<f32> {
    fn add_assign(&mut self, rhs: Self) {
        self.p += rhs.p;
    }
}

#[cfg(test)]
pub mod test_point_info {
    use crate::primitivbuffer::primitivbuffer::PointInfo;

    #[test]
    pub fn test_as_f32_point() {
        let point: PointInfo<f32> = PointInfo::new(1.0, 2.0, 3.0);
        let (row, col) = point.as_f32_row_col();
        assert_eq!(row, 1.0);
        assert_eq!(col, 2.0);
    }

    #[test]
    pub fn test_as_vec2_point() {
        let point: PointInfo<f32> = PointInfo::new(1.0, 2.0, 3.0);
        let vec2 = point.as_vec2_row_col();
        assert_eq!(vec2.x, 1.0);
        assert_eq!(vec2.y, 2.0);
    }
}

#[derive(Clone, Copy)]
pub struct PrimitivReferences {
    pub node_id: usize,
    pub material_id: usize,
    pub geometry_id: usize,
    pub primitive_id: usize,
    pub transparent: bool,
}

impl PrimitivReferences {
    pub fn new(
        node_id: usize,
        material_id: usize,
        geometry_id: usize,
        primitive_id: usize,
        transparent: bool,
    ) -> Self {
        Self {
            node_id,
            material_id,
            geometry_id,
            primitive_id,
            transparent,
        }
    }
}

#[derive(Clone, Copy)]
pub enum PrimitiveElements {
    Point {
        fds: PrimitivReferences,
        point: PointInfo<f32>,
        uv: usize,
    },
    Line {
        fds: PrimitivReferences,
        pa: Vertex,
        pb: Vertex,
    },

    Triangle3D(PTriangle3D),

    Rect(PRect),

    Static {
        fds: PrimitivReferences,
        index: usize,
    },
}

impl PrimitiveElements {
    pub fn get_uv_idx(&self) -> usize {
        match self {
            PrimitiveElements::Point {
                fds: _,
                point: _,
                uv,
            } => *uv,
            PrimitiveElements::Line {
                fds: _,
                pa: _,
                pb: _,
            } => 0,

            PrimitiveElements::Static { fds: _, index: _ } => 0,
            PrimitiveElements::Triangle3D(_t) => 0,
            PrimitiveElements::Rect(_r) => 0,
        }
    }
}

pub struct PrimitiveBuffer {
    /// Number of primitives that fit; it changes when a growable buffer grows.
    pub max_size: usize,
    pub current_size: usize,
    pub content: Vec<PrimitiveElements>,
    /// Take more room when full.
    growable: bool,
    /// Primitives refused since the last [`Self::clear`], because the buffer was full.
    dropped: usize,
}

impl PrimitiveBuffer {
    /// A buffer with room for `max_size` primitives. It grows when it is full, unless
    /// [`Self::set_growable`] says otherwise.
    pub fn new(max_size: usize) -> Self {
        let content: Vec<PrimitiveElements> =
            vec![PrimitiveElements::Triangle3D(PTriangle3D::zero()); max_size];

        let current_size = 0;
        PrimitiveBuffer {
            max_size,
            current_size,
            content,
            growable: true,
            dropped: 0,
        }
    }

    /// `false` keeps the capacity as it is: a full buffer then drops the primitives it
    /// is given, and counts them in [`Self::dropped_count`].
    pub fn set_growable(&mut self, growable: bool) {
        self.growable = growable;
    }

    pub fn is_growable(&self) -> bool {
        self.growable
    }

    /// Number of primitives a fixed buffer refused since the last [`Self::clear`].
    pub fn dropped_count(&self) -> usize {
        self.dropped
    }

    /// Makes room for one more primitive. `false`, with the primitive counted as
    /// dropped, when the buffer is fixed and full.
    fn make_room(&mut self) -> bool {
        if self.current_size < self.max_size {
            return true;
        }
        if !self.growable {
            self.dropped += 1;
            return false;
        }
        self.max_size = grown_capacity(self.max_size, self.current_size + 1);
        self.content.resize(
            self.max_size,
            PrimitiveElements::Triangle3D(PTriangle3D::zero()),
        );
        true
    }
    pub fn add_rect(
        &mut self,
        node_id: usize,
        geometry_id: usize,
        material_id: usize,
        top_left: Vertex,
        bottom_right: Vertex,
        transparent: bool,
    ) -> usize {
        if !self.make_room() {
            return self.current_size;
        }

        let pr = PrimitivReferences {
            geometry_id,
            material_id,
            node_id,
            primitive_id: self.current_size,
            transparent,
        };

        self.content[self.current_size] =
            PrimitiveElements::Rect(PRect::new(pr, top_left, bottom_right));
        self.current_size += 1;

        self.current_size - 1
    }

    pub fn add_triangle(
        &mut self,
        node_id: usize,
        geometry_id: usize,
        material_id: usize,
        pa: Vertex,
        pb: Vertex,
        pc: Vertex,
        transparent: bool,
    ) -> usize {
        if !self.make_room() {
            return self.current_size;
        }

        let pr = PrimitivReferences {
            geometry_id,
            material_id,
            node_id,
            primitive_id: self.current_size,
            transparent,
        };

        self.content[self.current_size] =
            PrimitiveElements::Triangle3D(PTriangle3D::new(pr, pa, pb, pc));

        self.current_size += 1;

        self.current_size - 1
    }

    pub fn add_point(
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
        if !self.make_room() {
            return self.current_size;
        }
        let pr = PrimitivReferences {
            geometry_id,
            material_id,
            node_id,
            primitive_id: self.current_size,
            transparent,
        };

        let apoint = PrimitiveElements::Point {
            fds: pr,
            point: PointInfo::new(row, col, depth),
            uv,
        };
        self.content[self.current_size] = apoint;

        self.current_size += 1;

        self.current_size - 1
    }
    pub fn add_line(
        &mut self,
        node_id: usize,
        geometry_id: usize,
        material_id: usize,
        pos_a: Vec4,
        normal_a: Vec3,
        uv_a: Vec2,
        pos_b: Vec4,
        normal_b: Vec3,
        uv_b: Vec2,
        transparent: bool,
    ) -> usize {
        if !self.make_room() {
            return self.current_size;
        }
        let elem = PrimitiveElements::Line {
            fds: PrimitivReferences {
                geometry_id,
                material_id,
                node_id,
                primitive_id: self.current_size,
                transparent,
            },
            pa: Vertex::new(pos_a, normal_a, uv_a, Vec3::zeros()),
            pb: Vertex::new(pos_b, normal_b, uv_b, Vec3::zeros()),
        };
        self.content[self.current_size] = elem;

        self.current_size += 1;

        self.current_size - 1
    }

    pub fn add_static(&mut self) {
        todo!()
    }

    pub fn clear(&mut self) {
        self.current_size = 0;
        self.dropped = 0;
    }
}

#[cfg(test)]
mod test_capacity {
    use super::{PrimitiveBuffer, PrimitiveElements};

    fn add(buffer: &mut PrimitiveBuffer) -> usize {
        buffer.add_point(1, 2, 3, 4.0, 5.0, 0.5, 0, false)
    }

    #[test]
    fn a_growable_buffer_takes_every_primitive() {
        let mut buffer = PrimitiveBuffer::new(2);
        for expected in 0..20 {
            assert_eq!(add(&mut buffer), expected);
        }
        assert_eq!(buffer.current_size, 20);
        assert_eq!(buffer.dropped_count(), 0);
        assert!(buffer.max_size >= 20);
        match buffer.content[0] {
            PrimitiveElements::Point { fds, .. } => assert_eq!(fds.material_id, 3),
            _ => panic!("the first primitive was lost when the buffer grew"),
        }
    }

    #[test]
    fn a_fixed_buffer_counts_what_it_drops() {
        let mut buffer = PrimitiveBuffer::new(2);
        buffer.set_growable(false);
        for _ in 0..5 {
            add(&mut buffer);
        }
        assert_eq!(buffer.current_size, 2);
        assert_eq!(buffer.max_size, 2);
        assert_eq!(buffer.dropped_count(), 3);
        buffer.clear();
        assert_eq!(buffer.dropped_count(), 0);
    }
}
