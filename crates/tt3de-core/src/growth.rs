//! Growth of the buffers of the engine.
//!
//! Every buffer is created with a capacity. By default a buffer that runs out of room
//! grows; a buffer made fixed with its `set_growable(false)` keeps its capacity and
//! refuses what does not fit, so that the memory it uses is known in advance.

/// Capacity a growable buffer takes when it must hold `needed` elements: at least twice
/// the current one, so that adding elements one by one stays cheap.
pub fn grown_capacity(capacity: usize, needed: usize) -> usize {
    needed.max(capacity.saturating_mul(2)).max(8)
}

#[cfg(test)]
mod tests {
    use super::grown_capacity;

    #[test]
    fn capacity_doubles_or_fits_the_request() {
        assert_eq!(grown_capacity(0, 1), 8);
        assert_eq!(grown_capacity(16, 17), 32);
        assert_eq!(grown_capacity(16, 100), 100);
    }
}
