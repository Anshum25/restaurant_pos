"""Unit tests for the Saudi time helpers and the loss-prevention score (no site needed).

Run without a bench:  python -m unittest restaurant_pos.tests.test_saudi_time   (from the app folder)
"""

import unittest
from datetime import date

from restaurant_pos import saudi_time as st


def _minutes(hours):
	return round(hours * 60)


class TestSaudiTime(unittest.TestCase):
	def test_hijri_known_dates(self):
		# 1 Ramadan 1446 = 1 March 2025 and 1 Ramadan 1447 = 18 February 2026 (Umm al-Qura)
		self.assertEqual(st.hijri(date(2025, 3, 1)), (1446, 9, 1))
		self.assertEqual(st.hijri(date(2026, 2, 18)), (1447, 9, 1))

	def test_prayer_times_riyadh_summer(self):
		# Riyadh, 21 June 2025 (Umm al-Qura timetable): Fajr 03:34, Dhuhr 11:58, Maghrib 18:45, Isha 20:15
		pt = st.prayer_times(date(2025, 6, 21), st.DEFAULT_LAT, st.DEFAULT_LNG, 3, ramadan=False)
		for key, expected in (("fajr", "03:34"), ("dhuhr", "11:58"), ("maghrib", "18:45"), ("isha", "20:15")):
			h, m = map(int, expected.split(":"))
			self.assertLessEqual(abs(_minutes(pt[key]) - (h * 60 + m)), 6, key)
		self.assertTrue(pt["fajr"] < pt["dhuhr"] < pt["asr"] < pt["maghrib"] < pt["isha"])

	def test_isha_is_two_hours_after_maghrib_in_ramadan(self):
		pt = st.prayer_times(date(2026, 3, 1))  # inside Ramadan 1447
		self.assertAlmostEqual(pt["isha"] - pt["maghrib"], 2)

	def test_calendar(self):
		self.assertGreater(st.calendar_factor(date(2026, 2, 25)), 1.1)  # Ramadan
		self.assertAlmostEqual(st.calendar_factor(date(2026, 6, 10)), 1.0)
		names = [e[1] for e in st.calendar_events(date(2026, 2, 1), 60)]
		self.assertIn("Ramadan begins", names)
		self.assertIn("Eid al-Fitr", names)
		self.assertIn("Founding Day", names)

	def test_weekday_and_clock(self):
		self.assertEqual(st.weekday_sun0(date(2026, 11, 29)), 0)  # a Sunday
		self.assertEqual(st.clock(17.75), "17:45")
		self.assertEqual(st.clock(24.25), "00:15")


class TestRiskScore(unittest.TestCase):
	def test_outlier_scores_highest_and_period_length_does_not_inflate(self):
		try:
			from restaurant_pos.insights import risk_scores
		except ImportError:  # needs frappe on the path
			self.skipTest("frappe not installed")
		base = {"days": 20, "void_amt": 300, "disc_amt": 200, "reprints": 1, "cancels": 5}
		people = [dict(base), dict(base, void_amt=350), dict(base, void_amt=1500, disc_amt=900, reprints=12)]
		scores = risk_scores(people)
		self.assertEqual(max(scores), scores[2])
		# the same behaviour over a period 4x as long gives the same scores
		longer = [{k: v * 4 for k, v in p.items()} for p in people]
		self.assertEqual(risk_scores(longer), scores)
