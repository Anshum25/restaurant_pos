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

import time

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, nowdate

from restaurant_pos.saudi_time import fmt_date

PREFIX = "erp:"
MAX_ROWS = 2000

# Most of ERPNext's reports need a filter the POS cannot guess ("Please select Customer") or have nothing
# to show for a restaurant's company. Offering all of them would bury the few that are useful, so each one
# is tried once against this company and only those that run and return rows are listed. The verdict is
# cached for a day. The trial runs happen a couple of seconds at a time while the report screen is open,
# so the list fills in over the first few seconds instead of blocking the screen once.
PROBE_DAYS = 365  # window the trial run uses: "does this company have anything for this report at all"
PROBE_TTL = 24 * 60 * 60
PROBE_SLICE_SECONDS = 2.5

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
# Reports that cannot run from here: they need a desk-only context (a tree view, a print-only layout) or one
# item picked first (Item Variant Details)
SKIP = {"Consolidated Financial Statement", "Item Variant Details"}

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


# --------------------------------------------------------------------------- which reports are worth showing
def _probe_key(company):
	return f"rpos_erp_probe::{company}"


def _probe_load(company):
	state = frappe.cache().get_value(_probe_key(company))
	if not isinstance(state, dict) or not isinstance(state.get("results"), dict):
		state = {"results": {}}
	return state


def _probe_save(company, state):
	frappe.cache().set_value(_probe_key(company), state, expires_in_sec=PROBE_TTL)


def _doctype_has_rows(doctype, company, seen):
	"""Cheap pre-check: a report on a doctype with no documents cannot have anything to show."""
	if not doctype:
		return True
	if doctype in seen:
		return seen[doctype]
	try:
		meta = frappe.get_meta(doctype)
		filters = {"company": company} if meta.has_field("company") else {}
		seen[doctype] = bool(frappe.db.get_value(doctype, filters, "name"))
	except Exception:
		seen[doctype] = True  # single / virtual doctype, or no table: let the trial run decide
	return seen[doctype]


def _execute(name, filters):
	"""Run a report from catalog() as the system user. The callers have checked that this is a POS Admin.

	POS Admins have no ERPNext roles, so ERPNext would refuse with "You don't have access to Report".
	The filters are built here from the outlet, never taken from the browser."""
	from frappe.desk.query_report import run as run_query_report

	from restaurant_pos.api import _as_system

	if name == "Stock Ageing":
		# it adds a time to the date as text, and its "range" is a list of age limits in days, not a period
		filters = dict(filters, to_date=str(filters["to_date"]), range="30, 60, 90")
	return _as_system(run_query_report, name, filters=filters, ignore_prepared_report=True,
					  are_default_filters=False) or {}


def _probe_one(entry, outlet, from_date, to_date):
	"""Run a report once and say whether it works here. Never raises, never logs: failing is the answer."""
	messages = list(frappe.local.message_log or [])
	frappe.db.savepoint("rpos_erp_probe")
	try:
		res = _execute(entry["name"], _filters(outlet, from_date, to_date))
		rows = [r for r in (res.get("result") or []) if r not in (None, "", [])]
		return {"ok": 1, "rows": len(rows)}
	except Exception as e:
		frappe.db.rollback(save_point="rpos_erp_probe")
		return {"ok": 0, "rows": 0, "err": frappe.utils.strip_html(str(e))[:160]}
	finally:
		# messages of a trial run ("Please select Customer") must not pop up on the report screen
		frappe.local.message_log = messages


def available(outlet, budget=PROBE_SLICE_SECONDS):
	"""The ERPNext reports that run and have data for this outlet's company.

	Returns (entries, pending, total): `pending` is how many have not been tried yet, so the screen can
	say the list is still filling in and ask again. Nothing is tried for longer than `budget` seconds.
	"""
	entries = catalog()
	company = outlet.company
	state = _probe_load(company)
	results = state["results"]
	to_date = getdate(nowdate())
	from_date = add_days(to_date, -PROBE_DAYS)
	seen_doctypes = {}
	deadline = time.monotonic() + max(0.0, flt(budget))
	changed = False
	for entry in entries:
		if entry["name"] in results:
			continue
		if not _doctype_has_rows(entry.get("ref_doctype"), company, seen_doctypes):
			results[entry["name"]] = {"ok": 1, "rows": 0, "err": "no documents"}
			changed = True
			continue
		if time.monotonic() >= deadline:
			break
		results[entry["name"]] = _probe_one(entry, outlet, from_date, to_date)
		changed = True
	if changed:
		_probe_save(company, state)
	good = [e for e in entries if cint((results.get(e["name"]) or {}).get("rows")) > 0]
	pending = sum(1 for e in entries if e["name"] not in results)
	return good, pending, len(entries)


@frappe.whitelist()
def rescan():
	"""Forget what was learned about this company's ERPNext reports and try them all again."""
	from restaurant_pos.api import ADMIN, _outlet, _staff

	_staff(None, ADMIN)
	frappe.cache().delete_value(_probe_key(_outlet().company))
	return True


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
	entry = _entry(key)
	filters = _filters(outlet, from_date, to_date)
	try:
		res = _execute(entry["name"], filters)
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
			{"label": _("Period"), "value": f"{fmt_date(getdate(from_date))} - {fmt_date(getdate(to_date))}", "type": "text"},
		],
		"note": _("Run by ERPNext. Period and company come from the POS; every other filter uses the ERPNext default."),
	}
	if note:
		out["finding"] = frappe.utils.strip_html(str(note))[:400]
	if not rows:
		out["finding"] = _("ERPNext returned no rows for this company and period.")
	return out
