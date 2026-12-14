"""Pure function tests. No Tk root or SQLite connection required."""
import unittest

from meal_app.db import BusinessError
from meal_app.presentation import cents_from_text


class Amount(unittest.TestCase):
    def test_01_zero(self):
        self.assertEqual(cents_from_text('0'), 0)

    def test_02_cent(self):
        self.assertEqual(cents_from_text('0.01'), 1)

    def test_03_tenths(self):
        self.assertEqual(cents_from_text('1.2'), 120)

    def test_04_whole(self):
        self.assertEqual(cents_from_text('27'), 2700)

    def test_05_max(self):
        self.assertEqual(cents_from_text('92233720368547758.07'), (1 << 63) - 1)

    def test_06_over_max(self):
        self.assertRaises(BusinessError, cents_from_text, '92233720368547758.08')

    def test_07_negative(self):
        self.assertRaises(BusinessError, cents_from_text, '-0.01')

    def test_08_empty(self):
        self.assertRaises(BusinessError, cents_from_text, '')

    def test_09_invalid(self):
        self.assertRaises(BusinessError, cents_from_text, 'abc')

    def test_10_not_a_number(self):
        self.assertRaises(BusinessError, cents_from_text, 'NaN')

    def test_11_infinite(self):
        self.assertRaises(BusinessError, cents_from_text, 'Infinity')

    def test_12_sub_cent(self):
        self.assertRaises(BusinessError, cents_from_text, '0.001')

    def test_13_excess_precision(self):
        self.assertRaises(BusinessError, cents_from_text, '1.' + '0'*27 + '1')
