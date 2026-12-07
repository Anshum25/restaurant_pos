"""Import of every template's example lines on a real site: check, import, import again.

Run:  bench --site <test-site> run-tests --module restaurant_pos.tests.test_importer
"""

import io

import frappe
from openpyxl import load_workbook

try:
	from frappe.tests import IntegrationTestCase as TestCase
except ImportError:  # older frappe
	from frappe.tests.utils import FrappeTestCase as TestCase

from restaurant_pos import api
from restaurant_pos.importer import core, load
from restaurant_pos.importer.schema import ENTITIES

OUTLET = "RPOS Test Outlet"


class TestImporter(TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		from restaurant_pos.install import ensure_roles

		ensure_roles()
		if not frappe.db.exists("RPOS Outlet", OUTLET):
			api.do_quick_setup("_Test Company", OUTLET, tables=2, import_items=0)
		frappe.db.set_single_value("RPOS Settings", "default_outlet", OUTLET)
		frappe.clear_document_cache("RPOS Settings", "RPOS Settings")
		for mode in ("Cash", "Mada"):
			if not frappe.db.exists("Mode of Payment", mode):
				frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": mode, "type": "Cash" if mode == "Cash" else "Bank"}).insert()
		if not load._opening_account(frappe.db.get_value("RPOS Outlet", OUTLET, "company")):
			company = frappe.db.get_value("RPOS Outlet", OUTLET, "company")
			parent = frappe.db.get_value("Account", {"company": company, "root_type": "Asset", "is_group": 1}, "name", order_by="lft asc")
			frappe.get_doc({"doctype": "Account", "account_name": "RPOS Test Opening", "company": company, "parent_account": parent,
							"account_type": "Temporary"}).insert()

	def _run(self, sheets, **kw):
		results, _touched = load.run(sheets, OUTLET, api._staff(None, api.ADMIN).name, **kw)
		for r in results:
			self.assertEqual(r["problems"], [], r["entity"])
			self.assertFalse(r.get("missing"), r["entity"])
		return {r["entity"]: (r["new"], r["updated"], r["skipped"]) for r in results}

	def test_examples_of_every_module(self):
		wb = load_workbook(io.BytesIO(core.template_xlsx(None, load.reference_lists())))
		for e in ENTITIES:
			for i, c in enumerate(e["columns"], 1):
				for row, v in enumerate(c["ex"], 2):
					if v != "":
						wb[e["label"]].cell(row=row, column=i).value = v
		out = io.BytesIO()
		wb.save(out)
		sheets = core.find_sheets(core.read_file("all.xlsx", out.getvalue()))
		self.assertEqual(len(sheets), len(ENTITIES))

		invoices = frappe.db.count("Sales Invoice")
		bills = frappe.db.count("RPOS Bill")
		checked = self._run(sheets, dry=True)
		self.assertEqual(frappe.db.count("RPOS Bill"), bills)  # a check saves nothing
		self.assertEqual(self._run(sheets, dry=False), checked)  # and promises exactly what the import does
		self.assertFalse(any(new for new, _updated, _skipped in self._run(sheets, dry=False).values()))  # nothing twice

		self.assertEqual(frappe.db.count("Sales Invoice"), invoices)  # history is not posted
		bill = frappe.get_doc("RPOS Bill", {"legacy_no": "10234", "outlet": OUTLET})
		self.assertEqual((bill.grand_total, sum(p.amount for p in bill.payments), str(bill.creation)[:16]), (102, 102, "2026-10-01 13:45"))
		self.assertTrue(frappe.db.exists("BOM", {"item": "D-101", "is_default": 1, "docstatus": 1}))
		self.assertTrue(frappe.db.exists("Stock Ledger Entry", {"item_code": "RM-001", "actual_qty": 120, "is_cancelled": 0}))
