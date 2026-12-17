"""Unit tests for the delivery-platform replay samples and the settlement statement parser (no site needed).

Run anywhere:  python -m unittest restaurant_pos.tests.test_platform_samples
On a bench:    bench --site <site> run-tests --module restaurant_pos.tests.test_platform_samples
"""

import unittest
from unittest import mock

import frappe

from restaurant_pos.channels import grubtech_core as gt
from restaurant_pos.channels import replay, settlement
from restaurant_pos.channels.orders import real_mobile


def sample(name):
	return gt.normalize(replay.load_sample(name))


def lines(o):
	return [(i["plu"], i["qty"], i["rate"], i["modifiers"]) for i in o["items"]]


class TestSamples(unittest.TestCase):
	def test_all_detected_as_grubtech(self):
		for p in replay.SAMPLES:
			self.assertEqual(replay.detect(replay.load_sample(p)), "Grubtech", p)

	def test_hungerstation(self):
		o = sample("hungerstation")
		self.assertEqual(o["channel"], "HungerStation")
		self.assertEqual(o["order_type"], "Delivery")
		self.assertTrue(o["paid"])
		self.assertEqual(o["display"], "HS-48213")
		# 38 + 5 modifier per unit
		self.assertEqual(lines(o), [("SAMPLE-DISH-1", 2.0, 43.0, ["Extra rice"]), ("SAMPLE-DISH-2", 1.0, 18.0, [])])
		# platform total: subtotal 104 + delivery 9 - discount 10
		self.assertEqual(o["total"], 103.0)
		self.assertEqual(sum(i["rate"] * i["qty"] for i in o["items"]), 104.0)
		self.assertEqual(real_mobile(o["phone"]), "0551234567")

	def test_jahez_masked_phone(self):
		o = sample("jahez")
		self.assertEqual(o["channel"], "Jahez")
		self.assertEqual(o["order_type"], "Delivery")
		self.assertTrue(o["paid"])
		self.assertEqual(o["total"], 66.0)
		self.assertEqual(lines(o), [("SAMPLE-DISH-1", 1.0, 38.0, []), ("SAMPLE-DISH-3", 2.0, 14.0, [])])
		self.assertIn("*", o["phone"])
		self.assertIsNone(real_mobile(o["phone"]))

	def test_keeta_pickup_unpaid(self):
		o = sample("keeta")
		self.assertEqual(o["channel"], "Keeta")
		self.assertEqual(o["order_type"], "Takeaway")
		self.assertFalse(o["paid"])
		self.assertEqual(o["total"], 54.0)
		self.assertEqual(lines(o), [("SAMPLE-DISH-2", 2.0, 20.0, ["Extra bread"]), ("SAMPLE-DISH-3", 1.0, 14.0, [])])

	def test_not_an_order(self):
		self.assertIsNone(replay.detect({"hello": 1}))
		self.assertIsNone(replay.detect([1, 2]))


class TestRealMobile(unittest.TestCase):
	def test_forms(self):
		for raw in ("0551234567", "+966551234567", "00966 55 123 4567", "966-55-123-4567", "551234567"):
			self.assertEqual(real_mobile(raw), "0551234567", raw)

	def test_rejected(self):
		for raw in (None, "", "05* *** **21", "0112345678", "12345", "05512345678"):
			self.assertIsNone(real_mobile(raw), raw)


class TestStatementParser(unittest.TestCase):
	def test_english_csv_skips_total(self):
		csv_text = ("Order ID,Order Date,Order Total,Commission,Other Fees,VAT,Net Payout\n"
					"HS-1,2026-12-01,100.00,20.00,1.00,3.15,75.85\n"
					"HS-2,01/12/2026,\"1,050.50\",(210.10),0,31.52,808.88\n"
					"Total,,1150.50,230.10,1.00,34.67,884.73\n")
		rows, cols = settlement.parse_rows(csv_text)
		self.assertEqual(set(cols), {"external_order_id", "order_date", "gross", "commission", "other_fees", "vat_on_fees",
									 "net_payout"})
		self.assertEqual([r["external_order_id"] for r in rows], ["HS-1", "HS-2"])
		self.assertEqual(rows[1]["gross"], 1050.5)
		self.assertEqual(rows[1]["commission"], 210.1)  # negative / bracketed amounts stored positive
		self.assertEqual(str(rows[1]["order_date"]), "2026-12-01")

	def test_arabic_semicolon(self):
		csv_text = "رقم الطلب;التاريخ;قيمة الطلب;العمولة;صافي المبلغ\nJ-9;2026-12-02;50;10;40\n".encode("utf-8-sig")
		rows, cols = settlement.parse_rows(csv_text)
		self.assertEqual(rows, [{"external_order_id": "J-9", "order_date": rows[0]["order_date"], "gross": 50.0,
								 "commission": 10.0, "other_fees": 0.0, "vat_on_fees": 0.0, "net_payout": 40.0}])
		self.assertEqual(str(rows[0]["order_date"]), "2026-12-02")

	def test_expected_commission(self):
		# frappe's flt(x, precision) reads the site's rounding setting; without a site use plain rounding
		def flt(v, precision=None):
			v = float(v or 0)
			return round(v, precision) if precision is not None else v

		terms = frappe._dict(commission_percent=20, promo_percent=2.5, cost_per_order=1)
		with mock.patch.object(settlement, "flt", flt):
			self.assertEqual(settlement.expected_for(100, terms), 23.5)
			self.assertEqual(settlement.expected_for(0, terms), 1.0)


if __name__ == "__main__":
	unittest.main()
