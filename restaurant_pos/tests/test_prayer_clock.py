"""The prayer windows must sit on the restaurant's clock, whatever clock the bench is on.

This is a regression test for prayer times reading "Done" before they had happened: the cached rows
carry a time zone that the prayer-times API inferred from the outlet's coordinates, and anchoring a
window to it moved every window by the difference between that zone and Saudi Arabia's.

Frappe is stubbed, so this runs without a bench.
"""

import sys
import types
import unittest
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

RIYADH = ZoneInfo("Asia/Riyadh")
DAY = date(2026, 12, 8)
# what the cache holds for that day: Saudi wall-clock times
TIMES = {"fajr": "05:17", "dhuhr": "11:52", "asr": "14:48", "maghrib": "17:10", "isha": "18:40"}


def _install_frappe_stub(stored_timezone, site_timezone):
	"""A frappe just complete enough for restaurant_pos.prayer to import and read the cache."""

	class _Dict(dict):
		__getattr__ = dict.get

	db = types.SimpleNamespace(
		get_value=lambda dt, filters, fields=None, as_dict=False: _Dict(
			{**TIMES, "timezone": stored_timezone, "source": "AlAdhan (Umm al-Qura)"}
		),
	)
	frappe = types.ModuleType("frappe")
	frappe._ = lambda s, *a, **k: s
	frappe._dict = _Dict
	frappe.db = db
	frappe.get_cached_doc = lambda dt, name=None: _Dict(
		{"latitude": 24.7136, "longitude": 46.6753, "prayer_automation": 1,
		 "pre_prayer_minutes": 15, "prayer_window_minutes": 20, "bounce_minutes": 25,
		 "hold_delivery_in_prayer": 1, "fire_batch_size": 3, "fire_stagger_minutes": 2}
	)
	frappe.get_all = lambda *a, **k: []
	frappe.log_error = lambda *a, **k: None
	frappe.whitelist = lambda *a, **k: (lambda fn: fn)
	frappe.enqueue = lambda *a, **k: None
	frappe.throw = lambda msg, *a, **k: (_ for _ in ()).throw(Exception(msg))

	# frappe.utils
	utils = types.ModuleType("frappe.utils")
	utils.add_days = lambda d, n: d + timedelta(days=n)
	utils.cint = lambda v: int(v or 0)
	utils.flt = lambda v, *a: float(v or 0)
	utils.getdate = lambda v=None: v if isinstance(v, date) else DAY
	utils.nowdate = lambda: DAY.isoformat()
	utils.now_datetime = lambda: datetime.now()
	utils.get_system_timezone = lambda: site_timezone
	frappe.utils = utils

	for name in ("frappe", "frappe.utils"):
		sys.modules.pop(name, None)
	sys.modules["frappe"] = frappe
	sys.modules["frappe.utils"] = utils
	sys.modules.pop("restaurant_pos.prayer", None)
	import restaurant_pos.prayer as prayer

	return prayer


def _dhuhr(prayer):
	wins, _cfg = prayer.windows("OUTLET-1", around=DAY)  # the stubbed day, not the real one
	return next(w for w in wins if w.prayer == "dhuhr" and w.adhan.date() == DAY)


class TestPrayerClock(unittest.TestCase):
	def setUp(self):
		self._saved = {k: sys.modules.get(k) for k in ("frappe", "frappe.utils", "restaurant_pos.prayer")}

	def tearDown(self):
		for k, v in self._saved.items():
			if v is None:
				sys.modules.pop(k, None)
			else:
				sys.modules[k] = v

	def test_window_is_riyadh_wall_clock_whatever_the_cache_says(self):
		expected = datetime(2026, 12, 8, 11, 52, tzinfo=RIYADH).timestamp()
		for stored in ("Asia/Riyadh", "Asia/Kolkata", "Europe/London", "", None):
			prayer = _install_frappe_stub(stored, "Asia/Riyadh")
			with self.subTest(stored_timezone=stored):
				self.assertEqual(_dhuhr(prayer).adhan.timestamp(), expected)

	def test_window_does_not_move_with_the_sites_time_zone(self):
		expected = datetime(2026, 12, 8, 11, 52, tzinfo=RIYADH).timestamp()
		for site in ("Asia/Riyadh", "Asia/Kolkata", "America/New_York"):
			prayer = _install_frappe_stub("Asia/Kolkata", site)
			with self.subTest(site_timezone=site):
				self.assertEqual(_dhuhr(prayer).adhan.timestamp(), expected)

	def test_a_bench_on_indian_time_no_longer_shifts_a_window_by_two_and_a_half_hours(self):
		prayer = _install_frappe_stub("Asia/Kolkata", "Asia/Kolkata")
		got = _dhuhr(prayer).adhan.timestamp()
		wrong = datetime(2026, 12, 8, 11, 52, tzinfo=ZoneInfo("Asia/Kolkata")).timestamp()
		self.assertNotEqual(got, wrong)
		self.assertEqual(got - wrong, 2.5 * 3600)

	def test_phases_run_pre_then_prayer_then_bounce(self):
		prayer = _install_frappe_stub("Asia/Kolkata", "Asia/Riyadh")
		w = _dhuhr(prayer)
		self.assertLess(w.pre, w.adhan)
		self.assertLess(w.adhan, w.end)
		self.assertLess(w.end, w.bounce_end)
		self.assertEqual(w.tz, "Asia/Riyadh")

	def test_phase_at_given_instants_from_an_indian_bench(self):
		# "Done" (no phase) must only come after the rush, on the Riyadh clock, even on a bench on Indian time
		prayer = _install_frappe_stub("Asia/Kolkata", "Asia/Kolkata")
		ist = ZoneInfo("Asia/Kolkata")
		at = lambda h, m: datetime(2026, 12, 8, h, m, tzinfo=RIYADH).astimezone(ist)  # noqa: E731
		self.assertIsNone(prayer.phase("OUTLET-1", now=at(9, 30)).phase)  # Dhuhr 11:52 still ahead
		self.assertEqual(prayer.phase("OUTLET-1", now=at(11, 40)).phase, "pre")
		self.assertEqual(prayer.phase("OUTLET-1", now=at(12, 0)).phase, "prayer")
		self.assertEqual(prayer.phase("OUTLET-1", now=at(12, 20)).phase, "bounce")
		self.assertIsNone(prayer.phase("OUTLET-1", now=at(12, 40)).phase)  # done: past 11:52 + 20 + 25


if __name__ == "__main__":
	unittest.main()
