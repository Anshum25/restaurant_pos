"""Workflow: where the restaurant stands on each step of the simple, ERPNext-style flow.

    Setup (once)    Company details > VAT > Floors & tables > Kitchen stations > Menu > Payment methods > Staff
    Selling (daily) Open shift > Take order > Kitchen ticket > Bill & payment > Close the day
    Buying & stock  Material request > Purchase order > Receive goods > Supplier invoice > Stock count

The Workflow screen that showed these steps was removed from the POS (every screen is in the sidebar); the API is
kept for the tests and other callers. It answers "how far is it": one row per step key, read with cheap counts. A step without a row here (the reports) is a plain link.
Everything left out of the flow (coupons, delivery zones, recipes, campaigns, bank ...) is still in the sidebar.

state  done       set up, or nothing left to do
       todo       needed before the restaurant can run properly (counted in the setup progress when `req` is set)
       attention  work is waiting for somebody now
       live       a number worth knowing, nothing to do
"""

import frappe
from frappe.utils import add_days, add_to_date, cint, now_datetime, nowdate

from restaurant_pos.api import MANAGER, _open_shift, _outlet, _settings, _staff


def _n(doctype, **filters):
	# a doctype added by an update exists only after `bench migrate`
	return frappe.db.count(doctype, filters) if frappe.db.table_exists(doctype) else 0


def _shared(o, doctype, **filters):
	"""Rows of this outlet, or of no outlet in particular (used by all)."""
	if not frappe.db.table_exists(doctype):
		return 0
	or_filters = [["outlet", "=", o.name], ["outlet", "is", "not set"]]
	return len(frappe.get_all(doctype, filters=filters, or_filters=or_filters, pluck="name", limit=5000))


def _need(n, count=True):
	return {"state": "done" if n else "todo", "req": 1, "n": cint(n) if count else None}


def _wait(n):
	return {"state": "attention" if n else "done", "n": cint(n), "work": 1}


def _live(n):
	return {"state": "live", "n": cint(n)}


def _setup(o):
	# a menu needs both: categories to show on the order screen and dishes in them
	dishes = _shared(o, "RPOS Menu Item", disabled=0) if _n("RPOS Menu Category") else 0
	return {
		"identity": _need(o.vat_number and o.cr_number, count=False),
		"taxes": _need(o.taxes_and_charges, count=False),
		"floors": _need(_n("RPOS Table", outlet=o.name, disabled=0)),
		"stations": _need(_n("RPOS Kitchen Station")),
		"menu": _need(dishes),
		"payments": _need(len(o.payment_modes)),
		"users": _need(_shared(o, "RPOS Staff", enabled=1)),
	}


def _selling(o):
	yesterday = add_days(nowdate(), -1)
	cooking = ["in", ["New", "Preparing"]]
	delay = cint(_settings().kot_delay_minutes) or 15
	late = _n("RPOS KOT", outlet=o.name, status=cooking, creation=["<", add_to_date(now_datetime(), minutes=-delay)])
	sold = frappe.db.exists("RPOS Bill", {"outlet": o.name, "posting_date": yesterday, "status": ["in", ["Paid", "Refunded"]]})
	closed = frappe.db.exists("RPOS Day End", {"outlet": o.name, "business_date": yesterday})
	return {
		"shift": {"state": "done" if _open_shift(o.name) else "todo", "n": None, "shift": 1},
		"open_orders": _live(_n("RPOS Order", outlet=o.name, status=["in", ["Open", "On Hold", "Billed"]])),
		"kitchen": {"state": "attention", "n": late, "late": 1, "work": 1} if late else _live(_n("RPOS KOT", outlet=o.name, status=cooking)),
		"to_pay": _wait(_n("RPOS Order", outlet=o.name, status="Billed")),
		"dayend": _wait(1 if sold and not closed else 0),  # nothing sold yesterday: nothing to close
	}


def _uninvoiced(o):
	"""Deliveries in stock whose Purchase Invoice waits for the supplier's invoice (one that does not match included)."""
	mismatch = _n("RPOS Supplier Invoice", outlet=o.name, status="Mismatch")
	if not (cint(o.get("post_purchase_invoice")) or cint(_settings().get("invoice_match"))):
		return mismatch
	waiting = frappe.db.sql("""select count(*) from `tabRPOS Purchase Delivery` d join `tabRPOS Purchase` p on p.name=d.parent
		where d.parenttype='RPOS Purchase' and p.outlet=%s and p.status != 'Cancelled' and ifnull(d.purchase_receipt, '') != ''
		and ifnull(d.purchase_invoice, '') = ''""", o.name)[0][0]
	return max(mismatch, waiting)


def _buying(o):
	open_po = ["in", ["Ordered", "Partly Received"]]
	return {
		"requests": _wait(_n("RPOS Material Request", outlet=o.name, status="Pending")),
		"purchasing": _live(_n("RPOS Purchase", outlet=o.name, status=open_po)),
		# ordered goods that should have arrived by today
		"receive": _wait(_n("RPOS Purchase", outlet=o.name, status=open_po, expected_date=["<=", nowdate()])),
		"supinvoices": _wait(_uninvoiced(o)),
		"stockcount": _wait(_n("RPOS Stock Count", outlet=o.name, status="Pending Approval")),
	}


@frappe.whitelist()
def get_pipeline():
	_staff(None, MANAGER)
	o = _outlet()
	return {"outlet": o.name, "steps": {**_setup(o), **_selling(o), **_buying(o)}}
