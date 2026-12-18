"""QR menu and ordering from the table.

Each table gets a random token (RPOS Table.qr_token); its QR code opens /menu?t=<token> on the guest's phone, with
no login. The page shows the outlet's menu. When Settings > QR ordering is on, the guest can also order:

  * lines are priced on the server exactly like the POS (api._price_line); the browser's prices are never used
  * they go on the table's open order (a new one is opened if the table is free) as Pending lines with from_qr=1
  * with "QR orders wait for staff" on, the order is flagged (qr_pending) and the floor gets a realtime alert;
    staff accept (kitchen tickets go out) or reject (the guest lines are removed). Otherwise they go to the kitchen
    at once.
  * the guest sees only their own table's items and running total. An unknown token is a 404.

Guest endpoints are rate-limited per IP.
"""

import json
import secrets

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, flt, get_url, nowdate

from restaurant_pos import api
from restaurant_pos.api import ACTIVE_ORDER, MANAGER, WAITER, _log, _publish, _staff

MAX_LINES = 30
MAX_QTY = 20


class _QRWaiter:  # the "waiter" printed on kitchen tickets of guest orders
	staff_name = "QR"
	name = None


# --------------------------------------------------------------------------- tokens and QR codes
def ensure_token(table, regenerate=False):
	if not schema_ready():
		frappe.throw(_("Run bench migrate first: the QR menu fields are not in the database yet."))
	t = frappe.db.get_value("RPOS Table", table, ["name", "qr_token"], as_dict=True)
	if not t:
		frappe.throw(_("Table {0} not found").format(table))
	if t.qr_token and not regenerate:
		return t.qr_token
	token = secrets.token_urlsafe(16)
	frappe.db.set_value("RPOS Table", table, "qr_token", token, update_modified=False)
	return token


def menu_url(token):
	return get_url(f"/menu?t={token}")


def _qr_svg(text):
	from restaurant_pos.moyasar.api import _qr_data_uri

	return _qr_data_uri(text)


@frappe.whitelist()
def table_qr(table, regenerate=0):
	"""Managers: the QR code of one table. regenerate=1 makes a new token (old printed codes stop working)."""
	staff = _staff(None, MANAGER)
	t = frappe.get_doc("RPOS Table", table)
	token = ensure_token(table, cint(regenerate))
	if cint(regenerate):
		_log("QR Order", t.outlet, staff.name, details=f"New QR code for table {t.table_name}")
	return {"table": t.name, "table_name": t.table_name, "url": menu_url(token), "qr": _qr_svg(menu_url(token))}


@frappe.whitelist()
def qr_sheet(floor=None):
	"""Managers: QR codes for every table of a floor (or the outlet) to print and put on the tables."""
	_staff(None, MANAGER)
	o = api._outlet()
	filters = {"outlet": o.name, "disabled": 0}
	if floor:
		filters["floor"] = floor
	out = []
	for t in frappe.get_all("RPOS Table", filters=filters, fields=["name", "table_name", "floor", "capacity"], order_by="floor, sort_order, table_name"):
		url = menu_url(ensure_token(t.name))
		out.append({"table": t.name, "table_name": t.table_name, "floor": t.floor, "capacity": t.capacity, "url": url, "qr": _qr_svg(url)})
	s = frappe.get_cached_doc("RPOS Settings")
	return {"outlet": o.outlet_name, "outlet_ar": o.get("outlet_name_ar"), "ordering": cint(s.get("qr_ordering")), "tables": out}


# --------------------------------------------------------------------------- guest side
def schema_ready():
	"""False until bench migrate has added the QR fields (code can be live before the database is migrated)."""
	return (frappe.get_meta("RPOS Table").has_field("qr_token") and frappe.get_meta("RPOS Order Item").has_field("from_qr")
			and frappe.get_meta("RPOS Order").has_field("qr_pending"))


def _table(token):
	"""The table of a QR token, or a 404. Tokens are compared exactly; disabled tables and outlets do not answer."""
	if not schema_ready():
		raise frappe.DoesNotExistError(_("Not found"))
	token = str(token or "").strip()
	if len(token) < 16 or len(token) > 64:
		raise frappe.DoesNotExistError(_("Not found"))
	t = frappe.db.get_value("RPOS Table", {"qr_token": token, "disabled": 0},
							["name", "table_name", "outlet", "current_order", "floor"], as_dict=True)
	if not t or frappe.db.get_value("RPOS Outlet", t.outlet, "disabled"):
		raise frappe.DoesNotExistError(_("Not found"))
	return t


def _use_outlet(outlet):
	"""api._price_line reads the outlet of the session user: for a guest it is the table's outlet."""
	cache = getattr(frappe.local, "rpos_user_outlet", None)
	if cache is None:
		cache = frappe.local.rpos_user_outlet = {}
	for user in ("Guest", "Administrator", frappe.session.user):
		cache[user] = outlet


def ordering_on():
	return cint(frappe.get_cached_doc("RPOS Settings").get("qr_ordering"))


def guest_menu(t, channel="QR"):
	from restaurant_pos.channels.orders import menu_rows
	from restaurant_pos.menu_core import channel_price

	m = menu_rows(t.outlet, channel)  # channel prices (QR / Online / Takeaway), schedules and stock (menu_rules)
	o = m.outlet
	detail = {r.name: r for r in frappe.get_all("RPOS Menu Item", filters={"name": ["in", [d.name for d in m.dishes] or [""]]},
												 fields=["name", "description", "food_type", "is_signature", "prep_time"])}
	variants = {}
	for v in frappe.get_all("RPOS Menu Item Variant", filters={"parenttype": "RPOS Menu Item"}, fields=["parent", "variant_name", "rate"],
							order_by="idx"):
		variants.setdefault(v.parent, []).append({"name": v.variant_name, "rate": flt(v.rate)})
	groups = {g.name: {"name": g.name, "min": g.min, "max": g.max,
					   "options": [{"id": x.id, "name": x.name, "price": x.price} for x in g.options]} for g in m.groups}
	from restaurant_pos.stock_ops import blocked_for

	off = blocked_for(t.outlet, "Dine-in" if channel == "QR" else channel)
	dishes = []
	for d in m.dishes:
		if not cint(d.available) or d.name in off:
			continue  # sold out: not shown to guests
		x = detail.get(d.name) or {}
		dishes.append({"id": d.name, "name": d.item_name, "name_ar": d.item_name_ar, "category": d.category,
					   "description": x.get("description") or d.description, "rate": flt(d.rate), "image": d.get("image_url"),
					   "calories": cint(d.calories) or None, "veg": d.food_type == "Veg", "signature": cint(x.get("is_signature")),
					   "variants": [{"name": v["name"], "rate": channel_price(v["rate"], d.channel_prices, channel, is_portion=True)[0]}
									for v in variants.get(d.name, [])],
					   "groups": [g for g in d.groups if g in groups]})
	used = {d["category"] for d in dishes}
	cats = [{"id": c.name, "name": c.category_name, "name_ar": c.category_name_ar, "color": c.color}
			for c in frappe.get_all("RPOS Menu Category", fields=["name", "category_name", "category_name_ar", "color", "sort_order"],
									order_by="sort_order, category_name") if c.name in used]
	return {"outlet": o.outlet_name, "outlet_ar": o.get("outlet_name_ar"), "table": t.get("table_name"),
			"currency": frappe.get_cached_value("Company", o.company, "default_currency"), "vat_percent": m.vat,
			"ordering": ordering_on(), "categories": cats, "dishes": dishes, "groups": list(groups.values())}


@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=120, seconds=60)
def get_menu(token):
	t = _table(token)
	return guest_menu(t)


def _active_order(t):
	if t.current_order and frappe.db.get_value("RPOS Order", t.current_order, "status") in ACTIVE_ORDER:
		return t.current_order
	return None


def _guest_view(order_name):
	if not order_name:
		return {"items": [], "total": 0}
	o = frappe.get_doc("RPOS Order", order_name)
	items = [{"name": r.item_name, "variant": r.variant, "modifiers": r.modifiers, "qty": flt(r.qty), "amount": flt(r.amount),
			  "status": _("Waiting for staff") if r.kot_status == "Pending" else _(r.kot_status), "mine": cint(r.get("from_qr"))}
			 for r in o.items if not r.voided]
	return {"items": items, "total": flt(o.net_total), "waiting": cint(o.get("qr_pending"))}


@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=120, seconds=60)
def table_order(token):
	"""What is on this table's open order (no names, no other tables)."""
	return _guest_view(_active_order(_table(token)))


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=12, seconds=10 * 60)
def place_order(token, lines, note=None):
	"""Guest order from the table. `lines` = [{menu_item, variant, modifiers: [ids], qty, notes}]."""
	if not ordering_on():
		frappe.throw(_("Ordering from the table is not available. Please ask the staff."))
	t = _table(token)
	lines = json.loads(lines) if isinstance(lines, str) else (lines or [])
	if not isinstance(lines, list) or not lines:
		frappe.throw(_("Your order is empty"))
	if len(lines) > MAX_LINES:
		frappe.throw(_("Too many lines in one order"))
	_use_outlet(t.outlet)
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
		clean = {"menu_item": str(line["menu_item"]), "variant": line.get("variant") or None, "modifiers": [str(m) for m in mods],
				 "qty": qty, "notes": str(line.get("notes") or "")[:140]}
		try:
			p = api._price_line(clean, cache, "QR")
		except frappe.DoesNotExistError:
			frappe.clear_messages()
			frappe.throw(_("A dish in your order is no longer on the menu"))
		p.pop("modifier_ids", None)
		p["from_qr"] = 1
		priced.append(p)
	from restaurant_pos import channels

	return channels.as_admin(_add_guest_lines, t.name, priced, (note or "")[:140])


def _add_guest_lines(table, priced, note):
	t = frappe.get_doc("RPOS Table", table, for_update=True)
	o = frappe.get_cached_doc("RPOS Outlet", t.outlet)
	name = t.current_order if t.current_order and frappe.db.get_value("RPOS Order", t.current_order, "status") in ACTIVE_ORDER else None
	if name:
		order = frappe.get_doc("RPOS Order", name, for_update=True)
	else:
		order = frappe.get_doc({"doctype": "RPOS Order", "outlet": o.name, "company": o.company, "order_type": "Dine-in",
								"table": t.name, "guests": 1, "customer": o.customer, "status": "Open", "posting_date": nowdate(),
								"version": 1})
		order.flags.ignore_permissions = True
		order.insert()
		t.status, t.current_order = "Occupied", order.name
		t.save(ignore_permissions=True)
	if note:
		for p in priced:
			p["notes"] = p["notes"] or note
	for p in priced:
		order.append("items", p)
	if order.status == "On Hold":
		order.status = "Open"
	if order.status == "Billed":
		order.status = "Open"  # the bill must be made again with the new items
	auto = not cint(frappe.get_cached_doc("RPOS Settings").get("qr_orders_need_accept"))
	api._recalc(order)
	kots = []
	if auto:
		order.qr_pending = 0
		kots = api._make_kots(order, _QRWaiter, include_guest=True)
		api._recalc(order)
	else:
		order.qr_pending = 1
	order.save(ignore_permissions=True)
	amount = sum(flt(p["qty"]) * flt(p["rate"]) for p in priced)
	_log("QR Order", o.name, order=order.name, amount=amount, reason=_("Sent to kitchen") if auto else _("Waiting for staff"),
		 details=f"Table {t.table_name}: " + ", ".join(f"{flt(p['qty']):g} x {p['item_name']}" for p in priced)[:450])
	_publish(o.name, "qr_order", order=order.name, table=t.name, table_name=t.table_name, waiting=0 if auto else 1)
	_publish(o.name, "order", order=order.name)
	_publish(o.name, "tables")
	if kots:
		_publish(o.name, "kot", kots=kots)
	return {"ok": 1, "sent_to_kitchen": 1 if auto else 0, "order": _guest_view(order.name)}


# --------------------------------------------------------------------------- staff side
def _guest_rows(order):
	return [r for r in order.items if r.kot_status == "Pending" and r.get("from_qr") and not r.voided]


@frappe.whitelist()
def waiting_orders():
	"""Open orders with a guest (QR) order waiting for staff, for the floor alert."""
	_staff(None, WAITER)
	if not schema_ready():
		return []
	o = api._outlet()
	rows = frappe.get_all("RPOS Order", filters={"outlet": o.name, "qr_pending": 1, "status": ["in", list(ACTIVE_ORDER)]},
						  fields=["name", "table", "modified", "channel_name"], order_by="modified")
	for r in rows:
		# website / kiosk orders (webshop.py) wait here too: they have no table, so show where they came from
		r.table_name = frappe.db.get_value("RPOS Table", r.table, "table_name") if r.table else (r.channel_name or None)
	return rows


@frappe.whitelist(methods=["POST"])
def accept(order):
	"""Staff accept the guest's lines: kitchen tickets go out."""
	staff = _staff(None, WAITER)
	doc = frappe.get_doc("RPOS Order", order, for_update=True)
	rows = _guest_rows(doc)
	kots = api._make_kots(doc, staff, include_guest=True) if rows else []
	doc.qr_pending = 0
	api._recalc(doc)
	doc.save(ignore_permissions=True)
	if rows:
		_log("QR Order", doc.outlet, staff.name, order=doc.name, amount=sum(flt(r.qty) * flt(r.rate) for r in rows),
			 reason=_("Accepted"), details=", ".join(f"{flt(r.qty):g} x {r.item_name}" for r in rows)[:450])
	_publish(doc.outlet, "order", order=doc.name, by=staff.name)
	_publish(doc.outlet, "qr_order", order=doc.name, waiting=0)
	if kots:
		_publish(doc.outlet, "kot", kots=kots)
	res = api._order_dict(doc)
	res["new_kots"] = [d for d in (api.get_kot(k) for k in kots) if d.get("status") != "Held"]
	return res


@frappe.whitelist(methods=["POST"])
def reject(order, reason):
	"""Staff reject the guest's lines (e.g. the guest is at the wrong table): they are removed from the order."""
	staff = _staff(None, WAITER)
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("A reason is required"))
	doc = frappe.get_doc("RPOS Order", order, for_update=True)
	rows = _guest_rows(doc)
	keep = [r for r in doc.items if r not in rows]
	doc.set("items", keep)
	doc.qr_pending = 0
	api._recalc(doc)
	doc.save(ignore_permissions=True)
	_log("QR Order", doc.outlet, staff.name, order=doc.name, amount=sum(flt(r.qty) * flt(r.rate) for r in rows),
		 reason=f"Rejected: {reason}"[:140], details=", ".join(f"{flt(r.qty):g} x {r.item_name}" for r in rows)[:450])
	if not doc.items and doc.table:
		# the guest opened this order and nothing is left on it: free the table again
		doc.status = "Cancelled"
		doc.cancel_reason = f"Guest QR order rejected: {reason}"[:140]
		doc.save(ignore_permissions=True)
		api._free_tables(doc, cleaning=False)
	_publish(doc.outlet, "order", order=doc.name, by=staff.name)
	_publish(doc.outlet, "qr_order", order=doc.name, waiting=0)
	_publish(doc.outlet, "tables")
	return api._order_dict(doc)
