"""Zakat base and Zakat due for the annual Zakat return (ZATCA), from the company's ledger.

The computation follows the structure of ZATCA's Zakat return for companies wholly or partly owned by Saudi / GCC
nationals (Zakat Implementing Regulations, Ministerial Resolution 1007, for years starting 1 Jan 2024 or later):

	Zakat base = sources of funds (capital, reserves, retained earnings, provisions, long-term financing)
	           + adjusted net profit of the year
	           - deductible assets (net fixed assets, long-term investments, capital work in progress)
	           - accumulated losses carried forward
	           and never less than the adjusted net profit of the year.
	Zakat due  = Zakat base x 2.5% for a Hijri year, or x 2.5% x days in year / 354 for a Gregorian year,
	             on the Saudi / GCC ownership share (the rest pays income tax).

It is an indicative working paper: the accountant still reviews the items ZATCA treats specially (related party
balances, non-deductible expenses, provisions used during the year) before filing.
"""

import frappe
from frappe import _
from frappe.utils import add_days, date_diff, flt

from restaurant_pos.ksa import coa

HIJRI_RATE = 2.5


def rate(f, t, calendar="gregorian"):
	if calendar == "hijri":
		return HIJRI_RATE
	days = date_diff(t, f) + 1
	return flt(HIJRI_RATE * max(days, 354) / 354, 4)  # 2.5777% for a 365-day year


def _balances(company, on_date, opening=False):
	"""Balance (debit - credit) per leaf account at the end of `on_date`."""
	rows = frappe.db.sql("""select g.account, sum(g.debit - g.credit) bal from `tabGL Entry` g where g.company=%s
		and g.is_cancelled=0 and g.posting_date <= %s group by g.account""", (company, on_date), as_dict=True)
	return {r.account: flt(r.bal) for r in rows}


def _accounts(company):
	return frappe.db.sql("""select a.name, a.account_name, a.root_type, a.account_type, p.account_name parent_name
		from `tabAccount` a left join `tabAccount` p on p.name=a.parent_account where a.company=%s and a.is_group=0""", company, as_dict=True)


def compute(company, f, t, calendar="gregorian", ownership=100.0):
	accounts = _accounts(company)
	close = _balances(company, t)
	open_ = _balances(company, add_days(f, -1))
	key_of = {}
	for k in ("capital", "owner_current", "statutory_reserve", "retained", "opening_equity", "eosb_provision", "zakat_payable",
			  "zakat_expense", "eosb_expense", "acc_dep"):
		acc = coa.account(company, k, False)
		if acc:
			key_of[acc] = k

	lines = []

	def add(group, label, amount, accts=""):
		lines.append({"group": group, "label": label, "amount": flt(amount, 2), "accounts": accts})

	# ---- profit of the year (income - expenses in the period)
	period = frappe.db.sql("""select a.root_type, sum(g.credit - g.debit) v from `tabGL Entry` g join `tabAccount` a on a.name=g.account
		where g.company=%s and g.is_cancelled=0 and g.posting_date between %s and %s and a.root_type in ('Income','Expense')
		and g.voucher_type != 'Period Closing Voucher' group by a.root_type""", (company, f, t), as_dict=True)
	profit = sum(flt(r.v) for r in period)
	addbacks = 0.0
	for k, label in (("zakat_expense", _("Zakat expense (not deductible)")), ("eosb_expense", _("Provision for end of service charged"))):
		acc = coa.account(company, k, False)
		if acc:
			v = flt(frappe.db.sql("""select coalesce(sum(debit-credit),0) from `tabGL Entry` where account=%s and is_cancelled=0
				and posting_date between %s and %s""", (acc, f, t))[0][0])
			if v:
				add("profit", label, v, acc)
				addbacks += v
	adjusted_profit = flt(profit + addbacks, 2)

	# ---- sources: equity and long-term financing (credit balances are positive)
	sources = 0.0
	retained_open = 0.0
	for a in accounts:
		k = key_of.get(a.name)
		if a.root_type == "Equity":
			if k == "retained":
				retained_open = -open_.get(a.name, 0)
				continue
			v = -close.get(a.name, 0)
			if v:
				add("sources", a.account_name, v, a.name)
				sources += v
	if retained_open > 0:
		add("sources", _("Retained earnings at the start of the year"), retained_open)
		sources += retained_open
	for a in accounts:
		if a.root_type != "Liability":
			continue
		k = key_of.get(a.name)
		long_term = a.parent_name in ("Non-Current Liabilities", "Loans (Liabilities)", "Long-term Provisions") or k == "eosb_provision"
		if not long_term or a.account_type in ("Payable", "Tax") or k == "zakat_payable":
			continue
		# provisions count at their opening balance; long-term loans at the closing balance
		v = -(open_.get(a.name, 0) if "Provision" in a.account_name or k == "eosb_provision" else close.get(a.name, 0))
		if v > 0:
			add("sources", a.account_name, v, a.name)
			sources += v

	# ---- deductions: assets used in the business for more than a year
	deductions = 0.0
	for a in accounts:
		if a.root_type != "Asset":
			continue
		if a.account_type in ("Fixed Asset", "Accumulated Depreciation", "Capital Work in Progress") or a.parent_name == "Investments":
			v = close.get(a.name, 0)
			if v:
				add("deductions", a.account_name, v, a.name)
				deductions += v
	if retained_open < 0:
		add("deductions", _("Accumulated losses at the start of the year"), -retained_open)
		deductions += -retained_open

	base = flt(sources + adjusted_profit - deductions, 2)
	floor_applied = False
	if adjusted_profit > 0 and base < adjusted_profit:
		base, floor_applied = adjusted_profit, True
	base = max(base, 0.0)
	share = flt(ownership) / 100
	r = rate(f, t, calendar)
	zakat = flt(base * share * r / 100, 2)
	return {"profit": flt(profit, 2), "adjusted_profit": adjusted_profit, "sources": flt(sources, 2), "deductions": flt(deductions, 2),
			"base": base, "floor_applied": floor_applied, "ownership": flt(ownership), "rate": r, "zakat": zakat, "lines": lines}


CALENDAR_FILTER = {"key": "calendar", "label": "Zakat year", "default": "gregorian",
				   "options": [["gregorian", "Gregorian (2.5777%)"], ["hijri", "Hijri (2.5%)"]]}
OWNERSHIP_FILTER = {"key": "ownership", "label": "Saudi / GCC ownership", "default": "100",
					"options": [["100", "100%"], ["75", "75%"], ["51", "51%"], ["50", "50%"], ["25", "25%"]]}


def filters(o):
	return [dict(x, label=_(x["label"]), options=[[v, _(lab)] for v, lab in x["options"]]) for x in (CALENDAR_FILTER, OWNERSHIP_FILTER)]


def _r_zakat(o, f, t, fv=None):
	fv = fv or {}
	r = compute(o.company, f, t, fv.get("calendar") or "gregorian", flt(fv.get("ownership") or 100))
	title = {"profit": _("Adjusted net profit"), "sources": _("Additions: sources of funds"), "deductions": _("Deductions")}
	rows = [[_("Net profit of the year"), r["profit"], ""]]
	for g in ("profit", "sources", "deductions"):
		rows += [[f"{title[g]}: {x['label']}", x["amount"], x["accounts"]] for x in r["lines"] if x["group"] == g]
		if g == "profit":
			rows.append([_("Adjusted net profit"), r["adjusted_profit"], ""])
		elif g == "sources":
			rows.append([_("Total sources of funds"), r["sources"], ""])
		else:
			rows.append([_("Total deductions"), r["deductions"], ""])
	rows += [
		[_("Zakat base") + (" " + _("(not less than the adjusted net profit)") if r["floor_applied"] else ""), r["base"], ""],
		[_("Saudi / GCC share {0}%").format(r["ownership"]), flt(r["base"] * r["ownership"] / 100, 2), ""],
		[_("Zakat at {0}%").format(r["rate"]), r["zakat"], ""],
	]
	return {
		"kpis": [
			{"label": _("Adjusted net profit"), "value": r["adjusted_profit"], "type": "currency"},
			{"label": _("Zakat base"), "value": r["base"], "type": "currency"},
			{"label": _("Zakat due"), "value": r["zakat"], "type": "currency"},
		],
		"charts": [],
		"tables": [{"title": _("Zakat computation"), "columns": [_("Item"), _("Amount (SAR)"), _("Account")],
					"types": ["text", "currency", "text"], "rows": rows}],
		"note": " ".join([
			_("Choose the company's financial year as the period."),
			_("Indicative working paper from the ledger, structured like ZATCA's Zakat return; your accountant reviews related-party balances, non-deductible expenses and provisions used before filing."),
			_("Book the provision from Masters > Month-end once the amount is final."),
		]),
	}
