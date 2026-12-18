"""Unit tests for reservations_core (no Frappe needed): python -m unittest restaurant_pos.tests.test_reservations_core"""

import unittest

from restaurant_pos import reservations_core as c


class TestDeposit(unittest.TestCase):
	def test_outcome(self):
		o = c.deposit_outcome
		self.assertEqual(o("Cancelled", "2026-12-20 20:00:00", "2026-12-19 19:00:00", 24), "Refund")
		self.assertEqual(o("Cancelled", "2026-12-20 20:00:00", "2026-12-20 10:00:00", 24), "Forfeit")
		self.assertEqual(o("No-show", "2026-12-20 20:00:00", None), "Forfeit")
		self.assertEqual(o("No-show", "2026-12-20 20:00:00", None, forfeit_no_show=False), "Refund")
		self.assertIsNone(o("Seated", "2026-12-20 20:00:00", None))

	def test_problem(self):
		self.assertIn("more than 0", c.deposit_problem(0, "Booked", ""))
		self.assertIn("Cancelled", c.deposit_problem(50, "Cancelled", ""))
		self.assertIn("applied", c.deposit_problem(50, "Booked", "Applied"))
		self.assertIsNone(c.deposit_problem(50, "Booked", "Held"))


class TestWait(unittest.TestCase):
	def test_free_table(self):
		w = c.estimate_waits([{"name": "A", "party_size": 2}], [{"capacity": 4, "free": True}])
		self.assertEqual(w, {"A": 0})

	def test_queue(self):
		tables = [{"capacity": 2, "busy_minutes": 60}, {"capacity": 4, "busy_minutes": 10}, {"capacity": 2, "busy_minutes": 30}]
		w = c.estimate_waits([{"name": "A", "party_size": 2}, {"name": "B", "party_size": 2}, {"name": "C", "party_size": 4},
							  {"name": "D", "party_size": 2}], tables, avg_turn=75)
		self.assertEqual(w["A"], 15)  # 75-60
		self.assertEqual(w["B"], 45)  # 75-30
		self.assertEqual(w["C"], 65)  # 75-10
		self.assertEqual(w["D"], 90)  # first 2-top again: 15 + 75

	def test_too_big(self):
		self.assertIsNone(c.estimate_waits([{"name": "A", "party_size": 9}], [{"capacity": 4, "free": True}])["A"])


class TestRates(unittest.TestCase):
	def test_rates(self):
		r = c.rates([{"status": s} for s in ("Completed", "Seated", "No-show", "Cancelled", "Booked")])
		self.assertEqual(r["came"], 2)
		self.assertEqual(r["conversion"], 40.0)
		self.assertEqual(r["no_show_rate"], 25.0)
		self.assertEqual(r["cancel_rate"], 20.0)
		self.assertEqual(c.rates([])["conversion"], 0)


if __name__ == "__main__":
	unittest.main()
