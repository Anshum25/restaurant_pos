"""Offline billing and sync (blueprint 3.3 / 10). Rules: offline_core.py; the till side: public/js/rpos_offline.js.

The till keeps the tickets it sold while offline and sends them here when the connection is back. Each ticket
is replayed through the same steps as an online sale (api.save_order -> kitchen ticket -> api.make_bill ->
api._settle), so invoice, VAT, stock and accounting are made exactly as usual. A ticket is stored once, by the
id the till gave it, so sending it twice (a dropped reply, two tabs) never bills twice."""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from restaurant_pos import offline_core as core
from restaurant_pos.api import (
	ACTIVE_ORDER,
	CASHIER,
	MANAGER,
	WAITER,
	_json,
	_log,
	_outlet,
	_settings,
	_staff,
)

DT = "RPOS Offline Ticket"


def schema_ready():
	return frappe.db.table_exists(DT)


def _log_safe(*args, **kwargs):
	try:
		_log(*args, **kwargs)
	except Exception:
		pass  # a site not migrated yet has no "Offline Sync" log type: the ticket itself is the record


@frappe.whitelist()
def config():
	"""What the till needs to bill offline: the switch, the payment modes it may take and the time limit."""
	_staff(None, WAITER)
	s = _settings()
	o = _outlet()
	modes = [{"mode": p.mode_of_payment, "is_cash": cint(p.is_cash), "is_credit": cint(p.is_credit),
			  "terminal_provider": p.get("terminal_provider") or ""} for p in o.payment_modes]
	return {
		"enabled": cint(s.get("offline_billing")) if s.meta.has_field("offline_billing") else 0,
		"modes": core.allowed_modes(modes, s.get("offline_pay_modes") or ""),
		"max_hours": cint(s.get("offline_max_hours")),
		"ready": schema_ready(),
	}


@frappe.whitelist()
def sync(token=None, tickets=None, device=None):
	"""Replay the tickets a till sold offline. Returns one result per ticket: {client_id, status, order, bill,
	sales_invoice, problem}. Tickets already received come back with their first result."""
	staff = _staff(token, WAITER)
	if not schema_ready():
		frappe.throw(_("Offline billing is not set up on the server yet (run bench migrate)."))
	out = []
	for t in core.replay_order(_json(tickets, [])):
		out.append(_sync_one(staff, frappe._dict(t), device))
	return out


def _result(row):
	return {"client_id": row.client_id, "status": row.status, "order": row.order, "bill": row.bill,
			"sales_invoice": row.sales_invoice, "problem": row.problem, "difference": flt(row.difference)}


def _sync_one(staff, t, device):
	cid = (t.client_id or "")[:140]
	done = frappe.db.get_value(DT, {"client_id": cid}, ["name", "client_id", "status", "order", "bill", "sales_invoice", "problem", "difference"], as_dict=True) if cid else None
	if done and done.status != "Failed":
		return _result(done)
	o = _outlet()
	rec = frappe.get_doc(DT, done.name) if done else frappe.new_doc(DT)
	lines = t.lines or []
	rec.update({
		"outlet": o.name, "client_id": cid or frappe.generate_hash(length=12), "offline_no": t.offline_no, "device": (device or t.device or "")[:60],
		"sold_at": core.parse_dt(t.sold_at), "synced_at": now_datetime(), "staff": t.staff if t.staff and frappe.db.exists("RPOS Staff", t.staff) else staff.name,
		"order_type": t.order_type, "table": t.table if t.table and frappe.db.exists("RPOS Table", t.table) else None,
		"offline_total": core.ticket_total(lines), "paid_amount": core.paid(t.payments),
		"payload": json.dumps(t, default=str, indent=1)[:100000],
	})
	problem = core.ticket_problem(t, now_datetime().replace(tzinfo=None))
	if problem:
		rec.update(status="Failed", problem=problem)
		rec.save(ignore_permissions=True)
		return _result(rec)

	frappe.db.savepoint("rpos_offline")
	frappe.flags.rpos_offline_replay = True
	try:
		res = _replay(staff, t, o)
		rec.update(res)
	except Exception as e:
		frappe.db.rollback(save_point="rpos_offline")
		frappe.clear_last_message()
		rec.update(status="Failed", problem=_("Could not replay: {0}").format(frappe.utils.strip_html(str(e)))[:1000])
	finally:
		frappe.flags.rpos_offline_replay = False
	rec.save(ignore_permissions=True)
	_log_safe("Offline Sync", o.name, staff.name, order=rec.order, bill=rec.bill, amount=rec.paid_amount or rec.offline_total,
			  reason=rec.status, details=f"{rec.offline_no or rec.client_id}: {rec.problem or 'ok'}")
	return _result(rec)


def _replay(staff, t, o):
	from restaurant_pos import api

	notes = []
	before, running = set(), None
	if t.order_type == "Dine-in":
		running = frappe.db.get_value("RPOS Order", {"table": t.table, "status": ["in", ACTIVE_ORDER]}, "name")
		if running:
			before = set(frappe.get_all("RPOS Order Item", filters={"parent": running}, pluck="name"))
			notes.append(_("The table had an order opened online too: the dishes were added to it."))
	lines = [{"menu_item": x.get("menu_item"), "qty": flt(x.get("qty")), "variant": x.get("variant") or None,
			  "modifiers": x.get("modifiers") or [], "notes": x.get("notes") or ""} for x in t.lines]
	draft = {"order_type": t.order_type, "table": t.table if t.order_type == "Dine-in" else None, "guests": cint(t.guests) or 1,
			 "customer": t.customer or None, "delivery_address": t.delivery_address or None}
	order = api.save_order(None, lines=lines, send_kot=1, draft=draft, guests=draft["guests"])
	name = order.get("name")
	if not name:
		frappe.throw(_("The order was not created"))
	# the kitchen cooked from the paper ticket printed offline: these tickets are history, not new work
	for k in order.get("new_kots") or []:
		api.set_kot_status(None, k.get("name"), "Served")
	doc = frappe.get_doc("RPOS Order", name)
	new_rows = [r.name for r in doc.items if r.name not in before and not r.voided]
	out = {"order": name, "status": "Synced"}
	if not t.payments:
		out["problem"] = "\n".join(notes) or None
		out["status"] = "Needs review" if notes else "Synced"
		return out

	_staff(None, CASHIER)  # taking money needs a cashier, as online
	taken = core.paid(t.payments)
	rows = json.dumps([{"row": r, "qty": flt(next(x.qty for x in doc.items if x.name == r))} for r in new_rows])
	_ensure_reason()
	bill = api.make_bill(None, name, rows=rows, apply_service_charge=0)
	tol = flt(_settings().get("offline_price_tolerance"))
	gross = sum(flt(i.get("amount")) for i in bill.get("items") or [])
	first = core.reconcile(flt(bill.get("payable_amount")), taken, tol)
	disc = 0.0
	for _i in range(3):  # a flat discount is taken before tax and rounding: converge on the money taken
		payable = flt(bill.get("payable_amount"))
		short = core.r2(payable - taken)
		if short <= 0.005:
			break
		disc = min(core.r2(disc + core.discount_for(short, gross, payable)), core.r2(gross))
		bill = api.make_bill(None, name, rows=rows, bill=bill.get("name"), discount_type="Amount", discount_value=disc,
							 discount_reason=core.DIFF_REASON, apply_service_charge=0)
	payable = flt(bill.get("payable_amount"))
	cash = {m.mode_of_payment for m in o.payment_modes if m.is_cash}
	pays = core.fit_payments(t.payments, payable, cash)
	if core.r2(sum(flt(p["amount"]) for p in pays) - payable) < -0.005:
		frappe.throw(_("Payment is short by {0} after the price difference").format(core.r2(payable - taken)))
	pays = [{"mode_of_payment": p.get("mode"), "amount": p["amount"], "approval_code": p.get("approval_code"),
			 "card_last4": p.get("card_last4"), "reference": p.get("reference") or t.offline_no} for p in pays]
	res = api._settle(staff, bill.get("name"), pays, idempotency_key=f"offline:{t.client_id}"[:140], require_shift=False)
	b = (res or {}).get("bill") or {}
	if first["why"]:
		notes.append(first["why"])
	out.update({
		"bill": bill.get("name"), "sales_invoice": b.get("sales_invoice"),
		"difference": core.r2(first["discount"] - first["extra"]), "problem": "\n".join(notes) or None,
		"status": "Needs review" if (first["review"] or running) else "Synced",
	})
	out["server_total"] = core.r2(taken + out["difference"])
	return out


def _ensure_reason():
	if frappe.db.table_exists("RPOS Discount Reason") and not frappe.db.exists("RPOS Discount Reason", core.DIFF_REASON):
		frappe.get_doc({"doctype": "RPOS Discount Reason", "reason": core.DIFF_REASON}).insert(ignore_permissions=True)


# ------------------------------------------------------------------------------------------- manager review
@frappe.whitelist()
def tickets(status=None, limit=200):
	_staff(None, MANAGER)
	if not schema_ready():
		return []
	f = {"outlet": _outlet().name}
	if status:
		f["status"] = status
	return frappe.get_all(DT, filters=f, fields=["name", "offline_no", "device", "status", "sold_at", "synced_at", "staff", "order_type",
												 "table", "offline_total", "paid_amount", "server_total", "difference", "order", "bill",
												 "sales_invoice", "problem", "resolution"],
						  order_by="sold_at desc", limit=cint(limit) or 200)


@frappe.whitelist()
def retry(name):
	"""Replay a failed ticket again (after the cause was fixed: a missing table, a shift, a disabled dish)."""
	staff = _staff(None, MANAGER)
	row = frappe.get_doc(DT, name)
	if row.status != "Failed":
		frappe.throw(_("Only a failed ticket can be sent again"))
	return _sync_one(staff, frappe._dict(json.loads(row.payload or "{}")), row.device)


@frappe.whitelist()
def resolve(name, resolution):
	"""A manager has looked at the ticket: note what was done (refund, cash counted, entered by hand)."""
	staff = _staff(None, MANAGER)
	if not (resolution or "").strip():
		frappe.throw(_("Write what was done"))
	row = frappe.get_doc(DT, name)
	row.update(status="Resolved", resolution=resolution.strip()[:1000], resolved_by=staff.name)
	row.save(ignore_permissions=True)
	_log_safe("Offline Resolved", row.outlet, staff.name, order=row.order, bill=row.bill, amount=row.difference,
			  reason=row.offline_no, details=row.resolution)
	return True


# ------------------------------------------------------------------------------------------- service worker
class ServiceWorkerRenderer:
	"""Serves /rpos-sw.js from the site root: a service worker covers only the paths under the folder it is
	served from, and /assets/... would not reach /app/rpos. The script is public/js/rpos_sw.js."""

	def __init__(self, path, http_status_code=None):
		self.path = (path or "").strip("/")

	def can_render(self):
		return self.path == "rpos-sw.js"

	def render(self):
		from werkzeug.wrappers import Response

		with open(frappe.get_app_path("restaurant_pos", "public", "js", "rpos_sw.js"), encoding="utf-8") as f:
			body = f.read()
		return Response(body, status=200, content_type="application/javascript; charset=utf-8",
						headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/app/"})
