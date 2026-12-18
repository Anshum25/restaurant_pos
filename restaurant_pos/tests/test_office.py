"""Back office home: one day's money, channels, status, cash book and leakage, and the inventory home."""

import frappe
from frappe.utils import add_days, flt, get_last_day, getdate, nowdate

from restaurant_pos import api, office, operations, stock_ops
from restaurant_pos.tests import test_restaurant_pos as base

LASSI = "RPOS-TEST-LASSI"  # 80 each, no tax on the test outlet
FLOUR = "RPOS-TEST-OFFICE-FLOUR"


class TestOffice(base.RPOSTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		operations.ensure_cash_reasons()
		# delivery tickets are held during prayer: the result must not depend on the time of day
		frappe.db.set_single_value("RPOS Settings", "prayer_automation", 0)
		frappe.clear_document_cache("RPOS Settings", "RPOS Settings")
		frappe.db.delete("RPOS Day End", {"outlet": cls.outlet.name})

	def _order(self, order_type="Takeaway"):
		d = api.open_order(None, order_type)
		return api.save_order(None, None, None, [{"menu_item": LASSI, "qty": 2}], send_kot=1, draft=d)

	def _pay(self, o):
		bill = api.make_bill(None, o["name"])
		api.settle_bill(None, bill["name"], [{"mode_of_payment": self.cash, "amount": bill["payable_amount"]}], frappe.generate_hash(length=10))
		return bill

	@staticmethod
	def _by(rows, key, value):
		return next((r for r in rows if r[key] == value), {})

	def test_home_counts_the_day(self):
		before = office.home()
		paid = self._order()
		bill = self._pay(paid)
		cancelled = self._order("Delivery")
		api.cancel_order(None, cancelled["name"], api.get_order(cancelled["name"])["version"], "test: guest left")
		self._order()  # still open: unpaid
		operations.add_cash_entries("Expense", [{"reason": "Repairs", "amount": 30, "mode_of_payment": self.cash}])
		after = office.home()

		amount = flt(bill["payable_amount"])
		self.assertEqual(amount, 160)
		self.assertEqual(after["day"], nowdate())
		self.assertEqual(flt(after["total"] - before["total"], 2), amount)
		self.assertEqual(after["orders"] - before["orders"], 1)
		cash_mode = lambda h: flt(self._by(h["modes"], "mode", self.cash).get("amount"))  # noqa: E731
		self.assertEqual(flt(cash_mode(after) - cash_mode(before), 2), amount)
		self.assertAlmostEqual(sum(m["pct"] for m in after["modes"]), 100, delta=0.5)
		self.assertEqual(flt(after["unpaid"] - before["unpaid"], 2), 160)
		self.assertEqual(after["status"]["successful"] - before["status"]["successful"], 1)
		self.assertEqual(after["status"]["cancelled"] - before["status"]["cancelled"], 1)
		self.assertEqual(after["status"]["complimentary"], before["status"]["complimentary"])
		self.assertEqual(after["due"], before["due"])

		self.assertEqual([c["type"] for c in after["channels"]], ["Dine-in", "Takeaway", "Delivery"])
		take, take0 = self._by(after["channels"], "type", "Takeaway"), self._by(before["channels"], "type", "Takeaway")
		self.assertEqual(flt(take["amount"] - take0["amount"], 2), amount)
		self.assertEqual(take["orders"] - take0["orders"], 1)
		self.assertIsNotNone(take["tat_min"])
		self.assertEqual(flt(sum(c["amount"] for c in after["channels"]), 2), after["total"])

		self.assertEqual(len(after["buckets"]), 6)
		self.assertEqual(after["buckets"][0]["label"], "00:00 - 04:00")
		self.assertEqual(after["buckets"][-1]["label"], "20:00 - 24:00")
		self.assertEqual(flt(sum(b["Takeaway"] for b in after["buckets"]) - sum(b["Takeaway"] for b in before["buckets"]), 2), amount)

		self.assertIn(LASSI, [i["item_name"] for i in after["items_top"] + after["items_low"]])
		self.assertEqual(after["item_from"], str(add_days(nowdate(), -29)))

		self.assertEqual(flt(after["cash"]["expenses"] - before["cash"]["expenses"], 2), 30)
		self.assertEqual(flt(after["cash"]["outflow"], 2), flt(after["cash"]["expenses"] + after["cash"]["withdrawals"], 2))
		self.assertEqual(after["leakage"]["kot_cancelled"] - before["leakage"]["kot_cancelled"], 1)

		snap = after["snapshot"]
		self.assertEqual(snap["day"], str(add_days(nowdate(), -1)))
		self.assertEqual([t["d"] for t in snap["trend"]], [str(add_days(nowdate(), -i)) for i in range(7, 0, -1)])
		self.assertEqual(flt(snap["trend"][-1]["v"]), snap["total"])
		self.assertTrue(all(a["count"] > 0 and a["screen"] for a in after["actions"]))

	def test_home_counts_complimentary_and_discounts(self):
		reason = "RPOS Test Complimentary"
		if not frappe.db.exists("RPOS Discount Reason", reason):
			frappe.get_doc({"doctype": "RPOS Discount Reason", "reason": reason}).insert()
		before = office.home()
		o = self._order()
		bill = api.make_bill(None, o["name"], discount_type="Amount", discount_value=60, discount_reason=reason)
		self.assertEqual(flt(bill["payable_amount"]), 100)
		self.assertEqual(api.settle_bill(None, bill["name"], [{"mode_of_payment": self.cash, "amount": 100}],
										 frappe.generate_hash(length=10))["order"]["status"], "Paid")
		after = office.home()
		self.assertEqual(after["status"]["complimentary"] - before["status"]["complimentary"], 1)
		self.assertEqual(after["status"]["successful"], before["status"]["successful"])
		self.assertEqual(after["orders"] - before["orders"], 1)
		self.assertEqual(flt(after["leakage"]["waived_off"] - before["leakage"]["waived_off"], 2), 60)
		self.assertEqual(flt(after["total"] - before["total"], 2), 100)

	def test_future_day_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			office.home(add_days(nowdate(), 1))

	def test_inventory_home(self):
		if not self.outlet.warehouse:
			self.skipTest("outlet has no warehouse")
		if not frappe.db.exists("Item", FLOUR):
			frappe.get_doc({"doctype": "Item", "item_code": FLOUR, "item_name": FLOUR, "item_group": "_Test Item Group", "stock_uom": "Nos",
							"is_stock_item": 1, "valuation_rate": 4}).insert()
		if not frappe.db.exists("RPOS Raw Material", {"item": FLOUR}):
			frappe.get_doc({"doctype": "RPOS Raw Material", "item": FLOUR, "item_name": FLOUR, "uom": "Nos", "par_level": 100}).insert()
		count = stock_ops.submit_count([{"item": FLOUR, "counted_qty": 7}])  # Administrator: posted at once
		self.assertEqual(count["status"], "Posted")

		inv = office.inventory_home()
		today = getdate(nowdate())
		self.assertEqual(inv["month"], nowdate()[:7])
		self.assertEqual(len(inv["days"]), get_last_day(today).day)
		self.assertEqual(self._by(inv["days"], "d", nowdate())["state"], "done")
		self.assertTrue({d["state"] for d in inv["days"]} <= {"done", "missed", "today", "future"})
		self.assertEqual(inv["counted"] + inv["missed"], today.day)
		self.assertTrue(0 < inv["accuracy"] <= 100)
		self.assertGreaterEqual(inv["items_in_stock"], 1)
		self.assertGreater(inv["worth"], 0)
		row = self._by(inv["low"], "item_code", FLOUR)
		self.assertEqual((flt(row["qty"]), flt(row["reorder_level"]), row["uom"]), (7, 100, "Nos"))
		self.assertLessEqual(len(inv["low"]), 20)
		blank = self._by(inv["suggestions"], "supplier", "")
		self.assertEqual(blank["supplier_name"], "No supplier")
		self.assertGreaterEqual(blank["items"], 1)
		self.assertEqual(inv["recent"][0], {"kind": "count", "name": count["name"], "date": nowdate(), "title": "Stock count: Posted"})
		self.assertLessEqual(len(inv["recent"]), 8)

		past = office.inventory_home("2020-02")
		self.assertEqual((past["month"], len(past["days"])), ("2020-02", 29))
		self.assertEqual(past["missed"] + past["counted"], 29)
		self.assertTrue(all(d["state"] in ("done", "missed") for d in past["days"]))
		with self.assertRaises(frappe.ValidationError):
			office.inventory_home("not a month")

	def test_cashier_cannot_open_the_office(self):
		try:
			self._login_as("Cashier")
			for fn in (office.home, office.inventory_home):
				with self.assertRaises(frappe.PermissionError, msg=fn.__name__):
					fn()
		finally:
			frappe.set_user("Administrator")
