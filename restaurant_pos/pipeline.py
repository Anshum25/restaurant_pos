"""Guided flow: where the restaurant stands on each step of the 12-stage pipeline (head office ... reports).

The stages, their texts and the screens they open live in public/js/rpos_flow.js. This file only answers "how far is
it": one row per step key, read with cheap counts. A step without a row here is a plain link.

state  done       set up, or nothing left to do
       todo       needed before the restaurant can run properly (counted in the setup progress when `req` is set)
       optional   not set up, the restaurant works without it
       attention  work is waiting for somebody now
       live       a number worth knowing, nothing to do
"""

import frappe
from frappe.utils import add_days, add_to_date, cint, now_datetime, nowdate

from restaurant_pos.api import MANAGER, _open_shift, _outlet, _settings, _staff, online_waiting_list


def _n(doctype, **filters):
	# a doctype added by an update exists only after `bench migrate`
	return frappe.db.count(doctype, filters) if frappe.db.table_exists(doctype) else 0


def _shared(o, doctype, **filters):
	"""Rows of this outlet, or of no outlet in particular (used by all)."""
	if not frappe.db.table_exists(doctype):
		return 0
	return len(frappe.get_all(doctype, filters=filters, or_filters=_mine(o), pluck="name", limit=5000))


def _mine(o):
	return [["outlet", "=", o.name], ["outlet", "is", "not set"]]


def _need(n, count=True):
	return {"state": "done" if n else "todo", "req": 1, "n": cint(n) if count else None}


def _opt(n, count=True):
	return {"state": "done" if n else "optional", "n": cint(n) if count else None}


def _wait(n):
	return {"state": "attention" if n else "done", "n": cint(n), "work": 1}


def _live(n):
	return {"state": "live", "n": cint(n)}


def _recipes(dishes):
	plates = {d.item for d in dishes if d.item and not d.is_combo}  # a combo has no recipe of its own
	have = set(frappe.get_all("BOM", filters={"item": ["in", list(plates)], "is_default": 1, "is_active": 1, "docstatus": 1},
							  pluck="item")) if plates else set()
	return {"state": "done" if plates and len(have) >= len(plates) else "optional", "n": len(have), "of": len(plates)}


def _setup(o):
	opening = frappe.db.exists("Journal Entry", {"company": o.company, "voucher_type": "Opening Entry", "docstatus": 1})
	dishes = frappe.get_all("RPOS Menu Item", filters={"disabled": 0}, or_filters=_mine(o), fields=["item", "is_combo"], limit=50000)
	return {
		# 1 head office
		"identity": _need(o.vat_number and o.cr_number, count=False),
		"branches": _need(_n("RPOS Outlet", disabled=0)),
		"hierarchy": _opt(_n("RPOS Brand", enabled=1)),
		"approvals": _opt(_shared(o, "RPOS Approval Rule", enabled=1)),
		"opening": _opt(opening, count=False),
		# 2 outlet
		"floors": _need(_n("RPOS Table", outlet=o.name, disabled=0)),
		"stations": _need(_n("RPOS Kitchen Station")),
		"payments": _need(len(o.payment_modes)),
		"users": _need(_shared(o, "RPOS Staff", enabled=1)),
		"printers": _opt(_shared(o, "RPOS Printer", enabled=1)),
		"roster": _opt(_n("RPOS Roster Shift", outlet=o.name, shift_date=[">=", nowdate()], status=["!=", "Cancelled"])),
		"checklists": _opt(_shared(o, "RPOS Checklist Template", enabled=1)),
		# 3 menu
		"categories": _need(_n("RPOS Menu Category")),
		"dishes": _need(len(dishes)),
		"taxes": _need(o.taxes_and_charges, count=False),
		"modifiers": _opt(_n("RPOS Modifier Group")),
		"materials": _opt(_n("RPOS Raw Material", disabled=0)),
		"recipes": _recipes(dishes),
		# later stages that need something set up once
		"reasons": _opt(_n("RPOS Discount Reason")),
		"zones": _opt(_n("RPOS Delivery Zone", outlet=o.name, enabled=1)),
		"suppliers": _opt(_n("Supplier", disabled=0)),
		"campaigns": _opt(_shared(o, "RPOS Campaign", enabled=1)),
	}


def _today(o):
	from restaurant_pos.operations import _due_rows

	yesterday = add_days(nowdate(), -1)
	cooking = ["in", ["New", "Preparing"]]
	delay = cint(_settings().kot_delay_minutes) or 15
	late = _n("RPOS KOT", outlet=o.name, status=cooking, creation=["<", add_to_date(now_datetime(), minutes=-delay)])
	ready = frappe.get_all("RPOS KOT", filters={"outlet": o.name, "status": "Ready", "creation": [">=", yesterday]}, pluck="order")
	sold = frappe.db.exists("RPOS Bill", {"outlet": o.name, "posting_date": yesterday, "status": ["in", ["Paid", "Refunded"]]})
	closed = frappe.db.exists("RPOS Day End", {"outlet": o.name, "business_date": yesterday})
	return {
		"open_orders": _live(_n("RPOS Order", outlet=o.name, status=["in", ["Open", "On Hold", "Billed"]])),
		"online": _wait(len(online_waiting_list(o.name))),
		"hold": _wait(_n("RPOS Order", outlet=o.name, status="On Hold")),
		"kitchen": {"state": "attention", "n": late, "late": 1, "work": 1} if late else _live(_n("RPOS KOT", outlet=o.name, status=cooking)),
		"ready": _wait(len(set(ready))),
		"deliveries": _live(_n("RPOS Delivery Job", outlet=o.name, status=["in", ["Assigned", "Out for Delivery"]])),
		"shift": {"state": "done" if _open_shift(o.name) else "todo", "n": None, "shift": 1},
		"to_pay": _wait(_n("RPOS Order", outlet=o.name, status="Billed")),
		"dues": _wait(len(_due_rows(o.name))),
		"dayend": _wait(1 if sold and not closed else 0),  # nothing sold yesterday: nothing to close
		"stockuse": _wait(_n("RPOS Bill", outlet=o.name, stock_status="Failed", status=["in", ["Paid", "Refunded"]],
							 posting_date=[">=", add_days(nowdate(), -7)])),
		"stockcount": _wait(_n("RPOS Stock Count", outlet=o.name, status="Pending Approval")),
		"requests": _wait(_n("RPOS Material Request", outlet=o.name, status="Pending")),
		"purchasing": _live(_n("RPOS Purchase", outlet=o.name, status=["in", ["Ordered", "Partly Received"]])),
		"supinvoices": _wait(_n("RPOS Supplier Invoice", outlet=o.name, status="Mismatch")),
		"bank": _wait(_n("RPOS Bank Line", outlet=o.name, status="Unmatched")),
		"feedback": _wait(_n("RPOS Feedback", outlet=o.name, kind="Complaint", status=["in", ["Open", "In progress"]])),
	}


@frappe.whitelist()
def get_pipeline():
	_staff(None, MANAGER)
	o = _outlet()
	return {"outlet": o.name, "steps": {**_setup(o), **_today(o)}}
