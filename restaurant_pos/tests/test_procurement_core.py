"""Unit tests for procurement_core (no Frappe needed): python -m unittest restaurant_pos.tests.test_procurement_core"""

import unittest
from datetime import date

from restaurant_pos import procurement_core as c

RULES = [
	{"document": "Material Request", "category": "", "up_to": 2000},
	{"document": "Material Request", "category": "Meat", "up_to": 500},
	{"document": "Purchase Order", "category": "", "up_to": 1000},
	{"document": "Purchase Order", "category": "Dry", "up_to": 300, "enabled": 0},
]


class TestApproval(unittest.TestCase):
	def lines(self, *x):
		return [{"category": cat, "qty": q, "rate": r} for cat, q, r in x]

	def test_admin_and_roles(self):
		self.assertIsNone(c.approval_problem("Admin", "Purchase Order", self.lines(("Meat", 1000, 99)), []))
		self.assertIn("Manager or Admin", c.approval_problem("Cashier", "Purchase Order", [], RULES))

	def test_own_request(self):
		self.assertIn("own request", c.approval_problem("Manager", "Material Request", self.lines(("Veg", 1, 1)), RULES, "S1", "S1"))

	def test_category_limit(self):
		p = c.approval_problem
		self.assertIsNone(p("Manager", "Material Request", self.lines(("Meat", 10, 50), ("Veg", 100, 10)), RULES, "S1", "S2"))
		self.assertIn("Meat comes to 510.00", p("Manager", "Material Request", self.lines(("Meat", 10, 51)), RULES, "S1", "S2"))
		self.assertIn("Veg comes to 2001.00", p("Manager", "Material Request", self.lines(("Veg", 2001, 1)), RULES, "S1", "S2"))
		# each category within its own limit, together above the all-purchases limit
		self.assertIn("total of 2100.00", p("Manager", "Material Request", self.lines(("Meat", 4, 100), ("Veg", 1700, 1)), RULES, "S1", "S2"))

	def test_po_rules_and_disabled(self):
		p = c.approval_problem
		self.assertIsNone(p("Manager", "Purchase Order", self.lines(("Dry", 10, 90)), RULES))  # disabled Dry rule: All applies
		self.assertIn("above the Manager limit", p("Manager", "Purchase Order", self.lines(("Dry", 11, 100)), RULES))
		self.assertIn("no approval rule", p("Manager", "Purchase Order", self.lines(("Dry", 1, 1)), RULES[:2]))

	def test_category_only_rules(self):
		rules = [{"document": "Purchase Order", "category": "Veg", "up_to": 100}]
		self.assertIsNone(c.approval_problem("Manager", "Purchase Order", self.lines(("Veg", 10, 10)), rules))
		self.assertIn("Only an Admin can approve Meat", c.approval_problem("Manager", "Purchase Order", self.lines(("Meat", 1, 1)), rules))


class TestBudget(unittest.TestCase):
	def test_status(self):
		s = c.budget_status({"": 10000, "Meat": 3000, "Dry": 500}, {"Meat": 2500, "Veg": 4000}, {"Meat": 600, "Veg": 100})
		by = {x["category"]: x for x in s}
		self.assertEqual(set(by), {"", "Meat"})  # Dry untouched by this order
		self.assertEqual(by["Meat"]["over"], 100)
		self.assertEqual(by[""]["spent"], 6500)
		self.assertEqual(by[""]["over"], 0)


class TestQuotes(unittest.TestCase):
	items = [{"item": "RICE", "qty": 10}, {"item": "OIL", "qty": 2}]

	def test_compare(self):
		lines = [
			{"supplier": "A", "item": "RICE", "rate": 5, "delivery_days": 2},
			{"supplier": "A", "item": "OIL", "rate": 20},
			{"supplier": "B", "item": "RICE", "rate": 4.5},
			{"supplier": "B", "item": "OIL", "rate": 25, "available": 0},
			{"supplier": "C", "item": "RICE", "rate": 4.5, "delivery_days": 1},
			{"supplier": "C", "item": "OIL", "rate": 21, "valid_until": "2026-12-01"},  # expired
		]
		r = c.compare_quotes(self.items, lines, date(2026, 12, 17))
		self.assertEqual(r["items"]["RICE"]["best"], "B")  # same rate as C: shorter delivery wins? B has 0 days
		self.assertEqual(r["items"]["OIL"]["best"], "A")
		self.assertEqual(r["split_total"], 85)
		self.assertEqual(r["best_full"], ("A", 90))
		self.assertFalse(r["suppliers"]["B"]["full"])

	def test_tie_on_delivery(self):
		lines = [{"supplier": "Z", "item": "RICE", "rate": 4, "delivery_days": 3}, {"supplier": "Y", "item": "RICE", "rate": 4, "delivery_days": 1}]
		self.assertEqual(c.compare_quotes(self.items[:1], lines)["items"]["RICE"]["best"], "Y")

	def test_no_offers(self):
		r = c.compare_quotes(self.items, [])
		self.assertIsNone(r["items"]["RICE"]["best"])
		self.assertIsNone(r["best_full"])


class TestInvoices(unittest.TestCase):
	def test_clean_no(self):
		self.assertEqual(c.clean_invoice_no(" inv-00 12/a "), "INV0012A")

	def test_duplicates(self):
		ex = [
			{"name": "SI1", "supplier": "A", "invoice_no": "INV-12", "amount": 100, "invoice_date": "2026-12-10"},
			{"name": "SI2", "supplier": "A", "invoice_no": "INV-13", "amount": 250, "invoice_date": "2026-12-15"},
			{"name": "SI3", "supplier": "B", "invoice_no": "inv12", "amount": 250, "invoice_date": "2026-12-15"},
		]
		self.assertEqual(c.duplicates("A", "inv 12", 999, "2026-12-17", ex), (["SI1"], []))
		self.assertEqual(c.duplicates("A", "INV-99", 250, "2026-12-17", ex), ([], ["SI2"]))
		self.assertEqual(c.duplicates("A", "INV-99", 250, "2026-12-19", ex), ([], []))

	def test_match(self):
		lines = [
			{"item": "RICE", "ordered_rate": 5, "received_qty": 10, "invoiced_qty": 10, "invoiced_rate": 5},
			{"item": "OIL", "ordered_rate": 20, "received_qty": 2, "invoiced_qty": 2, "invoiced_rate": 19},
		]
		r = c.match_invoice(lines, header_net=88)
		self.assertEqual((r["result"], r["net"], r["difference"]), ("Matched", 88, 0))

	def test_mismatch(self):
		lines = [
			{"item": "RICE", "item_name": "Rice", "ordered_rate": 5, "received_qty": 8, "invoiced_qty": 10, "invoiced_rate": 5.5},
		]
		r = c.match_invoice(lines, header_net=55)
		self.assertEqual(r["result"], "Mismatch")
		self.assertEqual(r["difference"], 15)  # 55 billed vs 8 x 5 = 40
		self.assertEqual(len(r["lines"][0]["problems"]), 2)
		self.assertEqual(c.match_invoice(lines, qty_tol=25, rate_tol=10)["result"], "Matched")
		self.assertIn("add up", c.match_invoice(lines, qty_tol=25, rate_tol=10, header_net=60)["problems"][0])


class TestPrices(unittest.TestCase):
	def test_anomaly(self):
		self.assertIsNone(c.price_anomaly(11, [10, 10], 10))
		self.assertEqual(c.price_anomaly(12, [10, 10, 10], 10), {"average": 10, "change": 20})
		self.assertIsNone(c.price_anomaly(12, [], 10))
		self.assertIsNone(c.price_anomaly(12, [10], 0))

	def test_score(self):
		self.assertEqual(c.supplier_score(100, 100, 100, 100), 100)
		self.assertEqual(c.supplier_score(50, 100), 75)
		self.assertIsNone(c.supplier_score())


if __name__ == "__main__":
	unittest.main()
