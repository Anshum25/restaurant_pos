"""Inbound: Eat App webhooks and the reconciliation poll.

Webhook: verify -> store the raw payload in an Inbound Sync Log (unique idempotency key = de-duplication) ->
answer 200 at once -> a background job routes it by data.type. Eat App owns reservation data; the POS owns tickets and
payments, so nothing here ever changes a Paid or Cancelled POS order.
"""

import json
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import add_days, cint, get_datetime, now_datetime, nowdate

from restaurant_pos.eatapp import core
from restaurant_pos.eatapp.log import as_admin, enabled, mark, new_log, outlet_for_restaurant, status_rows

ACTIVE_ORDER = ("Open", "On Hold", "Billed")
FINAL = ("Completed", "Cancelled", "No-show")


# --------------------------------------------------------------------------- webhook (called by Eat App)
@frappe.whitelist(allow_guest=True, methods=["POST"])
def webhook(**kwargs):
	from restaurant_pos.eatapp.provider import get_provider

	if not enabled():
		return _respond({"error": "Eat App integration is disabled"}, 503)
	raw = frappe.request.get_data() or b""
	prov = get_provider()
	ok, payload = prov.handle_webhook(raw, frappe.request.headers, frappe.request.args)
	if not ok:
		return _respond({"error": "Invalid signature" if payload == "signature" else "Invalid JSON"}, 401 if payload == "signature" else 400)
	data, meta = core.unwrap(payload)
	event_id = frappe.get_request_header(prov.s.event_id_header) if prov.s.event_id_header else None
	key = core.dedupe_key(data, meta, event_id)
	log = as_admin(new_log, "Inbound", meta.get("event") or core.entity_type(data) or "unknown", key,
				   entity_type=core.entity_type(data), entity_id=str(data.get("id") or ""), payload=payload)
	if not log:
		return _respond({"result": "duplicate"})
	frappe.db.set_single_value("RPOS Eat App Settings", "last_webhook_at", now_datetime(), update_modified=False)
	frappe.enqueue("restaurant_pos.eatapp.inbound.process_log", queue="short", enqueue_after_commit=True, log_name=log)
	frappe.db.commit()
	return _respond({"result": "accepted"})


def _respond(data, code=200):
	frappe.local.response.update(data)
	frappe.local.response["http_status_code"] = code


def process_log(log_name):
	"""Background job (also used by retries): route one stored inbound payload."""
	log = frappe.get_doc("RPOS Eat App Sync Log", log_name, for_update=True)
	if log.status in ("Done", "Ignored", "Dead") or log.direction != "Inbound":
		return log.status
	payload = json.loads(log.payload or "{}")
	try:
		result = as_admin(route, payload, log)
	except Exception as e:
		frappe.db.rollback()
		mark(log_name, "Failed", error=f"{type(e).__name__}: {e}"[:1000], retry=True)
		frappe.log_error(title="Eat App: inbound event failed", message=frappe.get_traceback())
		frappe.db.commit()
		return "Failed"
	extra = {k: log.get(k) for k in ("reservation", "outlet") if log.get(k)}
	mark(log_name, "Ignored" if result.startswith("ignored") else "Done", response={"result": result}, clear_payload=True, **extra)
	frappe.db.commit()
	return result


def route(payload, log=None):
	data, meta = core.unwrap(payload)
	kind = core.entity_type(data)
	if kind == "reservation":
		return upsert_reservation(data, meta, log)
	if kind == "guest":
		a = data.get("attributes") or data
		name = " ".join(filter(None, (a.get("first_name"), a.get("last_name")))) or a.get("name")
		c = upsert_customer(name, a.get("phone"), a.get("email"))
		return f"guest {c or 'skipped'}"
	return f"ignored type {kind or '?'}"


# --------------------------------------------------------------------------- reservations
def upsert_reservation(data, meta=None, log=None, source="webhook"):
	r = core.parse_reservation(data)
	if not r["id"]:
		return "ignored: no id"
	s = frappe.get_cached_doc("RPOS Eat App Settings")
	outlet = outlet_for_restaurant(r["restaurant_id"])
	name = frappe.db.get_value("RPOS Reservation", {"eat_reservation_id": r["id"]})
	if not outlet and name:
		outlet = frappe.db.get_value("RPOS Reservation", name, "outlet")
	if not outlet:
		return f"ignored: restaurant {r['restaurant_id'] or '?'} is not mapped to an outlet"
	doc = frappe.get_doc("RPOS Reservation", name, for_update=True) if name else frappe.new_doc("RPOS Reservation")
	remote_upd = core.parse_time(r["updated_at"])
	if name and not core.is_newer(remote_upd, doc.remote_updated_at and get_datetime(doc.remote_updated_at)):
		return "ignored: older than what we have"
	if log:
		log.reservation = name

	old_tables = _split(doc.tables)
	old_status = doc.status
	changes = core.parse_changes(meta)
	pos_status = core.map_inbound(r["status"], status_rows()) or doc.status or "Booked"

	doc.outlet = outlet
	doc.eat_reservation_id = r["id"]
	doc.eat_reservation_key = r["key"] or doc.eat_reservation_key
	doc.eat_restaurant_id = r["restaurant_id"] or doc.eat_restaurant_id
	doc.eat_status = r["status"] or doc.eat_status
	doc.status = pos_status
	doc.party_size = r["covers"] or doc.party_size or 1
	start = core.parse_local_time(r["start_time"])
	if start:
		doc.start_time = start
		doc.end_time = core.parse_local_time(r["end_time"]) or start + timedelta(minutes=r["duration"] or cint(s.default_duration) or 90)
	doc.channel = (str(r["source"]) if r["source"] else None) or doc.channel or "Eat App"
	if not cint(doc.pii_purged):
		doc.guest_name = (r["guest_name"] or doc.guest_name or _("Guest"))[:140]
		doc.phone = (r["phone"] or doc.phone or "")[:40] or None
		doc.email = (r["email"] or doc.email or "")[:140] or None
		doc.notes = (r["notes"] or doc.notes or "")[:2000] or None
		if (doc.phone or doc.email) and not doc.customer:
			doc.customer = upsert_customer(doc.guest_name, doc.phone, doc.email)
	if cint(s.deposits_enabled) and r["prepaid"] is not None:
		doc.prepaid_amount = r["prepaid"]  # TODO(EATAPP-CONFIRM) display only, never posted to ERPNext
	new_tables = tables_for(outlet, r["table_ids"], r["service_table_ids"])
	if r["table_ids"] or r["service_table_ids"]:
		doc.tables = ",".join(new_tables)
		doc.eat_table_ids = ",".join(r["table_ids"])
	doc.remote_updated_at = remote_upd or now_datetime()
	doc.sync_state = "Synced"
	doc.last_payload = core.dumps({"data": data, "meta": meta})
	doc.flags.ignore_permissions = True
	try:
		doc.save() if name else doc.insert()
	except frappe.DuplicateEntryError:
		frappe.clear_messages()
		return "ignored: parallel duplicate"
	if log:
		log.reservation = doc.name
		log.outlet = outlet

	result = [f"{'updated' if name else 'created'} {doc.name} ({pos_status})"]
	order_status = frappe.db.get_value("RPOS Order", doc.order, "status") if doc.order else None
	if pos_status == "Seated" and order_status not in ACTIVE_ORDER and order_status != "Paid" and cint(s.auto_open_ticket_on_seat):
		result.append(open_ticket(doc))
	elif order_status in ACTIVE_ORDER:
		moved = changes.get("table_ids") or changes.get("service_table_ids")
		target = new_tables[0] if new_tables else None
		current = frappe.db.get_value("RPOS Order", doc.order, "table")
		if target and (moved or set(new_tables) != set(old_tables)) and target != current:
			result.append(move_ticket(doc.order, target))
	if old_status != pos_status and pos_status in FINAL:
		_release_reserved(doc)
	from restaurant_pos.api import _publish

	_publish(outlet, "reservations", reservation=doc.name, status=pos_status)
	return "; ".join(result)


def tables_for(outlet, eat_ids, service_ids):
	"""Eat App table IDs -> RPOS Table names (Settings > table mapping). service_table_ids are already our IDs."""
	out = []
	for sid in service_ids or []:
		if frappe.db.exists("RPOS Table", {"name": sid, "outlet": outlet}):
			out.append(sid)
	for eid in eat_ids or []:
		t = frappe.db.get_value("RPOS Table", {"eatapp_table_id": eid, "outlet": outlet}, "name")
		if t and t not in out:
			out.append(t)
	return out


def open_ticket(res):
	"""Open a dine-in POS order on the first free mapped table and stamp the Eat App reservation on it."""
	from restaurant_pos.api import _log, _outlet, _publish

	tables = _split(res.tables)
	if not tables:
		_flag(res, _("Seated in Eat App but no POS table is mapped for its table(s). Map tables in Settings."))
		return "seated: no mapped table"
	free = None
	for t in tables:
		cur = frappe.db.get_value("RPOS Table", t, "current_order")
		if not cur or frappe.db.get_value("RPOS Order", cur, "status") not in ACTIVE_ORDER:
			free = t
			break
	if not free:
		_flag(res, _("Seated in Eat App but table {0} has a running order.").format(", ".join(tables)))
		return "seated: table busy"
	o = _outlet(res.outlet)
	t = frappe.get_doc("RPOS Table", free, for_update=True)
	order = frappe.get_doc({
		"doctype": "RPOS Order", "outlet": o.name, "company": o.company, "order_type": "Dine-in", "table": t.name,
		"guests": cint(res.party_size) or 1, "customer": res.customer or o.customer, "status": "Open",
		"posting_date": nowdate(), "version": 1, "eat_reservation_id": res.eat_reservation_id, "reservation": res.name,
		"channel_source": "Eat App", "channel_name": res.channel,
	}).insert(ignore_permissions=True)
	t.status, t.current_order = "Occupied", order.name
	t.save(ignore_permissions=True)
	frappe.db.set_value("RPOS Reservation", res.name, {"order": order.name, "seated_on": now_datetime(), "status": "Seated"})
	_log("Reservation", o.name, order=order.name, reason="Seated in Eat App", details=f"Eat App {res.eat_reservation_id} -> {t.name}")
	_publish(o.name, "tables")
	from restaurant_pos.eatapp import outbound

	outbound.order_event(order.name, "open")
	return f"ticket {order.name} on {t.name}"


def move_ticket(order_name, to_table):
	"""Table move made in Eat App: move the running POS order. Not echoed back to Eat App."""
	from restaurant_pos.api import _log, _publish

	doc = frappe.get_doc("RPOS Order", order_name, for_update=True)
	if doc.status not in ACTIVE_ORDER:
		return "move skipped: ticket closed"
	t = frappe.get_doc("RPOS Table", to_table, for_update=True)
	if t.current_order and t.current_order != doc.name and frappe.db.get_value("RPOS Order", t.current_order, "status") in ACTIVE_ORDER:
		frappe.log_error(title="Eat App: table move blocked", message=f"{order_name} -> {to_table} is occupied")
		return f"move blocked: {to_table} occupied"
	old = doc.table
	for name in frappe.get_all("RPOS Table", filters={"current_order": doc.name}, pluck="name"):
		frappe.db.set_value("RPOS Table", name, {"status": "Available", "current_order": None})
	t.status, t.current_order = "Occupied", doc.name
	t.save(ignore_permissions=True)
	doc.table = t.name
	doc.version = cint(doc.version) + 1
	doc.save(ignore_permissions=True)
	_log("Table Transfer", doc.outlet, order=doc.name, details=f"{old} -> {t.name} (Eat App)")
	_publish(doc.outlet, "tables")
	return f"moved {old} -> {t.name}"


def _release_reserved(res):
	for t in _split(res.tables):
		row = frappe.db.get_value("RPOS Table", t, ["status", "current_order"], as_dict=True)
		if row and row.status == "Reserved" and not row.current_order:
			frappe.db.set_value("RPOS Table", t, "status", "Available")


def _flag(res, msg):
	frappe.db.set_value("RPOS Reservation", res.name, "sync_state", "Error")
	from restaurant_pos.api import _publish

	_publish(res.outlet, "eatapp_alert", message=msg, reservation=res.name)


def _split(v):
	return [x.strip() for x in (v or "").split(",") if x.strip()]


# --------------------------------------------------------------------------- guests -> Customer
def upsert_customer(name, phone=None, email=None):
	"""Match an existing Customer by phone, then e-mail; create one only when neither matches (no duplicates)."""
	from restaurant_pos.api import _leaf

	phone = (phone or "").strip() or None
	email = (email or "").strip().lower() or None
	if not (phone or email):
		return None
	for field, val in (("mobile_no", phone), ("email_id", email)):
		if val:
			c = frappe.db.get_value("Customer", {field: val, "disabled": 0}, "name")
			if c:
				return c
	doc = frappe.get_doc({
		"doctype": "Customer", "customer_name": (name or phone or email)[:140], "customer_type": "Individual",
		"customer_group": _leaf("Customer Group", frappe.db.get_single_value("Selling Settings", "customer_group")),
		"territory": _leaf("Territory", frappe.db.get_single_value("Selling Settings", "territory")),
		"mobile_no": phone, "email_id": email,
	})
	doc.insert(ignore_permissions=True)
	return doc.name


# --------------------------------------------------------------------------- reconciliation poll
def reconcile(force=False):
	"""Every minute from the scheduler; really runs every `poll_interval_minutes`. Pulls today (+ N days) for every
	mapped outlet and upserts, repairing anything a lost webhook missed. Stops politely when rate-limited."""
	if not enabled():
		return
	s = frappe.get_cached_doc("RPOS Eat App Settings")
	key = f"rpos_eatapp_poll::{frappe.local.site}"
	if not force and frappe.cache().get_value(key):
		return
	frappe.cache().set_value(key, 1, expires_in_sec=max(60, cint(s.poll_interval_minutes or 5) * 60) - 5)
	from restaurant_pos.eatapp.client import EatAppError
	from restaurant_pos.eatapp.provider import get_provider

	prov = get_provider()
	seen = changed = 0
	errors = []
	for m in s.outlets:
		if not cint(m.enabled):
			continue
		for d in range(0, cint(s.poll_days_ahead or 0) + 1):
			day = add_days(nowdate(), d)
			try:
				rows = prov.list_reservations(m.restaurant_id, day=day)
			except EatAppError as e:
				errors.append(f"{m.restaurant_id} {day}: {e}")
				break
			for row in rows or []:
				seen += 1
				row = dict(row)
				attrs = row.get("attributes") if isinstance(row.get("attributes"), dict) else row
				attrs.setdefault("restaurant_id", m.restaurant_id)
				try:
					res = as_admin(upsert_reservation, row, {}, None, "poll")
					changed += 0 if res.startswith("ignored") else 1
					frappe.db.commit()
				except Exception:
					frappe.db.rollback()
					errors.append(f"{row.get('id')}: {frappe.get_traceback()[-300:]}")
	summary = _("{0} reservations checked, {1} updated").format(seen, changed) + (f"; {len(errors)} errors" if errors else "")
	if errors:
		frappe.log_error(title="Eat App: reconciliation poll errors", message="\n".join(errors)[:5000])
	vals = {"last_poll_result": summary[:500]}
	if not errors:
		vals["last_sync_at"] = now_datetime()
	for k, v in vals.items():
		frappe.db.set_single_value("RPOS Eat App Settings", k, v, update_modified=False)
	frappe.db.commit()
	return summary


# --------------------------------------------------------------------------- PDPL retention
def purge_pii():
	"""Daily: blank guest details on finished reservations older than the retention period; drop old Done logs."""
	s = frappe.get_cached_doc("RPOS Eat App Settings")
	days = cint(s.pii_retention_days or 180)
	cutoff = now_datetime() - timedelta(days=days)
	for name in frappe.get_all("RPOS Reservation", filters={"pii_purged": 0, "start_time": ["<", cutoff]}, pluck="name", limit=5000):
		frappe.db.set_value("RPOS Reservation", name, {"guest_name": _("Guest"), "phone": None, "email": None, "notes": None,
														 "last_payload": None, "pii_purged": 1}, update_modified=False)
	frappe.db.delete("RPOS Eat App Sync Log", {"status": ["in", ("Done", "Ignored")], "creation": ["<", now_datetime() - timedelta(days=30)]})
	frappe.db.commit()
