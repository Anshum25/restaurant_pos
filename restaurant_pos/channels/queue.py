"""RPOS Channel Log: outbound queue with retries, and a record of inbound webhooks.

add()   saves the call (status Queued) and runs it right after the commit, so the platform hears quickly
        (Grubtech auto-accepts after 90 seconds).
drain() runs every minute and retries what failed, with exponential backoff, up to MAX_ATTEMPTS.
"""

import json
import re
from datetime import timedelta

import frappe
from frappe.utils import cint, now_datetime

from restaurant_pos.eatapp import core

LOG = "RPOS Channel Log"
MAX_ATTEMPTS = 8


class ChannelError(frappe.ValidationError):
	def __init__(self, message, http_status=None, retryable=True, code=None):
		super().__init__(message)
		self.http_status, self.retryable, self.code = http_status, retryable, code


def add(provider, outlet, order, ext_id, action, body):
	log = frappe.get_doc({
		"doctype": LOG, "provider": provider, "direction": "Out", "action": action, "status": "Queued",
		"outlet": outlet, "order": order or None, "external_id": str(ext_id or "")[:140],
		"payload": json.dumps(body, default=str), "attempts": 0,
		# the immediate job owns the first try; drain() only picks it up if that job never ran
		"next_retry_at": now_datetime() + timedelta(seconds=90),
	}).insert(ignore_permissions=True)
	frappe.enqueue("restaurant_pos.channels.queue.run", queue="short", enqueue_after_commit=True, name=log.name)
	return log.name


def run(name):
	from restaurant_pos.channels import FINALIZED, provider

	if frappe.db.get_value(LOG, name, "status", for_update=True) != "Queued":
		return
	log = frappe.get_doc(LOG, name)
	body = json.loads(log.payload or "{}")
	log.attempts = cint(log.attempts) + 1
	try:
		res = provider(log.provider).perform(log, body)
		log.status, log.error, log.next_retry_at = "Done", None, None
		log.response = (res if isinstance(res, str) else json.dumps(res, default=str))[:5000] if res else None
		code = cint(body.get("code"))
		if log.action == "status" and log.order and code:
			cur = cint(frappe.db.get_value("RPOS Order", log.order, "channel_status"))
			if code > cur or code > FINALIZED:  # cancelled / failed always recorded
				frappe.db.set_value("RPOS Order", log.order, "channel_status", code, update_modified=False)
	except Exception as e:
		retry = getattr(e, "retryable", True) and log.attempts < MAX_ATTEMPTS
		log.http_status = getattr(e, "http_status", None)
		log.error = str(e)[:1000]
		log.status = "Queued" if retry else "Dead"
		log.next_retry_at = now_datetime() + timedelta(seconds=core.backoff_seconds(log.attempts)) if retry else None
		if not retry:
			frappe.log_error(title=f"Restaurant POS: {log.provider} {log.action} gave up", message=f"{log.name}\n{log.error}")
	log.save(ignore_permissions=True)
	frappe.db.commit()


def drain():
	for name in frappe.get_all(LOG, filters={"status": "Queued", "direction": "Out", "next_retry_at": ["<=", now_datetime()]},
							   order_by="creation asc", pluck="name", limit=50):
		try:
			run(name)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title="Restaurant POS: channel queue")


def inbound(provider, action, outlet, ext_id, payload, result=None, order=None, status="Received"):
	"""Keep a copy of what the platform sent (names, phones and addresses are masked).
	status "Failed" = a webhook we refused (never retried: drain() only picks up outgoing calls)."""
	try:
		frappe.get_doc({
			"doctype": LOG, "provider": provider, "direction": "In", "action": action, "status": status,
			"outlet": outlet, "order": order or None, "external_id": str(ext_id or "")[:140],
			"payload": core.dumps(_mask_pii(payload))[:100000], "response": str(result or "")[:1000],
		}).insert(ignore_permissions=True)
	except Exception:
		frappe.log_error(title="Restaurant POS: channel inbound log")


PII = re.compile(r"(phone|mobile|contact|email|address|street|receiver|latitude|longitude|^name$|customer_?name)", re.I)


def _mask_pii(obj, parent=""):
	"""Aggregator payloads use their own key names (contactNumber, receiverMobileNumber, ...): mask those too.
	Item and modifier names stay readable."""
	if isinstance(obj, dict):
		guest = parent.lower() in ("customer", "delivery", "location", "deliveryaddress", "taxprofile")
		return {k: (core.mask(v) if isinstance(v, (str, int, float)) and v != "" and (PII.search(k) and (guest or k.lower() != "name"))
					else _mask_pii(v, k)) for k, v in obj.items()}
	if isinstance(obj, list):
		return [_mask_pii(v, parent) for v in obj]
	return obj


def purge():
	"""Daily: drop finished rows older than 30 days (failed ones stay for 90)."""
	frappe.db.delete(LOG, {"status": ["in", ["Done", "Received"]], "creation": ["<", now_datetime() - timedelta(days=30)]})
	frappe.db.delete(LOG, {"creation": ["<", now_datetime() - timedelta(days=90)]})


@frappe.whitelist()
def retry(name=None, all_dead=0):
	from restaurant_pos.api import ADMIN, _staff

	_staff(None, ADMIN)
	names = [name] if name else frappe.get_all(LOG, filters={"status": "Dead", "direction": "Out"}, pluck="name", limit=200)
	for n in names:
		frappe.db.set_value(LOG, n, {"status": "Queued", "attempts": 0, "next_retry_at": now_datetime()})
	frappe.db.commit()
	for n in names:
		run(n)
	return len(names)
