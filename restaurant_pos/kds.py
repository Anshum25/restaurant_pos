"""Kitchen display (item level, rush), customer token display and printer routing (blueprint 3.3 / 3.4).
Rules: kds_core.py. Screens: rpos_kds.js (kitchen screen additions, Masters > Printers), www/token (customer display).

Item status  On the kitchen screen each dish is tapped Preparing / Ready; the ticket follows its dishes and the order
             line its slowest dish (a combo's dishes may be on several stations). Ticket-level buttons still work and
             move every dish.
Rush         A cashier / manager marks an order Rush with a reason: its open tickets and later rounds go to the top of
             the kitchen screen and print "RUSH" (audit: Rush Order).
Tokens       Takeaway and pickup orders (or all orders) get a daily token number on their first ticket. The customer
             display (/token?o=..&k=.., signed per outlet) shows Preparing and Ready tokens, chimes on a new ready one
             and drops a token once collected (served) or after the set minutes.
Printing     Printers per outlet (browser dialog, network ESC/POS reached from the server, or the till's local printer
             through QZ Tray) and routes: KOT by station / order type, Bill, Receipt, Token. Network jobs are logged as
             RPOS Print Job and retried; a failure tells the till, which falls back to the browser dialog.
"""

import hashlib
import hmac
import socket

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_to_date, cint, flt, get_url, getdate, now_datetime, nowdate

from restaurant_pos import kds_core as core
from restaurant_pos.api import CASHIER, KITCHEN, MANAGER, WAITER, _log, _log_type_ready, _outlet, _publish, _settings, _staff


def item_ready():
	return frappe.get_meta("RPOS KOT Item").has_field("item_status")


def schema_ready():
	return item_ready() and frappe.db.table_exists("RPOS Printer")


def _audit(kind, outlet, staff, **kw):
	if _log_type_ready(kind):
		_log(kind, outlet, staff, **kw)


# =========================================================================== item-level status
def _sync_order(kot_doc):
	"""Order lines follow their slowest dish across every ticket."""
	ids = {i.order_item for i in kot_doc.items if i.order_item}
	if not ids:
		return None
	rows = frappe.get_all("RPOS KOT Item", filters={"order_item": ["in", list(ids)], "parenttype": "RPOS KOT"},
						  fields=["order_item", "item_status", "voided"])
	by = {}
	for r in rows:
		by.setdefault(r.order_item, []).append("Cancelled" if r.voided else (r.item_status or "Queued"))
	order = frappe.get_doc("RPOS Order", kot_doc.order, for_update=True)
	for r in order.items:
		if r.name in by and r.kot_status != "Pending":
			s = core.line_status(by[r.name])
			if s:
				r.kot_status = s
	order.version = cint(order.version) + 1
	order.save(ignore_permissions=True)
	return order


@frappe.whitelist(methods=["POST"])
def set_item_status(kot, row, status):
	"""Kitchen: one dish Preparing / Ready (floor staff: Served)."""
	_staff(None, KITCHEN if status != "Served" else KITCHEN + WAITER)
	if not item_ready():
		frappe.throw(_("Run bench migrate to finish installing item-level kitchen status"))
	k = frappe.get_doc("RPOS KOT", kot, for_update=True)
	if k.status in ("Cancelled", "Held"):
		frappe.throw(_("This ticket is {0}").format(_(k.status)))
	it = next((i for i in k.items if i.name == row), None)
	if not it or it.voided:
		frappe.throw(_("Dish not found"))
	p = core.item_move_problem(it.item_status or "Queued", status)
	if p:
		frappe.throw(_(p))
	now = now_datetime()
	it.item_status = status
	if status == "Preparing" and not it.started_at:
		it.started_at = now
	if status == "Ready":
		it.ready_at = now
		it.started_at = it.started_at or now
	before = k.status
	k.status = core.ticket_status([i.as_dict() for i in k.items])
	if k.status == "Ready" and before != "Ready":
		k.ready_time = now
	k.save(ignore_permissions=True)
	order = _sync_order(k)
	_publish(k.outlet, "kot", kots=[k.name], status=k.status, table=k.table_name, order=k.order, item=it.item_name, item_status=status)
	if order is not None and order.get("external_order_id") and k.status != before:
		_channel_status(order)
	return {"kot_status": k.status, "item_status": status}


def _channel_status(order):
	from restaurant_pos import channels

	live = frappe.get_all("RPOS KOT", filters={"order": order.name, "status": ["!=", "Cancelled"]}, pluck="status")
	if live and all(s == "Served" for s in live):
		channels.emit(order.name, channels.FINALIZED)
	elif live and all(s in ("Ready", "Served") for s in live):
		channels.emit(order.name, channels.READY)


def on_ticket_status(k, status):
	"""api.set_kot_status: a ticket-level move takes every live dish with it."""
	if not item_ready():
		return
	now = now_datetime()
	target = core.ITEM_OF.get(status)
	for it in k.items:
		if it.voided:
			it.item_status = "Cancelled"
			continue
		if target and core.RANK.get(target, 0) >= core.RANK.get(it.item_status or "Queued", 0) or status == "New":
			it.item_status = target
			if target == "Preparing" and not it.started_at:
				it.started_at = now
			if target == "Ready" and not it.ready_at:
				it.ready_at = now


# =========================================================================== rush
@frappe.whitelist(methods=["POST"])
def set_priority(order, rush, reason=None):
	staff = _staff(None, CASHIER)
	if not frappe.get_meta("RPOS Order").has_field("priority"):
		frappe.throw(_("Run bench migrate to finish installing rush orders"))
	if cint(rush) and not (reason or "").strip():
		frappe.throw(_("Say why this order is a rush"))
	o = frappe.get_doc("RPOS Order", order)
	frappe.db.set_value("RPOS Order", order, {"priority": "Rush" if cint(rush) else "Normal", "priority_reason": (reason or "").strip() or None})
	for k in frappe.get_all("RPOS KOT", filters={"order": order, "status": ["in", ["New", "Preparing", "Held"]]}, pluck="name"):
		frappe.db.set_value("RPOS KOT", k, {"priority": 1 if cint(rush) else 0, "priority_reason": (reason or "").strip() or None})
	_audit("Rush Order", o.outlet, staff.name, order=order, reason=(reason or _("Rush removed"))[:140])
	_publish(o.outlet, "kot", order=order, rush=cint(rush))
	return True


# =========================================================================== tokens
def on_kots_made(order, names):
	"""api._make_kots: copy the order's rush flag and token onto new tickets; give the order a token if it needs one."""
	if not names or not frappe.get_meta("RPOS KOT").has_field("token_no"):
		return
	s = _settings()
	tok = cint(order.get("token_no")) if str(order.get("token_date") or "") == nowdate() else 0
	if not tok and cint(s.get("token_display")) and core.needs_token(order.order_type, bool(order.table), s.get("token_scope") or ""):
		frappe.db.sql("select name from `tabRPOS Outlet` where name=%s for update", order.outlet)  # one counter per outlet
		last = frappe.db.sql("""select token_no, token_date from `tabRPOS Order` where outlet=%s and token_date=%s
			order by token_no desc limit 1""", (order.outlet, nowdate()), as_dict=True)
		tok = core.next_token(last[0].token_no if last else 0, getdate(last[0].token_date) if last else None, getdate(nowdate()))
		order.token_no, order.token_date = tok, nowdate()
	rush = 1 if order.get("priority") == "Rush" else 0
	for n in names:
		frappe.db.set_value("RPOS KOT", n, {"token_no": tok or None, "priority": rush, "priority_reason": order.get("priority_reason") if rush else None},
							update_modified=False)


def _sig(outlet):
	key = frappe.local.conf.get("encryption_key") or frappe.local.site
	return hmac.new(key.encode(), f"rpos-token:{outlet}".encode(), hashlib.sha256).hexdigest()[:24]


@frappe.whitelist()
def token_link():
	_staff(None, MANAGER)
	o = _outlet()
	return get_url(f"/token?o={o.name}&k={_sig(o.name)}")


@frappe.whitelist(allow_guest=True)
@rate_limit(limit=120, seconds=60)
def token_board(o, k):
	"""Customer display data (no login): tokens preparing and ready for one outlet."""
	if not o or not hmac.compare_digest(str(k or ""), _sig(o)):
		frappe.throw(_("This display link is not valid"), frappe.PermissionError)
	if not frappe.get_meta("RPOS Order").has_field("token_no"):
		return {"preparing": [], "ready": []}
	show = cint(frappe.db.get_single_value("RPOS Settings", "token_show_minutes") or 10)
	orders = frappe.get_all("RPOS Order", filters={"outlet": o, "token_date": nowdate(), "token_no": [">", 0], "status": ["!=", "Cancelled"]},
							fields=["name", "token_no", "collected_at", "modified"], order_by="token_no asc", limit=300)
	kots = {}
	for r in frappe.get_all("RPOS KOT", filters={"order": ["in", [x.name for x in orders] or [""]]}, fields=["order", "status", "ready_time", "modified"]):
		kots.setdefault(r.order, []).append(r)
	cutoff = add_to_date(now_datetime(), minutes=-show)
	prep, ready = [], []
	for x in orders:
		ks = kots.get(x.name) or []
		st = core.token_state([r.status for r in ks], bool(x.collected_at))
		if st == "Preparing":
			prep.append(x.token_no)
		elif st == "Ready":
			t = max((r.ready_time or r.modified for r in ks), default=x.modified)
			if t >= cutoff:
				ready.append({"token": x.token_no, "since": str(t)})
	outlet = frappe.db.get_value("RPOS Outlet", o, ["outlet_name", "outlet_name_ar"], as_dict=True) or {}
	return {"outlet": outlet.get("outlet_name"), "outlet_ar": outlet.get("outlet_name_ar"), "preparing": prep, "ready": ready, "server_time": str(now_datetime())}


@frappe.whitelist(methods=["POST"])
def collect_token(order):
	"""Counter: the guest took the order: off the display."""
	staff = _staff(None, WAITER)
	o = frappe.get_doc("RPOS Order", order)
	frappe.db.set_value("RPOS Order", order, "collected_at", now_datetime())
	_audit("Token Collected", o.outlet, staff.name, order=order, reason=str(o.get("token_no") or ""))
	_publish(o.outlet, "kot", order=order, collected=1)
	return True


# =========================================================================== printers
@frappe.whitelist()
def printers():
	_staff(None, WAITER)
	if not frappe.db.table_exists("RPOS Printer"):
		return {"ready": False}
	o = _outlet()
	return {"ready": True,
			"printers": frappe.get_all("RPOS Printer", filters={"outlet": o.name}, fields=["name", "printer_name", "enabled", "connection", "host", "port",
										"qz_printer_name", "chars_per_line", "cut_paper", "open_drawer", "last_status", "last_error", "last_printed"], order_by="printer_name"),
			"routes": frappe.get_all("RPOS Printer Route", filters={"outlet": o.name}, fields=["name", "document", "station", "order_type", "printer", "copies", "enabled"]),
			"stations": frappe.get_all("RPOS Kitchen Station", fields=["name", "station_name"], order_by="station_name")}


@frappe.whitelist(methods=["POST"])
def save_printer(data):
	_staff(None, MANAGER)
	d = frappe.parse_json(data)
	doc = frappe.get_doc("RPOS Printer", d["name"]) if d.get("name") else frappe.new_doc("RPOS Printer")
	doc.update({k: d.get(k) for k in ("printer_name", "enabled", "connection", "host", "port", "qz_printer_name", "chars_per_line", "cut_paper", "open_drawer") if k in d})
	doc.outlet = doc.outlet or _outlet().name
	if doc.connection == "Network (ESC/POS)" and not (doc.host or "").strip():
		frappe.throw(_("Enter the printer's IP address"))
	doc.flags.ignore_permissions = True
	doc.save()
	return doc.name


@frappe.whitelist(methods=["POST"])
def save_route(data):
	_staff(None, MANAGER)
	d = frappe.parse_json(data)
	doc = frappe.get_doc("RPOS Printer Route", d["name"]) if d.get("name") else frappe.new_doc("RPOS Printer Route")
	doc.update({k: d.get(k) or None for k in ("document", "station", "order_type", "printer")})
	doc.copies, doc.enabled = cint(d.get("copies") or 1), cint(d.get("enabled", 1))
	doc.outlet = doc.outlet or _outlet().name
	doc.flags.ignore_permissions = True
	doc.save()
	return doc.name


@frappe.whitelist(methods=["POST"])
def delete_route(name):
	_staff(None, MANAGER)
	frappe.delete_doc("RPOS Printer Route", name, ignore_permissions=True)
	return True


@frappe.whitelist()
def plan(document, station=None, order_type=None):
	"""Where a document prints: [{printer, connection, copies, qz_printer_name}]; empty = the browser dialog as before."""
	_staff(None, WAITER)
	if not frappe.db.table_exists("RPOS Printer Route"):
		return []
	o = _outlet()
	routes = frappe.get_all("RPOS Printer Route", filters={"outlet": o.name}, fields=["document", "station", "order_type", "printer", "copies", "enabled"])
	out = []
	for p, copies in core.routes_for(document, station, order_type, routes):
		pr = frappe.db.get_value("RPOS Printer", p, ["name", "printer_name", "connection", "qz_printer_name", "enabled"], as_dict=True)
		if pr and pr.enabled:
			out.append(dict(pr, copies=copies))
	return out


def _send(pr, data):
	with socket.create_connection((pr.host.strip(), cint(pr.port) or 9100), timeout=6) as s:
		s.sendall(data)


def _payload(pr, document, name, reprint):
	width = cint(pr.chars_per_line) or 48
	if document == "KOT":
		k = frappe.get_doc("RPOS KOT", name).as_dict()
		k["created"] = str(k.get("creation"))
		return core.kot_escpos(k, width, bool(reprint), bool(cint(pr.cut_paper)))
	if document in ("Bill", "Receipt"):
		b = frappe.get_doc("RPOS Bill", name)
		o = frappe.get_cached_doc("RPOS Outlet", b.outlet)
		r = {"title": "RECEIPT" if b.status == "Paid" else "BILL (NOT PAID)", "outlet": o.outlet_name, "vat_number": o.vat_number, "name": b.name,
			 "date": f"{b.posting_date} {str(b.posting_time or '')[:5]}", "table": b.get("table_name"),
			 "token_no": frappe.db.get_value("RPOS Order", b.order, "token_no") if frappe.get_meta("RPOS Order").has_field("token_no") else None,
			 "items": [{"qty": i.qty, "item_name": i.item_name, "amount": i.amount} for i in b.items],
			 "lines": [(_("Discount"), -flt(b.discount_amount))] * bool(flt(b.discount_amount)) + [(_("VAT"), b.tax_amount)],
			 "total": b.payable_amount, "payments": [(p.mode_of_payment, p.amount) for p in b.get("payments") or []], "footer": o.bill_footer}
		return core.receipt_escpos(r, width, bool(cint(pr.cut_paper)), bool(cint(pr.open_drawer)) and document == "Receipt")
	frappe.throw(_("Unknown document"))


def run_job(job):
	j = frappe.get_doc("RPOS Print Job", job)
	pr = frappe.get_doc("RPOS Printer", j.printer)
	j.attempts = cint(j.attempts) + 1
	try:
		_send(pr, _payload(pr, j.document_type, j.document_name, j.reprint))
		j.status, j.printed_on, j.error = "Printed", now_datetime(), None
		pr.db_set({"last_status": "OK", "last_error": None, "last_printed": now_datetime()}, update_modified=False)
	except Exception as e:
		j.status, j.error = "Failed", str(e)[:500]
		pr.db_set({"last_status": "Failed", "last_error": str(e)[:500]}, update_modified=False)
	j.save(ignore_permissions=True)
	return j


@frappe.whitelist(methods=["POST"])
def print_network(document, name, printer, copies=1, reprint=0):
	"""Send to a network printer now (synchronously, so the till knows); a failure is logged and the till falls back."""
	staff = _staff(None, WAITER)
	o = _outlet()
	results = []
	for _n in range(max(1, min(cint(copies), 5))):
		j = frappe.get_doc({"doctype": "RPOS Print Job", "outlet": o.name, "printer": printer, "document_type": document, "document_name": name,
							"status": "Queued", "reprint": cint(reprint), "requested_by": staff.name}).insert(ignore_permissions=True)
		j = run_job(j.name)
		results.append(j.status)
		if j.status == "Failed":
			_audit("Print Failed", o.name, staff.name, details=f"{document} {name} on {printer}: {j.error}"[:500])
			break
	if document == "KOT" and "Printed" in results:
		frappe.db.set_value("RPOS KOT", name, "printed_count", cint(frappe.db.get_value("RPOS KOT", name, "printed_count")) + 1)
		if cint(reprint):
			_log("KOT Reprint", o.name, staff.name, details=name)
	return {"ok": results and all(r == "Printed" for r in results), "error": None if all(r == "Printed" for r in results) else _("Printer did not answer")}


@frappe.whitelist(methods=["POST"])
def test_printer(name):
	_staff(None, MANAGER)
	pr = frappe.get_doc("RPOS Printer", name)
	if pr.connection != "Network (ESC/POS)":
		return {"ok": None, "message": _("Only network printers are tested from the server; print a ticket for the others")}
	data = core.INIT + core.CENTER + core._t(f"Restaurant POS test\n{pr.printer_name}\n{now_datetime()}\n\n\n") + (core.CUT if cint(pr.cut_paper) else b"")
	try:
		_send(pr, data)
		pr.db_set({"last_status": "OK", "last_error": None, "last_printed": now_datetime()}, update_modified=False)
		return {"ok": True}
	except Exception as e:
		pr.db_set({"last_status": "Failed", "last_error": str(e)[:500]}, update_modified=False)
		return {"ok": False, "message": str(e)[:300]}
