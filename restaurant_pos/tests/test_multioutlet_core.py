import unittest

from restaurant_pos import multioutlet_core as c


class TestMultiOutlet(unittest.TestCase):
	def test_sells_and_price(self):
		self.assertTrue(c.sells("", "A", False, None))
		self.assertFalse(c.sells("", "A", True, None))
		self.assertTrue(c.sells("", "A", True, {"listed": 1}))
		self.assertFalse(c.sells("B", "A", False, None))
		self.assertFalse(c.sells("", "A", True, {"listed": 1, "unavailable": 1, "override_status": "Active"}))
		self.assertEqual(c.price(20, {"override_status": "Active", "rate": 22}), 22)
		self.assertEqual(c.price(20, {"override_status": "Pending Approval", "rate": 30}), 20)

	def test_override(self):
		self.assertEqual(c.override_decision(20, 21.5, 10, True), "Active")
		self.assertEqual(c.override_decision(20, 25, 10, True), "Pending Approval")
		self.assertEqual(c.override_decision(20, 0, 10, True, unavailable=True), "Active")
		with self.assertRaises(ValueError):
			c.override_decision(20, 21, 10, False)

	def test_publication(self):
		self.assertEqual(c.publication_status(["Published", "Failed"]), "Partly Failed")
		self.assertEqual(c.publication_status(["Published"]), "Published")
		self.assertEqual(c.publication_status(["Failed"]), "Failed")

	def test_transfer(self):
		self.assertIsNone(c.move_problem("Requested", "Approved"))
		self.assertIsNotNone(c.move_problem("Received", "Dispatched"))
		self.assertIn("same company", c.transfer_problem("A", "B", "X", "Y", [{"qty": 1}]))
		r = c.receive([{"item": "Rice", "qty_sent": 10, "qty_received": 9, "rate": 5}, {"item": "Oil", "qty_sent": 2, "rate": 10}])
		self.assertEqual((r["status"], r["variance_value"], r["transfer_value"]), ("Received with Variance", 5.0, 70.0))
		with self.assertRaises(ValueError):
			c.receive([{"item": "Rice", "qty_sent": 1, "qty_received": 2}])

	def test_demand_rollup(self):
		d = c.demand([{"item": "R", "outlet": "A", "qty": 2, "supplier": "S", "material_request": "M1"},
					  {"item": "R", "outlet": "B", "qty": 3, "supplier": "S", "material_request": "M2"}])
		self.assertEqual((d[0]["qty"], d[0]["outlets"], d[0]["requests"]), (5, {"A": 2, "B": 3}, ["M1", "M2"]))
		r = c.rollup([{"outlet": "A", "sales": 10}, {"outlet": "B", "sales": 5}, {"outlet": "C", "sales": 1}],
					 {"A": {"region": "N"}, "B": {"region": "N"}, "C": {"region": "S"}}, "region")
		self.assertEqual((r[0]["key"], r[0]["sales"], r[0]["outlets"]), ("N", 15, 2))

	def test_diff(self):
		ch = c.diff({"rate": 10.0, "item_name": "Tea", "modified": 1, "variants": [{"rate": 1}]},
					{"rate": 12, "item_name": "Tea", "modified": 2, "variants": [{"rate": 2}]})
		self.assertEqual(ch, [("rate", "10", "12"), ("variants", "1 rows", "1 rows")])
		self.assertEqual(c.diff(None, {"name": "X"})[0][0], "created")


if __name__ == "__main__":
	unittest.main()
