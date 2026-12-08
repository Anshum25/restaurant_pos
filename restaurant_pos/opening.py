"""Masters > Opening balance (Admins): the balances on the day the business starts using the POS.

Works like the accounting rows of an ERPNext Journal Entry: the Admin picks accounts and types a debit or a credit
on each row (plus the customer / supplier on receivable and payable accounts). Every "Post" makes its own standard
Journal Entry of type "Opening Entry", so balances can be entered in several goes (bank today, fixed assets when the
accountant sends them, ...); posting again never touches an earlier entry. What does not balance goes to the
company's Opening Balance Equity account. A wrong entry is cancelled on its own, with a reason, and entered again.
Opening stock is not part of it: stock is valued by a Stock Reconciliation (ERPNext only lets stock transactions
post to stock accounts).
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

from restaurant_pos.api import ADMIN, _as_system, _json, _log, _outlet, _staff
from restaurant_pos.saudi_time import fmt_date

MARK = "Restaurant POS opening balance"  # the start of the Journal Entry's remark: how we find our own entries
SKIP_TYPES = ("Stock",)  # ERPNext refuses journal entries on stock accounts
PARTY_TYPE = {"Receivable": "Customer", "Payable": "Supplier"}


def _accounts(company, equity=None):
	"""Balance-sheet accounts that can take an opening balance, in chart order."""
	currency = frappe.get_cached_value("Company", company, "default_currency")
	equity = equity or _other_side(company, required=False)
	rows = frappe.db.sql("""select a.name, a.account_name label, a.account_number number, a.root_type, a.account_type,
		a.account_currency from `tabAccount` a where a.company=%s and a.is_group=0 and a.disabled=0
		and a.root_type in ('Asset','Liability','Equity') order by a.lft""", company, as_dict=True)
	return [{"name": a.name, "root": a.root_type, "party_type": PARTY_TYPE.get(a.account_type)}
			for a in rows if (a.account_currency or currency) == currency and a.account_type not in SKIP_TYPES and a.name != equity]


def _other_side(company, required=True):
	base = {"company": company, "is_group": 0, "disabled": 0}
	account = (frappe.db.get_value("Account", {**base, "root_type": "Equity", "account_name": "Opening Balance Equity"}, "name")
			   or frappe.db.get_value("Account", {**base, "account_type": "Temporary"}, "name"))
	if not account and required:
		frappe.throw(_("{0} has no Opening Balance Equity account. Ask your accountant to add it").format(company))
	return account


def _entries(company):
	"""Our opening entries of this company, newest first, with their rows."""
	docs = frappe.get_all("Journal Entry", filters={"company": company, "voucher_type": "Opening Entry",
		"user_remark": ["like", f"{MARK}%"]}, fields=["name", "posting_date", "total_debit", "docstatus", "user_remark", "owner", "creation"],
		order_by="creation desc", limit=200)
	rows = {}
	for r in frappe.get_all("Journal Entry Account", filters={"parent": ["in", [d.name for d in docs] or [""]]},
							fields=["parent", "account", "party_type", "party", "debit_in_account_currency as debit",
									"credit_in_account_currency as credit"], order_by="idx"):
		rows.setdefault(r.parent, []).append(r)
	return [{"name": d.name, "date": str(d.posting_date), "date_label": fmt_date(d.posting_date), "total": flt(d.total_debit),
			 "status": {0: "Draft", 1: "Posted", 2: "Cancelled"}[d.docstatus],
			 "note": (d.user_remark or "")[len(MARK):].lstrip(" :-"),
			 "by": frappe.db.get_value("User", d.owner, "full_name") or d.owner, "rows": rows.get(d.name, [])} for d in docs]


@frappe.whitelist()
def get_opening():
	_staff(None, ADMIN)
	return _state(_outlet().company)


def _state(company):
	equity = _other_side(company, required=False)
	return {
		"company": company,
		"currency": frappe.get_cached_value("Company", company, "default_currency"),
		"branches": frappe.get_all("RPOS Outlet", filters={"company": company, "disabled": 0}, pluck="name"),
		"today": nowdate(),
		"equity_account": equity,
		"accounts": _accounts(company, equity),
		"suppliers": frappe.get_all("Supplier", filters={"disabled": 0}, pluck="name", limit=2000, order_by="name"),
		"customers": frappe.get_all("Customer", filters={"disabled": 0}, pluck="name", limit=2000, order_by="name"),
		"entries": _entries(company),
	}


@frappe.whitelist(methods=["POST"])
def post_opening(data):
	"""Post one new opening entry: {company, date, note, rows: [{account, party, debit, credit}]}."""
	staff = _staff(None, ADMIN)
	o, d = _outlet(), _json(data, {})
	if d.get("company") != o.company:
		frappe.throw(_("You switched to another branch. Open this screen again"))
	if not d.get("date"):
		frappe.throw(_("Enter the date"))
	day = getdate(d.get("date"))
	if day > getdate(nowdate()):
		frappe.throw(_("The date is in the future"))
	name = _as_system(_post, o.company, d.get("rows") or [], day, (d.get("note") or "").strip()[:200])
	frappe.db.set_value("Journal Entry", name, "owner", frappe.session.user, update_modified=False)
	_log("Accounting", o.name, staff.name, details=f"Posted opening balance {name} of {o.company} as of {fmt_date(day)}")
	return {"posted": name, **_state(o.company)}


def _post(company, rows_in, day, note):
	doc = frappe.new_doc("Journal Entry")
	precision = doc.precision("total_debit") or 2
	known = {a["name"]: a for a in _accounts(company)}
	rows = []
	for i, r in enumerate(rows_in, 1):
		account = (r.get("account") or "").strip()
		debit, credit = flt(r.get("debit"), precision), flt(r.get("credit"), precision)
		if not account and not debit and not credit:
			continue  # an empty row
		if account not in known:
			frappe.throw(_("Row {0}: choose an account from the list").format(i))
		if debit < 0 or credit < 0:
			frappe.throw(_("Row {0}: amounts cannot be negative. Put the amount on the other side").format(i))
		if debit and credit:
			frappe.throw(_("Row {0}: enter either a debit or a credit, not both").format(i))
		if not debit and not credit:
			frappe.throw(_("Row {0}: enter the amount").format(i))
		row = {"account": account, "debit_in_account_currency": debit, "credit_in_account_currency": credit}
		party_type = known[account]["party_type"]
		if party_type:
			party = (r.get("party") or "").strip()
			if not party or not frappe.db.exists(party_type, party):
				frappe.throw(_("Row {0}: {1} needs a {2}").format(i, account, _(party_type)))
			row.update({"party_type": party_type, "party": party})
		rows.append(row)
	if not rows:
		frappe.throw(_("Enter at least one row"))
	diff = flt(sum(r["debit_in_account_currency"] - r["credit_in_account_currency"] for r in rows), precision)
	if diff:
		rows.append({"account": _other_side(company), "debit_in_account_currency": max(-diff, 0), "credit_in_account_currency": max(diff, 0)})
	doc.update({"voucher_type": "Opening Entry", "is_opening": "Yes", "company": company, "posting_date": day,
				"title": f"Opening balance {fmt_date(day)}", "user_remark": f"{MARK}: {note}" if note else MARK})
	doc.set("accounts", rows)
	doc.insert(ignore_permissions=True)
	doc.submit()
	return doc.name


def _own_entry(company, name):
	doc = frappe.get_doc("Journal Entry", name, for_update=True)
	if doc.company != company or doc.voucher_type != "Opening Entry" or not (doc.user_remark or "").startswith(MARK):
		frappe.throw(_("{0} is not an opening entry of this company").format(name))
	return doc


@frappe.whitelist(methods=["POST"])
def cancel_opening(name, reason=None):
	"""Cancel one posted opening entry (or delete a draft left by the old screen). The other entries stay."""
	staff = _staff(None, ADMIN)
	o, reason = _outlet(), (reason or "").strip()
	if not reason:
		frappe.throw(_("Give a reason"))
	doc = _own_entry(o.company, name)
	if doc.docstatus == 2:
		frappe.throw(_("{0} is already cancelled").format(name))
	if doc.docstatus == 1:
		_as_system(doc.cancel)
		what = "Cancelled"
	else:
		_as_system(doc.delete, ignore_permissions=True)
		what = "Deleted draft"
	_log("Accounting", o.name, staff.name, reason=reason[:140], details=f"{what} opening balance {name} of {o.company}")
	return _state(o.company)
