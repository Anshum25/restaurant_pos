"""End-to-end tests: order -> KOT -> bill (discount / split) -> Sales Invoice + Payment Entry.

Run:  bench --site <test-site> set-config allow_tests true
      bench --site <test-site> run-tests --app restaurant_pos
Uses ERPNext's standard test records (_Test Company etc.).
"""

import frappe
from frappe.utils import flt

try:
	from frappe.tests import IntegrationTestCase as TestCase
except ImportError:  # older frappe
	from frappe.tests.utils import FrappeTestCase as TestCase

from restaurant_pos import api

COMPANY = "_Test Company"


def _ensure_item(code, rate):
	if not frappe.db.exists("Item", code):
		frappe.get_doc(
			{"doctype": "Item", "item_code": code, "item_name": code, "item_group": "_Test Item Group",
			 "stock_uom": "Nos", "is_stock_item": 0, "is_sales_item": 1}
		).insert()
	if not frappe.db.exists("Item Price", {"item_code": code, "price_list": "Standard Selling"}):
		frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": "Standard Selling", "price_list_rate": rate}).insert()


class RPOSTestCase(TestCase):
	"""Test outlet, two dishes and a cash method, shared by the test modules."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		from restaurant_pos.install import ensure_roles

		ensure_roles()
		_ensure_item("RPOS-TEST-PANEER", 250)
		_ensure_item("RPOS-TEST-LASSI", 80)
		if not frappe.db.exists("RPOS Outlet", "RPOS Test Outlet"):
			api.do_quick_setup(COMPANY, "RPOS Test Outlet", tables=2, import_items=0)
		cls.outlet = frappe.get_doc("RPOS Outlet", "RPOS Test Outlet")
		cls.outlet.taxes_and_charges = None
		cls.outlet.service_charge_percent = 0
		cls.outlet.save()
		frappe.db.set_single_value("RPOS Settings", "default_outlet", cls.outlet.name)
		frappe.db.set_single_value("RPOS Settings", "require_shift", 0)
		frappe.db.set_single_value("RPOS Settings", "max_discount_without_pin", 10)
		frappe.clear_document_cache("RPOS Settings", "RPOS Settings")
		if not frappe.db.exists("RPOS Menu Category", "RPOS Test Cat"):
			frappe.get_doc({"doctype": "RPOS Menu Category", "category_name": "RPOS Test Cat", "default_station": "Kitchen"}).insert()
		for code in ("RPOS-TEST-PANEER", "RPOS-TEST-LASSI"):
			if not frappe.db.exists("RPOS Menu Item", code):
				frappe.get_doc({"doctype": "RPOS Menu Item", "item": code, "item_name": code, "category": "RPOS Test Cat"}).insert()
		cls.token = None  # staff = the logged-in ERPNext user (Administrator = Manager)
		cls.cash = next(p.mode_of_payment for p in cls.outlet.payment_modes if p.is_cash) if any(
			p.is_cash for p in cls.outlet.payment_modes
		) else cls.outlet.payment_modes[0].mode_of_payment

	def _login_as(self, role):
		email = f"rpos-test-{role.lower()}@example.com"
		api.create_pos_user(email, f"Test {role}", role, frappe.generate_hash(length=12))
		frappe.set_user(email)


class TestRestaurantPOS(RPOSTestCase):
	def _order(self):
		table = frappe.get_all("RPOS Table", filters={"outlet": self.outlet.name, "status": "Available"}, pluck="name")[0]
		o = api.open_order(self.token, "Dine-in", table, 2)
		self.assertIsNone(o["name"])  # a draft: the order is only created with its first dish
		o = api.save_order(
			self.token, None, None,
			[{"menu_item": "RPOS-TEST-PANEER", "qty": 2}, {"menu_item": "RPOS-TEST-LASSI", "qty": 1}], send_kot=1,
			draft=o,
		)
		return o

	def test_order_is_created_with_its_first_dish_only(self):
		table = frappe.get_all("RPOS Table", filters={"outlet": self.outlet.name, "status": "Available"}, pluck="name")[0]
		before = frappe.db.count("RPOS Order")
		d = api.open_order(self.token, "Dine-in", table, 2)
		d = api.save_order(self.token, None, None, [], guests=3, draft=d)  # guests on a draft: still nothing saved
		self.assertIsNone(d["name"])
		self.assertEqual(d["guests"], 3)
		self.assertEqual(frappe.db.count("RPOS Order"), before)
		self.assertEqual(frappe.db.get_value("RPOS Table", table, "status"), "Available")
		o = api.save_order(self.token, None, None, [{"menu_item": "RPOS-TEST-LASSI", "qty": 1}], draft=d)
		self.assertTrue(o["name"])
		self.assertEqual(frappe.db.count("RPOS Order"), before + 1)
		self.assertEqual(frappe.db.get_value("RPOS Table", table, ["status", "current_order"]), ("Occupied", o["name"]))
		back = api.save_order(self.token, o["name"], o["version"], [])  # the only dish removed before sending
		self.assertIsNone(back["name"])
		self.assertFalse(frappe.db.exists("RPOS Order", o["name"]))
		self.assertEqual(frappe.db.get_value("RPOS Table", table, ["status", "current_order"]), ("Available", None))
		t = api.open_order(self.token, "Takeaway")
		self.assertIsNone(t["name"])
		self.assertEqual(frappe.db.count("RPOS Order"), before)

	def test_server_side_pricing_and_kot(self):
		o = self._order()
		self.assertEqual(flt(o["net_total"]), 580)
		self.assertTrue(all(r["kot_status"] == "Sent" for r in o["items"]))
		self.assertEqual(len(o["new_kots"]), 1)  # both items go to the default Kitchen station
		api.cancel_order(self.token, o["name"], api.get_order(o["name"])["version"], "test cleanup")

	def test_stale_version_is_rejected(self):
		o = self._order()
		with self.assertRaises(api.RPOSStale):
			api.save_order(self.token, o["name"], o["version"] - 1, [])
		api.cancel_order(self.token, o["name"], api.get_order(o["name"])["version"], "test cleanup")

	def test_full_bill_with_discount_creates_invoice_once(self):
		o = self._order()
		bill = api.make_bill(self.token, o["name"], discount_type="Percent", discount_value=10, discount_reason="Complaint")
		self.assertEqual(flt(bill["discount_amount"]), 58)
		res = api.settle_bill(self.token, bill["name"], [{"mode_of_payment": self.cash, "amount": bill["payable_amount"]}], "k1")
		si = frappe.get_doc("Sales Invoice", res["bill"]["sales_invoice"])
		self.assertEqual(si.docstatus, 1)
		self.assertEqual(flt(si.outstanding_amount), 0)
		self.assertEqual(res["order"]["status"], "Paid")
		# retry (e.g. network glitch) must not create a second invoice
		again = api.settle_bill(self.token, bill["name"], [{"mode_of_payment": self.cash, "amount": bill["payable_amount"]}], "k1")
		self.assertTrue(again.get("repeat"))
		self.assertEqual(frappe.db.count("Sales Invoice", {"remarks": ["like", f"%{bill['name']}%"], "docstatus": 1}), 1)

	def test_split_by_item(self):
		o = self._order()
		lassi = next(r for r in o["items"] if r["menu_item"] == "RPOS-TEST-LASSI")
		b1 = api.make_bill(self.token, o["name"], rows=[{"row": lassi["name"], "qty": 1}])
		self.assertEqual(flt(b1["net_total"]), 80)
		r1 = api.settle_bill(self.token, b1["name"], [{"mode_of_payment": self.cash, "amount": 100}], "s1")
		self.assertEqual(flt(r1["change"]), flt(100 - b1["payable_amount"]))
		self.assertNotEqual(r1["order"]["status"], "Paid")
		b2 = api.make_bill(self.token, o["name"])
		self.assertEqual(flt(b2["net_total"]), 500)
		r2 = api.settle_bill(self.token, b2["name"], [{"mode_of_payment": self.cash, "amount": b2["payable_amount"]}], "s2")
		self.assertEqual(r2["order"]["status"], "Paid")

	def test_short_payment_fails(self):
		o = self._order()
		bill = api.make_bill(self.token, o["name"])
		with self.assertRaises(frappe.ValidationError):
			api.settle_bill(self.token, bill["name"], [{"mode_of_payment": self.cash, "amount": 1}], "x")
		api.cancel_draft_bill(self.token, bill["name"])
		api.cancel_order(self.token, o["name"], api.get_order(o["name"])["version"], "test cleanup")

	def test_send_to_kitchen_and_prebill_do_not_create_a_bill(self):
		o = self._order()  # sends KOT
		api.preview_bill(self.token, o["name"])  # pre-bill printout
		self.assertEqual(frappe.db.count("RPOS Bill", {"order": o["name"]}), 0)
		self.assertEqual(api.get_order(o["name"])["status"], "Open")
		api.cancel_order(self.token, o["name"], api.get_order(o["name"])["version"], "test cleanup")

	def test_role_based_access(self):
		try:
			self._login_as("Kitchen")
			self.assertEqual(api.get_boot()["me"]["role_type"], "Kitchen")
			self._login_as("Waiter")
			o = api.open_order(None, "Takeaway")
			o = api.save_order(None, None, None, [{"menu_item": "RPOS-TEST-LASSI", "qty": 1}], send_kot=1, draft=o)
			kot = o["new_kots"][0]["name"]
			with self.assertRaises(frappe.PermissionError):
				api.make_bill(None, o["name"])  # waiters cannot take payment
			with self.assertRaises(frappe.PermissionError):
				api.get_kds(None)
			with self.assertRaises(frappe.PermissionError):
				api.set_kot_status(None, kot, "Ready")
			with self.assertRaises(frappe.PermissionError):
				api.add_table(None, "TX")  # only managers add tables
			self._login_as("Kitchen")
			with self.assertRaises(frappe.PermissionError):
				api.open_order(None, "Takeaway")  # kitchen cannot take orders
			api.set_kot_status(None, kot, "Ready")
			self._login_as("Waiter")
			api.set_kot_status(None, kot, "Served")  # floor staff may mark served
		finally:
			frappe.set_user("Administrator")
		api.cancel_order(self.token, o["name"], api.get_order(o["name"])["version"], "test cleanup")

	def test_manager_creates_user_and_table(self):
		name = api.save_staff(None, "New Cashier", "Cashier", "rpos-new-cashier@example.com", frappe.generate_hash(length=12))
		user = frappe.db.get_value("RPOS Staff", name, "user")
		roles = frappe.get_roles(user)
		self.assertIn("RPOS Cashier", roles)
		self.assertIn("RPOS User", roles)
		api.save_staff(None, "New Cashier", "Kitchen", name=name)
		roles = frappe.get_roles(user)
		self.assertIn("RPOS Kitchen", roles)
		self.assertNotIn("RPOS Cashier", roles)
		tname = "T-" + frappe.generate_hash(length=5)
		api.add_table(None, tname, 6)
		self.assertTrue(frappe.db.exists("RPOS Table", {"table_name": tname, "outlet": self.outlet.name}))

	def test_pin_must_be_4_digits(self):
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc({"doctype": "RPOS Staff", "staff_name": "Bad Pin", "role_type": "Waiter", "pin": "123456"}).insert()

	def test_every_report_runs(self):
		"""All portal reports (POS + Sufra RMS analytics) run for a day and for 90 days, and their tables are well-formed."""
		from restaurant_pos import reports

		frappe.set_user("Administrator")
		today = frappe.utils.nowdate()
		keys = [r["key"] for r in reports.report_list()["reports"] if not r["key"].startswith("erp:")]
		self.assertEqual(set(keys), set(reports.REPORTS))
		for key in keys:
			for from_date in (today, frappe.utils.add_days(today, -89)):
				r = reports.get_report(key, from_date, today)
				self.assertEqual(r["report"], key)
				for t in r.get("tables", []):
					self.assertEqual(len(t["columns"]), len(t["types"]), (key, t["title"]))
					for row in t["rows"]:
						self.assertEqual(len(row), len(t["columns"]), (key, t["title"]))
				for h in r.get("heatmaps", []):
					for row in h["rows"]:
						self.assertEqual(len(row["cells"]), len(h["cols"]), (key, h["title"]))

	def test_erpnext_reports_are_listed_and_run(self):
		"""ERPNext's own accounting, selling, buying and stock reports are offered to Admins and run
		from the POS report screen with the POS period."""
		from restaurant_pos import erpnext_reports, reports

		frappe.set_user("Administrator")
		today = frappe.utils.nowdate()
		everything = reports.report_list(all_erp=1)
		listed = [r for r in everything["reports"] if r["key"].startswith(erpnext_reports.PREFIX)]
		self.assertTrue(listed, "no ERPNext reports were offered")
		self.assertEqual({r["group"] for r in listed} - {g for g, _t, _m in erpnext_reports.GROUPS}, set())
		# one well-known report of each department actually runs and comes back well-formed
		wanted = ("Trial Balance", "Stock Balance", "Item-wise Sales History", "Purchase Order Analysis")
		ran = 0
		for r in listed:
			if r["title"] not in wanted:
				continue
			out = reports.get_report(r["key"], frappe.utils.add_days(today, -30), today)
			self.assertEqual(out["report"], r["key"])
			for t in out["tables"]:
				self.assertEqual(len(t["columns"]), len(t["types"]), r["title"])
				for row in t["rows"]:
					self.assertEqual(len(row), len(t["columns"]), r["title"])
			ran += 1
		self.assertTrue(ran, "none of the expected ERPNext reports were found")

	def test_erpnext_reports_offered_are_only_the_ones_that_work(self):
		"""The default list keeps the ERPNext reports that run and return rows, and drops the ones that
		need a filter the POS cannot guess ("Please select Customer") or have nothing to show."""
		from restaurant_pos import erpnext_reports, reports

		frappe.set_user("Administrator")
		outlet = reports._outlet()
		erpnext_reports.rescan()
		# try them all: a long budget, repeated until nothing is left to try
		for _ in range(40):
			_good, pending, total = erpnext_reports.available(outlet, budget=25)
			if not pending:
				break
		self.assertTrue(total, "no ERPNext reports were found at all")
		self.assertFalse(pending, "the scan did not finish")
		verdicts = erpnext_reports._probe_load(outlet.company)["results"]
		self.assertEqual(len(verdicts), total)
		offered = {r["key"] for r in reports.report_list()["reports"] if r["key"].startswith(erpnext_reports.PREFIX)}
		for name, v in verdicts.items():
			key = erpnext_reports.PREFIX + name
			if v.get("rows"):
				self.assertIn(key, offered, name)
			else:
				self.assertNotIn(key, offered, name)  # errored, or nothing to show
		# every report still offered runs without raising
		for key in offered:
			reports.get_report(key, frappe.utils.add_days(frappe.utils.nowdate(), -30), frappe.utils.nowdate())

	def test_profit_and_loss_filters(self):
		"""The P&L runs with every value of every filter, its statement adds up, and bad filter values fall back to defaults."""
		import json

		from restaurant_pos import reports

		frappe.set_user("Administrator")
		today = frappe.utils.nowdate()
		start = frappe.utils.add_days(today, -40)
		spec = reports.FILTERS["pnl"](reports._outlet())
		for fl in spec:
			for value, _label in fl["options"]:
				r = reports.get_report("pnl", start, today, json.dumps({fl["key"]: value}))
				self.assertEqual(r["filters"][fl["key"]], str(value))
				for t in r["tables"]:
					self.assertEqual(len(t["columns"]), len(t["types"]), (fl["key"], value, t["title"]))
					for row in t["rows"]:
						self.assertEqual(len(row), len(t["columns"]), (fl["key"], value, t["title"]))
				statement = r["tables"][0]
				self.assertEqual(len(statement["row_cls"]), len(statement["rows"]))
				total = statement["columns"].index(frappe._("Total"))
				lines = {row[0]: row[total] for row in statement["rows"]}
				revenue, cost, opex, profit = (lines[frappe._(x)] for x in
											   ("Net revenue", "Total cost of sales", "Total operating expenses", "Net profit"))
				self.assertAlmostEqual(profit, revenue - cost - opex, places=2)
		r = reports.get_report("pnl", start, today, json.dumps({"cost_basis": "nonsense", "outlet": "no such outlet"}))
		self.assertEqual(r["filters"]["cost_basis"], "recipe")
		self.assertEqual(r["filters"]["outlet"], next(fl["default"] for fl in spec if fl["key"] == "outlet"))

	def test_recipe_editor_and_costing(self):
		"""A recipe saved from the dish form becomes the dish's default BOM; saving it unchanged keeps that BOM, changing
		it replaces the BOM and switches the old one off, clearing it leaves no recipe. The Recipe cost & profit report
		prices the materials and works out the profit per plate, with every filter value."""
		import json

		from restaurant_pos import backoffice, purchasing, recipes, reports

		frappe.set_user("Administrator")
		mat = frappe.db.get_value("RPOS Raw Material", {"item_name": "RPOS Test Rice"}, "name") or purchasing.save_material(
			json.dumps({"item_name": "RPOS Test Rice", "uom": "Kg", "last_rate": 10}))
		frappe.db.set_value("RPOS Raw Material", mat, "last_rate", 10)
		dish = "RPOS-TEST-PANEER"

		def save(lines):
			backoffice.save_menu_item(json.dumps({"name": dish, "item_name": dish, "category": "RPOS Test Cat", "rate": 0, "recipe": lines}))

		save([{"item": mat, "qty": 0.25}])
		first = frappe.db.get_value("Item", dish, "default_bom")
		self.assertTrue(first)
		self.assertEqual([(r.item, r.qty) for r in recipes.recipes([dish])[dish]["rows"]], [(mat, 0.25)])
		save([{"item": mat, "qty": "0.25"}])  # unchanged
		self.assertEqual(frappe.db.get_value("Item", dish, "default_bom"), first)
		save([{"item": mat, "qty": 0.3}])
		second = frappe.db.get_value("Item", dish, "default_bom")
		self.assertNotEqual(second, first)
		self.assertEqual(frappe.db.get_value("BOM", first, "is_active"), 0)
		with self.assertRaises(frappe.ValidationError):
			save([{"item": "RPOS-TEST-LASSI", "qty": 1}])  # a dish, not a raw material

		today = frappe.utils.nowdate()
		start = frappe.utils.add_days(today, -30)
		r = reports.get_report("recipe_cost", start, today, json.dumps({"dish": dish, "basis": "current"}))
		card = r["tables"][0]
		self.assertEqual(len(card["row_cls"]), len(card["rows"]))
		lines = {row[0]: row for row in card["rows"]}
		self.assertAlmostEqual(lines["RPOS Test Rice"][4], 3.0)  # 0.3 kg x 10 per kg
		cost, price, profit = (lines[frappe._(x)][4] for x in ("Ingredient cost", "Selling price (without VAT)", "Profit (margin %)"))
		self.assertAlmostEqual(cost, 3.0)
		self.assertAlmostEqual(profit, price - cost, places=6)
		for fl in reports.FILTERS["recipe_cost"](reports._outlet()):
			for value, _label in fl["options"][:4]:
				r = reports.get_report("recipe_cost", start, today, json.dumps({fl["key"]: value}))
				self.assertEqual(r["filters"][fl["key"]], str(value))
				for t in r["tables"]:
					self.assertEqual(len(t["columns"]), len(t["types"]), (fl["key"], value, t["title"]))
					for row in t["rows"]:
						self.assertEqual(len(row), len(t["columns"]), (fl["key"], value, t["title"]))

		save([])
		self.assertFalse(recipes.recipes([dish]))
		self.assertFalse(frappe.db.get_value("Item", dish, "default_bom"))
