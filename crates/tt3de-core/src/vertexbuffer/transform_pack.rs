use std::collections::BTreeSet;

use nalgebra_glm::{Mat4, Vec3};

use crate::growth::grown_capacity;

/// How a 3D node turns to the camera, whatever the rotation of its transform.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Billboard {
    /// The node keeps the rotation of its transform.
    #[default]
    Off,
    /// The node stays upright: it turns around its own Y axis only, so that its X axis
    /// is level on the screen. For characters and trees standing on a floor.
    Upright,
    /// The node is parallel to the screen: its X axis goes right and its Y axis goes up,
    /// also when the camera looks up or down. For particles, halos and labels.
    Screen,
}

pub struct TransformPack {
    pub model_transforms: Vec<Mat4>,
    /// One per node, see [`TransformPack::set_node_billboard`].
    billboards: Vec<Billboard>,
    /// Number of nodes whose billboard is not [`Billboard::Off`].
    billboard_count: usize,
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
            billboards: vec![Billboard::Off; max_node],
            billboard_count: 0,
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
        self.billboards.fill(Billboard::Off);
        self.billboard_count = 0;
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
        // The next node that takes this slot starts without a billboard.
        self.set_node_billboard(node_id, Billboard::Off);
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
            self.billboards.resize(self.max_node_count, Billboard::Off);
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

    /// Makes the 3D geometry of a node turn to the camera at each frame, in place of the
    /// rotation of its transform. Its position and its scale are kept. Returns `false`
    /// for a node that is not in the pack.
    pub fn set_node_billboard(&mut self, node_id: usize, billboard: Billboard) -> bool {
        if node_id >= self.max_node_count {
            return false;
        }
        let previous = std::mem::replace(&mut self.billboards[node_id], billboard);
        match (previous == Billboard::Off, billboard == Billboard::Off) {
            (true, false) => self.billboard_count += 1,
            (false, true) => self.billboard_count -= 1,
            _ => {}
        }
        true
    }

    pub fn get_node_billboard(&self, node_id: usize) -> Billboard {
        self.billboards
            .get(node_id)
            .copied()
            .unwrap_or(Billboard::Off)
    }

    /// The model-view matrix of a 3D node: `view_matrix_3d * model`, with the rotation
    /// replaced for a billboard node (see [`Billboard`]).
    #[inline]
    pub fn model_view_3d(&self, node_id: usize) -> Mat4 {
        self.billboard_model_view_3d(node_id)
            .unwrap_or_else(|| self.view_matrix_3d * self.model_transforms[node_id])
    }

    /// The model-view matrix of a billboard node, `None` for a node that is not one.
    #[inline]
    pub fn billboard_model_view_3d(&self, node_id: usize) -> Option<Mat4> {
        if self.billboard_count == 0 {
            return None;
        }
        match self.billboards[node_id] {
            Billboard::Off => None,
            billboard => Some(billboard_model_view(
                &(self.view_matrix_3d * self.model_transforms[node_id]),
                billboard,
            )),
        }
    }

    /// Model and view matrices to give to `apply_mvp` for a 3D node: the two of the pack,
    /// or the billboard model-view matrix and the identity.
    #[inline]
    pub fn model_and_view_3d(&self, node_id: usize) -> (Mat4, Mat4) {
        match self.billboard_model_view_3d(node_id) {
            Some(model_view) => (model_view, Mat4::identity()),
            None => (self.model_transforms[node_id], self.view_matrix_3d),
        }
    }
}

/// `model_view` with its rotation replaced: the position (last column) and the scale of
/// each axis (length of the first three columns) are kept.
fn billboard_model_view(model_view: &Mat4, billboard: Billboard) -> Mat4 {
    let axis = |col: usize| model_view.fixed_view::<3, 1>(0, col).into_owned();
    let (x, y, z) = (axis(0), axis(1), axis(2));
    let (scale_x, scale_y, scale_z) = (x.norm(), y.norm(), z.norm());

    // In view space the screen is the XY plane: X to the right, Y up.
    let mut right = Vec3::new(1.0, 0.0, 0.0);
    let mut up = Vec3::new(0.0, 1.0, 0.0);
    if billboard == Billboard::Upright && scale_y > f32::EPSILON {
        // Keep the Y axis of the node, and choose the level X axis that is square to it.
        let node_up = y / scale_y;
        let level = node_up.cross(&Vec3::new(0.0, 0.0, 1.0));
        // Seen from the end of its Y axis (camera straight above), the node has no level
        // direction: it is drawn parallel to the screen.
        if level.norm() > 1e-4 {
            right = level.normalize();
            up = node_up;
        }
    }
    let forward = right.cross(&up);

    let mut result = *model_view;
    result
        .fixed_view_mut::<3, 1>(0, 0)
        .copy_from(&(right * scale_x));
    result
        .fixed_view_mut::<3, 1>(0, 1)
        .copy_from(&(up * scale_y));
    result
        .fixed_view_mut::<3, 1>(0, 2)
        .copy_from(&(forward * scale_z));
    result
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

    mod billboards {
        use nalgebra_glm::{rotate_x, rotate_y, scale, translate, vec3, vec4, Mat4, Vec3, Vec4};

        use super::super::{Billboard, TransformPack};

        fn close(a: Vec3, b: Vec3) -> bool {
            (a - b).norm() < 1e-4
        }

        /// Where the model-view matrix of `node` puts a point of the node, in view space.
        fn in_view(pack: &TransformPack, node: usize, point: Vec3) -> Vec3 {
            (pack.model_view_3d(node) * vec4(point.x, point.y, point.z, 1.0)).xyz()
        }

        /// A camera turned by `yaw` then `pitch`, at the origin.
        fn view(yaw: f32, pitch: f32) -> Mat4 {
            let rotation = rotate_x(&rotate_y(&Mat4::identity(), yaw), pitch);
            rotation.try_inverse().unwrap()
        }

        #[test]
        fn a_node_without_billboard_keeps_the_plain_model_view() {
            let mut pack = TransformPack::new(4);
            let model = translate(&Mat4::identity(), &vec3(1.0, 2.0, 3.0));
            let node = pack.add_node_transform(model);
            pack.view_matrix_3d = view(0.7, 0.2);
            assert_eq!(pack.model_view_3d(node), pack.view_matrix_3d * model);
            assert_eq!(pack.billboard_model_view_3d(node), None);

            // also when another node is a billboard
            let other = pack.add_node_transform(Mat4::identity());
            assert!(pack.set_node_billboard(other, Billboard::Screen));
            assert_eq!(pack.model_view_3d(node), pack.view_matrix_3d * model);
            assert_eq!(pack.model_and_view_3d(node), (model, pack.view_matrix_3d));
        }

        #[test]
        fn a_screen_billboard_is_parallel_to_the_screen_at_its_place_and_size() {
            let mut pack = TransformPack::new(4);
            // turned any way, 2 wide and 3 high
            let model = scale(
                &rotate_y(&translate(&Mat4::identity(), &vec3(1.0, 0.5, 6.0)), 1.1),
                &vec3(2.0, 3.0, 1.0),
            );
            let node = pack.add_node_transform(model);
            pack.set_node_billboard(node, Billboard::Screen);
            pack.view_matrix_3d = view(0.4, -0.3);

            let origin = in_view(&pack, node, vec3(0.0, 0.0, 0.0));
            let plain: Vec4 = pack.view_matrix_3d * model * vec4(0.0, 0.0, 0.0, 1.0);
            assert!(close(origin, plain.xyz()), "the place of the node is kept");
            assert!(close(
                in_view(&pack, node, vec3(1.0, 0.0, 0.0)) - origin,
                vec3(2.0, 0.0, 0.0)
            ));
            assert!(close(
                in_view(&pack, node, vec3(0.0, 1.0, 0.0)) - origin,
                vec3(0.0, 3.0, 0.0)
            ));
        }

        #[test]
        fn an_upright_billboard_stays_vertical_when_the_camera_looks_down() {
            let mut pack = TransformPack::new(4);
            let model = scale(
                &rotate_y(&translate(&Mat4::identity(), &vec3(0.0, 0.0, 5.0)), 2.0),
                &vec3(2.0, 3.0, 1.0),
            );
            let node = pack.add_node_transform(model);
            pack.set_node_billboard(node, Billboard::Upright);
            let pitch = -0.5;
            pack.view_matrix_3d = view(0.9, pitch);

            let origin = in_view(&pack, node, vec3(0.0, 0.0, 0.0));
            // its X axis is level on the screen, whatever the yaw of the camera
            assert!(close(
                in_view(&pack, node, vec3(1.0, 0.0, 0.0)) - origin,
                vec3(2.0, 0.0, 0.0)
            ));
            // its Y axis is the up of the world, seen by a camera that looks down
            let world_up = (pack.view_matrix_3d * vec4(0.0, 1.0, 0.0, 0.0)).xyz();
            assert!(close(
                in_view(&pack, node, vec3(0.0, 1.0, 0.0)) - origin,
                world_up * 3.0
            ));
            assert!(world_up.z.abs() > 0.1, "the camera does look down");

            // level camera: the same as a screen billboard
            pack.view_matrix_3d = view(0.9, 0.0);
            let upright = pack.model_view_3d(node);
            pack.set_node_billboard(node, Billboard::Screen);
            assert!((upright - pack.model_view_3d(node)).norm() < 1e-4);
        }

        #[test]
        fn seen_from_straight_above_an_upright_billboard_faces_the_screen() {
            let mut pack = TransformPack::new(4);
            let node = pack.add_node_transform(Mat4::identity());
            pack.set_node_billboard(node, Billboard::Upright);
            pack.view_matrix_3d = view(0.0, -std::f32::consts::FRAC_PI_2);
            let origin = in_view(&pack, node, vec3(0.0, 0.0, 0.0));
            assert!(close(
                in_view(&pack, node, vec3(0.0, 1.0, 0.0)) - origin,
                vec3(0.0, 1.0, 0.0)
            ));
        }

        #[test]
        fn the_billboard_of_a_removed_node_is_not_given_to_the_next_one() {
            let mut pack = TransformPack::new(4);
            let node = pack.add_node_transform(Mat4::identity());
            pack.set_node_billboard(node, Billboard::Upright);
            assert_eq!(pack.get_node_billboard(node), Billboard::Upright);

            pack.remove_node_transform(node);
            let again = pack.add_node_transform(Mat4::identity());
            assert_eq!(again, node);
            assert_eq!(pack.get_node_billboard(again), Billboard::Off);
            assert_eq!(pack.billboard_model_view_3d(again), None);
            assert!(!pack.set_node_billboard(99, Billboard::Screen));
        }
    }
}
