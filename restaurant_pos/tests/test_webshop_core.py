import unittest
from datetime import datetime

from restaurant_pos import webshop_core as c


class TestWebshop(unittest.TestCase):
	def test_open(self):
		self.assertTrue(c.is_open(datetime(2026, 12, 18, 1, 0), "12:00", "02:00"))
		self.assertFalse(c.is_open(datetime(2026, 12, 18, 3, 0), "12:00", "02:00"))
		self.assertTrue(c.is_open(datetime(2026, 12, 18, 3, 0), None, None))

	def test_wanted(self):
		now = datetime(2026, 12, 18, 13, 0)
		self.assertIsNone(c.wanted_problem(None, now, 20, "12:00", "23:00"))
		self.assertIn("earliest", c.wanted_problem(datetime(2026, 12, 18, 13, 5), now, 20, None, None))
		self.assertIn("closed", c.wanted_problem(datetime(2026, 12, 18, 23, 30), now, 20, "12:00", "23:00"))
		self.assertIsNone(c.wanted_problem(datetime(2026, 12, 18, 14, 0), now, 20, "12:00", "23:00"))

	def test_guest(self):
		allowed = c.TYPES["Takeaway only"]
		self.assertIn("not taken", c.guest_problem("Delivery", allowed, "A", "0501234567"))
		self.assertIn("mobile", c.guest_problem("Takeaway", allowed, "A", "12"))
		self.assertIn("address", c.guest_problem("Delivery", c.TYPES["Takeaway and delivery"], "A", "0501234567", {}))
		self.assertIsNone(c.guest_problem("Takeaway", allowed, "A", "0501234567"))
		self.assertIsNotNone(c.throttle_problem(10, 10))
		self.assertEqual(c.pay_choice("Either (guest chooses)", "link"), "link")
		self.assertEqual(c.pay_choice("Pay at pickup / on delivery", "link"), "later")

	def test_track(self):
		self.assertEqual(c.track_state("Open", True, [], None, "Takeaway"), "Received")
		self.assertEqual(c.track_state("Open", False, ["Preparing", "New"], None, "Takeaway"), "Preparing")
		self.assertEqual(c.track_state("Open", False, ["Ready"], None, "Takeaway"), "Ready")
		self.assertEqual(c.track_state("Paid", False, ["Served"], "Out for Delivery", "Delivery"), "Out for delivery")
		self.assertEqual(c.track_state("Cancelled", False, [], None, "Takeaway"), "Cancelled")


if __name__ == "__main__":
	unittest.main()
