import unittest
from datetime import datetime, timedelta

from utils import jalali as j


class JalaliTests(unittest.TestCase):
    def test_known_conversions(self):
        self.assertEqual(j.jalali_to_gregorian(1403, 1, 1), (2024, 3, 20))
        self.assertEqual(j.jalali_to_gregorian(1404, 1, 1), (2025, 3, 21))
        self.assertEqual(j.gregorian_to_jalali(2026, 12, 7), (1405, 9, 16))

    def test_roundtrip(self):
        for jy in range(1395, 1415):
            for jm in range(1, 13):
                for jd in (1, 15, 29):
                    g = j.jalali_to_gregorian(jy, jm, jd)
                    self.assertEqual(j.gregorian_to_jalali(*g), (jy, jm, jd))

    def test_leap_esfand_30(self):
        self.assertTrue(j.is_valid_jalali(1403, 12, 30))
        self.assertFalse(j.is_valid_jalali(1404, 12, 30))

    def test_invalid_input(self):
        for bad in ("", "abc", "1405-01-01", "1405/13/01", "1405/00/10",
                    "1405/07/31", "1405/02/32", "05/01/01"):
            with self.assertRaises(ValueError, msg=bad):
                j.parse_jalali_date(bad)
        for bad in ("", "25:00", "12:60", "9", "12:5", "ab:cd"):
            with self.assertRaises(ValueError, msg=bad):
                j.parse_time(bad)

    def test_persian_digits_accepted(self):
        self.assertEqual(j.parse_jalali_date("۱۴۰۵/۰۹/۱۶"), (1405, 9, 16))
        self.assertEqual(j.parse_time("۲۱:۳۰"), (21, 30))

    def test_past_rejected(self):
        now = datetime(2026, 12, 7, 12, 0, tzinfo=j.TEHRAN)
        with self.assertRaises(ValueError):
            j.build_schedule_datetime("1405/09/16", "11:59", now=now)
        with self.assertRaises(ValueError):
            j.build_schedule_datetime("1405/09/16", "12:00", now=now)
        with self.assertRaises(ValueError):
            j.build_schedule_datetime("1400/01/01", "10:00", now=now)

    def test_future_and_tehran_timezone(self):
        now = datetime(2026, 12, 7, 12, 0, tzinfo=j.TEHRAN)
        when = j.build_schedule_datetime("1405/09/16", "12:01", now=now)
        self.assertEqual(when.utcoffset(), timedelta(hours=3, minutes=30))
        self.assertEqual((when.year, when.month, when.day), (2026, 12, 7))
        self.assertEqual(j.format_datetime(when), "1405/09/16 - 12:01")

    def test_timestamp_conversion(self):
        dt = datetime(2026, 12, 7, 12, 0, tzinfo=j.TEHRAN)
        ts = dt.timestamp()
        self.assertEqual(j.timestamp_to_datetime(ts), dt)
        self.assertEqual(j.timestamp_to_datetime(ts * 1000), dt)
        self.assertEqual(j.format_date(j.timestamp_to_datetime(str(int(ts)))), "1405/09/16")
        self.assertIsNone(j.timestamp_to_datetime(None))
        self.assertIsNone(j.timestamp_to_datetime("x"))


if __name__ == "__main__":
    unittest.main()
