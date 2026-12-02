"""Whitelisted calls for the POS screens: Settings > Reservations (Eat App) and the Reservations host screen."""

import frappe
from frappe import _
from frappe.utils import add_days, cint, get_datetime, get_url, getdate, now_datetime, nowdate

from restaurant_pos.eatapp import core, outbound
from restaurant_pos.eatapp.log import LOG, SETTINGS

FIELDS = ("enabled", "environment", "api_host", "group_id", "signature_mode", "signature_header", "event_id_header",
		  "pos_api_base", "pos_ticket_path", "pos_table_move_path", "pos_service_id", "auto_open_ticket_on_seat",
		  "push_walk_ins", "deposits_enabled", "default_duration", "poll_interval_minutes", "poll_days_ahead",
		  "rate_limit_per_minute", "max_attempts", "pii_retention_days")
SECRETS = ("api_token", "pos_api_token", "webhook_secret")
ACTIONS = {"arrive": "Arrived", "seat": "Seated", "cancel": "Cancelled", "no_show": "No-show", "complete": "Completed"}


def _admin():
	from restaurant_pos.api import ADMIN, _staff

	return _staff(None, ADMIN)


def _host():
	from restaurant_pos.api import WAITER, _staff

	return _staff(None, WAITER)


def _secret_set(f):
	from frappe.utils.password import get_decrypted_password

	return bool(get_decrypted_password(SETTINGS, SETTINGS, f, raise_exception=False))


# --------------------------------------------------------------------------- settings
@frappe.whitelist()
def get_settings():
	_admin()
	from restaurant_pos.api import _outlet

	s = frappe.get_single(SETTINGS)
	o = _outlet()
	tables = frappe.get_all("RPOS Table", filters={"outlet": o.name, "disabled": 0},
							fields=["name", "table_name", "floor", "eatapp_table_id", "eatapp_table_name"], order_by="floor, sort_order, table_name")
	counts = {st: frappe.db.count(LOG, {"status": st}) for st in ("Pending", "Processing", "Failed", "Dead")}
	return {
		"values": {f: s.get(f) for f in FIELDS},
		"secrets_set": {f: _secret_set(f) for f in SECRETS},
		"outlets": [m.as_dict() for m in s.outlets],
		"status_map": [m.as_dict() for m in s.status_map],
		"pos_statuses": core.POS_STATUSES,
		"all_outlets": frappe.get_all("RPOS Outlet", filters={"disabled": 0}, pluck="name"),
		"outlet": o.name, "tables": tables,
		"webhook_url": get_url("/api/method/restaurant_pos.eatapp.inbound.webhook"),
		"state": {"last_sync_at": s.last_sync_at, "last_poll_result": s.last_poll_result, "last_webhook_at": s.last_webhook_at,
				  "queue": counts},
	}


@frappe.whitelist()
def save_settings(values=None, outlets=None, status_map=None, tables=None):
	_admin()
	s = frappe.get_single(SETTINGS)
	v = frappe.parse_json(values) or {}
	for f in FIELDS:
		if f in v:
			s.set(f, v[f])
	for f in SECRETS:
		if v.get(f):  # empty = keep the stored secret
			s.set(f, v[f])
	if outlets is not None:
		s.set("outlets", [])
		for r in frappe.parse_json(outlets) or []:
			if r.get("outlet") and r.get("restaurant_id"):
				s.append("outlets", {k: r.get(k) for k in ("outlet", "restaurant_id", "restaurant_name", "enabled")})
	if status_map is not None:
		s.set("status_map", [])
		for r in frappe.parse_json(status_map) or []:
			if r.get("eat_status") and r.get("pos_status") in core.POS_STATUSES:
				s.append("status_map", {k: r.get(k) for k in ("eat_status", "eat_label", "pos_status", "use_for_outbound")})
	if s.environment not in ("Sandbox", "Production"):
		s.environment = "Sandbox"
	s.rate_limit_per_minute = max(1, cint(s.rate_limit_per_minute) or 60)
	s.flags.ignore_permissions = True
	s.save()
	for r in frappe.parse_json(tables) or []:
		if r.get("name") and frappe.db.exists("RPOS Table", r["name"]):
			frappe.db.set_value("RPOS Table", r["name"], {"eatapp_table_id": (r.get("eatapp_table_id") or "").strip() or None,
														   "eatapp_table_name": (r.get("eatapp_table_name") or "").strip() or None})
	frappe.clear_document_cache(SETTINGS, SETTINGS)
	return True


@frappe.whitelist()
def test_connection():
	"""GET /groups then GET /restaurants (with the saved or first group)."""
	_admin()
	from restaurant_pos.eatapp.provider import get_provider

	p = get_provider()
	groups = _rows(p.groups())
	gid = p.s.group_id or (groups[0].get("id") if groups else None)
	restaurants = _rows(p.restaurants(gid)) if gid else []
	return {
		"host": p.client.host, "group_id": gid,
		"groups": [{"id": g.get("id"), "name": _name(g)} for g in groups],
		"restaurants": [{"id": r.get("id"), "name": _name(r)} for r in restaurants],
	}


@frappe.whitelist()
def load_statuses():
	"""Read reservation statuses from GET /resources and add any missing ones to the mapping."""
	_admin()
	from restaurant_pos.eatapp.provider import get_provider

	s = frappe.get_single(SETTINGS)
	rid = next((m.restaurant_id for m in s.outlets), None)
	res = get_provider().resources(rid)
	found = _find_statuses(res)
	if not found:
		return {"added": 0, "found": 0, "note": _("No status list found in /resources. Keep the mapping as it is.")}
	have = {r.eat_status for r in s.status_map}
	seed = {e: p for e, p, _o in core.DEFAULT_STATUS_MAP}
	added = 0
	for key, label in found:
		if key not in have:
			s.append("status_map", {"eat_status": key, "eat_label": label, "pos_status": seed.get(key, "Booked")})
			added += 1
		else:
			for r in s.status_map:
				if r.eat_status == key and not r.eat_label:
					r.eat_label = label
	s.flags.ignore_permissions = True
	s.save()
	return {"added": added, "found": len(found)}


def _find_statuses(res):
	"""TODO(EATAPP-CONFIRM): the /resources shape is not public. Look for a list under any key containing 'status'."""
	out = []

	def walk(node, inside):
		if isinstance(node, dict):
			for k, v in node.items():
				walk(v, inside or "status" in str(k).lower())
		elif isinstance(node, list) and inside:
			for x in node:
				if isinstance(x, str):
					out.append((x, x.replace("_", " ").title()))
				elif isinstance(x, dict):
					a = x.get("attributes") or x
					key = a.get("key") or a.get("value") or a.get("status") or x.get("id")
					if key:
						out.append((str(key), a.get("name") or a.get("label") or str(key)))

	walk(res, False)
	seen, uniq = set(), []
	for k, label in out:
		if k not in seen:
			seen.add(k)
			uniq.append((k, label))
	return uniq


def _rows(res):
	data = res.get("data") if isinstance(res, dict) else res
	return data if isinstance(data, list) else []


def _name(x):
	a = x.get("attributes") or x
	return a.get("name") or a.get("title") or x.get("id")


@frappe.whitelist()
def sync_now():
	_admin()
	from restaurant_pos.eatapp.inbound import reconcile

	return reconcile(force=True) or _("Integration is disabled")


# --------------------------------------------------------------------------- log viewer
@frappe.whitelist()
def list_logs(status=None, direction=None, limit=100):
	_admin()
	filters = {}
	if status:
		filters["status"] = status
	if direction:
		filters["direction"] = direction
	return frappe.get_all(LOG, filters=filters, order_by="creation desc", limit=min(cint(limit) or 100, 500),
						  fields=["name", "creation", "direction", "event_type", "status", "entity_type", "entity_id", "attempts",
								  "http_status", "error", "next_retry_at", "order", "reservation"])


@frappe.whitelist()
def get_log(name):
	_admin()
	d = frappe.get_doc(LOG, name).as_dict()
	d.pop("payload", None)  # raw payload may hold PII; the redacted copy is in `request`
	return d


@frappe.whitelist()
def retry_log(name=None, all_dead=0):
	_admin()
	names = [name] if name else frappe.get_all(LOG, filters={"status": ["in", ("Dead", "Failed")]}, pluck="name", limit=500) if cint(all_dead) else []
	for n in names:
		if frappe.db.get_value(LOG, n, "payload") is None and frappe.db.get_value(LOG, n, "status") != "Done":
			frappe.db.set_value(LOG, n, {"status": "Dead", "error": "Payload was cleared; cannot retry."})
			continue
		frappe.db.set_value(LOG, n, {"status": "Pending", "attempts": 0, "next_retry_at": None})
		method = "inbound.process_log" if frappe.db.get_value(LOG, n, "direction") == "Inbound" else "outbound.send_log"
		frappe.enqueue(f"restaurant_pos.eatapp.{method}", queue="short", enqueue_after_commit=True, log_name=n)
	return len(names)


# --------------------------------------------------------------------------- host screen
@frappe.whitelist()
def get_reservations(day=None):
	_host()
	from restaurant_pos.api import _outlet

	o = _outlet()
	day = getdate(day or nowdate())
	rows = frappe.get_all("RPOS Reservation", filters={"outlet": o.name, "start_time": ["between", [f"{day} 00:00:00", f"{day} 23:59:59"]]},
						  fields=["name", "guest_name", "phone", "party_size", "start_time", "end_time", "status", "eat_status", "channel",
								  "tables", "order", "notes", "sync_state", "prepaid_amount", "eat_reservation_id"],
						  order_by="start_time asc", limit=500)
	names = {t.name: t.table_name for t in frappe.get_all("RPOS Table", filters={"outlet": o.name}, fields=["name", "table_name"])}
	for r in rows:
		r.table_names = [names.get(t, t) for t in (r.tables or "").split(",") if t]
		r.order_status = frappe.db.get_value("RPOS Order", r.order, "status") if r.order else None
	free = frappe.get_all("RPOS Table", filters={"outlet": o.name, "disabled": 0, "status": ["in", ("Available", "Reserved")]},
						  fields=["name", "table_name", "capacity", "floor"], order_by="floor, sort_order, table_name")
	s = frappe.get_cached_doc(SETTINGS)
	return {"rows": rows, "day": str(day), "prev": str(add_days(day, -1)), "next": str(add_days(day, 1)), "free_tables": free,
			"enabled": cint(s.enabled), "deposits": cint(s.deposits_enabled), "server_time": now_datetime()}


@frappe.whitelist()
def reservation_action(name, action, table=None, notes=None):
	"""Host actions: arrive, seat (opens the ticket), cancel, no_show, complete. Each one is PATCHed to Eat App."""
	staff = _host()
	from restaurant_pos.api import ACTIVE_ORDER, _log, _outlet, _publish, open_order

	if action not in ACTIONS:
		frappe.throw(_("Unknown action"))
	res = frappe.get_doc("RPOS Reservation", name, for_update=True)
	if res.outlet != _outlet().name:
		frappe.throw(_("This reservation belongs to another outlet"))
	if res.status in ("Completed", "Cancelled", "No-show") and action != "complete":
		frappe.throw(_("This reservation is already {0}").format(_(res.status)))
	order_status = frappe.db.get_value("RPOS Order", res.order, "status") if res.order else None
	result = None
	if action == "seat":
		if order_status in ACTIVE_ORDER:
			frappe.throw(_("This reservation is already seated"))
		table = table or next(iter([t for t in (res.tables or "").split(",") if t]), None)
		if not table:
			frappe.throw(_("Choose a table"))
		cur = frappe.db.get_value("RPOS Table", table, "current_order")
		if cur and frappe.db.get_value("RPOS Order", cur, "status") in ACTIVE_ORDER:
			frappe.throw(_("Table {0} is occupied").format(frappe.db.get_value("RPOS Table", table, "table_name")))
		frappe.flags.rpos_eatapp_mute = True  # the ticket is pushed below, once it carries the reservation
		try:
			result = open_order(None, "Dine-in", table, res.party_size, res.customer)
		finally:
			frappe.flags.rpos_eatapp_mute = False
		frappe.db.set_value("RPOS Order", result["name"], {"eat_reservation_id": res.eat_reservation_id, "reservation": res.name,
														   "channel_source": "Eat App" if res.eat_reservation_id else None,
														   "channel_name": res.channel})
		res.order = result["name"]
		res.seated_on = now_datetime()
		if table not in (res.tables or "").split(","):
			res.tables = ",".join([table] + [t for t in (res.tables or "").split(",") if t and t != table])
		outbound.order_event(result["name"], "open")
	elif action in ("cancel", "no_show"):
		if order_status in ACTIVE_ORDER:
			frappe.throw(_("The guest has a running ticket. Cancel or settle the ticket first."))
		for t in (res.tables or "").split(","):
			if t and frappe.db.get_value("RPOS Table", t, "status") == "Reserved" and not frappe.db.get_value("RPOS Table", t, "current_order"):
				frappe.db.set_value("RPOS Table", t, "status", "Available")
	elif action == "complete" and order_status in ACTIVE_ORDER:
		frappe.throw(_("Settle the bill first. Closing the bill completes the reservation."))
	res.status = ACTIONS[action]
	res.flags.ignore_permissions = True
	res.save()
	outbound.reservation_status(res.name, res.status, notes)
	_log("Reservation", res.outlet, staff.name, order=res.order, reason=_(res.status), details=f"{res.name} {res.eat_reservation_id or ''}")
	_publish(res.outlet, "reservations", by=staff.name)
	_publish(res.outlet, "tables", by=staff.name)
	return {"status": res.status, "order": result}


@frappe.whitelist()
def create_reservation(guest_name, party_size, start_time, phone=None, email=None, notes=None, table=None):
	"""Book from the POS (phone bookings). Created in Eat App first, so Eat App stays the owner of reservation data."""
	staff = _host()
	from restaurant_pos.api import _outlet, _publish
	from restaurant_pos.eatapp.inbound import upsert_reservation
	from restaurant_pos.eatapp.log import as_admin, enabled, restaurant_for_outlet
	from restaurant_pos.eatapp.provider import get_provider

	o = _outlet()
	start = get_datetime(start_time)
	first, _sp, last = (guest_name or "").strip().partition(" ")
	if not first:
		frappe.throw(_("Enter the guest name"))
	rid = restaurant_for_outlet(o.name)
	if enabled() and rid:
		res = get_provider().create_reservation(rid, {
			"first_name": first, "last_name": last or "-", "phone": phone, "email": email, "covers": cint(party_size) or 1,
			"start_time": start.strftime("%Y-%m-%dT%H:%M:%S"), "notes": notes, "idempotency_token": frappe.generate_hash(length=32)})
		data, _meta = core.unwrap(res)
		(data.get("attributes") if isinstance(data.get("attributes"), dict) else data).setdefault("restaurant_id", rid)
		as_admin(upsert_reservation, data, {}, None, "pos")
		name = frappe.db.get_value("RPOS Reservation", {"eat_reservation_id": str(data.get("id"))})
	else:  # integration off: local reservation only
		doc = frappe.get_doc({"doctype": "RPOS Reservation", "outlet": o.name, "guest_name": guest_name[:140], "phone": phone,
							  "email": email, "party_size": cint(party_size) or 1, "start_time": start, "notes": notes,
							  "status": "Confirmed", "channel": "POS", "sync_state": "Synced"}).insert(ignore_permissions=True)
		name = doc.name
	if table and name:
		frappe.db.set_value("RPOS Reservation", name, "tables", table)
	_publish(o.name, "reservations", by=staff.name)
	return name
