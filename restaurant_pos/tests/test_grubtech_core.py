"""Unit tests for restaurant_pos.channels.grubtech_core (no Frappe needed).

Run anywhere:  python -m unittest restaurant_pos.tests.test_grubtech_core
On a bench:    bench --site <site> run-tests --module restaurant_pos.tests.test_grubtech_core
"""

import json
import os
import unittest

from restaurant_pos.channels import grubtech_core as gt

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "grubtech")


def fixture(name):
	with open(os.path.join(FIX, name), encoding="utf-8") as fh:
		return json.load(fh)


class TestMoney(unittest.TestCase):
	def test_minor_units(self):
		self.assertEqual(gt.money({"amount": 5200, "currencyCode": "SAR"}), 52.0)
		self.assertEqual(gt.money({"amount": 5250, "currencyCode": "KWD"}), 5.25)
		self.assertEqual(gt.money(None), 0.0)
		self.assertEqual(gt.money({"amount": "x"}), 0.0)

	def test_round_trip(self):
		self.assertEqual(gt.minor(45.5), 4550)
		self.assertEqual(gt.minor(1.234, "BHD"), 1234)


class TestNormalize(unittest.TestCase):
	def setUp(self):
		self.o = gt.normalize(fixture("order_delivery.json"), names={"MOD::abc123": "Large rice"})

	def test_header(self):
		o = self.o
		self.assertEqual(o["ext_id"], "6f1c2a9e-4b7d-4c1a-9a51-1f2d3e4c5b6a")
		self.assertEqual(o["display"], "HS-4821")
		self.assertEqual(o["channel"], "HungerStation")
		self.assertEqual(o["order_type"], "Delivery")
		self.assertTrue(o["paid"])
		self.assertEqual(o["total"], 102.0)
		self.assertEqual(o["store_id"], "b7e1c3d2-0f4a-4e9b-8c6d-2a1b3c4d5e6f")
		self.assertEqual(o["phone"], "0551234567")
		self.assertIn("Olaya", o["address"])
		self.assertIn("Ring the bell", o["note"])
		self.assertIn("Gate 2", o["note"])

	def test_items_and_modifiers(self):
		kabsa, laban = self.o["items"]
		self.assertEqual(kabsa["plu"], "CHICKEN-KABSA")
		self.assertEqual(kabsa["qty"], 2)
		self.assertEqual(kabsa["rate"], 48.0)  # 45 + 3 modifier, per unit
		self.assertEqual(kabsa["modifiers"], ["Large rice"])
		self.assertEqual(kabsa["note"], "Extra spicy")
		self.assertEqual(laban["rate"], 6.0)
		self.assertEqual(laban["modifiers"], [])
		total = sum(i["rate"] * i["qty"] for i in self.o["items"])
		self.assertAlmostEqual(total, self.o["total"])

	def test_unknown_modifier_name_falls_back_to_id(self):
		o = gt.normalize(fixture("order_delivery.json"))
		self.assertEqual(o["items"][0]["modifiers"], ["abc123"])

	def test_modifier_ids(self):
		self.assertEqual(gt.modifier_ids(fixture("order_delivery.json")), ["MOD::abc123"])

	def test_tolerant_of_missing_parts(self):
		o = gt.normalize({"id": "x", "items": [{"id": "A", "quantity": 1}], "type": "PICK_UP", "customer": {"name": "Unknown"}})
		self.assertEqual(o["order_type"], "Takeaway")
		self.assertIsNone(o["total"])
		self.assertFalse(o["paid"])
		self.assertIsNone(o["customer_name"])
		self.assertEqual(o["items"][0]["rate"], 0)

	def test_scheduled_order_noted(self):
		p = fixture("order_delivery.json")
		p["scheduledOrder"] = {"scheduleTimestamp": "2026-12-03T20:00:00Z"}
		self.assertTrue(gt.normalize(p)["note"].startswith("Scheduled for 2026-12-03T20:00:00Z"))

	def test_channel_names(self):
		self.assertEqual(gt.channel_name({"name": "jahez"}), "Jahez")
		self.assertEqual(gt.channel_name({"name": "the_chefz"}), "The Chefz")
		self.assertEqual(gt.channel_name({"name": "TheChefz"}), "The Chefz")
		self.assertEqual(gt.channel_name({"name": "some app"}), "Some App")
		self.assertEqual(gt.channel_name(None), "Grubtech")


class TestStatusCalls(unittest.TestCase):
	NOW = "2026-12-03T12:00:00Z"

	def steps(self, prev, code, order_type="Delivery"):
		return [s for s, _b in gt.status_calls(prev, code, order_type, receipt="ORD-1", now=self.NOW)]

	def test_accept_sends_accept_and_started(self):
		calls = gt.status_calls(0, gt.ACCEPTED, "Delivery", receipt="ORD-1", now=self.NOW)
		self.assertEqual(calls[0], ("accept", {"acceptedAt": self.NOW, "externalReferenceId": "ORD-1"}))
		self.assertEqual([s for s, _ in calls], ["accept", "started"])

	def test_ready_after_accept(self):
		self.assertEqual(self.steps(gt.ACCEPTED, gt.READY), ["prepared"])

	def test_skipped_states_are_filled_in(self):
		self.assertEqual(self.steps(0, gt.FINALIZED), ["accept", "started", "prepared", "dispatched", "completed"])
		self.assertEqual(self.steps(gt.READY, gt.FINALIZED, "Takeaway"), ["completed"])

	def test_cancel_and_reject(self):
		self.assertEqual(gt.status_calls(gt.ACCEPTED, gt.CANCELLED, "Delivery")[0][0], "cancel")
		self.assertEqual(gt.status_calls(0, gt.CANCELLED, "Delivery")[0][0], "reject")
		step, body = gt.status_calls(0, gt.FAILED, "Delivery", reason="Unknown item code: X")[0]
		self.assertEqual((step, body["reason"]), ("reject", "INVALID_ITEMS"))
		self.assertIn("X", body["note"])

	def test_no_calls_when_nothing_changes(self):
		self.assertEqual(self.steps(gt.READY, gt.READY), [])


class TestMenu(unittest.TestCase):
	def test_payload(self):
		items = [{"item": "CHICKEN-KABSA", "item_name": "Chicken Kabsa", "item_name_ar": "كبسة دجاج", "rate": 45,
				  "food_type": "Non-Veg", "available": 1, "groups": ["Rice"], "calories": 820,
				  "image_url": "https://x/kabsa.jpg"},
				 {"item": "LABAN", "item_name": "Laban", "rate": 6, "food_type": "Veg", "available": 0, "groups": []}]
		groups = [{"name": "Rice", "min": 0, "max": 1, "options": [{"id": "abc123", "name": "Large rice", "price": 3}]}]
		p = gt.menu_payload("store-1", "int-1", "SAR", items, groups, request_id="req-1")
		self.assertEqual((p["storeId"], p["integrationId"], p["currencyCode"], p["externalRequestId"]),
						 ("store-1", "int-1", "SAR", "req-1"))
		kabsa, laban, mod = p["items"]
		self.assertEqual(kabsa["priceInfo"]["price"], 4500)
		self.assertEqual(kabsa["name"]["translations"], {"en-us": "Chicken Kabsa", "ar-ae": "كبسة دجاج"})
		self.assertEqual(kabsa["classifications"], ["NON_VEG"])
		self.assertEqual(kabsa["modifierGroups"], [{"id": "MG::Rice"}])
		self.assertNotIn("nutritionalInfo", kabsa)  # Grubtech rejects unit "kcal"; calories are left out
		self.assertEqual(laban["availability"], "UNAVAILABLE")
		self.assertEqual((mod["id"], mod["type"], mod["priceInfo"]["price"]), ("MOD::abc123", "MODIFIER", 300))
		self.assertEqual(p["modifierGroups"], [{"id": "MG::Rice", "name": {"translations": {"en-us": "Rice", "ar-ae": "Rice"}},
												"quantityInfo": {"minPermitted": 0, "maxPermitted": 1}, "modifiers": ["MOD::abc123"]}])

	def test_drop_negative(self):
		items = [{"item": "A", "item_name": "A", "rate": 10, "groups": ["Rice", "Remove"]},
				 {"item": "D", "item_name": "Discount", "rate": -5, "groups": []}]
		groups = [{"name": "Rice", "min": 0, "max": 1, "options": [{"id": "1", "name": "Large", "price": 3},
																  {"id": "2", "name": "No rice", "price": -2}]},
				  {"name": "Remove", "min": 0, "max": 1, "options": [{"id": "3", "name": "Less", "price": -1}]}]
		out_items, out_groups, skipped = gt.drop_negative(items, groups)
		self.assertEqual([i["item"] for i in out_items], ["A"])
		self.assertEqual(out_items[0]["groups"], ["Rice"])
		self.assertEqual([(g["name"], [o["id"] for o in g["options"]]) for g in out_groups], [("Rice", ["1"])])
		self.assertEqual(sorted(skipped), ["Discount", "Less", "No rice"])
		self.assertEqual(items[0]["groups"], ["Rice", "Remove"])  # input untouched

	def test_menu_ids_match_order_ids(self):
		"""What we upload as item / modifier ids is exactly what normalize() reads back from an order."""
		p = gt.menu_payload("s", "i", "SAR", [{"item": "CHICKEN-KABSA", "item_name": "K", "rate": 1, "groups": ["Rice"]}],
							[{"name": "Rice", "options": [{"id": "abc123", "name": "Large rice", "price": 3}]}])
		uploaded = {i["id"] for i in p["items"]}
		order = fixture("order_delivery.json")
		self.assertIn(order["items"][0]["id"], uploaded)
		self.assertIn(order["items"][0]["modifiers"][0]["id"], uploaded)

	def test_availability(self):
		p = gt.availability_payload("int-1", "LABAN", "store-1", False, request_id="r")
		self.assertEqual(p, {"externalRequestId": "r", "integrationId": "int-1", "itemAvailability": [
			{"itemId": "LABAN", "storeIds": ["store-1"], "availability": "UNAVAILABLE"}]})


if __name__ == "__main__":
	unittest.main()
