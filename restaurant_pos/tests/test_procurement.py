"""Integration tests for procurement controls (procurement.py): approval rules, budgets, price alerts, quotations,
order templates, supplier invoice 3-way match and duplicate check.

Run:  bench --site <test-site> set-config allow_tests true
      bench --site <test-site> run-tests --module restaurant_pos.tests.test_procurement
Uses ERPNext's standard test records (_Test Company, _Test Supplier, _Test Supplier 1), like test_restaurant_pos.
"""

import unittest

import frappe
from frappe.utils import flt, get_first_day, nowdate

try:
	from frappe.tests import IntegrationTestCase as TestCase
except ImportError:  # older frappe
	from frappe.tests.utils import FrappeTestCase as TestCase

from restaurant_pos import api, procurement, purchasing
from restaurant_pos.tests.test_restaurant_pos import COMPANY

OUTLET = "RPOS Test Outlet"
SUPPLIER = "_Test Supplier"
SUPPLIER2 = "_Test Supplier 1"
CAT = "RPOS PROC TEST"


def _material(name, rate=10):
	code = frappe.db.get_value("RPOS Raw Material", {"item_name": name}, "name")
	return purchasing.save_material(frappe.as_json({"name": code, "item_name": name, "uom": "Kg", "last_rate": rate, "category": CAT}))


def _settings(**kw):
	for k, v in kw.items():
		frappe.db.set_single_value("RPOS Settings", k, v)
	frappe.clear_document_cache("RPOS Settings", "RPOS Settings")


class TestProcurement(TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		if not procurement.schema_ready():
			raise unittest.SkipTest("bench migrate has not created the procurement tables yet")
		from restaurant_pos.install import ensure_roles

		ensure_roles()
		if not frappe.db.exists("RPOS Outlet", OUTLET):
			api.do_quick_setup(COMPANY, OUTLET, tables=2, import_items=0)
		frappe.db.set_single_value("RPOS Settings", "default_outlet", OUTLET)
		_settings(qc_on_receipt=0, invoice_match=0, price_alert_percent=10, match_qty_tolerance=0, match_rate_tolerance=0)
		cls.outlet = frappe.get_doc("RPOS Outlet", OUTLET)
		cls.flour = _material("PROC Test Flour")
		cls.oil = _material("PROC Test Oil", 20)
		for s in (SUPPLIER, SUPPLIER2):
			if not frappe.db.exists("Supplier", s):
				raise unittest.SkipTest(f"ERPNext test record {s} is missing")

	def setUp(self):
		frappe.db.delete("RPOS Approval Rule")
		frappe.db.delete("RPOS Purchase Budget", {"outlet": OUTLET})

	def tearDown(self):
		_settings(invoice_match=0)

	def _po(self, item, qty, rate, supplier=SUPPLIER, **kw):
		return purchasing.create_purchase(supplier, frappe.as_json([{"item": item, "qty": qty, "rate": rate}]), tax_rate=0, **kw)

	# ------------------------------------------------------------ approval matrix
	def test_manager_approves_within_the_rule_only(self):
		mr = frappe.get_doc({"doctype": "RPOS Material Request", "outlet": OUTLET, "status": "Pending", "requested_by": None,
							 "items": [{"item": self.flour, "item_name": "PROC Test Flour", "uom": "Kg", "qty": 10, "rate": 10}]})
		mr.insert(ignore_permissions=True)
		manager = frappe._dict(role_type="Manager", name="PROC-MGR")
		self.assertIn("no approval rule", procurement.request_problem(mr, manager, "qty"))
		frappe.get_doc({"doctype": "RPOS Approval Rule", "document": "Material Request", "up_to": 150, "enabled": 1}).insert()
		self.assertIsNone(procurement.request_problem(mr, manager, "qty"))  # 10 x 10 = 100
		mr.items[0].qty = 20
		self.assertIn("above the Manager limit", procurement.request_problem(mr, manager, "qty"))
		mr.requested_by = "PROC-MGR"
		self.assertIn("own request", procurement.request_problem(mr, manager, "qty"))
		self.assertIsNone(procurement.request_problem(mr, frappe._dict(role_type="Admin", name="A"), "qty"))

	def test_manager_order_rule_and_approved_request(self):
		manager = frappe._dict(role_type="Manager", name="PROC-MGR")
		rows = [{"item": self.flour, "qty": 5, "rate": 10}]
		self.assertTrue(procurement.order_problem(manager, OUTLET, rows))
		frappe.get_doc({"doctype": "RPOS Approval Rule", "document": "Purchase Order", "category": CAT, "up_to": 60, "enabled": 1}).insert()
		self.assertIsNone(procurement.order_problem(manager, OUTLET, rows))
		self.assertTrue(procurement.order_problem(manager, OUTLET, [{"item": self.flour, "qty": 7, "rate": 10}]))
		self.assertIsNone(procurement.order_problem(manager, OUTLET, [{"item": self.flour, "qty": 99, "rate": 10}], "MR-ANY"))

	# ------------------------------------------------------------ budgets and prices
	def test_budget_needs_an_admin_reason(self):
		month = get_first_day(nowdate())
		frappe.get_doc({"doctype": "RPOS Purchase Budget", "outlet": OUTLET, "month": month, "category": CAT, "amount": 1}).insert()
		with self.assertRaises(frappe.ValidationError):
			self._po(self.flour, 1, 10)
		p = self._po(self.flour, 1, 10, budget_override="supplier promotion, stocking up")
		self.assertIn("over the budget", p["budget_note"])
		self.assertTrue(frappe.db.exists("RPOS Audit Log", {"log_type": "Budget Override", "outlet": OUTLET}))

	def test_price_alert_against_received_rates(self):
		p = self._po(self.oil, 1, 20)
		purchasing.receive_purchase(p["name"], frappe.as_json([{"name": p["items"][0]["name"], "received_qty": 1}]))
		p2 = self._po(self.oil, 1, 30)
		self.assertIn("above the recent average", p2["price_alerts"] or "")
		self.assertFalse(self._po(self.oil, 1, 21)["price_alerts"])  # 5% up: under the 10% alert

	# ------------------------------------------------------------ quotations and templates
	def test_quotes_compared_and_awarded_per_supplier(self):
		r = procurement.create_rfq(frappe.as_json([{"item": self.flour, "qty": 10}, {"item": self.oil, "qty": 2}]), title="PROC test")
		procurement.save_quote(r["name"], SUPPLIER, frappe.as_json([{"item": self.flour, "rate": 9}, {"item": self.oil, "rate": 25}]))
		r = procurement.save_quote(r["name"], SUPPLIER2, frappe.as_json([{"item": self.flour, "rate": 11}, {"item": self.oil, "rate": 19}]))
		self.assertEqual(r["compare"]["items"][self.flour]["best"], SUPPLIER)
		self.assertEqual(r["compare"]["items"][self.oil]["best"], SUPPLIER2)
		self.assertEqual(flt(r["compare"]["split_total"]), 9 * 10 + 19 * 2)
		res = procurement.award_rfq(r["name"])
		self.assertEqual(len(res["purchases"]), 2)
		self.assertEqual(res["rfq"]["status"], "Awarded")
		self.assertEqual(frappe.db.get_value("RPOS Purchase", res["purchases"][0], "quotation"), r["name"])
		with self.assertRaises(frappe.ValidationError):
			procurement.save_quote(r["name"], SUPPLIER, "[]")  # closed

	def test_template_from_a_purchase(self):
		p = self._po(self.flour, 3, 10)
		name = procurement.save_template("PROC weekly flour", "[]", from_purchase=p["name"])
		res = procurement.use_template(name)
		self.assertEqual(res["supplier"], SUPPLIER)
		self.assertEqual([(x["item"], flt(x["qty"])) for x in res["rows"]], [(self.flour, 3)])

	# ------------------------------------------------------------ supplier invoices
	def _received(self, qty=4, rate=10):
		frappe.db.set_value("RPOS Outlet", OUTLET, {"post_purchase_receipt": 1, "post_purchase_invoice": 1})
		_settings(invoice_match=1)
		p = self._po(self.flour, qty, rate)
		purchasing.receive_purchase(p["name"], frappe.as_json([{"name": p["items"][0]["name"], "received_qty": qty}]))
		doc = frappe.get_doc("RPOS Purchase", p["name"])
		pr = doc.deliveries[-1].purchase_receipt if doc.deliveries else None
		if not pr:
			self.skipTest("the test outlet does not post Purchase Receipts: " + (doc.stock_note or ""))
		self.assertFalse(doc.deliveries[-1].purchase_invoice)  # waits for the supplier's invoice
		return doc, pr

	def test_matching_invoice_is_posted_and_never_twice(self):
		doc, pr = self._received()
		no = f"PROC-{frappe.generate_hash(length=6)}"
		s = procurement.enter_invoice(pr, no, frappe.as_json([{"item": self.flour, "invoiced_qty": 4, "invoiced_rate": 10}]))
		self.assertEqual(s["status"], "Posted")
		self.assertTrue(s["purchase_invoice"])
		self.assertEqual(frappe.db.get_value("Purchase Invoice", s["purchase_invoice"], "bill_no"), no)
		_doc2, pr2 = self._received()
		with self.assertRaises(frappe.ValidationError):
			procurement.enter_invoice(pr2, no.lower().replace("-", " "), "[]")  # same number, typed differently

	def test_overbilled_invoice_waits_for_an_admin(self):
		_doc, pr = self._received()
		s = procurement.enter_invoice(pr, f"PROC-{frappe.generate_hash(length=6)}",
									  frappe.as_json([{"item": self.flour, "invoiced_qty": 5, "invoiced_rate": 11}]))
		self.assertEqual(s["status"], "Mismatch")
		self.assertEqual(flt(s["difference"]), 5 * 11 - 4 * 10)
		self.assertFalse(s["purchase_invoice"])
		with self.assertRaises(frappe.ValidationError):
			procurement.decide_invoice(s["name"], "approve")  # needs a note
		s = procurement.decide_invoice(s["name"], "approve", "agreed new price by phone")
		self.assertEqual(s["status"], "Posted")
		self.assertTrue(s["purchase_invoice"])
