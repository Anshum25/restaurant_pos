"""Unit tests for restaurant_pos.eatapp.core (no Frappe needed).

Run anywhere:  python -m unittest restaurant_pos.tests.test_eatapp_core
On a bench:    bench --site <site> run-tests --module restaurant_pos.tests.test_eatapp_core
"""

import base64
import hashlib
import hmac
import json
import os
import unittest
from datetime import datetime

from restaurant_pos.eatapp import core

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "eatapp")


def fixture(name):
	with open(os.path.join(FIX, name), encoding="utf-8") as fh:
		return json.load(fh)


class Clock:
	def __init__(self):
		self.t = 1000.0

	def __call__(self):
		return self.t


class TestRateLimiter(unittest.TestCase):
	def test_burst_then_refill(self):
		clock, store = Clock(), core.DictStore()
		b = core.TokenBucket(60, store, clock=clock)
		for _ in range(60):
			self.assertEqual(b.try_acquire(), 0)
		wait = b.try_acquire()
		self.assertGreater(wait, 0)
		self.assertLessEqual(wait, 1.01)
		clock.t += 1.0  # 60/min = 1 token per second
		self.assertEqual(b.try_acquire(), 0)
		self.assertGreater(b.try_acquire(), 0)

	def test_configurable_rate(self):
		clock, store = Clock(), core.DictStore()
		b = core.TokenBucket(6, store, clock=clock)
		self.assertTrue(all(b.try_acquire() == 0 for _ in range(6)))
		self.assertAlmostEqual(b.try_acquire(), 10.0, places=3)

	def test_shared_store(self):
		clock, store = Clock(), core.DictStore()
		a = core.TokenBucket(2, store, clock=clock)
		b = core.TokenBucket(2, store, clock=clock)
		self.assertEqual(a.try_acquire(), 0)
		self.assertEqual(b.try_acquire(), 0)
		self.assertGreater(a.try_acquire(), 0)  # two workers share one bucket


class TestSignature(unittest.TestCase):
	raw = b'{"data":{"id":"1","type":"reservation"}}'

	def test_hmac_hex_and_base64(self):
		mac = hmac.new(b"s3cret", self.raw, hashlib.sha256)
		self.assertTrue(core.verify_signature("HMAC-SHA256", "s3cret", self.raw, mac.hexdigest()))
		self.assertTrue(core.verify_signature("HMAC-SHA256", "s3cret", self.raw, "sha256=" + mac.hexdigest()))
		self.assertTrue(core.verify_signature("HMAC-SHA256", "s3cret", self.raw, base64.b64encode(mac.digest()).decode()))

	def test_bad_signature(self):
		self.assertFalse(core.verify_signature("HMAC-SHA256", "s3cret", self.raw, "deadbeef"))
		self.assertFalse(core.verify_signature("HMAC-SHA256", "s3cret", self.raw, None))
		self.assertFalse(core.verify_signature("HMAC-SHA256", "", self.raw, "x"))  # no stored secret = reject
		tampered = self.raw.replace(b"1", b"2")
		mac = hmac.new(b"s3cret", self.raw, hashlib.sha256).hexdigest()
		self.assertFalse(core.verify_signature("HMAC-SHA256", "s3cret", tampered, mac))

	def test_shared_secret(self):
		self.assertTrue(core.verify_signature("Shared Secret Header", "abc", self.raw, sent_secret="abc"))
		self.assertFalse(core.verify_signature("Shared Secret Header", "abc", self.raw, sent_secret="abd"))
		self.assertTrue(core.verify_signature("None (development only)", "", self.raw))


class TestParsing(unittest.TestCase):
	def test_reservation(self):
		data, meta = core.unwrap(fixture("reservation_confirmed.json"))
		r = core.parse_reservation(data)
		self.assertEqual(r["id"], "res-1001")
		self.assertEqual(r["covers"], 4)
		self.assertEqual(r["status"], "confirmed")
		self.assertEqual(r["guest_name"], "Noura Alharbi")
		self.assertEqual(r["source"], "Wddk")
		self.assertEqual(r["restaurant_id"], "rest-olaya")
		self.assertEqual(r["table_ids"], ["10ce8760-75e8-4514-9f6f-508eace277ef"])
		self.assertEqual(core.entity_type(data), "reservation")

	def test_move_changes(self):
		data, meta = core.unwrap(fixture("reservation_moved.json"))
		ch = core.parse_changes(meta)
		self.assertEqual(ch["table_ids"][1], ["b9317712-574f-4abe-821c-593438ae1fab"])
		self.assertEqual(ch["service_table_ids"], (["01"], ["02"]))

	def test_dedupe_keys(self):
		data, meta = core.unwrap(fixture("reservation_confirmed.json"))
		self.assertEqual(core.dedupe_key(data, meta, "evt-9"), "evt:evt-9")
		self.assertEqual(core.dedupe_key(data, meta), "num:257001:res-1001")
		self.assertEqual(core.dedupe_key(data, {}), "reservation:res-1001:2026-12-02T09:00:00Z")
		d2, m2 = core.unwrap(fixture("reservation_seated.json"))
		self.assertNotEqual(core.dedupe_key(data, meta), core.dedupe_key(d2, m2))

	def test_out_of_order(self):
		self.assertTrue(core.is_newer("2026-12-02T17:05:00Z", datetime(2026, 12, 2, 9, 0)))
		self.assertFalse(core.is_newer("2026-12-01T08:00:00Z", datetime(2026, 12, 2, 9, 0)))
		self.assertTrue(core.is_newer(None, datetime(2026, 12, 2, 9, 0)))  # unknown: accept

	def test_times(self):
		self.assertEqual(core.parse_time("2026-12-02T17:05:00Z"), datetime(2026, 12, 2, 17, 5))
		self.assertEqual(core.parse_time("2026-12-02T20:05:00+03:00"), datetime(2026, 12, 2, 17, 5))
		self.assertEqual(core.parse_local_time("2026-12-02T20:00:00"), datetime(2026, 12, 2, 20, 0))
		self.assertEqual(core.parse_local_time("2026-12-02T17:00:00Z"), datetime(2026, 12, 2, 20, 0))
		self.assertEqual(core.parse_time(1711523679), datetime(2024, 3, 27, 7, 14, 39))
		self.assertIsNone(core.parse_time("not a date"))


class TestStatusMapping(unittest.TestCase):
	rows = [{"eat_status": e, "pos_status": p, "use_for_outbound": o} for e, p, o in core.DEFAULT_STATUS_MAP]

	def test_inbound(self):
		self.assertEqual(core.map_inbound("seated", self.rows), "Seated")
		self.assertEqual(core.map_inbound("SEATED", self.rows), "Seated")
		self.assertEqual(core.map_inbound("partially_seated", self.rows), "Seated")
		self.assertIsNone(core.map_inbound("unknown", self.rows))

	def test_outbound_prefers_ticked_row(self):
		self.assertEqual(core.map_outbound("Seated", self.rows), "seated")
		self.assertEqual(core.map_outbound("Cancelled", self.rows), "canceled")
		self.assertEqual(core.map_outbound("No-show", self.rows), "no_show")
		self.assertEqual(core.map_outbound("Completed", self.rows), "finished")
		self.assertEqual(core.map_outbound("Booked", self.rows), "not_confirmed")  # no tick: first row
		self.assertIsNone(core.map_outbound("Nope", self.rows))


class TestRetries(unittest.TestCase):
	def test_backoff(self):
		self.assertEqual([core.backoff_seconds(i) for i in (1, 2, 3, 4)], [30, 60, 120, 240])
		self.assertEqual(core.backoff_seconds(30), 3600)

	def test_retryable(self):
		for code in (None, 0, 429, 500, 503):
			self.assertTrue(core.is_retryable(code))
		for code in (400, 401, 404, 422):
			self.assertFalse(core.is_retryable(code))


class TestRedaction(unittest.TestCase):
	def test_secrets_and_pii(self):
		red = core.redact({"api_token": "abc", "Authorization": "Bearer x", "idempotency_token": "keep",
						   "data": {"attributes": {"first_name": "Noura", "phone": "+966500000001", "email": "noura@example.com", "covers": 4}}})
		self.assertEqual(red["api_token"], "***")
		self.assertEqual(red["Authorization"], "***")
		self.assertEqual(red["idempotency_token"], "keep")
		a = red["data"]["attributes"]
		self.assertNotIn("500000", a["phone"])
		self.assertTrue(a["email"].startswith("n***@"))
		self.assertEqual(a["covers"], 4)
		self.assertNotEqual(a["first_name"], "Noura")


class TestPayloads(unittest.TestCase):
	def test_ticket(self):
		p = core.ticket_payload({"order_id": "RPOS-ORD-1", "reservation_id": "res-1001", "status": "closed", "table_name": "T1",
								 "service_table_ids": ["RPOS-TBL-0001"], "table_ids": ["eat-1"], "subtotal": 100, "tax": 15, "total_spend": 115})
		self.assertEqual(p["ticket"], {"status": "closed"})
		self.assertEqual(p["metadata"], {"eat_reservation_id": "res-1001"})
		self.assertEqual(p["total_spend"], 115.0)
		with self.assertRaises(ValueError):
			core.ticket_payload({"order_id": "x", "status": "paid"})

	def test_move(self):
		p = core.move_payload("O1", "res-1", ["e1"], ["e2"], ["T1"], ["T2"])
		self.assertEqual(p["changes"]["table_ids"], [["e1"], ["e2"]])
		self.assertEqual(p["changes"]["service_table_ids"], [["T1"], ["T2"]])


if __name__ == "__main__":
	unittest.main()
