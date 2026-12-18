import unittest
from datetime import datetime, timedelta

from restaurant_pos import offline_core as c

NOW = datetime(2026, 12, 18, 14, 0)


def ticket(**kw):
	t = {"client_id": "a1", "order_type": "Takeaway", "sold_at": "2026-12-18 13:00:00",
		 "lines": [{"menu_item": "M1", "qty": 2, "price": 10, "modifier_amount": 1.5}]}
	t.update(kw)
	return t


class TestOfflineCore(unittest.TestCase):
	def test_totals(self):
		self.assertEqual(c.ticket_total(ticket()["lines"]), 23.0)
		self.assertEqual(c.paid([{"amount": "10"}, {"amount": 13}]), 23.0)
		self.assertEqual(c.offline_no("till-front", 7), "OFF-TILL-FRO-0007")

	def test_problems(self):
		self.assertEqual(c.ticket_problem(ticket(), NOW), "")
		self.assertIn("table", c.ticket_problem(ticket(order_type="Dine-in"), NOW))
		self.assertIn("no dishes", c.ticket_problem(ticket(lines=[]), NOW))
		self.assertIn("future", c.ticket_problem(ticket(sold_at="2026-12-18 15:00"), NOW))
		self.assertEqual(c.ticket_problem(ticket(sold_at="2026-12-18 14:10"), NOW), "")
		self.assertIn("less money", c.ticket_problem(ticket(payments=[{"mode": "Cash", "amount": 20}]), NOW))
		self.assertIn("unknown", c.ticket_problem(ticket(order_type="X"), NOW))

	def test_modes_and_limit(self):
		modes = [{"mode": "Cash", "is_cash": 1}, {"mode": "Mada", "is_cash": 0}, {"mode": "Credit", "is_credit": 1}]
		self.assertEqual([m["mode"] for m in c.allowed_modes(modes)], ["Cash"])
		self.assertEqual([m["mode"] for m in c.allowed_modes(modes, "Mada\nCredit")], ["Mada"])
		self.assertTrue(c.may_bill(NOW - timedelta(hours=3), NOW, 12)[0])
		self.assertFalse(c.may_bill(NOW - timedelta(hours=13), NOW, 12)[0])
		self.assertTrue(c.may_bill(NOW - timedelta(days=3), NOW, 0)[0])

	def test_reconcile(self):
		r = c.reconcile(100, 100)
		self.assertEqual((r["discount"], r["extra"], r["review"]), (0, 0, False))
		r = c.reconcile(103, 100, tolerance=5)
		self.assertEqual((r["discount"], r["pay"], r["review"]), (3.0, 100.0, False))
		r = c.reconcile(110, 100, tolerance=5)
		self.assertTrue(r["review"])
		r = c.reconcile(95, 100)
		self.assertEqual((r["extra"], r["pay"], r["review"]), (5.0, 95.0, True))

	def test_fit_and_discount(self):
		p = c.fit_payments([{"mode": "Mada", "amount": 50}, {"mode": "Cash", "amount": 60}], 100, {"Cash"})
		self.assertEqual(p, [{"mode": "Mada", "amount": 50.0}, {"mode": "Cash", "amount": 50.0}])
		p = c.fit_payments([{"mode": "Cash", "amount": 10}, {"mode": "Mada", "amount": 95}], 90, {"Cash"})
		self.assertEqual(p, [{"mode": "Mada", "amount": 90.0}])
		self.assertEqual(c.discount_for(11.5, 100, 115), 10.0)
		self.assertEqual(c.discount_for(500, 100, 115), 100.0)

	def test_replay_order(self):
		ts = [ticket(client_id="b", sold_at="2026-12-18 13:05"), ticket(client_id="a", sold_at="2026-12-18 12:00")]
		self.assertEqual([t["client_id"] for t in c.replay_order(ts)], ["a", "b"])


if __name__ == "__main__":
	unittest.main()
