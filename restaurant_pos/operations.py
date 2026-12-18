"""Daily operations: order register, live board, cash book, due payments, day end, revenue leakage, riders.

Money rules
* Every cash book row (RPOS Cash Entry) belongs to the shift that is open when it is made, so the drawer count in
  shifts.py expects exactly what is left: top-ups and collected dues add, expenses and withdrawals take away.
* A reason linked to an account also posts a Journal Entry. Without an account the row is still in the cash book
  and is listed as "not in accounts" on the day-end checklist: nothing is dropped silently.
* A row of a closed shift or a closed day is never changed. Record a correcting entry instead.
"""

import json

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, now_datetime, nowdate

from restaurant_pos.api import (
	ACTIVE_ORDER,
	CASHIER,
	KITCHEN,
	MANAGER,
	WAITER,
	_as_system,
	_json,
	_log,
	_make_payment_entry,
	_open_shift,
	_outlet,
	_publish,
	_settings,
	_staff,
	_verify_manager,
	mode_account,
	set_kot_status,
)

PAGE = 50
# RPOS Cash Movement (finance.py: expenses with VAT, bank deposits) -> its type in the cash book
MOVEMENT_TYPE = {"Expense": "Expense", "Pay Out": "Withdrawal", "Bank Deposit": "Withdrawal", "Pay In": "Top-up"}
EXPORT_LIMIT = 5000
MAX_DAYS = 400
CASH_IN = ("Top-up", "Due Collection")
CASH_OUT = ("Expense", "Withdrawal")
DEFAULT_REASONS = (
	("Vegetables and groceries", "Expense"), ("Gas and fuel", "Expense"), ("Repairs", "Expense"),
	("Cleaning supplies", "Expense"), ("Transport", "Expense"), ("Staff advance", "Expense"),
	("Bank deposit", "Withdrawal"), ("Owner withdrawal", "Withdrawal"), ("Change from office", "Top-up"),
)


def _sql(q, p=None):
	return frappe.db.sql(q, p or {}, as_dict=True)


def _range(from_date, to_date):
	t = getdate(to_date or nowdate())
	f = getdate(from_date or t)
	if f > t:
		f, t = t, f
	if (t - f).days > MAX_DAYS:
		frappe.throw(_("Choose a period of at most {0} days").format(MAX_DAYS))
	return f, t


def _staff_names(ids):
	ids = [i for i in set(ids) if i]
	if not ids:
		return {}
	return dict(frappe.get_all("RPOS Staff", filters={"name": ["in", ids]}, fields=["name", "staff_name"], as_list=True))


def ensure_cash_reasons():
	"""Starter reasons for the cash book (install / migrate; an existing reason is never touched)."""
	if not frappe.db.table_exists("RPOS Cash Reason") or frappe.db.count("RPOS Cash Reason"):
		return
	for reason, kind in DEFAULT_REASONS:
		frappe.get_doc({"doctype": "RPOS Cash Reason", "reason": reason, "entry_type": kind}).insert(ignore_permissions=True)


# --------------------------------------------------------------------------- order register
@frappe.whitelist()
def order_register(from_date=None, to_date=None, order_type=None, status=None, txt=None, start=0, export=0):
	"""Every order of the period with its money, plus sales per day for the chart."""
	_staff(None, MANAGER if cint(export) else CASHIER)
	o = _outlet()
	f, t = _range(from_date, to_date)
	p = {"outlet": o.name, "f": f, "t": t, "start": max(0, cint(start)), "n": EXPORT_LIMIT if cint(export) else PAGE}
	cond = ""
	if order_type in ("Dine-in", "Takeaway", "Delivery"):
		cond += " and o.order_type=%(order_type)s"
		p["order_type"] = order_type
	if status in ("Open", "On Hold", "Billed", "Paid", "Cancelled"):
		cond += " and o.status=%(status)s"
		p["status"] = status
	if (txt or "").strip():
		cond += """ and (o.name like %(txt)s or o.customer like %(txt)s or t.table_name like %(txt)s or o.channel_display_id like %(txt)s
			or exists(select 1 from `tabRPOS Bill` bx where bx.`order`=o.name and bx.name like %(txt)s)
			or exists(select 1 from `tabRPOS KOT` kx where kx.`order`=o.name and kx.name like %(txt)s))"""
		p["txt"] = f"%{txt.strip()}%"
	where = f"""from `tabRPOS Order` o left join `tabRPOS Table` t on t.name=o.`table`
		where o.outlet=%(outlet)s and o.posting_date between %(f)s and %(t)s {cond}"""
	total = frappe.db.sql(f"select count(*) {where}", p)[0][0]
	rows = _sql(f"""select o.name, o.order_type, o.status, o.customer, o.waiter, o.guests, o.channel_name, o.channel_display_id,
		o.net_total, o.creation, o.posting_date, t.table_name {where} order by o.creation desc limit %(n)s offset %(start)s""", p)
	_add_money(rows)
	days = {str(r.d): flt(r.v) for r in _sql("""select posting_date d, sum(payable_amount - ifnull(refunded_amount, 0)) v from `tabRPOS Bill`
		where outlet=%(outlet)s and status in ('Paid', 'Refunded') and posting_date between %(f)s and %(t)s group by posting_date""", p)}
	trend = [{"d": str(add_days(f, i)), "v": days.get(str(add_days(f, i)), 0)} for i in range((t - f).days + 1)]
	return {"rows": rows, "total": total, "start": p["start"], "page": PAGE, "trend": trend, "sales": sum(days.values()),
			"capped": bool(cint(export)) and total > EXPORT_LIMIT, "from_date": str(f), "to_date": str(t)}


def _add_money(rows):
	names = [r.name for r in rows]
	if not names:
		return
	items, bills, pays = {}, {}, {}
	for i in _sql("""select parent, item_name, variant, qty from `tabRPOS Order Item` where parenttype='RPOS Order' and parent in %(n)s
			and voided=0 order by parent, idx""", {"n": names}):
		items.setdefault(i.parent, []).append(f"{flt(i.qty):g} x {i.item_name}" + (f" ({i.variant})" if i.variant else ""))
	for b in _sql("""select name, `order`, status, net_total, discount_amount, tax_amount, rounding_adjustment, payable_amount, refunded_amount, print_count
			from `tabRPOS Bill` where `order` in %(n)s and status!='Cancelled' order by creation""", {"n": names}):
		bills.setdefault(b.order, []).append(b)
	all_bills = [b.name for bs in bills.values() for b in bs]
	if all_bills:
		for x in _sql("""select parent, mode_of_payment from `tabRPOS Bill Payment` where parenttype='RPOS Bill' and parent in %(b)s order by idx""",
					  {"b": all_bills}):
			pays.setdefault(x.parent, []).append(x.mode_of_payment)
	who = _staff_names(r.waiter for r in rows)
	for r in rows:
		bs = bills.get(r.name, [])
		r.update({
			"items": ", ".join(items.get(r.name, [])), "bills": [b.name for b in bs], "waiter_name": who.get(r.waiter),
			"amount": sum(flt(b.net_total) for b in bs) if bs else flt(r.net_total),
			"discount": sum(flt(b.discount_amount) for b in bs), "tax": sum(flt(b.tax_amount) for b in bs),
			"rounding": sum(flt(b.rounding_adjustment) for b in bs),
			"payable": sum(flt(b.payable_amount) for b in bs) if bs else flt(r.net_total),
			"refunded": sum(flt(b.refunded_amount) for b in bs),
			"payment": ", ".join(dict.fromkeys(m for b in bs for m in pays.get(b.name, []))),
		})


# --------------------------------------------------------------------------- live board
@frappe.whitelist()
def live_orders():
	"""Orders still in service: not yet paid, or paid with food still in the kitchen or waiting to be handed over."""
	_staff(None, WAITER)
	o = _outlet()
	rows = _sql("""select o.name, o.order_type, o.status, o.customer, o.waiter, o.guests, o.net_total, o.creation, o.channel_name,
		o.channel_display_id, o.external_paid, t.table_name from `tabRPOS Order` o left join `tabRPOS Table` t on t.name=o.`table`
		where o.outlet=%(o)s and o.status!='Cancelled' and (o.status in ('Open', 'On Hold', 'Billed') or exists(select 1 from `tabRPOS KOT` k
			where k.`order`=o.name and k.status in ('New', 'Preparing', 'Ready', 'Held') and k.creation >= %(since)s))
		order by o.creation asc limit 200""", {"o": o.name, "since": add_days(now_datetime(), -1)})
	names = [r.name for r in rows]
	items, kots = {}, {}
	if names:
		for i in _sql("""select parent, item_name, variant, qty, kot_status from `tabRPOS Order Item` where parenttype='RPOS Order'
				and parent in %(n)s and voided=0 order by idx""", {"n": names}):
			items.setdefault(i.parent, []).append(i)
		for k in _sql("""select name, `order`, station, status from `tabRPOS KOT` where `order` in %(n)s and status!='Cancelled' order by creation""", {"n": names}):
			kots.setdefault(k.order, []).append(k)
	who = _staff_names(r.waiter for r in rows)
	for r in rows:
		r["items"], r["kots"] = items.get(r.name, []), kots.get(r.name, [])
		r.waiter_name = who.get(r.waiter)
		r.stage = _stage([k.status for k in r["kots"]])
	return {"rows": rows, "server_time": now_datetime(), "delay": cint(_settings().kot_delay_minutes) or 15}


def _stage(kot_statuses):
	"""Where the whole order stands, from its kitchen tickets."""
	s = set(kot_statuses)
	if not s:
		return "Not sent"
	if s <= {"Served"}:
		return "Served"
	if s <= {"Ready", "Served"}:
		return "Ready"
	return "Preparing" if s & {"Preparing", "Ready", "Served"} else "Queued"


@frappe.whitelist(methods=["POST"])
def move_order(order, status):
	"""Mark every kitchen ticket of an order Ready (kitchen) or Served / handed over (floor)."""
	if status not in ("Ready", "Served"):
		frappe.throw(_("Invalid status"))
	_staff(None, KITCHEN if status == "Ready" else KITCHEN + WAITER)
	if frappe.db.get_value("RPOS Order", order, "outlet") != _outlet().name:
		frappe.throw(_("Order belongs to another outlet"))
	todo = ("New", "Preparing") if status == "Ready" else ("Ready",)
	kots = frappe.get_all("RPOS KOT", filters={"order": order, "status": ["in", todo]}, pluck="name")
	if not kots:
		frappe.throw(_("Nothing on this order can be marked {0} now").format(_(status)))
	for k in kots:
		set_kot_status(None, k, status)
	return len(kots)


# --------------------------------------------------------------------------- cash book
def _day_closed(outlet, day):
	return frappe.db.exists("RPOS Day End", {"outlet": outlet, "business_date": day})


def _cash_guard(o):
	"""Shift for a new cash row. Refuses when the day is closed, or when the outlet needs an open shift."""
	if _day_closed(o.name, nowdate()):
		frappe.throw(_("Today is already closed. An admin can reopen it from Day end."))
	shift = _open_shift(o.name)
	if not shift and cint(_settings().require_shift):
		frappe.throw(_("Please open a shift first."))
	return shift


def _paid_modes(o):
	return [p.mode_of_payment for p in o.payment_modes if not p.is_credit]


def _movements(filters, fields, **kw):
	"""Expenses with VAT and bank deposits (finance.py). A failed posting still moved the cash; a reversed one did not."""
	if not frappe.db.table_exists("RPOS Cash Movement"):
		return []
	return frappe.get_all("RPOS Cash Movement", filters=filters, fields=fields, **kw)


def _movement_rows(o, f, t, entry_type, staff, open_shift):
	"""The same rows as RPOS Cash Entry, for the cash book list."""
	out = []
	for m in _movements({"outlet": o.name, "posting_date": ["between", [f, t]]}, ["name", "movement_type", "posting_date", "creation",
			"mode_of_payment", "amount", "tax_amount", "category", "party", "reference", "description", "status", "shift", "staff", "approved_by",
			"journal_entry", "bank_line", "error"], order_by="creation desc", limit=1000):
		kind = MOVEMENT_TYPE[m.movement_type]
		if entry_type and kind != entry_type:
			continue
		vat = _("VAT {0}").format(flt(m.tax_amount, 2)) if flt(m.tax_amount) else None
		out.append(frappe._dict(
			name=m.name, entry_type=kind, posting_date=m.posting_date, creation=m.creation, mode_of_payment=m.mode_of_payment, amount=m.amount,
			reason=_(m.category or m.movement_type), explanation=" · ".join(x for x in (m.description, m.party, m.reference, vat) if x),
			status="Cancelled" if m.status == "Rejected" else "Posted", failed=m.status == "Failed", shift=m.shift, entered_by=m.staff,
			approved_by=m.approved_by, journal_entry=m.journal_entry, cancel_reason=m.error,
			can_cancel=staff.role_type == "Admin" and m.status in ("Posted", "Failed") and not m.bank_line and (not m.shift or m.shift == open_shift)))
	return out


@frappe.whitelist()
def cash_book(from_date=None, to_date=None, entry_type=None):
	staff = _staff(None, CASHIER)
	o = _outlet()
	f, t = _range(from_date, to_date)
	filters = {"outlet": o.name, "posting_date": ["between", [f, t]]}
	if entry_type in CASH_IN + CASH_OUT:
		filters["entry_type"] = entry_type
	rows = frappe.get_all("RPOS Cash Entry", filters=filters, fields=["name", "entry_type", "posting_date", "creation", "mode_of_payment", "amount",
		"reason", "explanation", "employee", "status", "shift", "entered_by", "approved_by", "journal_entry", "payment_entry", "bill", "customer", "cancel_reason"],
		order_by="creation desc", limit=1000)
	open_shift = _open_shift(o.name)
	for r in rows:
		r.can_cancel = r.status == "Posted" and r.entry_type != "Due Collection" and (not r.shift or r.shift == open_shift)
	rows = sorted(rows + _movement_rows(o, f, t, filters.get("entry_type"), staff, open_shift), key=lambda r: r.creation, reverse=True)
	who = _staff_names([x for r in rows for x in (r.employee, r.entered_by, r.approved_by)])
	for r in rows:
		r.employee_name, r.entered_by_name, r.approved_by_name = who.get(r.employee), who.get(r.entered_by), who.get(r.approved_by)
	return {
		"rows": rows, "totals": cash_totals(o.name, f, t), "shift": open_shift, "modes": _paid_modes(o),
		"reasons": frappe.get_all("RPOS Cash Reason", filters={"disabled": 0}, fields=["name", "reason", "entry_type", "account"], order_by="reason asc"),
		"staff": frappe.get_all("RPOS Staff", filters={"enabled": 1}, or_filters={"outlet": ["in", [o.name, ""]]}, fields=["name", "staff_name", "role_type"],
								order_by="staff_name asc", limit=300),
	}


def cash_totals(outlet, f, t):
	got = dict(frappe.db.sql("""select entry_type, sum(amount) from `tabRPOS Cash Entry` where outlet=%s and status='Posted'
		and posting_date between %s and %s group by entry_type""", (outlet, f, t)))
	for m in _movements({"outlet": outlet, "posting_date": ["between", [f, t]], "status": ["!=", "Rejected"]}, ["movement_type", "amount"]):
		kind = MOVEMENT_TYPE[m.movement_type]
		got[kind] = flt(got.get(kind)) + flt(m.amount)
	return {k: flt(got.get(k), 2) for k in CASH_IN + CASH_OUT}


def shift_movements(shift):
	"""{mode: (money in, money out)} of a shift's cash book, read by shifts.expected."""
	if not frappe.db.table_exists("RPOS Cash Entry"):
		return {}
	out = {}
	for r in _sql("""select mode_of_payment m, entry_type k, sum(amount) v from `tabRPOS Cash Entry` where shift=%(s)s and status='Posted'
			group by mode_of_payment, entry_type""", {"s": shift}):
		got = out.setdefault(r.m, [0.0, 0.0])
		got[0 if r.k in CASH_IN else 1] += flt(r.v)
	for m in _movements({"shift": shift, "status": ["!=", "Rejected"]}, ["mode_of_payment", "movement_type", "amount"]):
		got = out.setdefault(m.mode_of_payment, [0.0, 0.0])
		got[0 if MOVEMENT_TYPE[m.movement_type] in CASH_IN else 1] += flt(m.amount)
	return out


@frappe.whitelist(methods=["POST"])
def add_cash_entries(entry_type, rows, manager_pin=None):
	"""Save expenses, withdrawals or top-ups. Money leaving as a withdrawal needs a manager."""
	staff = _staff(None, CASHIER)
	if entry_type not in ("Expense", "Withdrawal", "Top-up"):
		frappe.throw(_("Invalid entry type"))
	o = _outlet()
	shift = _cash_guard(o)
	modes = _paid_modes(o)
	clean = []
	for i, r in enumerate(_json(rows, []), 1):
		amount, reason = flt(r.get("amount"), 2), (r.get("reason") or "").strip()
		if not amount and not reason:
			continue
		if amount <= 0 or not reason:
			frappe.throw(_("Row {0} needs a reason and an amount above zero").format(i))
		if frappe.db.get_value("RPOS Cash Reason", {"name": reason, "disabled": 0}, "entry_type") != entry_type:
			frappe.throw(_("Row {0}: choose a reason from the list").format(i))
		if r.get("mode_of_payment") not in modes:
			frappe.throw(_("Row {0}: choose where the money was paid from").format(i))
		if r.get("employee") and not frappe.db.exists("RPOS Staff", r["employee"]):
			frappe.throw(_("Row {0}: staff member not found").format(i))
		clean.append((amount, reason, r))
	if not clean:
		frappe.throw(_("Enter at least one row with a reason and an amount"))
	approver = _verify_manager(manager_pin, staff) if entry_type == "Withdrawal" else None
	limit = flt(_settings().get("petty_cash_pin_above"))
	if entry_type == "Expense" and limit and staff.role_type not in MANAGER and any(amount > limit for amount, _r, _x in clean):
		if not manager_pin:
			return {"needs_approval": True, "limit": limit}
		approver = _verify_manager(manager_pin, staff)
	names = []
	for amount, reason, r in clean:
		doc = frappe.get_doc({
			"doctype": "RPOS Cash Entry", "outlet": o.name, "company": o.company, "entry_type": entry_type, "posting_date": nowdate(),
			"mode_of_payment": r["mode_of_payment"], "amount": amount, "reason": reason, "explanation": (r.get("explanation") or "").strip()[:500] or None,
			"employee": r.get("employee") or None, "status": "Posted", "shift": shift, "entered_by": staff.name, "approved_by": approver,
		}).insert(ignore_permissions=True)
		account = _reason_account(reason, o.company)
		if account:
			doc.db_set("journal_entry", _as_system(_cash_journal, doc, account, o))
		_log("Cash Entry", o.name, staff.name, approver, amount=amount, reason=f"{entry_type}: {reason}"[:140], details=doc.name)
		names.append(doc.name)
	_publish(o.name, "cash", by=staff.name)
	return names


def _reason_account(reason, company):
	account = frappe.db.get_value("RPOS Cash Reason", reason, "account")
	if account and frappe.db.get_value("Account", {"name": account, "company": company, "is_group": 0, "disabled": 0}, "name"):
		return account
	return None


def _cash_journal(doc, account, o):
	money = mode_account(doc.mode_of_payment, o.company)
	debit, credit = (money, account) if doc.entry_type == "Top-up" else (account, money)
	cost_center = o.cost_center or frappe.get_cached_value("Company", o.company, "cost_center")
	je = frappe.get_doc({
		"doctype": "Journal Entry", "voucher_type": "Journal Entry", "company": o.company, "posting_date": doc.posting_date,
		"cheque_no": doc.name, "cheque_date": doc.posting_date,
		"user_remark": f"{doc.entry_type}: {doc.reason}" + (f" - {doc.explanation}" if doc.explanation else ""),
		"accounts": [{"account": debit, "debit_in_account_currency": doc.amount, "cost_center": cost_center},
					 {"account": credit, "credit_in_account_currency": doc.amount, "cost_center": cost_center}],
	})
	je.insert(ignore_permissions=True)
	je.submit()
	return je.name


@frappe.whitelist(methods=["POST"])
def cancel_cash_entry(name, reason):
	staff = _staff(None, MANAGER)
	if not frappe.db.exists("RPOS Cash Entry", name) and _movements({"name": name}, ["name"]):
		return _cancel_movement(name, reason)
	doc = frappe.get_doc("RPOS Cash Entry", name, for_update=True)
	if doc.outlet != _outlet().name:
		frappe.throw(_("Not found"))
	if not (reason or "").strip():
		frappe.throw(_("Please enter a reason"))
	if doc.status != "Posted":
		frappe.throw(_("This entry is already cancelled"))
	if doc.entry_type == "Due Collection":
		frappe.throw(_("A collected due is cancelled in accounting, on its Payment Entry {0}").format(doc.payment_entry))
	if _day_closed(doc.outlet, doc.posting_date) or (doc.shift and frappe.db.get_value("RPOS Shift", doc.shift, "status") != "Open"):
		frappe.throw(_("The shift or day of this entry is closed. Record a correcting entry instead."))
	if doc.journal_entry:
		_as_system(lambda n: frappe.get_doc("Journal Entry", n).cancel(), doc.journal_entry)
	doc.update({"status": "Cancelled", "cancelled_by": staff.name, "cancel_reason": reason.strip()[:140]})
	doc.flags.ignore_links = True
	doc.save(ignore_permissions=True)
	_log("Cash Entry", doc.outlet, staff.name, amount=-flt(doc.amount), reason=_("Cancelled: {0}").format(reason)[:140], details=doc.name)
	return True


def _cancel_movement(name, reason):
	"""An expense with VAT or a bank deposit: the same closed-shift and closed-day rule, then finance.py reverses its posting."""
	from restaurant_pos import finance

	m = frappe.db.get_value("RPOS Cash Movement", name, ["outlet", "posting_date", "shift"], as_dict=True)
	if m.outlet != _outlet().name:
		frappe.throw(_("Not found"))
	if _day_closed(m.outlet, m.posting_date) or (m.shift and frappe.db.get_value("RPOS Shift", m.shift, "status") != "Open"):
		frappe.throw(_("The shift or day of this entry is closed. Record a correcting entry instead."))
	finance.reverse_movement(name, reason)
	return True


@frappe.whitelist(methods=["POST"])
def save_cash_reason(reason, entry_type, account=None, disabled=0):
	_staff(None, ("Admin",))
	reason = (reason or "").strip()[:140]
	if not reason or entry_type not in ("Expense", "Withdrawal", "Top-up"):
		frappe.throw(_("Enter a reason and its type"))
	if account and not frappe.db.get_value("Account", {"name": account, "company": _outlet().company, "is_group": 0}, "name"):
		frappe.throw(_("Choose a ledger account of this company"))
	doc = frappe.get_doc("RPOS Cash Reason", reason) if frappe.db.exists("RPOS Cash Reason", reason) else frappe.new_doc("RPOS Cash Reason")
	doc.update({"reason": reason, "entry_type": entry_type, "account": account or None, "disabled": cint(disabled)})
	doc.save(ignore_permissions=True)
	return doc.name


@frappe.whitelist()
def reason_accounts(txt=""):
	_staff(None, ("Admin",))
	return frappe.get_all("Account", filters={"company": _outlet().company, "is_group": 0, "disabled": 0, "name": ["like", f"%{txt or ''}%"],
											  "account_type": ["not in", ["Receivable", "Payable", "Stock"]]}, pluck="name", order_by="name asc", limit=500)


# --------------------------------------------------------------------------- due payments
def _due_rows(outlet, bill=None):
	return _sql(f"""select b.name, b.posting_date, b.customer, coalesce(c.customer_name, b.customer) customer_name, c.mobile_no, b.payable_amount,
		b.sales_invoice, si.outstanding_amount due, si.due_date from `tabRPOS Bill` b
		join `tabSales Invoice` si on si.name=b.sales_invoice and si.docstatus=1 and si.outstanding_amount > 0.005
		left join `tabCustomer` c on c.name=b.customer
		where b.outlet=%(o)s and b.status in ('Paid', 'Refunded') {"and b.name=%(b)s" if bill else ""}
		and exists(select 1 from `tabRPOS Bill Payment` pm where pm.parent=b.name and pm.parenttype='RPOS Bill' and pm.is_credit=1)
		order by b.posting_date asc, b.creation asc limit 1000""", {"o": outlet, "b": bill})


@frappe.whitelist()
def due_payments():
	_staff(None, CASHIER)
	o = _outlet()
	rows = _due_rows(o.name)
	today = getdate(nowdate())
	for r in rows:
		r.days = (today - getdate(r.posting_date)).days
	return {"rows": rows, "modes": _paid_modes(o), "total": sum(flt(r.due) for r in rows)}


@frappe.whitelist(methods=["POST"])
def collect_due(bill, amount, mode_of_payment, reference=None):
	"""Money received later for a bill put on a customer's account: a Payment Entry against its invoice."""
	staff = _staff(None, CASHIER)
	o = _outlet()
	b = frappe.get_doc("RPOS Bill", bill, for_update=True)  # two tills cannot collect the same due at once
	shift = _cash_guard(o)
	row = next(iter(_due_rows(o.name, bill)), None)
	if not row:
		frappe.throw(_("Nothing is due on bill {0}").format(bill))
	# the rows above are this request's snapshot: compare with what is committed now, and hold it
	live = flt(frappe.db.sql("select outstanding_amount from `tabSales Invoice` where name=%s for update", row.sales_invoice)[0][0])
	if abs(live - flt(row.due)) > 0.005:
		frappe.throw(_("This due was just changed on another till. Open the list again."))
	amount = flt(amount, 2)
	if amount <= 0 or amount > flt(row.due, 2):
		frappe.throw(_("Enter an amount between 0 and {0}").format(frappe.format_value(row.due, {"fieldtype": "Currency"})))
	if mode_of_payment not in _paid_modes(o):
		frappe.throw(_("Choose a payment method"))
	si = frappe.get_doc("Sales Invoice", row.sales_invoice)
	pe = _as_system(_make_payment_entry, si, {"amount": amount, "mode_of_payment": mode_of_payment, "reference": (reference or "").strip() or None}, b)
	doc = frappe.get_doc({
		"doctype": "RPOS Cash Entry", "outlet": o.name, "company": o.company, "entry_type": "Due Collection", "posting_date": nowdate(),
		"mode_of_payment": mode_of_payment, "amount": amount, "reason": _("Due of {0}").format(b.name), "explanation": reference or None, "status": "Posted",
		"shift": shift, "entered_by": staff.name, "bill": b.name, "customer": b.customer, "payment_entry": pe,
	}).insert(ignore_permissions=True)
	_log("Cash Entry", o.name, staff.name, bill=b.name, amount=amount, reason=_("Due collected"), details=f"{doc.name} {pe}")
	return {"entry": doc.name, "payment_entry": pe, "left": flt(flt(row.due) - amount, 2)}


def on_payment_entry_cancel(doc, method=None):
	"""A collected due cancelled in accounting leaves the cash book too, while its shift and day are still open."""
	if not frappe.db.table_exists("RPOS Cash Entry"):
		return
	for e in frappe.get_all("RPOS Cash Entry", filters={"payment_entry": doc.name, "status": "Posted"}, fields=["name", "outlet", "shift", "posting_date", "amount"]):
		closed = _day_closed(e.outlet, e.posting_date) or (e.shift and frappe.db.get_value("RPOS Shift", e.shift, "status") != "Open")
		if not closed:
			frappe.db.set_value("RPOS Cash Entry", e.name, {"status": "Cancelled", "cancel_reason": _("Payment Entry cancelled")})
		_log("Cash Entry", e.outlet, None, amount=-flt(e.amount), details=f"{e.name} {doc.name}",
			 reason=_("Due cancelled after the shift or day was closed") if closed else _("Payment Entry cancelled"))


# --------------------------------------------------------------------------- revenue leakage
@frappe.whitelist()
def controls(from_date=None, to_date=None):
	"""Dashboard panels: where money can leak, what left the drawer, best and slowest dishes."""
	_staff(None, MANAGER)
	o = _outlet()
	f, t = _range(from_date, to_date)
	p = {"o": o.name, "f": f, "t": t, "t1": add_days(t, 1)}
	logs = {r.log_type: r for r in _sql("""select log_type, count(*) n, coalesce(sum(amount), 0) v from `tabRPOS Audit Log`
		where outlet=%(o)s and creation >= %(f)s and creation < %(t1)s group by log_type""", p)}
	kots = cint(frappe.db.sql("""select count(*) from `tabRPOS KOT` where outlet=%(o)s and status='Cancelled' and creation >= %(f)s
		and creation < %(t1)s""", p)[0][0])
	disc = _sql("""select count(*) n, coalesce(sum(discount_amount), 0) v from `tabRPOS Bill` where outlet=%(o)s and status in ('Paid', 'Refunded')
		and discount_amount > 0 and posting_date between %(f)s and %(t)s""", p)[0]

	def log(k):
		r = logs.get(k) or {}
		return {"count": cint(r.get("n")), "amount": flt(r.get("v"))}

	dishes = _sql("""select max(i.item_name) name, sum(i.qty) qty, sum(i.amount) amount from `tabRPOS Bill` b join `tabRPOS Bill Item` i
		on i.parent=b.name and i.parenttype='RPOS Bill' where b.outlet=%(o)s and b.status='Paid' and b.posting_date between %(f)s and %(t)s
		and ifnull(i.menu_item, '')!='' group by i.menu_item order by qty desc, amount desc""", p)
	return {
		"kitchen": [["KOT cancelled", {"count": kots, "amount": None}], ["Items voided", log("Item Void")], ["Orders cancelled", log("Order Cancel")],
					["Tables moved or merged", {"count": log("Table Transfer")["count"] + log("Table Merge")["count"], "amount": None}]],
		"bills": [["Changed after pre-bill", log("Change After Pre-bill")], ["Reprinted", {"count": log("Bill Reprint")["count"], "amount": None}],
				  ["Discounted", {"count": cint(disc.n), "amount": flt(disc.v)}], ["Refunded", log("Bill Refund")]],
		"cash": cash_totals(o.name, f, t), "top": dishes[:5], "low": dishes[5:][-5:][::-1],
		"from_date": str(f), "to_date": str(t),
	}


# --------------------------------------------------------------------------- day end
def _day_figures(o, day):
	p = {"o": o.name, "d": day}
	b = _sql("""select count(*) bill_count, coalesce(sum(grand_total - tax_amount), 0) net_sales, coalesce(sum(tax_amount), 0) tax_amount,
		coalesce(sum(payable_amount), 0) total_sales, coalesce(sum(discount_amount), 0) discounts from `tabRPOS Bill`
		where outlet=%(o)s and status in ('Paid', 'Refunded') and posting_date=%(d)s""", p)[0]
	refunds = flt(frappe.db.sql("""select sum(rf.amount) from `tabRPOS Bill Refund` rf join `tabRPOS Bill` b on b.name=rf.parent and rf.parenttype='RPOS Bill'
		where b.outlet=%(o)s and rf.posting_date=%(d)s""", p)[0][0])
	cash = cash_totals(o.name, day, day)
	variance = flt(frappe.db.sql("""select sum(total_difference) from `tabRPOS Shift` where outlet=%s and status='Closed' and closing_time >= %s
		and closing_time < %s""", (o.name, day, add_days(day, 1)))[0][0])
	pays = _sql("""select pm.mode_of_payment mode, sum(pm.amount) amount from `tabRPOS Bill` b join `tabRPOS Bill Payment` pm on pm.parent=b.name
		and pm.parenttype='RPOS Bill' where b.outlet=%(o)s and b.status in ('Paid', 'Refunded') and b.posting_date=%(d)s
		group by pm.mode_of_payment order by amount desc""", p)
	out = {k: flt(v, 2) for k, v in b.items()}
	out.update({"bill_count": cint(b.bill_count), "refunds": flt(refunds, 2), "expenses": cash["Expense"], "withdrawals": cash["Withdrawal"],
				"top_ups": cash["Top-up"], "due_collected": cash["Due Collection"], "cash_variance": flt(variance, 2)})
	return out, [dict(x) for x in pays]


def _unapproved_shifts(o, day):
	"""Closed shifts whose cash is off by more than the limit, unapproved: the same rule as shifts.close."""
	limit = flt(_settings().get("shift_variance_limit"))
	cash = [p.mode_of_payment for p in o.payment_modes if p.is_cash]
	if not limit or not cash:
		return 0
	return len(frappe.db.sql("""select s.name from `tabRPOS Shift` s join `tabRPOS Shift Payment` p on p.parent=s.name and p.parenttype='RPOS Shift'
		where s.outlet=%s and s.status='Closed' and s.closing_time >= %s and s.closing_time < %s and ifnull(s.variance_approved_by, '')=''
		and p.mode_of_payment in %s group by s.name having abs(sum(p.difference)) > %s""", (o.name, day, add_days(day, 1), cash, limit)))


def _day_checks(o, day):
	"""Checklist rows: level "block" needs a written override, "warn" is only shown and recorded."""
	p = {"o": o.name, "d": day, "d1": add_days(day, 1)}
	n = lambda q: cint(frappe.db.sql(q, p)[0][0])  # noqa: E731
	open_shift = _open_shift(o.name)
	started = open_shift and getdate(frappe.db.get_value("RPOS Shift", open_shift, "opening_time")) <= day
	rows = [
		("orders", "block", _("Unpaid or open orders"), n("""select count(*) from `tabRPOS Order` where outlet=%(o)s and status in ('Open', 'On Hold', 'Billed')
			and posting_date <= %(d)s"""), "orders"),
		("shift", "block", _("Shift still open"), 1 if started else 0, "shift"),
		("variance", "block", _("Closed shifts over the cash difference limit without approval"), _unapproved_shifts(o, day), "shifts"),
		("stock", "block", _("Bills whose ingredients were not taken out of stock"), n("""select count(*) from `tabRPOS Bill` where outlet=%(o)s
			and stock_status='Failed' and status in ('Paid', 'Refunded') and posting_date=%(d)s"""), "stockuse"),
		("delivery", "warn", _("Deliveries not finished"), n("""select count(*) from `tabRPOS Delivery Job` j
			join `tabRPOS Order` od on od.name=j.`order` where j.outlet=%(o)s and od.status!='Cancelled'
			and j.status in ('Assigned', 'Out for Delivery') and j.creation < %(d1)s"""), "deliveries"),
		("accounts", "warn", _("Cash entries not posted to accounts"), n("""select count(*) from `tabRPOS Cash Entry` where outlet=%(o)s and status='Posted'
			and posting_date=%(d)s and entry_type!='Due Collection' and ifnull(journal_entry, '')=''"""), "cashbook"),
		("count", "warn", _("Stock not counted for this day"), 0 if frappe.db.exists("RPOS Stock Count", {"outlet": o.name, "count_date": day,
			"status": ["in", ["Pending Approval", "Approved", "Posted"]]}) else 1, "stockcount"),
		("requests", "warn", _("Material requests waiting for a decision"), n("""select count(*) from `tabRPOS Material Request` where outlet=%(o)s
			and status='Pending'"""), "requests"),
	]
	from restaurant_pos import finance

	rows += finance.day_end_rows(o, day)  # cards, platforms, expiry, suppliers, bank: the checks this list does not have
	return [{"key": k, "level": lv, "label": lab, "count": c, "go": go, "ok": not c} for k, lv, lab, c, go in rows]


@frappe.whitelist()
def day_end(day=None):
	_staff(None, MANAGER)
	o = _outlet()
	day = getdate(day or nowdate())
	if day > getdate(nowdate()):
		frappe.throw(_("This day has not happened yet"))
	figures, pays = _day_figures(o, day)
	closed = _day_closed(o.name, day)
	doc = frappe.get_doc("RPOS Day End", closed).as_dict() if closed else None
	if doc:
		doc["closed_by_name"] = _staff_names([doc.closed_by]).get(doc.closed_by)
		doc["exceptions"] = frappe.parse_json(doc.exceptions or "[]")
		# a bill, refund or cash row dated to this day after it was closed
		doc["changed"] = any(abs(flt(doc.get(k)) - flt(figures[k])) > 0.005 for k in
							 ("bill_count", "total_sales", "refunds", "expenses", "withdrawals", "top_ups", "due_collected"))
	return {"day": str(day), "figures": figures, "payments": pays, "checks": _day_checks(o, day), "closed": doc, "shift": _open_shift(o.name)}


@frappe.whitelist(methods=["POST"])
def close_day(day, notes=None, override_reason=None):
	staff = _staff(None, MANAGER)
	o = _outlet()
	day = getdate(day)
	if day > getdate(nowdate()):
		frappe.throw(_("This day has not happened yet"))
	if _day_closed(o.name, day):
		frappe.throw(_("This day is already closed"))
	failed = [c for c in _day_checks(o, day) if not c["ok"]]
	blocking = [c for c in failed if c["level"] == "block"]
	override_reason = (override_reason or "").strip()
	if blocking and len(override_reason) < 5:
		frappe.throw(_("Resolve these first, or write why the day is closed anyway: {0}").format(", ".join(f"{c['label']} ({c['count']})" for c in blocking)),
					 title=_("Day cannot be closed yet"))
	figures, pays = _day_figures(o, day)
	doc = frappe.get_doc({"doctype": "RPOS Day End", "outlet": o.name, "business_date": day, "closed_by": staff.name, "closed_on": now_datetime(), **figures,
						  "exception_count": len(failed), "override_reason": override_reason if blocking else None,
						  "exceptions": json.dumps([{k: c[k] for k in ("key", "level", "label", "count")} for c in failed]),
						  "payments": json.dumps(pays), "notes": (notes or "").strip() or None}).insert(ignore_permissions=True)
	_log("Day End", o.name, staff.name, staff.name if blocking else None, amount=figures["total_sales"],
		 reason=(_("Closed with override: {0}").format(override_reason) if blocking else _("Day closed"))[:140], details=doc.name)
	from restaurant_pos import finance

	finance.record_day_close(o, day, staff, override_reason if blocking else None)  # detail for head office: report and email
	return doc.name


@frappe.whitelist(methods=["POST"])
def reopen_day(day, reason):
	staff = _staff(None, ("Admin",))
	o = _outlet()
	if len((reason or "").strip()) < 5:
		frappe.throw(_("Please enter a reason"))
	name = _day_closed(o.name, getdate(day))
	if not name:
		frappe.throw(_("This day is not closed"))
	doc = frappe.get_doc("RPOS Day End", name)
	_log("Day End", o.name, staff.name, staff.name, amount=doc.total_sales, reason=_("Reopened: {0}").format(reason.strip())[:140],
		 details=f"{name}, closed by {doc.closed_by} on {doc.closed_on}")
	frappe.delete_doc("RPOS Day End", name, ignore_permissions=True, force=True)
	from restaurant_pos import finance

	finance.record_day_reopened(o, getdate(day), staff, reason.strip())
	return True


@frappe.whitelist()
def day_end_history(start=0):
	_staff(None, MANAGER)
	rows = frappe.get_all("RPOS Day End", filters={"outlet": _outlet().name}, fields=["name", "business_date", "closed_by", "closed_on", "bill_count",
		"total_sales", "expenses", "withdrawals", "cash_variance", "exception_count", "override_reason"], order_by="business_date desc", start=cint(start), limit=60)
	who = _staff_names(r.closed_by for r in rows)
	for r in rows:
		r.closed_by_name = who.get(r.closed_by)
	return rows


# --------------------------------------------------------------------------- riders and deliveries
def _to_collect(o, orders):
	"""{order: what the customer still pays at the door}: the bill when there is one, else dishes + packaging + VAT on top."""
	names = [r.name for r in orders]
	if not names:
		return {}
	billed = dict(frappe.db.sql("""select `order`, sum(if(status='Draft', payable_amount, 0)) from `tabRPOS Bill` where `order` in %s
		and status!='Cancelled' group by `order`""", (names,)))
	on_top = flt(frappe.db.sql("""select sum(rate) from `tabSales Taxes and Charges` where parent=%s and parenttype='Sales Taxes and Charges Template'
		and charge_type='On Net Total' and included_in_print_rate=0""", o.taxes_and_charges or "")[0][0])
	out = {}
	for r in orders:
		if cint(r.external_paid) or r.status not in ACTIVE_ORDER:
			out[r.name] = 0
		else:
			out[r.name] = flt(billed[r.name] if r.name in billed else (flt(r.net_total) + flt(o.packaging_charge)) * (1 + on_top / 100), 2)
	return out


@frappe.whitelist()
def deliveries():
	"""Delivery orders of the last day with their rider; the POS's own riders, not the delivery apps'."""
	_staff(None, WAITER)
	o = _outlet()
	rows = _sql("""select o.name, o.customer, o.delivery_address, o.net_total, o.status, o.creation, o.channel_name, o.channel_display_id, o.external_paid,
		c.mobile_no, j.name job, j.rider, j.status job_status, j.cash_to_collect, j.assigned_on, j.dispatched_on, j.completed_on, j.received_by, j.fail_reason
		from `tabRPOS Order` o left join `tabRPOS Delivery Job` j on j.`order`=o.name left join `tabCustomer` c on c.name=o.customer
		where o.outlet=%(o)s and o.order_type='Delivery' and o.status!='Cancelled'
		and (o.creation >= %(since)s or j.status in ('Assigned', 'Out for Delivery') or o.status in ('Open', 'On Hold', 'Billed'))
		order by o.creation desc limit 200""", {"o": o.name, "since": add_days(now_datetime(), -1)})
	riders = frappe.get_all("RPOS Rider", filters={"outlet": o.name}, order_by="rider_name asc",
							fields=["name", "rider_name", "phone", "vehicle_no", "disabled", "rider_type", "partner", "on_shift"])
	stages = {}
	if rows:
		for k in _sql("select `order`, status from `tabRPOS KOT` where `order` in %(n)s and status!='Cancelled'", {"n": [r.name for r in rows]}):
			stages.setdefault(k.order, []).append(k.status)
	load, due = {}, _to_collect(o, rows)
	for r in rows:
		r.to_collect = due[r.name]
		r.stage = _stage(stages.get(r.name, []))
		if r.job_status in ("Assigned", "Out for Delivery"):
			load[r.rider] = load.get(r.rider, 0) + 1
	from restaurant_pos import delivery

	extra, cash = delivery.details([r.name for r in rows]), delivery.cash_with_riders(o.name)
	for r in rows:
		r.update(extra.get(r.name) or {})
	for r in riders:
		r["active"] = load.get(r.name, 0)
		r["cash_to_hand_in"] = flt(cash.get(r.name))
	return {"rows": rows, "riders": riders, "server_time": now_datetime(), "proof": _settings().get("delivery_proof") or "None"}


@frappe.whitelist(methods=["POST"])
def save_rider(rider_name, phone=None, vehicle_no=None, disabled=0, name=None, rider_type=None, partner=None, on_shift=None):
	_staff(None, MANAGER)
	o = _outlet()
	if not (rider_name or "").strip():
		frappe.throw(_("Enter the rider's name"))
	doc = frappe.get_doc("RPOS Rider", name) if name else frappe.new_doc("RPOS Rider")
	if name and doc.outlet != o.name:
		frappe.throw(_("Not found"))
	doc.update({"outlet": o.name, "rider_name": rider_name.strip()[:140], "phone": (phone or "").strip()[:40] or None,
				"vehicle_no": (vehicle_no or "").strip()[:40] or None, "disabled": cint(disabled)})
	if rider_type in ("In-house", "Delivery partner"):
		doc.update({"rider_type": rider_type, "partner": (partner or "").strip()[:140] or None})
	if on_shift is not None:
		doc.on_shift = cint(on_shift)
	doc.save(ignore_permissions=True)
	return doc.name


@frappe.whitelist(methods=["POST"])
def assign_rider(order, rider):
	staff = _staff(None, CASHIER)
	o = _outlet()
	od = frappe.get_doc("RPOS Order", order, for_update=True)
	if od.outlet != o.name or od.order_type != "Delivery" or od.status == "Cancelled":
		frappe.throw(_("This is not an active delivery order"))
	if not frappe.db.exists("RPOS Rider", {"name": rider, "outlet": o.name, "disabled": 0}):
		frappe.throw(_("Choose a rider"))
	name = frappe.db.get_value("RPOS Delivery Job", {"order": order}, "name")
	job = frappe.get_doc("RPOS Delivery Job", name) if name else frappe.new_doc("RPOS Delivery Job")
	if name and job.status in ("Out for Delivery", "Delivered"):
		frappe.throw(_("This order is already {0}").format(_(job.status)))
	job.update({"outlet": o.name, "order": order, "rider": rider, "status": "Assigned", "assigned_on": now_datetime(), "assigned_by": staff.name,
				"dispatched_on": None, "completed_on": None, "fail_reason": None, "received_by": None,
				"cash_to_collect": _to_collect(o, [od])[od.name]})
	job.save(ignore_permissions=True)
	from restaurant_pos import delivery

	delivery.follow_job(job, staff.name)
	_publish(o.name, "delivery", by=staff.name)
	return job.name


NEXT_JOB = {"Assigned": ("Out for Delivery",), "Out for Delivery": ("Delivered", "Failed"), "Failed": (), "Delivered": ()}


def set_job_status(j, status, note=None):
	"""Move a delivery: from the Deliveries screen (move_delivery) or from the rider's own page (delivery.rider_update)."""
	j.status = status
	if status == "Out for Delivery":
		j.dispatched_on = now_datetime()
		j.cash_to_collect = _to_collect(_outlet(j.outlet), [frappe.get_doc("RPOS Order", j.order)])[j.order]
		for k in frappe.get_all("RPOS KOT", filters={"order": j.order, "status": "Ready"}, pluck="name"):
			# leaves the kitchen screen; tells the delivery app too. The rider's page has no login: it runs as the system there
			if frappe.session.user == "Guest":
				_as_system(set_kot_status, None, k, "Served")
			else:
				set_kot_status(None, k, "Served")
	elif status in ("Delivered", "Failed"):
		j.completed_on = now_datetime()
		j.update({"received_by": note or None} if status == "Delivered" else {"fail_reason": note})
	j.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def move_delivery(job, status, note=None, code=None, photo=None, cash_collected=None):
	staff = _staff(None, CASHIER)
	j = frappe.get_doc("RPOS Delivery Job", job, for_update=True)
	if j.outlet != _outlet().name:
		frappe.throw(_("Not found"))
	if status not in NEXT_JOB.get(j.status, ()):
		frappe.throw(_("A delivery that is {0} cannot become {1}").format(_(j.status), _(status)))
	note = (note or "").strip()[:140]
	if status == "Failed" and not note:
		frappe.throw(_("Please enter a reason"))
	from restaurant_pos import delivery

	set_job_status(j, status, note)
	delivery.follow_job(j, staff.name, note, code, photo, cash_collected, manager=staff.role_type in MANAGER)
	if status == "Failed":
		_log("Delivery", j.outlet, staff.name, order=j.order, amount=j.cash_to_collect, reason=note, details=j.name)
	_publish(j.outlet, "delivery", by=staff.name)
	return True
