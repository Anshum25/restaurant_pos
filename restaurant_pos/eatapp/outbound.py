"""Outbound: POS -> Eat App. Nothing here ever blocks or fails a POS action: each change is written to the Sync Log
(queue) inside the POS transaction and sent by a background job after commit. If Eat App is down the rows wait with
exponential backoff; the per-minute `drain` job sends them when it is back. After `max_attempts` a row is Dead and
the Admin is alerted.

Ticket statuses (Eat App 2-way POS sync guide): open, closed, cheque_dropped, voided.
"""

import hashlib
import json
from datetime import timedelta

import frappe
from frappe.utils import cint, flt, get_datetime, now_datetime

from restaurant_pos.eatapp import core
from restaurant_pos.eatapp.log import LOG, as_admin, enabled, mark, new_log, restaurant_for_outlet, status_rows

EVENTS = {"open": "open", "update": "open", "cheque_dropped": "cheque_dropped", "closed": "closed", "voided": "voided"}


def _iso(v):
	return get_datetime(v).strftime("%Y-%m-%dT%H:%M:%S") if v else None


# --------------------------------------------------------------------------- hooks called from restaurant_pos.api
def order_event(order_name, event):
	"""Queue a ticket push for an order (open / update / cheque_dropped / closed / voided)."""
	if not enabled() or frappe.flags.rpos_eatapp_mute:
		return
	o = frappe.get_doc("RPOS Order", order_name)
	s = frappe.get_cached_doc("RPOS Eat App Settings")
	if not o.get("eat_reservation_id") and not (cint(s.push_walk_ins) and o.order_type == "Dine-in"):
		return  # walk-ins stay local until Eat App confirms they are wanted (TODO(EATAPP-CONFIRM))
	if not (s.pos_api_base or "").strip():
		return  # POS Open API not configured yet: reservation status still syncs through Concierge
	ticket = build_ticket(o, EVENTS[event])
	digest = hashlib.sha1(json.dumps(ticket, sort_keys=True, default=str).encode()).hexdigest()[:12]
	_queue("ticket." + EVENTS[event], f"ticket:{o.name}:{digest}", {"kind": "ticket", "ticket": ticket},
		   entity_type="RPOS Order", entity_id=o.name, outlet=o.outlet, order=o.name, reservation=o.get("reservation"))
	frappe.db.set_value("RPOS Order", o.name, "eat_ticket_status", EVENTS[event], update_modified=False)


def order_closed(order_name):
	"""Bill fully paid: tell Eat App the ticket is closed (with spend) and finish the reservation."""
	if not enabled():
		return
	order_event(order_name, "closed")
	res = frappe.db.get_value("RPOS Order", order_name, "reservation")
	if res and frappe.db.get_value("RPOS Reservation", res, "status") not in ("Completed", "Cancelled", "No-show"):
		frappe.db.set_value("RPOS Reservation", res, "status", "Completed")
		if not (frappe.get_cached_doc("RPOS Eat App Settings").pos_api_base or "").strip():
			reservation_status(res, "Completed")  # no POS ticket sync: finish it through the Concierge API instead


def table_moved(order_name, old_tables, new_tables):
	"""POS-side move: send old and new table IDs in both id spaces (Eat App's and ours)."""
	if not enabled() or frappe.flags.rpos_eatapp_mute:
		return
	o = frappe.get_doc("RPOS Order", order_name)
	if not o.get("eat_reservation_id"):
		return
	eat = lambda names: [x for x in (frappe.db.get_value("RPOS Table", n, "eatapp_table_id") for n in names) if x]  # noqa: E731
	payload = {"kind": "move", "order_id": o.name, "reservation_id": o.eat_reservation_id,
			   "old_eat": eat(old_tables), "new_eat": eat(new_tables), "old_pos": list(old_tables), "new_pos": list(new_tables)}
	if (frappe.get_cached_doc("RPOS Eat App Settings").pos_api_base or "").strip():
		_queue("table.move", f"move:{o.name}:{','.join(old_tables)}>{','.join(new_tables)}:{o.version}", payload,
			   entity_type="RPOS Order", entity_id=o.name, outlet=o.outlet, order=o.name, reservation=o.get("reservation"))
	if o.get("reservation"):
		frappe.db.set_value("RPOS Reservation", o.reservation, "tables", ",".join(new_tables))


def reservation_status(res_name, pos_status, notes=None):
	"""Seat / cancel / no-show / complete from the POS -> PATCH the Eat App reservation."""
	if not enabled():
		return
	r = frappe.db.get_value("RPOS Reservation", res_name, ["eat_reservation_id", "eat_restaurant_id", "outlet"], as_dict=True)
	if not r or not r.eat_reservation_id:
		return
	eat_status = core.map_outbound(pos_status, status_rows())
	if not eat_status:
		frappe.log_error(title="Eat App: no status mapping", message=f"No Eat App status is mapped for POS status {pos_status}")
		return
	body = {"status": eat_status}
	if notes:
		body["notes"] = notes[:500]
	_queue("reservation." + eat_status, f"res:{r.eat_reservation_id}:{eat_status}",
		   {"kind": "patch", "restaurant_id": r.eat_restaurant_id or restaurant_for_outlet(r.outlet), "id": r.eat_reservation_id, "body": body},
		   entity_type="RPOS Reservation", entity_id=res_name, outlet=r.outlet, reservation=res_name)
	frappe.db.set_value("RPOS Reservation", res_name, {"sync_state": "Pending", "eat_status": eat_status}, update_modified=False)


# --------------------------------------------------------------------------- ticket body
def build_ticket(o, status):
	bills = frappe.get_all("RPOS Bill", filters={"order": o.name, "status": ["!=", "Cancelled"]},
						   fields=["net_total", "discount_amount", "tax_amount", "payable_amount", "paid_amount", "status", "modified"])
	items = [{"id": r.name, "name": r.item_name, "quantity": flt(r.qty), "price": flt(r.rate), "total": flt(r.amount),
			  "voided": bool(cint(r.get("voided")))} for r in o.items]
	subtotal = sum(i["total"] for i in items if not i["voided"])
	tax = sum(flt(b.tax_amount) for b in bills)
	discount = sum(flt(b.discount_amount) for b in bills)
	total = sum(flt(b.payable_amount) for b in bills) if bills else subtotal
	tables = [o.table] + [t for t in (o.merged_tables or "").split(",") if t] if o.table else []
	eat_tables = [x for x in (frappe.db.get_value("RPOS Table", t, "eatapp_table_id") for t in tables) if x]
	s = frappe.get_cached_doc("RPOS Eat App Settings")
	return {
		"order_id": o.name, "reservation_id": o.get("eat_reservation_id"), "pos_service_id": s.pos_service_id or None,
		"status": status, "table_name": frappe.db.get_value("RPOS Table", o.table, "table_name") if o.table else None,
		"table_ids": eat_tables, "service_table_ids": tables, "covers": cint(o.guests),
		"start_time": _iso(o.creation), "end_time": _iso(now_datetime()) if status in ("closed", "voided") else None,
		"subtotal": subtotal, "tax": tax, "discount": discount, "total_spend": 0 if status == "voided" else total,
		"paid": sum(flt(b.paid_amount) for b in bills if b.status == "Paid"),
		"currency": frappe.get_cached_value("Company", o.company, "default_currency") if o.company else "SAR",
		"updated_at": _iso(now_datetime()), "items": items,
	}


# --------------------------------------------------------------------------- queue
def _queue(event_type, key, payload, **fields):
	name = new_log("Outbound", event_type, key, payload=payload, **fields)
	if name:
		frappe.enqueue("restaurant_pos.eatapp.outbound.send_log", queue="short", enqueue_after_commit=True, log_name=name)
	return name


def send_log(log_name):
	"""Send one queued row. Safe to call twice (Done rows are skipped; Eat App gets our idempotent order_id)."""
	from restaurant_pos.eatapp.client import EatAppError, RateLimited
	from restaurant_pos.eatapp.provider import get_provider

	log = frappe.get_doc(LOG, log_name, for_update=True)
	if log.direction != "Outbound" or log.status in ("Done", "Dead", "Ignored", "Processing"):
		return log.status
	if log.order and frappe.db.exists(LOG, {"direction": "Outbound", "order": log.order, "status": ["in", ("Pending", "Failed")],
											"creation": ["<", log.creation], "name": ["!=", log.name]}):
		return "waiting for older update"  # keep ticket updates in order; drain() picks it up next minute
	frappe.db.set_value(LOG, log_name, "status", "Processing", update_modified=False)
	frappe.db.commit()
	p = json.loads(log.payload or "{}")
	try:
		prov = get_provider()
		if p.get("kind") == "ticket":
			method, endpoint = "POST", prov.s.pos_ticket_path
			resp = prov.push_ticket(p["ticket"])
		elif p.get("kind") == "move":
			method, endpoint = "POST", prov.s.pos_table_move_path
			resp = prov.move_table(p["order_id"], p["reservation_id"], p["old_eat"], p["new_eat"], p["old_pos"], p["new_pos"])
		elif p.get("kind") == "patch":
			method, endpoint = "PATCH", f"/concierge/v2/reservations/{p['id']}"
			resp = prov.update_reservation(p["restaurant_id"], p["id"], p["body"])
		else:
			mark(log_name, "Dead", error="unknown payload kind")
			frappe.db.commit()
			return "Dead"
	except RateLimited as e:
		frappe.db.set_value(LOG, log_name, {"status": "Pending", "next_retry_at": now_datetime() + timedelta(seconds=int(e.wait) + 1)})
		frappe.db.commit()
		return "rate limited"
	except EatAppError as e:
		st = mark(log_name, "Failed" if e.retryable else "Dead", error=str(e), response=e.body, http_status=e.http_status, retry=e.retryable)
		_after(log, ok=False)
		frappe.db.commit()
		return st
	except Exception as e:
		st = mark(log_name, "Failed", error=f"{type(e).__name__}: {e}", retry=True)
		frappe.log_error(title="Eat App: outbound send failed", message=frappe.get_traceback())
		frappe.db.commit()
		return st
	mark(log_name, "Done", response=resp, http_status=200, clear_payload=True, method=method, endpoint=(endpoint or "")[:140])
	_after(log, ok=True)
	frappe.db.commit()
	return "Done"


def _after(log, ok):
	if log.reservation and log.event_type.startswith("reservation."):
		frappe.db.set_value("RPOS Reservation", log.reservation, "sync_state", "Synced" if ok else "Error", update_modified=False)


def drain():
	"""Scheduler, every minute: (re)send due Pending / Failed rows, oldest first, inbound and outbound."""
	if not enabled():
		return
	now = now_datetime()
	rows = frappe.get_all(LOG, filters={"status": ["in", ("Pending", "Failed")], "creation": ["<", now - timedelta(seconds=20)]},
						  fields=["name", "direction", "next_retry_at"], order_by="creation asc", limit=40)
	from restaurant_pos.eatapp.inbound import process_log

	for r in rows:
		if r.next_retry_at and get_datetime(r.next_retry_at) > now:
			continue
		res = as_admin(process_log if r.direction == "Inbound" else send_log, r.name)
		if res == "rate limited":
			break
	# rows stuck in Processing (worker killed) go back to Pending after 10 minutes
	for name in frappe.get_all(LOG, filters={"status": "Processing", "modified": ["<", now - timedelta(minutes=10)]}, pluck="name"):
		frappe.db.set_value(LOG, name, "status", "Pending")
	frappe.db.commit()
