"""Integration tests for the menu rules (menu_rules.py): channel prices, schedules, combos, subcategories.

Run:  bench --site <test-site> set-config allow_tests true
      bench --site <test-site> run-tests --module restaurant_pos.tests.test_menu_rules
Uses ERPNext's standard test records (_Test Company etc.), like test_restaurant_pos.
"""

import unittest

import frappe
from frappe.utils import flt

try:
	from frappe.tests import IntegrationTestCase as TestCase
except ImportError:  # older frappe
	from frappe.tests.utils import FrappeTestCase as TestCase

from restaurant_pos import api, menu_core, menu_rules
from restaurant_pos.tests.test_restaurant_pos import COMPANY, _ensure_item

OUTLET = "RPOS Test Outlet"
DISH, DRINK, COMBO = "RPOS-TEST-M1-GRILL", "RPOS-TEST-M1-JUICE", "RPOS-TEST-M1-MEAL"


def _station(name):
	if not frappe.db.exists("RPOS Kitchen Station", name):
		frappe.get_doc({"doctype": "RPOS Kitchen Station", "station_name": name, "station_type": "Other"}).insert()


def _menu_item(code, **values):
	if not frappe.db.exists("RPOS Menu Item", code):
		frappe.get_doc({"doctype": "RPOS Menu Item", "item": code, "item_name": code, "category": "RPOS M1 Cat"}).insert()
	doc = frappe.get_doc("RPOS Menu Item", code)
	doc.update({"available": 1, "disabled": 0, "is_combo": 0, "available_days": None, "available_from": None,
				"available_to": None, **values})
	doc.set("channel_prices", values.get("channel_prices", []))
	doc.set("combo_items", values.get("combo_items", []))
	doc.save()
	frappe.clear_document_cache("RPOS Menu Item", code)
	return doc


class TestMenuRules(TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		if not menu_rules.schema_ready():
			raise unittest.SkipTest("bench migrate has not added the menu rule fields yet")
		from restaurant_pos.install import ensure_roles

		ensure_roles()
		for code, rate in ((DISH, 50), (DRINK, 10), (COMBO, 55)):
			_ensure_item(code, rate)
		if not frappe.db.exists("RPOS Outlet", OUTLET):
			api.do_quick_setup(COMPANY, OUTLET, tables=2, import_items=0)
		cls.outlet = frappe.get_doc("RPOS Outlet", OUTLET)
		cls.outlet.taxes_and_charges = None
		cls.outlet.service_charge_percent = 0
		cls.outlet.save()
		frappe.db.set_single_value("RPOS Settings", "default_outlet", OUTLET)
		frappe.db.set_single_value("RPOS Settings", "require_shift", 0)
		frappe.db.set_single_value("RPOS Settings", "auto_86_by_stock", 0)
		frappe.db.set_single_value("RPOS Settings", "void_needs_manager_pin", 0)  # voids below run without a PIN
		frappe.clear_document_cache("RPOS Settings", "RPOS Settings")
		_station("M1 Grill")
		_station("M1 Bar")
		if not frappe.db.exists("RPOS Menu Category", "RPOS M1 Cat"):
			frappe.get_doc({"doctype": "RPOS Menu Category", "category_name": "RPOS M1 Cat", "default_station": "M1 Grill"}).insert()
		cls.token = None

	def setUp(self):
		frappe.local.rpos_menu_cats = None
		frappe.local.rpos_plates = None
		_menu_item(DISH, station="M1 Grill")
		_menu_item(DRINK, station="M1 Bar")

	def _draft(self, order_type="Takeaway"):
		return api.open_order(self.token, order_type)

	def _cancel(self, o):
		api.cancel_order(self.token, o["name"], api.get_order(o["name"])["version"], "test cleanup")

	# ------------------------------------------------------------ channel prices
	def test_channel_fixed_price_and_markup(self):
		_menu_item(DISH, station="M1 Grill", channel_prices=[
			{"channel": "Takeaway", "rate": 45},
			{"channel": "Delivery", "markup_percent": 10},
		])
		o = api.save_order(self.token, None, None, [{"menu_item": DISH, "qty": 2}], draft=self._draft("Takeaway"))
		self.assertEqual(flt(o["items"][0]["rate"]), 45)
		self._cancel(o)
		o = api.save_order(self.token, None, None, [{"menu_item": DISH, "qty": 1}], draft=self._draft("Delivery"))
		self.assertEqual(flt(o["items"][0]["rate"]), 55)
		self._cancel(o)

	def test_not_sold_on_channel_is_refused(self):
		_menu_item(DISH, station="M1 Grill", channel_prices=[{"channel": "Takeaway", "unavailable": 1}])
		with self.assertRaises(frappe.ValidationError):
			api.save_order(self.token, None, None, [{"menu_item": DISH, "qty": 1}], draft=self._draft("Takeaway"))

	# ------------------------------------------------------------ schedules
	def test_dish_off_schedule_is_refused(self):
		weekday, _now = menu_rules.now_point()
		other_day = menu_core.DAYS[(weekday + 3) % 7]
		_menu_item(DISH, station="M1 Grill", available_days=other_day)
		with self.assertRaises(frappe.ValidationError):
			api.save_order(self.token, None, None, [{"menu_item": DISH, "qty": 1}], draft=self._draft())
		_menu_item(DISH, station="M1 Grill", available_days=menu_core.DAYS[weekday])
		frappe.local.rpos_menu_cats = None
		o = api.save_order(self.token, None, None, [{"menu_item": DISH, "qty": 1}], draft=self._draft())
		self.assertTrue(o["name"])
		self._cancel(o)

	def test_category_schedule_applies_to_its_dishes(self):
		weekday, _now = menu_rules.now_point()
		cat = frappe.get_doc("RPOS Menu Category", "RPOS M1 Cat")
		cat.available_days = menu_core.DAYS[(weekday + 2) % 7]
		cat.save()
		try:
			frappe.local.rpos_menu_cats = None
			self.assertTrue(menu_rules.block_reason(frappe.get_doc("RPOS Menu Item", DISH)))
		finally:
			cat.available_days = None
			cat.save()
			frappe.local.rpos_menu_cats = None

	# ------------------------------------------------------------ combos
	def test_combo_goes_to_each_dish_station_and_void_reaches_all_tickets(self):
		_menu_item(COMBO, station="M1 Grill", is_combo=1,
				   combo_items=[{"menu_item": DISH, "qty": 1}, {"menu_item": DRINK, "qty": 2}])
		o = api.save_order(self.token, None, None, [{"menu_item": COMBO, "qty": 2}], send_kot=1, draft=self._draft())
		self.assertEqual(flt(o["net_total"]), 110)  # one bill line at the combo's own price
		self.assertEqual(len(o["items"]), 1)
		kots = {k["station"]: k for k in o["new_kots"]}
		self.assertEqual(set(kots), {"M1 Grill", "M1 Bar"})
		self.assertEqual(flt(kots["M1 Grill"]["items"][0]["qty"]), 2)  # 1 grill x 2 meals
		self.assertEqual(flt(kots["M1 Bar"]["items"][0]["qty"]), 4)  # 2 juices x 2 meals
		row = o["items"][0]["name"]
		o = api.void_item(self.token, o["name"], o["version"], row, 1, "test", manager_pin=None)
		self.assertEqual(flt(frappe.get_doc("RPOS KOT", kots["M1 Bar"]["name"]).items[0].qty), 2)
		o = api.void_item(self.token, o["name"], o["version"], row, 1, "test", manager_pin=None)
		for k in kots.values():
			self.assertEqual(frappe.db.get_value("RPOS KOT", k["name"], "status"), "Cancelled")
		self._cancel(o)

	def test_combo_rows_are_validated(self):
		with self.assertRaises(frappe.ValidationError):
			menu_rules.clean_combo(COMBO, [{"menu_item": COMBO, "qty": 1}])
		_menu_item(COMBO, is_combo=1, combo_items=[{"menu_item": DISH, "qty": 1}])
		with self.assertRaises(frappe.ValidationError):  # no combos inside combos
			menu_rules.clean_combo(DISH, [{"menu_item": COMBO, "qty": 1}])
		with self.assertRaises(frappe.ValidationError):
			menu_rules.clean_combo(COMBO, [])

	# ------------------------------------------------------------ subcategories
	def test_category_cannot_sit_inside_itself(self):
		for name, parent in (("RPOS M1 Top", None), ("RPOS M1 Sub", "RPOS M1 Top")):
			if not frappe.db.exists("RPOS Menu Category", name):
				frappe.get_doc({"doctype": "RPOS Menu Category", "category_name": name, "parent_category": parent}).insert()
		frappe.local.rpos_menu_cats = None
		with self.assertRaises(frappe.ValidationError):
			menu_rules.check_category_parent("RPOS M1 Top", "RPOS M1 Sub")
		menu_rules.check_category_parent("RPOS M1 Sub", "RPOS M1 Top")  # fine

	# ------------------------------------------------------------ stock
	def test_stock_outs_off_by_default(self):
		self.assertEqual(menu_rules.stock_outs()["enabled"], 0)
