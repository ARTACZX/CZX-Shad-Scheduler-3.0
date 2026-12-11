import unittest
from unittest import mock

from utils import persian


class PersianTests(unittest.TestCase):
    def setUp(self):
        persian.set_enabled(True)

    def test_returns_string_and_never_mutates_original(self):
        original = "سلام دنیا"
        copy = str(original)
        out = persian.fa(original)
        self.assertIsInstance(out, str)
        self.assertEqual(original, copy)

    @unittest.skipUnless(persian.AVAILABLE, "arabic-reshaper/python-bidi not installed")
    def test_shaping_changes_text(self):
        self.assertNotEqual(persian.fa("سلام"), "سلام")

    def test_fallback_when_dependencies_missing(self):
        with mock.patch.object(persian, "AVAILABLE", False):
            self.assertEqual(persian.fa("سلام"), "سلام")

    def test_disabled_returns_plain(self):
        persian.set_enabled(False)
        self.assertEqual(persian.fa("سلام"), "سلام")

    def test_non_string_input(self):
        self.assertEqual(persian.fa(123), "123")

    def test_digit_normalization(self):
        self.assertEqual(persian.normalize_digits("۱۴۰۵/٠٩"), "1405/09")
        self.assertEqual(persian.to_persian_digits("12"), "۱۲")


if __name__ == "__main__":
    unittest.main()
