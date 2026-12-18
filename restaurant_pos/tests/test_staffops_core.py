import unittest
from datetime import date, datetime

from restaurant_pos import staffops_core as c


class TestStaffOps(unittest.TestCase):
	def test_due(self):
		self.assertTrue(c.is_due("Daily", date(2026, 12, 18)))
		self.assertTrue(c.is_due("Weekly", date(2026, 12, 18), "Friday"))
		self.assertFalse(c.is_due("Weekly", date(2026, 12, 18), "Monday"))
		self.assertTrue(c.is_due("Monthly", date(2026, 11, 30), month_day=31))
		self.assertFalse(c.is_due("Monthly", date(2026, 12, 30), month_day=31))

	def test_range(self):
		self.assertTrue(c.out_of_range(7, 0, 5))
		self.assertFalse(c.out_of_range(3, 0, 5))
		self.assertTrue(c.out_of_range(55, 60, 0))
		self.assertFalse(c.out_of_range(99, 0, 0))
		self.assertTrue(c.out_of_range(-10, -25, -18))

	def test_score_and_finish(self):
		items = [{"task": "Fridge", "result": "Yes", "needs_value": 1, "value": 8, "min_value": 0, "max_value": 5, "critical": 1},
				 {"task": "Floor", "result": "Yes"}, {"task": "Lights", "result": "N/A"}]
		r = c.score(items)
		self.assertEqual((r["issues"], r["critical_failed"], r["status"], r["score"]), (1, 1, "Done with Issues", 50.0))
		self.assertIn("say what is wrong", c.finish_problem([{"task": "x", "result": "No"}]))
		self.assertIn("photo", c.finish_problem([{"task": "x", "result": "Yes", "needs_photo": 1}]))
		self.assertIsNone(c.finish_problem([{"task": "x", "result": "N/A", "needs_photo": 1}]))

	def test_attendance(self):
		s, e = c.shift_window(date(2026, 12, 18), "16:00:00", "01:00:00")
		self.assertEqual(e, datetime(2026, 12, 19, 1, 0))
		a = c.attendance(datetime(2026, 12, 18, 16, 25), datetime(2026, 12, 19, 1, 40), (s, e), break_minutes=30, grace=10, overtime_after=15)
		self.assertEqual((a["status"], a["late_minutes"], a["overtime_minutes"], a["worked_minutes"]), ("Late", 25, 40, 525))
		a = c.attendance(datetime(2026, 12, 18, 16, 5), datetime(2026, 12, 18, 18, 0), (s, e))
		self.assertEqual((a["status"], a["early_minutes"]), ("Half Day", 420))

	def test_roster_and_leave(self):
		sh = {"staff": "S1", "start": datetime(2026, 12, 18, 9), "end": datetime(2026, 12, 18, 17)}
		p = c.roster_problems(sh, [{"name": "R2", "staff": "S1", "start": datetime(2026, 12, 18, 16), "end": datetime(2026, 12, 18, 22)}],
							  [{"staff": "S1", "from_date": date(2026, 12, 17), "to_date": date(2026, 12, 19)}])
		self.assertEqual(len(p), 2)
		self.assertEqual(c.leave_days(date(2026, 12, 14), date(2026, 12, 20), ("Friday",)), 6)
		self.assertIsNotNone(c.leave_problem(date(2026, 12, 18), date(2026, 12, 20), [{"name": "L1", "from_date": date(2026, 12, 20), "to_date": date(2026, 12, 22)}]))

	def test_service(self):
		n = c.next_service(date(2026, 12, 1), 30)
		self.assertEqual(n, date(2026, 12, 31))
		self.assertEqual(c.service_state(n, date(2026, 12, 26)), "due soon")
		self.assertEqual(c.service_state(date(2026, 12, 1), date(2026, 12, 26)), "overdue")
		self.assertEqual(c.completion([{"status": "Done"}, {"status": "Missed"}])["completion"], 50.0)


if __name__ == "__main__":
	unittest.main()
