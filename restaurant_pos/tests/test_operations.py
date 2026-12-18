"""Daily operations: timed item on/off, cash book in the drawer, day end, riders, stock count, order register."""

import frappe
from frappe.utils import add_days, add_to_date, flt, now_datetime, nowdate

from restaurant_pos import api, delivery, finance, operations, shifts, stock_ops
from restaurant_pos.tests import test_restaurant_pos as base

LASSI = "RPOS-TEST-LASSI"


class TestOperations(base.RPOSTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		operations.ensure_cash_reasons()
		# delivery tickets are held during prayer: the result must not depend on the time of day
		frappe.db.set_single_value("RPOS Settings", "prayer_automation", 0)
		frappe.clear_document_cache("RPOS Settings", "RPOS Settings")
		frappe.db.delete("RPOS Day End", {"outlet": cls.outlet.name})

	def _takeaway(self, order_type="Takeaway"):
		d = api.open_order(None, order_type)
		return api.save_order(None, None, None, [{"menu_item": LASSI, "qty": 2}], send_kot=1, draft=d)

	def _pay(self, o):
		bill = api.make_bill(None, o["name"])
		api.settle_bill(None, bill["name"], [{"mode_of_payment": self.cash, "amount": bill["payable_amount"]}], frappe.generate_hash(length=10))
		return bill

	def test_item_off_for_one_order_type_then_back_by_itself(self):
		stock_ops.switch_off([LASSI], "Takeaway", "2h", reason="Out of yoghurt")
		with self.assertRaises(frappe.ValidationError):
			self._takeaway()
		self.assertIn(LASSI, stock_ops.boot_item_off(self.outlet.name)["Takeaway"])
		self.assertNotIn(LASSI, stock_ops.boot_item_off(self.outlet.name)["Dine-in"])
		stock_ops.restore_due()  # not due yet
		self.assertIn(LASSI, stock_ops.blocked_for(self.outlet.name, "Takeaway"))
		frappe.db.set_value("RPOS Item Off", {"menu_item": LASSI, "active": 1}, "off_until", add_to_date(now_datetime(), minutes=-1))
		stock_ops.restore_due()
		self.assertNotIn(LASSI, stock_ops.blocked_for(self.outlet.name, "Takeaway"))
		o = self._takeaway()
		api.cancel_order(None, o["name"], o["version"], "test cleanup")

	def test_item_off_everywhere_and_manual_switch(self):
		stock_ops.switch_off([LASSI], "All", "tomorrow")
		self.assertEqual(frappe.db.get_value("RPOS Menu Item", LASSI, "available"), 0)
		api.toggle_item_availability(None, LASSI, 1)
		self.assertFalse(stock_ops._still_off(LASSI, "All"))
		self.assertEqual(frappe.db.get_value("RPOS Menu Item", LASSI, "available"), 1)
		with self.assertRaises(frappe.ValidationError):
			stock_ops.switch_off([LASSI], "All", "custom", until=add_to_date(now_datetime(), hours=-1))

	def test_cash_book_moves_the_expected_drawer(self):
		shift = api._open_shift(self.outlet.name)
		if not shift:
			api.open_shift(None, opening_cash=100)
			shift = api._open_shift(self.outlet.name)
		s = frappe.get_doc("RPOS Shift", shift)

		def drawer():
			return next((flt(r["expected_amount"]) for r in shifts.expected(s)[0] if r["mode_of_payment"] == self.cash), 0)

		before = drawer()
		names = operations.add_cash_entries("Expense", [{"reason": "Repairs", "amount": 30, "mode_of_payment": self.cash}])
		operations.add_cash_entries("Top-up", [{"reason": "Change from office", "amount": 50, "mode_of_payment": self.cash}])
		self.assertEqual(flt(drawer() - before), 20)
		operations.cancel_cash_entry(names[0], "Entered twice")
		self.assertEqual(flt(drawer() - before), 50)
		with self.assertRaises(frappe.ValidationError):
			operations.cancel_cash_entry(names[0], "again")
		with self.assertRaises(frappe.ValidationError):
			operations.add_cash_entries("Expense", [{"reason": "Repairs", "amount": -5, "mode_of_payment": self.cash}])
		with self.assertRaises(frappe.ValidationError):  # a withdrawal reason is not an expense reason
			operations.add_cash_entries("Expense", [{"reason": "Bank deposit", "amount": 5, "mode_of_payment": self.cash}])

	def test_cash_reason_with_account_posts_a_balanced_journal(self):
		account = frappe.db.get_value("Account", {"company": base.COMPANY, "root_type": "Expense", "is_group": 0, "account_type": ["in", ["", None]]}, "name") or \
			frappe.db.get_value("Account", {"company": base.COMPANY, "root_type": "Expense", "is_group": 0}, "name")
		operations.save_cash_reason("RPOS Test Gas", "Expense", account)
		name = operations.add_cash_entries("Expense", [{"reason": "RPOS Test Gas", "amount": 12.5, "mode_of_payment": self.cash}])[0]
		je = frappe.get_doc("Journal Entry", frappe.db.get_value("RPOS Cash Entry", name, "journal_entry"))
		self.assertEqual((je.docstatus, flt(je.total_debit), flt(je.total_credit)), (1, 12.5, 12.5))
		self.assertEqual(next(a.account for a in je.accounts if a.debit), account)
		operations.cancel_cash_entry(name, "test cleanup")
		self.assertEqual(frappe.db.get_value("Journal Entry", je.name, "docstatus"), 2)

	def test_vat_expense_is_one_row_in_the_cash_book(self):
		if not api._open_shift(self.outlet.name):
			api.open_shift(None, opening_cash=100)
		operations.add_cash_entries("Top-up", [{"reason": "Change from office", "amount": 200, "mode_of_payment": self.cash}])
		s = frappe.get_doc("RPOS Shift", api._open_shift(self.outlet.name))

		def drawer():
			return next((flt(r["expected_amount"]) for r in shifts.expected(s)[0] if r["mode_of_payment"] == self.cash), 0)

		before, spent = drawer(), flt(operations.cash_book()["totals"]["Expense"])
		finance.record_movement("Expense", 23, finance.cash_form()["categories"][0], "RPOS Test napkins", tax_amount=3)
		book = operations.cash_book()
		rows = [r for r in book["rows"] if "RPOS Test napkins" in (r["explanation"] or "")]
		self.assertEqual([(r["entry_type"], flt(r["amount"])) for r in rows], [("Expense", 23)])
		self.assertEqual((flt(drawer() - before), flt(book["totals"]["Expense"]) - spent), (-23, 23))  # counted once
		operations.cancel_cash_entry(rows[0]["name"], "test cleanup")
		self.assertEqual(flt(drawer() - before), 0)

	def test_day_end_needs_a_reason_when_orders_are_open(self):
		o = self._takeaway()
		with self.assertRaises(frappe.ValidationError):
			operations.close_day(nowdate())
		operations.close_day(nowdate(), override_reason="Customer comes back tomorrow")
		d = operations.day_end(nowdate())
		self.assertIn("orders", [c["key"] for c in d["closed"]["exceptions"]])
		with self.assertRaises(frappe.ValidationError):  # nothing moves in a closed day
			operations.add_cash_entries("Expense", [{"reason": "Repairs", "amount": 5, "mode_of_payment": self.cash}])
		with self.assertRaises(frappe.ValidationError):
			operations.close_day(nowdate(), override_reason="second time")
		self.assertTrue(operations.day_end_history())
		operations.reopen_day(nowdate(), "Closed too early")
		api.cancel_order(None, o["name"], api.get_order(o["name"])["version"], "test cleanup")

	def test_delivery_goes_out_and_arrives(self):
		rider = operations.save_rider("RPOS Test Rider", "0500000000")
		o = self._takeaway("Delivery")
		operations.move_order(o["name"], "Ready")
		job = operations.assign_rider(o["name"], rider)
		self.assertEqual(flt(frappe.db.get_value("RPOS Delivery Job", job, "cash_to_collect")), 160)
		with self.assertRaises(frappe.ValidationError):
			operations.move_delivery(job, "Delivered")  # must leave first
		operations.move_delivery(job, "Out for Delivery")
		self.assertEqual(frappe.get_all("RPOS KOT", filters={"order": o["name"]}, pluck="status"), ["Served"])
		with self.assertRaises(frappe.ValidationError):
			operations.assign_rider(o["name"], rider)
		operations.move_delivery(job, "Delivered", "Reception")
		row = next(r for r in operations.deliveries()["rows"] if r.name == o["name"])
		self.assertEqual((row.job_status, row.received_by), ("Delivered", "Reception"))
		self._pay(api.get_order(o["name"]))

	def test_rider_details_follow_the_deliveries_screen(self):
		rider = operations.save_rider("RPOS Test Partner", "0500000001", rider_type="Delivery partner", partner="Fast", on_shift=1)
		o = self._takeaway("Delivery")
		operations.move_order(o["name"], "Ready")
		job = operations.assign_rider(o["name"], rider)
		self.assertIn("/rider?", delivery.assign_link(o["name"])["rider_link"])
		for status in ("Out for Delivery", "Delivered"):
			operations.move_delivery(job, status, "Reception")
			self.assertEqual(frappe.db.get_value("RPOS Delivery Assignment", {"order": o["name"]}, "status"), status)
		self._pay(api.get_order(o["name"]))

	def test_register_live_board_and_controls(self):
		o = self._takeaway()
		self.assertIn(o["name"], [r.name for r in operations.live_orders()["rows"]])
		bill = self._pay(o)
		r = operations.order_register(nowdate(), nowdate(), "Takeaway", "Paid", bill["name"])
		self.assertEqual([x.name for x in r["rows"]], [o["name"]])
		self.assertEqual(flt(r["rows"][0]["payable"]), flt(bill["payable_amount"]))
		self.assertEqual(len(operations.order_register(add_days(nowdate(), -6), nowdate())["trend"]), 7)
		c = operations.controls()
		self.assertTrue(any(x["name"] == LASSI for x in c["top"] + c["low"]))
		operations.due_payments()
		operations.cash_book()

	def test_stock_count_posts_the_difference(self):
		if not self.outlet.warehouse:
			self.skipTest("outlet has no warehouse")
		code = "RPOS-TEST-FLOUR"
		if not frappe.db.exists("Item", code):
			frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": "_Test Item Group", "stock_uom": "Nos", "is_stock_item": 1,
							"valuation_rate": 4}).insert()
		if not frappe.db.exists("RPOS Raw Material", {"item": code}):
			frappe.get_doc({"doctype": "RPOS Raw Material", "item": code, "item_name": code, "uom": "Nos", "par_level": 100}).insert()
		res = stock_ops.submit_count([{"item": code, "counted_qty": 7}])
		self.assertEqual(res["status"], "Posted")
		self.assertEqual(flt(frappe.db.get_value("Bin", {"item_code": code, "warehouse": self.outlet.warehouse}, "actual_qty")), 7)
		self.assertIn(nowdate(), stock_ops.count_sheet()["days"])
		with self.assertRaises(frappe.ValidationError):
			stock_ops.submit_count([{"item": code, "counted_qty": -1}])
		rows = [i for g in stock_ops.purchase_suggestions(7)["suppliers"] for i in g["items"] if i["item"] == code]
		self.assertEqual(flt(rows[0]["qty"]), 93)  # par level 100, 7 in stock

	def test_cashier_cannot_use_manager_tools(self):
		try:
			self._login_as("Cashier")
			operations.cash_book()
			for fn, args in ((operations.day_end, ()), (operations.controls, ()), (stock_ops.count_sheet, ()), (stock_ops.switch_off, ([LASSI],)),
							 (operations.reopen_day, (nowdate(), "because I want"))):
				with self.assertRaises(frappe.PermissionError, msg=fn.__name__):
					fn(*args)
		finally:
			frappe.set_user("Administrator")

	def _credit_bill(self):
		mode = "RPOS Test On Account"
		if not frappe.db.exists("Mode of Payment", mode):
			frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": mode, "type": "General"}).insert()
		outlet = frappe.get_doc("RPOS Outlet", self.outlet.name)
		if mode not in [p.mode_of_payment for p in outlet.payment_modes]:
			outlet.append("payment_modes", {"mode_of_payment": mode, "is_credit": 1})
			outlet.save()
		customer = frappe.db.get_value("Customer", {"name": ["!=", self.outlet.customer], "disabled": 0}, "name")
		o = self._takeaway()
		frappe.db.set_value("RPOS Order", o["name"], "customer", customer)
		bill = api.make_bill(None, o["name"])
		api.settle_bill(None, bill["name"], [{"mode_of_payment": mode, "amount": bill["payable_amount"]}], frappe.generate_hash(length=10))
		return bill

	def test_due_is_collected_once_and_leaves_the_book_when_cancelled(self):
		bill = self._credit_bill()
		self.assertIn(bill["name"], [r.name for r in operations.due_payments()["rows"]])
		with self.assertRaises(frappe.ValidationError):
			operations.collect_due(bill["name"], flt(bill["payable_amount"]) + 1, self.cash)
		first = operations.collect_due(bill["name"], 60, self.cash)
		self.assertEqual(flt(first["left"]), flt(bill["payable_amount"]) - 60)
		rest = operations.collect_due(bill["name"], first["left"], self.cash)
		self.assertEqual(flt(rest["left"]), 0)
		with self.assertRaises(frappe.ValidationError):
			operations.collect_due(bill["name"], 1, self.cash)
		frappe.get_doc("Payment Entry", rest["payment_entry"]).cancel()
		self.assertEqual(frappe.db.get_value("RPOS Cash Entry", rest["entry"], "status"), "Cancelled")
		self.assertEqual(flt(operations._due_rows(self.outlet.name, bill["name"])[0].due), flt(first["left"]))

	def test_second_count_waits_for_the_first(self):
		code = frappe.db.get_value("RPOS Raw Material", {"item": "RPOS-TEST-FLOUR"}, "item")
		if not code:
			self.test_stock_count_posts_the_difference()
			code = "RPOS-TEST-FLOUR"
		try:
			self._login_as("Manager")
			first = stock_ops.submit_count([{"item": code, "counted_qty": 5}])
			self.assertEqual(first["status"], "Pending Approval")
			with self.assertRaises(frappe.ValidationError):
				stock_ops.submit_count([{"item": code, "counted_qty": 5}])
		finally:
			frappe.set_user("Administrator")
		stock_ops.decide_count(first["name"], 1)
		self.assertEqual(flt(frappe.db.get_value("Bin", {"item_code": code, "warehouse": self.outlet.warehouse}, "actual_qty")), 5)

	def test_online_timer_does_not_bring_back_a_sold_out_dish(self):
		told = []
		original = stock_ops._online
		stock_ops._online = lambda item, on: told.append((item, on))
		try:
			stock_ops.switch_off([LASSI], "Online", "2h")
			self.assertEqual(stock_ops.online_ok(LASSI, 1), 0)
			frappe.db.set_value("RPOS Menu Item", LASSI, "available", 0)
			frappe.db.set_value("RPOS Item Off", {"menu_item": LASSI, "active": 1}, "off_until", add_to_date(now_datetime(), minutes=-1))
			stock_ops.restore_due()
			self.assertEqual(told, [(LASSI, 0)])
		finally:
			stock_ops._online = original
			frappe.db.set_value("RPOS Menu Item", LASSI, "available", 1)

	def test_rider_collects_packaging_and_cancelled_orders_do_not_linger(self):
		rider = operations.save_rider("RPOS Test Rider 2")
		o = self._takeaway("Delivery")
		outlet = api._outlet()
		row = frappe.get_doc("RPOS Order", o["name"])
		self.assertEqual(operations._to_collect(outlet, [row])[o["name"]], 160 + flt(outlet.packaging_charge))
		operations.assign_rider(o["name"], rider)

		def waiting():
			return next(c["count"] for c in operations.day_end(nowdate())["checks"] if c["key"] == "delivery")

		n = waiting()
		api.cancel_order(None, o["name"], api.get_order(o["name"])["version"], "test cleanup")
		self.assertEqual(waiting(), n - 1)
