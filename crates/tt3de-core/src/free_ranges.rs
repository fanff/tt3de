//! Book-keeping of the holes left in an append-only buffer when elements are removed.

/// Free ranges of a buffer, kept sorted by start and merged when they touch.
///
/// The buffers of the engine hand out contiguous ranges (the vertices of a node, the
/// triangles of a polygon). When a node is removed its ranges are released here, and the
/// next allocation of a fitting size takes them back instead of growing the buffer.
#[derive(Debug, Default, Clone)]
pub struct FreeRanges {
    /// `(start, count)`, sorted by `start`; two ranges never overlap nor touch.
    ranges: Vec<(usize, usize)>,
}

impl FreeRanges {
    pub fn new() -> Self {
        Self { ranges: Vec::new() }
    }

    pub fn clear(&mut self) {
        self.ranges.clear();
    }

    pub fn is_empty(&self) -> bool {
        self.ranges.is_empty()
    }

    /// Total number of free elements.
    pub fn free_count(&self) -> usize {
        self.ranges.iter().map(|(_, count)| count).sum()
    }

    pub fn contains(&self, idx: usize) -> bool {
        self.ranges
            .iter()
            .any(|&(start, count)| idx >= start && idx < start + count)
    }

    /// `true` when [`Self::take`] would find a range of `count` elements.
    pub fn can_take(&self, count: usize) -> bool {
        count > 0 && self.ranges.iter().any(|&(_, free)| free >= count)
    }

    /// Takes `count` contiguous elements from the first range large enough (first fit).
    pub fn take(&mut self, count: usize) -> Option<usize> {
        if count == 0 {
            return None;
        }
        let pos = self.ranges.iter().position(|&(_, free)| free >= count)?;
        let (start, free) = self.ranges[pos];
        if free == count {
            self.ranges.remove(pos);
        } else {
            self.ranges[pos] = (start + count, free - count);
        }
        Some(start)
    }

    /// Marks `start..start + count` as free.
    ///
    /// Returns `false`, and changes nothing, when part of the range is already free
    /// (a double release).
    pub fn release(&mut self, start: usize, count: usize) -> bool {
        if count == 0 {
            return true;
        }
        let end = start + count;
        let pos = self.ranges.partition_point(|&(s, _)| s < start);
        if pos > 0 {
            let (prev_start, prev_count) = self.ranges[pos - 1];
            if prev_start + prev_count > start {
                return false;
            }
        }
        if pos < self.ranges.len() && self.ranges[pos].0 < end {
            return false;
        }
        let merge_prev = pos > 0 && {
            let (prev_start, prev_count) = self.ranges[pos - 1];
            prev_start + prev_count == start
        };
        let merge_next = pos < self.ranges.len() && self.ranges[pos].0 == end;
        match (merge_prev, merge_next) {
            (true, true) => {
                let next_count = self.ranges[pos].1;
                self.ranges[pos - 1].1 += count + next_count;
                self.ranges.remove(pos);
            }
            (true, false) => self.ranges[pos - 1].1 += count,
            (false, true) => {
                self.ranges[pos].0 = start;
                self.ranges[pos].1 += count;
            }
            (false, false) => self.ranges.insert(pos, (start, count)),
        }
        true
    }

    /// Gives back the free range at the end of a buffer of `len` elements, if there is
    /// one, and returns the new length. A buffer emptied this way goes back to zero.
    pub fn trim(&mut self, len: usize) -> usize {
        match self.ranges.last() {
            Some(&(start, count)) if start + count == len => {
                self.ranges.pop();
                start
            }
            _ => len,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::FreeRanges;

    #[test]
    fn take_on_empty_gives_nothing() {
        let mut free = FreeRanges::new();
        assert_eq!(free.take(1), None);
        assert_eq!(free.take(0), None);
    }

    #[test]
    fn released_range_is_taken_back_first_fit() {
        let mut free = FreeRanges::new();
        assert!(free.release(10, 4));
        assert!(free.release(20, 8));
        assert_eq!(free.take(6), Some(20));
        assert_eq!(free.take(4), Some(10));
        assert_eq!(free.take(2), Some(26));
        assert!(free.is_empty());
    }

    #[test]
    fn touching_ranges_merge() {
        let mut free = FreeRanges::new();
        assert!(free.release(0, 2));
        assert!(free.release(4, 2));
        assert_eq!(free.take(6), None);
        assert!(free.release(2, 2));
        assert_eq!(free.free_count(), 6);
        assert_eq!(free.take(6), Some(0));
    }

    #[test]
    fn double_release_is_refused() {
        let mut free = FreeRanges::new();
        assert!(free.release(4, 4));
        assert!(!free.release(4, 4));
        assert!(!free.release(6, 4));
        assert!(!free.release(2, 3));
        assert_eq!(free.free_count(), 4);
        assert!(free.contains(7));
        assert!(!free.contains(8));
    }

    #[test]
    fn trim_gives_back_the_tail() {
        let mut free = FreeRanges::new();
        free.release(2, 2);
        assert_eq!(free.trim(10), 10);
        free.release(6, 4);
        assert_eq!(free.trim(10), 6);
        assert_eq!(free.free_count(), 2);
        free.release(4, 2);
        assert_eq!(free.trim(6), 2);
        assert!(free.is_empty());
    }
}
