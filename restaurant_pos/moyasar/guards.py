"""Stop a bill from being changed, cancelled or settled another way while a card payment for it is in flight.

Without this, a guest could be charged by card while the cashier also takes cash, or the bill total could
change after the card form was opened (which would then fail the amount reconciliation)."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import add_to_date, get_datetime, now_datetime

# An `Initiated` payment is waiting for 3-D Secure. After this long the 3DS session is assumed dead
# (if it still succeeds later, settlement finds the bill closed and flags the payment for refund).
INITIATED_BLOCK_MINUTES = 15
MONEY_TAKEN = ("paid", "captured", "authorized")


def _table_ready() -> bool:
	if getattr(frappe.local, "_moyasar_table_ready", None) is None:
		frappe.local._moyasar_table_ready = frappe.db.table_exists("Moyasar Payment")
	return frappe.local._moyasar_table_ready


def card_payment_in_flight(reference_doctype: str, reference_name: str) -> dict | None:
	"""The Moyasar Payment row that currently blocks this document, if any (DB only, no API call)."""
	if not reference_name or not _table_ready():
		return None
	rows = frappe.get_all(
		"Moyasar Payment",
		filters={
			"reference_doctype": reference_doctype,
			"reference_name": reference_name,
			"status": ["in", ["Initiated", "Authorized", "Paid", "Captured", "Amount Mismatch"]],
		},
		fields=["name", "status", "api_status", "payment_entry", "modified", "channel"],
		order_by="creation desc",
	)
	cutoff = add_to_date(now_datetime(), minutes=-INITIATED_BLOCK_MINUTES)
	for r in rows:
		if r.status == "Initiated" and r.channel != "Payment Link" and get_datetime(r.modified) < cutoff:
			continue  # dead 3DS session (payment links stay blocking until paid, expired or cancelled)
		if r.status in ("Initiated", "Authorized"):
			return r
		if r.status in ("Paid", "Captured") and not r.payment_entry:
			return r  # money taken, not posted yet (settlement pending or failed)
		if r.status == "Amount Mismatch" and (r.api_status or "") in MONEY_TAKEN:
			return r  # money taken for the wrong amount: refund it first
	return None


def assert_no_card_payment_in_flight(reference_doctype: str, reference_name: str) -> None:
	row = card_payment_in_flight(reference_doctype, reference_name)
	if not row:
		return
	if row.status in ("Initiated", "Authorized"):
		msg = _("A card payment ({0}, {1}) is in progress for this bill. Wait for it to finish or check its status "
				"before changing or settling the bill.").format(row.name, _(row.status))
	else:
		msg = _("Card payment {0} was taken for this bill but is not posted yet ({1}). A manager must resolve it "
				"(retry or refund) before the bill can be changed.").format(row.name, _(row.status))
	frappe.throw(msg, title=_("Card payment in progress"))
