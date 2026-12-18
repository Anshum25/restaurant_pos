"""Unit tests for finance_core (no Frappe needed): python -m unittest restaurant_pos.tests.test_finance_core"""

import unittest
from datetime import date

from restaurant_pos import finance_core as c


class TestPettyCash(unittest.TestCase):
	def test_drawer(self):
		self.assertEqual(c.drawer_effect("Expense", 50), -50)
		self.assertEqual(c.drawer_effect("Pay In", 20), 20)
		self.assertEqual(c.drawer_effect("Bank Deposit", -300), -300)
		mv = [{"movement_type": "Expense", "amount": 10, "status": "Posted"}, {"movement_type": "Pay In", "amount": 100, "status": "Posted"},
			  {"movement_type": "Pay Out", "amount": 30, "status": "Rejected"}]
		self.assertEqual(c.net_drawer(mv), 90)

	def test_problem(self):
		p = c.movement_problem
		self.assertIsNone(p("Expense", 40, 0, "Cashier", 100))
		self.assertEqual(p("Expense", 140, 0, "Cashier", 100), "needs_pin")
		self.assertIsNone(p("Expense", 140, 0, "Cashier", 100, has_pin=True))
		self.assertIsNone(p("Expense", 140, 0, "Manager", 100))
		self.assertIsNone(p("Bank Deposit", 5000, 0, "Cashier", 100))
		self.assertIn("more than 0", p("Expense", 0))
		self.assertIn("VAT", p("Expense", 10, 10))
		self.assertIn("drawer", p("Pay Out", 500, 0, "Manager", 0, drawer_cash=200))
		self.assertIsNone(p("Pay In", 500, 0, "Cashier", 0, drawer_cash=0))
		self.assertIn("Choose", p("Theft", 1))


class TestBank(unittest.TestCase):
	def test_parse_amount_date(self):
		self.assertEqual(c.parse_amount("1,234.50"), 1234.5)
		self.assertEqual(c.parse_amount("(20.00)"), -20)
		self.assertEqual(c.parse_amount("15-"), -15)
		self.assertIsNone(c.parse_amount("abc"))
		self.assertEqual(c.parse_date("17/12/2026"), date(2026, 12, 17))
		self.assertEqual(c.parse_date("2026-12-17 10:00:00"), date(2026, 12, 17))

	def test_parse_statement_amount(self):
		rows = c.parse_statement("Date,Description,Reference,Amount\n2026-12-01,Cash deposit,DEP1,1500\n2026-12-02,Fee,,-(5)\n,,,\n")
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0]["amount"], 1500)
		self.assertEqual(rows[0]["reference"], "DEP1")

	def test_parse_statement_debit_credit(self):
		rows = c.parse_statement("Value Date;Narration;Debit;Credit\n01/12/2026;MADA SETTLEMENT;;2,970.00\n02/12/2026;RENT;5000;\n")
		self.assertEqual([r["amount"] for r in rows], [2970, -5000])
		self.assertEqual(rows[0]["line_date"], date(2026, 12, 1))

	def test_import_key(self):
		a = c.import_key("O1", {"line_date": "2026-12-01", "amount": 10, "reference": " X  1"})
		b = c.import_key("O1", {"line_date": date(2026, 12, 1), "amount": 10.0, "reference": "x 1"})
		self.assertEqual(a, b)

	def test_match(self):
		lines = [{"name": "L1", "line_date": "2026-12-02", "amount": 1500}, {"name": "L2", "line_date": "2026-12-03", "amount": 2970},
				 {"name": "L3", "line_date": "2026-12-03", "amount": 77}, {"name": "L4", "line_date": "2026-12-20", "amount": 1500}]
		cands = [{"key": "DEP", "date": "2026-12-01", "amount": 1500, "kind": "deposit"},
				 {"key": "CARD", "date": "2026-12-02", "amount": 3000, "kind": "card"},
				 {"key": "DEP2", "date": "2026-12-04", "amount": 1500, "kind": "deposit"}]
		m = {x["line"]: x for x in c.match_bank(lines, cands, days=3, fee_pct=2)}
		self.assertEqual(m["L1"]["key"], "DEP")  # closest date, used once
		self.assertEqual(m["L2"]["key"], "CARD")
		self.assertEqual(m["L2"]["fee"], 30)
		self.assertNotIn("L3", m)
		self.assertNotIn("L4", m)  # DEP2 is 16 days away

	def test_fee_beyond_tolerance(self):
		m = c.match_bank([{"name": "L", "line_date": "2026-12-02", "amount": 2900}],
						 [{"key": "CARD", "date": "2026-12-02", "amount": 3000, "kind": "card"}], 3, 2)
		self.assertEqual(m, [])


class TestDayClose(unittest.TestCase):
	def setUp(self):
		self.ok = [c.check("Sales", "Open orders", "OK"), c.check("Cash", "Shifts", "Warning", 1)]
		self.bad = self.ok + [c.check("Cash", "Open shift", "Exception", 1)]

	def test_tally(self):
		self.assertEqual(c.tally(self.bad), (1, 1))

	def test_close(self):
		self.assertEqual(c.close_problem("Manager", self.ok), (None, False))
		self.assertIn("Only a Manager", c.close_problem("Cashier", self.ok)[0])
		p, need = c.close_problem("Manager", self.bad, "a long enough reason")
		self.assertIn("an Admin", p)
		self.assertTrue(need)
		self.assertIsNone(c.close_problem("Manager", self.bad, "a long enough reason", manager_may_override=True)[0])
		self.assertIn("write why", c.close_problem("Admin", self.bad, "short")[0])
		self.assertEqual(c.close_problem("Admin", self.bad, "the bank was closed today"), (None, True))
		self.assertIn("Close 2026-12-01 first", c.close_problem("Admin", self.ok, previous_open="2026-12-01")[0])


class TestBudget(unittest.TestCase):
	def test_lines(self):
		s = c.budget_line("net_sales", 30000, 14000, 0.5)
		self.assertEqual(s["pace"], 15000)
		self.assertEqual(s["status"], "Behind")
		self.assertEqual(c.budget_line("food_cost", 9000, 4000, 0.5)["status"], "On track")
		self.assertEqual(c.budget_line("food_cost", 9000, 5000, 0.5)["status"], "Behind")
		self.assertEqual(c.budget_line("net_sales", 0, 10)["status"], "No budget")
		self.assertIsNone(c.budget_line("net_sales", 0, 10)["pct"])


if __name__ == "__main__":
	unittest.main()
