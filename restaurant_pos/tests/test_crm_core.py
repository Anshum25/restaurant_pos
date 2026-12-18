"""Unit tests for crm_core (no Frappe needed): python -m unittest restaurant_pos.tests.test_crm_core"""

import unittest
from datetime import date, timedelta

from restaurant_pos import crm_core as c


class TestTags(unittest.TestCase):
	def test_parse(self):
		self.assertEqual(c.parse_tags("VIP, vegan ,  vip,Corporate"), ["VIP", "vegan", "Corporate"])
		self.assertEqual(c.parse_tags("a\nb;c"), ["a", "b", "c"])
		self.assertEqual(c.parse_tags(["  x  y ", "X Y"]), ["x y"])
		self.assertEqual(c.parse_tags(None), [])
		self.assertEqual(len(c.parse_tags(",".join(str(i) for i in range(50)))), c.MAX_TAGS)
		self.assertEqual(len(c.parse_tags("z" * 100)[0]), c.MAX_TAG)

	def test_has_tag(self):
		self.assertTrue(c.has_tag("VIP, Corporate", "vip"))
		self.assertFalse(c.has_tag("VIP", "VI"))
		self.assertFalse(c.has_tag("VIP", ""))


class TestCoupons(unittest.TestCase):
	today = date(2026, 12, 17)

	def coupon(self, **kw):
		d = {"discount_type": "Percent", "discount_value": 10}
		d.update(kw)
		return d

	def test_code(self):
		self.assertEqual(c.clean_code(" save 10 "), "SAVE10")

	def test_definition(self):
		self.assertIsNone(c.check_coupon_values("Percent", 10))
		self.assertTrue(c.check_coupon_values("Percent", 120))
		self.assertTrue(c.check_coupon_values("Amount", 0))
		self.assertTrue(c.check_coupon_values("Free", 5))
		self.assertTrue(c.check_coupon_values("Amount", 5, max_uses=-1))

	def test_problems(self):
		p = c.coupon_problem
		self.assertEqual(p(None, self.today, 100), "Coupon not found")
		self.assertIsNone(p(self.coupon(), self.today, 100))
		self.assertIn("switched off", p(self.coupon(disabled=1), self.today, 100))
		self.assertIn("not valid yet", p(self.coupon(valid_from="2026-12-18"), self.today, 100))
		self.assertIn("expired", p(self.coupon(valid_to="2026-12-16"), self.today, 100))
		self.assertIsNone(p(self.coupon(valid_from="2026-12-17", valid_to="2026-12-17"), self.today, 100))
		self.assertIn("another outlet", p(self.coupon(outlet="A"), self.today, 100, outlet="B"))
		self.assertIn("used up", p(self.coupon(max_uses=3), self.today, 100, uses_total=3))
		self.assertIsNone(p(self.coupon(max_uses=3), self.today, 100, uses_total=2))
		self.assertIn("minimum", p(self.coupon(min_bill=150), self.today, 100))

	def test_personal_and_per_guest(self):
		p = c.coupon_problem
		mine = self.coupon(customer="C1")
		self.assertIn("choose the guest", p(mine, self.today, 100, customer="WALK", walk_in="WALK"))
		self.assertIn("another guest", p(mine, self.today, 100, customer="C2"))
		self.assertIsNone(p(mine, self.today, 100, customer="C1"))
		once = self.coupon(max_uses_per_customer=1)
		self.assertIn("choose the guest", p(once, self.today, 100, customer=None))
		self.assertIn("already used", p(once, self.today, 100, customer="C1", uses_customer=1))
		self.assertIsNone(p(once, self.today, 100, customer="C1", uses_customer=0))

	def test_discount(self):
		d = c.coupon_discount
		self.assertEqual(d(self.coupon(), 200), ("Percent", 10))
		self.assertEqual(d(self.coupon(discount_value=50, max_discount=30), 200), ("Amount", 30))
		self.assertEqual(d(self.coupon(discount_value=50, max_discount=300), 200), ("Percent", 50))
		self.assertEqual(d({"discount_type": "Amount", "discount_value": 25}, 200), ("Amount", 25))
		self.assertEqual(d({"discount_type": "Amount", "discount_value": 250}, 200), ("Amount", 200))
		self.assertEqual(d({"discount_type": "Amount", "discount_value": 25.005}, 200), ("Amount", 25.01))


class TestCampaignDates(unittest.TestCase):
	def test_occurrence_leap(self):
		self.assertEqual(c.occurrence("2000-02-29", 2027), date(2027, 2, 28))
		self.assertEqual(c.occurrence("2000-02-29", 2028), date(2028, 2, 29))

	def test_due(self):
		self.assertEqual(c.due_for_event("1990-12-17", date(2026, 12, 17)), date(2026, 12, 17))
		self.assertIsNone(c.due_for_event("1990-12-18", date(2026, 12, 17)))
		self.assertEqual(c.due_for_event("1990-12-20", date(2026, 12, 17), 3), date(2026, 12, 20))
		# a week ahead across the year end
		self.assertEqual(c.due_for_event("1990-01-03", date(2026, 12, 27), 7), date(2027, 1, 3))
		self.assertIsNone(c.due_for_event(None, date(2026, 12, 17)))
		# 29 Feb guests are greeted on 28 Feb in other years, once
		self.assertEqual(c.due_for_event("2000-02-29", date(2027, 2, 28)), date(2027, 2, 28))
		self.assertIsNone(c.due_for_event("2000-02-29", date(2027, 3, 1)))

	def test_fill(self):
		self.assertEqual(c.fill("Hi {name}, code {coupon} {oops}", {"name": "Sara", "coupon": "BDAY1"}), "Hi Sara, code BDAY1 {oops}")
		self.assertEqual(c.fill(None, {}), "")


class TestGuestValue(unittest.TestCase):
	today = date(2026, 12, 17)

	def ago(self, n):
		return self.today - timedelta(days=n)

	def test_empty(self):
		self.assertIsNone(c.guest_metrics([], self.today))

	def test_new_and_lapsed_single_visit(self):
		m = c.guest_metrics([(self.ago(5), 100)], self.today)
		self.assertEqual(m["status"], c.NEW)
		self.assertIsNone(m["avg_gap"])
		self.assertEqual(c.guest_metrics([(self.ago(70), 100)], self.today)["status"], c.AT_RISK)
		self.assertEqual(c.guest_metrics([(self.ago(200), 100)], self.today)["status"], c.LAPSED)

	def test_regular_guest(self):
		visits = [(self.ago(d), 80) for d in (70, 56, 42, 28, 14, 3)]  # every 2 weeks
		m = c.guest_metrics(visits, self.today)
		self.assertEqual(m["visits"], 6)
		self.assertEqual(m["spend"], 480)
		self.assertEqual(m["avg_gap"], 13.4)
		self.assertEqual(m["status"], c.ACTIVE)
		# known for 70 days, counted as 90: 6 / 90 * 365 visits a year
		self.assertEqual(m["per_year"], round(6 / 90 * 365, 2))
		self.assertEqual(m["clv"], c.money(480 + 80 * 6 / 90 * 365 * 2))
		self.assertEqual(c.segment(m), "Loyal")
		self.assertEqual(c.segment(m, top_spend=400), "VIP")

	def test_regular_guest_drifting(self):
		visits = [(self.ago(d), 50) for d in (150, 140, 130, 120)]  # every 10 days, gone 120 days: > max(4 x 10, 90)
		self.assertEqual(c.guest_metrics(visits, self.today)["status"], c.LAPSED)
		visits = [(self.ago(d), 50) for d in (100, 90, 80, 70)]  # gone 70 days: > max(2 x 10, 30), <= 90
		self.assertEqual(c.guest_metrics(visits, self.today)["status"], c.AT_RISK)
		visits = [(self.ago(d), 50) for d in (60, 50, 40)]
		self.assertEqual(c.guest_metrics(visits, self.today)["status"], c.AT_RISK)

	def test_same_day_visits_share_a_gap(self):
		m = c.guest_metrics([(self.ago(10), 20), (self.ago(10), 30)], self.today)
		self.assertEqual(m["visits"], 2)
		self.assertIsNone(m["avg_gap"])

	def test_percentile(self):
		self.assertIsNone(c.percentile([], 90))
		self.assertEqual(c.percentile(list(range(1, 11)), 90), 9)
		self.assertEqual(c.percentile([5], 90), 5)
		self.assertEqual(c.percentile([1, 2, 3, 4], 50), 2)
		self.assertEqual(c.percentile([1, 2, 3, 4], 100), 4)
		self.assertEqual(c.percentile([1, 2, 3, 4], 0), 1)


class TestFeedback(unittest.TestCase):
	def test_key(self):
		k = c.feedback_key("s3cret", "BILL-1")
		self.assertEqual(len(k), 20)
		self.assertTrue(c.feedback_key_ok("s3cret", "BILL-1", k))
		self.assertFalse(c.feedback_key_ok("s3cret", "BILL-2", k))
		self.assertFalse(c.feedback_key_ok("other", "BILL-1", k))
		self.assertFalse(c.feedback_key_ok("s3cret", "BILL-1", ""))

	def test_rating(self):
		self.assertEqual(c.check_rating("4"), 4)
		self.assertIsNone(c.check_rating("", required=False))
		for bad in ("", 0, 6, "x", None):
			with self.assertRaises(ValueError):
				c.check_rating(bad)


class TestCredit(unittest.TestCase):
	def test_over(self):
		self.assertEqual(c.credit_over(0, 900, 500), 0)
		self.assertEqual(c.credit_over(1000, 400, 500), 0)
		self.assertEqual(c.credit_over(1000, 600, 500), 100)
		self.assertEqual(c.credit_over(1000, 1000.004, 0.005), 0.01)


if __name__ == "__main__":
	unittest.main()
