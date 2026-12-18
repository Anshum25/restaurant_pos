"""Website and self-order kiosk ordering (blueprint 3.3 "website / kiosk", 4.3). Rules: webshop_core.py.
Pages: www/order (website: menu, cart, takeaway or delivery, order tracking), www/kiosk (in-store touch screen).

Website  /order?o=<outlet>: the outlet's menu at its Online channel prices (menu_rules), sold-out dishes hidden.
         The guest gives a name and mobile (a Customer is found by mobile or made), takeaway or delivery (address
         priced by the delivery zones, delivery.py), as soon as possible or a later time within the hours and lead
         time in Settings. The order lands on the POS like a guest QR order: staff accept it (or it goes straight to
         the kitchen when acceptance is off), the token display and Deliveries screen take it from there.
         Payment: at pickup / on delivery, or a Moyasar payment link the cashier sends once the order is accepted
         (Settings > Website payment). The guest follows the order at /order?track=<order>&k=<key>.
Kiosk    /kiosk?o=<outlet>&k=<signature> on a touch screen in the restaurant: takeaway or eat-in, then "pay at the
         counter": the order waits at the counter (floor alert) until the cashier takes payment and sends it.
Limits   prices are always set by the server (api._price_line); at most 30 lines; a rate limit per guest; at most N
         website orders per 15 minutes (Settings).
"""

import hashlib
import hmac
import json
import secrets

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_to_date, cint, flt, get_url, now_datetime, nowdate

from restaurant_pos import api
from restaurant_pos import webshop_core as core
from restaurant_pos.api import MANAGER, _log, _publish, _staff

MAX_LINES, MAX_QTY = 30, 50


class _WebWaiter:
	staff_name = "Website"
	name = None


class _KioskWaiter:
	staff_name = "Kiosk"
	name = None


def schema_ready():
	return frappe.get_meta("RPOS Order").has_field("web_source") and frappe.get_meta("RPOS Settings").has_field("web_ordering")


def _s():
	return frappe.get_cached_doc("RPOS Settings")


def _outlet_ok(outlet):
	if not outlet or not frappe.db.exists("RPOS Outlet", {"name": outlet, "disabled": 0}):
		raise frappe.DoesNotExistError(_("Not found"))
	return frappe.get_cached_doc("RPOS Outlet", outlet)


def _sig(outlet):
	key = frappe.local.conf.get("encryption_key") or frappe.local.site
	return hmac.new(key.encode(), f"rpos-kiosk:{outlet}".encode(), hashlib.sha256).hexdigest()[:24]


def kiosk_ok(outlet, k):
	return bool(outlet and k and hmac.compare_digest(str(k), _sig(outlet)))


@frappe.whitelist()
def links():
	"""Manager: the website ordering link and this outlet's kiosk link."""
	_staff(None, MANAGER)
	o = api._outlet()
	return {"website": get_url(f"/order?o={o.name}"), "kiosk": get_url(f"/kiosk?o={o.name}&k={_sig(o.name)}"),
			"web_on": cint(_s().get("web_ordering")), "kiosk_on": cint(_s().get("kiosk_ordering"))}


# =========================================================================== menu
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=120, seconds=60)
def menu(o, kiosk=None, k=None):
	if not schema_ready():
		raise frappe.DoesNotExistError(_("Not found"))
	outlet = _outlet_ok(o)
	s = _s()
	is_kiosk = bool(cint(kiosk))
	if is_kiosk and not (cint(s.get("kiosk_ordering")) and kiosk_ok(o, k)):
		frappe.throw(_("This kiosk link is not valid"), frappe.PermissionError)
	from restaurant_pos.qr_order import guest_menu

	m = guest_menu(frappe._dict(outlet=outlet.name), "Takeaway" if is_kiosk else "Online")
	now = now_datetime()
	m.update({
		"ordering": cint(s.get("kiosk_ordering") if is_kiosk else s.get("web_ordering")),
		"types": list(core.TYPES.get(s.get("web_order_types") or "Takeaway and delivery", ("Takeaway",))) if not is_kiosk else ["Takeaway", "Eat in"],
		"open_now": core.is_open(now, s.get("web_open_from"), s.get("web_open_to")),
		"hours": [str(s.get("web_open_from") or "")[:5], str(s.get("web_open_to") or "")[:5]],
		"earliest": str(core.earliest(now, s.get("web_lead_minutes") or 20))[:16],
		"payment": s.get("web_payment") or "Pay at pickup / on delivery",
		"idle_seconds": cint(s.get("kiosk_idle_seconds") or 90),
	})
	return m


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=30, seconds=60)
def delivery_quote(o, address, subtotal=0):
	"""The delivery charge and minutes for an address (before ordering)."""
	outlet = _outlet_ok(o)
	from restaurant_pos import delivery

	if not delivery.schema_ready():
		return {"serviceable": True, "charge": 0}
	q = delivery.quote(outlet, address or "", flt(subtotal))
	return {"serviceable": q["serviceable"], "zone": q.get("zone_name"), "charge": flt(q.get("charge")), "problem": q.get("problem"),
			"minutes": q.get("est_minutes")}


# =========================================================================== place an order
def _customer(name, phone, email=None):
	from restaurant_pos.moyasar.links import normalize_mobile

	mobile = normalize_mobile(phone) or "".join(ch for ch in str(phone) if ch.isdigit())
	c = frappe.db.get_value("Customer", {"mobile_no": mobile}, "name") or frappe.db.get_value("Customer", {"mobile_no": phone}, "name")
	if c:
		return c, mobile
	doc = frappe.get_doc({"doctype": "Customer", "customer_name": name.strip()[:140], "customer_type": "Individual", "mobile_no": mobile,
						  "email_id": (email or "").strip() or None,
						  "customer_group": api._leaf("Customer Group", frappe.db.get_single_value("Selling Settings", "customer_group")),
						  "territory": api._leaf("Territory", frappe.db.get_single_value("Selling Settings", "territory"))})
	doc.insert(ignore_permissions=True)
	return doc.name, mobile


def _price(outlet, lines, channel):
	from restaurant_pos.qr_order import _use_outlet

	if not isinstance(lines, list) or not lines:
		frappe.throw(_("Your order is empty"))
	if len(lines) > MAX_LINES:
		frappe.throw(_("Too many lines in one order"))
	_use_outlet(outlet)
	cache, priced = {}, []
	for line in lines:
		if not isinstance(line, dict) or not line.get("menu_item"):
			frappe.throw(_("Invalid order line"))
		qty = flt(line.get("qty") or 1)
		if qty <= 0 or qty > MAX_QTY or qty != int(qty):
			frappe.throw(_("Quantity must be a whole number from 1 to {0}").format(MAX_QTY))
		mods = line.get("modifiers") or []
		if not isinstance(mods, list):
			frappe.throw(_("Invalid order line"))
		clean = {"menu_item": str(line["menu_item"]), "variant": line.get("variant") or None, "modifiers": [str(m) for m in mods], "qty": qty,
				 "notes": str(line.get("notes") or "")[:140]}
		try:
			p = api._price_line(clean, cache, channel)
		except frappe.DoesNotExistError:
			frappe.clear_messages()
			frappe.throw(_("A dish in your order is no longer on the menu"))
		p.pop("modifier_ids", None)
		p["from_qr"] = 1  # guest lines: staff accept them like a table QR order (qr_order.accept / reject)
		priced.append(p)
	return priced


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=8, seconds=10 * 60)
def place_order(o, lines, order_type, name=None, phone=None, email=None, address=None, wanted=None, note=None, pay=None, kiosk=None, k=None):
	"""A website or kiosk order. lines = [{menu_item, variant, modifiers: [ids], qty, notes}]; address = {line, district, city,
	postcode} for delivery; wanted = "YYYY-MM-DD HH:MM" or empty for as soon as possible."""
	if not schema_ready():
		raise frappe.DoesNotExistError(_("Not found"))
	outlet = _outlet_ok(o)
	s = _s()
	is_kiosk = bool(cint(kiosk))
	now = now_datetime()
	lines = json.loads(lines) if isinstance(lines, str) else lines
	address = json.loads(address) if isinstance(address, str) and address else (address or {})
	if is_kiosk:
		if not (cint(s.get("kiosk_ordering")) and kiosk_ok(o, k)):
			frappe.throw(_("This kiosk is not set up"), frappe.PermissionError)
		eat_in = order_type == "Eat in"
		order_type = "Takeaway"
		name = (name or "").strip() or _("Kiosk guest")
		wanted_dt = None
	else:
		if not cint(s.get("web_ordering")):
			frappe.throw(_("Online ordering is not available right now"))
		eat_in = False
		allowed = core.TYPES.get(s.get("web_order_types") or "Takeaway and delivery", ("Takeaway",))
		p = core.guest_problem(order_type, allowed, name, phone, address)
		if p:
			frappe.throw(_(p))
		try:
			wanted_dt = core.parse_wanted(wanted)
		except ValueError:
			frappe.throw(_("Choose a valid time"))
		p = core.wanted_problem(wanted_dt, now, s.get("web_lead_minutes") or 20, s.get("web_open_from"), s.get("web_open_to"))
		if p:
			frappe.throw(_(p))
		recent = frappe.db.count("RPOS Order", {"outlet": outlet.name, "web_source": "Website", "creation": [">=", add_to_date(now, minutes=-15)]})
		p = core.throttle_problem(recent, s.get("web_max_orders_15min"))
		if p:
			frappe.throw(_(p))
	priced = _price(outlet.name, lines, "Takeaway" if is_kiosk else "Online")
	from restaurant_pos import channels

	return channels.as_admin(_create, outlet.name, priced, order_type, name, phone, email, address, wanted_dt, note, pay, is_kiosk, eat_in)


def _create(outlet, priced, order_type, name, phone, email, address, wanted_dt, note, pay, is_kiosk, eat_in):
	o = frappe.get_cached_doc("RPOS Outlet", outlet)
	s = _s()
	customer, mobile = (_customer(name, phone, email) if phone else (o.customer, None))
	addr = ", ".join(x for x in [(address or {}).get("line"), (address or {}).get("district"), (address or {}).get("city"),
								  (address or {}).get("postcode")] if (x or "").strip()) if order_type == "Delivery" else None
	source = "Kiosk" if is_kiosk else "Website"
	label = f"{source} · {_('Eat in')}" if eat_in else source
	key = secrets.token_urlsafe(16)
	pay_choice = "counter" if is_kiosk else core.pay_choice(s.get("web_payment"), pay)
	order = frappe.get_doc({
		"doctype": "RPOS Order", "outlet": o.name, "company": o.company, "order_type": order_type, "guests": 1, "customer": customer,
		"status": "Open", "posting_date": nowdate(), "version": 1, "channel_source": source, "channel_name": label,
		"delivery_address": addr, "external_note": (note or "")[:500] or None, "web_source": source, "web_pickup_at": wanted_dt,
		"web_contact": f"{name} {mobile or ''}".strip()[:140], "web_pay": {"later": "At pickup / on delivery", "link": "Payment link", "counter": "At the counter"}[pay_choice],
		"web_track_key": key, "items": priced,
	})
	order.flags.ignore_permissions = True
	order.insert()
	order.channel_display_id = order.name.split("-")[-1]
	api._recalc(order)
	from restaurant_pos import delivery

	delivery.apply_to_order(order)  # zone and charge; refuses an address outside every zone when Settings ask
	# kiosk orders wait at the counter for payment; website orders wait for staff unless acceptance is off
	auto = (not is_kiosk) and not cint(s.get("web_needs_accept"))
	kots = []
	if auto:
		order.qr_pending = 0
		kots = api._make_kots(order, _WebWaiter, include_guest=True)
		api._recalc(order)
	else:
		order.qr_pending = 1
	order.save(ignore_permissions=True)
	amount = sum(flt(p["qty"]) * flt(p["rate"]) for p in priced)
	_log("Kiosk Order" if is_kiosk else "Web Order", o.name, order=order.name, amount=amount,
		 reason=_("Sent to kitchen") if auto else _("Waiting for staff"),
		 details=f"{label} {order_type} {name or ''}: " + ", ".join(f"{flt(p['qty']):g} x {p['item_name']}" for p in priced)[:400])
	_publish(o.name, "qr_order", order=order.name, table_name=label, waiting=0 if auto else 1)
	_publish(o.name, "order", order=order.name)
	if kots:
		_publish(o.name, "kot", kots=kots)
	return {"order": order.name, "number": order.channel_display_id, "track_url": get_url(f"/order?track={order.name}&k={key}"),
			"track_key": key, "total": flt(order.net_total) + flt(order.get("delivery_charge")), "waiting": 0 if auto else 1,
			"pay": order.web_pay, "token": order.get("token_no")}


# =========================================================================== tracking
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=60, seconds=60)
def track(order, k):
	if not schema_ready():
		raise frappe.DoesNotExistError(_("Not found"))
	d = frappe.db.get_value("RPOS Order", order, ["name", "outlet", "status", "order_type", "qr_pending", "web_track_key", "delivery_status", "net_total",
												  "delivery_charge", "token_no", "collected_at", "web_pickup_at", "web_pay", "channel_display_id", "creation"], as_dict=True)
	if not d or not d.web_track_key or not hmac.compare_digest(str(k or ""), d.web_track_key):
		raise frappe.DoesNotExistError(_("Not found"))
	kots = frappe.get_all("RPOS KOT", filters={"order": order}, pluck="status")
	state = core.track_state(d.status, cint(d.qr_pending), kots, d.delivery_status, d.order_type, bool(d.collected_at))
	items = frappe.get_all("RPOS Order Item", filters={"parent": order, "voided": 0}, fields=["item_name", "variant", "qty", "amount"], order_by="idx")
	outlet = frappe.db.get_value("RPOS Outlet", d.outlet, ["outlet_name", "outlet_name_ar", "phone"], as_dict=True)
	return {"number": d.channel_display_id, "state": state, "order_type": d.order_type, "token": d.token_no, "wanted": str(d.web_pickup_at or "")[:16],
			"pay": d.web_pay, "items": items, "total": flt(d.net_total) + flt(d.delivery_charge), "delivery_charge": flt(d.delivery_charge),
			"outlet": outlet, "placed": str(d.creation)[:16]}

