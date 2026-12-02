"""Sync Log helpers. The log is also the outbound queue and the inbound store (one row per event, unique key)."""

import json
from datetime import timedelta

import frappe
from frappe.utils import cint, now_datetime

from restaurant_pos.eatapp import core

LOG = "RPOS Eat App Sync Log"
SETTINGS = "RPOS Eat App Settings"


def enabled():
	try:
		return bool(cint(frappe.db.get_single_value(SETTINGS, "enabled")))
	except Exception:  # table missing before migrate
		return False


def status_rows():
	return [r.as_dict() for r in frappe.get_cached_doc(SETTINGS).status_map]


def outlet_for_restaurant(restaurant_id):
	rows = [m for m in frappe.get_cached_doc(SETTINGS).outlets if cint(m.enabled)]
	for m in rows:
		if restaurant_id and str(m.restaurant_id) == str(restaurant_id):
			return m.outlet
	return rows[0].outlet if (not restaurant_id and len(rows) == 1) else None


def restaurant_for_outlet(outlet):
	for m in frappe.get_cached_doc(SETTINGS).outlets:
		if m.outlet == outlet and cint(m.enabled):
			return m.restaurant_id
	return None


def as_admin(fn, *args, **kwargs):
	user = frappe.session.user
	frappe.set_user("Administrator")
	try:
		return fn(*args, **kwargs)
	finally:
		frappe.set_user(user)


def new_log(direction, event_type, key, payload=None, **fields):
	"""Insert a Pending log. Returns its name, or None if the idempotency key was already stored (duplicate)."""
	if frappe.db.exists(LOG, {"idempotency_key": key}):
		return None
	doc = frappe.get_doc({
		"doctype": LOG, "direction": direction, "event_type": (event_type or "")[:140], "status": "Pending",
		"idempotency_key": key[:140], "attempts": 0,
		"payload": json.dumps(payload, ensure_ascii=False, default=str) if payload is not None else None,
		"request": core.dumps(payload) if payload is not None else None, **fields,
	})
	doc.flags.ignore_permissions = True
	try:
		doc.insert()
	except frappe.DuplicateEntryError:
		frappe.clear_messages()
		return None
	return doc.name


def mark(name, status, error=None, response=None, retry=False, clear_payload=False, http_status=None, **fields):
	"""Record an attempt's outcome. With retry=True: schedule the next try with backoff, or Dead after max attempts."""
	s = frappe.get_cached_doc(SETTINGS)
	attempts = cint(frappe.db.get_value(LOG, name, "attempts")) + (1 if status in ("Failed", "Done", "Dead") else 0)
	vals = {"status": status, "attempts": attempts, **fields}
	if error is not None:
		vals["error"] = str(error)[:2000]
	if response is not None:
		vals["response"] = core.dumps(response)
	if http_status is not None:
		vals["http_status"] = http_status
	if status in ("Done", "Ignored"):
		vals["done_at"] = now_datetime()
		vals["next_retry_at"] = None
	if clear_payload:
		vals["payload"] = None  # the redacted copy stays in `request`
	if status == "Failed" and retry:
		if attempts >= cint(s.max_attempts or 8):
			vals["status"] = "Dead"
			vals["next_retry_at"] = None
		else:
			vals["next_retry_at"] = now_datetime() + timedelta(seconds=core.backoff_seconds(attempts))
	frappe.db.set_value(LOG, name, vals, update_modified=True)
	if vals["status"] == "Dead":
		alert(name)
	return vals["status"]


def alert(name):
	"""Dead letter: Error Log entry for the Admin plus a toast on the POS of that outlet."""
	row = frappe.db.get_value(LOG, name, ["event_type", "entity_id", "error", "outlet"], as_dict=True) or {}
	frappe.log_error(title=f"Eat App: sync gave up ({row.get('event_type')})",
					 message=f"Sync Log {name} for {row.get('entity_id')} is Dead after all retries.\n{row.get('error') or ''}\n"
							 "Fix the cause, then press Retry in Settings > Reservations (Eat App) > Sync log.")
	if row.get("outlet"):
		frappe.publish_realtime("rpos_update", {"outlet": row["outlet"], "event": "eatapp_alert",
												 "message": f"Eat App sync failed: {row.get('event_type')}"}, after_commit=True)
