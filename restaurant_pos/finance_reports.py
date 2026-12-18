"""Cash, bank, budget and day-end reports for the POS report screen (registered in reports.py)."""

import frappe
from frappe import _
from frappe.utils import add_months, flt, get_first_day, get_last_day, getdate

from restaurant_pos import finance, finance_core as core
from restaurant_pos.reports_ops import _outlets, _sql


def _not_ready():
	return {"kpis": [], "note": _("Run bench migrate to finish installing cash, bank and day-end features.")}


def _r_petty_cash(o, f, t, fv=None):
	if not finance.schema_ready():
		return _not_ready()
	p = {"o": _outlets(o, fv), "f": f, "t": t}
	rows = _sql("""select name, posting_date, outlet, movement_type, category, party, description, reference, amount, tax_amount, status,
		staff, approved_by, journal_entry from `tabRPOS Cash Movement` where outlet in %(o)s and posting_date between %(f)s and %(t)s
		order by posting_date desc, creation desc""", p)
	kinds = {"Expense": "Expense", "Withdrawal": "Pay Out", "Top-up": "Pay In"}
	for r in _sql("""select name, posting_date, outlet, entry_type, reason, explanation, employee, amount, status, entered_by, approved_by,
			journal_entry from `tabRPOS Cash Entry` where outlet in %(o)s and posting_date between %(f)s and %(t)s
			and entry_type in ('Expense', 'Withdrawal', 'Top-up')""", p):
		rows.append(frappe._dict(r, movement_type=kinds[r.entry_type], category=r.reason, description=r.explanation, party=r.employee,
								 status="Rejected" if r.status == "Cancelled" else "Posted", staff=r.entered_by))
	rows = sorted(rows, key=lambda r: str(r.posting_date), reverse=True)
	staff = dict(frappe.db.sql("select name, staff_name from `tabRPOS Staff`"))
	live = [r for r in rows if r.status == "Posted"]
	by_type, by_cat = {}, {}
	for r in live:
		by_type[r.movement_type] = by_type.get(r.movement_type, 0) + flt(r.amount)
		if r.movement_type == "Expense":
			by_cat[r.category or _("Other")] = by_cat.get(r.category or _("Other"), 0) + flt(r.amount)
	return {
		"kpis": [{"label": _("Expenses"), "value": by_type.get("Expense", 0), "type": "currency"},
				 {"label": _("Paid out"), "value": by_type.get("Pay Out", 0), "type": "currency"},
				 {"label": _("Paid in"), "value": by_type.get("Pay In", 0), "type": "currency"},
				 {"label": _("Banked from the drawer"), "value": by_type.get("Bank Deposit", 0), "type": "currency"},
				 {"label": _("Not posted"), "value": sum(1 for r in rows if r.status == "Failed"), "type": "int"}],
		"charts": [{"title": _("Expenses by category"), "rows": [{"label": k, "value": v} for k, v in sorted(by_cat.items(), key=lambda x: -x[1])]}],
		"tables": [{"title": _("Cash in and out"),
					"columns": [_("Entry"), _("Date"), _("Outlet"), _("Type"), _("Category"), _("To / from"), _("What for"), _("Receipt"),
								_("Amount"), _("VAT"), _("Status"), _("By"), _("Approved by"), _("Journal Entry")],
					"types": ["text", "date", "text", "text", "text", "text", "text", "text", "currency", "currency", "text", "text", "text", "text"],
					"rows": [[r.name, r.posting_date, r.outlet, _(r.movement_type), r.category, staff.get(r.party, r.party), r.description, r.reference, r.amount,
							  r.tax_amount, _(r.status), staff.get(r.staff, r.staff), staff.get(r.approved_by, r.approved_by), r.journal_entry]
							 for r in rows]}],
		"note": _("The cash book: every movement of cash in or out of a drawer that is not a sale or a refund. It changes what the "
				  "shift's drawer should hold. An entry without a Journal Entry has a reason that is not linked to an account."),
	}


def _r_bank_rec(o, f, t, fv=None):
	if not finance.schema_ready():
		return _not_ready()
	p = {"o": _outlets(o, fv), "f": f, "t": t}
	lines = _sql("""select name, outlet, bank_account, line_date, description, reference, amount, status, match_kind, fee_amount,
		matched_by, note from `tabRPOS Bank Line` where outlet in %(o)s and line_date between %(f)s and %(t)s order by line_date desc""", p)
	staff = dict(frappe.db.sql("select name, staff_name from `tabRPOS Staff`"))
	k = lambda st: [x for x in lines if x.status == st]  # noqa: E731
	return {
		"kpis": [{"label": _("Bank lines"), "value": len(lines), "type": "int"},
				 {"label": _("Matched"), "value": len(k("Matched")), "type": "int"},
				 {"label": _("Unmatched"), "value": len(k("Unmatched")), "type": "int"},
				 {"label": _("Unmatched value"), "value": sum(flt(x.amount) for x in k("Unmatched")), "type": "currency"},
				 {"label": _("Card fees booked"), "value": sum(flt(x.fee_amount) for x in lines), "type": "currency"},
				 {"label": _("Money in"), "value": sum(flt(x.amount) for x in lines if flt(x.amount) > 0), "type": "currency"},
				 {"label": _("Money out"), "value": -sum(flt(x.amount) for x in lines if flt(x.amount) < 0), "type": "currency"}],
		"tables": [{"title": _("Unmatched queue"), "columns": [_("Line"), _("Date"), _("Description"), _("Reference"), _("Amount")],
					"types": ["text", "date", "text", "text", "currency"],
					"rows": [[x.name, x.line_date, x.description, x.reference, x.amount] for x in k("Unmatched")]},
				   {"title": _("Bank statement lines"),
					"columns": [_("Line"), _("Outlet"), _("Account"), _("Date"), _("Description"), _("Amount"), _("Status"), _("Matched to"),
								_("Fee"), _("By"), _("Note")],
					"types": ["text", "text", "text", "date", "text", "currency", "text", "text", "currency", "text", "text"],
					"rows": [[x.name, x.outlet, x.bank_account, x.line_date, x.description, x.amount, _(x.status), x.match_kind, x.fee_amount,
							  staff.get(x.matched_by, x.matched_by), x.note] for x in lines]}],
		"note": _("Import statements and work the queue in Masters > Bank reconciliation. Card takings are settled when the bank "
				  "line arrives: the gap up to the fee tolerance is booked as Bank Charges."),
	}


def _r_budget_actual(o, f, t, fv=None):
	if not finance.schema_ready():
		return _not_ready()
	outlets = [frappe.get_cached_doc("RPOS Outlet", x) for x in _outlets(o, fv)]
	first = get_first_day(getdate(f))
	rows, chart = [], []
	labels = {"net_sales": _("Net sales"), "food_cost": _("Food cost"), "labor_cost": _("Labour"), "other_expenses": _("Other expenses"),
			  "petty_cash": _("Petty cash")}
	m = first
	while m <= getdate(t):
		budgets = frappe.get_all("RPOS Outlet Budget", filters={"outlet": ["in", [x.name for x in outlets]], "month": m},
								 fields=list(finance.BUDGET_KEYS))
		if budgets:
			b = {k: sum(flt(x.get(k)) for x in budgets) for k in finance.BUDGET_KEYS}
			last = get_last_day(m)
			act = finance.actuals(outlets, m, min(last, getdate(t)))
			for key in finance.BUDGET_KEYS:
				line = core.budget_line(key, b[key], act[key], 1.0)
				if line["budget"] or line["actual"]:
					rows.append([str(m)[:7], labels[key], line["budget"], line["actual"], line["diff"], line["pct"], _(line["status"])])
			chart.append({"label": str(m)[:7], "values": [b["net_sales"], act["net_sales"]]})
		m = add_months(m, 1)
	behind = sum(1 for r in rows if r[6] == _("Behind"))
	return {
		"kpis": [{"label": _("Months with a budget"), "value": len(chart), "type": "int"},
				 {"label": _("Sales budget"), "value": sum(r[2] for r in rows if r[1] == labels["net_sales"]), "type": "currency"},
				 {"label": _("Actual sales"), "value": sum(r[3] for r in rows if r[1] == labels["net_sales"]), "type": "currency"},
				 {"label": _("Lines behind budget"), "value": behind, "type": "int"}],
		"columns": [{"title": _("Net sales: budget and actual"), "type": "currency",
					 "names": [_("Budget"), _("Actual")], "rows": chart}] if chart else [],
		"tables": [{"title": _("Budget vs actual"), "columns": [_("Month"), _("Line"), _("Budget"), _("Actual"), _("Difference"), _("Difference %"),
																 _("Status")],
					"types": ["text", "text", "currency", "currency", "currency", "pct", "text"], "rows": rows}],
		"note": _("Budgets are set per outlet and month in Masters > Budgets. Actuals come from the Profit & loss: net sales, food cost "
				  "with waste, labour, other expense accounts, and petty cash expenses. A month that is not over is compared in full."),
	}


def _r_day_close(o, f, t, fv=None):
	if not finance.schema_ready():
		return _not_ready()
	outs = _outlets(o, fv)
	p = {"o": outs, "f": f, "t": t}
	days = _sql("""select name, outlet, business_date, status, bills, net_sales, tax_amount, discounts, voids, refunds, cash_variance,
		exceptions, warnings, closed_by, closed_at, override_by, override_reason from `tabRPOS Day Close`
		where outlet in %(o)s and business_date between %(f)s and %(t)s order by business_date desc, outlet""", p)
	staff = dict(frappe.db.sql("select name, staff_name from `tabRPOS Staff`"))
	sales_days = _sql("""select outlet, posting_date d from `tabRPOS Bill` where outlet in %(o)s and posting_date between %(f)s and %(t)s
		and status in ('Paid', 'Refunded') group by outlet, posting_date""", p)
	closed = {(x.outlet, str(x.business_date)) for x in days if x.status in ("Closed", "Closed with Override")}
	not_closed = [[x.outlet, x.d] for x in sales_days if (x.outlet, str(x.d)) not in closed]
	exc = _sql("""select c.area, c.check_name, count(*) n from `tabRPOS Day Close Check` c join `tabRPOS Day Close` d on d.name=c.parent
		where d.outlet in %(o)s and d.business_date between %(f)s and %(t)s and c.result='Exception' group by c.area, c.check_name
		order by n desc""", p)
	latest = getdate(t)
	ho = finance.consolidated(latest, [frappe._dict(name=x, outlet_name=frappe.db.get_value("RPOS Outlet", x, "outlet_name")) for x in outs])
	return {
		"kpis": [{"label": _("Days closed"), "value": len(closed), "type": "int"},
				 {"label": _("Closed with an override"), "value": sum(1 for x in days if x.status == "Closed with Override"), "type": "int"},
				 {"label": _("Trading days not closed"), "value": len(not_closed), "type": "int"},
				 {"label": _("Cash variance"), "value": sum(flt(x.cash_variance) for x in days), "type": "currency"}],
		"charts": [{"title": _("Exceptions met at day end"), "horizontal": 1, "rows": [{"label": f"{x.area} · {_(x.check_name)}", "value": x.n} for x in exc]}],
		"tables": [
			{"title": _("Head-office summary for {0}").format(latest),
			 "columns": [_("Outlet"), _("Date"), _("Status"), _("Bills"), _("Net sales"), _("VAT"), _("Discounts"), _("Voids"), _("Refunds"),
						 _("Cash variance"), _("Exceptions")],
			 "types": ["text", "date", "text", "int", "currency", "currency", "currency", "currency", "currency", "currency", "int"], "rows": ho},
			{"title": _("Day-end closes"),
			 "columns": [_("Close"), _("Outlet"), _("Date"), _("Status"), _("Bills"), _("Net sales"), _("Cash variance"), _("Exceptions"),
						 _("Warnings"), _("Closed by"), _("At"), _("Override by"), _("Reason")],
			 "types": ["text", "text", "date", "text", "int", "currency", "currency", "int", "int", "text", "datetime", "text", "text"],
			 "rows": [[x.name, x.outlet, x.business_date, _(x.status), x.bills, x.net_sales, x.cash_variance, x.exceptions, x.warnings,
					   staff.get(x.closed_by, x.closed_by), x.closed_at, staff.get(x.override_by, x.override_by), x.override_reason] for x in days]},
			{"title": _("Trading days not closed"), "columns": [_("Outlet"), _("Date")], "types": ["text", "date"], "rows": not_closed},
		],
		"note": _("A day is closed on the Day end screen. Exceptions (open orders or shifts, unposted bills, unmatched card "
				  "batches...) block it unless an authorised person writes why."),
	}
