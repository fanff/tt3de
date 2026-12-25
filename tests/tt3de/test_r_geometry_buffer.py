# -*- coding: utf-8 -*-
import unittest


from tt3de.tt3de import GeometryBufferPy

from tests.tt3de.test_utils import assertPolygon3DEqual


class Test_GeometryBuffer(unittest.TestCase):
    def test_empty(self):
        geom_buffer = GeometryBufferPy(32)
        self.assertEqual(geom_buffer.geometry_count(), 0)
        geom_buffer.clear()
        self.assertEqual(geom_buffer.geometry_count(), 0)

    def test_add_point_3d(self):
        """Test adding a single point and verify buffer contents."""
        geom_buffer = GeometryBufferPy(10)
        self.assertEqual(geom_buffer.geometry_count(), 0)
        pidx = 0
        uv_idx = 0
        node_id = 100
        material_id = 200
        geom_buffer.add_point_3d(pidx, uv_idx, node_id, material_id)

        # Access the raw content if possible to verify or check content_idx increase
        self.assertEqual(geom_buffer.geometry_count(), 1)
        geom_buffer.clear()
        self.assertEqual(geom_buffer.geometry_count(), 0)

    def test_add_line3d(self):
        """Test adding a line and check for correct buffer update."""
        geom_buffer = GeometryBufferPy(10)
        geom_buffer.clear()

        start_vertext_idx = 0
        uv_start = 0
        node_id = 101
        material_id = 201
        geom_buffer.add_line3d(
            start_vertext_idx,
            2,
            uv_start,
            node_id,
            material_id,
        )

        self.assertEqual(geom_buffer.geometry_count(), 1)
        geom_buffer.clear()
        self.assertEqual(geom_buffer.geometry_count(), 0)

    def test_add_polygon3D(self):
        """Test adding a triangle and verify its addition to the buffer."""
        geom_buffer = GeometryBufferPy(10)

        geom_buffer.clear()

        node_id = 102
        material_id = 202
        uv_idx = 3
        geom_buffer.add_polygon_3d(
            0,
            3,
            uv_idx,
            0,
            1,
            node_id,
            material_id,
        )

        self.assertEqual(geom_buffer.geometry_count(), 1)

        geom_buffer.clear()
        self.assertEqual(geom_buffer.geometry_count(), 0)
        elem0 = geom_buffer.get_element(0)
        assertPolygon3DEqual(
            elem0,
            {
                "_type": "Polygon3D",
                "geom_ref": {
                    "material_id": 202,
                    "node_id": 102,
                    "transparent": False,
                },
                "p_start": 0,
                "triangle_count": 1,
                "uv_start": 3,
            },
        )

    def test_add_polygon2D(self):
        """Test adding a triangle and verify its addition to the buffer."""
        geom_buffer = GeometryBufferPy(10)
        geom_buffer.clear()

        node_id = 102
        material_id = 202

        geom_buffer.add_polygon2d(
            2,
            3,
            32,
            0,
            23,
            node_id,
            material_id,
        )

        self.assertEqual(geom_buffer.geometry_count(), 1)
        elem0 = geom_buffer.get_element(0)
        self.assertEqual(
            elem0,
            {
                "_type": "Polygon2D",
                "geom_ref": {
                    "material_id": 202,
                    "node_id": 102,
                    "transparent": False,
                },
                "p_start": 2,
                "triangle_count": 23,
                "uv_start": 32,
            },
        )

        #
        geom_buffer.clear()
        self.assertEqual(geom_buffer.geometry_count(), 0)

    def test_buffer_grows_past_its_first_size(self):
        geom_buffer = GeometryBufferPy(10)
        for i in range(100):  # Add more items than the initial size
            self.assertEqual(geom_buffer.add_point_3d(0, 0, 100, 200), i)

        self.assertEqual(geom_buffer.geometry_count(), 100)
        self.assertGreaterEqual(geom_buffer.capacity(), 100)
        geom_buffer.clear()
        self.assertEqual(geom_buffer.geometry_count(), 0)

    def test_fixed_buffer_overflow_raises(self):
        geom_buffer = GeometryBufferPy(10, growable=False)
        for i in range(10):
            geom_buffer.add_point_3d(0, 0, 100, 200)
        with self.assertRaisesRegex(RuntimeError, "geometry buffer is full"):
            geom_buffer.add_point_3d(0, 0, 100, 200)

        self.assertEqual(geom_buffer.geometry_count(), 10)
        self.assertEqual(geom_buffer.capacity(), 10)
        geom_buffer.clear()
        self.assertEqual(geom_buffer.geometry_count(), 0)
