"""Online orders through Grubtech (POS Suite). See grubtech_core.py for the API facts used.

Webhooks: give Grubtech the base URL  https://<site>/grubtech
  POST /grubtech/orders                    new order
  POST /grubtech/orders/{id}/cancelled     cancelled by the platform
  POST /grubtech/orders/{id}/<status>      other status notices (logged)
The same handlers are also reachable as /api/method/restaurant_pos.channels.grubtech.order|cancelled|status.
Grubtech must send the outlet's webhook key in the X-API-KEY header.
"""

import hmac
import json
import random
from datetime import datetime, timezone

import frappe
from frappe import _
from frappe.utils import cint, get_url

from restaurant_pos import channels
from restaurant_pos.channels import grubtech_core as core
from restaurant_pos.channels import orders, queue

NAME = "Grubtech"
DEFAULT_BASE = "https://api.staging.grubtech.io"


# --------------------------------------------------------------------------- helpers
def _outlets():
	return frappe.get_all("RPOS Outlet", filters={"grubtech_enabled": 1, "disabled": 0},
						  fields=["name", "grubtech_store_id", "grubtech_auto_accept"])


def _outlet_by_store(store_id):
	for o in _outlets():
		if store_id and str(store_id) == str(o.grubtech_store_id):
			return o.name
	return None


def _secret(outlet, field):
	from frappe.utils.password import get_decrypted_password

	return get_decrypted_password("RPOS Outlet", outlet, field, raise_exception=False) or ""


def _key_ok(outlet):
	"""X-API-KEY must equal the webhook key stored on the outlet. Only stored keys count, never request values."""
	sent = (frappe.get_request_header("X-API-KEY") or "").strip()
	key = _secret(outlet, "grubtech_webhook_key")
	return bool(sent and key) and hmac.compare_digest(sent.encode(), key.encode())


def _currency(outlet):
	company = frappe.get_cached_value("RPOS Outlet", outlet, "company")
	return frappe.get_cached_value("Company", company, "default_currency") or "SAR"


def _error(code, message, http):
	return http, {"code": code, "message": message, "errors": [],
				  "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


def ready(outlet):
	o = frappe.db.get_value("RPOS Outlet", outlet, ["grubtech_enabled", "grubtech_service_id"], as_dict=True)
	return bool(o and cint(o.grubtech_enabled) and o.grubtech_service_id and _secret(outlet, "grubtech_api_key"))


def _api_key(outlet, path):
	"""Grubtech issues one key per API: Menu Item API for /menu/..., Order Status API for everything else."""
	if path.startswith("/menu/"):
		return _secret(outlet, "grubtech_menu_api_key") or _secret(outlet, "grubtech_api_key")
	return _secret(outlet, "grubtech_api_key")


def _api(outlet, method, path, body=None):
	import requests

	base = (frappe.db.get_value("RPOS Outlet", outlet, "grubtech_base_url") or DEFAULT_BASE).rstrip("/")
	try:
		r = requests.request(method, base + path, json=body, timeout=30, headers={
			"X-API-KEY": _api_key(outlet, path), "Content-Type": "application/json"})
	except requests.RequestException as e:
		raise queue.ChannelError(_("Grubtech not reachable: {0}").format(e)) from e
	if r.status_code >= 300:
		code = None
		try:
			code = (r.json() or {}).get("code")
		except ValueError:
			pass
		raise queue.ChannelError(_("Grubtech answered {0}: {1}").format(r.status_code, r.text[:300]), http_status=r.status_code,
								 retryable=r.status_code == 429 or r.status_code >= 500, code=code)
	return r.text or ""


# --------------------------------------------------------------------------- webhooks
def handle(parts, raw):
	"""Every refused webhook is kept in RPOS Channel Log (status Failed) with the reason, so a missing order can be
	traced. The key itself is never stored, only whether one was sent."""
	code, body = _handle(parts, raw)
	if code >= 400:
		try:
			payload = json.loads(raw or b"{}")
		except ValueError:
			payload = {"raw": (raw or b"")[:2000].decode("utf-8", "replace")}
		sent = bool((frappe.get_request_header("X-API-KEY") or "").strip())
		why = f"HTTP {code}: {(body or {}).get('message')}. Path /{'/'.join(parts)}. X-API-KEY sent: {'yes' if sent else 'no'}."
		if isinstance(payload, dict) and payload.get("storeId"):
			why += f" storeId in request: {payload.get('storeId')}"
		queue.inbound(NAME, ("/".join(parts) or "?")[:40], None, (payload.get("id") if isinstance(payload, dict) else "") or "",
					  payload, why, status="Failed")
		frappe.db.commit()
	return code, body


def _outlet_for_order(payload):
	"""By storeId; if Grubtech sends a store id of its own, the outlet whose webhook key came with the request."""
	outlet = _outlet_by_store(payload.get("storeId"))
	if outlet:
		return outlet
	return next((o.name for o in _outlets() if _key_ok(o.name)), None)


def _handle(parts, raw):
	"""parts: ["orders"] | ["orders", id, "cancelled"] | ["orders", id, <status>] | ["orders", id, "deliveryJob", <step>]
	-> (http status, body or None)"""
	try:
		payload = json.loads(raw or b"{}")
	except ValueError:
		return _error("VALIDATION_ERROR", "Invalid JSON", 400)
	if not isinstance(payload, dict):
		return _error("VALIDATION_ERROR", "Invalid JSON", 400)
	if parts == ["orders"]:
		outlet = _outlet_for_order(payload)
		if not outlet:
			return _error("DATA_NOT_FOUND_ERROR", "Unknown storeId. Set it on the POS outlet.", 404)
		if not _key_ok(outlet):
			return _error("VALIDATION_ERROR", "Invalid X-API-KEY", 401)
		result, order = channels.as_admin(receive, payload, outlet)
		frappe.db.commit()
		# result "failed" (unknown item): we still answer 200, a reject call (INVALID_ITEMS) is already queued,
		# so Grubtech does not keep re-sending an order the POS can never take
		return 200, {"id": payload.get("id"), "externalReferenceId": order or ""}
	if len(parts) in (3, 4) and parts[0] == "orders":
		ext_id, event = parts[1], "/".join(parts[2:]).lower()  # e.g. "accepted", "deliveryjob/driverassigned"
		outlet = frappe.db.get_value("RPOS Order", {"external_order_id": ext_id, "channel_source": NAME}, "outlet")
		if not outlet:
			outs = _outlets()
			outlet = next((o.name for o in outs if _key_ok(o.name)), None)
		if not outlet:
			return _error("DATA_NOT_FOUND_ERROR", "Unknown order", 404)
		if not _key_ok(outlet):
			return _error("VALIDATION_ERROR", "Invalid X-API-KEY", 401)
		if event in ("cancelled", "canceled"):
			result, order = channels.as_admin(orders.cancel_external, ext_id, outlet)
			queue.inbound(NAME, "cancelled", outlet, ext_id, payload, result, order)
		else:
			queue.inbound(NAME, event[:40], outlet, ext_id, payload)
		frappe.db.commit()
		return 204, None
	return _error("DATA_NOT_FOUND_ERROR", "Unknown path", 404)


def receive(payload, outlet, test=False):
	names = orders.modifier_names(core.modifier_ids(payload))
	canon = core.normalize(payload, names)
	canon["test"] = test
	auto = frappe.db.get_value("RPOS Outlet", outlet, "grubtech_auto_accept")
	result, order = orders.create(outlet, canon, NAME, auto_accept=cint(auto if auto is not None else 1))
	if not test:
		queue.inbound(NAME, "order", outlet, canon.get("ext_id"), payload, result, order)
	return result, order


def _reply(status, body):
	frappe.local.response.update(body or {})
	frappe.local.response["http_status_code"] = status


@frappe.whitelist(allow_guest=True, methods=["POST"])
def order(**kwargs):
	return _reply(*handle(["orders"], frappe.request.get_data()))


@frappe.whitelist(allow_guest=True, methods=["POST"])
def cancelled(id=None, **kwargs):
	return _reply(*handle(["orders", str(id or ""), "cancelled"], frappe.request.get_data()))


@frappe.whitelist(allow_guest=True, methods=["POST"])
def status(id=None, event=None, **kwargs):
	return _reply(*handle(["orders", str(id or ""), str(event or "status")], frappe.request.get_data()))


class GrubtechRenderer:
	"""Serves /grubtech/... so Grubtech can append its own paths (/orders, /orders/{id}/cancelled) to our base URL."""

	def __init__(self, path, http_status_code=None):
		self.path = (path or "").strip("/")

	def can_render(self):
		return self.path == "grubtech" or self.path.startswith("grubtech/")

	def render(self):
		from werkzeug.wrappers import Response

		if frappe.request.method != "POST":
			return Response(json.dumps({"message": "Grubtech webhook endpoint. POST only."}), status=405,
							content_type="application/json")
		parts = [p for p in self.path.split("/")[1:] if p]
		code, body = handle(parts, frappe.request.get_data())
		return Response(json.dumps(body) if body is not None else "", status=code, content_type="application/json")


# --------------------------------------------------------------------------- outbound (run by channels.queue)
def perform(log, body):
	o = frappe.db.get_value("RPOS Outlet", log.outlet, ["grubtech_service_id", "grubtech_store_id", "grubtech_integration_id"], as_dict=True)
	if log.action == "availability":
		return _api(log.outlet, "POST", "/menu/v2/items/availabilities", body)
	if log.action != "status":
		raise queue.ChannelError(f"Unknown action {log.action}", retryable=False)
	prev, order_type = 0, "Delivery"
	if log.order:
		row = frappe.db.get_value("RPOS Order", log.order, ["channel_status", "order_type"], as_dict=True) or {}
		prev, order_type = cint(row.get("channel_status")), row.get("order_type") or "Delivery"
	done = []
	for step, data in core.status_calls(prev, cint(body.get("code")), order_type, receipt=log.order, reason=body.get("reason")):
		try:
			_api(log.outlet, "POST", f"/commonpos/v1/{o.grubtech_service_id}/orders/{log.external_id}/{step}", data)
			done.append(step)
		except queue.ChannelError as e:
			if e.code == "STATE_TRANSITION_NOT_ALLOWED_ERROR":
				done.append(f"{step} (already)")  # Grubtech is already past this step (e.g. auto-accepted)
				continue
			raise
	return ", ".join(done)


def availability_jobs(mi, available):
	jobs = []
	for o in _outlets():
		if (mi.outlet and mi.outlet != o.name) or not o.grubtech_store_id or not ready(o.name):
			continue
		integration = frappe.db.get_value("RPOS Outlet", o.name, "grubtech_integration_id")
		jobs.append((o.name, core.availability_payload(integration, mi.item, o.grubtech_store_id, available)))
	return jobs


def push_menu(outlet):
	m = orders.menu_rows(outlet)
	o = m.outlet
	if not (o.grubtech_store_id and _api_key(outlet, "/menu/")):
		frappe.throw(_("Set the Grubtech Store ID and Menu Item API key first"))
	if not o.grubtech_integration_id:
		frappe.throw(_("Set the Grubtech Integration ID first (Grubtech requires it for the menu)"))
	dishes, groups, skipped = core.drop_negative(m.dishes, m.groups)
	body = core.menu_payload(o.grubtech_store_id, o.grubtech_integration_id, _currency(outlet), dishes, groups)
	res = _api(outlet, "POST", "/menu/v2/items", body)
	return {"products": len(dishes), "modifiers": sum(len(g["options"]) for g in groups), "skipped": skipped, "response": res}


# --------------------------------------------------------------------------- admin screen
SETTINGS = ("grubtech_enabled", "grubtech_base_url", "grubtech_store_id", "grubtech_service_id",
			"grubtech_integration_id", "grubtech_auto_accept")
SECRETS = ("grubtech_api_key", "grubtech_menu_api_key", "grubtech_webhook_key")


def _admin_outlet():
	from restaurant_pos.api import ADMIN, _outlet, _staff

	_staff(None, ADMIN)
	return _outlet()


@frappe.whitelist()
def get_settings():
	o = _admin_outlet()
	return {
		"outlet": o.name,
		"values": {f: o.get(f) for f in SETTINGS},
		"api_key_set": bool(_secret(o.name, "grubtech_api_key")),
		"menu_key_set": bool(_secret(o.name, "grubtech_menu_api_key")),
		"webhook_key": _secret(o.name, "grubtech_webhook_key"),  # Admins copy it into Grubtech's webhook setup
		"deliverect_on": cint(o.get("deliverect_enabled")),
		"urls": {
			"base": get_url("/grubtech"),
			"orders": get_url("/grubtech/orders"),
			"cancelled": get_url("/grubtech/orders/{id}/cancelled"),
			"api_orders": get_url("/api/method/restaurant_pos.channels.grubtech.order"),
		},
		"today": frappe.db.count("RPOS Order", {"outlet": o.name, "channel_source": NAME, "posting_date": frappe.utils.nowdate()}),
		"failed": frappe.db.count("RPOS Channel Log", {"provider": NAME, "status": "Dead", "outlet": o.name}),
	}


@frappe.whitelist()
def save_settings(values):
	o = frappe.get_doc("RPOS Outlet", _admin_outlet().name)
	v = frappe.parse_json(values) or {}
	for f in SETTINGS:
		if f in v:
			o.set(f, (v[f] or "").strip() if isinstance(v[f], str) else v[f])
	if v.get("grubtech_api_key"):  # empty = keep the stored key
		o.grubtech_api_key = v["grubtech_api_key"].strip()
	if v.get("grubtech_menu_api_key"):
		o.grubtech_menu_api_key = v["grubtech_menu_api_key"].strip()
	if v.get("new_webhook_key") or not _secret(o.name, "grubtech_webhook_key"):
		o.grubtech_webhook_key = frappe.generate_hash(length=40)
	if not o.grubtech_base_url:
		o.grubtech_base_url = DEFAULT_BASE
	if not o.grubtech_base_url.startswith("https://"):
		frappe.throw(_("The Grubtech API URL must start with https://"))
	channels.check_single_aggregator(o)
	o.save(ignore_permissions=True)
	frappe.clear_document_cache("RPOS Outlet", o.name)
	return True


# Grubtech's preset sandbox menu (Sandbox -> Create sandbox site). The Item codes are Grubtech's item ids, so test
# orders from the sandbox Test Order App match these dishes by code.
SANDBOX_DISHES = (("MenuItem100", "Veg Pizza", 20, "Veg"), ("MenuItem101", "Chicken Pizza", 30, "Non-Veg"))
# Photo and menu text for them, so the dishes look real in Grub Center and in the test apps. The photos ship with the
# app (public/images/sandbox, see CREDITS.txt there) and are sent to Grubtech as full https links.
SANDBOX_DETAILS = {
	"MenuItem100": {
		"item_name_ar": "بيتزا خضار",
		"description": "Stone-baked thin crust with tomato sauce, mozzarella, mushrooms, zucchini, bell peppers, "
					   "fresh tomato and green olives. 12 inch, serves 1-2.",
		"image": "/assets/restaurant_pos/images/sandbox/veg-pizza.jpg",
		"calories": 820, "prep_time": 15, "is_signature": 0,
	},
	"MenuItem101": {
		"item_name_ar": "بيتزا دجاج",
		"description": "Stone-baked thin crust with tomato sauce, mozzarella and roast chicken, finished with garlic, "
					   "rosemary and black pepper. 12 inch, serves 1-2.",
		"image": "/assets/restaurant_pos/images/sandbox/chicken-pizza.jpg",
		"calories": 980, "prep_time": 15, "is_signature": 1,
	},
}
SANDBOX_CATEGORY = "Grubtech Sandbox"
SANDBOX_GROUP = "Grubtech Sandbox Extras"
SANDBOX_MODIFIERS = (("Cheese", 10), ("Sauce", 5))


@frappe.whitelist()
def add_sandbox_dishes():
	"""Create the dishes of Grubtech's preset sandbox menu for this outlet (skips the ones that exist)."""
	from restaurant_pos.api import _publish
	from restaurant_pos.backoffice import create_item

	outlet = _admin_outlet()
	if "staging" not in (outlet.get("grubtech_base_url") or DEFAULT_BASE):
		frappe.throw(_("Sandbox dishes are only for the Grubtech staging API"))
	if not frappe.db.exists("RPOS Menu Category", SANDBOX_CATEGORY):
		frappe.get_doc({"doctype": "RPOS Menu Category", "category_name": SANDBOX_CATEGORY}).insert(ignore_permissions=True)
	if not frappe.db.exists("RPOS Modifier Group", SANDBOX_GROUP):
		frappe.get_doc({"doctype": "RPOS Modifier Group", "group_name": SANDBOX_GROUP, "min_select": 0,
						"max_select": len(SANDBOX_MODIFIERS),
						"modifiers": [{"modifier_name": n, "price": p} for n, p in SANDBOX_MODIFIERS]}).insert(ignore_permissions=True)
	made, updated = [], []
	for code, name, rate, food in SANDBOX_DISHES:
		details = SANDBOX_DETAILS.get(code, {})
		if frappe.db.exists("RPOS Menu Item", code):
			# made by an earlier version without photo and text: fill them in, keep the price and the rest as set
			doc = frappe.get_doc("RPOS Menu Item", code)
			doc.update(details)
			doc.save(ignore_permissions=True)
			updated.append(name)
			continue
		item = create_item(code, name, "Menu")
		frappe.get_doc({"doctype": "RPOS Menu Item", "item": item, "item_name": name, "category": SANDBOX_CATEGORY,
						"outlet": outlet.name, "rate": rate, "food_type": food, "available": 1, **details,
						"modifier_groups": [{"modifier_group": SANDBOX_GROUP}]}).insert(ignore_permissions=True)
		made.append(name)
	frappe.db.commit()
	_publish(outlet.name, "menu")
	parts = []
	if made:
		parts.append(_("Added {0} in category {1}.").format(", ".join(made), SANDBOX_CATEGORY))
	if updated:
		parts.append(_("Updated photo and details of {0}.").format(", ".join(updated)))
	parts.append(_("Click Send menu to Grubtech to send them, then order them from the sandbox Test Order App."))
	return " ".join(parts)


@frappe.whitelist()
def push_menu_now():
	r = push_menu(_admin_outlet().name)
	text = _("Sent {0} dishes and {1} modifiers to Grubtech. Build the menu from them in Grub Center.").format(r["products"], r["modifiers"])
	if r["skipped"]:
		text += " " + _("Not sent (price below 0, Grubtech does not allow it): {0}").format(", ".join(map(str, r["skipped"])))
	return text


@frappe.whitelist()
def retry_failed():
	o = _admin_outlet()
	names = frappe.get_all("RPOS Channel Log", filters={"provider": NAME, "status": "Dead", "outlet": o.name}, pluck="name")
	for n in names:
		frappe.db.set_value("RPOS Channel Log", n, {"status": "Queued", "attempts": 0, "next_retry_at": frappe.utils.now_datetime()})
	frappe.db.commit()
	for n in names:
		queue.run(n)
	return _("Retried {0} calls").format(len(names))


@frappe.whitelist()
def send_test_order(channel=None):
	"""A realistic Grubtech payload (random dishes) through the same parser and order code as a real one.
	It stays local: TEST- orders never call Grubtech."""
	o = _admin_outlet()
	dishes = [i for i in frappe.get_all("RPOS Menu Item", filters={"disabled": 0, "available": 1},
										fields=["item", "item_name", "rate", "outlet"], limit=500) if not i.outlet or i.outlet == o.name]
	if not dishes:
		frappe.throw(_("This outlet has no dishes yet"))
	cur = _currency(o.name)
	m = lambda v: {"amount": core.minor(v, cur), "currencyCode": cur}  # noqa: E731
	pick = random.sample(dishes, min(len(dishes), random.randint(2, 4)))
	items, total = [], 0
	for d in pick:
		q = random.choice([1, 1, 2])
		total += (d.rate or 0) * q
		items.append({"id": d.item, "name": d.item_name, "quantity": q, "instructions": random.choice(["", "", "No onion"]),
					  "price": {"unitPrice": m(d.rate), "taxAmount": m(0), "totalPrice": m((d.rate or 0) * q)}, "modifiers": []})
	name = channel or random.choice(["hungerstation", "jahez", "keeta"])
	payload = {
		"id": "TEST-" + frappe.generate_hash(length=12), "displayId": str(random.randint(1000, 9999)), "status": "OrderCreated",
		"storeId": o.get("grubtech_store_id") or "test-store", "type": "DELIVERY_BY_FOOD_AGGREGATOR",
		"brand": {"id": "test", "name": o.name}, "kitchen": {"id": "test", "name": o.name},
		"customer": {"name": random.choice(["Faisal", "Noura", "Abdullah", "Reem"]), "contactNumber": "05" + str(random.randint(10000000, 99999999))},
		"delivery": {"receiverName": "Test", "receiverMobileNumber": "0500000000",
					 "location": {"address": "King Fahd Road, Olaya, Riyadh", "latitude": 24.69, "longitude": 46.68}},
		"items": items, "source": {"name": name, "uniqueOrderId": "T" + frappe.generate_hash(length=8)},
		"payment": {"status": "PREPAID", "method": "PREPAID", "charges": {"subTotal": m(total), "total": m(total)}},
		"instructions": "Test order from the POS",
	}
	result, order = receive(payload, o.name, test=True)
	return {"result": result, "platform": core.channel_name(payload["source"]), "number": payload["displayId"], "order": order}
