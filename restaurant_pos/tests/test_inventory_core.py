"""Unit tests for inventory_core (no Frappe needed): python -m unittest restaurant_pos.tests.test_inventory_core"""

import unittest
from datetime import date

from restaurant_pos import inventory_core as c


class TestCount(unittest.TestCase):
	def test_rows_and_totals(self):
		rows, t = c.count_rows([
			{"item": "RICE", "system_qty": 10, "counted_qty": 8.5, "valuation_rate": 6},  # short 1.5 = -9
			{"item": "OIL", "system_qty": 4, "counted_qty": 5, "valuation_rate": 12.345},  # over 1 = +12.35
			{"item": "SALT", "system_qty": 2, "counted_qty": None, "valuation_rate": 1},  # not counted
			{"item": "SUGAR", "system_qty": 3, "counted_qty": 3, "valuation_rate": 4},
		])
		self.assertEqual([r["variance_qty"] for r in rows], [-1.5, 1, 0, 0])
		self.assertEqual([r["variance_value"] for r in rows], [-9, 12.35, 0, 0])
		self.assertEqual(t["counted"], 3)
		self.assertEqual(t["lines_with_variance"], 2)
		self.assertEqual((t["shortage_value"], t["excess_value"], t["net_value"], t["abs_value"]), (-9, 12.35, 3.35, 21.35))

	def test_float_noise_is_not_a_variance(self):
		rows, t = c.count_rows([{"item": "X", "system_qty": 0.1 + 0.2, "counted_qty": 0.3, "valuation_rate": 1}])
		self.assertEqual(rows[0]["variance_qty"], 0)
		self.assertEqual(t["lines_with_variance"], 0)

	def test_negative_count(self):
		with self.assertRaises(ValueError):
			c.count_rows([{"item": "X", "system_qty": 1, "counted_qty": -1}])

	def test_count_from_negative_system_stock(self):
		rows, _t = c.count_rows([{"item": "X", "system_qty": -2, "counted_qty": 1, "valuation_rate": 5}])
		self.assertEqual((rows[0]["variance_qty"], rows[0]["variance_value"]), (3, 15))

	def test_approval(self):
		p = c.approval_problem
		self.assertIsNone(p("Admin", 10**6, 0, "S1", "S1"))
		self.assertIn("Manager or Admin", p("Cashier", 1, 100, "S1", "S2"))
		self.assertIn("own count", p("Manager", 1, 100, "S1", "S1"))
		self.assertIsNone(p("Manager", 100, 100, "S1", "S2"))
		self.assertIn("Admin must approve", p("Manager", 100.01, 100, "S1", "S2"))
		self.assertIn("Admin must approve", p("Manager", 0, 0, "S1", "S2"))

	def test_variance_pct(self):
		self.assertEqual(c.variance_pct(-1.5, 10), -15)
		self.assertIsNone(c.variance_pct(1, 0))


class TestLots(unittest.TestCase):
	lots = [
		{"name": "L1", "received_on": "2026-12-01", "qty": 10},
		{"name": "L2", "received_on": "2026-12-08", "qty": 10},
		{"name": "L3", "received_on": "2026-12-15", "qty": 5},
	]

	def test_fifo_remaining(self):
		self.assertEqual(c.lots_remaining(self.lots, 12), {"L3": 5, "L2": 7, "L1": 0})
		self.assertEqual(c.lots_remaining(self.lots, 30), {"L3": 5, "L2": 10, "L1": 10})  # 5 belong to no lot
		self.assertEqual(c.lots_remaining(self.lots, -3), {"L3": 0, "L2": 0, "L1": 0})
		self.assertEqual(c.lots_remaining([], 5), {})

	def test_same_day_lots_are_stable(self):
		lots = [{"name": "A", "received_on": "2026-12-01", "qty": 4}, {"name": "B", "received_on": "2026-12-01", "qty": 4}]
		self.assertEqual(c.lots_remaining(lots, 5), {"B": 4, "A": 1})

	def test_expiry(self):
		today = date(2026, 12, 17)
		self.assertEqual(c.expiry_state("2026-12-16", today), ("Expired", -1))
		self.assertEqual(c.expiry_state("2026-12-17", today), ("Expiring", 0))
		self.assertEqual(c.expiry_state("2026-12-20", today, 3), ("Expiring", 3))
		self.assertEqual(c.expiry_state("2026-12-21", today, 3), ("OK", 4))
		self.assertEqual(c.expiry_state(None, today), (None, None))
		self.assertEqual(c.default_expiry("2026-12-17", 5), date(2026, 12, 22))
		self.assertIsNone(c.default_expiry("2026-12-17", 0))


class TestQC(unittest.TestCase):
	today = date(2026, 12, 17)

	def test_pass_partial_fail(self):
		self.assertEqual(c.qc_line(10)["result"], "Pass")
		r = c.qc_line(10, 2, "Damaged")
		self.assertEqual((r["accepted"], r["rejected"], r["result"], r["problems"]), (8, 2, "Partial", []))
		r = c.qc_line(10, 10, "Warm")
		self.assertEqual((r["accepted"], r["result"]), (0, "Fail"))

	def test_rejection_rules(self):
		self.assertIn("reason", c.qc_line(10, 2)["problems"][0])
		self.assertTrue(c.qc_line(10, 11, "x")["problems"])
		self.assertTrue(c.qc_line(10, -1)["problems"])

	def test_temperature(self):
		self.assertIn("temperature", c.qc_line(5, temp_check=True, max_temp=5)["problems"][0])
		self.assertEqual(c.qc_line(5, temperature=4, temp_check=True, max_temp=5)["problems"], [])
		self.assertIn("above the limit", c.qc_line(5, temperature=-12, temp_check=True, max_temp=-18)["problems"][0])
		# all rejected: no reading needed
		self.assertEqual(c.qc_line(5, 5, "warm", temp_check=True, max_temp=5)["problems"], [])

	def test_shelf_life_on_arrival(self):
		self.assertIn("Expires in 2 days", c.qc_line(5, expiry="2026-12-19", today=self.today, min_days=3)["problems"][0])
		self.assertEqual(c.qc_line(5, expiry="2026-12-20", today=self.today, min_days=3)["problems"], [])


class TestIssue(unittest.TestCase):
	def test_merge(self):
		self.assertEqual(c.merge_lines([("A", 1), ("B", 2), ("A", 0.5), ("C", 0), (None, 3), ("B", -1)]), [("A", 1.5), ("B", 2)])

	def test_purposes(self):
		self.assertEqual(set(c.ISSUE_PURPOSES), {"Staff meal", "Complimentary", "Wastage"})


if __name__ == "__main__":
	unittest.main()
