"""Shifts: what each payment method should hold, the drawer count, and the cash variance approval.

Expected per payment method = payments on the shift's bills (Paid, and Refunded: the money was taken first)
							 - refunds paid back by that method while the shift was open
							 + opening cash (on the outlet's first cash method)
							 + pay-ins - petty cash expenses, pay-outs and bank deposits of the shift (finance.py, first cash method)
							 + top-ups and collected dues - expenses and withdrawals in the cash book (operations.py)

A refund belongs to the shift that is open when it is made, found by time: the refund row's creation lies
between the shift's opening and closing time (RPOS Bill Refund has no shift field, and a refund of yesterday's
bill is paid out of today's drawer). Bills are linked by RPOS Bill.shift, which api._settle sets whenever a
shift is open, also for card-gateway (Moyasar) payments.

Counting: every cash and card method of the outlet must be counted (a blank count is an error, not "as
expected"). Methods with nothing to count are confirmed automatically: house-account credit, and gateway
methods that are not in the outlet's list (Moyasar: the gateway is the record).
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from restaurant_pos.api import MANAGER, _has_field, _log, _log_type_ready, _outlet, _settings, _verify_manager

MONEY = ("Paid", "Refunded")


def denominations():
	out = []
	for x in (_settings().get("cash_denominations") or "").split(","):
		v = flt(x.strip())
		if v > 0 and v not in out:
			out.append(v)
	return sorted(out, reverse=True)


def _modes(o):
	"""Outlet payment methods in the outlet's order: (mode, kind) with kind cash / card / credit."""
	return [(p.mode_of_payment, "cash" if p.is_cash else "credit" if p.is_credit else "card") for p in o.payment_modes]


def expected(s, o=None):
	"""What each payment method of shift `s` should hold. Returns (rows, totals)."""
	o = o or _outlet(s.outlet)
	until = s.closing_time or now_datetime()
	bills = frappe.get_all("RPOS Bill", filters={"shift": s.name, "status": ["in", MONEY]}, fields=["name", "payable_amount"])
	taken = {}
	if bills:
		for r in frappe.db.sql("""select mode_of_payment, sum(amount) amount from `tabRPOS Bill Payment`
				where parenttype='RPOS Bill' and parent in %(bills)s group by mode_of_payment""",
				{"bills": [b.name for b in bills]}, as_dict=True):
			taken[r.mode_of_payment] = flt(r.amount)
	refunds = {}
	# refunds paid back (RPOS Bill Refund, newer than some sites: skipped until the site is migrated)
	refund_rows = [] if not _has_field("RPOS Bill Refund", "payment_entry") else frappe.db.sql("""select rf.mode_of_payment, sum(rf.amount) amount from `tabRPOS Bill Refund` rf
			join `tabRPOS Bill` b on b.name=rf.parent and rf.parenttype='RPOS Bill'
			where b.outlet=%(outlet)s and ifnull(rf.payment_entry,'')!='' and ifnull(rf.mode_of_payment,'')!=''
			and rf.creation>=%(start)s and rf.creation<%(until)s group by rf.mode_of_payment""",
			{"outlet": s.outlet, "start": s.opening_time, "until": until}, as_dict=True)
	for r in refund_rows:
		refunds[r.mode_of_payment] = flt(r.amount)

	from restaurant_pos.operations import shift_movements

	moves = shift_movements(s.name)  # cash book: top-ups and collected dues in, expenses and withdrawals out
	kinds = dict(_modes(o))
	first_cash = next((m for m, k in _modes(o) if k == "cash"), None)
	# petty cash, pay-ins and bank deposits from the drawer during this shift (finance.py), net, on the first cash method
	from restaurant_pos.finance import shift_movements as petty_cash_movements

	moved = petty_cash_movements(s.name)
	order = [m for m, k in _modes(o) if k != "credit" or m in taken or m in refunds or m in moves]
	order += [m for m in dict.fromkeys([*taken, *refunds, *moves]) if m not in order]
	rows = []
	for m in order:
		kind = kinds.get(m, "gateway")
		opening = flt(s.opening_cash) if m == first_cash else 0
		came_in, went_out = moves.get(m, (0, 0))
		cash_moves = moved if m == first_cash else 0
		exp = flt(taken.get(m, 0) - refunds.get(m, 0) + opening + came_in - went_out + cash_moves, 2)
		rows.append({"mode_of_payment": m, "kind": kind, "count": kind in ("cash", "card"), "taken": flt(taken.get(m, 0), 2),
					 "refunded": flt(refunds.get(m, 0), 2), "opening": opening, "cash_in": flt(came_in, 2),
					 "cash_out": flt(went_out, 2), "cash_movements": cash_moves, "expected_amount": exp})
	totals = {"bill_count": len(bills), "total_sales": flt(sum(flt(b.payable_amount) for b in bills), 2),
			  "refunds": flt(sum(refunds.values()), 2),
			  "cash_refunds": flt(sum(v for m, v in refunds.items() if kinds.get(m) == "cash"), 2), "cash_movements": moved}
	return rows, totals


def _blind_for(staff):
	return cint(_settings().get("blind_shift_close")) and (not staff or staff.role_type not in MANAGER)


def summary(shift, staff=None):
	s = frappe.get_doc("RPOS Shift", shift)
	rows, totals = expected(s)
	blind = _blind_for(staff) and s.status == "Open"
	if blind:
		for r in rows:
			for k in ("expected_amount", "taken", "refunded", "cash_in", "cash_out", "cash_movements"):
				r[k] = None
	return {
		"name": s.name,
		"status": s.status,
		"opening_time": s.opening_time,
		"opening_cash": s.opening_cash,
		"bill_count": totals["bill_count"],
		"total_sales": None if blind else totals["total_sales"],
		"refunds": None if blind else totals["refunds"],
		"cash_movements": None if blind else totals["cash_movements"],
		"cash_in": None if blind else sum(flt(r["cash_in"]) for r in rows),
		"cash_out": None if blind else sum(flt(r["cash_out"]) for r in rows),
		"expected": rows,
		"blind": bool(blind),
		"denominations": denominations(),
		"variance_limit": flt(_settings().get("shift_variance_limit")),
	}


def count_cash(breakdown):
	"""{denomination: pieces} -> (total, cleaned breakdown). Pieces must be whole, non-negative numbers."""
	clean, total = {}, 0
	for d, q in (breakdown or {}).items():
		d, q = flt(d), flt(q)
		if not q:
			continue
		if d <= 0 or q < 0 or q != int(q):
			frappe.throw(_("Count whole notes and coins: {0} x {1} is not valid.").format(q, d))
		clean[f"{d:g}"] = int(q)
		total += d * int(q)
	return flt(total, 2), clean


def close(staff, shift, counts, cash_count=None, notes=None, manager_pin=None):
	"""Close the shift. `counts` = {mode: amount}; `cash_count` = {mode: {denomination: pieces}} (or one
	{denomination: pieces} for the first cash method). Returns {"needs_approval": ...} without closing when the
	cash variance is over the limit and no manager approved yet."""
	s = frappe.get_doc("RPOS Shift", shift, for_update=True)
	if s.status != "Open":
		frappe.throw(_("Shift {0} is already closed").format(s.name))
	o = _outlet(s.outlet)
	rows, totals = expected(s, o)
	counts = counts or {}
	cash_count = cash_count or {}
	cash_modes = [r["mode_of_payment"] for r in rows if r["kind"] == "cash"]
	if cash_count and cash_modes and not all(isinstance(v, dict) for v in cash_count.values()):
		cash_count = {cash_modes[0]: cash_count}
	breakdowns = {}
	for mode, bd in cash_count.items():
		if mode not in cash_modes:
			frappe.throw(_("{0} is not a cash method of this shift").format(mode))
		total, clean = count_cash(bd)
		if clean:
			counts[mode] = total
			breakdowns[mode] = clean

	missing = [r["mode_of_payment"] for r in rows if r["count"] and counts.get(r["mode_of_payment"]) in (None, "")]
	if missing:
		frappe.throw(_("Count every payment method before closing: {0}").format(", ".join(missing)), title=_("Count missing"))

	lines, total_diff, cash_diff = [], 0.0, 0.0
	for r in rows:
		counted = flt(counts.get(r["mode_of_payment"]), 2) if r["count"] else r["expected_amount"]
		diff = flt(counted - r["expected_amount"], 2)
		total_diff += diff
		if r["kind"] == "cash":
			cash_diff += diff
		lines.append({"mode_of_payment": r["mode_of_payment"], "expected_amount": r["expected_amount"],
					  "counted_amount": counted, "difference": diff})
	total_diff, cash_diff = flt(total_diff, 2), flt(cash_diff, 2)

	approver = None
	limit = flt(_settings().get("shift_variance_limit"))
	if limit and abs(cash_diff) > limit:
		if not manager_pin and staff.role_type not in MANAGER:
			blind = _blind_for(staff)
			# every attempt is kept: a blind count that is re-typed until it fits shows up in the audit log
			if _log_type_ready("Shift Close"):
				_log("Shift Close", o.name, staff.name, amount=cash_diff, reason=_("Cash variance needs approval"),
					 details=json.dumps({"shift": s.name, "counts": counts, "cash_count": breakdowns}, default=str)[:1000])
			return {"needs_approval": True, "variance": None if blind else cash_diff, "limit": None if blind else limit}
		approver = _verify_manager(manager_pin, staff)

	s.set("payments", lines)
	s.update({"status": "Closed", "closing_time": now_datetime(), "closed_by": staff.name,
			  "total_sales": totals["total_sales"], "bill_count": totals["bill_count"], "total_difference": total_diff,
			  "closing_notes": notes})
	if _has_field("RPOS Shift", "variance_approved_by"):  # drawer-count columns: only once the site is migrated
		s.update({"cash_count": json.dumps(breakdowns) if breakdowns else None, "cash_refunds": totals["cash_refunds"],
				  "variance_approved_by": approver})
	if _has_field("RPOS Shift", "cash_movements"):
		s.cash_movements = totals["cash_movements"]
	s.save(ignore_permissions=True)
	if _log_type_ready("Shift Close"):
		_log("Shift Close", o.name, staff.name, approver, amount=total_diff, reason=_("Shift closed"),
			 details=", ".join(f"{x['mode_of_payment']}: {x['counted_amount']:g} ({x['difference']:+g})" for x in lines)[:1000])
	return {**s.as_dict(), "cash_in": sum(flt(r["cash_in"]) for r in rows), "cash_out": sum(flt(r["cash_out"]) for r in rows)}
