"""Integration tests for the Eat App integration (needs a bench site, like test_restaurant_pos).

Run:  bench --site <test-site> run-tests --module restaurant_pos.tests.test_eatapp
Eat App is never called: `requests.request` is mocked with the fixtures in tests/fixtures/eatapp, and background
jobs are run inline.
"""

import hashlib
import hmac
import json
import os
from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.utils import now_datetime

try:
	from frappe.tests import IntegrationTestCase as TestCase
except ImportError:
	from frappe.tests.utils import FrappeTestCase as TestCase

from restaurant_pos import api
from restaurant_pos.eatapp import inbound, outbound
from restaurant_pos.eatapp.log import LOG
from restaurant_pos.tests.test_restaurant_pos import TestRestaurantPOS

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "eatapp")
SECRET = "s3cret-for-tests"
T1_EAT, T2_EAT = "10ce8760-75e8-4514-9f6f-508eace277ef", "b9317712-574f-4abe-821c-593438ae1fab"


def raw_fixture(name):
	with open(os.path.join(FIX, name), "rb") as fh:
		return fh.read()


class Resp:
	def __init__(self, status=200, data=None):
		self.status_code = status
		self._data = data if data is not None else {}
		self.content = json.dumps(self._data).encode()
		self.text = self.content.decode()

	def json(self):
		return self._data


class FakeEatApp:
	"""Records every call; answers from fixtures. Set .down = True to simulate an outage."""

	def __init__(self):
		self.calls, self.down = [], False

	def __call__(self, method, url, params=None, json=None, headers=None, timeout=None):
		import requests

		self.calls.append({"method": method, "url": url, "params": params, "json": json, "headers": headers})
		if self.down:
			raise requests.ConnectionError("down")
		if url.endswith("/groups"):
			return Resp(200, _load("groups.json"))
		if url.endswith("/restaurants"):
			return Resp(200, _load("restaurants.json"))
		if url.endswith("/resources"):
			return Resp(200, _load("resources.json"))
		if url.endswith("/concierge/v2/reservations") and method == "GET":
			return Resp(200, _load("reservations_list.json"))
		return Resp(200, {"ok": True})


def _load(name):
	return json.loads(raw_fixture(name))


_real_enqueue = frappe.enqueue


def run_inline(method, **kwargs):
	"""frappe.enqueue replacement: Eat App jobs run now (as the worker would after commit); others as usual."""
	if not (isinstance(method, str) and method.startswith("restaurant_pos.eatapp.")):
		return _real_enqueue(method, **kwargs)
	for k in ("queue", "enqueue_after_commit", "job_id", "deduplicate", "timeout", "now", "at_front"):
		kwargs.pop(k, None)
	return frappe.get_attr(method)(**kwargs)


class TestEatApp(TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		TestRestaurantPOS.setUpClass.__func__(cls)  # same company / outlet / menu as the POS tests
		from restaurant_pos.install import ensure_eatapp

		ensure_eatapp()
		tables = frappe.get_all("RPOS Table", filters={"outlet": cls.outlet.name}, pluck="name", order_by="name")
		cls.t1, cls.t2 = tables[0], tables[1]

	def setUp(self):
		frappe.set_user("Administrator")
		for name in frappe.get_all("RPOS Reservation", filters={"eat_reservation_id": ["like", "res-%"]}, pluck="name"):
			order = frappe.db.get_value("RPOS Reservation", name, "order")
			if order and frappe.db.get_value("RPOS Order", order, "status") in ("Open", "On Hold", "Billed"):
				api.cancel_order(None, order, frappe.db.get_value("RPOS Order", order, "version"), "test cleanup")
			frappe.delete_doc("RPOS Reservation", name, force=True, ignore_permissions=True)
		frappe.db.delete(LOG)
		for t in (self.t1, self.t2):
			frappe.db.set_value("RPOS Table", t, {"status": "Available", "current_order": None})
		frappe.db.set_value("RPOS Table", self.t1, "eatapp_table_id", T1_EAT)
		frappe.db.set_value("RPOS Table", self.t2, "eatapp_table_id", T2_EAT)
		s = frappe.get_single("RPOS Eat App Settings")
		s.update({"enabled": 1, "environment": "Sandbox", "api_host": "https://mock.eat", "api_token": "tok-test",
				  "webhook_secret": SECRET, "signature_mode": "HMAC-SHA256", "signature_header": "X-Eat-Signature",
				  "pos_api_base": "https://mock.eat/pos/v3", "pos_ticket_path": "/tickets", "auto_open_ticket_on_seat": 1,
				  "rate_limit_per_minute": 10000, "max_attempts": 3, "push_walk_ins": 0})
		s.set("outlets", [{"outlet": self.outlet.name, "restaurant_id": "rest-olaya", "enabled": 1}])
		s.flags.ignore_permissions = True
		s.save()
		frappe.clear_document_cache("RPOS Eat App Settings", "RPOS Eat App Settings")
		frappe.cache().delete_value(f"rpos_eatapp_bucket::{frappe.local.site}")
		self.fake = FakeEatApp()
		self._p = [patch("requests.request", self.fake), patch("frappe.enqueue", run_inline)]
		for p in self._p:
			p.start()

	def tearDown(self):
		for p in self._p:
			p.stop()
		frappe.local.request = None

	# ---------------------------------------------------------------- helpers
	def deliver(self, fixture, secret=SECRET):
		from werkzeug.test import EnvironBuilder
		from werkzeug.wrappers import Request

		raw = raw_fixture(fixture)
		sig = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
		env = EnvironBuilder(method="POST", data=raw, headers={"X-Eat-Signature": sig, "Content-Type": "application/json"}).get_environ()
		frappe.local.request = Request(env)
		frappe.local.response = frappe._dict()
		with patch("frappe.db.commit"):
			inbound.webhook()
		return frappe.local.response

	def res(self, rid="res-1001"):
		name = frappe.db.get_value("RPOS Reservation", {"eat_reservation_id": rid})
		return frappe.get_doc("RPOS Reservation", name) if name else None

	def logs(self, **f):
		return frappe.get_all(LOG, filters=f, fields=["name", "event_type", "status", "payload", "attempts", "idempotency_key"], order_by="creation asc")

	# ---------------------------------------------------------------- webhooks
	def test_bad_signature_is_rejected(self):
		r = self.deliver("reservation_confirmed.json", secret="wrong")
		self.assertEqual(r.get("http_status_code"), 401)
		self.assertIsNone(self.res())
		self.assertFalse(self.logs())

	def test_booking_arrives_exactly_once(self):
		r = self.deliver("reservation_confirmed.json")
		self.assertEqual(r.get("result"), "accepted")
		res = self.res()
		self.assertEqual(res.status, "Confirmed")
		self.assertEqual(res.party_size, 4)
		self.assertEqual(res.channel, "Wddk")
		self.assertEqual(res.tables, self.t1)
		self.assertTrue(res.customer)
		self.assertEqual(frappe.db.get_value("Customer", res.customer, "mobile_no"), "+966500000001")
		again = self.deliver("reservation_confirmed.json")  # replayed delivery
		self.assertEqual(again.get("result"), "duplicate")
		self.assertEqual(frappe.db.count("RPOS Reservation", {"eat_reservation_id": "res-1001"}), 1)
		self.assertEqual(frappe.db.count("Customer", {"mobile_no": "+966500000001"}), 1)
		self.assertNotIn("966500000001", self.logs()[0].get("payload") or "")  # raw copy cleared after processing

	def test_older_event_does_not_overwrite(self):
		self.deliver("reservation_confirmed.json")
		self.deliver("reservation_stale.json")  # canceled, but older updated_at
		self.assertEqual(self.res().status, "Confirmed")
		self.assertEqual(self.logs(event_type="update_reservation")[0].status, "Ignored")

	def test_seat_opens_ticket_then_eatapp_move_moves_it(self):
		self.deliver("reservation_confirmed.json")
		self.deliver("reservation_seated.json")
		res = self.res()
		order = frappe.get_doc("RPOS Order", res.order)
		self.assertEqual(order.table, self.t1)
		self.assertEqual(order.eat_reservation_id, "res-1001")
		self.assertEqual(frappe.db.get_value("RPOS Table", self.t1, "current_order"), order.name)
		opened = [c for c in self.fake.calls if c["url"].endswith("/pos/v3/tickets")]
		self.assertEqual(opened[-1]["json"]["ticket"]["status"], "open")
		self.assertEqual(opened[-1]["json"]["metadata"]["eat_reservation_id"], "res-1001")
		self.deliver("reservation_moved.json")
		self.assertEqual(frappe.db.get_value("RPOS Order", order.name, "table"), self.t2)
		self.assertFalse(frappe.db.get_value("RPOS Table", self.t1, "current_order"))
		self.assertFalse(any(c["url"].endswith("/move") for c in self.fake.calls))  # an Eat App move is not echoed back

	# ---------------------------------------------------------------- outbound
	def test_pos_move_bill_close_and_invoice_reference(self):
		self.deliver("reservation_confirmed.json")
		self.deliver("reservation_seated.json")
		o = api.get_order(self.res().order)
		o = api.transfer_table(None, o["name"], o["version"], self.t2)
		move = [c for c in self.fake.calls if c["url"].endswith("/move")][-1]["json"]
		self.assertEqual(move["changes"]["table_ids"], [[T1_EAT], [T2_EAT]])
		self.assertEqual(move["changes"]["service_table_ids"], [[self.t1], [self.t2]])
		o = api.save_order(None, o["name"], o["version"], [{"menu_item": "RPOS-TEST-PANEER", "qty": 1}], send_kot=1)
		bill = api.make_bill(None, o["name"])
		self.assertEqual([c for c in self.fake.calls if "/tickets" in c["url"]][-1]["json"]["ticket"]["status"], "cheque_dropped")
		res = api.settle_bill(None, bill["name"], [{"mode_of_payment": self.cash, "amount": bill["payable_amount"]}], "eat-k1")
		closed = [c for c in self.fake.calls if c["url"].endswith("/tickets")][-1]["json"]
		self.assertEqual(closed["ticket"]["status"], "closed")
		self.assertAlmostEqual(closed["total_spend"], bill["payable_amount"], places=2)
		si = frappe.get_doc("Sales Invoice", res["bill"]["sales_invoice"])
		self.assertEqual(si.docstatus, 1)
		self.assertEqual(si.rpos_eat_reservation_id, "res-1001")
		self.assertEqual(self.res().status, "Completed")

	def test_host_cancel_patches_eatapp(self):
		self.deliver("reservation_confirmed.json")
		api_mod = frappe.get_module("restaurant_pos.eatapp.api")
		api_mod.reservation_action(self.res().name, "cancel")
		patch_call = [c for c in self.fake.calls if c["method"] == "PATCH"][-1]
		self.assertTrue(patch_call["url"].endswith("/concierge/v2/reservations/res-1001"))
		self.assertEqual(patch_call["json"], {"status": "canceled"})
		self.assertEqual(patch_call["headers"]["X-Restaurant-ID"], "rest-olaya")
		self.assertEqual(patch_call["headers"]["Authorization"], "Bearer tok-test")
		self.assertEqual(self.res().status, "Cancelled")

	def test_eatapp_down_pos_keeps_working_then_recovers(self):
		self.deliver("reservation_confirmed.json")
		self.fake.down = True
		self.deliver("reservation_seated.json")  # ticket opens in the POS although Eat App is unreachable
		order = self.res().order
		self.assertTrue(order)
		row = self.logs(event_type="ticket.open")[0]
		self.assertEqual(row.status, "Failed")
		self.fake.down = False
		frappe.db.set_value(LOG, row.name, {"next_retry_at": now_datetime() - timedelta(seconds=1), "creation": now_datetime() - timedelta(minutes=5)})
		outbound.drain()
		self.assertEqual(frappe.db.get_value(LOG, row.name, "status"), "Done")

	def test_dead_letter_after_max_attempts(self):
		self.deliver("reservation_confirmed.json")
		self.fake.down = True
		self.deliver("reservation_seated.json")
		row = self.logs(event_type="ticket.open")[0]
		for _ in range(5):
			if frappe.db.get_value(LOG, row.name, "status") == "Dead":
				break
			frappe.db.set_value(LOG, row.name, "status", "Pending")
			outbound.send_log(row.name)
		self.assertEqual(frappe.db.get_value(LOG, row.name, "status"), "Dead")
		self.assertEqual(frappe.db.get_value(LOG, row.name, "attempts"), 3)

	def test_walk_ins_stay_local_by_default(self):
		o = api.save_order(None, None, None, [{"menu_item": "RPOS-TEST-PANEER", "qty": 1}],
						   draft=api.open_order(None, "Dine-in", self.t2, 2))
		self.assertFalse(self.fake.calls)
		self.assertFalse(self.logs())
		api.cancel_order(None, o["name"], o["version"], "test cleanup")

	def test_queue_failure_never_blocks_the_pos(self):
		with patch("restaurant_pos.eatapp.outbound.order_event", side_effect=RuntimeError("boom")):
			o = api.save_order(None, None, None, [{"menu_item": "RPOS-TEST-PANEER", "qty": 1}],
							   draft=api.open_order(None, "Dine-in", self.t2, 2))
		self.assertEqual(api.get_order(o["name"])["status"], "Open")
		api.cancel_order(None, o["name"], api.get_order(o["name"])["version"], "test cleanup")

	# ---------------------------------------------------------------- poll + settings
	def test_reconciliation_poll_is_idempotent(self):
		with patch("frappe.db.commit"):
			inbound.reconcile(force=True)
			inbound.reconcile(force=True)
		self.assertEqual(frappe.db.count("RPOS Reservation", {"eat_reservation_id": ["in", ("res-2001", "res-2002")]}), 2)
		self.assertEqual(self.res("res-2002").status, "Booked")
		gets = [c for c in self.fake.calls if c["method"] == "GET" and c["url"].endswith("/reservations")]
		self.assertTrue(all(c["params"].get("start_time_on") for c in gets))

	def test_rate_limit_defers_instead_of_failing(self):
		frappe.db.set_single_value("RPOS Eat App Settings", "rate_limit_per_minute", 1)
		frappe.clear_document_cache("RPOS Eat App Settings", "RPOS Eat App Settings")
		self.deliver("reservation_confirmed.json")
		eat = frappe.get_module("restaurant_pos.eatapp.api")
		eat.reservation_action(self.res().name, "arrive")  # first request uses the only token
		eat.reservation_action(self.res().name, "no_show")
		statuses = {r.event_type: r.status for r in self.logs()}
		self.assertEqual(statuses.get("reservation.no_show"), "Pending")  # waits for the bucket, not Failed

	def test_connection_and_status_loading(self):
		eat = frappe.get_module("restaurant_pos.eatapp.api")
		r = eat.test_connection()
		self.assertEqual(r["restaurants"][0]["id"], "rest-olaya")
		self.assertEqual(self.fake.calls[1]["headers"]["X-Group-ID"], "grp-1")
		out = eat.load_statuses()
		self.assertEqual(out["found"], 6)
