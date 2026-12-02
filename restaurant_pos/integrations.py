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

BASE = {"Staging": "https://api.staging.deliverect.com", "Production": "https://api.deliverect.com"}
ORDER_TYPES = {1: "Takeaway", 2: "Delivery", 3: "Takeaway", 4: "Takeaway", 5: "Takeaway"}  # no table for eat-in
ACCEPTED, READY, FINALIZED, CANCELLED, FAILED, CANCEL_REQUEST = 20, 70, 90, 110, 120, 100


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


def _customer(name):
	"""The platform is the customer on the bill (the delivery profit report groups by it)."""
	from restaurant_pos.api import _leaf

	c = frappe.db.get_value("Customer", {"customer_name": name}, "name")
	if c:
		return c
	return frappe.get_doc({
		"doctype": "Customer", "customer_name": name, "customer_type": "Company",
		"customer_group": _leaf("Customer Group", frappe.db.get_single_value("Selling Settings", "customer_group")),
		"territory": _leaf("Territory", frappe.db.get_single_value("Selling Settings", "territory")),
	}).insert(ignore_permissions=True).name


def _as_admin(fn, *args, **kwargs):
	user = frappe.session.user
	frappe.set_user("Administrator")
	try:
		return fn(*args, **kwargs)
	finally:
		frappe.set_user(user)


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
		_as_admin(frappe.db.set_value, "RPOS Outlet", outlet, "deliverect_account_id", payload.get("accountId"))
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
	result = _as_admin(receive_order, payload, outlet)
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
	from restaurant_pos.api import _make_kots, _publish, _recalc

	ext_id = payload.get("_id")
	if not ext_id:
		return "ignored"
	existing = frappe.db.get_value("RPOS Order", {"external_order_id": ext_id}, ["name", "status"], as_dict=True)
	if cint(payload.get("status")) == CANCEL_REQUEST:
		if existing and existing.status == "Paid":
			# already paid and closed in the POS: nothing to undo here, the platform handles the refund
			frappe.log_error(title="Restaurant POS: platform cancelled a paid order", message=f"{existing.name} / {ext_id}")
			return "already paid"
		if existing and existing.status in ("Open", "On Hold", "Billed"):
			_cancel(existing.name, outlet)
		if not existing:  # cancel arrived before the order: do not create it if a retry comes later
			frappe.cache().set_value(f"rpos_dlv_cancelled::{ext_id}", 1, expires_in_sec=2 * 86400)
		notify(existing.name if existing else None, CANCELLED, outlet=outlet, ext_id=ext_id)
		return "cancelled"
	if existing:
		return "duplicate"
	if frappe.cache().get_value(f"rpos_dlv_cancelled::{ext_id}"):
		return "cancelled earlier"

	o = frappe.get_doc("RPOS Outlet", outlet)
	digits = cint(payload.get("decimalDigits")) if payload.get("decimalDigits") is not None else 2
	money = lambda v: flt(v) / (10 ** digits)  # noqa: E731
	channel = channel or _channel_name(outlet, payload.get("channel"))
	rows, missing = [], []
	for it in payload.get("items") or []:
		mi = _menu_item(it.get("plu"), it.get("name"), outlet)
		if not mi:
			missing.append(it.get("plu") or it.get("name") or "?")
			continue
		mods, mod_price = _sub_items(it.get("subItems") or [])
		qty = flt(it.get("quantity")) or 1
		rate = money(it.get("price")) + mod_price / (10 ** digits)
		rows.append({
			"menu_item": mi.name, "item_code": mi.item, "item_name": mi.item_name, "qty": qty, "rate": rate,
			"amount": flt(rate * qty, 2), "modifiers": ", ".join(mods)[:500], "notes": (it.get("remark") or "")[:140],
			"course": mi.course, "station": mi.station or frappe.get_cached_value("RPOS Menu Category", mi.category, "default_station"),
			"category": mi.category, "kot_status": "Pending",
		})
	if missing or not rows:
		reason = _("Unknown PLU: {0}").format(", ".join(missing)) if missing else _("Order has no items")
		notify(None, FAILED, outlet=outlet, ext_id=ext_id, reason=reason)
		frappe.log_error(title="Restaurant POS: Deliverect order failed", message=f"{reason}\n\n{json.dumps(payload)[:5000]}")
		return "failed"

	addr = payload.get("deliveryAddress") or {}
	cust = payload.get("customer") or {}
	address = "\n".join(x for x in (
		cust.get("name"), cust.get("phoneNumber"),
		" ".join(filter(None, (addr.get("street"), addr.get("area"), addr.get("city")))), addr.get("extraAddressInfo")) if x)
	display = payload.get("channelOrderDisplayId") or payload.get("channelOrderId") or ext_id[-6:]
	order = frappe.get_doc({
		"doctype": "RPOS Order", "outlet": outlet, "company": o.company,
		"order_type": ORDER_TYPES.get(cint(payload.get("orderType")), "Delivery"), "status": "Open",
		"guests": cint(payload.get("numberOfCustomers")) or 1, "customer": _customer(channel),
		"delivery_address": address or None, "posting_date": now_datetime().date(), "version": 1, "items": rows,
		"channel_source": "Deliverect", "channel_name": channel, "channel_display_id": str(display)[:60],
		"external_order_id": ext_id, "external_paid": 1 if payload.get("orderIsAlreadyPaid") else 0,
		"external_total": money((payload.get("payment") or {}).get("amount")),
		"external_note": (payload.get("note") or "")[:1000] or None,
		"is_demo": 1 if str(ext_id).startswith("TEST-") else 0,  # test orders are removed with the demo data
	})
	order.flags.ignore_permissions = True
	_recalc(order)
	if order.external_total and abs(flt(order.external_total) - flt(order.net_total)) > 0.01:
		# fees, discounts or a menu price difference: flag it so the cashier checks the amount
		order.external_note = "\n".join(x for x in (order.external_note, _("Platform total {0} differs from POS prices {1}").format(
			order.external_total, order.net_total)) if x)
	try:
		order.insert()
	except frappe.DuplicateEntryError:
		frappe.clear_messages()
		return "duplicate"  # a parallel retry of the same order won the race

	class _By:  # the "waiter" on the kitchen ticket
		staff_name = channel
		name = None

	kots = []
	if cint(o.deliverect_auto_accept if o.deliverect_auto_accept is not None else 1):
		kots = _make_kots(order, _By)
		_recalc(order)
		order.save(ignore_permissions=True)
		notify(order.name, ACCEPTED, outlet=outlet)
	_publish(outlet, "online_order", order=order.name, channel=channel, display=str(display), kots=kots)
	_publish(outlet, "kot", kots=kots)
	return "accepted" if kots else "received"


def _menu_item(plu, name, outlet):
	"""PLU = our Item code. Falls back to the dish name. Dishes for another outlet are not used."""
	fields = ["name", "item", "item_name", "category", "station", "course", "outlet", "disabled"]
	for flt_ in ({"item": plu}, {"name": plu}, {"item_name": name}):
		if not list(flt_.values())[0]:
			continue
		for r in frappe.get_all("RPOS Menu Item", filters=flt_, fields=fields, limit=5):
			if not r.disabled and (not r.outlet or r.outlet == outlet):
				return r
	return None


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


def _cancel(order_name, outlet):
	from restaurant_pos.api import _free_tables, _log, _publish

	frappe.db.set_value("RPOS Order", order_name, {"status": "Cancelled", "cancel_reason": "Cancelled by the platform"})
	for b in frappe.get_all("RPOS Bill", filters={"order": order_name, "status": "Draft"}, pluck="name"):
		frappe.db.set_value("RPOS Bill", b, "status", "Cancelled")
	for k in frappe.get_all("RPOS KOT", filters={"order": order_name, "status": ["!=", "Served"]}, pluck="name"):
		frappe.db.set_value("RPOS KOT", k, "status", "Cancelled")
	_free_tables(frappe.get_doc("RPOS Order", order_name), cleaning=False)
	_log("Order Cancel", outlet, order=order_name, reason="Cancelled by the platform")
	_publish(outlet, "kot")
	_publish(outlet, "online_order", order=order_name, cancelled=1)


# --------------------------------------------------------------------------- status back to Deliverect
def notify(order_name, status, outlet=None, ext_id=None, reason=None):
	"""Queue a status update for a Deliverect order (never blocks the POS)."""
	if order_name:
		row = frappe.db.get_value("RPOS Order", order_name, ["external_order_id", "outlet", "channel_status"], as_dict=True)
		if not row or not row.external_order_id or cint(row.channel_status) >= status and status != CANCELLED:
			return
		ext_id, outlet = row.external_order_id, row.outlet
	if not (ext_id and outlet) or str(ext_id).startswith("TEST-") or not frappe.db.get_value("RPOS Outlet", outlet, "deliverect_client_id"):
		return  # test orders and outlets without API credentials stay local
	frappe.enqueue("restaurant_pos.integrations.send_status", queue="short", enqueue_after_commit=True,
				   outlet=outlet, ext_id=ext_id, status=status, reason=reason, receipt=order_name or "")


def send_status(outlet, ext_id, status, reason=None, receipt="", attempt=1):
	body = {"orderId": ext_id, "receiptId": receipt or "", "status": status,
			"timeStamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
	if reason:
		body["reason"] = reason
	try:
		_api(outlet, "POST", f"/orderStatus/{ext_id}", body)
	except Exception:
		if attempt < 3:  # retry twice, then leave it in the Error Log
			frappe.enqueue("restaurant_pos.integrations.send_status", queue="short", outlet=outlet, ext_id=ext_id,
						   status=status, reason=reason, receipt=receipt, attempt=attempt + 1)
		return
	if receipt:  # remember what the platform knows, so statuses never go backwards
		frappe.db.set_value("RPOS Order", receipt, "channel_status", status, update_modified=False)
		frappe.db.commit()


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
	r = requests.request(method, base + path, json=body, params=params, timeout=30,
						 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
	if r.status_code >= 300:
		frappe.log_error(title=f"Restaurant POS: Deliverect {method} {path} -> {r.status_code}", message=r.text[:3000])
		frappe.throw(_("Deliverect answered {0}: {1}").format(r.status_code, r.text[:200]))
	return r.json() if r.content else {}


# --------------------------------------------------------------------------- menu and sold-out
def push_menu(outlet):
	"""Send this outlet's dishes, categories and modifier groups to Deliverect (PLU = Item code)."""
	o = frappe.get_doc("RPOS Outlet", outlet)
	currency_digits = 2
	rate = 0
	if o.taxes_and_charges:
		rate = sum(flt(t.rate) for t in frappe.get_all("Sales Taxes and Charges", filters={"parent": o.taxes_and_charges,
			"parenttype": "Sales Taxes and Charges Template", "charge_type": "On Net Total"}, fields=["rate"]))
	vat = int(round(rate * 1000))  # e.g. 15 % -> 15000 (Deliverect: 3 decimals)
	items = [i for i in frappe.get_all("RPOS Menu Item", filters={"disabled": 0},
									   fields=["name", "item", "item_name", "item_name_ar", "description", "category", "rate",
											   "image", "calories", "outlet", "available"], limit=5000) if not i.outlet or i.outlet == outlet]
	prices = dict(frappe.get_all("Item Price", filters={"price_list": o.price_list, "item_code": ["in", [i.item for i in items] or [""]]},
								 fields=["item_code", "price_list_rate"], as_list=True))
	for i in items:
		i.rate = flt(i.rate) or flt(prices.get(i.item))  # same price the POS charges
	groups = {}
	for m in frappe.get_all("RPOS Menu Item Modifier", filters={"parenttype": "RPOS Menu Item"}, fields=["parent", "modifier_group"]):
		groups.setdefault(m.parent, []).append(m.modifier_group)
	products, used_groups = [], set()
	for i in items:
		p = {"plu": i.item, "name": i.item_name, "price": int(round(flt(i.rate) * 10 ** currency_digits)), "productType": 1,
			 "deliveryTax": vat, "takeawayTax": vat, "eatInTax": vat, "posCategoryIds": [i.category] if i.category else [],
			 "description": i.description or "", "subProducts": [f"MG::{g}" for g in groups.get(i.name, [])]}
		if i.image:
			p["imageUrl"] = i.image if i.image.startswith("http") else get_url(i.image)
		if i.item_name_ar:
			p["nameTranslations"] = {"ar": i.item_name_ar}
		if i.calories:
			p["calories"] = cint(i.calories)
		products.append(p)
		used_groups.update(groups.get(i.name, []))
	for g in used_groups:
		gd = frappe.get_doc("RPOS Modifier Group", g)
		opts = []
		for m in gd.modifiers:
			plu = f"MOD::{m.name}"
			products.append({"plu": plu, "name": m.modifier_name, "price": int(round(flt(m.price) * 10 ** currency_digits)),
							 "productType": 2, "deliveryTax": vat, "takeawayTax": vat, "eatInTax": vat})
			opts.append(plu)
		products.append({"plu": f"MG::{g}", "name": g, "price": 0, "productType": 3, "deliveryTax": vat,
						 "min": cint(gd.min_select), "max": cint(gd.max_select) or len(opts), "subProducts": opts})
	categories = [{"posCategoryId": c.name, "name": c.category_name} for c in
				  frappe.get_all("RPOS Menu Category", fields=["name", "category_name"]) if any(i.category == c.name for i in items)]
	res = _api(outlet, "POST", "/productAndCategories", {
		"accountId": o.deliverect_account_id, "locationId": o.deliverect_location_id,
		"products": products, "categories": categories, "priceLevels": []})
	sold_out = [i.item for i in items if not cint(i.available)]
	if sold_out:
		_api(outlet, "POST", "/products/snoozeByPlus", {"account": o.deliverect_account_id,
														 "location": o.deliverect_location_id, "plus": sold_out})
	return {"products": len(items), "categories": len(categories), "response": res}


def snooze(menu_item, available):
	"""Sold out on the POS = snoozed on every delivery app (and back)."""
	mi = frappe.db.get_value("RPOS Menu Item", menu_item, ["item", "outlet"], as_dict=True)
	if not mi:
		return
	for o in _outlets():
		if mi.outlet and mi.outlet != o.name:
			continue
		if not frappe.db.get_value("RPOS Outlet", o.name, "deliverect_client_id"):
			continue
		body = {"account": o.deliverect_account_id, "location": o.deliverect_location_id, "plus": [mi.item]}
		if cint(available):
			body["snoozeEnd"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
		frappe.enqueue("restaurant_pos.integrations._snooze_job", queue="short", enqueue_after_commit=True,
					   outlet=o.name, body=body)


def _snooze_job(outlet, body):
	_api(outlet, "POST", "/products/snoozeByPlus", body)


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
