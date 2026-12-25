use std::collections::BTreeSet;

use nalgebra_glm::{Mat4, Vec3};

use crate::growth::grown_capacity;

pub struct TransformPack {
    pub model_transforms: Vec<Mat4>,
    pub view_matrix_2d: Mat4,
    pub view_matrix_3d: Mat4,
    pub projection_matrix_3d: Mat4,
    pub environment_light: Vec3,

    /// Number of transforms that fit; it changes when a growable pack grows.
    pub max_node_count: usize,
    pub current_count: usize,
    /// Take more room when full.
    growable: bool,
    /// Slots below `current_count` whose node was removed; reused lowest first.
    free: BTreeSet<usize>,
}

impl TransformPack {
    /// A pack with room for `max_node` transforms. It grows when it is full, unless
    /// [`Self::set_growable`] says otherwise.
    pub fn new(max_node: usize) -> Self {
        let v3 = Vec3::zeros();
        let node_tr = vec![Mat4::identity(); max_node];

        TransformPack {
            model_transforms: node_tr,
            view_matrix_2d: Mat4::identity(),
            view_matrix_3d: Mat4::identity(),
            projection_matrix_3d: Mat4::identity(),
            environment_light: v3,
            max_node_count: max_node,
            current_count: 0,
            growable: true,
            free: BTreeSet::new(),
        }
    }

    /// `false` keeps the capacity as it is: a full pack then takes no new transform.
    pub fn set_growable(&mut self, growable: bool) {
        self.growable = growable;
    }

    pub fn is_growable(&self) -> bool {
        self.growable
    }

    pub fn clear(&mut self) {
        self.current_count = 0;
        self.free.clear();
    }

    /// `true` when [`Self::add_node_transform`] has no slot left, which only happens to
    /// a fixed pack.
    pub fn is_full(&self) -> bool {
        !self.growable && self.free.is_empty() && self.current_count >= self.max_node_count
    }

    /// Number of transforms in use.
    pub fn used_count(&self) -> usize {
        self.current_count - self.free.len()
    }

    /// Frees the slot of a removed node, for a later [`Self::add_node_transform`].
    ///
    /// Returns `false` for a slot that is not in use.
    pub fn remove_node_transform(&mut self, node_id: usize) -> bool {
        if node_id >= self.current_count || self.free.contains(&node_id) {
            return false;
        }
        self.free.insert(node_id);
        while self.current_count > 0 && self.free.remove(&(self.current_count - 1)) {
            self.current_count -= 1;
        }
        true
    }

    pub fn add_node_transform(&mut self, m4: Mat4) -> usize {
        if let Some(node_id) = self.free.pop_first() {
            self.model_transforms[node_id] = m4;
            return node_id;
        }
        if self.current_count >= self.max_node_count {
            if !self.growable {
                return self.current_count;
            }
            self.max_node_count = grown_capacity(self.max_node_count, self.current_count + 1);
            self.model_transforms
                .resize(self.max_node_count, Mat4::identity());
        }
        self.model_transforms[self.current_count] = m4;
        self.current_count += 1;
        self.current_count - 1
    }

    pub fn set_node_transform(&mut self, node_id: usize, m4: Mat4) {
        self.model_transforms[node_id] = m4;
    }

    pub fn get_node_transform(&self, node_id: usize) -> &Mat4 {
        &self.model_transforms[node_id]
    }
}

#[cfg(test)]
mod tests {
    use nalgebra_glm::Mat4;

    use super::TransformPack;

    #[test]
    fn removed_slots_are_reused_lowest_first() {
        let mut pack = TransformPack::new(4);
        pack.set_growable(false);
        for _ in 0..4 {
            pack.add_node_transform(Mat4::identity());
        }
        assert!(pack.is_full());
        // full: the returned id is not a valid slot
        assert_eq!(pack.add_node_transform(Mat4::identity()), 4);

        assert!(pack.remove_node_transform(2));
        assert!(pack.remove_node_transform(0));
        assert!(!pack.remove_node_transform(0));
        assert!(!pack.remove_node_transform(9));
        assert_eq!(pack.used_count(), 2);
        assert!(!pack.is_full());

        let moved = Mat4::new_scaling(3.0);
        assert_eq!(pack.add_node_transform(moved), 0);
        assert_eq!(pack.get_node_transform(0), &moved);
        assert_eq!(pack.add_node_transform(Mat4::identity()), 2);
        assert!(pack.is_full());
    }

    #[test]
    fn a_growable_pack_takes_more_transforms_than_its_first_capacity() {
        let mut pack = TransformPack::new(2);
        let moved = Mat4::new_scaling(3.0);
        assert_eq!(pack.add_node_transform(moved), 0);
        for expected in 1..20 {
            assert!(!pack.is_full());
            assert_eq!(pack.add_node_transform(Mat4::identity()), expected);
        }
        assert_eq!(pack.used_count(), 20);
        assert!(pack.max_node_count >= 20);
        assert_eq!(pack.get_node_transform(0), &moved);
    }

    #[test]
    fn removing_the_last_slots_shrinks_the_count() {
        let mut pack = TransformPack::new(4);
        for _ in 0..3 {
            pack.add_node_transform(Mat4::identity());
        }
        assert!(pack.remove_node_transform(1));
        assert!(pack.remove_node_transform(2));
        assert_eq!(pack.current_count, 1);
        assert_eq!(pack.used_count(), 1);
    }
}
