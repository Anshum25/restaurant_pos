"""Integration tests for the CRM (crm.py): coupons on bills, usage limits, vouchers, feedback links, campaigns, credit.

Run:  bench --site <test-site> set-config allow_tests true
      bench --site <test-site> run-tests --module restaurant_pos.tests.test_crm
Uses ERPNext's standard test records (_Test Company etc.), like test_restaurant_pos.
"""

import unittest

import frappe
from frappe.utils import add_days, flt, getdate, nowdate

try:
	from frappe.tests import IntegrationTestCase as TestCase
except ImportError:  # older frappe
	from frappe.tests.utils import FrappeTestCase as TestCase

from restaurant_pos import api, crm, crm_core
from restaurant_pos.tests.test_restaurant_pos import COMPANY, _ensure_item

OUTLET = "RPOS Test Outlet"
DISH = "RPOS-TEST-CRM-DISH"
GUEST = "RPOS CRM Test Guest"


class TestCRM(TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		if not crm.schema_ready():
			raise unittest.SkipTest("bench migrate has not created the CRM tables yet")
		from restaurant_pos.install import ensure_roles

		ensure_roles()
		_ensure_item(DISH, 100)
		if not frappe.db.exists("RPOS Outlet", OUTLET):
			api.do_quick_setup(COMPANY, OUTLET, tables=2, import_items=0)
		cls.outlet = frappe.get_doc("RPOS Outlet", OUTLET)
		cls.outlet.taxes_and_charges = None
		cls.outlet.service_charge_percent = 0
		cls.outlet.save()
		frappe.db.set_single_value("RPOS Settings", "default_outlet", OUTLET)
		frappe.db.set_single_value("RPOS Settings", "require_shift", 0)
		frappe.clear_document_cache("RPOS Settings", "RPOS Settings")
		if not frappe.db.exists("RPOS Menu Category", "RPOS CRM Cat"):
			frappe.get_doc({"doctype": "RPOS Menu Category", "category_name": "RPOS CRM Cat", "default_station": "Kitchen"}).insert()
		if not frappe.db.exists("RPOS Menu Item", DISH):
			frappe.get_doc({"doctype": "RPOS Menu Item", "item": DISH, "item_name": DISH, "category": "RPOS CRM Cat"}).insert()
		if not frappe.db.exists("Customer", {"customer_name": GUEST}):
			frappe.get_doc({"doctype": "Customer", "customer_name": GUEST, "customer_group": "_Test Customer Group",
							"territory": "_Test Territory", "email_id": "crm-guest@example.com"}).insert()
		cls.guest = frappe.db.get_value("Customer", {"customer_name": GUEST}, "name")
		cls.cash = next((p.mode_of_payment for p in cls.outlet.payment_modes if p.is_cash), cls.outlet.payment_modes[0].mode_of_payment)
		cls.credit = next((p.mode_of_payment for p in cls.outlet.payment_modes if p.is_credit), None)

	def _bill(self, customer=None, **kw):
		o = api.save_order(None, None, None, [{"menu_item": DISH, "qty": 2}], send_kot=1, draft=api.open_order(None, "Takeaway"))
		return api.make_bill(None, o["name"], customer=customer, **kw)

	def _pay(self, b, mode=None):
		return api.settle_bill(None, b["name"], [{"mode_of_payment": mode or self.cash, "amount": b["payable_amount"]}],
							   frappe.generate_hash(length=10))

	def _coupon(self, code, **kw):
		frappe.db.delete("RPOS Coupon", {"name": code})
		args = {"discount_type": "Percent", "discount_value": 10}
		args.update(kw)
		return crm.save_coupon(code, **args)

	# ------------------------------------------------------------ coupons
	def test_coupon_sets_the_discount_without_approval(self):
		self._coupon("CRMTEST10", max_discount=15)
		b = self._bill(coupon=" crmtest10 ")
		self.assertEqual(b["coupon_code"], "CRMTEST10")
		self.assertEqual(b["discount_reason"], crm.COUPON_REASON)
		self.assertEqual(flt(b["discount_amount"]), 15)  # 10% of 200 = 20, capped at 15
		self.assertFalse(b["discount_approved_by"])

	def test_one_use_coupon_is_used_up_by_payment_only(self):
		self._coupon("CRMONCE", max_uses=1)
		first = self._bill(coupon="CRMONCE")
		second = self._bill(coupon="CRMONCE")  # both drafts are fine: nothing is used until paid
		self._pay(first)
		with self.assertRaises(frappe.ValidationError):
			self._pay(second)  # checked again at payment
		with self.assertRaises(frappe.ValidationError):
			self._bill(coupon="CRMONCE")
		api.make_bill(None, second["order"], bill=second["name"], coupon="")  # removing it lets the bill be paid
		self.assertFalse(frappe.db.get_value("RPOS Bill", second["name"], "coupon_code"))

	def test_expired_and_personal_coupons(self):
		self._coupon("CRMOLD", valid_to=add_days(nowdate(), -1))
		with self.assertRaises(frappe.ValidationError):
			self._bill(coupon="CRMOLD")
		v = crm.issue_voucher(self.guest, "Amount", 30)
		with self.assertRaises(frappe.ValidationError):
			self._bill(coupon=v.name)  # walk-in customer
		b = self._bill(customer=self.guest, coupon=v.name)
		self.assertEqual(flt(b["discount_amount"]), 30)

	def test_coupon_reason_cannot_be_picked_by_hand(self):
		with self.assertRaises(frappe.ValidationError):
			self._bill(discount_type="Percent", discount_value=5, discount_reason=crm._coupon_reason())

	# ------------------------------------------------------------ guest profile, feedback
	def test_profile_and_consent_are_recorded(self):
		p = crm.save_profile(self.guest, tags="VIP, vip, Vegan", allergies="Nuts", consent_email=1)
		self.assertEqual(p["tags"], ["VIP", "Vegan"])
		self.assertEqual(p["consent"]["consent_email"], 1)
		self.assertTrue(p["consent_updated_on"])

	def test_guest_feedback_link(self):
		frappe.db.set_single_value("RPOS Settings", "feedback_on_receipt", 1)
		frappe.clear_document_cache("RPOS Settings", "RPOS Settings")
		b = self._bill(customer=self.guest)
		paid = self._pay(b)["bill"]
		self.assertIn("/feedback?b=", paid["feedback"]["url"])
		key = crm_core.feedback_key(crm._secret(), b["name"])
		self.assertIsNone(crm.guest_bill(b["name"], "wrong"))
		crm.submit_guest_feedback(b["name"], key, 2, comment="Cold food")
		fb = frappe.get_all("RPOS Feedback", filters={"bill": b["name"]}, fields=["kind", "status", "customer"])[0]
		self.assertEqual((fb.kind, fb.status, fb.customer), ("Complaint", "Open", self.guest))
		with self.assertRaises(frappe.ValidationError):
			crm.submit_guest_feedback(b["name"], key, 5)  # one per bill

	# ------------------------------------------------------------ campaigns
	def test_birthday_campaign_goes_once_to_consenting_guests(self):
		crm.save_profile(self.guest, birthday=str(getdate(nowdate()).replace(year=1990)), consent_email=1)
		frappe.db.delete("RPOS Campaign", {"name": "CRM Test Birthday"})
		crm.save_campaign("CRM Test Birthday", "Birthday", "Email", "Happy birthday {name}, code {coupon}", enabled=1,
						  offer_discount_type="Percent", offer_value=20)
		c = crm._campaign("CRM Test Birthday")
		self.assertIn(self.guest, [g.customer for g, _o in crm.audience(c)])
		crm.run(c)
		self.assertNotIn(self.guest, [g.customer for g, _o in crm.audience(c)])  # once per occasion
		send = frappe.get_all("RPOS Campaign Send", filters={"campaign": c.name, "customer": self.guest}, fields=["status", "coupon"])[0]
		self.assertEqual(send.status, "Sent")
		self.assertEqual(frappe.db.get_value("RPOS Coupon", send.coupon, "customer"), self.guest)
		crm.save_profile(self.guest, consent_email=0)
		frappe.db.delete("RPOS Campaign Send", {"campaign": c.name})
		self.assertNotIn(self.guest, [g.customer for g, _o in crm.audience(c)])  # no consent, no message

	# ------------------------------------------------------------ credit
	def test_credit_limit_blocks_house_account_bill(self):
		if not self.credit:
			self.skipTest("the test outlet has no credit payment method")
		cust = frappe.get_doc("Customer", self.guest)
		cust.set("credit_limits", [{"company": COMPANY, "credit_limit": 50}])
		cust.save()
		b = self._bill(customer=self.guest)
		with self.assertRaises(frappe.ValidationError):
			self._pay(b, self.credit)
