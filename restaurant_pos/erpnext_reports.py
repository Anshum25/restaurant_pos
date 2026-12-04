"""ERPNext's own Accounting, Selling, Buying, Stock and Financial reports, inside the POS report screen.

reports.py owns the restaurant reports. Owners also want the standard ERPNext numbers - balance sheet,
trial balance, item-wise sales, purchase order analysis, stock balance, stock ledger - without leaving
the POS for the desk. This module lists those reports straight from the `Report` doctype and runs them
through frappe.desk.query_report, so every report ERPNext ships for these modules (and any custom report
added to them later) appears by itself, with no list to keep in step here.

A standard report declares its filters in JavaScript, which the server cannot read. We therefore pass one
dict holding every filter name ERPNext's reports of these modules commonly use (company, from_date /
to_date, the period dates of the financial statements, fiscal year, warehouse, ...). A report picks the
keys it knows and ignores the rest; anything it still cannot run with is reported as a readable message
instead of a traceback.

Only Admins see these reports: they cover the whole company, not just the outlet.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, formatdate, getdate

PREFIX = "erp:"
MAX_ROWS = 2000

# Report screen departments this module adds, in the order they are shown, with the ERPNext module each
# one draws from. "Financial statements" is a cut of the Accounts module (see FINANCIAL).
GROUPS = [
	("erp_financial", "Financial statements", "Accounts"),
	("erp_accounting", "Accounting", "Accounts"),
	("erp_selling", "Selling", "Selling"),
	("erp_buying", "Buying", "Buying"),
	("erp_stock", "Stock & inventory", "Stock"),
]
GROUP_TITLES = {k: t for k, t, _m in GROUPS}

# Accounts reports that belong under "Financial statements" rather than "Accounting"
FINANCIAL = {
	"Balance Sheet", "Profit and Loss Statement", "Cash Flow", "Trial Balance", "Trial Balance for Party",
	"General Ledger", "Accounts Receivable", "Accounts Receivable Summary", "Accounts Payable",
	"Accounts Payable Summary", "Consolidated Financial Statement", "Gross Profit", "Budget Variance Report",
	"Profitability Analysis", "Account Balance",
}
# Reports that cannot run from here: they need a desk-only context (a tree view, a print-only layout)
SKIP = {"Consolidated Financial Statement"}

# ERPNext field types -> the cell types the report screen knows (reports screen: report_fmt / report_cell)
TYPES = {
	"Currency": "currency", "Float": "float", "Percent": "pct", "Int": "int", "Date": "date",
	"Datetime": "datetime", "Check": "int",
}


def _group_of(report_name, module):
	if module == "Accounts":
		return "erp_financial" if report_name in FINANCIAL else "erp_accounting"
	return next(k for k, _t, m in GROUPS if m == module)


def _can_run(ref_doctype):
	if not ref_doctype:
		return True
	try:
		return frappe.has_permission(ref_doctype, "report")
	except Exception:
		return False


def catalog():
	"""Every enabled Accounts / Selling / Buying / Stock report this user may run, newest listing each time.

	Cached per request: the report screen asks for the list once and then for one report at a time.
	"""
	cached = getattr(frappe.local, "_rpos_erp_catalog", None)
	if cached and cached[0] == frappe.session.user:
		return cached[1]
	rows = frappe.get_all(
		"Report",
		filters={"disabled": 0, "module": ["in", sorted({m for _k, _t, m in GROUPS})],
				 "report_type": ["in", ("Query Report", "Script Report")]},
		fields=["name", "report_name", "module", "ref_doctype"],
		order_by="report_name asc",
	)
	out = []
	for r in rows:
		if r.name in SKIP or not _can_run(r.ref_doctype):
			continue
		group = _group_of(r.report_name, r.module)
		out.append({
			"key": PREFIX + r.name,
			"name": r.name,
			"title": _(r.report_name or r.name),
			"group": group,
			"group_title": _(GROUP_TITLES[group]),
			"desc": _("ERPNext report on {0}, for the chosen period.").format(_(r.ref_doctype or r.module)),
			"src": [r.ref_doctype] if r.ref_doctype else [r.module],
			"ref_doctype": r.ref_doctype,
		})
	order = [k for k, _t, _m in GROUPS]
	out.sort(key=lambda r: (order.index(r["group"]), r["title"]))
	frappe.local._rpos_erp_catalog = (frappe.session.user, out)
	return out


def is_erp(key):
	return bool(key) and str(key).startswith(PREFIX)


def _entry(key):
	entry = next((r for r in catalog() if r["key"] == key), None)
	if not entry:
		frappe.throw(_("This ERPNext report is not available (it may be disabled, or you may not have access)."))
	return entry


def _filters(outlet, from_date, to_date):
	"""One dict with the filter names the reports of these modules read. A report takes what it knows."""
	company = outlet.company
	fy = frappe.db.get_value(
		"Fiscal Year", {"year_start_date": ["<=", to_date], "year_end_date": [">=", to_date]}, "name"
	) or frappe.db.get_value("Fiscal Year", {}, "name", order_by="year_start_date desc")
	currency = frappe.get_cached_value("Company", company, "default_currency")
	f = {
		"company": company,
		"from_date": from_date,
		"to_date": to_date,
		"from_fiscal_year": fy,
		"to_fiscal_year": fy,
		"fiscal_year": fy,
		"period_start_date": from_date,
		"period_end_date": to_date,
		"filter_based_on": "Date Range",
		"periodicity": "Monthly",
		"period": "Monthly",
		"range": "Monthly",
		"based_on": "Item",
		"group_by": "Item",
		"presentation_currency": currency,
		"currency": currency,
		"report_date": to_date,
		"posting_date": to_date,
		"date": to_date,
		"as_on_date": to_date,
		"ageing_based_on": "Posting Date",
		"range1": 30,
		"range2": 60,
		"range3": 90,
		"range4": 120,
		"accumulated_values": 0,
		"include_default_book_entries": 1,
		"show_cumulative": 0,
		"group_by_party": 0,
	}
	if outlet.warehouse:
		f["warehouse"] = outlet.warehouse
	if outlet.cost_center:
		f["cost_center"] = outlet.cost_center
	return f


def _column(col, idx):
	"""ERPNext columns come as dicts or as "Label:Type/Options:Width" strings. -> (label, our cell type)."""
	if isinstance(col, dict):
		label = col.get("label") or col.get("fieldname") or _("Column {0}").format(idx + 1)
		return str(label), TYPES.get(col.get("fieldtype"), "text"), col.get("fieldname") or str(label)
	parts = str(col).split(":")
	label = parts[0] or _("Column {0}").format(idx + 1)
	ftype = (parts[1].split("/")[0] if len(parts) > 1 else "Data").strip()
	return label, TYPES.get(ftype, "text"), label


def _cell(value, ctype):
	if value is None or value == "":
		return None
	if ctype in ("currency", "float", "pct"):
		return flt(value)
	if ctype == "int":
		return cint(value)
	if ctype in ("date", "datetime"):
		return str(value)
	return str(value)


def run(key, outlet, from_date, to_date):
	"""Run one ERPNext report and return it as the blocks the POS report screen draws."""
	from frappe.desk.query_report import run as run_query_report

	entry = _entry(key)
	filters = _filters(outlet, from_date, to_date)
	try:
		res = run_query_report(entry["name"], filters=filters, ignore_prepared_report=True,
							   are_default_filters=False) or {}
	except frappe.PermissionError:
		raise
	except Exception as e:
		frappe.log_error(title=f"Restaurant POS: ERPNext report {entry['name']}")
		frappe.throw(_("ERPNext could not run \"{0}\" with the POS filters: {1}").format(entry["title"], str(e)[:200]))

	cols = [_column(c, i) for i, c in enumerate(res.get("columns") or [])]
	raw = res.get("result") or []
	rows, row_cls = [], []
	for r in raw[:MAX_ROWS]:
		if isinstance(r, dict):
			vals = [_cell(r.get(key_), ctype) for _l, ctype, key_ in cols]
			indent = cint(r.get("indent"))
			total = bool(r.get("is_total_row") or r.get("bold"))
		elif isinstance(r, (list, tuple)):
			vals = [_cell(v, cols[i][1] if i < len(cols) else "text") for i, v in enumerate(r)]
			vals += [None] * (len(cols) - len(vals))
			indent, total = 0, False
		else:  # a separator row some reports emit
			continue
		if indent and vals and isinstance(vals[0], str):
			vals[0] = (" " * (4 * indent)) + vals[0]
		rows.append(vals)
		row_cls.append("pl-t" if total else ("pl-l" if indent else ""))

	note = res.get("message") or ""
	table = {
		"title": entry["title"],
		"sub": _("{0} rows").format(len(rows)) + (_(" (first {0} shown)").format(MAX_ROWS) if len(raw) > MAX_ROWS else ""),
		"columns": [c[0] for c in cols],
		"types": [c[1] for c in cols],
		"rows": rows,
		"row_cls": row_cls if any(row_cls) else None,
		"cls": "rp-pl" if any(row_cls) else "",
		"neg_red": True,
	}
	out = {
		"tables": [table],
		"kpis": [
			{"label": _("Rows"), "value": len(rows), "type": "int"},
			{"label": _("Company"), "value": outlet.company, "type": "text"},
			{"label": _("Period"), "value": f"{formatdate(getdate(from_date))} - {formatdate(getdate(to_date))}", "type": "text"},
		],
		"note": _("Run by ERPNext. Period and company come from the POS; every other filter uses the ERPNext default."),
	}
	if note:
		out["finding"] = frappe.utils.strip_html(str(note))[:400]
	if not rows:
		out["finding"] = _("ERPNext returned no rows for this company and period.")
	return out
