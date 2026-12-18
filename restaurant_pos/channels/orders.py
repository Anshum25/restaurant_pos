"""Turning an aggregator order into a POS order, the same way for every provider.

A provider parses its own payload into this canonical dict and calls create():
  {
    "ext_id": str, "display": str, "channel": "HungerStation", "order_type": "Delivery" | "Takeaway",
    "guests": int, "customer_name": str, "phone": str, "address": str, "note": str,
    "paid": bool, "total": float (major units, or None), "test": bool,
    "items": [{"plu": str, "name": str, "qty": float, "rate": float (one unit incl. modifiers),
               "modifiers": [str], "note": str}],
  }
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, get_url, now_datetime

from restaurant_pos import channels


def create(outlet, canon, source, auto_accept=True):
	"""-> (result, order_name). Idempotent on the external order id."""
	from restaurant_pos.api import _make_kots, _publish, _recalc

	ext_id = canon.get("ext_id")
	if not ext_id:
		return "ignored", None
	existing = frappe.db.get_value("RPOS Order", {"external_order_id": ext_id}, "name")
	if existing:
		return "duplicate", existing
	if frappe.cache().get_value(f"rpos_dlv_cancelled::{ext_id}"):
		return "cancelled earlier", None

	o = frappe.get_doc("RPOS Outlet", outlet)
	channel = canon.get("channel") or source
	rows, missing = [], []
	for it in canon.get("items") or []:
		mi = menu_item(it.get("plu"), it.get("name"), outlet)
		if not mi:
			missing.append(it.get("plu") or it.get("name") or "?")
			continue
		qty = flt(it.get("qty")) or 1
		rate = flt(it.get("rate"))
		rows.append({
			"menu_item": mi.name, "item_code": mi.item, "item_name": mi.item_name, "qty": qty, "rate": rate,
			"amount": flt(rate * qty, 2), "modifiers": ", ".join(it.get("modifiers") or [])[:500],
			"notes": (it.get("note") or "")[:140], "course": mi.course,
			"station": mi.station or frappe.get_cached_value("RPOS Menu Category", mi.category, "default_station"),
			"category": mi.category, "kot_status": "Pending",
		})
	if missing or not rows:
		reason = _("Unknown item code: {0}").format(", ".join(missing)) if missing else _("Order has no items")
		channels.emit(None, channels.FAILED, source=source, outlet=outlet, ext_id=ext_id, reason=reason)
		frappe.log_error(title=f"Restaurant POS: {source} order failed", message=f"{reason}\n\n{json.dumps(canon, default=str)[:5000]}")
		return "failed", None

	address = "\n".join(x for x in (canon.get("customer_name"), canon.get("phone"), canon.get("address")) if x)
	order = frappe.get_doc({
		"doctype": "RPOS Order", "outlet": outlet, "company": o.company,
		"order_type": canon.get("order_type") or "Delivery", "status": "Open",
		"guests": cint(canon.get("guests")) or 1, "customer": platform_customer(channel),
		"delivery_address": address or None, "posting_date": now_datetime().date(), "version": 1, "items": rows,
		"channel_source": source, "channel_name": channel, "channel_display_id": str(canon.get("display") or ext_id[-6:])[:60],
		"external_order_id": ext_id, "external_paid": 1 if canon.get("paid") else 0,
		"external_total": flt(canon.get("total")) if canon.get("total") is not None else None,
		"external_note": (canon.get("note") or "")[:1000] or None,
		"is_demo": 1 if canon.get("test") or str(ext_id).startswith("TEST-") else 0,
		"end_customer": end_customer(canon),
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
		return "duplicate", frappe.db.get_value("RPOS Order", {"external_order_id": ext_id}, "name")

	class _By:  # the "waiter" on the kitchen ticket
		staff_name = channel
		name = None

	kots = []
	if auto_accept:
		kots = _make_kots(order, _By)
		_recalc(order)
		order.save(ignore_permissions=True)
		channels.emit(order.name, channels.ACCEPTED)
	_publish(outlet, "online_order", order=order.name, channel=channel, display=str(order.channel_display_id), kots=kots)
	_publish(outlet, "kot", kots=kots)
	return ("accepted" if kots else "received"), order.name


def cancel_external(ext_id, outlet):
	"""The platform cancelled the order. -> (result, order_name)"""
	existing = frappe.db.get_value("RPOS Order", {"external_order_id": ext_id}, ["name", "status"], as_dict=True)
	if existing and existing.status == "Paid":
		# already paid and closed in the POS: nothing to undo here, the platform handles the refund
		frappe.log_error(title="Restaurant POS: platform cancelled a paid order", message=f"{existing.name} / {ext_id}")
		return "already paid", existing.name
	if existing and existing.status in ("Open", "On Hold", "Billed"):
		_cancel(existing.name, outlet)
	if not existing:  # cancel arrived before the order: do not create it if a retry comes later
		frappe.cache().set_value(f"rpos_dlv_cancelled::{ext_id}", 1, expires_in_sec=2 * 86400)
	return "cancelled", existing.name if existing else None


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


def menu_item(plu, name, outlet):
	"""PLU / external id = our Item code. Falls back to the dish name. Dishes for another outlet are not used."""
	fields = ["name", "item", "item_name", "category", "station", "course", "outlet", "disabled"]
	for flt_ in ({"item": plu}, {"name": plu}, {"item_name": name}):
		if not list(flt_.values())[0]:
			continue
		for r in frappe.get_all("RPOS Menu Item", filters=flt_, fields=fields, limit=5):
			if not r.disabled and (not r.outlet or r.outlet == outlet):
				return r
	return None


def real_mobile(phone):
	"""A Saudi mobile number in a usable form (05XXXXXXXX), or None. Platforms often send masked (05* *** **21) or
	proxy numbers; anything with a mask character or not 9 digits after the 5 is not a customer's own number."""
	raw = str(phone or "").strip()
	if not raw or any(c in raw for c in "*xX#"):
		return None
	digits = "".join(c for c in raw if c.isdigit())
	if digits.startswith("00966"):
		digits = digits[5:]
	elif digits.startswith("966"):
		digits = digits[3:]
	digits = digits.lstrip("0")
	return "0" + digits if len(digits) == 9 and digits.startswith("5") else None


def end_customer(canon):
	"""The guest who ordered on the app, as a Customer found or made by mobile number. None when the platform sent
	no real number: the bill always stays on the platform (it pays us), this only keeps the guest's history."""
	mobile = real_mobile(canon.get("phone"))
	if not mobile or canon.get("test") or not frappe.get_meta("RPOS Order").has_field("end_customer"):
		return None
	try:
		existing = frappe.db.get_value("Customer", {"mobile_no": mobile, "disabled": 0}, "name")
		if existing:
			return existing
		from restaurant_pos.api import _leaf

		return frappe.get_doc({
			"doctype": "Customer", "customer_name": (canon.get("customer_name") or mobile)[:140], "customer_type": "Individual",
			"mobile_no": mobile,
			"customer_group": _leaf("Customer Group", frappe.db.get_single_value("Selling Settings", "customer_group")),
			"territory": _leaf("Territory", frappe.db.get_single_value("Selling Settings", "territory")),
		}).insert(ignore_permissions=True).name
	except Exception:
		frappe.log_error(title="Restaurant POS: platform guest not saved as customer")
		return None


def platform_customer(name):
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


def menu_rows(outlet, channel="Online"):
	"""This outlet's dishes (with the price the POS charges on `channel`), their modifier groups, categories and VAT %.

	`channel` = "Online" for the menus pushed to delivery platforms, "QR" for the table QR menu. A dish not sold on the
	channel comes back with available=0, and its channel price; its channel_prices rows are included so portion prices
	can follow the channel's markup. The live QR menu also hides a dish that is off its schedule right now or sold out by
	stock (menu_rules). A pushed menu does not: the platform keeps it until the next push, so a dish snoozed for being
	off-hours at push time would stay off. Menu hours are set on the platform itself."""
	o = frappe.get_doc("RPOS Outlet", outlet)
	vat = 0
	if o.taxes_and_charges:
		vat = sum(flt(t.rate) for t in frappe.get_all("Sales Taxes and Charges", filters={"parent": o.taxes_and_charges,
			"parenttype": "Sales Taxes and Charges Template", "charge_type": "On Net Total"}, fields=["rate"]))
	items = [i for i in frappe.get_all("RPOS Menu Item", filters={"disabled": 0},
									   fields=["name", "item", "item_name", "item_name_ar", "description", "category", "rate",
											   "image", "calories", "outlet", "available", "food_type"], limit=5000)
			 if not i.outlet or i.outlet == outlet]
	from restaurant_pos import multioutlet

	if multioutlet.schema_ready():  # central menu and outlet overrides
		items = multioutlet.filter_items(outlet, items)
	prices = dict(frappe.get_all("Item Price", filters={"price_list": o.price_list, "item_code": ["in", [i.item for i in items] or [""]]},
								 fields=["item_code", "price_list_rate"], as_list=True))
	groups = {}
	for m in frappe.get_all("RPOS Menu Item Modifier", filters={"parenttype": "RPOS Menu Item"}, fields=["parent", "modifier_group"]):
		groups.setdefault(m.parent, []).append(m.modifier_group)
	from restaurant_pos import menu_core, menu_rules

	rules = menu_rules.schema_ready()
	chan = {}
	plates = {}
	if rules:
		for r in frappe.get_all("RPOS Menu Item Channel", filters={"parenttype": "RPOS Menu Item", "parent": ["in", [i.name for i in items] or [""]]},
								fields=["parent", "channel", "rate", "markup_percent", "unavailable"], limit=20000):
			chan.setdefault(r.parent, []).append(r)
		more = {r.name: r for r in frappe.get_all("RPOS Menu Item", filters={"name": ["in", [i.name for i in items] or [""]]},
												  fields=["name", "is_combo", "available_days", "available_from", "available_to"], limit=5000)}
		for i in items:
			i.update(more.get(i.name) or {})
		if channel != "Online" and menu_rules.auto86_on():
			plates = menu_rules.plates_left(o, items)
	from restaurant_pos.stock_ops import blocked_for

	off_online = blocked_for(outlet, "Online")
	for i in items:
		if channel == "Online" and i.name in off_online:
			i.available = 0
		i.rate = flt(i.rate) or flt(prices.get(i.item))  # same price the POS charges
		row = i.pop("_outlet_row", None)
		if row:
			i.rate = multioutlet.core.price(i.rate, row)
		i.groups = groups.get(i.name, [])
		i.channel_prices = chan.get(i.name, [])
		if rules:
			i.rate, sold_here = menu_core.channel_price(i.rate, i.channel_prices, channel)
			p = plates.get(i.name)
			live_off = channel != "Online" and (menu_rules.block_reason(i) or (p is not None and p < 1))
			if not sold_here or live_off:
				i.available = 0
		if i.image:
			i.image_url = i.image if i.image.startswith("http") else get_url(i.image)
	used = {g for i in items for g in i.groups}
	modifier_groups = []
	for g in sorted(used):
		gd = frappe.get_doc("RPOS Modifier Group", g)
		modifier_groups.append(frappe._dict(name=g, min=cint(gd.min_select), max=cint(gd.max_select),
			options=[frappe._dict(id=m.name, name=m.modifier_name, price=flt(m.price)) for m in gd.modifiers]))
	categories = [c for c in frappe.get_all("RPOS Menu Category", fields=["name", "category_name"])
				  if any(i.category == c.name for i in items)]
	return frappe._dict(outlet=o, vat=vat, dishes=items, groups=modifier_groups, categories=categories)


def modifier_names(ids):
	"""MOD::<row id> -> the modifier's name (for providers that only send ids)."""
	keys = [str(i).split("::", 1)[-1] for i in ids if i]
	if not keys:
		return {}
	rows = frappe.get_all("RPOS Modifier", filters={"name": ["in", keys]}, fields=["name", "modifier_name"])
	return {f"MOD::{r.name}": r.modifier_name for r in rows}
