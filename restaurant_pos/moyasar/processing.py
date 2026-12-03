"""process_payment_result(): the one place that turns a Moyasar payment object into ERPNext state.

Every trigger (browser callback, webhook, POS "check again", reconciliation job) re-fetches the payment from
the Moyasar API and passes the API response here. Nothing from a URL or webhook body is trusted for status
or amount. The function is idempotent: it locks the Moyasar Payment row, and a row that already has a
Payment Entry is never posted again, so repeated calls produce exactly one Payment Entry.
"""

from __future__ import annotations

import json
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import add_to_date, flt, get_datetime, now_datetime

from restaurant_pos.moyasar.client import MoyasarClient, MoyasarError
from restaurant_pos.moyasar.utils import from_halalas, is_safe_id, last4, strip_card_fields, to_halalas

API_STATUS = {
	"initiated": "Initiated",
	"authorized": "Authorized",
	"paid": "Paid",
	"captured": "Captured",
	"failed": "Failed",
	"refunded": "Refunded",
	"voided": "Voided",
	"expired": "Expired",
}
PAID = ("Paid", "Captured")
TERMINAL = ("Paid", "Captured", "Refunded", "Voided")  # terminal for "paid" semantics
OPEN = ("Pending", "Initiated", "Cancelled", "Expired")  # nothing confirmed yet; can still move forward
ATTENTION_ROLES = ("System Manager", "Accounts Manager", "RPOS Admin")


class SettlementConflict(Exception):
	"""Money was taken but cannot be posted automatically (bill closed, cancelled...)."""


class AmountChanged(SettlementConflict):
	"""The document's payable amount no longer equals what the card was charged."""


@contextmanager
def as_system():
	"""Run ERPNext document code as Administrator (webhooks run as Guest; cashiers lack accounting rights).
	Callers do their own permission checks first."""
	user = frappe.session.user
	if user == "Administrator":
		yield
		return
	frappe.set_user("Administrator")
	try:
		yield
	finally:
		frappe.set_user(user)


# --------------------------------------------------------------------------- state machine
def next_status(current: str, api_status: str | None) -> str | None:
	"""New row status for an API status, or None when the API status is unknown (keep current, log it).
	A confirmed payment is never downgraded: a late `failed` after `paid` keeps the row Paid."""
	target = API_STATUS.get((api_status or "").lower())
	if target is None:
		return None
	if current == "Amount Mismatch":
		return current
	if target in PAID:
		return current if current in ("Refunded", "Voided") else target
	if target == "Refunded":
		return "Refunded"
	if target == "Voided":
		return current if current in ("Paid", "Captured", "Refunded") else "Voided"
	if target == "Authorized":
		return current if current in TERMINAL else "Authorized"
	if target in ("Failed", "Expired"):
		return current if current in TERMINAL or current == "Authorized" else target
	if target == "Initiated":
		return "Initiated" if current in OPEN else current
	return current


def _amount_problem(row, payment: dict, api_status: str) -> str | None:
	amount = payment.get("amount")
	currency = str(payment.get("currency") or "").upper()
	if isinstance(amount, bool) or not isinstance(amount, int) or amount != int(row.amount_halalas or 0):
		return _("Moyasar amount {0} does not match the expected {1} (minor units).").format(amount, row.amount_halalas)
	if currency != (row.currency or "").upper():
		return _("Moyasar currency {0} does not match the expected {1}.").format(currency, row.currency)
	captured = payment.get("captured")
	if api_status == "captured" and isinstance(captured, int) and captured and captured != int(row.amount_halalas):
		return _("Only {0} of {1} (minor units) was captured; partial capture cannot close the bill.").format(
			captured, row.amount_halalas)
	return None


# --------------------------------------------------------------------------- lookup
def find_payment_row(payment: dict) -> str | None:
	"""Our row for an API payment: by Moyasar payment id (= our given_id), else by its Moyasar invoice id.
	Metadata is only a cross-check: the browser sets it, so it never selects a row on its own."""
	pid = payment.get("id")
	name = frappe.db.get_value("Moyasar Payment", {"moyasar_id": pid}, "name") if is_safe_id(pid) else None
	if not name and is_safe_id(payment.get("invoice_id")):
		name = frappe.db.get_value("Moyasar Payment", {"moyasar_invoice_id": payment["invoice_id"]}, "name")
	meta_name = (payment.get("metadata") or {}).get("moyasar_payment_name")
	if name and meta_name and meta_name != name:
		frappe.log_error(
			title=f"Moyasar payment {pid}: metadata mismatch",
			message=f"Payment {pid} matched {name} by id but its metadata names {str(meta_name)[:140]}.",
		)
	return name


# --------------------------------------------------------------------------- main entry point
def process_payment_result(payment: dict) -> dict:
	"""Apply a payment object fetched from the Moyasar API. Idempotent; safe to call concurrently."""
	if not isinstance(payment, dict) or not is_safe_id(payment.get("id")):
		return {"ok": False, "reason": "invalid_payment"}
	name = find_payment_row(payment)
	if not name:
		frappe.log_error(
			title=f"Moyasar payment {payment.get('id')} not matched",
			message=json.dumps(strip_card_fields(payment), default=str, indent=1)[:5000],
		)
		return {"ok": False, "reason": "not_found"}
	with as_system():
		frappe.db.get_value("Moyasar Payment", name, "name", for_update=True)  # row lock until commit
		row = frappe.get_doc("Moyasar Payment", name)
		return _apply(row, payment)


def _apply(row, payment: dict) -> dict:
	api_status = str(payment.get("status") or "").lower()[:40]
	src = payment.get("source") or {}
	before = row.status

	if not row.moyasar_id:
		row.moyasar_id = payment["id"]
	elif row.moyasar_id != payment["id"]:
		if row.channel == "Payment Link" and row.status in OPEN + ("Failed",):
			row.moyasar_id = payment["id"]  # a newer attempt on the same payment link
		else:
			return {"ok": True, "status": row.status, "ignored": "other_attempt"}

	row.api_status = api_status
	row.raw_response = json.dumps(strip_card_fields(payment), default=str)
	row.source_type = (src.get("type") or "")[:140] or None
	row.card_scheme = (src.get("company") or "")[:140] or None
	row.last4 = last4(src)
	row.captured_halalas = int(payment.get("captured") or 0)
	row.refunded_halalas = int(payment.get("refunded") or 0)
	row.last_checked_on = now_datetime()

	problem = _amount_problem(row, payment, api_status)
	if problem and not row.payment_entry:
		row.status = "Amount Mismatch"
		row.needs_attention = 1
		row.error_message = problem
		row.save(ignore_permissions=True)
		if before != "Amount Mismatch":
			notify(row, _("Moyasar payment {0}: amount mismatch, nothing was posted.").format(row.name))
		return {"ok": True, "status": row.status}

	new = next_status(row.status, api_status)
	if new is None:
		frappe.logger("moyasar").warning({"payment": payment.get("id"), "unknown_status": api_status})
		row.error_message = _("Moyasar returned an unknown status '{0}'; kept {1}.").format(api_status, row.status)
		row.save(ignore_permissions=True)
		return {"ok": True, "status": row.status, "unknown_status": api_status}

	if new == "Failed" and before != "Failed":
		row.error_message = (src.get("message") or payment.get("message") or _("Payment failed"))[:500]
	row.status = new
	if new == "Refunded" and before != "Refunded" and row.payment_entry:
		row.needs_attention = 1
		row.error_message = _("Refunded in Moyasar. Cancel or return the related invoice / Payment Entry {0} in ERPNext.").format(
			row.payment_entry)
	row.save(ignore_permissions=True)
	if new != before:
		_publish(row)
	if new == "Refunded" and before != "Refunded" and row.payment_entry:
		notify(row, _("Moyasar payment {0} was refunded; reverse it in ERPNext.").format(row.name))

	if new in PAID and not row.payment_entry:
		_settle_row(row)
	return {"ok": True, "status": row.status, "payment_entry": row.payment_entry}


# --------------------------------------------------------------------------- settlement
def _settle_row(row) -> None:
	frappe.db.savepoint("moyasar_settle")
	try:
		pe = _post(row)
	except AmountChanged as e:
		frappe.db.rollback(save_point="moyasar_settle")
		row.status = "Amount Mismatch"
		row.needs_attention = 1
		row.error_message = str(e)
		row.save(ignore_permissions=True)
		notify(row, _("Moyasar payment {0}: the bill changed after the card was charged. Refund it.").format(row.name))
		return
	except SettlementConflict as e:
		frappe.db.rollback(save_point="moyasar_settle")
		row.needs_attention = 1
		row.error_message = str(e)
		row.save(ignore_permissions=True)
		notify(row, str(e))
		return
	except Exception as e:
		frappe.db.rollback(save_point="moyasar_settle")
		frappe.log_error(title=f"Moyasar payment {row.name}: posting failed")
		row.needs_attention = 1
		row.error_message = _("Payment received but posting to ERPNext failed; it is retried automatically. {0}").format(
			str(e)[:300])
		row.save(ignore_permissions=True)
		return
	row.payment_entry = pe
	row.settled_on = now_datetime()
	row.needs_attention = 0
	row.error_message = None
	row.save(ignore_permissions=True)
	_publish(row)


def _post(row) -> str:
	settings = frappe.get_cached_doc("Moyasar Settings")
	mop = settings.mode_of_payment
	if not mop:
		from restaurant_pos.moyasar.setup import ensure_mode_of_payment

		mop = ensure_mode_of_payment(settings.company, settings.payment_account)
	amount = flt(from_halalas(int(row.amount_halalas), row.currency))
	if row.reference_doctype == "RPOS Bill":
		return _post_rpos_bill(row, mop, amount)
	if row.reference_doctype == "Sales Invoice":
		return _post_sales_invoice(row, mop, amount)
	raise SettlementConflict(_("Cannot post a Moyasar payment against {0}.").format(row.reference_doctype))


def _post_rpos_bill(row, mop: str, amount: float) -> str:
	from restaurant_pos import api as pos

	b = frappe.get_doc("RPOS Bill", row.reference_name, for_update=True)
	ours = next((p for p in b.payments if p.reference == row.moyasar_id), None)
	if b.status == "Paid":
		if ours and ours.payment_entry:
			return ours.payment_entry
		raise SettlementConflict(
			_("Bill {0} was already settled by another payment. Refund card payment {1} in Moyasar.").format(b.name, row.name))
	if b.status != "Draft":
		raise SettlementConflict(_("Bill {0} is {1}. Refund card payment {2} in Moyasar.").format(b.name, b.status, row.name))
	o = pos._outlet(b.outlet)
	pos._apply_totals(b, pos.build_invoice(b, o))
	payable = to_halalas(flt(b.payable_amount, 2), row.currency)
	if payable != int(row.amount_halalas):
		raise AmountChanged(
			_("Bill {0} now totals {1} (minor units) but the card was charged {2}.").format(b.name, payable, row.amount_halalas))
	staff = frappe._dict(name=row.initiated_staff)
	pos._settle(
		staff, b.name,
		[{"mode_of_payment": mop, "amount": amount, "reference": row.moyasar_id}],
		idempotency_key=row.moyasar_id,
		extra_modes={mop: {"mode_of_payment": mop, "is_cash": 0, "is_credit": 0}},
		require_shift=False,
	)
	b = frappe.get_doc("RPOS Bill", b.name)
	pe = next((p.payment_entry for p in b.payments if p.reference == row.moyasar_id), None)
	if not pe:
		raise SettlementConflict(_("Bill {0} was settled but no Payment Entry was found for {1}.").format(b.name, row.name))
	return pe


def _post_sales_invoice(row, mop: str, amount: float) -> str:
	from restaurant_pos import api as pos

	existing = frappe.db.get_value("Payment Entry", {"reference_no": row.moyasar_id, "docstatus": 1}, "name")
	if existing:
		return existing
	si = frappe.get_doc("Sales Invoice", row.reference_name, for_update=True)
	if si.docstatus != 1:
		raise SettlementConflict(_("Sales Invoice {0} is not submitted. Refund card payment {1}.").format(si.name, row.name))
	if to_halalas(flt(si.outstanding_amount, 2), row.currency) < int(row.amount_halalas):
		raise AmountChanged(_("Sales Invoice {0} has less outstanding than the card payment {1}.").format(si.name, row.name))
	return pos._make_payment_entry(si, {"mode_of_payment": mop, "amount": amount, "reference": row.moyasar_id},
								   frappe._dict(name=si.name))


# --------------------------------------------------------------------------- refresh from the API
def refresh_row(name: str, client: MoyasarClient | None = None) -> dict:
	"""Fetch a row's payment (or payment link) from Moyasar and process it."""
	row = frappe.db.get_value("Moyasar Payment", name, ["name", "moyasar_id", "moyasar_invoice_id", "channel", "status"],
							  as_dict=True)
	if not row:
		return {"ok": False, "reason": "not_found"}
	client = client or MoyasarClient()
	result = {"ok": True, "status": row.status}
	if row.channel == "Payment Link" and row.moyasar_invoice_id:
		invoice = client.fetch_invoice(row.moyasar_invoice_id)
		for p in invoice.get("payments") or []:
			if isinstance(p, dict) and is_safe_id(p.get("id")):
				result = process_payment_result(client.fetch_payment(p["id"]))
		return result
	if not row.moyasar_id:
		return result
	try:
		payment = client.fetch_payment(row.moyasar_id)
	except MoyasarError as e:
		if e.is_not_found:
			return {"ok": True, "status": row.status, "not_found": True}
		raise
	return process_payment_result(payment)


def close_unused(name: str, status: str = "Cancelled", older_than_minutes: int = 0) -> bool:
	"""Mark a Pending row that Moyasar never saw (404) as Cancelled/Expired. It can still move to Paid later."""
	row = frappe.db.get_value("Moyasar Payment", name, ["status", "creation"], as_dict=True)
	if not row or row.status != "Pending":
		return False
	if older_than_minutes and get_datetime(row.creation) > add_to_date(now_datetime(), minutes=-older_than_minutes):
		return False
	frappe.db.set_value("Moyasar Payment", name, {"status": status, "last_checked_on": now_datetime()})
	return True


# --------------------------------------------------------------------------- notifications
def _publish(row) -> None:
	frappe.publish_realtime(
		"moyasar_payment", {"name": row.name, "status": row.status, "settled": bool(row.payment_entry)},
		user=row.initiated_by or None, after_commit=True,
	)


def notify(row, subject: str) -> None:
	"""Notification Log + realtime alert for managers when a payment needs a human."""
	try:
		from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification

		users = frappe.get_all(
			"Has Role",
			filters={"role": ["in", ATTENTION_ROLES], "parenttype": "User", "parent": ["not in", ["Guest"]]},
			pluck="parent", distinct=True, limit=50,
		)
		users = [u for u in users if frappe.db.get_value("User", u, "enabled")]
		if users:
			enqueue_create_notification(users, {
				"type": "Alert", "document_type": "Moyasar Payment", "document_name": row.name,
				"subject": subject, "from_user": "Administrator",
			})
	except Exception:
		frappe.log_error(title=f"Moyasar payment {row.name}: notification failed")
	frappe.log_error(title=f"Moyasar payment {row.name} needs attention", message=subject)
