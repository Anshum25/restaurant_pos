"""Online orders through Deliverect (HungerStation, Jahez, Keeta, ... via one middleware).

Flow (see developers.deliverect.com, v1.1 restaurants POS API):
  1. Register   Deliverect POSTs {accountId, locationId, externalLocationId} to `deliverect_register`;
                we answer with our webhook URLs (ordersWebhookURL, syncProductsURL).
  2. Orders     Deliverect POSTs each order to `deliverect_order` (HMAC-SHA256 of the raw body in the
                X-Server-Authorization-HMAC-SHA256 header). We create a POS order and send it to the kitchen.
                A payload with status 100 is a cancellation of an earlier order.
  3. Status     We POST /orderStatus/{orderId} back: 20 accepted, 70 ready for pickup, 90 finalized,
                110 cancelled, 120 failed (OAuth2 client credentials, scope genericPOS).
  4. Menu       Admin pushes dishes/categories/modifiers to /productAndCategories; sold-out toggles call
                /products/snoozeByPlus.

Money from Deliverect is in minor units (decimalDigits, usually 2). The PLU of a dish is its Item code.
"""

import hashlib
import hmac
import json
import random
from datetime import datetime, timezone

import frappe
from frappe import _
from frappe.utils import cint, flt, get_url, now_datetime

from restaurant_pos import channels
from restaurant_pos.channels import orders, queue

BASE = {"Staging": "https://api.staging.deliverect.com", "Production": "https://api.deliverect.com"}
ORDER_TYPES = {1: "Takeaway", 2: "Delivery", 3: "Takeaway", 4: "Takeaway", 5: "Takeaway"}  # no table for eat-in
NAME = "Deliverect"
ACCEPTED, READY, FINALIZED, CANCELLED, FAILED = (channels.ACCEPTED, channels.READY, channels.FINALIZED,
											 channels.CANCELLED, channels.FAILED)
CANCEL_REQUEST = 100  # Deliverect order status 100 = the platform cancelled


# --------------------------------------------------------------------------- helpers
def _outlets():
	return frappe.get_all("RPOS Outlet", filters={"deliverect_enabled": 1, "disabled": 0},
						  fields=["name", "deliverect_location_id", "deliverect_account_id"])


def _find_outlet(payload):
	"""Match by our own location id (externalLocationId / posLocationId) first, then by Deliverect's location id."""
	ext = payload.get("externalLocationId") or payload.get("posLocationId")
	loc = payload.get("locationId") or payload.get("location")
	for o in _outlets():
		if ext and ext == o.name:
			return o.name
	for o in _outlets():
		if loc and loc == o.deliverect_location_id:
			return o.name
	return None


def _secret(outlet, field):
	from frappe.utils.password import get_decrypted_password

	return get_decrypted_password("RPOS Outlet", outlet, field, raise_exception=False) or ""


def _verify(raw, outlet, payload=None):
	"""HMAC-SHA256 (hex) of the raw body. Only secrets stored on the outlet count: never values from the request
	itself, or anyone could sign their own fake order. Staging signs with the location id (entered by the Admin)."""
	sent = (frappe.get_request_header("X-Server-Authorization-HMAC-SHA256") or "").strip().lower()
	if not sent:
		return False
	o = frappe.get_cached_doc("RPOS Outlet", outlet)
	secrets = [_secret(outlet, "deliverect_webhook_secret")]
	if (o.deliverect_environment or "Staging") == "Staging":
		secrets.append(o.deliverect_location_id)
	for s in filter(None, secrets):
		if hmac.compare_digest(hmac.new(str(s).encode(), raw, hashlib.sha256).hexdigest().encode(), sent.encode("utf-8", "ignore")):
			return True
	return False


def _load(raw):
	try:
		data = json.loads(raw or b"{}")
	except ValueError:
		return None
	return data if isinstance(data, dict) else None


def _respond(data, code=200):
	frappe.local.response.update(data)
	frappe.local.response["http_status_code"] = code


def _channel_name(outlet, channel):
	o = frappe.get_cached_doc("RPOS Outlet", outlet)
	for line in (o.deliverect_channel_map or "").splitlines():
		if "=" in line:
			k, v = (x.strip() for x in line.split("=", 1))
			if k == str(channel) and v:
				return v
	return "Deliverect"


# --------------------------------------------------------------------------- webhooks (called by Deliverect)
@frappe.whitelist(allow_guest=True, methods=["POST"])
def deliverect_register(**kwargs):
	raw = frappe.request.get_data() or b""
	payload = _load(raw)
	if payload is None:
		return _respond({"error": "Invalid JSON"}, 400)
	outlet = _find_outlet(payload)
	if not outlet:
		return _respond({"error": "Unknown location. Set externalLocationId to the POS outlet ID."}, 404)
	if not _verify(raw, outlet, payload):
		return _respond({"error": "Invalid signature"}, 401)
	if payload.get("locationId") and payload.get("locationId") != frappe.db.get_value("RPOS Outlet", outlet, "deliverect_location_id"):
		return _respond({"error": "Location ID does not match the one set in the POS"}, 403)
	if payload.get("accountId") and not frappe.db.get_value("RPOS Outlet", outlet, "deliverect_account_id"):
		channels.as_admin(frappe.db.set_value, "RPOS Outlet", outlet, "deliverect_account_id", payload.get("accountId"))
		frappe.db.commit()
	base = get_url("/api/method/restaurant_pos.integrations.")
	return _respond({
		"ordersWebhookURL": base + "deliverect_order",
		"syncProductsURL": base + "deliverect_sync_products",
		"syncTablesURL": "", "syncFloorsURL": "", "operationsWebhookURL": "", "storeStatusWebhookURL": "",
	})


@frappe.whitelist(allow_guest=True, methods=["POST"])
def deliverect_order(**kwargs):
	raw = frappe.request.get_data() or b""
	payload = _load(raw)
	if payload is None:
		return _respond({"error": "Invalid JSON"}, 400)
	outlet = _find_outlet(payload)
	if not outlet:
		return _respond({"error": "Unknown location"}, 404)
	if not _verify(raw, outlet, payload):
		return _respond({"error": "Invalid signature"}, 401)
	result = channels.as_admin(receive_order, payload, outlet)
	ext_id = payload.get("_id")
	queue.inbound(NAME, "cancel" if cint(payload.get("status")) == CANCEL_REQUEST else "order", outlet, ext_id, payload,
				  result, frappe.db.get_value("RPOS Order", {"external_order_id": ext_id}, "name") if ext_id else None)
	frappe.db.commit()
	return _respond({"result": result})


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
def deliverect_sync_products(**kwargs):
	"""Deliverect asks for the menu: answer 204 and push it asynchronously."""
	raw = frappe.request.get_data() or b""
	payload = _load(raw) or dict(frappe.form_dict)
	outlet = _find_outlet(payload) or (_outlets()[0].name if len(_outlets()) == 1 else None)
	if not outlet or not _verify(raw, outlet, payload):  # GET requests are signed over an empty body
		return _respond({"error": "Invalid signature"}, 401)
	frappe.enqueue("restaurant_pos.integrations.push_menu", outlet=outlet, queue="short", enqueue_after_commit=True,
				   job_id=f"rpos_menu::{outlet}", deduplicate=True)
	frappe.local.response["http_status_code"] = 204


# --------------------------------------------------------------------------- orders
def receive_order(payload, outlet, channel=None):
	"""Create (or cancel) the POS order for a Deliverect order. Idempotent on the Deliverect order _id."""
	ext_id = payload.get("_id")
	if not ext_id:
		return "ignored"
	if cint(payload.get("status")) == CANCEL_REQUEST:
		result, order = orders.cancel_external(ext_id, outlet)
		if result == "cancelled":  # Deliverect expects the cancellation to be confirmed
			channels.emit(order, CANCELLED, source=NAME, outlet=outlet, ext_id=ext_id)
		return result
	auto = frappe.db.get_value("RPOS Outlet", outlet, "deliverect_auto_accept")
	result, _order = orders.create(outlet, to_canonical(payload, outlet, channel), NAME,
								   auto_accept=cint(auto if auto is not None else 1))
	return result


def to_canonical(payload, outlet, channel=None):
	"""Deliverect order -> the canonical order of channels/orders.py. Money is in minor units (decimalDigits)."""
	digits = cint(payload.get("decimalDigits")) if payload.get("decimalDigits") is not None else 2
	money = lambda v: flt(v) / (10 ** digits)  # noqa: E731
	items = []
	for it in payload.get("items") or []:
		mods, mod_price = _sub_items(it.get("subItems") or [])
		items.append({"plu": it.get("plu"), "name": it.get("name"), "qty": flt(it.get("quantity")) or 1,
					  "rate": money(it.get("price")) + mod_price / (10 ** digits), "modifiers": mods, "note": it.get("remark") or ""})
	addr = payload.get("deliveryAddress") or {}
	cust = payload.get("customer") or {}
	ext_id = payload.get("_id")
	return {
		"ext_id": ext_id,
		"display": payload.get("channelOrderDisplayId") or payload.get("channelOrderId") or ext_id[-6:],
		"channel": channel or _channel_name(outlet, payload.get("channel")),
		"order_type": ORDER_TYPES.get(cint(payload.get("orderType")), "Delivery"),
		"guests": cint(payload.get("numberOfCustomers")) or 1,
		"customer_name": cust.get("name"), "phone": cust.get("phoneNumber"),
		"address": "\n".join(x for x in (" ".join(filter(None, (addr.get("street"), addr.get("area"), addr.get("city")))),
										 addr.get("extraAddressInfo")) if x),
		"note": payload.get("note") or "", "paid": bool(payload.get("orderIsAlreadyPaid")),
		"total": money((payload.get("payment") or {}).get("amount")), "test": str(ext_id).startswith("TEST-"),
		"items": items,
	}


def _sub_items(subs):
	names, price = [], 0
	for s in subs:
		if cint(s.get("productType")) == 3:  # modifier group: its options are inside
			n, p = _sub_items(s.get("subItems") or [])
			names += n
			price += p
			continue
		q = flt(s.get("quantity")) or 1
		names.append((f"{int(q)}x " if q > 1 else "") + (s.get("name") or s.get("plu") or ""))
		price += flt(s.get("price")) * q
		n, p = _sub_items(s.get("subItems") or [])
		names += n
		price += p
	return names, price


# --------------------------------------------------------------------------- status back to Deliverect
def notify(order_name, status, outlet=None, ext_id=None, reason=None):
	"""Kept for older callers: use channels.emit()."""
	channels.emit(order_name, status, source=NAME, outlet=outlet, ext_id=ext_id, reason=reason)


def ready(outlet):
	return bool(frappe.db.get_value("RPOS Outlet", outlet, "deliverect_client_id"))


def perform(log, body):
	"""One queued call (see channels/queue.py)."""
	if log.action == "availability":
		return _api(log.outlet, "POST", "/products/snoozeByPlus", body)
	if log.action != "status":
		raise queue.ChannelError(f"Unknown action {log.action}", retryable=False)
	data = {"orderId": log.external_id, "receiptId": log.order or "", "status": cint(body.get("code")),
			"timeStamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
	if body.get("reason"):
		data["reason"] = body["reason"]
	return _api(log.outlet, "POST", f"/orderStatus/{log.external_id}", data)


def availability_jobs(mi, available):
	jobs = []
	for o in _outlets():
		if (mi.outlet and mi.outlet != o.name) or not ready(o.name):
			continue
		body = {"account": o.deliverect_account_id, "location": o.deliverect_location_id, "plus": [mi.item]}
		if available:
			body["snoozeEnd"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
		jobs.append((o.name, body))
	return jobs


def _token(outlet):
	o = frappe.get_cached_doc("RPOS Outlet", outlet)
	base = BASE.get(o.deliverect_environment or "Staging", BASE["Staging"])
	key = f"rpos_deliverect_token::{outlet}::{base}"
	cached = frappe.cache().get_value(key)
	if cached:
		return base, cached
	import requests

	r = requests.post(f"{base}/oauth/token", timeout=20, json={
		"client_id": o.deliverect_client_id, "client_secret": _secret(outlet, "deliverect_client_secret"),
		"audience": base, "grant_type": "client_credentials"})
	if r.status_code != 200:
		frappe.throw(_("Deliverect login failed ({0}): {1}").format(r.status_code, r.text[:200]))
	data = r.json()
	import time

	ttl = (cint(data.get("expires_at")) - time.time()) if data.get("expires_at") else cint(data.get("expires_in"))
	frappe.cache().set_value(key, data["access_token"], expires_in_sec=int(max(60, ttl - 300)))
	return base, data["access_token"]


def _api(outlet, method, path, body=None, params=None):
	import requests

	base, token = _token(outlet)
	try:
		r = requests.request(method, base + path, json=body, params=params, timeout=30,
							 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
	except requests.RequestException as e:
		raise queue.ChannelError(_("Deliverect not reachable: {0}").format(e)) from e
	if r.status_code == 401:  # token expired early: log in again on the next try
		frappe.cache().delete_value(f"rpos_deliverect_token::{outlet}::{base}")
	if r.status_code >= 300:
		raise queue.ChannelError(_("Deliverect answered {0}: {1}").format(r.status_code, r.text[:300]), http_status=r.status_code,
								 retryable=r.status_code in (401, 429) or r.status_code >= 500)
	try:
		return r.json() if r.content else {}
	except ValueError:
		return r.text


# --------------------------------------------------------------------------- menu and sold-out
def push_menu(outlet):
	"""Send this outlet's dishes, categories and modifier groups to Deliverect (PLU = Item code)."""
	m = orders.menu_rows(outlet)
	o, digits = m.outlet, 2
	vat = int(round(m.vat * 1000))  # e.g. 15 % -> 15000 (Deliverect: 3 decimals)
	products = []
	for i in m.dishes:
		p = {"plu": i.item, "name": i.item_name, "price": int(round(flt(i.rate) * 10 ** digits)), "productType": 1,
			 "deliveryTax": vat, "takeawayTax": vat, "eatInTax": vat, "posCategoryIds": [i.category] if i.category else [],
			 "description": i.description or "", "subProducts": [f"MG::{g}" for g in i.groups]}
		if i.get("image_url"):
			p["imageUrl"] = i.image_url
		if i.item_name_ar:
			p["nameTranslations"] = {"ar": i.item_name_ar}
		if i.calories:
			p["calories"] = cint(i.calories)
		products.append(p)
	for g in m.groups:
		opts = []
		for opt in g.options:
			plu = f"MOD::{opt.id}"
			products.append({"plu": plu, "name": opt.name, "price": int(round(flt(opt.price) * 10 ** digits)),
							 "productType": 2, "deliveryTax": vat, "takeawayTax": vat, "eatInTax": vat})
			opts.append(plu)
		products.append({"plu": f"MG::{g.name}", "name": g.name, "price": 0, "productType": 3, "deliveryTax": vat,
						 "min": g.min, "max": g.max or len(opts), "subProducts": opts})
	categories = [{"posCategoryId": c.name, "name": c.category_name} for c in m.categories]
	res = _api(outlet, "POST", "/productAndCategories", {
		"accountId": o.deliverect_account_id, "locationId": o.deliverect_location_id,
		"products": products, "categories": categories, "priceLevels": []})
	sold_out = [i.item for i in m.dishes if not cint(i.available)]
	if sold_out:
		_api(outlet, "POST", "/products/snoozeByPlus", {"account": o.deliverect_account_id,
														 "location": o.deliverect_location_id, "plus": sold_out})
	return {"products": len(m.dishes), "categories": len(categories), "response": res}


def snooze(menu_item, available):
	"""Kept for older callers: use channels.availability()."""
	channels.availability(menu_item, available)


# --------------------------------------------------------------------------- admin screen
SETTINGS = ("deliverect_enabled", "deliverect_environment", "deliverect_account_id", "deliverect_location_id",
			"deliverect_client_id", "deliverect_auto_accept", "deliverect_payment_mode", "deliverect_channel_map")
SECRETS = ("deliverect_client_secret", "deliverect_webhook_secret")


@frappe.whitelist()
def get_online_settings():
	from restaurant_pos.api import ADMIN, _outlet, _staff

	_staff(None, ADMIN)
	o = _outlet()
	base = get_url("/api/method/restaurant_pos.integrations.")
	return {
		"outlet": o.name,
		"values": {f: o.get(f) for f in SETTINGS},
		"secrets_set": {f: bool(_secret(o.name, f)) for f in SECRETS},
		"payment_modes": [p.mode_of_payment for p in o.payment_modes],
		"urls": {"register": base + "deliverect_register", "orders": base + "deliverect_order",
				 "products": base + "deliverect_sync_products"},
		"today": frappe.db.count("RPOS Order", {"outlet": o.name, "channel_source": "Deliverect",
												"posting_date": now_datetime().date()}),
	}


@frappe.whitelist()
def save_online_settings(values):
	from restaurant_pos.api import ADMIN, _outlet, _staff

	_staff(None, ADMIN)
	v = frappe.parse_json(values) or {}
	o = frappe.get_doc("RPOS Outlet", _outlet().name)
	for f in SETTINGS:
		if f in v:
			o.set(f, v[f])
	for f in SECRETS:
		if v.get(f):  # empty = keep the stored secret
			o.set(f, v[f])
	if o.deliverect_environment not in BASE:
		o.deliverect_environment = "Staging"
	channels.check_single_aggregator(o)
	o.save(ignore_permissions=True)
	frappe.clear_document_cache("RPOS Outlet", o.name)
	return True


@frappe.whitelist()
def test_connection():
	from restaurant_pos.api import ADMIN, _outlet, _staff

	_staff(None, ADMIN)
	o = _outlet()
	frappe.cache().delete_value(f"rpos_deliverect_token::{o.name}::{BASE.get(o.deliverect_environment or 'Staging')}")
	base, _tok = _token(o.name)
	return _("Connected to {0}").format(base)


@frappe.whitelist()
def push_menu_now():
	from restaurant_pos.api import ADMIN, _outlet, _staff

	_staff(None, ADMIN)
	r = push_menu(_outlet().name)
	return _("Sent {0} dishes in {1} categories to Deliverect").format(r["products"], r["categories"])


@frappe.whitelist()
def send_test_order(channel=None):
	"""Demo / test: a realistic Deliverect order (random Sufra dishes) goes through the same code as a real one."""
	from restaurant_pos.api import ADMIN, _outlet, _staff

	_staff(None, ADMIN)
	o = _outlet()
	dishes = [i for i in frappe.get_all("RPOS Menu Item", filters={"disabled": 0, "available": 1},
										fields=["item", "item_name", "rate", "outlet"], limit=500) if not i.outlet or i.outlet == o.name]
	if not dishes:
		frappe.throw(_("This outlet has no dishes yet"))
	pick = random.sample(dishes, min(len(dishes), random.randint(2, 4)))
	items = [{"plu": d.item, "name": d.item_name, "price": int(round(flt(d.rate) * 100)), "quantity": random.choice([1, 1, 2]),
			  "productType": 1, "remark": random.choice(["", "", "No onion", "Extra spicy"]), "subItems": []} for d in pick]
	total = sum(i["price"] * i["quantity"] for i in items)
	name = channel or random.choice(["HungerStation", "Jahez", "Keeta"])
	payload = {
		"_id": "TEST-" + frappe.generate_hash(length=12), "channelOrderDisplayId": str(random.randint(1000, 9999)),
		"location": o.deliverect_location_id, "posLocationId": o.name, "channel": 0, "orderType": 2, "status": 10,
		"decimalDigits": 2, "orderIsAlreadyPaid": True, "payment": {"amount": total, "type": 3}, "items": items,
		"customer": {"name": random.choice(["Faisal", "Noura", "Abdullah", "Reem"]), "phoneNumber": "05" + str(random.randint(10000000, 99999999))},
		"deliveryAddress": {"street": "King Fahd Road", "area": "Olaya", "city": "Riyadh"},
		"note": "Test order from the POS", "testOrder": True,
	}
	result = receive_order(payload, o.name, channel=name)
	return {"result": result, "platform": name, "number": payload["channelOrderDisplayId"]}
