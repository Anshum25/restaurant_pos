"""Integration tests for inventory control (inventory.py): stock count and approval, receiving check, lots, staff meals.

Run:  bench --site <test-site> set-config allow_tests true
      bench --site <test-site> run-tests --module restaurant_pos.tests.test_inventory
Uses ERPNext's standard test records (_Test Company, _Test Supplier), like test_restaurant_pos.
"""

import unittest

import frappe
from frappe.utils import add_days, flt, nowdate

try:
	from frappe.tests import IntegrationTestCase as TestCase
except ImportError:  # older frappe
	from frappe.tests.utils import FrappeTestCase as TestCase

from restaurant_pos import api, inventory, purchasing
from restaurant_pos.tests.test_restaurant_pos import COMPANY

OUTLET = "RPOS Test Outlet"
SUPPLIER = "_Test Supplier"


def _material(name, **kw):
	code = frappe.db.get_value("RPOS Raw Material", {"item_name": name}, "name")
	data = {"name": code, "item_name": name, "uom": "Kg", "last_rate": 10, "category": "RPOS INV TEST"}
	data.update(kw)
	return purchasing.save_material(frappe.as_json(data))


class TestInventory(TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		if not inventory.schema_ready():
			raise unittest.SkipTest("bench migrate has not created the inventory tables yet")
		from restaurant_pos.install import ensure_roles

		ensure_roles()
		if not frappe.db.exists("RPOS Outlet", OUTLET):
			api.do_quick_setup(COMPANY, OUTLET, tables=2, import_items=0)
		frappe.db.set_single_value("RPOS Settings", "default_outlet", OUTLET)
		frappe.db.set_single_value("RPOS Settings", "qc_on_receipt", 1)
		frappe.db.set_single_value("RPOS Settings", "count_approval_limit", 0)
		frappe.clear_document_cache("RPOS Settings", "RPOS Settings")
		cls.outlet = frappe.get_doc("RPOS Outlet", OUTLET)
		if not cls.outlet.warehouse:
			raise unittest.SkipTest("the test outlet has no warehouse")
		cls.rice = _material("INV Test Rice", shelf_life_days=30)
		cls.milk = _material("INV Test Milk", shelf_life_days=5, min_days_on_receipt=2, qc_temp_check=1, qc_max_temp=5)

	def tearDown(self):
		for name in frappe.get_all("RPOS Stock Count", filters={"outlet": OUTLET, "status": ["in", list(inventory.OPEN_COUNT)]}, pluck="name"):
			frappe.db.set_value("RPOS Stock Count", name, "status", "Cancelled")

	# ------------------------------------------------------------ stock count
	def test_count_is_approved_into_a_stock_reconciliation(self):
		before = flt(frappe.db.get_value("Bin", {"item_code": self.rice, "warehouse": self.outlet.warehouse}, "actual_qty"))
		c = inventory.start_count(category="RPOS INV TEST", blind=1)
		self.assertEqual(c["status"], "Draft")
		with self.assertRaises(frappe.ValidationError):
			inventory.start_count()  # one open count at a time
		c = inventory.submit_count(c["name"], [{"item": self.rice, "counted_qty": before + 3}])
		self.assertEqual(c["status"], "Pending Approval")
		row = next(r for r in c["items"] if r["item"] == self.rice)
		self.assertEqual(flt(row["variance_qty"]), 3)
		c = inventory.decide_count(c["name"], "approve")  # Administrator = Admin
		self.assertEqual(c["status"], "Approved")
		self.assertTrue(c["stock_reconciliation"])
		after = flt(frappe.db.get_value("Bin", {"item_code": self.rice, "warehouse": self.outlet.warehouse}, "actual_qty"))
		self.assertEqual(after, before + 3)

	def test_reject_needs_a_reason(self):
		c = inventory.start_count(category="RPOS INV TEST")
		c = inventory.submit_count(c["name"], [{"item": self.rice, "counted_qty": 0}])
		with self.assertRaises(frappe.ValidationError):
			inventory.decide_count(c["name"], "reject")
		c = inventory.decide_count(c["name"], "reject", "recount the dry store")
		self.assertEqual(c["status"], "Rejected")
		self.assertFalse(c["stock_reconciliation"])

	# ------------------------------------------------------------ receiving check and lots
	def _purchase(self, item, qty):
		return purchasing.create_purchase(SUPPLIER, frappe.as_json([{"item": item, "qty": qty, "rate": 4}]), tax_rate=0)

	def test_receiving_check_rejects_part_and_keeps_it_open(self):
		p = self._purchase(self.milk, 10)
		row = p["items"][0]["name"]
		with self.assertRaises(frappe.ValidationError):  # no temperature on a chilled item
			purchasing.receive_purchase(p["name"], frappe.as_json([{"name": row, "received_qty": 10}]))
		with self.assertRaises(frappe.ValidationError):  # too warm
			purchasing.receive_purchase(p["name"], frappe.as_json([{"name": row, "received_qty": 10, "temperature": 9}]))
		res = purchasing.receive_purchase(p["name"], frappe.as_json([{"name": row, "received_qty": 10, "temperature": 4,
																		"rejected_qty": 2, "reject_reason": "Damaged"}]))
		self.assertEqual(res["status"], "Partly Received")
		self.assertEqual(flt(res["items"][0]["received_qty"]), 8)
		chk = frappe.get_all("RPOS Receiving Check", filters={"purchase": p["name"]}, fields=["result", "accepted_qty", "rejected_qty"])[0]
		self.assertEqual((chk.result, flt(chk.accepted_qty), flt(chk.rejected_qty)), ("Partial", 8, 2))
		lot = frappe.get_all("RPOS Stock Lot", filters={"purchase": p["name"]}, fields=["qty", "expiry_date"])[0]
		self.assertEqual(flt(lot.qty), 8)
		self.assertEqual(str(lot.expiry_date), str(add_days(nowdate(), 5)))  # shelf life

	def test_whole_delivery_rejected(self):
		p = self._purchase(self.rice, 5)
		row = p["items"][0]["name"]
		res = purchasing.receive_purchase(p["name"], frappe.as_json([{"name": row, "received_qty": 5, "rejected_qty": 5,
																		"reject_reason": "Wrong item"}]))
		self.assertEqual(res["status"], "Ordered")
		self.assertIn("rejected", res["stock_note"])

	def test_short_shelf_life_is_refused(self):
		p = self._purchase(self.milk, 1)
		with self.assertRaises(frappe.ValidationError):
			purchasing.receive_purchase(p["name"], frappe.as_json([{"name": p["items"][0]["name"], "received_qty": 1, "temperature": 3,
																	  "expiry_date": add_days(nowdate(), 1)}]))

	# ------------------------------------------------------------ staff meals
	def test_staff_meal_goes_to_its_own_expense(self):
		c = inventory.start_count(category="RPOS INV TEST")
		c = inventory.submit_count(c["name"], [{"item": self.rice, "counted_qty": 20}])
		inventory.decide_count(c["name"], "approve")
		res = inventory.issue_stock("Staff meal", items=frappe.as_json([{"item_code": self.rice, "qty": 1.5}]), for_whom="lunch shift")
		se = frappe.get_doc("Stock Entry", res["stock_entry"])
		self.assertEqual(se.stock_entry_type, "Staff Meal")
		from restaurant_pos.ksa import coa

		self.assertEqual(se.items[0].expense_account, coa.account(COMPANY, "staff_meals"))
		with self.assertRaises(frappe.ValidationError):
			inventory.issue_stock("Party", items=frappe.as_json([{"item_code": self.rice, "qty": 1}]))
