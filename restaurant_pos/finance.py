"""Cash, bank, budgets and the day-end close (blueprint 6.1, 6.2, 7). Rules: finance_core.py (no Frappe, unit tested).

Petty cash   RPOS Cash Movement: Expense / Pay In / Pay Out / Bank Deposit from the drawer of the open shift. Posted at
             once as a Journal Entry against the cash method's account; the shift's expected cash moves with it. A
             cashier's expense or pay-out above Settings.petty_cash_pin_above needs a Manager PIN.
Bank         RPOS Bank Line: a bank statement (CSV) is imported once (import key), then matched automatically against
             what the books expect on the bank account (deposits, platform payouts, supplier payments: GL entries) and the
             POS card takings per day and method (settled with the fee as Bank Charges). What is left is the unmatched
             queue: match by hand, book as a bank charge / other income / expense, or ignore with a note.
Budgets      RPOS Outlet Budget per outlet and month (net sales, food cost, labour, other expenses, petty cash), against
             the P&L actuals in the Budget vs actual report (finance_reports.py).
Day close    RPOS Day Close per outlet and business date: nine areas of checks (sales, cash, cards, platforms, stock,
             suppliers, accounts) run again at the moment of closing. Exceptions block the close unless an Admin (or a
             Manager when the setting allows) gives a reason: audit "Day Close Override". The summary goes to the
             head-office recipients; a daily job sends the consolidated summary of yesterday for all outlets.
"""

import json

import frappe
from frappe import _
from frappe.utils import (
	add_days,
	cint,
	date_diff,
	flt,
	get_first_day,
	get_last_day,
	getdate,
	now_datetime,
	nowdate,
)

from restaurant_pos import finance_core as core
from restaurant_pos.api import (
	ADMIN,
	CASHIER,
	MANAGER,
	_as_system,
	_json,
	_log,
	_log_type_ready,
	_open_shift,
	_outlet,
	_publish,
	_settings,
	_staff,
	_verify_manager,
)

EXPENSE_CATEGORIES = {  # category shown on the screen -> chart of accounts key (ksa.coa)
	"Supplies": "petty_cash", "Repairs & maintenance": "repairs", "Cleaning & hygiene": "cleaning", "Transport & fuel": "transport",
	"Utilities": "utilities", "Delivery riders": "delivery_cost", "Staff welfare": "staff_meals", "Other": "petty_cash",
}


def schema_ready():
	return frappe.db.table_exists("RPOS Day Close") and frappe.db.table_exists("RPOS Cash Movement")


def _need_schema():
	if not schema_ready():
		frappe.throw(_("Run bench migrate to finish installing cash, bank and day-end features"))


def _cash_mode(o):
	return next((p.mode_of_payment for p in o.payment_modes if p.is_cash), None)


def _account(company, key):
	from restaurant_pos.ksa import coa

	name = coa.account(company, key, False)
	if not name and key in coa.SPEC:
		name = coa._create(company, coa.SPEC[key], [])
	if not name:
		frappe.throw(_("{0} has no account for {1}: an Admin adds it in Masters > Saudi setup").format(company, key))
	return name


def _je(company, rows, remark, posting_date=None, cheque_no=None):
	from restaurant_pos.ksa.posting import _je as post

	return post(company, rows, remark, posting_date, cheque_no)


def _row(account, debit=0, credit=0, cost_center=None):
	return {"account": account, "debit_in_account_currency": flt(debit, 2), "credit_in_account_currency": flt(credit, 2),
			"cost_center": cost_center}


# =========================================================================== petty cash
def shift_movements(shift):
	"""Net effect on the drawer of the cash movements made during a shift (used by shifts.expected)."""
	if not shift or not frappe.db.table_exists("RPOS Cash Movement"):
		return 0.0
	rows = frappe.get_all("RPOS Cash Movement", filters={"shift": shift, "status": ["in", ["Posted", "Pending Approval"]]},
						  fields=["movement_type", "amount", "status"])
	return core.net_drawer(rows)


def _drawer_cash(o, shift):
	from restaurant_pos import shifts

	if not shift:
		return None
	s = frappe.get_doc("RPOS Shift", shift)
	rows, _t = shifts.expected(s, o)
	mode = _cash_mode(o)
	return next((r["expected_amount"] for r in rows if r["mode_of_payment"] == mode), None)


def _post_movement(doc, o):
	company = o.company
	cash = _account(company, "cash") if not doc.mode_of_payment else None
	if doc.mode_of_payment:
		from restaurant_pos.api import mode_account

		cash = mode_account(doc.mode_of_payment, company)
	cc = o.cost_center
	amt, tax = flt(doc.amount, 2), flt(doc.tax_amount, 2)
	remark = f"RPOS {doc.movement_type} {doc.name}: {doc.description or doc.category or ''} {doc.party or ''}".strip()[:500]
	if doc.movement_type == "Expense":
		rows = [_row(doc.account, amt - tax, cost_center=cc), _row(_account(company, "input_vat"), tax, cost_center=cc) if tax else None,
				_row(cash, credit=amt, cost_center=cc)]
	elif doc.movement_type == "Pay Out":
		rows = [_row(doc.account, amt, cost_center=cc), _row(cash, credit=amt, cost_center=cc)]
	elif doc.movement_type == "Pay In":
		rows = [_row(cash, amt, cost_center=cc), _row(doc.account, credit=amt, cost_center=cc)]
	else:  # Bank Deposit
		rows = [_row(doc.account, amt, cost_center=cc), _row(cash, credit=amt, cost_center=cc)]
	return _je(company, [r for r in rows if r], remark, doc.posting_date, doc.reference)


def _finish_movement(doc, o):
	frappe.db.savepoint("rpos_cash_movement")
	try:
		doc.journal_entry = _as_system(_post_movement, doc, o)
		doc.status = "Posted"
		doc.error = None
	except Exception as e:
		frappe.db.rollback(save_point="rpos_cash_movement")
		doc.status = "Failed"
		doc.error = str(e)[:1000]
		frappe.log_error(title=f"Restaurant POS: cash movement {doc.name}")
	doc.save(ignore_permissions=True)


@frappe.whitelist()
def cash_form():
	"""What the cash in / out form needs: the open shift, drawer cash, categories, bank accounts."""
	staff = _staff(None, CASHIER)
	_need_schema()
	o = _outlet()
	shift = _open_shift(o.name)
	banks = frappe.get_all("Account", filters={"company": o.company, "account_type": "Bank", "is_group": 0, "disabled": 0},
						   fields=["name", "account_name"], order_by="account_number asc, name asc")
	return {"shift": shift, "drawer_cash": _drawer_cash(o, shift) if staff.role_type in MANAGER or not cint(_settings().get("blind_shift_close")) else None,
			"cash_mode": _cash_mode(o), "categories": list(EXPENSE_CATEGORIES), "banks": banks,
			"pin_above": flt(_settings().get("petty_cash_pin_above")), "role": staff.role_type,
			"recent": list_movements(limit=20, _checked=True)}


@frappe.whitelist(methods=["POST"])
def record_movement(movement_type, amount, category=None, description=None, party=None, reference=None, tax_amount=0,
					bank_account=None, account=None, manager_pin=None, attachment=None):
	"""A cashier records cash leaving or entering the drawer. Posted at once (Journal Entry)."""
	staff = _staff(None, CASHIER)
	_need_schema()
	o = _outlet()
	shift = _open_shift(o.name)
	if not shift and movement_type != "Bank Deposit":
		frappe.throw(_("Open a shift first: cash in and out belongs to the drawer of a shift"))
	limit = flt(_settings().get("petty_cash_pin_above"))
	approver = None
	if manager_pin:
		approver = _verify_manager(manager_pin, staff)
	drawer = _drawer_cash(o, shift) if shift else None
	problem = core.movement_problem(movement_type, amount, tax_amount, staff.role_type, limit, bool(approver), drawer)
	if problem == "needs_pin":
		return {"needs_approval": True, "limit": limit}
	if problem:
		frappe.throw(_(problem))
	if movement_type in ("Expense", "Pay Out") and not (description or "").strip():
		frappe.throw(_("Write what the money was for"))
	if movement_type == "Expense":
		acc = account if account and staff.role_type in ADMIN else _account(o.company, EXPENSE_CATEGORIES.get(category or "Other", "petty_cash"))
	elif movement_type in ("Pay In", "Pay Out"):
		acc = account if account and staff.role_type in ADMIN else _account(o.company, "owner_current")
	else:
		acc = bank_account or _account(o.company, "bank")
		if frappe.db.get_value("Account", acc, "account_type") != "Bank":
			frappe.throw(_("Choose a bank account for the deposit"))
	doc = frappe.get_doc({
		"doctype": "RPOS Cash Movement", "outlet": o.name, "movement_type": movement_type, "posting_date": nowdate(),
		"amount": flt(amount, 2), "tax_amount": flt(tax_amount, 2), "mode_of_payment": _cash_mode(o), "shift": shift,
		"category": category if movement_type == "Expense" else None, "account": acc, "party": (party or "").strip()[:140] or None,
		"reference": (reference or "").strip()[:140] or None, "description": (description or "").strip()[:1000] or None,
		"attachment": attachment or None, "staff": staff.name, "approved_by": approver or (staff.name if staff.role_type in MANAGER else None),
		"status": "Pending Approval",
	}).insert(ignore_permissions=True)
	_finish_movement(doc, o)
	if _log_type_ready("Cash Movement"):
		_log("Cash Movement", o.name, staff.name, approver, amount=doc.amount, reason=movement_type,
			 details=f"{doc.name} {doc.category or ''} {doc.description or ''} {doc.party or ''}"[:500])
	if doc.status == "Failed":
		frappe.msgprint(_("Saved, but the accounting entry failed: {0}. It is retried from Masters > Petty cash.").format(doc.error),
						indicator="orange")
	return doc.as_dict()


@frappe.whitelist(methods=["POST"])
def retry_movement(name):
	_staff(None, MANAGER)
	doc = frappe.get_doc("RPOS Cash Movement", name)
	if doc.status != "Failed":
		frappe.throw(_("{0} is {1}").format(name, _(doc.status)))
	_finish_movement(doc, _outlet(doc.outlet))
	return doc.as_dict()


@frappe.whitelist(methods=["POST"])
def reverse_movement(name, reason):
	"""Admin: undo a cash movement recorded by mistake (cancels its Journal Entry)."""
	staff = _staff(None, ADMIN)
	doc = frappe.get_doc("RPOS Cash Movement", name, for_update=True)
	if doc.status not in ("Posted", "Failed") or not (reason or "").strip():
		frappe.throw(_("Give a reason; only posted or failed entries can be reversed"))
	if doc.bank_line:
		frappe.throw(_("This deposit is matched to the bank statement: unmatch it first"))
	if doc.journal_entry:
		_as_system(lambda: frappe.get_doc("Journal Entry", doc.journal_entry).cancel())
	doc.status = "Rejected"
	doc.error = f"Reversed by {staff.name}: {reason}"[:1000]
	doc.save(ignore_permissions=True)
	_log("Cash Movement", doc.outlet, staff.name, amount=-flt(doc.amount), reason=_("Reversed"), details=f"{doc.name}: {reason}"[:500])
	return doc.as_dict()


@frappe.whitelist()
def list_movements(from_date=None, to_date=None, limit=200, _checked=False):
	if not _checked:
		_staff(None, CASHIER)
	if not schema_ready():
		return []
	f = {"outlet": _outlet().name}
	if from_date or to_date:
		f["posting_date"] = ["between", [from_date or "2000-01-01", to_date or nowdate()]]
	return frappe.get_all("RPOS Cash Movement", filters=f, order_by="creation desc", limit=cint(limit) or 200,
						  fields=["name", "movement_type", "posting_date", "amount", "tax_amount", "category", "party", "description",
								  "reference", "status", "staff", "approved_by", "journal_entry", "shift", "error", "bank_line", "creation"])


# =========================================================================== bank statements
def _bank_accounts(o):
	return frappe.get_all("Account", filters={"company": o.company, "account_type": "Bank", "is_group": 0, "disabled": 0}, pluck="name")


def _card_modes(o):
	"""Card / wallet methods (not cash, not house credit) and their clearing accounts."""
	from restaurant_pos.api import mode_account

	out = {}
	for p in o.payment_modes:
		if p.is_cash or p.is_credit:
			continue
		try:
			out[p.mode_of_payment] = mode_account(p.mode_of_payment, o.company)
		except Exception:
			continue
	return out


def _matched_keys(o):
	return set(frappe.get_all("RPOS Bank Line", filters={"outlet": o.name, "status": "Matched"}, pluck="matched_name"))


def _candidates(o, bank_account, start, end):
	"""What the books expect on the bank account between start and end: GL entries (deposits, payouts, supplier
	payments) and the POS card takings per day and method that are not on the bank account yet."""
	used = _matched_keys(o)
	out = []
	for g in frappe.db.sql("""select voucher_type, voucher_no, posting_date, sum(debit - credit) amount from `tabGL Entry`
		where account=%s and is_cancelled=0 and posting_date between %s and %s group by voucher_type, voucher_no, posting_date""",
						   (bank_account, start, end), as_dict=True):
		key = f"{g.voucher_type}|{g.voucher_no}"
		if key not in used and abs(flt(g.amount)) >= 0.005:
			out.append({"key": key, "date": g.posting_date, "amount": flt(g.amount, 2), "kind": "book",
						"label": f"{_(g.voucher_type)} {g.voucher_no}"})
	modes = {m: a for m, a in _card_modes(o).items() if a != bank_account}
	if modes:
		for r in frappe.db.sql("""select b.posting_date d, bp.mode_of_payment m, sum(bp.amount) amount
			from `tabRPOS Bill Payment` bp join `tabRPOS Bill` b on b.name=bp.parent and bp.parenttype='RPOS Bill'
			where b.outlet=%s and b.status in ('Paid', 'Refunded') and b.posting_date between %s and %s and bp.mode_of_payment in %s
			group by b.posting_date, bp.mode_of_payment""", (o.name, add_days(start, -4), end, tuple(modes)), as_dict=True):
			key = f"card|{r.m}|{r.d}"
			if key not in used and flt(r.amount) > 0:
				out.append({"key": key, "date": add_days(r.d, 1), "amount": flt(r.amount, 2), "kind": "card",
							"label": _("{0} takings of {1}").format(r.m, r.d), "mode": r.m, "account": modes[r.m], "day": str(r.d)})
	return out


def _apply_match(o, line, cand, fee, staff):
	"""Mark a bank line matched; a card settlement is booked now (bank + fee / card clearing)."""
	line.status = "Matched"
	line.matched_name = cand["key"]
	line.matched_doctype = cand["key"].split("|")[0]
	line.match_kind = cand.get("label")
	line.matched_by = staff.name if staff else None
	line.matched_on = now_datetime()
	if cand.get("kind") == "card":
		fee = flt(fee, 2)
		rows = [_row(line.bank_account, flt(line.amount, 2), cost_center=o.cost_center),
				_row(_account(o.company, "bank_charges"), fee, cost_center=o.cost_center) if fee else None,
				_row(cand["account"], credit=flt(line.amount, 2) + fee, cost_center=o.cost_center)]
		line.fee_amount = fee
		line.fee_journal = _as_system(_je, o.company, [r for r in rows if r],
									  f"RPOS card settlement {cand['mode']} {cand['day']} ({line.name})", line.line_date, line.reference)
	else:
		vt, vn = cand["key"].split("|", 1)
		if vt in ("Journal Entry", "Payment Entry") and frappe.get_meta(vt).has_field("clearance_date"):
			frappe.db.set_value(vt, vn, "clearance_date", line.line_date, update_modified=False)
		cm = frappe.db.get_value("RPOS Cash Movement", {"journal_entry": vn}, "name") if vt == "Journal Entry" else None
		if cm:
			frappe.db.set_value("RPOS Cash Movement", cm, "bank_line", line.name, update_modified=False)
	line.save(ignore_permissions=True)


def _auto_match(o, bank_account, staff=None):
	lines = frappe.get_all("RPOS Bank Line", filters={"outlet": o.name, "bank_account": bank_account, "status": "Unmatched"},
						   fields=["name", "line_date", "amount"])
	if not lines:
		return 0
	days = cint(_settings().get("bank_match_days") or 3)
	start = add_days(min(getdate(x.line_date) for x in lines), -days - 1)
	end = add_days(max(getdate(x.line_date) for x in lines), days + 1)
	cands = _candidates(o, bank_account, start, end)
	by_key = {c["key"]: c for c in cands}
	made = core.match_bank([dict(x) for x in lines], cands, days, flt(_settings().get("bank_fee_tolerance") or 0))
	for m in made:
		_apply_match(o, frappe.get_doc("RPOS Bank Line", m["line"]), by_key[m["key"]], m["fee"], staff)
	return len(made)


@frappe.whitelist(methods=["POST"])
def import_statement(text, bank_account=None):
	"""Import a bank statement CSV for this outlet's bank account; then match automatically."""
	staff = _staff(None, MANAGER)
	_need_schema()
	o = _outlet()
	bank_account = bank_account or _account(o.company, "bank")
	if bank_account not in _bank_accounts(o):
		frappe.throw(_("{0} is not a bank account of {1}").format(bank_account, o.company))
	rows = core.parse_statement(text)
	if not rows:
		frappe.throw(_("No lines found. The file needs a header with Date, Description and Amount (or Debit and Credit)."))
	added = dup = 0
	for r in rows:
		key = core.import_key(o.name, r)
		if frappe.db.exists("RPOS Bank Line", {"import_key": key}):
			dup += 1
			continue
		frappe.get_doc(dict(r, doctype="RPOS Bank Line", outlet=o.name, bank_account=bank_account, status="Unmatched",
							import_key=key)).insert(ignore_permissions=True)
		added += 1
	matched = _auto_match(o, bank_account, staff)
	if _log_type_ready("Bank Match"):
		_log("Bank Match", o.name, staff.name, amount=sum(flt(r["amount"]) for r in rows),
			 details=f"Statement {bank_account}: {added} new, {dup} already there, {matched} matched"[:500])
	return {"added": added, "duplicates": dup, "matched": matched, "queue": bank_queue(bank_account, _checked=True)}


@frappe.whitelist()
def bank_queue(bank_account=None, show_all=0, _checked=False):
	"""Unmatched bank lines with what they could be, and the book entries the bank has not shown yet."""
	if not _checked:
		_staff(None, MANAGER)
	if not schema_ready():
		return {"ready": 0}
	o = _outlet()
	banks = frappe.get_all("Account", filters={"name": ["in", _bank_accounts(o) or [""]]}, fields=["name", "account_name"])
	bank_account = bank_account or (_account(o.company, "bank") if banks else None)
	f = {"outlet": o.name, "bank_account": bank_account}
	if not cint(show_all):
		f["status"] = "Unmatched"
	lines = frappe.get_all("RPOS Bank Line", filters=f, order_by="line_date desc", limit=500,
						   fields=["name", "line_date", "amount", "description", "reference", "status", "match_kind", "fee_amount", "note"])
	days = cint(_settings().get("bank_match_days") or 3)
	today = getdate(nowdate())
	cands = _candidates(o, bank_account, add_days(today, -60), today) if bank_account else []
	for ln in lines:
		if ln.status == "Unmatched":
			ln.options = [c for c in cands if abs(date_diff(c["date"], ln.line_date)) <= days + 7
						  and (abs(flt(c["amount"]) - flt(ln.amount)) < 0.005 or (c["kind"] == "card" and 0 < flt(ln.amount) < flt(c["amount"]) <= flt(ln.amount) * 1.2))][:6]
	unbanked = [c for c in cands if date_diff(today, c["date"]) > days]
	return {"ready": 1, "banks": banks, "bank_account": bank_account, "lines": lines, "unbanked": unbanked[:200],
			"unmatched_total": sum(flt(x.amount) for x in lines if x.status == "Unmatched")}


@frappe.whitelist(methods=["POST"])
def match_line(name, key, bank_account=None):
	staff = _staff(None, MANAGER)
	o = _outlet()
	line = frappe.get_doc("RPOS Bank Line", name, for_update=True)
	if line.outlet != o.name or line.status != "Unmatched":
		frappe.throw(_("This line is not open for matching"))
	day = getdate(line.line_date)
	cand = next((c for c in _candidates(o, line.bank_account, add_days(day, -45), add_days(day, 10)) if c["key"] == key), None)
	if not cand:
		frappe.throw(_("That entry is already matched or not on this bank account"))
	fee = 0.0
	if cand["kind"] == "card":
		fee = flt(cand["amount"]) - flt(line.amount)
		if fee < -0.005:
			frappe.throw(_("The bank received more than the card takings: book the difference separately"))
	elif abs(flt(cand["amount"]) - flt(line.amount)) >= 0.005:
		frappe.throw(_("The amounts differ: {0} against {1}").format(cand["amount"], line.amount))
	_apply_match(o, line, cand, max(fee, 0), staff)
	_log("Bank Match", o.name, staff.name, amount=line.amount, details=f"{line.name} matched by hand to {key}"[:500])
	return line.as_dict()


@frappe.whitelist(methods=["POST"])
def book_line(name, account, note=None):
	"""A bank line the books do not have yet (bank charge, interest, a transfer): post it against `account`."""
	staff = _staff(None, ADMIN)
	o = _outlet()
	line = frappe.get_doc("RPOS Bank Line", name, for_update=True)
	if line.outlet != o.name or line.status != "Unmatched":
		frappe.throw(_("This line is not open for matching"))
	if not frappe.db.exists("Account", {"name": account, "company": o.company, "is_group": 0}):
		frappe.throw(_("Choose an account of {0}").format(o.company))
	a = flt(line.amount, 2)
	rows = [_row(line.bank_account, a if a > 0 else 0, -a if a < 0 else 0, o.cost_center),
			_row(account, -a if a < 0 else 0, a if a > 0 else 0, o.cost_center)]
	je = _as_system(_je, o.company, rows, f"RPOS bank line {line.name}: {line.description or ''} {note or ''}"[:500], line.line_date, line.reference)
	line.update({"status": "Matched", "matched_doctype": "Journal Entry", "matched_name": f"Journal Entry|{je}", "fee_journal": je,
				 "match_kind": _("Booked to {0}").format(account), "matched_by": staff.name, "matched_on": now_datetime(),
				 "note": (note or "")[:1000] or None})
	line.save(ignore_permissions=True)
	_log("Bank Match", o.name, staff.name, amount=a, details=f"{line.name} booked to {account}: {je}"[:500])
	return line.as_dict()


@frappe.whitelist()
def find_accounts(q):
	"""Ledger accounts of the outlet's company whose name or number contains q (at most 10)."""
	_staff(None, ADMIN)
	o = _outlet()
	q = f"%{(q or '').strip()}%"
	return frappe.db.sql("""select name, account_name from `tabAccount` where company=%s and is_group=0 and disabled=0
		and (account_name like %s or account_number like %s or name like %s) order by name limit 10""", (o.company, q, q, q), as_dict=True)


@frappe.whitelist(methods=["POST"])
def ignore_line(name, note):
	staff = _staff(None, MANAGER)
	line = frappe.get_doc("RPOS Bank Line", name)
	if line.outlet != _outlet().name:
		frappe.throw(_("Not this outlet's line"))
	if not (note or "").strip():
		frappe.throw(_("Write why the line is ignored"))
	line.update({"status": "Ignored", "note": note[:1000], "matched_by": staff.name, "matched_on": now_datetime()})
	line.save(ignore_permissions=True)
	return line.as_dict()


@frappe.whitelist(methods=["POST"])
def unmatch_line(name):
	"""Admin: undo a match (a booked card settlement or line entry is cancelled)."""
	staff = _staff(None, ADMIN)
	line = frappe.get_doc("RPOS Bank Line", name, for_update=True)
	if line.status != "Matched":
		frappe.throw(_("This line is not matched"))
	# a card settlement or a booked line made its own Journal Entry (fee_journal): cancel it; other matches only clear
	if line.fee_journal and frappe.db.get_value("Journal Entry", line.fee_journal, "docstatus") == 1:
		_as_system(lambda: frappe.get_doc("Journal Entry", line.fee_journal).cancel())
	vt, _sep, vn = (line.matched_name or "").partition("|")
	if vt in ("Journal Entry", "Payment Entry") and vn != line.fee_journal and frappe.get_meta(vt).has_field("clearance_date"):
		frappe.db.set_value(vt, vn, "clearance_date", None, update_modified=False)
	cm = frappe.db.get_value("RPOS Cash Movement", {"bank_line": line.name}, "name")
	if cm:
		frappe.db.set_value("RPOS Cash Movement", cm, "bank_line", None, update_modified=False)
	line.update({"status": "Unmatched", "matched_doctype": None, "matched_name": None, "match_kind": None, "fee_amount": 0,
				 "fee_journal": None, "note": f"Unmatched by {staff.name}"})
	line.save(ignore_permissions=True)
	return line.as_dict()


# =========================================================================== budgets
BUDGET_KEYS = ("net_sales", "food_cost", "labor_cost", "other_expenses", "petty_cash")


@frappe.whitelist()
def list_budgets():
	_staff(None, MANAGER)
	if not schema_ready():
		return {"ready": 0}
	o = _outlet()
	month = get_first_day(getdate(nowdate()))
	rows = frappe.get_all("RPOS Outlet Budget", filters={"outlet": o.name}, fields=["name", "month", *BUDGET_KEYS, "notes"],
						  order_by="month desc", limit=24)
	cur = next((r for r in rows if getdate(r.month) == month), None)
	return {"ready": 1, "rows": rows, "month": month, "current": budget_vs_actual(o, month, cur) if cur else None}


@frappe.whitelist(methods=["POST"])
def save_outlet_budget(month, values, notes=None, name=None):
	_staff(None, ADMIN)
	_need_schema()
	o = _outlet()
	first = get_first_day(getdate(month))
	dup = frappe.db.get_value("RPOS Outlet Budget", {"outlet": o.name, "month": first, "name": ["!=", name or ""]}, "name")
	if dup:
		frappe.throw(_("This month already has a budget: {0}").format(dup))
	vals = _json(values, {})
	doc = frappe.get_doc("RPOS Outlet Budget", name) if name else frappe.new_doc("RPOS Outlet Budget")
	doc.update({"outlet": o.name, "month": first, "notes": (notes or "").strip() or None,
				**{k: max(flt(vals.get(k)), 0) for k in BUDGET_KEYS}})
	doc.flags.ignore_permissions = True
	doc.save()
	return doc.name


@frappe.whitelist(methods=["POST"])
def delete_outlet_budget(name):
	_staff(None, ADMIN)
	frappe.delete_doc("RPOS Outlet Budget", name, ignore_permissions=True)
	return True


def actuals(outlets, f, t):
	"""Net sales, food cost (incl. waste), labour, other expenses and petty cash of `outlets` between f and t."""
	from restaurant_pos import pnl

	o = outlets[0]
	fv = pnl.defaults(o)
	book = pnl._compute(outlets, f, t, fv)
	tot = {}
	for (line, _o, _d), v in book.v.items():
		tot[line] = tot.get(line, 0) + v
	rev = sum(tot.get(k, 0) for k, _s in pnl.REV)
	other = sum(v for k, v in tot.items() if k.startswith("acct:"))
	petty = flt(frappe.db.sql("""select coalesce(sum(amount - ifnull(tax_amount, 0)), 0) from `tabRPOS Cash Movement`
		where outlet in %s and movement_type='Expense' and status='Posted' and posting_date between %s and %s""",
							  (tuple(x.name for x in outlets), f, t))[0][0]) if frappe.db.table_exists("RPOS Cash Movement") else 0
	return {"net_sales": flt(rev, 2), "food_cost": flt(tot.get("food", 0) + tot.get("waste", 0), 2),
			"labor_cost": flt(tot.get("labor", 0), 2), "other_expenses": flt(other, 2), "petty_cash": flt(petty, 2)}


def budget_vs_actual(o, month, budget):
	first, last = get_first_day(month), get_last_day(month)
	today = getdate(nowdate())
	upto = min(last, today) if first <= today else last
	share = 1.0 if today > last else max(date_diff(upto, first) + 1, 0) / (date_diff(last, first) + 1)
	act = actuals([o], first, upto) if first <= today else dict.fromkeys(BUDGET_KEYS, 0)
	return {k: core.budget_line(k, budget.get(k), act.get(k), share) for k in BUDGET_KEYS} | {"elapsed": round(share * 100)}


# =========================================================================== day close
def _sql1(q, p):
	r = frappe.db.sql(q, p, as_dict=True)
	return r[0] if r else frappe._dict()


def _figures(o, day):
	b = _sql1("""select count(*) n, coalesce(sum(net_total), 0) net, coalesce(sum(tax_amount), 0) tax,
		coalesce(sum(discount_amount), 0) disc from `tabRPOS Bill` where outlet=%s and posting_date=%s and status in ('Paid', 'Refunded')""",
			  (o.name, day))
	voids = flt(frappe.db.sql("""select coalesce(sum(amount), 0) from `tabRPOS Audit Log` where outlet=%s and date(creation)=%s
		and log_type in ('Item Void', 'Order Cancel', 'Bill Cancel')""", (o.name, day))[0][0])
	refunds = flt(frappe.db.sql("""select coalesce(sum(rf.amount), 0) from `tabRPOS Bill Refund` rf join `tabRPOS Bill` b on b.name=rf.parent
		where rf.parenttype='RPOS Bill' and b.outlet=%s and date(rf.creation)=%s""", (o.name, day))[0][0])
	shifts = frappe.get_all("RPOS Shift", filters={"outlet": o.name, "opening_time": ["between", [f"{day} 00:00:00", f"{day} 23:59:59"]]},
							fields=["name", "status", "total_difference", "variance_approved_by", "opening_time"])
	return {"bills": cint(b.n), "net_sales": flt(b.net, 2), "tax_amount": flt(b.tax, 2), "discounts": flt(b.disc, 2), "voids": flt(voids, 2),
			"refunds": flt(refunds, 2), "shifts": shifts, "cash_variance": flt(sum(flt(s.total_difference) for s in shifts if s.status == "Closed"), 2)}


def day_checks(o, day):
	"""Every day-end check of blueprint 7 for one outlet and business date -> (checks, figures)."""
	C = core.check
	day = getdate(day)
	fig = _figures(o, day)
	out = []
	s = _settings()
	# 1 sales closing
	open_orders = frappe.db.sql("""select count(*) from `tabRPOS Order` where outlet=%s and status in ('Open', 'On Hold', 'Billed')
		and date(creation)<=%s""", (o.name, day))[0][0]
	out.append(C("Sales", "Orders still open", "Exception" if open_orders else "OK", open_orders,
				 _("{0} order(s) not paid or cancelled").format(open_orders) if open_orders else _("All orders settled")))
	drafts = frappe.db.sql("""select count(*) from `tabRPOS Bill` where outlet=%s and status='Draft' and posting_date<=%s""", (o.name, day))[0][0]
	out.append(C("Sales", "Unpaid bills", "Exception" if drafts else "OK", drafts, _("{0} draft bill(s)").format(drafts) if drafts else ""))
	out.append(C("Sales", "Sales, discounts, voids", "OK", fig["net_sales"],
				 _("{0} bills · net {1} · VAT {2} · discounts {3} · voids {4} · refunds {5}").format(
					 fig["bills"], fig["net_sales"], fig["tax_amount"], fig["discounts"], fig["voids"], fig["refunds"])))
	big_disc = fig["net_sales"] and fig["discounts"] / (fig["net_sales"] + fig["discounts"]) > 0.15
	if big_disc:
		out.append(C("Sales", "Discount share", "Warning", fig["discounts"], _("Discounts are over 15% of gross sales")))
	# 2 cash
	open_shifts = [x.name for x in frappe.get_all("RPOS Shift", filters={"outlet": o.name, "status": "Open",
																		 "opening_time": ["<", f"{add_days(day, 1)} 00:00:00"]}, pluck="name")]
	out.append(C("Cash", "Shifts closed", "Exception" if open_shifts else "OK", len(open_shifts),
				 _("Still open: {0}").format(", ".join(open_shifts)) if open_shifts else _("{0} shift(s) closed").format(len(fig["shifts"]))))
	limit = flt(s.get("shift_variance_limit"))
	unapproved = [x.name for x in fig["shifts"] if x.status == "Closed" and limit and abs(flt(x.total_difference)) > limit and not x.variance_approved_by]
	var_res = "Exception" if unapproved else "Warning" if abs(fig["cash_variance"]) >= 0.01 else "OK"
	out.append(C("Cash", "Cash variance", var_res, fig["cash_variance"],
				 _("Unapproved variance on {0}").format(", ".join(unapproved)) if unapproved else _("Counted minus expected, all shifts")))
	if frappe.db.table_exists("RPOS Cash Movement"):
		failed = frappe.db.count("RPOS Cash Movement", {"outlet": o.name, "status": "Failed", "posting_date": ["<=", day]})
		out.append(C("Cash", "Petty cash posted", "Exception" if failed else "OK", failed,
					 _("{0} cash movement(s) not posted to accounts").format(failed) if failed else ""))
	# 3 cards and digital
	card = frappe.db.sql("""select count(*) n, coalesce(sum(bp.amount), 0) v, sum(case when ifnull(pm.terminal_provider, '')!='' then 1 else 0 end) t
		from `tabRPOS Bill Payment` bp join `tabRPOS Bill` b on b.name=bp.parent and bp.parenttype='RPOS Bill'
		join `tabRPOS Outlet Payment Mode` pm on pm.parent=b.outlet and pm.parenttype='RPOS Outlet' and pm.mode_of_payment=bp.mode_of_payment
		where b.outlet=%s and b.posting_date=%s and b.status in ('Paid','Refunded') and pm.is_cash=0 and pm.is_credit=0""", (o.name, day), as_dict=True)[0] \
		if frappe.get_meta("RPOS Outlet Payment Mode").has_field("terminal_provider") else frappe._dict(n=0, v=0, t=0)
	if cint(card.t):
		rec = frappe.db.sql("""select details, amount from `tabRPOS Audit Log` where outlet=%s and log_type='Card Terminal'
			and details like %s order by creation desc limit 1""", (o.name, f"%batch {day}%"), as_dict=True)
		if not rec:
			out.append(C("Cards", "Terminal batch matched", "Warning", flt(card.v), _("Card payments {0}: the terminal batch was not matched").format(flt(card.v, 2))))
		else:
			diff = flt(rec[0].amount)
			out.append(C("Cards", "Terminal batch matched", "Exception" if abs(diff) >= 0.01 else "OK", diff, rec[0].details))
	else:
		out.append(C("Cards", "Card payments", "OK", flt(card.v), _("{0} card / wallet payments").format(cint(card.n))))
	if frappe.db.table_exists("Moyasar Payment"):
		pend = frappe.db.sql("""select count(*) from `tabMoyasar Payment` where date(creation)=%s and status in ('Initiated', 'Authorized', 'Amount Mismatch')""",
							 day)[0][0]
		out.append(C("Cards", "Online payments settled", "Exception" if pend else "OK", pend,
					 _("{0} gateway payment(s) not captured or with an amount mismatch").format(pend) if pend else ""))
	# 4 platforms
	waiting = frappe.db.sql("""select count(*) from `tabRPOS Order` where outlet=%s and ifnull(external_order_id, '')!='' and date(creation)=%s
		and status in ('Open', 'On Hold')""", (o.name, day))[0][0]
	failed_msgs = frappe.db.sql("""select count(*) from `tabRPOS Channel Log` where (outlet=%s or ifnull(outlet, '')='') and date(creation)=%s
		and status in ('Failed', 'Dead')""", (o.name, day))[0][0] if frappe.db.table_exists("RPOS Channel Log") else 0
	out.append(C("Platforms", "Platform orders finished", "Exception" if waiting else "OK", waiting,
				 _("{0} platform order(s) still open").format(waiting) if waiting else ""))
	out.append(C("Platforms", "Messages to platforms", "Warning" if failed_msgs else "OK", failed_msgs,
				 _("{0} failed message(s): see Masters > Platform statements").format(failed_msgs) if failed_msgs else ""))
	# 5 inventory
	not_deducted = frappe.db.count("RPOS Bill", {"outlet": o.name, "posting_date": day, "stock_status": "Failed"}) \
		if frappe.get_meta("RPOS Bill").has_field("stock_status") else 0
	out.append(C("Stock", "Recipe stock taken out", "Exception" if not_deducted else "OK", not_deducted,
				 _("{0} bill(s) did not take their ingredients out of stock").format(not_deducted) if not_deducted else ""))
	if frappe.db.table_exists("RPOS Stock Count"):
		pending = frappe.db.count("RPOS Stock Count", {"outlet": o.name, "status": ["in", ["Draft", "Pending Approval"]]})
		out.append(C("Stock", "Stock counts approved", "Warning" if pending else "OK", pending,
					 _("{0} stock count(s) open or waiting for approval").format(pending) if pending else ""))
	if o.warehouse:
		neg = frappe.db.sql("select count(*) from `tabBin` where warehouse=%s and actual_qty < 0", o.warehouse)[0][0]
		out.append(C("Stock", "No negative stock", "Warning" if neg else "OK", neg,
					 _("{0} material(s) below zero in {1}").format(neg, o.warehouse) if neg else ""))
	if frappe.db.table_exists("RPOS Stock Lot") and frappe.get_meta("RPOS Stock Lot").has_field("expiry_date"):
		lot_status = "and ifnull(status, 'Open')='Open'" if frappe.get_meta("RPOS Stock Lot").has_field("status") else ""
		expired = frappe.db.sql(f"select count(*) from `tabRPOS Stock Lot` where outlet=%s and expiry_date < %s {lot_status}", (o.name, day))[0][0]
		out.append(C("Stock", "Expired stock written off", "Warning" if expired else "OK", expired,
					 _("{0} expired lot(s) still on the shelf").format(expired) if expired else ""))
	# 6 purchase / suppliers
	po_late = frappe.db.sql("""select count(*) from `tabRPOS Purchase` where outlet=%s and status in ('Ordered', 'Partly Received')
		and expected_date < %s""", (o.name, day))[0][0]
	out.append(C("Suppliers", "Deliveries on time", "Warning" if po_late else "OK", po_late,
				 _("{0} purchase order(s) overdue").format(po_late) if po_late else ""))
	no_inv = frappe.db.sql("""select count(*) from `tabRPOS Purchase Delivery` d join `tabRPOS Purchase` p on p.name=d.parent
		where d.parenttype='RPOS Purchase' and p.outlet=%s and ifnull(d.purchase_receipt, '')!='' and ifnull(d.purchase_invoice, '')=''
		and date(d.received_on) < %s""", (o.name, add_days(day, -7)))[0][0]
	out.append(C("Suppliers", "Received goods invoiced", "Warning" if no_inv else "OK", no_inv,
				 _("{0} delivery(ies) older than 7 days without a supplier invoice").format(no_inv) if no_inv else ""))
	if frappe.db.table_exists("RPOS Supplier Invoice"):
		mism = frappe.db.count("RPOS Supplier Invoice", {"outlet": o.name, "status": "Mismatch"})
		out.append(C("Suppliers", "Supplier invoices decided", "Warning" if mism else "OK", mism,
					 _("{0} invoice(s) wait for an Admin").format(mism) if mism else ""))
	# 7 accounts
	unposted = frappe.db.sql("""select count(*) from `tabRPOS Bill` where outlet=%s and posting_date=%s and status='Paid'
		and ifnull(sales_invoice, '')=''""", (o.name, day))[0][0]
	out.append(C("Accounts", "Bills posted to accounts", "Exception" if unposted else "OK", unposted,
				 _("{0} paid bill(s) without a Sales Invoice").format(unposted) if unposted else ""))
	if frappe.db.table_exists("RPOS Bank Line"):
		old = frappe.db.count("RPOS Bank Line", {"outlet": o.name, "status": "Unmatched", "line_date": ["<", add_days(day, -7)]})
		out.append(C("Accounts", "Bank lines matched", "Warning" if old else "OK", old,
					 _("{0} bank line(s) unmatched for over 7 days").format(old) if old else ""))
	return out, fig


def _previous_open(o, day):
	if not cint(_settings().get("day_close_require_previous")):
		return None
	prev = add_days(getdate(day), -1)
	had_sales = frappe.db.exists("RPOS Bill", {"outlet": o.name, "posting_date": prev, "status": ["in", ["Paid", "Refunded"]]})
	closed = frappe.db.exists("RPOS Day Close", {"outlet": o.name, "business_date": prev, "status": ["in", ["Closed", "Closed with Override"]]})
	return str(prev) if had_sales and not closed else None


@frappe.whitelist()
def day_status(day=None):
	"""Checks of a business date (default: today) and the record if the day was closed."""
	staff = _staff(None, MANAGER)
	_need_schema()
	o = _outlet()
	day = getdate(day or nowdate())
	name = frappe.db.get_value("RPOS Day Close", {"outlet": o.name, "business_date": day}, "name")
	doc = frappe.get_doc("RPOS Day Close", name).as_dict() if name else None
	if doc and doc.status in ("Closed", "Closed with Override"):
		return {"day": day, "doc": doc, "closed": 1}
	checks, fig = day_checks(o, day)
	exc, warn = core.tally(checks)
	fig.pop("shifts", None)
	return {"day": day, "doc": doc, "closed": 0, "checks": checks, "figures": fig, "exceptions": exc, "warnings": warn,
			"previous_open": _previous_open(o, day), "can_override": staff.role_type == "Admin" or cint(_settings().get("day_close_manager_override")),
			"recent": frappe.get_all("RPOS Day Close", filters={"outlet": o.name}, order_by="business_date desc", limit=14,
									 fields=["name", "business_date", "status", "net_sales", "exceptions", "warnings", "closed_by", "override_by"])}


@frappe.whitelist(methods=["POST"])
def close_day(day, reason=None, explanations=None):
	"""Close a business date. The checks run again now; exceptions need an authorised override with a reason."""
	staff = _staff(None, MANAGER)
	_need_schema()
	o = _outlet()
	day = getdate(day)
	if day > getdate(nowdate()):
		frappe.throw(_("A day in the future cannot be closed"))
	frappe.db.sql("select name from `tabRPOS Outlet` where name=%s for update", o.name)  # one close at a time per outlet
	name = frappe.db.get_value("RPOS Day Close", {"outlet": o.name, "business_date": day}, "name")
	doc = frappe.get_doc("RPOS Day Close", name) if name else frappe.new_doc("RPOS Day Close")
	if doc.get("status") in ("Closed", "Closed with Override"):
		frappe.throw(_("{0} is already closed").format(day))
	checks, fig = day_checks(o, day)
	problem, overriding = core.close_problem(staff.role_type, checks, reason, cint(_settings().get("day_close_manager_override")),
											 _previous_open(o, day))
	if problem:
		frappe.throw(_(problem), title=_("Day not closed"))
	notes = _json(explanations, {}) or {}
	exc, warn = core.tally(checks)
	fig.pop("shifts", None)
	doc.update({"outlet": o.name, "business_date": day, "status": "Closed with Override" if overriding else "Closed",
				"closed_by": staff.name, "closed_at": now_datetime(), "override_by": staff.name if overriding else None,
				"override_reason": (reason or "").strip()[:1000] if overriding else None, "exceptions": exc, "warnings": warn,
				**{k: fig[k] for k in ("net_sales", "bills", "tax_amount", "discounts", "voids", "refunds", "cash_variance")},
				"summary": json.dumps(fig, default=str)})
	doc.set("checks", [dict(c, explanation=(notes.get(c["check_name"]) or "")[:1000] or None) for c in checks])
	doc.flags.ignore_permissions = True
	doc.save()
	_log("Day Close Override" if overriding else "Day Close", o.name, staff.name, staff.name if overriding else None,
		 amount=fig["net_sales"], reason=(reason or "")[:140] or None,
		 details=f"{day}: {exc} exception(s), {warn} warning(s). " + "; ".join(f"{c['check_name']}: {c['detail']}" for c in checks
																			  if c["result"] == "Exception")[:400])
	sent = _send_summary(o, doc)
	if sent:
		frappe.db.set_value("RPOS Day Close", doc.name, "sent_to", ", ".join(sent), update_modified=False)
	_publish(o.name, "day_closed", day=str(day), status=doc.status)
	return doc.as_dict()


@frappe.whitelist(methods=["POST"])
def reopen_day(day, reason):
	staff = _staff(None, ADMIN)
	o = _outlet()
	name = frappe.db.get_value("RPOS Day Close", {"outlet": o.name, "business_date": getdate(day)}, "name")
	if not name or not (reason or "").strip():
		frappe.throw(_("Give a reason; only a closed day can be reopened"))
	doc = frappe.get_doc("RPOS Day Close", name)
	doc.status = "Reopened"
	doc.override_reason = f"{doc.override_reason or ''}\nReopened by {staff.name}: {reason}".strip()[:1000]
	doc.save(ignore_permissions=True)
	_log("Day Reopened", o.name, staff.name, reason=reason[:140], details=f"{day}")
	return doc.as_dict()


def is_closed(outlet, day):
	"""For other modules: is this business date closed (no more back-dated changes)?"""
	return bool(frappe.db.table_exists("RPOS Day Close") and frappe.db.exists(
		"RPOS Day Close", {"outlet": outlet, "business_date": getdate(day), "status": ["in", ["Closed", "Closed with Override"]]}))


def _recipients():
	return [x.strip() for x in (_settings().get("day_close_recipients") or "").replace(",", "\n").split("\n") if "@" in x]


def _summary_html(rows, title):
	cell = 'style="padding:4px 8px;border-bottom:1px solid #eee"'
	head = "".join(f"<th {cell}>{h}</th>" for h in (_("Outlet"), _("Date"), _("Status"), _("Bills"), _("Net sales"), _("VAT"),
													_("Discounts"), _("Voids"), _("Refunds"), _("Cash variance"), _("Exceptions")))
	body = "".join("<tr>" + "".join(f"<td {cell}>{frappe.utils.escape_html(str(v if v is not None else ''))}</td>" for v in r) + "</tr>" for r in rows)
	return f"<h3>{title}</h3><table style='border-collapse:collapse;font-family:sans-serif;font-size:13px'><tr>{head}</tr>{body}</table>"


def _send_summary(o, doc):
	to = _recipients()
	if not to:
		return []
	exc_lines = "".join(f"<li><b>{c.area} · {c.check_name}</b>: {frappe.utils.escape_html(c.detail or '')}"
						f"{(' — ' + frappe.utils.escape_html(c.explanation)) if c.explanation else ''}</li>"
						for c in doc.checks if c.result != "OK")
	html = _summary_html([[o.outlet_name, doc.business_date, _(doc.status), doc.bills, doc.net_sales, doc.tax_amount, doc.discounts,
						   doc.voids, doc.refunds, doc.cash_variance, doc.exceptions]], _("Day closed: {0}").format(o.outlet_name))
	if doc.override_reason:
		html += f"<p><b>{_('Override')}</b> ({doc.override_by}): {frappe.utils.escape_html(doc.override_reason)}</p>"
	if exc_lines:
		html += f"<p><b>{_('Exceptions and warnings')}</b></p><ul>{exc_lines}</ul>"
	try:
		frappe.sendmail(recipients=to, subject=_("Day end {0} · {1}").format(doc.business_date, o.outlet_name), message=html, delayed=True)
		return to
	except Exception:
		frappe.log_error(title="Restaurant POS: day-end summary email")
		return []


def consolidated(day, outlets=None):
	"""Head-office view of one business date across outlets: closed or not, figures, exceptions."""
	day = getdate(day)
	outlets = outlets or frappe.get_all("RPOS Outlet", filters={"disabled": 0}, fields=["name", "outlet_name"])
	rows = []
	for x in outlets:
		dc = frappe.db.get_value("RPOS Day Close", {"outlet": x.name, "business_date": day},
								 ["status", "bills", "net_sales", "tax_amount", "discounts", "voids", "refunds", "cash_variance", "exceptions"],
								 as_dict=True) if frappe.db.table_exists("RPOS Day Close") else None
		if not dc or dc.status not in ("Closed", "Closed with Override"):
			fig = _figures(frappe.get_cached_doc("RPOS Outlet", x.name), day)
			dc = frappe._dict(fig, status=_("Not closed"), exceptions=None)
		rows.append([x.outlet_name, day, _(dc.status), dc.bills, dc.net_sales, dc.tax_amount, dc.discounts, dc.voids, dc.refunds,
					 dc.cash_variance, dc.exceptions])
	return rows


def send_consolidated():
	"""Daily job: yesterday's head-office summary for every outlet, to the day-end recipients."""
	if not schema_ready():
		return
	to = _recipients()
	if not to:
		return
	day = add_days(getdate(nowdate()), -1)
	rows = consolidated(day)
	if not any(cint(r[3]) for r in rows):
		return
	total = ["", "", _("Total"), sum(cint(r[3]) for r in rows), *[flt(sum(flt(r[i]) for r in rows), 2) for i in range(4, 10)], ""]
	html = _summary_html(rows + [total], _("All outlets: {0}").format(day))
	open_ = [r[0] for r in rows if r[2] == _("Not closed") and cint(r[3])]
	if open_:
		html += f"<p style='color:#9e2a2b'><b>{_('Not closed yet')}:</b> {', '.join(frappe.utils.escape_html(x) for x in open_)}</p>"
	try:
		frappe.sendmail(recipients=to, subject=_("Head office daily summary {0}").format(day), message=html, delayed=True)
	except Exception:
		frappe.log_error(title="Restaurant POS: head-office summary email")
