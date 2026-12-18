"""Timed item on/off, daily stock count with variance approval, and purchase suggestions from real usage."""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, get_datetime, get_first_day, get_last_day, getdate, now_datetime, nowdate

from restaurant_pos.api import ADMIN, KITCHEN, MANAGER, _as_system, _json, _log, _outlet, _publish, _staff
from restaurant_pos.purchasing import _stock_map

SCOPES = ("All", "Dine-in", "Takeaway", "Delivery", "Online")
HOURS = {"2h": 2, "4h": 4, "8h": 8, "24h": 24}
NEXT_DAY_HOUR = 6  # "until tomorrow" comes back before the morning service
USAGE_DAYS = 28
COUNTED = ("Pending Approval", "Approved", "Posted")  # a day with one of these counts was counted (daily or full count)


# --------------------------------------------------------------------------- item on / off
def _until(duration, until=None):
	now = now_datetime()
	if duration in HOURS:
		return now + timedelta(hours=HOURS[duration])
	if duration == "tomorrow":
		return get_datetime(add_days(nowdate(), 1)) + timedelta(hours=NEXT_DAY_HOUR)
	if duration == "custom":
		u = get_datetime(until) if until else None
		if not u or u <= now:
			frappe.throw(_("Choose a date and time in the future"))
		return u
	if duration == "manual":
		return None
	frappe.throw(_("Choose how long the item stays off"))


def _online(menu_item, available):
	try:
		from restaurant_pos import channels

		channels.availability(menu_item, available)
	except Exception:
		frappe.log_error(title="Restaurant POS: online availability")


def _apply(menu_item, scope, available):
	if scope == "All":
		frappe.db.set_value("RPOS Menu Item", menu_item, "available", cint(available))
		frappe.clear_document_cache("RPOS Menu Item", menu_item)
	if scope in ("All", "Online"):
		_online(menu_item, available)


def _still_off(menu_item, scope, skip=None):
	filters = {"menu_item": menu_item, "scope": scope, "active": 1}
	if skip:
		filters["name"] = ["!=", skip]
	return frappe.db.exists("RPOS Item Off", filters)


def _end(rows):
	"""Switch finished rows on again. An item on an outlet-wide menu returns only when no other row keeps it off."""
	outlets = set()
	for r in rows:
		frappe.db.set_value("RPOS Item Off", r.name, {"active": 0, "ended_on": now_datetime()})
		if not _still_off(r.menu_item, r.scope):
			# sold out (by timer or by the plain button) also means off online
			if r.scope != "Online" or cint(frappe.db.get_value("RPOS Menu Item", r.menu_item, "available")):
				_apply(r.menu_item, r.scope, 1)
				if r.scope == "All" and _still_off(r.menu_item, "Online"):
					_online(r.menu_item, 0)
		outlets.add(r.outlet)
	for o in outlets:
		_publish(o, "menu")


def blocked_for(outlet, order_type):
	"""Menu items switched off for one order type (checked by the server when an order is saved)."""
	if not frappe.db.table_exists("RPOS Item Off"):
		return set()
	return set(frappe.get_all("RPOS Item Off", filters={"outlet": outlet, "active": 1, "scope": order_type}, pluck="menu_item"))


def boot_item_off(outlet):
	"""{order type: [menu item]} for the order screen."""
	return {s: sorted(blocked_for(outlet, s)) for s in ("Dine-in", "Takeaway", "Delivery")}


def online_ok(menu_item, available):
	"""What the delivery apps are told when the plain sold-out switch is used: an "off online" row still counts."""
	return cint(bool(cint(available) and not (frappe.db.table_exists("RPOS Item Off") and _still_off(menu_item, "Online"))))


def on_manual_toggle(menu_item, available):
	"""The plain sold-out switch was used: on again ends the timers, off again is "until switched on by hand"."""
	if not cint(available) or not frappe.db.table_exists("RPOS Item Off"):
		return
	for n in frappe.get_all("RPOS Item Off", filters={"menu_item": menu_item, "scope": "All", "active": 1}, pluck="name"):
		frappe.db.set_value("RPOS Item Off", n, {"active": 0, "ended_on": now_datetime()})


@frappe.whitelist()
def item_switches():
	_staff(None, KITCHEN)
	o = _outlet()
	items = [i for i in frappe.get_all("RPOS Menu Item", filters={"disabled": 0}, fields=["name", "item_name", "item_name_ar", "category", "available", "outlet"],
									  order_by="item_name asc", limit=5000) if not i.outlet or i.outlet == o.name]
	off = {}
	for r in frappe.get_all("RPOS Item Off", filters={"outlet": o.name, "active": 1}, fields=["name", "menu_item", "scope", "off_until", "reason"]):
		off.setdefault(r.menu_item, {})[r.scope] = r
	for i in items:
		i.off = off.get(i.name, {})
	return {"items": items, "categories": sorted({i.category for i in items if i.category})}


@frappe.whitelist(methods=["POST"])
def switch_off(items, scope="All", duration="manual", until=None, reason=None):
	staff = _staff(None, KITCHEN)
	o = _outlet()
	if scope not in SCOPES:
		frappe.throw(_("Choose where the item is off"))
	end = _until(duration, until)
	names = list(dict.fromkeys(_json(items, [])))
	if not names:
		frappe.throw(_("Choose at least one item"))
	for mi in names:
		owner = frappe.db.get_value("RPOS Menu Item", {"name": mi, "disabled": 0}, ["name", "outlet"], as_dict=True)
		if not owner or (owner.outlet and owner.outlet != o.name):
			frappe.throw(_("{0} is not on this outlet's menu").format(mi))
		for old in frappe.get_all("RPOS Item Off", filters={"outlet": o.name, "menu_item": mi, "scope": scope, "active": 1}, pluck="name"):
			frappe.db.set_value("RPOS Item Off", old, {"active": 0, "ended_on": now_datetime()})
		frappe.get_doc({"doctype": "RPOS Item Off", "outlet": o.name, "menu_item": mi, "scope": scope, "off_until": end, "active": 1,
						"reason": (reason or "").strip()[:140] or None, "off_by": staff.name}).insert(ignore_permissions=True)
		_apply(mi, scope, 0)
	_log("Item Off", o.name, staff.name, reason=(reason or _("Switched off"))[:140],
		 details=f"{scope}, {_('until')} {end or _('switched on by hand')}: {', '.join(names)}"[:1000])
	_publish(o.name, "menu")
	return len(names)


@frappe.whitelist(methods=["POST"])
def switch_on(items, scope="All"):
	staff = _staff(None, KITCHEN)
	o = _outlet()
	names = _json(items, [])
	rows = frappe.get_all("RPOS Item Off", filters={"outlet": o.name, "menu_item": ["in", names or [""]], "scope": scope, "active": 1},
						  fields=["name", "menu_item", "scope", "outlet"])
	_end(rows)
	if scope == "All":
		# items switched off with the plain sold-out button have no row
		for mi in set(names) - {r.menu_item for r in rows}:
			owner = frappe.db.get_value("RPOS Menu Item", mi, ["name", "outlet"], as_dict=True)
			if owner and (not owner.outlet or owner.outlet == o.name) and not _still_off(mi, "All"):
				_apply(mi, "All", 1)
	_log("Item Off", o.name, staff.name, reason=_("Switched on"), details=f"{scope}: {', '.join(names)}"[:1000])
	_publish(o.name, "menu")
	return True


def restore_due():
	"""Every minute: items whose time is up are back on the menu."""
	if not frappe.db.table_exists("RPOS Item Off"):
		return
	rows = frappe.get_all("RPOS Item Off", filters=[["active", "=", 1], ["off_until", "is", "set"], ["off_until", "<=", now_datetime()]],
						  fields=["name", "menu_item", "scope", "outlet"], limit=500)
	if rows:
		_end(rows)


# --------------------------------------------------------------------------- stock count
def _materials(o):
	rows = frappe.get_all("RPOS Raw Material", filters={"disabled": 0}, fields=["item", "item_name", "item_name_ar", "category", "uom", "par_level", "default_supplier"],
						  order_by="category asc, item_name asc", limit=3000)
	stock_items = set(frappe.get_all("Item", filters={"name": ["in", [r.item for r in rows] or [""]], "is_stock_item": 1, "disabled": 0}, pluck="name"))
	rows = [r for r in rows if r.item in stock_items]
	stock = _stock_map([r.item for r in rows], o.warehouse)
	for r in rows:
		r.on_hand = flt(stock.get(r.item))
	return rows


@frappe.whitelist()
def count_sheet(month=None):
	_staff(None, MANAGER)
	o = _outlet()
	if not o.warehouse:
		frappe.throw(_("Set a warehouse on the outlet to count stock"))
	first = get_first_day(getdate(month or nowdate()))
	last = get_last_day(first)
	days = {}
	for r in frappe.get_all("RPOS Stock Count", filters={"outlet": o.name, "count_date": ["between", [first, last]], "status": ["in", list(COUNTED)]},
							fields=["count_date", "status"]):
		r.status = "Posted" if r.status == "Approved" else r.status
		days[str(r.count_date)] = "Posted" if r.status == "Posted" or days.get(str(r.count_date)) == "Posted" else r.status
	recent = frappe.get_all("RPOS Stock Count", filters={"outlet": o.name, "count_type": "Daily"}, fields=["name", "count_date", "status", "counted_by", "approved_by",
		"total_value_difference", "stock_reconciliation", "creation"], order_by="creation desc", limit=20)
	who = dict(frappe.get_all("RPOS Staff", fields=["name", "staff_name"], as_list=True))
	for r in recent:
		r.counted_by_name = who.get(r.counted_by)
	return {"materials": _materials(o), "days": days, "first": str(first), "last": str(last), "today": nowdate(), "recent": recent}


@frappe.whitelist(methods=["POST"])
def submit_count(items, notes=None):
	"""Save a physical count. An admin's count is posted at once, a manager's waits for an admin."""
	staff = _staff(None, MANAGER)
	o = _outlet()
	known = {r.item: r for r in _materials(o)}
	from restaurant_pos.recipes import current_rates

	rates = current_rates(list(known), [o.warehouse])
	rows, seen = [], set()
	for r in _json(items, []):
		if r.get("counted_qty") in (None, ""):
			continue
		m, qty = known.get(r.get("item")), flt(r["counted_qty"], 6)
		if not m or r["item"] in seen:
			frappe.throw(_("{0} is not a material of this outlet, or is listed twice").format(r.get("item")))
		if qty < 0:
			frappe.throw(_("A count cannot be negative: {0}").format(m.item_name))
		seen.add(m.item)
		rate = rates[m.item][0] if m.item in rates else 0
		diff = flt(qty - m.on_hand, 6)
		rows.append({"item": m.item, "item_name": m.item_name, "uom": m.uom, "system_qty": m.on_hand, "counted_qty": qty, "difference": diff, "rate": rate,
					 "value_difference": flt(diff * rate, 2), "note": (r.get("note") or "").strip()[:140] or None})
	if not rows:
		frappe.throw(_("Enter at least one counted quantity"))
	# one open count per material: two would both take the same shortage out of stock
	frappe.db.get_value("RPOS Outlet", o.name, "name", for_update=True)
	waiting = frappe.db.sql("""select c.name, i.item_name from `tabRPOS Stock Count` c join `tabRPOS Stock Count Item` i on i.parent=c.name
		and i.parenttype='RPOS Stock Count' where c.status='Pending Approval' and c.warehouse=%s and i.item in %s limit 1 lock in share mode""",
							(o.warehouse, list(seen)))
	if waiting:
		frappe.throw(_("Count {0} with {1} is still waiting for approval. Approve or reject it first.").format(*waiting[0]))
	doc = frappe.get_doc({"doctype": "RPOS Stock Count", "count_type": "Daily", "outlet": o.name, "warehouse": o.warehouse, "count_date": nowdate(), "status": "Pending Approval",
						  "counted_by": staff.name, "items": rows, "total_value_difference": sum(r["value_difference"] for r in rows),
						  "notes": (notes or "").strip() or None}).insert(ignore_permissions=True)
	if staff.role_type in ADMIN:
		_post_count(doc, staff, o)
	return {"name": doc.name, "status": doc.status, "stock_reconciliation": doc.stock_reconciliation}


@frappe.whitelist()
def get_count(name):
	_staff(None, MANAGER)
	doc = frappe.get_doc("RPOS Stock Count", name)
	if doc.outlet != _outlet().name or doc.count_type != "Daily":
		frappe.throw(_("Not found"))
	return doc.as_dict()


@frappe.whitelist(methods=["POST"])
def decide_count(name, approve):
	staff = _staff(None, ADMIN)
	doc = frappe.get_doc("RPOS Stock Count", name, for_update=True)
	if doc.count_type != "Daily":
		frappe.throw(_("Not found"))
	if doc.outlet != _outlet().name or doc.status != "Pending Approval":
		frappe.throw(_("This count is already decided"))
	if cint(approve):
		_post_count(doc, staff, _outlet())
	else:
		doc.update({"status": "Rejected", "approved_by": staff.name})
		doc.save(ignore_permissions=True)
		_log("Stock Count", doc.outlet, staff.name, reason=_("Count rejected"), details=doc.name)
	return doc.status


def _post_count(doc, staff, o):
	name = _as_system(_reconcile, doc, o)
	doc.update({"status": "Posted", "approved_by": staff.name, "stock_reconciliation": name})
	doc.save(ignore_permissions=True)
	_log("Stock Count", doc.outlet, doc.counted_by, staff.name, amount=doc.total_value_difference, reason=_("Stock count posted"), details=f"{doc.name} {name or ''}")


def _reconcile(doc, o):
	"""Stock Reconciliation for the rows that differ. The difference found at the count is applied to today's stock, so
	what was sold between the count and its approval is not undone."""
	rows = [r for r in doc.items if abs(flt(r.difference)) > 1e-6]
	if not rows:
		return None
	now_qty = _stock_map([r.item for r in rows], doc.warehouse)
	from restaurant_pos.recipes import current_rates

	rates = current_rates([r.item for r in rows], [doc.warehouse])  # today's value: a purchase since the count is not revalued
	sr = frappe.new_doc("Stock Reconciliation")
	sr.purpose = "Stock Reconciliation"
	sr.company = o.company
	sr.cost_center = o.cost_center or frappe.get_cached_value("Company", o.company, "cost_center")
	account = frappe.get_cached_value("Company", o.company, "stock_adjustment_account")
	if account:
		sr.expense_account = account
	for r in rows:
		qty = flt(flt(now_qty.get(r.item)) + flt(r.difference), 6)
		if qty < 0:
			frappe.throw(_("{0}: stock moved since the count and would go below zero. Count it again.").format(r.item_name))
		line = {"item_code": r.item, "warehouse": doc.warehouse, "qty": qty}
		rate = flt(rates[r.item][0]) if r.item in rates else flt(r.rate)
		if rate > 0:
			line["valuation_rate"] = rate
		elif qty:
			line["allow_zero_valuation_rate"] = 1
		sr.append("items", line)
	sr.insert(ignore_permissions=True)
	sr.submit()
	return sr.name


# --------------------------------------------------------------------------- purchase suggestions
@frappe.whitelist()
def purchase_suggestions(cover_days=7):
	"""What to order so stock lasts `cover_days`, from the last four weeks of real usage, grouped by supplier."""
	_staff(None, MANAGER)
	o = _outlet()
	cover = min(60, max(1, cint(cover_days) or 7))
	mats = {r.item: r for r in _materials(o)}
	if not mats or not o.warehouse:
		return {"suppliers": [], "cover_days": cover}
	p = {"i": list(mats), "w": o.warehouse, "f": add_days(nowdate(), -USAGE_DAYS + 1), "o": o.name}
	used = dict(frappe.db.sql("""select item_code, -sum(actual_qty) from `tabStock Ledger Entry` where item_code in %(i)s and warehouse=%(w)s and is_cancelled=0
		and actual_qty < 0 and voucher_type!='Stock Reconciliation' and posting_date >= %(f)s group by item_code""", p))
	first = dict(frappe.db.sql("""select item_code, min(posting_date) from `tabStock Ledger Entry` where item_code in %(i)s and warehouse=%(w)s and is_cancelled=0
		and posting_date >= %(f)s group by item_code""", p))
	coming = dict(frappe.db.sql("""select pi.item, sum(greatest(pi.qty - ifnull(pi.received_qty, 0), 0)) from `tabRPOS Purchase` pu join `tabRPOS Purchase Item` pi
		on pi.parent=pu.name and pi.parenttype='RPOS Purchase' where pu.outlet=%(o)s and pu.status in ('Ordered', 'Partly Received') and pi.item in %(i)s
		group by pi.item""", p))
	from restaurant_pos.recipes import current_rates

	rates = current_rates(list(mats), [o.warehouse])
	names = dict(frappe.get_all("Supplier", filters={"name": ["in", [m.default_supplier for m in mats.values() if m.default_supplier] or [""]]},
								fields=["name", "supplier_name"], as_list=True))
	out = {}
	for code, m in mats.items():
		# a material first used last week is averaged over a week (at least), not over four
		span = max(7, min(USAGE_DAYS, (getdate(nowdate()) - getdate(first[code])).days + 1)) if code in first else USAGE_DAYS
		daily = flt(used.get(code)) / span
		target = max(daily * cover, flt(m.par_level))
		need = target - m.on_hand - flt(coming.get(code))
		if need <= 1e-6:
			continue
		rate = flt(rates[code][0], 4) if code in rates else 0
		need = flt(need, 3)
		row = {"item": code, "item_name": m.item_name, "uom": m.uom, "on_hand": m.on_hand, "daily": flt(daily, 3), "on_order": flt(coming.get(code)), "par_level": m.par_level,
			   "qty": need, "rate": rate, "amount": flt(need * rate, 2), "days_left": flt(max(0, m.on_hand) / daily, 1) if daily else None, "default_supplier": m.default_supplier}
		g = out.setdefault(m.default_supplier or "", {"supplier": m.default_supplier, "supplier_name": names.get(m.default_supplier) or _("No supplier set"), "items": [], "amount": 0})
		g["items"].append(row)
		g["amount"] += row["amount"]
	for g in out.values():
		g["items"].sort(key=lambda r: (r["days_left"] is None, r["days_left"] or 0))
	return {"suppliers": sorted(out.values(), key=lambda g: (not g["supplier"], -g["amount"])), "cover_days": cover}
