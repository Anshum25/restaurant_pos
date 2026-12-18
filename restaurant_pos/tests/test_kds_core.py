import unittest
from datetime import date

from restaurant_pos import kds_core as c


class TestKds(unittest.TestCase):
	def test_ticket_and_line(self):
		self.assertEqual(c.ticket_status([{"item_status": "Ready"}, {"item_status": "Queued"}]), "Preparing")
		self.assertEqual(c.ticket_status([{"item_status": "Queued"}, {"item_status": "Queued"}]), "New")
		self.assertEqual(c.ticket_status([{"item_status": "Ready"}, {"item_status": "Queued", "voided": 1}]), "Ready")
		self.assertEqual(c.ticket_status([{"item_status": "Served"}]), "Served")
		self.assertEqual(c.ticket_status([{"voided": 1}]), "Cancelled")
		self.assertEqual(c.line_status(["Ready", "Queued"]), "Sent")
		self.assertEqual(c.line_status(["Ready", "Served"]), "Ready")
		self.assertIsNotNone(c.item_move_problem("Served", "Queued"))
		self.assertIsNone(c.item_move_problem("Ready", "Preparing"))

	def test_sort_tokens(self):
		ks = [{"name": "a", "created_ms": 1}, {"name": "b", "created_ms": 5, "priority": 1}]
		self.assertEqual([k["name"] for k in sorted(ks, key=c.sort_key)], ["b", "a"])
		d = date(2026, 12, 18)
		self.assertEqual(c.next_token(57, date(2026, 12, 17), d), 1)
		self.assertEqual(c.next_token(57, d, d), 58)
		self.assertEqual(c.next_token(999, d, d), 1)
		self.assertTrue(c.needs_token("Takeaway", False, "Takeaway and delivery pickup"))
		self.assertFalse(c.needs_token("Dine-in", True, "Takeaway and delivery pickup"))
		self.assertEqual(c.token_state(["Ready", "Served"]), "Ready")
		self.assertEqual(c.token_state(["Ready", "Preparing"]), "Preparing")

	def test_routes(self):
		routes = [{"document": "KOT", "printer": "P1"}, {"document": "KOT", "station": "Bar", "printer": "P2", "copies": 2},
				  {"document": "Receipt", "printer": "P3"}]
		self.assertEqual(c.routes_for("KOT", "Bar", "Dine-in", routes), [("P2", 2)])
		self.assertEqual(c.routes_for("KOT", "Grill", "Dine-in", routes), [("P1", 1)])
		self.assertEqual(c.routes_for("Bill", None, "Dine-in", routes), [])

	def test_escpos(self):
		b = c.kot_escpos({"name": "K1", "station": "Grill", "table_name": "T4", "priority": 1, "token_no": 12,
						  "items": [{"qty": 2, "item_name": "Chicken mandi with extra long name to wrap around", "notes": "no salt"}]}, width=32)
		self.assertTrue(b.startswith(c.INIT) and b.endswith(c.CUT))
		self.assertIn(b"RUSH", b)
		self.assertIn(b"TOKEN 12", b)
		r = c.receipt_escpos({"outlet": "X", "items": [{"qty": 1, "item_name": "Tea", "amount": 5}], "total": 5}, drawer=True)
		self.assertIn(c.DRAWER, r)


if __name__ == "__main__":
	unittest.main()
