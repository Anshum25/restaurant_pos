"""Moyasar gateway tests. No network: MoyasarClient HTTP is mocked. Every test is rolled back.

Run: bench --site <site> run-tests --module restaurant_pos.moyasar.tests.test_moyasar
Needs an RPOS outlet (RPOS Settings > Default Outlet) whose company uses SAR, with at least one menu item.
"""

import json
import uuid
from decimal import Decimal
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from restaurant_pos import api as pos
from restaurant_pos.moyasar import api as mapi
from restaurant_pos.moyasar import processing, reconcile
from restaurant_pos.moyasar.client import MoyasarClient, MoyasarError
from restaurant_pos.moyasar.utils import from_halalas, strip_card_fields, to_halalas

SECRET = "whsec_test_" + "x" * 21
CLIENT = "restaurant_pos.moyasar.processing.MoyasarClient"


def _resp(status, body):
	r = MagicMock()
	r.status_code = status
	r.content = json.dumps(body).encode()
	r.json.return_value = body
	r.reason = "X"
	return r


class TestHelpers(IntegrationTestCase):
	def test_halalas(self):
		self.assertEqual(to_halalas(Decimal("56.56")), 5656)
		self.assertEqual(to_halalas(56.56), 5656)
		self.assertEqual(to_halalas("0.01"), 1)
		self.assertEqual(to_halalas("1000.005"), 100001)  # ROUND_HALF_UP
		self.assertEqual(to_halalas("0.004"), 0)
		self.assertEqual(from_halalas(5656), Decimal("56.56"))
		self.assertEqual(from_halalas(1), Decimal("0.01"))
		with self.assertRaises(ValueError):
			from_halalas("12.5")

	def test_strip_card_fields(self):
		clean = strip_card_fields({"source": {"number": "4111-11XX-XXXX-1111", "cvc": "123", "name": "A B",
											   "message": "card 4111111111111111 declined", "company": "visa"}})
		self.assertNotIn("number", clean["source"])
		self.assertNotIn("cvc", clean["source"])
		self.assertNotIn("4111111111111111", clean["source"]["message"])
		self.assertEqual(clean["source"]["company"], "visa")

	def test_key_prefixes(self):
		doc = frappe.get_single("Moyasar Settings")
		doc.flags.skip_remote = True
		doc.enabled = 0
		doc.publishable_key, doc.secret_key = "pk_test_abc", "sk_live_abc"
		with self.assertRaises(frappe.ValidationError):
			doc.validate()
		doc.publishable_key, doc.secret_key = "xx_test_abc", "sk_test_abc"
		with self.assertRaises(frappe.ValidationError):
			doc.validate()
		doc.publishable_key, doc.secret_key = "pk_test_abc", "sk_test_abc"
		doc.validate()
		self.assertEqual(doc.mode, "Test")

	def test_bad_keys_401(self):
		with patch("restaurant_pos.moyasar.client._get_session") as s:
			s.return_value.request.return_value = _resp(401, {"type": "authentication_error", "message": "Invalid"})
			with self.assertRaises(MoyasarError) as e:
				MoyasarClient("sk_test_bad").ping()
			self.assertTrue(e.exception.is_auth_error)
			self.assertEqual(s.return_value.request.call_count, 1)  # 401 is not retried

	def test_settings_rejects_bad_keys(self):
		doc = frappe.get_single("Moyasar Settings")
		doc.update({"enabled": 1, "publishable_key": "pk_test_abc", "secret_key": "sk_test_abc"})
		with patch("restaurant_pos.moyasar.client._get_session") as s:
			s.return_value.request.return_value = _resp(401, {"type": "authentication_error", "message": "x"})
			with self.assertRaises(frappe.ValidationError):
				doc._check_connection("pk_test_abc", "sk_test_abc")

	def test_raw_card_never_sent(self):
		with self.assertRaises(ValueError):
			MoyasarClient("sk_test_x").create_payment(given_id=str(uuid.uuid4()), amount=100, currency="SAR",
													  description="x", callback_url=None,
													  source={"type": "creditcard", "number": "4111"})

	def test_state_machine(self):
		self.assertEqual(processing.next_status("Paid", "failed"), "Paid")
		self.assertEqual(processing.next_status("Initiated", "failed"), "Failed")
		self.assertEqual(processing.next_status("Authorized", "captured"), "Captured")
		self.assertEqual(processing.next_status("Paid", "refunded"), "Refunded")
		self.assertIsNone(processing.next_status("Initiated", "weird"))


class TestFlow(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.outlet = frappe.db.get_single_value("RPOS Settings", "default_outlet")
		company = cls.outlet and frappe.db.get_value("RPOS Outlet", cls.outlet, "company")
		if not company or frappe.get_cached_value("Company", company, "default_currency") != "SAR":
			raise __import__("unittest").SkipTest("needs a SAR RPOS outlet as default outlet")
		cls.company = company

	def setUp(self):
		frappe.set_user("Administrator")
		from restaurant_pos.moyasar.setup import pick_payment_account

		s = frappe.get_single("Moyasar Settings")
		s.update({"enabled": 1, "publishable_key": "pk_test_unit", "secret_key": "sk_test_unit",
				  "webhook_secret": SECRET, "company": self.company, "currency": "SAR",
				  "payment_account": pick_payment_account(self.company, "SAR"), "capture_mode": "Automatic"})
		s.flags.skip_remote = True
		s.save()
		frappe.db.set_single_value("RPOS Settings", "require_shift", 0)
		frappe.clear_document_cache("RPOS Settings", "RPOS Settings")
		frappe.clear_document_cache("Moyasar Settings", "Moyasar Settings")
		frappe.flags.in_test = True

	def tearDown(self):
		frappe.db.rollback()
		frappe.clear_document_cache("Moyasar Settings", "Moyasar Settings")
		frappe.clear_document_cache("RPOS Settings", "RPOS Settings")

	def _bill(self):
		item = frappe.get_all("RPOS Menu Item", filters={"disabled": 0, "available": 1}, pluck="name", limit=1)[0]
		o = pos.open_order(None, order_type="Takeaway")
		o = pos.save_order(None, o["name"], o["version"], lines=json.dumps([{"menu_item": item, "qty": 2}]), send_kot=1)
		return pos.make_bill(None, o["name"])

	def _checkout(self):
		b = self._bill()
		with patch.object(processing, "MoyasarClient"), patch.object(mapi, "MoyasarClient"):
			cfg = mapi.get_checkout_config("RPOS Bill", b["name"])
		return b, cfg

	def _payment(self, cfg, status="paid", amount=None, **kw):
		return {"id": cfg["given_id"], "status": status, "amount": amount if amount is not None else cfg["amount_halalas"],
				"currency": "SAR", "captured": 0, "refunded": 0, "metadata": cfg["metadata"],
				"source": {"type": "creditcard", "company": "mada", "number": "440647******1234", "message": kw.get("msg", "")}}

	def _pes(self, cfg):
		return frappe.get_all("Payment Entry", filters={"reference_no": cfg["given_id"], "docstatus": 1}, pluck="name")

	def _webhook(self, body, fetch):
		old_request = getattr(frappe.local, "request", None)
		frappe.local.request = MagicMock()
		raw = json.dumps(body).encode()
		frappe.local.request.content_length = len(raw)
		frappe.local.request.mimetype = "application/json"
		frappe.local.request.get_data.return_value = raw
		frappe.local.request_ip = "127.0.0.1"
		frappe.local.response = frappe._dict()
		with patch.object(mapi, "MoyasarClient") as c:
			c.return_value.fetch_payment.side_effect = fetch
			try:
				out = mapi._webhook()
			finally:
				frappe.local.request = old_request
		return out, frappe.local.response.get("http_status_code")

	def test_checkout_amount_is_server_side(self):
		b, cfg = self._checkout()
		self.assertEqual(cfg["amount_halalas"], to_halalas(b["payable_amount"]))
		self.assertNotIn("secret_key", json.dumps(cfg))
		self.assertEqual(frappe.db.get_value("Moyasar Payment", cfg["name"], "status"), "Pending")

	def test_paid_creates_one_payment_entry_and_duplicates_are_idempotent(self):
		b, cfg = self._checkout()
		p = self._payment(cfg)
		for _ in range(3):
			processing.process_payment_result(p)
		self.assertEqual(len(self._pes(cfg)), 1)
		self.assertEqual(frappe.db.get_value("RPOS Bill", b["name"], "status"), "Paid")

	def test_late_failed_does_not_downgrade(self):
		_, cfg = self._checkout()
		processing.process_payment_result(self._payment(cfg))
		processing.process_payment_result(self._payment(cfg, "failed"))
		self.assertEqual(frappe.db.get_value("Moyasar Payment", cfg["name"], "status"), "Paid")
		self.assertEqual(len(self._pes(cfg)), 1)

	def test_amount_mismatch_no_payment_entry(self):
		b, cfg = self._checkout()
		processing.process_payment_result(self._payment(cfg, amount=cfg["amount_halalas"] - 1))
		self.assertEqual(frappe.db.get_value("Moyasar Payment", cfg["name"], "status"), "Amount Mismatch")
		self.assertFalse(self._pes(cfg))
		self.assertEqual(frappe.db.get_value("RPOS Bill", b["name"], "status"), "Draft")

	def test_webhook_wrong_secret_401(self):
		_, cfg = self._checkout()
		body = {"id": str(uuid.uuid4()), "type": "payment_paid", "secret_token": "wrong", "live": False,
				"data": self._payment(cfg)}
		_, code = self._webhook(body, lambda pid: self._payment(cfg))
		self.assertEqual(code, 401)
		self.assertFalse(self._pes(cfg))

	def test_webhook_forged_paid_but_api_failed(self):
		_, cfg = self._checkout()
		body = {"id": str(uuid.uuid4()), "type": "payment_paid", "secret_token": SECRET, "live": False,
				"data": self._payment(cfg, "paid")}
		_, code = self._webhook(body, lambda pid: self._payment(cfg, "failed", msg="Declined"))
		self.assertEqual(code, 200)
		self.assertFalse(self._pes(cfg))
		self.assertEqual(frappe.db.get_value("Moyasar Payment", cfg["name"], "status"), "Failed")

	def test_webhook_replay_one_payment_entry(self):
		_, cfg = self._checkout()
		body = {"id": str(uuid.uuid4()), "type": "payment_paid", "secret_token": SECRET, "live": False,
				"data": {"id": cfg["given_id"]}}
		fetch = MagicMock(return_value=self._payment(cfg))
		self._webhook(body, fetch)
		out, code = self._webhook(body, fetch)
		self.assertEqual(code, 200)
		self.assertTrue(out.get("duplicate"))
		self.assertEqual(fetch.call_count, 1)
		self.assertEqual(len(self._pes(cfg)), 1)

	def test_callback_ignores_tampered_status(self):
		_, cfg = self._checkout()
		frappe.form_dict.update({"status": "paid", "message": "APPROVED"})
		with patch.object(mapi, "MoyasarClient") as c:
			c.return_value.fetch_payment.return_value = self._payment(cfg, "failed")
			resp = mapi.callback(id=cfg["given_id"], status="paid")
		self.assertEqual(resp.status_code, 302)
		self.assertIn("moyasar_payment=" + cfg["name"], resp.location)
		self.assertFalse(self._pes(cfg))

	def test_reconciliation_heals_missed_webhook(self):
		_, cfg = self._checkout()
		frappe.db.set_value("Moyasar Payment", cfg["name"], {"status": "Initiated", "modified": frappe.utils.add_to_date(None, minutes=-10)},
							update_modified=False)
		with patch.object(reconcile, "MoyasarClient") as c:
			c.return_value.fetch_payment.return_value = self._payment(cfg)
			reconcile.run()
		self.assertEqual(len(self._pes(cfg)), 1)

	def test_manual_capture(self):
		_, cfg = self._checkout()
		processing.process_payment_result(self._payment(cfg, "authorized"))
		self.assertEqual(frappe.db.get_value("Moyasar Payment", cfg["name"], "status"), "Authorized")
		self.assertFalse(self._pes(cfg))
		captured = dict(self._payment(cfg, "captured"), captured=cfg["amount_halalas"])
		with patch.object(mapi, "MoyasarClient") as c:
			c.return_value.capture_payment.return_value = captured
			st = mapi.capture_payment(cfg["name"])
		c.return_value.capture_payment.assert_called_once_with(cfg["given_id"], cfg["amount_halalas"])
		self.assertTrue(st["settled"])
		self.assertEqual(len(self._pes(cfg)), 1)

	def test_given_id_reuse_is_idempotent(self):
		with patch("restaurant_pos.moyasar.client._get_session") as s, patch("time.sleep"):
			import requests

			s.return_value.request.side_effect = [requests.Timeout(), _resp(201, {"id": "g1", "status": "paid"})]
			gid = str(uuid.uuid4())
			MoyasarClient("sk_test_x").create_payment(given_id=gid, amount=100, currency="SAR", description="x",
													  callback_url=None, source={"type": "token", "token": "token_x"})
			bodies = [c.kwargs["json"]["given_id"] for c in s.return_value.request.call_args_list]
		self.assertEqual(bodies, [gid, gid])

	def test_guard_blocks_cash_while_card_in_flight(self):
		b, cfg = self._checkout()
		processing.process_payment_result(self._payment(cfg, "initiated"))
		with self.assertRaises(frappe.ValidationError):
			pos.settle_bill(None, b["name"], json.dumps([{"mode_of_payment": "Cash", "amount": b["payable_amount"]}]))
