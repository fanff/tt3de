use nalgebra_glm::{Number, TVec2};

use crate::free_ranges::FreeRanges;

#[derive(Debug)]
pub struct UVBuffer<UVACC: Number> {
    pub uv_array: Vec<TVec2<UVACC>>,
    pub uv_size: usize,
    /// Released ranges, counted in triplets like `uv_size`.
    free: FreeRanges,
    /// Number of triplets a fixed buffer accepts.
    max_size: usize,
    growable: bool,
}

impl Default for UVBuffer<f32> {
    fn default() -> Self {
        Self::new(0)
    }
}
impl<UVACC: Number> UVBuffer<UVACC> {
    /// Create a new UVBuffer with room for `initial_capacity` triplets. It grows when it
    /// is full, unless [`Self::set_growable`] says otherwise.
    pub fn new(initial_capacity: usize) -> Self {
        UVBuffer {
            uv_array: Vec::with_capacity(initial_capacity * 3), // Each "UV" is a triplet
            uv_size: 0,
            free: FreeRanges::new(),
            max_size: initial_capacity,
            growable: true,
        }
    }

    /// `false` limits the buffer to the capacity it was created with: see
    /// [`Self::has_room`].
    pub fn set_growable(&mut self, growable: bool) {
        self.growable = growable;
    }

    pub fn is_growable(&self) -> bool {
        self.growable
    }

    /// Number of triplets the buffer was created for: the limit of a fixed buffer.
    pub fn capacity(&self) -> usize {
        self.max_size
    }

    /// `true` when `count` more contiguous triplets can be taken. Always the case for a
    /// growable buffer; the methods that add triplets do not check it themselves.
    pub fn has_room(&self, count: usize) -> bool {
        self.growable || self.free.can_take(count) || self.uv_size + count <= self.max_size
    }

    /// Reserves `count` contiguous UV triplets and returns the index of the first one:
    /// a released range when one fits, new triplets at the end otherwise.
    pub fn alloc(&mut self, count: usize) -> usize {
        if let Some(start) = self.free.take(count) {
            return start;
        }
        let start = self.uv_size;
        self.uv_size += count;
        self.uv_array.resize(self.uv_size * 3, TVec2::zeros());
        start
    }

    /// Writes the triplet `idx`, which must have been reserved.
    pub fn set_uv_triplet(
        &mut self,
        idx: usize,
        uva: &TVec2<UVACC>,
        uvb: &TVec2<UVACC>,
        uvc: &TVec2<UVACC>,
    ) {
        let base_idx = idx * 3;
        self.uv_array[base_idx] = *uva;
        self.uv_array[base_idx + 1] = *uvb;
        self.uv_array[base_idx + 2] = *uvc;
    }

    /// Releases `count` triplets from `start`, so that [`Self::alloc`] can reuse them.
    pub fn release(&mut self, start: usize, count: usize) -> bool {
        if start + count > self.uv_size || !self.free.release(start, count) {
            return false;
        }
        self.uv_size = self.free.trim(self.uv_size);
        self.uv_array.truncate(self.uv_size * 3);
        true
    }

    pub fn set_uv(&mut self, uv: &TVec2<UVACC>, idx: usize) {
        if idx < self.uv_array.len() {
            self.uv_array[idx] = *uv;
        } else {
            panic!("Index out of bounds");
        }
    }

    pub fn add_uv(&mut self, uva: &TVec2<UVACC>, uvb: &TVec2<UVACC>, uvc: &TVec2<UVACC>) -> usize {
        if self.uv_array.len() < (self.uv_size + 1) * 3 {
            self.uv_array.reserve(3); // Reserve additional space for three elements if needed
        }

        self.uv_array.push(*uva);
        self.uv_array.push(*uvb);
        self.uv_array.push(*uvc);

        let returned = self.uv_size;
        self.uv_size += 1;
        returned
    }

    pub fn get_uv(&self, idx: usize) -> (&TVec2<UVACC>, &TVec2<UVACC>, &TVec2<UVACC>) {
        let base_idx = idx * 3;
        (
            &self.uv_array[base_idx],
            &self.uv_array[base_idx + 1],
            &self.uv_array[base_idx + 2],
        )
    }

    pub fn clear(&mut self) {
        self.uv_size = 0;
        self.uv_array.clear(); // Clear the Vec, maintaining its capacity
        self.free.clear();
    }
}

#[cfg(test)]
mod tests {
    use nalgebra_glm::vec2;

    use super::UVBuffer;

    #[test]
    fn released_triplets_are_reused() {
        let mut buffer: UVBuffer<f32> = UVBuffer::new(4);
        let single = buffer.add_uv(&vec2(0.0, 0.0), &vec2(1.0, 0.0), &vec2(1.0, 1.0));
        let pair = buffer.alloc(2);
        let last = buffer.alloc(1);
        assert_eq!((single, pair, last), (0, 1, 3));
        buffer.set_uv_triplet(2, &vec2(0.1, 0.2), &vec2(0.3, 0.4), &vec2(0.5, 0.6));
        assert_eq!(buffer.get_uv(2).1, &vec2(0.3, 0.4));

        assert!(buffer.release(pair, 2));
        assert!(!buffer.release(pair, 2));
        assert_eq!(buffer.uv_size, 4);
        assert_eq!(buffer.alloc(2), 1);

        assert!(buffer.release(last, 1));
        assert_eq!(buffer.uv_size, 3);
        assert_eq!(buffer.uv_array.len(), 9);
        // a plain append lands after what is left
        assert_eq!(buffer.add_uv(&vec2(0.0, 0.0), &vec2(0.0, 0.0), &vec2(0.0, 0.0)), 3);
    }

    #[test]
    fn only_a_fixed_buffer_runs_out_of_room() {
        let mut buffer: UVBuffer<f32> = UVBuffer::new(4);
        assert!(buffer.has_room(100));
        buffer.set_growable(false);
        assert!(buffer.has_room(4));
        assert!(!buffer.has_room(5));

        let first = buffer.alloc(3);
        buffer.alloc(1);
        assert!(!buffer.has_room(1));
        // a released range counts as room, for what fits in it
        assert!(buffer.release(first, 3));
        assert!(buffer.has_room(3));
        assert!(!buffer.has_room(4));
    }
}
