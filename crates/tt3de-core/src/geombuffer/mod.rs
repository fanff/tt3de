use std::collections::BTreeSet;

#[derive(Debug, Clone, Copy)]
pub struct GeomReferences {
    pub node_id: usize,
    pub material_id: usize,
    pub transparent: bool,
}

#[derive(Debug)]
pub struct Point {
    pub geom_ref: GeomReferences,
    pub point_start: usize,
    pub uv_idx: usize,
}

#[derive(Debug)]
pub struct Points {
    pub geom_ref: GeomReferences,

    /// start index of the points in the vertex buffer
    pub point_start: usize,
    /// number of points
    pub point_count: usize,
    pub uv_idx: usize,
}

#[derive(Debug)]
pub struct Line {
    /// deprecated
    pub geom_ref: GeomReferences,
    pub p_start: usize,
    pub uv_start: usize,
}

#[derive(Debug, Clone, Copy)]
pub struct Polygon {
    pub geom_ref: GeomReferences,
    pub p_start: usize,
    pub p_count: usize,
    pub uv_start: usize,
    pub triangle_start: usize,
    pub triangle_count: usize,
}

impl Polygon {
    pub fn new(
        geom_ref: GeomReferences,
        p_start: usize,
        p_count: usize,
        uv_start: usize,
        triangle_start: usize,
        triangle_count: usize,
    ) -> Self {
        Self {
            geom_ref,
            p_start,
            p_count,
            uv_start,
            triangle_start,
            triangle_count,
        }
    }
    pub fn default() -> Self {
        Self {
            geom_ref: GeomReferences {
                node_id: 0,
                material_id: 0,
                transparent: false,
            },
            p_start: 0,
            p_count: 0,
            uv_start: 0,
            triangle_start: 0,
            triangle_count: 0,
        }
    }
}

#[derive(Debug)]
pub enum GeomElement {
    // 2D elements
    Points2D(Points),
    Rect2D(Points),
    Line2D(Points),
    Polygon2D(Polygon),

    // 3D elements
    Point3D(Point),
    Line3D(Points),
    Polygon3D(Polygon),

    /// Slot of a removed geometry: draws nothing until an `add_*` call reuses it.
    Empty,
}
pub struct GeometryBuffer {
    pub max_size: usize,
    pub content: Box<[GeomElement]>,
    pub current_size: usize,
    /// Slots below `current_size` that hold [`GeomElement::Empty`]; reused lowest first.
    free: BTreeSet<usize>,
}

impl GeometryBuffer {
    pub fn new(max_size: usize) -> Self {
        let content = vec![Polygon::default(); max_size]
            .into_iter()
            .map(GeomElement::Polygon2D)
            .collect::<Vec<_>>()
            .into_boxed_slice();
        Self {
            max_size,
            content,
            current_size: 0,
            free: BTreeSet::new(),
        }
    }

    pub fn clear(&mut self) {
        self.current_size = 0;
        self.free.clear();
    }

    /// `true` when the `add_*` methods have no slot left: they then add nothing.
    pub fn is_full(&self) -> bool {
        self.free.is_empty() && self.current_size >= self.max_size
    }

    /// Number of geometries in use.
    pub fn used_count(&self) -> usize {
        self.current_size - self.free.len()
    }

    /// Removes a geometry: it is not drawn any more and its slot is free for the next
    /// `add_*` call. The vertices it referenced are not touched.
    ///
    /// Returns `false` for a slot that is not in use.
    pub fn remove(&mut self, geom_idx: usize) -> bool {
        if geom_idx >= self.current_size || self.free.contains(&geom_idx) {
            return false;
        }
        self.content[geom_idx] = GeomElement::Empty;
        self.free.insert(geom_idx);
        while self.current_size > 0 && self.free.remove(&(self.current_size - 1)) {
            self.current_size -= 1;
        }
        true
    }

    /// Stores `elem` in a free slot, or at the end. When the buffer is full nothing is
    /// stored and `current_size` is returned, which is not a valid index.
    fn insert(&mut self, elem: GeomElement) -> usize {
        if let Some(geom_idx) = self.free.pop_first() {
            self.content[geom_idx] = elem;
            return geom_idx;
        }
        if self.current_size >= self.max_size {
            return self.current_size;
        }
        self.content[self.current_size] = elem;
        self.current_size += 1;
        self.current_size - 1
    }
    pub fn add_line2d(
        &mut self,
        p_start: usize,
        point_count: usize,
        uv_start: usize,
        node_id: usize,
        material_id: usize,
        transparent: bool,
    ) -> usize {
        let elem = GeomElement::Line2D(Points {
            geom_ref: GeomReferences {
                node_id,
                material_id,
                transparent,
            },
            point_start: p_start,
            point_count: point_count,
            uv_idx: uv_start,
        });

        self.insert(elem)
    }
    pub fn add_rect2d(
        &mut self,
        top_left: usize,
        uv_start: usize,
        node_id: usize,
        material_id: usize,
        transparent: bool,
    ) -> usize {
        let elem = GeomElement::Rect2D(Points {
            geom_ref: GeomReferences {
                node_id,
                material_id,
                transparent,
            },
            point_start: top_left,
            point_count: 2,
            uv_idx: uv_start,
        });

        self.insert(elem)
    }
    pub fn add_points_2d(
        &mut self,
        point_start: usize,
        point_count: usize,
        uv_idx: usize,
        node_id: usize,
        material_id: usize,
        transparent: bool,
    ) -> usize {
        let elem = GeomElement::Points2D(Points {
            geom_ref: GeomReferences {
                node_id,
                material_id,
                transparent,
            },
            point_start,
            point_count: point_count,
            uv_idx,
        });

        self.insert(elem)
    }
    pub fn add_point_3d(
        &mut self,
        pidx: usize,
        uv_idx: usize,
        node_id: usize,
        material_id: usize,
        transparent: bool,
    ) -> usize {
        let elem = GeomElement::Point3D(Point {
            geom_ref: GeomReferences {
                node_id,
                material_id,
                transparent,
            },
            point_start: pidx,
            uv_idx,
        });

        self.insert(elem)
    }

    pub fn add_line3d(
        &mut self,
        p_start: usize,
        point_count: usize,
        node_id: usize,
        material_id: usize,
        uv_start: usize,
        transparent: bool,
    ) -> usize {
        let elem = GeomElement::Line3D(Points {
            geom_ref: GeomReferences {
                node_id,
                material_id,
                transparent,
            },
            point_start: p_start,
            point_count: point_count,
            uv_idx: uv_start,
        });

        self.insert(elem)
    }

    pub fn add_polygon2d(
        &mut self,
        p_start: usize,
        p_count: usize,
        uv_start: usize,
        triangle_start: usize,
        triangle_count: usize,
        node_id: usize,
        material_id: usize,
        transparent: bool,
    ) -> usize {
        let elem = GeomElement::Polygon2D(Polygon {
            geom_ref: GeomReferences {
                node_id,
                material_id,
                transparent,
            },
            p_start,
            p_count,
            uv_start,
            triangle_start,
            triangle_count,
        });

        self.insert(elem)
    }

    pub fn add_polygon_3d(
        &mut self,
        p_start: usize,
        p_count: usize,
        uv_start: usize,
        triangle_start: usize,
        triangle_count: usize,
        node_id: usize,
        material_id: usize,
        transparent: bool,
    ) -> usize {
        let elem = GeomElement::Polygon3D(Polygon {
            geom_ref: GeomReferences {
                node_id,
                material_id,
                transparent,
            },
            p_start,
            p_count,
            uv_start,
            triangle_start,
            triangle_count,
        });

        self.insert(elem)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn add(buffer: &mut GeometryBuffer) -> usize {
        buffer.add_points_2d(0, 1, 0, 0, 0, false)
    }

    #[test]
    fn removed_slot_is_reused_lowest_first() {
        let mut buffer = GeometryBuffer::new(8);
        let ids: Vec<usize> = (0..5).map(|_| add(&mut buffer)).collect();
        assert_eq!(ids, vec![0, 1, 2, 3, 4]);

        assert!(buffer.remove(3));
        assert!(buffer.remove(1));
        assert!(matches!(buffer.content[1], GeomElement::Empty));
        assert_eq!(buffer.current_size, 5);
        assert_eq!(buffer.used_count(), 3);

        assert_eq!(add(&mut buffer), 1);
        assert_eq!(add(&mut buffer), 3);
        assert_eq!(add(&mut buffer), 5);
    }

    #[test]
    fn removing_the_tail_shrinks_the_buffer() {
        let mut buffer = GeometryBuffer::new(8);
        for _ in 0..4 {
            add(&mut buffer);
        }
        assert!(buffer.remove(2));
        assert!(buffer.remove(3));
        assert_eq!(buffer.current_size, 2);
        assert_eq!(buffer.used_count(), 2);
    }

    #[test]
    fn remove_refuses_unused_slots() {
        let mut buffer = GeometryBuffer::new(8);
        add(&mut buffer);
        add(&mut buffer);
        assert!(!buffer.remove(2));
        assert!(buffer.remove(0));
        assert!(!buffer.remove(0));
    }

    #[test]
    fn a_full_buffer_takes_geometries_again_after_a_removal() {
        let mut buffer = GeometryBuffer::new(2);
        add(&mut buffer);
        add(&mut buffer);
        assert!(buffer.is_full());
        assert_eq!(add(&mut buffer), 2);
        assert_eq!(buffer.current_size, 2);

        assert!(buffer.remove(0));
        assert!(!buffer.is_full());
        assert_eq!(add(&mut buffer), 0);
    }
}
