use std::mem::MaybeUninit;

use nalgebra_glm::{Mat3, Mat4, Vec3, Vec4};

use crate::{free_ranges::FreeRanges, growth::grown_capacity};

pub trait AllowedVec {
    fn zeros() -> Self;
}
impl AllowedVec for Vec3 {
    fn zeros() -> Self {
        Vec3::zeros()
    }
}
impl AllowedVec for Vec4 {
    fn zeros() -> Self {
        Vec4::zeros()
    }
}

#[derive(Clone, Copy, Debug)]
pub struct VertexPair<T: AllowedVec> {
    pub v: T,
    pub mvp: T,
}

pub struct VertexBuffer<T: AllowedVec> {
    data: Vec<MaybeUninit<VertexPair<T>>>, // contiguous storage
    len: usize,                            // number of initialized pairs
    free: FreeRanges,                      // released ranges below `len`
    growable: bool,                        // take more room when full
}

impl<T: AllowedVec> VertexBuffer<T> {
    /// Preallocate `cap` slots without initializing them. The buffer grows when it is
    /// full, unless [`Self::set_growable`] says otherwise.
    pub fn with_capacity(cap: usize) -> Self {
        let mut data = Vec::with_capacity(cap);
        // Fill with uninitialized slots
        data.resize_with(cap, || MaybeUninit::uninit());
        Self {
            data,
            len: 0,
            free: FreeRanges::new(),
            growable: true,
        }
    }

    /// `false` keeps the capacity as it is: a full buffer then refuses new vertices.
    pub fn set_growable(&mut self, growable: bool) {
        self.growable = growable;
    }

    #[inline]
    pub fn is_growable(&self) -> bool {
        self.growable
    }

    /// Makes room for `needed` vertices in all. `false` when the buffer is fixed and too
    /// small.
    fn reserve_total(&mut self, needed: usize) -> bool {
        if needed <= self.capacity() {
            return true;
        }
        if !self.growable {
            return false;
        }
        let capacity = grown_capacity(self.capacity(), needed);
        self.data.resize_with(capacity, || MaybeUninit::uninit());
        true
    }
    /// Current initialized length.
    #[inline]
    pub fn len(&self) -> usize {
        self.len
    }

    #[inline]
    pub fn capacity(&self) -> usize {
        self.data.len()
    }

    #[inline]
    pub fn is_empty(&self) -> bool {
        self.len == 0
    }

    /// `true` when one more vertex cannot be appended: the buffer is fixed and its
    /// capacity is used up.
    #[inline]
    pub fn is_full(&self) -> bool {
        !self.growable && self.len == self.capacity()
    }
    /// Convenient getters.
    #[inline]
    pub fn get(&self, idx: usize) -> &VertexPair<T> {
        if idx < self.len {
            unsafe { self.data.get_unchecked(idx).assume_init_ref() }
        } else {
            panic!("Index out of bounds");
        }
    }

    /// Convenient getters.
    #[inline]
    pub fn get_vertex(&self, idx: usize) -> &T {
        unsafe { &self.data.get_unchecked(idx).assume_init_ref().v }
    }

    #[inline]
    pub fn get_calculated(&self, idx: usize) -> &T {
        unsafe { &self.data.get_unchecked(idx).assume_init_ref().mvp }
    }

    #[inline]
    pub fn get_mut(&mut self, idx: usize) -> &mut VertexPair<T> {
        unsafe { self.data.get_unchecked_mut(idx).assume_init_mut() }
    }

    /// Number of vertices in released ranges, ready to be allocated again.
    pub fn free_count(&self) -> usize {
        self.free.free_count()
    }

    /// Reserves `count` contiguous vertices, set to zero, and returns the first index.
    ///
    /// A released range is used when one fits; otherwise the vertices are taken at the
    /// end, which grows a growable buffer. `None` when a fixed buffer has no room left.
    pub fn alloc(&mut self, count: usize) -> Option<usize> {
        if count == 0 {
            return Some(self.len);
        }
        let start = match self.free.take(count) {
            Some(start) => start,
            None => {
                if !self.reserve_total(self.len + count) {
                    return None;
                }
                self.len += count;
                self.len - count
            }
        };
        for slot in &mut self.data[start..start + count] {
            slot.write(VertexPair {
                v: T::zeros(),
                mvp: T::zeros(),
            });
        }
        Some(start)
    }

    /// Releases `count` vertices from `start`, so that [`Self::alloc`] can reuse them.
    ///
    /// Returns `false`, and changes nothing, for a range that is out of the buffer or
    /// already released.
    pub fn release(&mut self, start: usize, count: usize) -> bool {
        if start + count > self.len || !self.free.release(start, count) {
            return false;
        }
        self.len = self.free.trim(self.len);
        true
    }
}
impl VertexBuffer<Vec3> {
    #[inline]
    pub fn set_vertex(&mut self, vert: &Vec3, idx: usize) {
        let vp = unsafe { self.data.get_unchecked_mut(idx).assume_init_mut() };
        vp.v = *vert;
    }
    /// Add a vertex, returning its index.
    pub fn add_vertex(&mut self, vert: &Vec3) -> usize {
        assert!(
            self.reserve_total(self.len + 1),
            "VertexBuffer capacity exceeded"
        );
        self.data[self.len].write(VertexPair {
            v: *vert,
            mvp: Vec3::zeros(),
        });
        self.len += 1;
        self.len - 1
    }
    pub fn apply_mvp(
        &mut self,
        model_matrix: &Mat3,
        view_matrix: &Mat3,
        projection_matrix: &Mat3,
        start: usize,
        end: usize,
    ) {
        let m4 = projection_matrix * view_matrix * model_matrix;
        for i in start..end {
            let vp = unsafe { self.data[i].assume_init_mut() };
            vp.mvp = m4 * vp.v;
        }
    }
}
impl VertexBuffer<Vec4> {
    #[inline]
    pub fn set_vertex(&mut self, vert: &Vec4, idx: usize) {
        let vp = unsafe { self.data.get_unchecked_mut(idx).assume_init_mut() };
        vp.v = *vert;
    }
    /// Add a vertex, returning its index.
    pub fn add_vertex(&mut self, vert: &Vec4) -> usize {
        assert!(
            self.reserve_total(self.len + 1),
            "VertexBuffer capacity exceeded"
        );
        self.data[self.len].write(VertexPair {
            v: *vert,
            mvp: Vec4::zeros(),
        });
        self.len += 1;
        self.len - 1
    }
    pub fn apply_mv(&mut self, mv: &Mat4, start: usize, end: usize) {
        for i in start..end {
            let vp = unsafe { self.data[i].assume_init_mut() };
            vp.mvp = mv * vp.v;
        }
    }
    pub fn apply_mvp(
        &mut self,
        model_matrix: &Mat4,
        view_matrix: &Mat4,
        projection_matrix: &Mat4,
        start: usize,
        end: usize,
    ) {
        let m4 = projection_matrix * view_matrix * model_matrix;
        for i in start..end {
            let vp = unsafe { self.data[i].assume_init_mut() };
            vp.mvp = m4 * vp.v;
        }
    }
}

pub struct TriangleBuffer {
    // lifespan of TriangleBuffer is tied to ActualVertextData
    pub point_addr: Vec<(usize, usize, usize)>, //  Index of triangle vertices , from the ActualVertextData Struct, for each triangle allowind points[point_addr.0] to get the actual Vec4
    pub normal_vector: Vec<Vec3>,               // normal vector for each triangle
    free: FreeRanges,                           // released ranges of triangles
}

impl TriangleBuffer {
    pub fn new(capacity: usize) -> TriangleBuffer {
        TriangleBuffer {
            point_addr: Vec::with_capacity(capacity),
            normal_vector: Vec::with_capacity(capacity),
            free: FreeRanges::new(),
        }
    }

    pub fn len(&self) -> usize {
        self.point_addr.len()
    }

    pub fn is_empty(&self) -> bool {
        self.point_addr.is_empty()
    }

    /// Reserves `count` contiguous triangles and returns the first index: a released
    /// range when one fits, new triangles at the end otherwise.
    pub fn alloc(&mut self, count: usize) -> usize {
        if let Some(start) = self.free.take(count) {
            return start;
        }
        let start = self.point_addr.len();
        self.point_addr.resize(start + count, (0, 0, 0));
        self.normal_vector.resize(start + count, Vec3::zeros());
        start
    }

    pub fn set_triangle(&mut self, idx: usize, v0: usize, v1: usize, v2: usize, normal: Vec3) {
        self.point_addr[idx] = (v0, v1, v2);
        self.normal_vector[idx] = normal;
    }

    /// Releases `count` triangles from `start`, so that [`Self::alloc`] can reuse them.
    pub fn release(&mut self, start: usize, count: usize) -> bool {
        if start + count > self.point_addr.len() || !self.free.release(start, count) {
            return false;
        }
        let len = self.free.trim(self.point_addr.len());
        self.point_addr.truncate(len);
        self.normal_vector.truncate(len);
        true
    }

    pub fn add_triangle(&mut self, v0: usize, v1: usize, v2: usize, normal: Vec3) -> usize {
        self.point_addr.push((v0, v1, v2));
        self.normal_vector.push(normal);

        self.point_addr.len() - 1
    }

    pub fn get_triangle(&self, idx: usize) -> (usize, usize, usize, &Vec3) {
        let (v0, v1, v2) = unsafe { self.point_addr.get_unchecked(idx) };

        let normal = unsafe { self.normal_vector.get_unchecked(idx) };
        (*v0, *v1, *v2, normal)
    }
}

#[cfg(test)]
mod tests {
    use nalgebra_glm::{vec3, Vec4};

    use super::{TriangleBuffer, VertexBuffer};

    #[test]
    fn alloc_grows_then_reuses_released_ranges() {
        let mut buffer: VertexBuffer<Vec4> = VertexBuffer::with_capacity(8);
        buffer.set_growable(false);
        assert_eq!(buffer.alloc(3), Some(0));
        assert_eq!(buffer.alloc(3), Some(3));
        assert_eq!(buffer.len(), 6);

        assert!(buffer.release(0, 3));
        assert_eq!(buffer.len(), 6);
        assert_eq!(buffer.free_count(), 3);
        // too large for the hole, and for what is left at the end
        assert_eq!(buffer.alloc(4), None);
        assert_eq!(buffer.alloc(2), Some(0));
        assert_eq!(buffer.alloc(2), Some(6));
        assert_eq!(buffer.len(), 8);
    }

    #[test]
    fn alloc_resets_the_vertices_it_hands_out() {
        let mut buffer: VertexBuffer<Vec4> = VertexBuffer::with_capacity(4);
        let start = buffer.alloc(2).unwrap();
        buffer.set_vertex(&Vec4::new(1.0, 2.0, 3.0, 1.0), start);
        assert!(buffer.release(start, 2));
        assert_eq!(buffer.len(), 0);
        let again = buffer.alloc(2).unwrap();
        assert_eq!(again, start);
        assert_eq!(*buffer.get_vertex(again), Vec4::zeros());
    }

    #[test]
    fn release_refuses_bad_ranges() {
        let mut buffer: VertexBuffer<Vec4> = VertexBuffer::with_capacity(8);
        buffer.alloc(4);
        assert!(!buffer.release(2, 4));
        assert!(buffer.release(0, 2));
        assert!(!buffer.release(1, 2));
        assert_eq!(buffer.len(), 4);
    }

    #[test]
    fn releasing_the_tail_shrinks_the_buffer() {
        let mut buffer: VertexBuffer<Vec4> = VertexBuffer::with_capacity(8);
        buffer.alloc(2);
        buffer.alloc(2);
        buffer.alloc(2);
        assert!(buffer.release(2, 2));
        assert!(buffer.release(4, 2));
        assert_eq!(buffer.len(), 2);
        assert_eq!(buffer.free_count(), 0);
        // single appends still land at the end
        assert_eq!(buffer.add_vertex(&Vec4::zeros()), 2);
    }

    #[test]
    fn a_growable_buffer_takes_what_does_not_fit() {
        let mut buffer: VertexBuffer<Vec4> = VertexBuffer::with_capacity(2);
        assert!(buffer.is_growable());
        let first = buffer.alloc(2).unwrap();
        buffer.set_vertex(&Vec4::new(1.0, 2.0, 3.0, 1.0), first);
        assert!(!buffer.is_full());

        assert_eq!(buffer.alloc(5), Some(2));
        assert_eq!(buffer.add_vertex(&Vec4::new(4.0, 5.0, 6.0, 1.0)), 7);
        assert_eq!(buffer.len(), 8);
        assert!(buffer.capacity() >= 8);
        // what was there before the growth is kept
        assert_eq!(*buffer.get_vertex(first), Vec4::new(1.0, 2.0, 3.0, 1.0));
        assert_eq!(*buffer.get_vertex(7), Vec4::new(4.0, 5.0, 6.0, 1.0));
    }

    #[test]
    fn a_fixed_buffer_keeps_its_capacity() {
        let mut buffer: VertexBuffer<Vec4> = VertexBuffer::with_capacity(2);
        buffer.set_growable(false);
        assert_eq!(buffer.alloc(3), None);
        assert_eq!(buffer.alloc(2), Some(0));
        assert!(buffer.is_full());
        assert_eq!(buffer.alloc(1), None);
        assert_eq!(buffer.capacity(), 2);
    }

    #[test]
    fn triangles_are_reused_after_release() {
        let mut buffer = TriangleBuffer::new(4);
        let a = buffer.alloc(2);
        let b = buffer.alloc(3);
        assert_eq!((a, b), (0, 2));
        buffer.set_triangle(1, 7, 8, 9, vec3(0.0, 0.0, 1.0));
        assert_eq!(buffer.get_triangle(1), (7, 8, 9, &vec3(0.0, 0.0, 1.0)));

        assert!(buffer.release(a, 2));
        assert!(!buffer.release(a, 2));
        assert_eq!(buffer.alloc(2), 0);
        assert!(buffer.release(b, 3));
        assert_eq!(buffer.len(), 2);
    }
}
