"""Whitelisted calls for the POS screens: Settings > Reservations (Eat App) and the Reservations host screen."""

import frappe
from frappe import _
from frappe.utils import add_days, add_to_date, cint, flt, get_datetime, get_url, getdate, now_datetime, nowdate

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


def eat_call(fn, *args, **kwargs):
	"""Call Eat App; its errors come back to the screen as a plain message, never a traceback."""
	from restaurant_pos.eatapp.client import EatAppError

	try:
		return fn(*args, **kwargs)
	except EatAppError as e:
		st = e.http_status
		if st == 401 and "not set" in str(e):
			msg = _("Paste the Eat App Concierge API token first. Eat App gives it to you when the POS is connected.")
		elif st in (401, 403):
			msg = _("Eat App did not accept the API token. Check that it is the Concierge API token for {0}.").format(
				_(frappe.get_cached_doc(SETTINGS).environment or "Sandbox"))
		elif st == 429:
			msg = _("Eat App is busy. Wait a minute and try again.")
		else:
			msg = str(e)
		frappe.throw(msg, title=_("Eat App"))


@frappe.whitelist()
def test_connection(api_token=None, environment=None, api_host=None, group_id=None):
	"""GET /groups then GET /restaurants (with the group, or the first one). Uses what is typed on the
	settings screen, so it can be tested before saving."""
	_admin()
	from restaurant_pos.eatapp.client import EatAppClient
	from restaurant_pos.eatapp.provider import EatAppProvider

	s = frappe.get_doc(SETTINGS)  # a fresh copy: the values below are only for this test, nothing is saved
	if environment in ("Sandbox", "Production"):
		s.environment = environment
	if api_host is not None:
		s.api_host = (api_host or "").strip() or None
	if group_id is not None:
		s.group_id = (group_id or "").strip() or None
	p = EatAppProvider(s)
	p.client = EatAppClient(s, tokens={"api_token": (api_token or "").strip()})
	groups = _rows(eat_call(p.groups))
	gid = s.group_id or (groups[0].get("id") if groups else None)
	restaurants = _rows(eat_call(p.restaurants, gid)) if gid else []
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
	res = eat_call(get_provider().resources, rid)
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
								  "tables", "order", "notes", "sync_state", "prepaid_amount", "eat_reservation_id",
								  *(["deposit_amount", "deposit_status", "deposit_mode"] if frappe.get_meta("RPOS Reservation").has_field("deposit_status") else [])],
						  order_by="start_time asc", limit=500)
	names = {t.name: t.table_name for t in frappe.get_all("RPOS Table", filters={"outlet": o.name}, fields=["name", "table_name"])}
	for r in rows:
		r.table_names = [names.get(t, t) for t in (r.tables or "").split(",") if t]
		r.order_status = frappe.db.get_value("RPOS Order", r.order, "status") if r.order else None
	free = frappe.get_all("RPOS Table", filters={"outlet": o.name, "disabled": 0, "status": ["in", ("Available", "Reserved")]},
						  fields=["name", "table_name", "capacity", "floor"], order_by="floor, sort_order, table_name")
	s = frappe.get_cached_doc(SETTINGS)
	return {"rows": rows, "day": str(day), "prev": str(add_days(day, -1)), "next": str(add_days(day, 1)), "free_tables": free,
			"enabled": cint(s.enabled), "deposits": cint(s.deposits_enabled), "server_time": now_datetime(),
			"pay_modes": [m.mode_of_payment for m in o.payment_modes if not m.is_credit],
			"deposit_per_cover": flt(frappe.db.get_single_value("RPOS Settings", "deposit_per_cover"))
			if frappe.get_meta("RPOS Settings").has_field("deposit_per_cover") else 0}


@frappe.whitelist()
def reservation_action(name, action, table=None, notes=None, guests=None):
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
		if not table:
			frappe.throw(_("Choose the table to seat the guests at"))
		if frappe.db.get_value("RPOS Table", table, "outlet") != res.outlet:
			frappe.throw(_("Choose a table of this outlet"))
		if cint(guests) > 0:
			res.party_size = cint(guests)  # how many actually came
		cur = frappe.db.get_value("RPOS Table", table, "current_order")
		if cur and frappe.db.get_value("RPOS Order", cur, "status") in ACTIVE_ORDER:
			frappe.throw(_("Table {0} is occupied").format(frappe.db.get_value("RPOS Table", table, "table_name")))
		# a draft: the ticket (POS order) is created with the guests' first dish, linked to this reservation
		# there (api._start_order) and pushed to Eat App as "open" by save_order
		result = open_order(None, "Dine-in", table, res.party_size, res.customer)
		result["reservation"] = res.name
		if frappe.db.get_value("RPOS Table", table, "status") == "Available":
			frappe.db.set_value("RPOS Table", table, "status", "Reserved")  # held for the party until they order
		res.seated_on = now_datetime()
		res.tables = table  # where the guests actually sit; a table booked earlier is free again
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
	if action in ("cancel", "no_show"):
		# a held deposit is refunded or forfeited by the outlet's rule (reservations.py)
		from restaurant_pos import reservations

		reservations.on_status(res)
	outbound.reservation_status(res.name, res.status, notes)
	_log("Reservation", res.outlet, staff.name, order=res.order, reason=_(res.status), details=f"{res.name} {res.eat_reservation_id or ''}")
	_publish(res.outlet, "reservations", by=staff.name)
	_publish(res.outlet, "tables", by=staff.name)
	return {"status": res.status, "order": result}


# a booking holds its table from start_time to end_time while it is in one of these
HOLDING = ("Booked", "Confirmed", "Arrived", "Waitlist", "Seated")
PAST_GRACE_MIN = 30  # a booking may be entered up to this long after its time (the guest is at the door)


def _duration():
	return cint(frappe.get_cached_doc(SETTINGS).default_duration) or 90


def _clash(outlet, table, start, end, exclude=None):
	"""The booking that already holds `table` at some time between start and end, if any."""
	from restaurant_pos.api import ACTIVE_ORDER

	rows = frappe.get_all("RPOS Reservation", filters={"outlet": outlet, "status": ["in", HOLDING], "name": ["!=", exclude or ""],
													   "tables": ["like", f"%{table}%"], "start_time": ["<", end], "end_time": [">", start]},
						  fields=["name", "guest_name", "party_size", "start_time", "end_time", "tables", "status", "order"])
	for r in rows:
		if table not in (r.tables or "").split(","):
			continue
		if r.status == "Seated" and r.order and frappe.db.get_value("RPOS Order", r.order, "status") not in ACTIVE_ORDER:
			continue  # seated earlier and already paid: the table is free again
		return r
	return None


def _check_booking(o, start, party, table, exclude=None):
	"""Validate a booking made or changed at the POS; returns (start, end)."""
	if cint(party) < 1:
		frappe.throw(_("Enter how many guests (at least 1)"))
	if not start:
		frappe.throw(_("Choose the date and time"))
	if start < add_to_date(now_datetime(), minutes=-PAST_GRACE_MIN):
		frappe.throw(_("That time has already passed. Choose a later time."))
	end = add_to_date(start, minutes=_duration())
	if table:
		t = frappe.db.get_value("RPOS Table", table, ["outlet", "disabled", "table_name", "capacity"], as_dict=True)
		if not t or t.outlet != o.name or t.disabled:
			frappe.throw(_("Choose a table of this outlet"))
		if cint(t.capacity) and cint(party) > cint(t.capacity):
			frappe.throw(_("{0} seats only {1}. Choose a bigger table for {2} guests.").format(t.table_name, cint(t.capacity), cint(party)))
		c = _clash(o.name, table, start, end, exclude)
		if c:
			frappe.throw(_("Table {0} is already booked {1}-{2} for {3} ({4} guests). Choose another table or time.").format(
				t.table_name, get_datetime(c.start_time).strftime("%H:%M"), get_datetime(c.end_time).strftime("%H:%M"),
				c.guest_name or _("Guest"), c.party_size or 1))
	return start, end


@frappe.whitelist()
def booking_tables(start_time, party_size=1, exclude=None):
	"""Tables for the booking form: capacity, floor, and whether another booking already holds them then."""
	_host()
	from restaurant_pos.api import _outlet

	o = _outlet()
	start = get_datetime(start_time)
	end = add_to_date(start, minutes=_duration())
	floors = dict(frappe.get_all("RPOS Floor", fields=["name", "floor_name"], as_list=True))
	out = []
	from restaurant_pos.api import ACTIVE_ORDER

	running = set(frappe.get_all("RPOS Order", filters={"outlet": o.name, "status": ["in", ACTIVE_ORDER], "table": ["is", "set"]}, pluck="table"))
	for t in frappe.get_all("RPOS Table", filters={"outlet": o.name, "disabled": 0}, fields=["name", "table_name", "capacity", "floor", "status"],
							order_by="floor, sort_order, table_name"):
		t.occupied = t.name in running or t.status == "Cleaning"
		c = _clash(o.name, t.name, start, end, exclude)
		t.floor_name = floors.get(t.floor) or ""
		t.busy = f"{get_datetime(c.start_time).strftime('%H:%M')} {c.guest_name or ''}".strip() if c else None
		t.fits = cint(t.capacity) >= cint(party_size)
		out.append(t)
	return out


@frappe.whitelist()
def create_reservation(guest_name, party_size, start_time, phone=None, email=None, notes=None, table=None):
	"""Book from the POS (phone bookings). With Eat App on, it is created in Eat App first, so Eat App stays
	the owner of reservation data; the table is kept in the POS."""
	staff = _host()
	from restaurant_pos.api import _as_system, _outlet, _publish
	from restaurant_pos.eatapp.inbound import upsert_customer, upsert_reservation
	from restaurant_pos.eatapp.log import enabled, restaurant_for_outlet
	from restaurant_pos.eatapp.provider import get_provider

	o = _outlet()
	guest_name = (guest_name or "").strip()
	phone = (phone or "").strip() or None
	email = (email or "").strip() or None
	first, _sp, last = guest_name.partition(" ")
	if not first:
		frappe.throw(_("Enter the guest name"))
	start, end = _check_booking(o, get_datetime(start_time) if start_time else None, party_size, table)
	rid = restaurant_for_outlet(o.name)
	if enabled() and rid:
		# the call to Eat App goes out before anything is written here: no lock is held while it waits
		res = eat_call(get_provider().create_reservation, rid, {
			"first_name": first, "last_name": last or "-", "phone": phone, "email": email, "covers": cint(party_size) or 1,
			"start_time": start.strftime("%Y-%m-%dT%H:%M:%S"), "notes": notes, "idempotency_token": frappe.generate_hash(length=32)})
		data, _meta = core.unwrap(res)
		(data.get("attributes") if isinstance(data.get("attributes"), dict) else data).setdefault("restaurant_id", rid)
		_as_system(upsert_reservation, data, {}, None, "pos")
		name = frappe.db.get_value("RPOS Reservation", {"eat_reservation_id": str(data.get("id"))})
		if name and not frappe.db.get_value("RPOS Reservation", name, "channel"):
			frappe.db.set_value("RPOS Reservation", name, "channel", "POS")
	else:  # integration off: local reservation only
		customer = _as_system(upsert_customer, guest_name, phone, email) if (phone or email) else None
		doc = frappe.get_doc({"doctype": "RPOS Reservation", "outlet": o.name, "guest_name": guest_name[:140], "phone": phone,
							  "email": email, "customer": customer, "party_size": cint(party_size), "start_time": start,
							  "end_time": end, "notes": notes, "status": "Confirmed", "channel": "POS",
							  "sync_state": "Synced"}).insert(ignore_permissions=True)
		name = doc.name
	if table and name:
		frappe.db.set_value("RPOS Reservation", name, "tables", table)
	_publish(o.name, "reservations", by=staff.name)
	_publish(o.name, "tables", by=staff.name)
	return name


@frappe.whitelist()
def update_reservation(name, guest_name=None, party_size=None, start_time=None, phone=None, email=None, notes=None, table=None):
	"""Change a booking from the POS: guests, time, table, contact, notes. Eat App bookings are PATCHed there first."""
	staff = _host()
	from restaurant_pos.api import _outlet, _publish
	from restaurant_pos.eatapp.log import enabled
	from restaurant_pos.eatapp.provider import get_provider

	o = _outlet()
	cur = frappe.db.get_value("RPOS Reservation", name, ["outlet", "status", "eat_reservation_id", "eat_restaurant_id"], as_dict=True)
	if not cur or cur.outlet != o.name:
		frappe.throw(_("This reservation belongs to another outlet"))
	if cur.status not in ("Booked", "Confirmed", "Arrived", "Waitlist"):
		frappe.throw(_("This reservation is already {0}").format(_(cur.status)))
	guest_name = (guest_name or "").strip()
	if not guest_name:
		frappe.throw(_("Enter the guest name"))
	start, end = _check_booking(o, get_datetime(start_time) if start_time else None, party_size, table, exclude=name)
	if cur.eat_reservation_id and enabled():
		first, _sp, last = guest_name.partition(" ")
		eat_call(get_provider().update_reservation, cur.eat_restaurant_id, cur.eat_reservation_id, {
			"first_name": first, "last_name": last or "-", "covers": cint(party_size), "notes": notes or "",
			"start_time": start.strftime("%Y-%m-%dT%H:%M:%S")})
	res = frappe.get_doc("RPOS Reservation", name, for_update=True)
	res.update({"guest_name": guest_name[:140], "party_size": cint(party_size), "start_time": start, "end_time": end,
				"phone": (phone or "").strip() or None, "email": (email or "").strip() or None, "notes": notes or None,
				"tables": table or None})
	res.flags.ignore_permissions = True
	res.save()
	_publish(o.name, "reservations", by=staff.name)
	_publish(o.name, "tables", by=staff.name)
	return res.name
