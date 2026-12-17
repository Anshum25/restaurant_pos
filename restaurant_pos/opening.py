"""Masters > Opening balance (Admins): the cash and bank balances on the day the business starts using the POS.

Kept in one standard ERPNext Journal Entry of type "Opening Entry" per company: a draft until the Admin posts it.
The other side is the company's Opening Balance Equity account. To correct a posted one, it is cancelled and copied
to a new draft.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, formatdate, getdate, nowdate

from restaurant_pos.api import ADMIN, _as_system, _json, _log, _outlet, _staff

MARK = "Restaurant POS opening balance"  # the Journal Entry's remark: how we find our own entry


def _entry(company):
	"""Our draft or posted entry of this company."""
	return frappe.db.get_value("Journal Entry", {"company": company, "voucher_type": "Opening Entry", "docstatus": ["<", 2],
							   "user_remark": ["like", f"{MARK}%"]}, "name", order_by="docstatus desc, creation desc")


def _accounts(company):
	"""Cash and bank accounts in the company currency."""
	currency = frappe.get_cached_value("Company", company, "default_currency")
	rows = frappe.get_all("Account", filters={"company": company, "is_group": 0, "disabled": 0, "root_type": "Asset", "account_type": ["in", ["Cash", "Bank"]]},
						  fields=["name", "account_name as label", "account_currency"], order_by="account_type desc, account_name asc", limit=0)
	return [{"name": a.name, "label": a.label} for a in rows if (a.account_currency or currency) == currency]


def _other_side(company):
	base = {"company": company, "is_group": 0, "disabled": 0}
	account = (frappe.db.get_value("Account", {**base, "root_type": "Equity", "account_name": "Opening Balance Equity"}, "name")
			   or frappe.db.get_value("Account", {**base, "account_type": "Temporary"}, "name"))
	if not account:
		frappe.throw(_("{0} has no Opening Balance Equity account. Ask your accountant to add it").format(company))
	return account


@frappe.whitelist()
def get_opening():
	_staff(None, ADMIN)
	return _state(_outlet().company)


def _state(company):
	name = _entry(company)
	doc = frappe.get_doc("Journal Entry", name) if name else None
	accounts = _accounts(company)
	known = {a["name"] for a in accounts}
	return {
		"company": company,
		"currency": frappe.get_cached_value("Company", company, "default_currency"),
		"branches": frappe.get_all("RPOS Outlet", filters={"company": company, "disabled": 0}, pluck="name"),
		"name": name,
		"modified": str(doc.modified) if doc else None,
		"status": ("Posted" if doc.docstatus == 1 else "Draft") if doc else "New",
		"date": str(doc.posting_date) if doc else nowdate(),
		"accounts": accounts,
		"balances": {r.account: flt(r.debit) for r in doc.accounts if r.account in known} if doc else {},
	}


def _lock(company, d):
	"""One Admin at a time, and never over a version the Admin has not seen."""
	frappe.db.get_value("Company", company, "name", for_update=True)
	if d.get("company") != company:
		frappe.throw(_("You switched to another branch. Open this screen again"))
	name = _entry(company)
	doc = frappe.get_doc("Journal Entry", name, for_update=True) if name else None
	if (d.get("name") or None) != name or (doc and str(doc.modified) != d.get("modified")):
		frappe.throw(_("The opening balance was changed by someone else. Open this screen again"))
	return doc


def _own(company):
	"""Show the Admin, not the system user, as the one who made the entry."""
	name = _entry(company)
	if name:
		frappe.db.set_value("Journal Entry", name, "owner", frappe.session.user, update_modified=False)


@frappe.whitelist(methods=["POST"])
def save_opening(data, post=0):
	"""Save the draft; with post=1 also post it to the accounts."""
	staff = _staff(None, ADMIN)
	o, d = _outlet(), _json(data, {})
	doc = _lock(o.company, d)
	if doc and doc.docstatus == 1:
		frappe.throw(_("The opening balance is already posted. Use Correct to change it"))
	if not d.get("date"):
		frappe.throw(_("Enter the date"))
	day = getdate(d.get("date"))
	if day > getdate(nowdate()):
		frappe.throw(_("The date is in the future"))
	_as_system(_save, o.company, doc, d.get("balances") or {}, day, cint(post))
	_own(o.company)
	if cint(post):
		_log("Staff Change", o.name, staff.name, details=f"Posted the opening balance of {o.company} as of {formatdate(day)}")
	return _state(o.company)


def _save(company, doc, balances, day, post):
	doc = doc or frappe.new_doc("Journal Entry")
	precision = doc.precision("total_debit") or 2
	known = {a["name"]: a["label"] for a in _accounts(company)}
	rows = []
	for account, value in balances.items():
		if account not in known:
			frappe.throw(_("{0} is not a cash or bank account of {1}").format(account, company))
		amount = flt(value, precision)
		if amount < 0:
			frappe.throw(_("{0}: the amount cannot be negative").format(known[account]))
		if amount:
			rows.append({"account": account, "debit_in_account_currency": amount})
	if not rows:
		if post:
			frappe.throw(_("Enter at least one amount"))
		if not doc.is_new():
			doc.delete(ignore_permissions=True)
		return
	total = flt(sum(r["debit_in_account_currency"] for r in rows), precision)
	rows.append({"account": _other_side(company), "credit_in_account_currency": total})
	doc.update({"voucher_type": "Opening Entry", "is_opening": "Yes", "company": company, "posting_date": day, "user_remark": MARK})
	doc.set("accounts", rows)
	doc.save(ignore_permissions=True)
	if post:
		doc.submit()


@frappe.whitelist(methods=["POST"])
def correct_opening(data, reason=None):
	"""Take a posted opening balance back: the entry is cancelled and its amounts become a new draft."""
	staff = _staff(None, ADMIN)
	o, reason = _outlet(), (reason or "").strip()
	doc = _lock(o.company, _json(data, {}))
	if not doc or doc.docstatus != 1:
		frappe.throw(_("The opening balance is not posted"))
	if not reason:
		frappe.throw(_("Give a reason for the correction"))
	_as_system(_reopen, doc)
	_own(o.company)
	_log("Staff Change", o.name, staff.name, reason=reason[:140], details=f"Took back the opening balance {doc.name} of {o.company} to correct it")
	return _state(o.company)


def _reopen(doc):
	doc.cancel()
	new = frappe.copy_doc(doc)
	new.amended_from = doc.name
	new.posting_date = doc.posting_date
	new.user_remark = doc.user_remark
	new.insert(ignore_permissions=True)
