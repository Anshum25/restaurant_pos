"""Head office and multi-outlet operations (blueprint 3.1). Rules: multioutlet_core.py. Screen: rpos_ho.js
(Masters > Head office). Reports: outlet roll-up, transfers, master-data changes (ops2_reports.py).

Hierarchy    Brand > Region > Zone > Outlet; every report's outlet filter also offers a brand, region or zone
             (reports_ops._outlets), so all reports consolidate by it.
Central menu Menu items without an outlet are the shared (central) menu. With Settings > Central menu on, an outlet
             sells a shared item only after head office publishes it there (RPOS Outlet Menu row, listed). A
             Publication carries the items and the outlets, runs now or at a set time (hourly job), and records each
             outlet's result (Published / Failed with the error); it may reset outlet prices and push to delivery
             platforms. Withdraw takes items off the chosen outlets.
Overrides    An outlet allowed to (RPOS Outlet > allow_menu_override) changes a shared item's price or stops selling it
             locally; a price change within Settings > override_max_percent is live at once, above it waits for an
             Admin. The POS, server pricing and the delivery platforms' menu all use the outlet price.
Transfers    Inter-outlet or central-kitchen supply: Requested -> Approved -> Dispatched (Stock Entry, sending outlet ->
             goods-in-transit warehouse, "Add to Transit") -> Received (transit -> receiving outlet, against the
             sending entry, so ERPNext shows it In Transit until it arrives); short or damaged quantities are
             written off from transit (Material Issue) and logged as Transfer Variance. Same company only.
Procurement  Admin sees approved material requests of every outlet as one list per item and supplier, orders them in
             one go (one purchase order per request, delivered to its outlet), sends a combined RFQ, or has the central
             kitchen supply a request.
Audit        Changes to master records (menu, prices, outlets, staff, settings, suppliers, rules...) are written to
             RPOS Audit Log as Master Data Change with the fields changed (doc_events in hooks.py).
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, now_datetime, nowdate

from restaurant_pos import multioutlet_core as core
from restaurant_pos.api import ADMIN, MANAGER, _as_system, _log, _log_type_ready, _outlet, _publish, _settings, _staff, _user_outlet


def schema_ready():
	return frappe.db.table_exists("RPOS Outlet Menu") and frappe.get_meta("RPOS Outlet").has_field("brand")


def _need_schema():
	if not schema_ready():
		frappe.throw(_("Run bench migrate to finish installing head office features"))


def _audit(kind, outlet, staff, **kw):
	if _log_type_ready(kind):
		_log(kind, outlet, staff, **kw)


def _central_mode():
	try:
		return bool(cint(frappe.db.get_single_value("RPOS Settings", "central_menu")))
	except Exception:
		return False


# =========================================================================== hierarchy
@frappe.whitelist()
def hierarchy():
	_staff(None, MANAGER)
	if not schema_ready():
		return {"ready": False}
	return {
		"ready": True,
		"brands": frappe.get_all("RPOS Brand", fields=["name", "brand_name", "brand_name_ar", "company", "enabled", "logo"], order_by="brand_name"),
		"regions": frappe.get_all("RPOS Region", fields=["name", "region_name", "brand", "manager_user"], order_by="region_name"),
		"zones": frappe.get_all("RPOS Area Zone", fields=["name", "zone_name", "region", "manager_user"], order_by="zone_name"),
		"outlets": frappe.get_all("RPOS Outlet", fields=["name", "outlet_name", "company", "disabled", "brand", "region", "area_zone", "is_central_kitchen",
														  "allow_menu_override", "warehouse"], order_by="outlet_name"),
		"central_menu": _central_mode(),
	}


@frappe.whitelist(methods=["POST"])
def save_node(kind, data):
	"""kind brand / region / zone."""
	_staff(None, ADMIN)
	_need_schema()
	d = frappe.parse_json(data)
	dt, field = {"brand": ("RPOS Brand", "brand_name"), "region": ("RPOS Region", "region_name"), "zone": ("RPOS Area Zone", "zone_name")}[kind]
	if not (d.get(field) or "").strip():
		frappe.throw(_("Give it a name"))
	doc = frappe.get_doc(dt, d["name"]) if d.get("name") else frappe.new_doc(dt)
	keep = {"brand": ("brand_name", "brand_name_ar", "company", "enabled", "logo"), "region": ("region_name", "brand", "manager_user"),
			"zone": ("zone_name", "region", "manager_user")}[kind]
	doc.update({k: d.get(k) for k in keep if k in d})
	doc.flags.ignore_permissions = True
	doc.save()
	return doc.name


@frappe.whitelist(methods=["POST"])
def set_outlet(outlet, brand=None, region=None, area_zone=None, is_central_kitchen=0, allow_menu_override=0):
	_staff(None, ADMIN)
	_need_schema()
	if area_zone and not region:
		region = frappe.db.get_value("RPOS Area Zone", area_zone, "region")
	doc = frappe.get_doc("RPOS Outlet", outlet)
	doc.update({"brand": brand or None, "region": region or None, "area_zone": area_zone or None,
				"is_central_kitchen": cint(is_central_kitchen), "allow_menu_override": cint(allow_menu_override)})
	doc.flags.ignore_permissions = True
	doc.save()
	return True


def outlet_meta():
	if not frappe.get_meta("RPOS Outlet").has_field("brand"):
		return {}
	return {r.name: r for r in frappe.get_all("RPOS Outlet", fields=["name", "brand", "region", "area_zone"])}


# =========================================================================== menu: what an outlet sells
def _rows_for(outlet):
	if not frappe.db.table_exists("RPOS Outlet Menu"):
		return {}
	return {r.menu_item: r for r in frappe.get_all("RPOS Outlet Menu", filters={"outlet": outlet},
												  fields=["menu_item", "listed", "rate", "unavailable", "override_status"])}


def filter_items(outlet, items):
	"""api.get_menu / channels.orders.menu_rows: keep the dishes this outlet sells; mark each with its outlet row."""
	rows = _rows_for(outlet)
	central = _central_mode()
	out = []
	for i in items:
		r = rows.get(i.name)
		if core.sells(i.get("outlet"), outlet, central, r):
			i["_outlet_row"] = r
			out.append(i)
	return out


def outlet_price(outlet, menu_item, base):
	"""Server-side price: the outlet's approved override, else `base` (the central price)."""
	if not frappe.db.table_exists("RPOS Outlet Menu"):
		return base
	r = frappe.db.get_value("RPOS Outlet Menu", {"outlet": outlet, "menu_item": menu_item}, ["listed", "rate", "unavailable", "override_status"], as_dict=True)
	return core.price(base, r)


def check_sold(outlet, mi):
	"""api._price_line: refuse a shared dish this outlet does not sell."""
	if mi.get("outlet") or not frappe.db.table_exists("RPOS Outlet Menu"):
		return
	r = frappe.db.get_value("RPOS Outlet Menu", {"outlet": outlet, "menu_item": mi.name}, ["listed", "rate", "unavailable", "override_status"], as_dict=True)
	if not core.sells(None, outlet, _central_mode(), r):
		frappe.throw(_("{0} is not on this outlet's menu").format(mi.item_name))


@frappe.whitelist()
def outlet_menu(outlet=None):
	"""Shared items with this outlet's status: listed, outlet price, override waiting."""
	staff = _staff(None, MANAGER)
	_need_schema()
	o = _outlet(outlet if staff.role_type == "Admin" and outlet else None)
	rows = _rows_for(o.name)
	full = {r.menu_item: r for r in frappe.get_all("RPOS Outlet Menu", filters={"outlet": o.name}, fields=["*"])}
	items = frappe.get_all("RPOS Menu Item", filters={"disabled": 0, "outlet": ["in", ["", None]]},
						   fields=["name", "item", "item_name", "category", "rate"], order_by="category, item_name", limit=5000)
	prices = dict(frappe.get_all("Item Price", filters={"price_list": o.price_list, "item_code": ["in", [i.item for i in items] or [""]]},
								 fields=["item_code", "price_list_rate"], as_list=True))
	central = _central_mode()
	for i in items:
		i.central_rate = flt(i.rate) or flt(prices.get(i.item))
		r = full.get(i.name) or {}
		i.update({"row": r.get("name"), "listed": core.sells(None, o.name, central, rows.get(i.name)), "outlet_rate": core.price(i.central_rate, rows.get(i.name)),
				  "override_status": r.get("override_status"), "requested_rate": r.get("requested_rate"), "requested_unavailable": r.get("requested_unavailable"),
				  "unavailable": r.get("unavailable"), "reason": r.get("reason")})
	return {"outlet": o.name, "outlet_name": o.outlet_name, "allow_override": cint(o.get("allow_menu_override")), "central_menu": central,
			"max_percent": flt(_settings().get("override_max_percent") or 0), "items": items}


def _row(outlet, menu_item):
	n = frappe.db.get_value("RPOS Outlet Menu", {"outlet": outlet, "menu_item": menu_item}, "name")
	if n:
		return frappe.get_doc("RPOS Outlet Menu", n, for_update=True)
	return frappe.get_doc({"doctype": "RPOS Outlet Menu", "outlet": outlet, "menu_item": menu_item, "listed": 0 if _central_mode() else 1})


@frappe.whitelist(methods=["POST"])
def request_override(menu_item, rate=0, unavailable=0, reason=None):
	"""Outlet manager: change a shared item's price here, or stop selling it here."""
	staff = _staff(None, MANAGER)
	_need_schema()
	o = _outlet()
	mi = frappe.get_cached_doc("RPOS Menu Item", menu_item)
	if mi.outlet:
		frappe.throw(_("This dish belongs to one outlet: change it directly in the menu"))
	central = flt(mi.rate) or flt(frappe.db.get_value("Item Price", {"item_code": mi.item, "price_list": o.price_list}, "price_list_rate"))
	allowed = cint(o.get("allow_menu_override")) or staff.role_type == "Admin"
	try:
		status = core.override_decision(central, rate, _settings().get("override_max_percent"), allowed, cint(unavailable))
	except ValueError as e:
		frappe.throw(_(str(e)))
	if staff.role_type == "Admin":
		status = "Active"
	doc = _row(o.name, menu_item)
	doc.update({"requested_rate": flt(rate), "requested_unavailable": cint(unavailable), "requested_by": staff.name, "reason": (reason or "").strip() or None,
				"override_status": status})
	if status == "Active":
		doc.update({"rate": flt(rate), "unavailable": cint(unavailable), "approved_by": staff.name})
	doc.flags.ignore_permissions = True
	doc.save()
	_audit("Menu Override", o.name, staff.name, amount=flt(rate), reason=_(status),
		   details=f"{mi.item_name}: {central} -> {flt(rate) or central}{' not sold here' if cint(unavailable) else ''} · {reason or ''}"[:500])
	_publish(o.name, "menu", by=staff.name)
	return status


@frappe.whitelist()
def pending_overrides():
	_staff(None, ADMIN)
	_need_schema()
	rows = frappe.get_all("RPOS Outlet Menu", filters={"override_status": "Pending Approval"}, fields=["*"], order_by="modified desc")
	names = dict(frappe.get_all("RPOS Menu Item", fields=["name", "item_name"], as_list=True))
	outs = dict(frappe.get_all("RPOS Outlet", fields=["name", "outlet_name"], as_list=True))
	for r in rows:
		r.item_name, r.outlet_name = names.get(r.menu_item), outs.get(r.outlet)
		mi = frappe.db.get_value("RPOS Menu Item", r.menu_item, ["rate", "item"], as_dict=True) or {}
		pl = frappe.db.get_value("RPOS Outlet", r.outlet, "price_list")
		r.central_rate = flt(mi.get("rate")) or flt(frappe.db.get_value("Item Price", {"item_code": mi.get("item"), "price_list": pl}, "price_list_rate"))
	return rows


@frappe.whitelist(methods=["POST"])
def decide_override(name, approve, note=None):
	staff = _staff(None, ADMIN)
	doc = frappe.get_doc("RPOS Outlet Menu", name, for_update=True)
	if doc.override_status != "Pending Approval":
		frappe.throw(_("Nothing is waiting on this item"))
	if cint(approve):
		doc.update({"override_status": "Active", "rate": doc.requested_rate, "unavailable": doc.requested_unavailable})
	else:
		doc.override_status = "Rejected"
	doc.approved_by = staff.name
	if note:
		doc.reason = f"{doc.reason or ''}\n{_('Head office')}: {note}".strip()
	doc.flags.ignore_permissions = True
	doc.save()
	_audit("Menu Override", doc.outlet, doc.requested_by, approved_by=staff.name, amount=flt(doc.requested_rate), reason=_(doc.override_status),
		   details=f"{doc.menu_item} {note or ''}"[:500])
	_publish(doc.outlet, "menu", by=staff.name)
	return doc.override_status


# =========================================================================== menu publications
@frappe.whitelist()
def list_publications():
	_staff(None, ADMIN)
	if not schema_ready():
		return {"ready": False}
	rows = frappe.get_all("RPOS Menu Publication", fields=["name", "title", "action", "status", "effective_from", "published_on", "published_by", "creation"],
						  order_by="creation desc", limit=100)
	outs = dict(frappe.get_all("RPOS Outlet", fields=["name", "outlet_name"], as_list=True))
	for r in rows:
		r.outlets = [dict(x, outlet_name=outs.get(x.outlet)) for x in frappe.get_all("RPOS Menu Publication Outlet", filters={"parent": r.name},
					 fields=["outlet", "status", "items_published", "error", "published_on", "platform_push"], order_by="idx")]
		r.items = frappe.db.count("RPOS Menu Publication Item", {"parent": r.name})
	return {"ready": True, "rows": rows, "central_menu": _central_mode(),
			"menu": frappe.get_all("RPOS Menu Item", filters={"disabled": 0, "outlet": ["in", ["", None]]}, fields=["name", "item_name", "category", "rate"],
								   order_by="category, item_name", limit=5000),
			"outlets": frappe.get_all("RPOS Outlet", filters={"disabled": 0}, fields=["name", "outlet_name", "brand", "region", "area_zone"], order_by="outlet_name")}


@frappe.whitelist(methods=["POST"])
def save_publication(data):
	staff = _staff(None, ADMIN)
	_need_schema()
	d = frappe.parse_json(data)
	items, outlets = d.get("items") or [], d.get("outlets") or []
	if not items or not outlets:
		frappe.throw(_("Choose the items and the outlets"))
	doc = frappe.get_doc("RPOS Menu Publication", d["name"]) if d.get("name") else frappe.new_doc("RPOS Menu Publication")
	if doc.status not in (None, "", "Draft", "Scheduled"):
		frappe.throw(_("A publication that has run cannot change: make a new one"))
	doc.update({k: d.get(k) for k in ("title", "action", "reset_overrides", "push_platforms", "notes")})
	doc.effective_from = d.get("effective_from") or None
	doc.created_by_staff = doc.created_by_staff or staff.name
	doc.status = "Draft"
	rate = dict(frappe.get_all("RPOS Menu Item", filters={"name": ["in", items]}, fields=["name", "rate"], as_list=True))
	names = dict(frappe.get_all("RPOS Menu Item", filters={"name": ["in", items]}, fields=["name", "item_name"], as_list=True))
	doc.set("items", [{"menu_item": m, "item_name": names.get(m), "rate": rate.get(m)} for m in items if m in names])
	doc.set("outlets", [{"outlet": x, "status": "Pending"} for x in outlets])
	doc.flags.ignore_permissions = True
	doc.save()
	return doc.name


def _publish_outlet(doc, row):
	o = frappe.get_doc("RPOS Outlet", row.outlet)
	if o.disabled:
		raise ValueError(_("the outlet is disabled"))
	if not o.price_list:
		raise ValueError(_("the outlet has no price list"))
	n = 0
	for it in doc.items:
		mi = frappe.db.get_value("RPOS Menu Item", it.menu_item, ["name", "outlet", "disabled", "item"], as_dict=True)
		if not mi or mi.disabled:
			raise ValueError(_("{0} is disabled or deleted").format(it.item_name or it.menu_item))
		if mi.outlet and mi.outlet != o.name:
			raise ValueError(_("{0} belongs to another outlet").format(it.item_name))
		r = _row(o.name, it.menu_item)
		r.listed = 0 if doc.action == "Withdraw" else 1
		r.publication = doc.name
		if cint(doc.reset_overrides) and doc.action == "Publish":
			r.update({"rate": 0, "unavailable": 0, "override_status": "", "requested_rate": 0, "requested_unavailable": 0})
		r.flags.ignore_permissions = True
		r.save()
		n += 1
	return n, _queue_platform_push(o) if cint(doc.push_platforms) else ""


def _queue_platform_push(o):
	sent = []
	if o.get("deliverect_enabled"):
		frappe.enqueue("restaurant_pos.integrations.push_menu", queue="long", enqueue_after_commit=True, outlet=o.name)
		sent.append("Deliverect")
	if o.get("grubtech_enabled"):
		frappe.enqueue("restaurant_pos.channels.grubtech.push_menu", queue="long", enqueue_after_commit=True, outlet=o.name)
		sent.append("Grubtech")
	return ", ".join(sent) or _("none set up")


def run_publication(name, staff_name=None):
	doc = frappe.get_doc("RPOS Menu Publication", name, for_update=True)
	for row in doc.outlets:
		if row.status == "Published":
			continue  # a retry runs only the outlets still pending
		frappe.db.savepoint("rpos_pub")
		try:
			n, push = _publish_outlet(doc, row)
			row.update({"status": "Published", "items_published": n, "published_on": now_datetime(), "error": None, "platform_push": push})
		except Exception as e:
			frappe.db.rollback(save_point="rpos_pub")
			row.update({"status": "Failed", "items_published": 0, "error": frappe.utils.strip_html(str(e))[:500]})
		_publish(row.outlet, "menu", by=staff_name)
	doc.status = core.publication_status([r.status for r in doc.outlets])
	doc.published_by, doc.published_on = staff_name, now_datetime()
	doc.flags.ignore_permissions = True
	doc.save()
	_audit("Menu Publication", None, staff_name, reason=_(doc.status),
		   details=f"{doc.name} {doc.title}: {len(doc.items)} item(s) · " + ", ".join(f"{r.outlet} {r.status}" for r in doc.outlets)[:400])
	return doc.status


@frappe.whitelist(methods=["POST"])
def publish(name):
	"""Run now, or schedule when "Publish at" is ahead; after a failure, retry the outlets that failed."""
	staff = _staff(None, ADMIN)
	doc = frappe.get_doc("RPOS Menu Publication", name, for_update=True)
	if doc.status == "Published":
		frappe.throw(_("Already published"))
	if doc.status == "Draft" and doc.effective_from and get_datetime(doc.effective_from) > now_datetime():
		doc.db_set({"status": "Scheduled", "published_by": staff.name})
		return "Scheduled"
	for r in doc.outlets:
		if r.status == "Failed":
			r.status = "Pending"
	doc.flags.ignore_permissions = True
	doc.save()
	return run_publication(name, staff.name)


def publish_due():
	"""hourly: scheduled publications whose time has come."""
	if not frappe.db.table_exists("RPOS Menu Publication"):
		return
	for p in frappe.get_all("RPOS Menu Publication", filters={"status": "Scheduled", "effective_from": ["<=", now_datetime()]}, fields=["name", "published_by"]):
		try:
			run_publication(p.name, p.published_by)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Restaurant POS: menu publication {p.name}")


# =========================================================================== stock transfers
def _transit(o):
	if o.get("transit_warehouse"):
		return o.transit_warehouse
	wh = frappe.db.get_value("Warehouse", {"company": o.company, "warehouse_type": "Transit", "is_group": 0}, "name")
	if not wh:
		abbr = frappe.get_cached_value("Company", o.company, "abbr")
		parent = frappe.db.get_value("Warehouse", {"company": o.company, "is_group": 1, "parent_warehouse": ["in", ["", None]]}, "name")
		if not frappe.db.exists("Warehouse Type", "Transit"):
			frappe.get_doc({"doctype": "Warehouse Type", "name": "Transit"}).insert(ignore_permissions=True)
		w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": "Goods In Transit", "company": o.company, "warehouse_type": "Transit",
							"parent_warehouse": parent}).insert(ignore_permissions=True)
		wh = w.name or f"Goods In Transit - {abbr}"
	frappe.db.set_value("RPOS Outlet", o.name, "transit_warehouse", wh, update_modified=False)
	return wh


def _is_transit(warehouse):
	# ERPNext accepts "Add to Transit" only into a warehouse of type Transit
	return frappe.db.get_value("Warehouse", warehouse, "warehouse_type") == "Transit"


def _sent_rows(se_out, items):
	"""{transfer line idx: row of the sending Stock Entry}, when that entry was posted with Add to Transit."""
	if not se_out or not frappe.db.exists("Stock Entry", {"name": se_out, "docstatus": 1, "add_to_transit": 1}):
		return {}
	rows = frappe.get_all("Stock Entry Detail", filters={"parent": se_out}, fields=["name", "item_code"], order_by="idx")
	sent = [it for it in items if flt(it.qty_sent) > 0]  # _se writes one row per line sent, in this order
	if len(rows) != len(sent) or any(r.item_code != it.item for r, it in zip(rows, sent)):
		return {}
	return {it.idx: r.name for r, it in zip(rows, sent)}


def _close_transit(se_out):
	"""Everything sent is accounted for (arrived, or written off): what was lost must not stay "In Transit"."""
	for r in frappe.get_all("Stock Entry Detail", filters={"parent": se_out}, fields=["name", "transfer_qty"]):
		frappe.db.set_value("Stock Entry Detail", r.name, "transferred_qty", r.transfer_qty, update_modified=False)
	frappe.db.set_value("Stock Entry", se_out, "per_transferred", 100, update_modified=False)


def _se(company, purpose, lines, s_wh=None, t_wh=None, remark="", cost_center=None, to_transit=False, sent_by=None):
	"""lines [(item, qty)] or, against the sending entry `sent_by`, [(item, qty, its row there)]."""
	se = frappe.new_doc("Stock Entry")
	se.stock_entry_type = purpose
	se.purpose = purpose
	se.company = company
	se.posting_date = nowdate()
	se.remarks = remark[:1000]
	se.add_to_transit = 1 if to_transit else 0
	if sent_by:
		se.outgoing_stock_entry = sent_by
	for code, qty, *row in lines:
		if flt(qty) <= 0:
			continue
		link = {"against_stock_entry": sent_by, "ste_detail": row[0]} if sent_by and row and row[0] else {}
		se.append("items", {"item_code": code, "qty": flt(qty), "s_warehouse": s_wh, "t_warehouse": t_wh, "cost_center": cost_center,
							"uom": frappe.get_cached_value("Item", code, "stock_uom"), "conversion_factor": 1, **link})
	if not se.items:
		return None
	se.insert(ignore_permissions=True)
	se.submit()
	return se


def _needs_approval():
	v = _settings().get("transfer_needs_approval")
	return bool(cint(1 if v is None else v))


def _can_act(staff, outlet):
	return staff.role_type == "Admin" or _user_outlet() == outlet


@frappe.whitelist()
def list_transfers(status=None):
	staff = _staff(None, MANAGER)
	if not frappe.db.table_exists("RPOS Stock Transfer"):
		return {"ready": False}
	o = _outlet()
	mine = None if staff.role_type == "Admin" else {"from_outlet": o.name, "to_outlet": o.name}
	rows = frappe.get_all("RPOS Stock Transfer", filters={"status": status} if status else {}, or_filters=mine, fields=["*"], order_by="creation desc", limit=200)
	outs = dict(frappe.get_all("RPOS Outlet", fields=["name", "outlet_name"], as_list=True))
	for r in rows:
		r.from_name, r.to_name = outs.get(r.from_outlet), outs.get(r.to_outlet)
		r.items = frappe.get_all("RPOS Stock Transfer Item", filters={"parent": r.name}, fields=["*"], order_by="idx")
	return {"ready": True, "rows": rows, "me": o.name, "is_admin": staff.role_type == "Admin",
			"outlets": frappe.get_all("RPOS Outlet", filters={"disabled": 0, "company": o.company}, fields=["name", "outlet_name", "is_central_kitchen"], order_by="outlet_name")}


@frappe.whitelist(methods=["POST"])
def create_transfer(from_outlet, to_outlet, items, kind="Inter-outlet", required_by=None, notes=None, material_request=None):
	"""Request stock from another outlet (or the central kitchen), or send stock to one. The sending side's approval is
	skipped when the sender itself creates it, or when Settings say transfers need no approval."""
	staff = _staff(None, MANAGER)
	_need_schema()
	a, b = frappe.get_doc("RPOS Outlet", from_outlet), frappe.get_doc("RPOS Outlet", to_outlet)
	if not (_can_act(staff, from_outlet) or _can_act(staff, to_outlet)):
		frappe.throw(_("You may only move stock in or out of your own outlet"))
	lines = [x for x in frappe.parse_json(items) or [] if flt(x.get("qty")) > 0]
	p = core.transfer_problem(a.name, b.name, a.company, b.company, lines)
	if p:
		frappe.throw(_(p))
	if kind == "Central kitchen supply" and not cint(a.get("is_central_kitchen")):
		frappe.throw(_("{0} is not marked as a central kitchen").format(a.outlet_name))
	rows = []
	for x in lines:
		it = frappe.get_cached_value("Item", x["item"], ["item_name", "stock_uom"], as_dict=True)
		if not it:
			frappe.throw(_("Unknown item {0}").format(x["item"]))
		rows.append({"item": x["item"], "item_name": it.item_name, "uom": it.stock_uom, "qty_requested": flt(x["qty"]), "qty_sent": flt(x["qty"])})
	sender = _can_act(staff, from_outlet) and _user_outlet() == from_outlet
	auto = sender or not _needs_approval()
	doc = frappe.get_doc({"doctype": "RPOS Stock Transfer", "kind": kind, "from_outlet": a.name, "to_outlet": b.name, "required_by": required_by or None,
						  "material_request": material_request, "requested_by": staff.name, "status": "Approved" if auto else "Requested",
						  "approved_by": staff.name if auto else None, "notes": notes, "items": rows}).insert(ignore_permissions=True)
	_audit("Stock Transfer", a.name, staff.name, reason=_(doc.status), details=f"{doc.name}: {a.outlet_name} -> {b.outlet_name}, {len(rows)} item(s)")
	for x in (a.name, b.name):
		_publish(x, "transfers", by=staff.name)
	return doc.name


@frappe.whitelist(methods=["POST"])
def decide_transfer(name, approve, note=None):
	staff = _staff(None, MANAGER)
	doc = frappe.get_doc("RPOS Stock Transfer", name, for_update=True)
	if not _can_act(staff, doc.from_outlet):
		frappe.throw(_("The sending outlet's manager decides"))
	new = "Approved" if cint(approve) else "Rejected"
	p = core.move_problem(doc.status, new)
	if p:
		frappe.throw(_(p))
	doc.update({"status": new, "approved_by": staff.name, "decision_note": note})
	doc.flags.ignore_permissions = True
	doc.save()
	_audit("Stock Transfer", doc.from_outlet, staff.name, reason=_(new), details=f"{doc.name} {note or ''}")
	for x in (doc.from_outlet, doc.to_outlet):
		_publish(x, "transfers", by=staff.name)
	return new


@frappe.whitelist(methods=["POST"])
def dispatch_transfer(name, lines=None):
	"""Sending outlet: send what is there (quantities may be cut). Stock goes from its warehouse to goods in transit."""
	staff = _staff(None, MANAGER)
	doc = frappe.get_doc("RPOS Stock Transfer", name, for_update=True)
	if not _can_act(staff, doc.from_outlet):
		frappe.throw(_("The sending outlet dispatches"))
	if doc.status == "Requested" and _needs_approval():
		frappe.throw(_("Approve the transfer first"))
	p = core.move_problem(doc.status, "Dispatched")
	if p:
		frappe.throw(_(p))
	sent = {cint(x.get("idx")): flt(x.get("qty_sent")) for x in frappe.parse_json(lines) or []}
	for it in doc.items:
		if it.idx in sent:
			it.qty_sent = max(0, sent[it.idx])
	a = frappe.get_doc("RPOS Outlet", doc.from_outlet)
	transit = _as_system(_transit, a)
	se = _as_system(_se, a.company, "Material Transfer", [(it.item, it.qty_sent) for it in doc.items], a.warehouse, transit,
					f"Stock transfer {doc.name} to {doc.to_outlet}", a.cost_center, to_transit=_is_transit(transit))
	if not se:
		frappe.throw(_("Nothing to send"))
	rates = {d.item_code: flt(d.valuation_rate or d.basic_rate) for d in se.items}
	total = 0
	for it in doc.items:
		it.rate = rates.get(it.item, 0)
		it.amount = flt(it.rate * it.qty_sent, 2)
		total += it.amount
	doc.update({"status": "Dispatched", "dispatched_by": staff.name, "dispatched_on": now_datetime(), "stock_entry_out": se.name, "transfer_value": total})
	if not doc.approved_by:
		doc.approved_by = staff.name
	doc.flags.ignore_permissions = True
	doc.save()
	_audit("Stock Transfer", doc.from_outlet, staff.name, amount=total, reason=_("Dispatched"), details=f"{doc.name}: {se.name}")
	for x in (doc.from_outlet, doc.to_outlet):
		_publish(x, "transfers", by=staff.name)
	return se.name


@frappe.whitelist(methods=["POST"])
def receive_transfer(name, lines=None, note=None):
	"""Receiving outlet counts what arrived. Short or damaged quantities are written off from transit, with a note."""
	staff = _staff(None, MANAGER)
	doc = frappe.get_doc("RPOS Stock Transfer", name, for_update=True)
	if not _can_act(staff, doc.to_outlet):
		frappe.throw(_("The receiving outlet confirms receipt"))
	p = core.move_problem(doc.status, "Received")
	if p:
		frappe.throw(_(p))
	got = {cint(x.get("idx")): x for x in frappe.parse_json(lines) or []}
	src = [dict(it.as_dict(), qty_received=(got.get(it.idx) or {}).get("qty_received"), note=(got.get(it.idx) or {}).get("note") or it.note) for it in doc.items]
	try:
		r = core.receive(src)
	except ValueError as e:
		frappe.throw(_(str(e)))
	if r["status"] == "Received with Variance" and not (note or "").strip():
		frappe.throw(_("Say why some stock is short or damaged"))
	a, b = frappe.get_doc("RPOS Outlet", doc.from_outlet), frappe.get_doc("RPOS Outlet", doc.to_outlet)
	transit = _as_system(_transit, a)
	sent = _sent_rows(doc.stock_entry_out, doc.items)
	if sent:  # take it from where it was sent to, even if the outlet's transit warehouse was changed since
		transit = frappe.db.get_value("Stock Entry Detail", {"parent": doc.stock_entry_out}, "t_warehouse")
	se_in = _as_system(_se, b.company, "Material Transfer",
					   [(x["item"], x["qty_received"], sent.get(it.idx)) for it, x in zip(doc.items, r["lines"])], transit, b.warehouse,
					   f"Stock transfer {doc.name} from {doc.from_outlet}", b.cost_center, sent_by=doc.stock_entry_out if sent else None)
	se_loss = None
	if r["variance_value"] > 0 or any(x["variance_qty"] > 0 for x in r["lines"]):
		se_loss = _as_system(_se, a.company, "Material Issue", [(x["item"], x["variance_qty"]) for x in r["lines"]], transit, None,
							 f"Transfer {doc.name} short / damaged: {note}", a.cost_center)
	if sent and se_loss:
		_close_transit(doc.stock_entry_out)
	for it, x in zip(doc.items, r["lines"]):
		it.qty_received, it.variance_qty, it.note = x["qty_received"], x["variance_qty"], x.get("note")
	doc.update({"status": r["status"], "received_by": staff.name, "received_on": now_datetime(), "stock_entry_in": se_in.name if se_in else None,
				"stock_entry_loss": se_loss.name if se_loss else None, "variance_value": r["variance_value"],
				"decision_note": ((doc.decision_note or "") + ("\n" + note if note else "")).strip() or None})
	doc.flags.ignore_permissions = True
	doc.save()
	# lots with expiry for what came in (inventory.py), so FEFO and expiry checks cover transferred stock
	try:
		from restaurant_pos import inventory

		for x in r["lines"]:
			if flt(x["qty_received"]) > 0 and frappe.db.exists("RPOS Raw Material", x["item"]):
				inventory.add_lot(b, x["item"], x["qty_received"], nowdate(), source="Manual", stock_entry=se_in.name if se_in else None)
	except Exception:
		frappe.log_error(title=f"Restaurant POS: lots for transfer {doc.name}")
	_audit("Stock Transfer", doc.to_outlet, staff.name, amount=r["transfer_value"], reason=_(r["status"]), details=f"{doc.name}: {se_in.name if se_in else '-'}")
	if se_loss:
		_audit("Transfer Variance", doc.to_outlet, staff.name, amount=r["variance_value"], reason=(note or "")[:140], details=f"{doc.name}: {se_loss.name}")
	if doc.material_request:
		frappe.db.set_value("RPOS Material Request", doc.material_request, "status", "Received")
	for x in (doc.from_outlet, doc.to_outlet):
		_publish(x, "transfers", by=staff.name)
	return r["status"]


@frappe.whitelist(methods=["POST"])
def cancel_transfer(name, reason=None):
	staff = _staff(None, MANAGER)
	doc = frappe.get_doc("RPOS Stock Transfer", name, for_update=True)
	if not (_can_act(staff, doc.from_outlet) or _can_act(staff, doc.to_outlet)):
		frappe.throw(_("Not your transfer"))
	p = core.move_problem(doc.status, "Cancelled")
	if p:
		frappe.throw(_(p) + _(" (a dispatched transfer is received, short quantities as variance)"))
	doc.db_set({"status": "Cancelled", "decision_note": reason})
	_audit("Stock Transfer", doc.from_outlet, staff.name, reason=_("Cancelled"), details=f"{doc.name} {reason or ''}")
	return True


@frappe.whitelist()
def item_stock(outlet, txt=None):
	"""Items with stock at an outlet's warehouse, for the transfer form."""
	_staff(None, MANAGER)
	wh = frappe.db.get_value("RPOS Outlet", outlet, "warehouse")
	cond = "and (b.item_code like %(t)s or i.item_name like %(t)s)" if txt else ""
	return frappe.db.sql(f"""select b.item_code item, i.item_name, i.stock_uom uom, b.actual_qty qty, b.valuation_rate rate
		from `tabBin` b join `tabItem` i on i.name=b.item_code where b.warehouse=%(w)s and b.actual_qty > 0 {cond}
		order by i.item_name limit 300""", {"w": wh, "t": f"%{txt}%"}, as_dict=True)


# =========================================================================== central procurement
@frappe.whitelist()
def central_demand():
	"""Admin: approved, not yet ordered material requests of every outlet of the company, per item and supplier."""
	staff = _staff(None, ADMIN)
	o = _outlet()
	rows = frappe.db.sql("""select m.name material_request, m.outlet, m.required_by, m.priority, i.item, i.item_name, i.uom,
		coalesce(nullif(i.approved_qty, 0), i.qty) qty, r.default_supplier supplier, r.last_rate rate
		from `tabRPOS Material Request` m join `tabRPOS Material Request Item` i on i.parent=m.name
		join `tabRPOS Outlet` ot on ot.name=m.outlet
		left join `tabRPOS Raw Material` r on r.name=i.item
		where m.status='Approved' and ot.company=%s order by m.required_by""", o.company, as_dict=True)
	outs = dict(frappe.get_all("RPOS Outlet", fields=["name", "outlet_name"], as_list=True))
	reqs = {}
	for r in rows:
		q = reqs.setdefault(r.material_request, {"name": r.material_request, "outlet": r.outlet, "outlet_name": outs.get(r.outlet), "required_by": r.required_by,
												 "priority": r.priority, "suppliers": set(), "lines": 0, "value": 0.0})
		q["suppliers"].add(r.supplier or "")
		q["lines"] += 1
		q["value"] += flt(r.qty) * flt(r.rate)
	for q in reqs.values():
		q["suppliers"] = sorted(s for s in q["suppliers"] if s)
	kitchens = frappe.get_all("RPOS Outlet", filters={"is_central_kitchen": 1, "disabled": 0, "company": o.company}, fields=["name", "outlet_name"]) \
		if frappe.get_meta("RPOS Outlet").has_field("is_central_kitchen") else []
	return {"items": core.demand(rows), "requests": list(reqs.values()), "outlet_names": outs, "kitchens": kitchens, "by": staff.name}


@frappe.whitelist(methods=["POST"])
def central_order(orders):
	"""orders [{material_request, supplier}]: one purchase order per request, delivered to its outlet."""
	_staff(None, ADMIN)
	from restaurant_pos import purchasing

	done, failed = [], []
	for x in frappe.parse_json(orders) or []:
		mr = frappe.get_doc("RPOS Material Request", x["material_request"])
		frappe.db.savepoint("rpos_central")
		try:
			items = [{"item": i.item, "qty": flt(i.approved_qty) or flt(i.qty), "rate": i.rate, "uom": i.uom} for i in mr.items]
			r = purchasing.create_purchase(x["supplier"], frappe.as_json(items), material_request=mr.name)
			done.append({"material_request": mr.name, "purchase": r.get("name")})
		except Exception as e:
			frappe.db.rollback(save_point="rpos_central")
			frappe.clear_last_message()
			failed.append({"material_request": mr.name, "error": frappe.utils.strip_html(str(e))[:300]})
	return {"done": done, "failed": failed}


@frappe.whitelist(methods=["POST"])
def central_rfq(items, title=None, due_date=None):
	"""One request for quotation with the combined quantities of every outlet."""
	_staff(None, ADMIN)
	from restaurant_pos import procurement

	return procurement.create_rfq(items, title=title or _("Central buying {0}").format(nowdate()), due_date=due_date)


@frappe.whitelist(methods=["POST"])
def supply_from_kitchen(material_request, kitchen):
	"""The central kitchen supplies an approved request instead of a supplier."""
	staff = _staff(None, ADMIN)
	mr = frappe.get_doc("RPOS Material Request", material_request, for_update=True)
	if mr.status != "Approved":
		frappe.throw(_("Only an approved request can be supplied"))
	items = [{"item": i.item, "qty": flt(i.approved_qty) or flt(i.qty)} for i in mr.items]
	name = create_transfer(kitchen, mr.outlet, frappe.as_json(items), kind="Central kitchen supply", material_request=mr.name,
						   required_by=mr.required_by, notes=_("For request {0}").format(mr.name))
	frappe.db.set_value("RPOS Stock Transfer", name, {"status": "Approved", "approved_by": staff.name})
	mr.db_set({"status": "Ordered", "decision_note": f"{mr.decision_note or ''} {_('Supplied by the central kitchen')}: {name}".strip()})
	return name


# =========================================================================== master-data audit
AUDITED = ("RPOS Menu Item", "RPOS Menu Category", "RPOS Modifier Group", "RPOS Outlet", "RPOS Staff", "RPOS Settings", "RPOS Table", "RPOS Floor",
		   "RPOS Kitchen Station", "RPOS Discount Reason", "RPOS Coupon", "RPOS Delivery Zone", "RPOS Approval Rule", "RPOS Raw Material",
		   "RPOS Checklist Template", "RPOS Brand", "RPOS Region", "RPOS Area Zone", "Item Price", "Supplier", "Mode of Payment")
IGNORE = {"pin", "password", "deliverect_client_secret", "deliverect_webhook_secret", "grubtech_api_key", "grubtech_menu_api_key", "grubtech_webhook_key",
		  "last_rate", "available"}  # secrets never logged; live 86 toggles are logged by the POS itself


def _plain(doc):
	d = doc.as_dict(no_default_fields=False, convert_dates_to_str=True)
	for k, v in list(d.items()):
		if isinstance(v, list):
			d[k] = [{x: y for x, y in (r if isinstance(r, dict) else r.as_dict()).items()} for r in v]
	return d


def audit_change(doc, method=None):
	"""doc_events on_update / on_trash / after_insert for AUDITED doctypes."""
	try:
		if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_import:
			return
		if not _log_type_ready("Master Data Change"):
			return
		flag = frappe.db.get_single_value("RPOS Settings", "audit_master_data") if frappe.get_meta("RPOS Settings").has_field("audit_master_data") else 1
		if not cint(1 if flag is None else flag):
			return
		if method == "on_trash":
			changes = [("deleted", doc.name, "")]
		else:
			before = doc.get_doc_before_save()
			changes = core.diff(_plain(before) if before else None, _plain(doc), IGNORE)
		if not changes:
			return
		staff = frappe.db.get_value("RPOS Staff", {"user": frappe.session.user}, "name")
		outlet = doc.get("outlet") if doc.doctype != "RPOS Outlet" else doc.name
		frappe.get_doc({"doctype": "RPOS Audit Log", "log_type": "Master Data Change", "outlet": outlet or _user_outlet(), "staff": staff,
						"reason": f"{doc.doctype}: {doc.name}"[:140],
						"details": f"{frappe.session.user} · " + core.diff_text(changes)}).insert(ignore_permissions=True)
	except Exception:
		frappe.log_error(title=f"Restaurant POS: audit of {doc.doctype} {doc.name}")


@frappe.whitelist()
def master_changes(doctype=None, limit=200):
	_staff(None, ADMIN)
	f = {"log_type": "Master Data Change"}
	if doctype:
		f["reason"] = ["like", f"{doctype}:%"]
	return frappe.get_all("RPOS Audit Log", filters=f, fields=["name", "creation", "outlet", "staff", "reason", "details"], order_by="creation desc",
						  limit=min(cint(limit) or 200, 1000))


def outlets_in(kind, key, outlets):
	"""reports_ops._outlets: the outlets of a brand / region / zone among `outlets` (names)."""
	field = {"brand": "brand", "region": "region", "zone": "area_zone"}.get(kind)
	if not field or not frappe.get_meta("RPOS Outlet").has_field(field):
		return []
	return frappe.get_all("RPOS Outlet", filters={"name": ["in", list(outlets) or [""]], field: key}, pluck="name")

