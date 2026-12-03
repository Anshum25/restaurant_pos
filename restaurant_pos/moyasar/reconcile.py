"""Reconciliation: every 15 minutes, ask Moyasar about attempts we have not heard back on, so a missed webhook
or a closed browser (mid 3-D Secure) heals by itself. Wired in hooks.py scheduler_events."""

from __future__ import annotations

import frappe
from frappe.utils import add_days, add_to_date, cint, get_datetime, now_datetime

from restaurant_pos.moyasar import processing
from restaurant_pos.moyasar.client import MoyasarClient, MoyasarError

QUIET_MINUTES = 5  # leave fresh attempts to the browser callback / webhook
LOOKBACK_DAYS = 3
UNSEEN_EXPIRE_MINUTES = 60  # a Pending attempt Moyasar never saw is expired after this
BATCH = 200


def _commit():
	if not frappe.flags.in_test:
		frappe.db.commit()


def run() -> dict:
	"""Scheduler entry point. Returns counts (handy for bench execute)."""
	settings = frappe.get_cached_doc("Moyasar Settings")
	if not settings.enabled:
		return {"skipped": "disabled"}
	now = now_datetime()
	quiet = add_to_date(now, minutes=-QUIET_MINUTES)
	since = add_days(now, -LOOKBACK_DAYS)
	open_rows = frappe.get_all(
		"Moyasar Payment",
		filters={"status": ["in", ["Pending", "Initiated", "Authorized"]], "modified": ["<", quiet], "creation": [">", since]},
		fields=["name", "status", "channel", "creation"], order_by="creation asc", limit=BATCH,
	)
	unposted = frappe.get_all(  # money taken, posting failed with a retryable error
		"Moyasar Payment",
		filters={"status": ["in", ["Paid", "Captured"]], "payment_entry": ["is", "not set"], "modified": ["<", quiet],
				 "creation": [">", since]},
		fields=["name", "status", "channel", "creation", "reference_doctype", "reference_name"], limit=BATCH,
	)
	unposted = [r for r in unposted if _still_payable(r)]

	counts = {"checked": 0, "changed": 0, "expired": 0, "errors": 0}
	client = MoyasarClient()
	expiry = cint(settings.payment_link_expiry_minutes) or 60
	for r in open_rows + unposted:
		counts["checked"] += 1
		try:
			res = processing.refresh_row(r.name, client)
			if res.get("not_found") and r.status == "Pending":
				if processing.close_unused(r.name, "Expired", older_than_minutes=UNSEEN_EXPIRE_MINUTES):
					counts["expired"] += 1
			elif r.channel == "Payment Link" and res.get("status", r.status) == "Initiated" and \
					get_datetime(r.creation) < add_to_date(now, minutes=-(expiry + 15)):
				frappe.db.set_value("Moyasar Payment", r.name, {"status": "Expired", "last_checked_on": now})
				counts["expired"] += 1
			elif res.get("status") and res.get("status") != r.status:
				counts["changed"] += 1
			_commit()
		except MoyasarError as e:
			frappe.db.rollback()
			counts["errors"] += 1
			if not e.is_retryable:
				frappe.log_error(title=f"Moyasar reconciliation {r.name}", message=f"{e.status} {e.code}: {e.message}")
		except Exception:
			frappe.db.rollback()
			counts["errors"] += 1
			frappe.log_error(title=f"Moyasar reconciliation {r.name}")
	return counts


def _still_payable(r) -> bool:
	if r.reference_doctype == "RPOS Bill":
		return frappe.db.get_value("RPOS Bill", r.reference_name, "status") == "Draft"
	if r.reference_doctype == "Sales Invoice":
		return (frappe.db.get_value("Sales Invoice", r.reference_name, "outstanding_amount") or 0) > 0
	return False


def refresh_one(name: str) -> None:
	"""Background job used by the payment-link notification."""
	try:
		processing.refresh_row(name)
	except MoyasarError as e:
		frappe.logger("moyasar").warning({"refresh_one": name, "status": e.status, "code": e.code})
