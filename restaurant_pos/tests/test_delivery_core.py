"""Unit tests for delivery_core (no Frappe needed): python -m unittest restaurant_pos.tests.test_delivery_core"""

import unittest

from restaurant_pos import delivery_core as c

ZONES = [
	{"name": "Z1", "zone_name": "Olaya", "enabled": 1, "priority": 1, "max_km": 0, "localities": "Olaya\nAl Olaya, 12211",
	 "delivery_charge": 10, "free_above": 150, "min_order": 40},
	{"name": "Z2", "zone_name": "5 km", "enabled": 1, "priority": 2, "max_km": 5, "localities": "", "delivery_charge": 15},
	{"name": "Z3", "zone_name": "10 km", "enabled": 1, "priority": 2, "max_km": 10, "localities": "", "delivery_charge": 25},
	{"name": "Z4", "zone_name": "Off", "enabled": 0, "priority": 0, "max_km": 100, "localities": "Olaya"},
]


class TestZones(unittest.TestCase):
	def test_km(self):
		self.assertIsNone(c.km_between(0, 0, 24.7, 46.6))
		d = c.km_between(24.7136, 46.6753, 24.7743, 46.7386)  # Riyadh, ~9 km
		self.assertTrue(8 < d < 10)

	def test_area(self):
		self.assertTrue(c.in_area("Building 4, Olaya St, Riyadh", "olaya"))
		self.assertTrue(c.in_area("Riyadh 12211", "12211"))
		self.assertFalse(c.in_area("Al Olayan Tower", "olaya"))

	def test_pick(self):
		self.assertEqual(c.pick_zone(ZONES, "King Fahd Rd, Olaya")["name"], "Z1")
		self.assertEqual(c.pick_zone(ZONES, "Malqa", 4.2)["name"], "Z2")  # nearest radius first at equal priority
		self.assertEqual(c.pick_zone(ZONES, "Malqa", 7)["name"], "Z3")
		self.assertIsNone(c.pick_zone(ZONES, "Malqa", 30))
		self.assertIsNone(c.pick_zone(ZONES, "Malqa"))

	def test_charge(self):
		z = ZONES[0]
		self.assertEqual(c.charge_for(z, 100), {"charge": 10.0, "free": False, "problem": None})
		self.assertTrue(c.charge_for(z, 150)["free"])
		self.assertIn("minimum order", c.charge_for(z, 20)["problem"])
		self.assertEqual(c.charge_for(None, 20)["charge"], 0)


class TestFlow(unittest.TestCase):
	def test_moves(self):
		self.assertIsNone(c.move_problem("Waiting", "Assigned"))
		self.assertIsNone(c.move_problem("Failed", "Out for Delivery"))
		self.assertIn("cannot", c.move_problem("Waiting", "Delivered"))
		self.assertIn("cannot", c.move_problem("Delivered", "Returned"))
		self.assertIn("Already", c.move_problem("Assigned", "Assigned"))

	def test_proof(self):
		p = c.proof_problem
		self.assertIsNone(p("None", ""))
		self.assertIsNone(p("Customer code", "Customer code", "0042", "0042"))
		self.assertIn("not right", p("Customer code", "Customer code", "1111", "0042"))
		self.assertIn("4-digit", p("Customer code", "Photo", photo="/f.jpg"))
		self.assertIsNone(p("Code or photo", "Photo", photo="/f.jpg"))
		self.assertIn("code or take a photo", p("Code or photo", "Recipient name", received_by="Ali"))
		self.assertIsNone(p("Customer code", "Manager confirmed", manager=True))
		self.assertIn("who received", p("None", "Recipient name"))
		self.assertEqual(len(c.proof_code()), 4)

	def test_times(self):
		self.assertEqual(c.minutes("2026-12-01 12:00:00", "2026-12-01 12:41:30"), 41)
		self.assertTrue(c.is_late("2026-12-01 12:00:00", "2026-12-01 12:50:00", 45))
		self.assertFalse(c.is_late("2026-12-01 12:00:00", None, 45))

	def test_rider(self):
		self.assertEqual(c.suggest_rider([{"name": "A", "open": 2}, {"name": "B", "open": 0, "delivered_today": 9},
										  {"name": "C", "open": 0, "delivered_today": 3}]), "C")
		self.assertIsNone(c.suggest_rider([]))


if __name__ == "__main__":
	unittest.main()
