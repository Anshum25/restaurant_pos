"""Reservation deposits, cancellation rules and the walk-in wait estimate (blueprint 5.2). Rules: reservations_core.py.

Deposit   taken on a booking (Masters? no: Reservations screen > Deposit): an ERPNext Payment Entry (Receive) from the
          guest's Customer, unallocated: an advance. When the guest pays, the bill's payment screen offers
          "Reservation Deposit" up to what is held; it is allocated to the Sales Invoice as an advance (api._settle).
          Cancelled in time: refunded (Payment Entry, Pay). Cancelled late or no-show: forfeited (Journal Entry to
          Forfeited Deposits income). The rule runs when the host cancels or marks a no-show; a Manager may override.
Wait      get_waitlist: each waiting party's estimated minutes from the tables that fit, how long they have been
          seated, and the outlet's average table time over the last 4 weeks; quoted when the party joins.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, now_datetime, nowdate

from restaurant_pos import reservations_core as core
from restaurant_pos.api import CASHIER, MANAGER, _as_system, _log, _log_type_ready, _outlet, _publish, _settings, _staff

DEPOSIT_MODE = "Reservation Deposit"


def schema_ready():
	return frappe.get_meta("RPOS Reservation").has_field("deposit_status")


def _need_schema():
	if not schema_ready():
		frappe.throw(_("Run bench migrate to finish installing reservation deposits"))


# =========================================================================== deposits
def _customer(res):
	if res.customer:
		return res.customer
	from restaurant_pos.api import create_customer

	c = create_customer(res.guest_name or _("Guest"), res.phone or None)
	frappe.db.set_value("RPOS Reservation", res.name, "customer", c, update_modified=False)
	res.customer = c
	return c


def _receivable(company, customer):
	from erpnext.accounts.party import get_party_account

	return get_party_account("Customer", customer, company)


def _pe(o, customer, amount, mode, payment_type, reference, remark):
	from restaurant_pos.api import mode_account

	acc = mode_account(mode, o.company)
	debtors = _receivable(o.company, customer)
	cur = frappe.get_cached_value("Account", acc, "account_currency")
	pe = frappe.get_doc({
		"doctype": "Payment Entry", "payment_type": payment_type, "company": o.company, "posting_date": nowdate(),
		"mode_of_payment": mode, "party_type": "Customer", "party": customer,
		"paid_from": debtors if payment_type == "Receive" else acc, "paid_to": acc if payment_type == "Receive" else debtors,
		"paid_from_account_currency": cur, "paid_to_account_currency": cur, "paid_amount": flt(amount, 2), "received_amount": flt(amount, 2),
		"source_exchange_rate": 1, "target_exchange_rate": 1, "reference_no": (reference or remark)[:140], "reference_date": nowdate(),
		"custom_remarks": 1, "remarks": remark[:500], "cost_center": o.cost_center,
	})
	pe.insert(ignore_permissions=True)
	pe.submit()
	return pe.name


def ensure_deposit_mode():
	"""A Mode of Payment named "Reservation Deposit" for the bill's payment rows (no account: nothing is posted for it,
	the advance is allocated on the Sales Invoice instead)."""
	if not frappe.db.exists("Mode of Payment", DEPOSIT_MODE):
		frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": DEPOSIT_MODE, "type": "General", "enabled": 1}).insert(
			ignore_permissions=True)
	return DEPOSIT_MODE


@frappe.whitelist(methods=["POST"])
def take_deposit(reservation, amount, mode_of_payment, reference=None):
	staff = _staff(None, CASHIER)
	_need_schema()
	o = _outlet()
	res = frappe.get_doc("RPOS Reservation", reservation, for_update=True)
	if res.outlet != o.name:
		frappe.throw(_("This reservation belongs to another outlet"))
	if res.deposit_status == "Held":
		frappe.throw(_("A deposit of {0} is already held for this booking").format(res.deposit_amount))
	p = core.deposit_problem(amount, res.status, res.deposit_status)
	if p:
		frappe.throw(_(p))
	if mode_of_payment not in [m.mode_of_payment for m in o.payment_modes if not m.is_credit]:
		frappe.throw(_("Choose a cash or card method of this outlet"))
	customer = _customer(res)
	pe = _as_system(_pe, o, customer, amount, mode_of_payment, "Receive", reference,
					f"Reservation deposit {res.name} {res.guest_name or ''} {res.start_time}")
	res.update({"deposit_amount": flt(amount, 2), "deposit_mode": mode_of_payment, "deposit_payment_entry": pe, "deposit_status": "Held"})
	res.flags.ignore_permissions = True
	res.save()
	if _log_type_ready("Deposit"):
		_log("Deposit", o.name, staff.name, amount=flt(amount), reason=_("Taken"), details=f"{res.name}: {pe}")
	_publish(o.name, "reservations", by=staff.name)
	return {"payment_entry": pe, "deposit_status": "Held"}


def _settle_deposit(res, outcome, staff_name, reason):
	o = _outlet(res.outlet)
	amt = flt(res.deposit_amount, 2)
	if outcome == "Refund":
		name = _as_system(_pe, o, res.customer, amt, res.deposit_mode, "Pay", None, f"Deposit refund {res.name}: {reason}")
		res.deposit_status = "Refunded"
	else:
		from restaurant_pos.ksa import coa
		from restaurant_pos.ksa.posting import _je

		inc = coa.account(o.company, "forfeited_deposits", False) or coa._create(o.company, coa.SPEC["forfeited_deposits"], [])
		debtors = _receivable(o.company, res.customer)
		name = _as_system(_je, o.company, [
			{"account": debtors, "party_type": "Customer", "party": res.customer, "debit_in_account_currency": amt, "cost_center": o.cost_center},
			{"account": inc, "credit_in_account_currency": amt, "cost_center": o.cost_center}], f"Deposit forfeited {res.name}: {reason}")
		res.deposit_status = "Forfeited"
	res.deposit_settlement = name
	res.deposit_note = f"{res.deposit_note or ''}\n{outcome}: {reason} ({staff_name or 'rule'})".strip()[:1000]
	res.flags.ignore_permissions = True
	res.save()
	if _log_type_ready("Deposit"):
		_log("Deposit", res.outlet, staff_name, amount=amt, reason=_(outcome), details=f"{res.name}: {name} · {reason}"[:500])
	return name


def on_status(res):
	"""eatapp.api.reservation_action after cancel / no-show: apply the deposit rule to a held deposit."""
	if not schema_ready() or res.get("deposit_status") != "Held":
		return None
	s = _settings()
	outcome = core.deposit_outcome(res.status, res.start_time, now_datetime(), cint(s.get("deposit_refund_hours") or 24),
								   bool(cint(s.get("forfeit_no_show") if s.get("forfeit_no_show") is not None else 1)))
	if not outcome:
		return None
	try:
		return _settle_deposit(res, outcome, None, _("{0} by the rule").format(_(res.status)))
	except Exception:
		frappe.log_error(title=f"Restaurant POS: deposit of {res.name}")
		frappe.msgprint(_("The deposit could not be settled automatically: refund or forfeit it from the booking."), indicator="orange")
		return None


@frappe.whitelist(methods=["POST"])
def settle_deposit(reservation, outcome, reason):
	"""Manager: refund or forfeit a held deposit by hand (overrides the rule), with a reason."""
	staff = _staff(None, MANAGER)
	res = frappe.get_doc("RPOS Reservation", reservation, for_update=True)
	if res.outlet != _outlet().name or res.deposit_status != "Held":
		frappe.throw(_("No deposit is held on this booking"))
	if outcome not in ("Refund", "Forfeit") or not (reason or "").strip():
		frappe.throw(_("Choose refund or forfeit and give a reason"))
	name = _settle_deposit(res, outcome, staff.name, reason.strip())
	_publish(res.outlet, "reservations", by=staff.name)
	return {"entry": name, "deposit_status": res.deposit_status}


def deposit_for_bill(bill):
	"""api._settle: the deposit a bill may use: {reservation, available, payment_entry} or None."""
	if not schema_ready() or not bill.get("order"):
		return None
	res_name = frappe.db.get_value("RPOS Order", bill.order, "reservation")
	if not res_name:
		return None
	r = frappe.db.get_value("RPOS Reservation", res_name, ["name", "customer", "deposit_status", "deposit_amount", "deposit_payment_entry"], as_dict=True)
	if not r or r.deposit_status != "Held" or not r.deposit_payment_entry or r.customer != bill.customer:
		return None
	unalloc = flt(frappe.db.get_value("Payment Entry", r.deposit_payment_entry, "unallocated_amount"))
	return {"reservation": r.name, "available": min(flt(r.deposit_amount), unalloc), "payment_entry": r.deposit_payment_entry}


def allocate(si, dep, amount):
	"""Put the deposit on the Sales Invoice as an advance (before it is inserted)."""
	si.append("advances", {"reference_type": "Payment Entry", "reference_name": dep["payment_entry"], "advance_amount": flt(dep["available"], 2),
						   "allocated_amount": flt(amount, 2), "remarks": _("Reservation deposit {0}").format(dep["reservation"]),
						   "ref_exchange_rate": 1})


def mark_applied(dep, bill_name):
	frappe.db.set_value("RPOS Reservation", dep["reservation"], {"deposit_status": "Applied", "deposit_bill": bill_name})


@frappe.whitelist()
def deposit_info(order):
	"""For the payment screen: the deposit the order's guest may pay with."""
	_staff(None, CASHIER)
	b = frappe._dict(order=order, customer=frappe.db.get_value("RPOS Order", order, "customer"))
	dep = deposit_for_bill(b)
	return {"mode": ensure_deposit_mode(), **dep} if dep else None


# =========================================================================== wait estimate
def _avg_turn(o):
	v = frappe.db.sql("""select avg(timestampdiff(minute, o.creation, b.modified)) from `tabRPOS Order` o
		join `tabRPOS Bill` b on b.order=o.name and b.status='Paid'
		where o.outlet=%s and o.order_type='Dine-in' and o.status='Paid' and o.creation >= %s
		and timestampdiff(minute, o.creation, b.modified) between 10 and 300""", (o.name, add_days(nowdate(), -28)))[0][0]
	return int(flt(v)) or cint(_settings().get("table_turn_minutes") or 75)


def estimates(o, waiting):
	tables = frappe.db.sql("""select t.name, t.capacity, t.status, t.current_order, o2.creation started from `tabRPOS Table` t
		left join `tabRPOS Order` o2 on o2.name=t.current_order and o2.status in ('Open', 'On Hold', 'Billed')
		where t.outlet=%s and t.disabled=0""", o.name, as_dict=True)
	now = now_datetime()
	turn = _avg_turn(o)
	rows = []
	for t in tables:
		if t.status == "Available" and not t.started:
			rows.append({"name": t.name, "capacity": t.capacity, "free": True})
		elif t.started:
			rows.append({"name": t.name, "capacity": t.capacity, "busy_minutes": (now - t.started).total_seconds() / 60})
		elif t.status == "Cleaning":
			rows.append({"name": t.name, "capacity": t.capacity, "busy_minutes": turn - 5})  # free in a few minutes
		# Reserved without an order: held for a booking, not for the queue
	return core.estimate_waits([{"name": w.name, "party_size": w.party_size} for w in waiting], rows, turn)
