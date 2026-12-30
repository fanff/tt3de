# -*- coding: utf-8 -*-


import unittest
from tt3de.tt3de import find_glyph_indices_py, get_glyph_set, glyph_indices


class Test_DrawBuffer(unittest.TestCase):
    def test_find_glyph(self):
        self.assertEqual(find_glyph_indices_py(" "), 1)
        self.assertEqual(find_glyph_indices_py("2"), 18)
        self.assertEqual(find_glyph_indices_py("E"), 37)
        self.assertEqual(find_glyph_indices_py("X"), 56)
        self.assertEqual(find_glyph_indices_py("k"), 75)

        self.assertEqual(find_glyph_indices_py("~"), 94)
        self.assertEqual(find_glyph_indices_py("▀"), 95)
        self.assertEqual(find_glyph_indices_py("█"), 103)

    def test_upper_half_of_the_table_is_not_wrapped(self):
        self.assertEqual(find_glyph_indices_py("╰"), 230)
        self.assertEqual(find_glyph_indices_py("★"), 217)

    def test_every_glyph_of_the_table_is_found_at_its_index(self):
        for index, glyph in enumerate(get_glyph_set()):
            self.assertEqual(find_glyph_indices_py(glyph), index)

    def test_unknown_glyph_raises(self):
        with self.assertRaises(ValueError) as ctx:
            find_glyph_indices_py("é")
        self.assertIn("é", str(ctx.exception))

    def test_glyph_indices_of_a_string(self):
        ramp = " .:-=+*#%@"
        self.assertEqual(
            glyph_indices(ramp), [find_glyph_indices_py(ch) for ch in ramp]
        )
        self.assertEqual(glyph_indices(""), [])
        self.assertEqual(glyph_indices("─│"), [127, 129])
        with self.assertRaises(ValueError):
            glyph_indices("abc€")
