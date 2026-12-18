"""Workflow: the state of each step follows the outlet's real records."""

import frappe

from restaurant_pos import api, pipeline
from restaurant_pos.tests import test_restaurant_pos as base

STATES = {"done", "todo", "attention", "live"}
# the simple flow: setup, selling, buying & stock (public/js/rpos_flow.js)
KEYS = {"identity", "taxes", "floors", "stations", "menu", "payments", "users", "shift", "open_orders", "kitchen", "to_pay",
		"dayend", "requests", "purchasing", "receive", "supinvoices", "stockcount"}


class TestPipeline(base.RPOSTestCase):
	def _steps(self):
		frappe.clear_document_cache("RPOS Outlet", self.outlet.name)
		return pipeline.get_pipeline()["steps"]

	def test_every_step_has_a_known_state(self):
		steps = self._steps()
		self.assertEqual(set(steps), KEYS)
		self.assertEqual({r["state"] for r in steps.values()} - STATES, set())
		self.assertEqual(steps["floors"]["state"], "done")  # the test outlet has two tables
		self.assertEqual(steps["menu"]["state"], "done")  # categories and dishes
		self.assertEqual(steps["receive"]["work"], 1)

	def test_missing_company_details_and_tax_are_to_do(self):
		old = frappe.db.get_value("RPOS Outlet", self.outlet.name, ["vat_number", "cr_number"], as_dict=True)
		frappe.db.set_value("RPOS Outlet", self.outlet.name, {"vat_number": None, "cr_number": None})
		try:
			steps = self._steps()
			self.assertEqual((steps["identity"]["state"], steps["identity"]["req"]), ("todo", 1))
			self.assertEqual(steps["taxes"]["state"], "todo")  # setUpClass takes the tax template off
			frappe.db.set_value("RPOS Outlet", self.outlet.name, {"vat_number": "300000000000003", "cr_number": "1010000000"})
			self.assertEqual(self._steps()["identity"]["state"], "done")
		finally:
			frappe.db.set_value("RPOS Outlet", self.outlet.name, dict(old))
			frappe.clear_document_cache("RPOS Outlet", self.outlet.name)

	def test_an_open_order_is_counted(self):
		before = self._steps()
		d = api.open_order(None, "Takeaway")
		o = api.save_order(None, None, None, [{"menu_item": "RPOS-TEST-LASSI", "qty": 1}], send_kot=0, draft=d)
		try:
			self.assertEqual(self._steps()["open_orders"]["n"], before["open_orders"]["n"] + 1)
		finally:
			api.cancel_order(None, o["name"], o["version"], "test cleanup")
