"""Procurement reports for the POS report screen (registered in reports.py): supplier performance, budgets &
approvals, supplier invoice matching, pending orders and purchase trend."""

import frappe
from frappe import _
from frappe.utils import date_diff, flt, get_first_day, get_last_day, getdate, nowdate

from restaurant_pos import procurement, procurement_core as core
from restaurant_pos.reports_ops import _outlets, _pct, _sql


def _not_ready():
	return {"kpis": [], "note": _("Run bench migrate to finish installing the procurement features.")}


def _r_supplier_performance(o, f, t, fv=None):
	if not procurement.schema_ready():
		return _not_ready()
	p = {"o": _outlets(o, fv), "f": f, "t": t}
	pos = _sql("""select p.name, p.supplier, p.expected_date, sum(least(i.received_qty, i.qty) * i.rate) got, sum(i.qty * i.rate) ordered
		from `tabRPOS Purchase` p join `tabRPOS Purchase Item` i on i.parent=p.name and i.parenttype='RPOS Purchase'
		where p.outlet in %(o)s and p.status in ('Partly Received', 'Received') and p.order_date between %(f)s and %(t)s
		group by p.name, p.supplier, p.expected_date""", p)
	first = dict(frappe.db.sql("""select d.parent, date(min(d.received_on)) from `tabRPOS Purchase Delivery` d
		where d.parenttype='RPOS Purchase' and d.parent in %s group by d.parent""", (tuple(x.name for x in pos) or ("",),)))
	agg = {}
	for x in pos:
		a = agg.setdefault(x.supplier, frappe._dict(supplier=x.supplier, n=0, with_date=0, on_time=0, got=0.0, ordered=0.0))
		a.n += 1
		a.got += flt(x.got)
		a.ordered += flt(x.ordered)
		if x.expected_date:
			a.with_date += 1
			if first.get(x.name) and getdate(first[x.name]) <= getdate(x.expected_date):
				a.on_time += 1
	orders = list(agg.values())
	qc = {r.supplier: r for r in _sql("""select supplier, count(*) n, sum(case when result='Pass' then 1 else 0 end) passed,
		sum(rejected_value) rejected from `tabRPOS Receiving Check` where outlet in %(o)s and date(creation) between %(f)s and %(t)s
		group by supplier""", p)}
	inv = {r.supplier: r for r in _sql("""select supplier, count(*) n,
		sum(case when status='Posted' and ifnull(approved_by, '')='' then 1 else 0 end) matched, sum(difference) over_billed
		from `tabRPOS Supplier Invoice` where outlet in %(o)s and invoice_date between %(f)s and %(t)s group by supplier""", p)}
	names = dict(frappe.db.sql("select name, supplier_name from `tabSupplier`"))
	rows = []
	for s in sorted({*(r.supplier for r in orders), *qc, *inv}):
		r = next((x for x in orders if x.supplier == s), frappe._dict())
		q, i = qc.get(s) or frappe._dict(), inv.get(s) or frappe._dict()
		on_time = _pct(r.on_time, r.with_date) if r.with_date else None
		fill = _pct(r.got, r.ordered) if flt(r.ordered) else None
		qc_pass = _pct(q.passed, q.n) if q.n else None
		matched = _pct(i.matched, i.n) if i.n else None
		rows.append([names.get(s, s), r.n or 0, on_time, fill, qc_pass, flt(q.rejected), matched, flt(i.over_billed),
					 core.supplier_score(on_time, fill, qc_pass, matched)])
	rows.sort(key=lambda x: (x[8] is None, -(x[8] or 0)))
	return {
		"kpis": [{"label": _("Suppliers"), "value": len(rows), "type": "int"},
				 {"label": _("Rejected at the door"), "value": sum(r[5] for r in rows), "type": "currency"},
				 {"label": _("Over-billed (invoices)"), "value": sum(r[7] for r in rows), "type": "currency"}],
		"charts": [{"title": _("Supplier score"), "horizontal": 1, "rows": [{"label": r[0], "value": r[8]} for r in rows if r[8] is not None][:15]}],
		"tables": [{"title": _("Suppliers"),
					"columns": [_("Supplier"), _("Orders"), _("On time %"), _("Fill rate %"), _("Quality pass %"), _("Rejected value"),
								_("Invoices matched %"), _("Over-billed"), _("Score")],
					"types": ["text", "int", "pct", "pct", "pct", "currency", "pct", "currency", "float"],
					"rows": rows}],
		"note": _("On time: first delivery on or before the expected date. Fill rate: value received of value ordered. Quality: "
				  "receiving checks passed. Matched: supplier invoices posted without an Admin override. Score = on time 30%, fill 30%, "
				  "quality 25%, invoices 15% of what is known."),
	}


def _r_purchase_budget(o, f, t, fv=None):
	if not procurement.schema_ready():
		return _not_ready()
	p = {"o": _outlets(o, fv), "f": get_first_day(getdate(f)), "t": get_last_day(getdate(t))}
	budgets = _sql("""select outlet, month, ifnull(category, '') category, amount from `tabRPOS Purchase Budget`
		where outlet in %(o)s and month between %(f)s and %(t)s order by month, category""", p)
	spent = {}
	for r in _sql("""select p.outlet, date_format(p.order_date, '%%Y-%%m-01') m, ifnull(rm.category, '') category, sum(i.qty * i.rate) v
		from `tabRPOS Purchase` p join `tabRPOS Purchase Item` i on i.parent=p.name and i.parenttype='RPOS Purchase'
		left join `tabRPOS Raw Material` rm on rm.name=i.item where p.outlet in %(o)s and p.status in %(s)s
		and p.order_date between %(f)s and %(t)s group by p.outlet, m, ifnull(rm.category, '')""", dict(p, s=procurement.SPENDING)):
		spent[(r.outlet, r.m, r.category)] = flt(r.v)
	rows = []
	for b in budgets:
		m = str(get_first_day(b.month))
		used = sum(v for (ol, mm, c), v in spent.items() if ol == b.outlet and mm == m and (not b.category or c == b.category))
		rows.append([b.outlet, b.month, b.category or _("All purchases"), b.amount, used, flt(b.amount) - used, _pct(used, b.amount)])
	overrides = _sql("""select date(creation) d, outlet, staff, amount, reason, details from `tabRPOS Audit Log`
		where log_type='Budget Override' and outlet in %(o)s and date(creation) between %(f)s and %(t)s order by creation desc""",
					 dict(p, f=f, t=t))
	alerts = _sql("""select name, supplier, order_date, approved_by, price_alerts from `tabRPOS Purchase`
		where outlet in %(o)s and ifnull(price_alerts, '') != '' and order_date between %(f)s and %(t)s order by order_date desc""",
				  dict(p, f=f, t=t))
	staff = dict(frappe.db.sql("select name, staff_name from `tabRPOS Staff`"))
	return {
		"kpis": [{"label": _("Budgeted"), "value": sum(flt(r[3]) for r in rows), "type": "currency"},
				 {"label": _("Ordered"), "value": sum(flt(r[4]) for r in rows if r[2] == _("All purchases")) or sum(spent.values()),
				  "type": "currency"},
				 {"label": _("Budgets over"), "value": sum(1 for r in rows if r[5] < 0), "type": "int"},
				 {"label": _("Budget overrides"), "value": len(overrides), "type": "int"},
				 {"label": _("Orders with price alerts"), "value": len(alerts), "type": "int"}],
		"tables": [
			{"title": _("Budget vs ordered"), "columns": [_("Outlet"), _("Month"), _("Category"), _("Budget"), _("Ordered"), _("Left"), _("Used %")],
			 "types": ["text", "date", "text", "currency", "currency", "currency", "pct"], "rows": rows},
			{"title": _("Budget overrides"), "columns": [_("Date"), _("Outlet"), _("By"), _("Over by"), _("Reason"), _("Budgets")],
			 "types": ["date", "text", "text", "currency", "text", "text"],
			 "rows": [[x.d, x.outlet, staff.get(x.staff, x.staff), x.amount, x.reason, x.details] for x in overrides]},
			{"title": _("Price alerts"), "columns": [_("Order"), _("Supplier"), _("Date"), _("Placed by"), _("Alerts")],
			 "types": ["text", "text", "date", "text", "text"],
			 "rows": [[x.name, x.supplier, x.order_date, staff.get(x.approved_by, x.approved_by), x.price_alerts] for x in alerts]},
		],
		"note": _("Ordered = purchase orders placed in the month (ordered, partly received or received) at the order rate, before VAT."),
	}


def _r_open_orders(o, f, t, fv=None):
	"""Blueprint 8 (Purchase): pending purchase orders (any date, still to come) and the purchase trend over the period."""
	p = {"o": _outlets(o, fv), "f": f, "t": t}
	today = getdate(nowdate())
	open_po = _sql("""select p.name, p.outlet, p.supplier, p.status, p.order_date, p.expected_date, p.created_by,
		sum(greatest(i.qty - ifnull(i.received_qty, 0), 0) * i.rate) open_value, sum(i.qty * i.rate) ordered
		from `tabRPOS Purchase` p join `tabRPOS Purchase Item` i on i.parent=p.name and i.parenttype='RPOS Purchase'
		where p.outlet in %(o)s and p.status in ('Ordered', 'Partly Received') group by p.name order by p.expected_date is null, p.expected_date""", p)
	names = dict(frappe.db.sql("select name, supplier_name from `tabSupplier`"))
	rows, overdue, overdue_value = [], 0, 0.0
	for x in open_po:
		late = date_diff(today, x.expected_date) if x.expected_date and getdate(x.expected_date) < today else 0
		if late:
			overdue += 1
			overdue_value += flt(x.open_value)
		rows.append([x.name, x.outlet, names.get(x.supplier, x.supplier), _(x.status), x.order_date, x.expected_date, late,
					 flt(x.ordered), flt(x.open_value)])
	mr = _sql("""select name, outlet, status, priority, required_by, total_estimate, creation from `tabRPOS Material Request`
		where outlet in %(o)s and status in ('Pending', 'Approved') and ifnull(purchase, '')='' order by creation""", p)
	# trend: spend per week (period <= 120 days) or per month, by material category
	weekly = date_diff(t, f) <= 120
	bucket = "date_sub(p.order_date, interval weekday(p.order_date) day)" if weekly else "date_format(p.order_date, '%%Y-%%m-01')"
	trend = _sql(f"""select {bucket} b, ifnull(rm.category, '') category, sum(i.qty * i.rate) v
		from `tabRPOS Purchase` p join `tabRPOS Purchase Item` i on i.parent=p.name and i.parenttype='RPOS Purchase'
		left join `tabRPOS Raw Material` rm on rm.name=i.item
		where p.outlet in %(o)s and p.status in ('Ordered', 'Partly Received', 'Received') and p.order_date between %(f)s and %(t)s
		group by b, category order by b""", p)
	labels = sorted({str(r.b) for r in trend})
	cats = {}
	for r in trend:
		cats.setdefault(r.category or _("Uncategorised"), {})[str(r.b)] = flt(r.v)
	top = sorted(cats, key=lambda c: -sum(cats[c].values()))
	colors = ["#9e2a2b", "#0e5a4a", "#c58b2a", "#3a5a8c", "#6b4e8c", "#1b2320"]
	series = [{"name": c, "values": [cats[c].get(lb, 0) for lb in labels], "color": colors[i]} for i, c in enumerate(top[:5])]
	if len(top) > 5:
		series.append({"name": _("Other"), "values": [sum(cats[c].get(lb, 0) for c in top[5:]) for lb in labels], "color": colors[5]})
	return {
		"kpis": [{"label": _("Open purchase orders"), "value": len(rows), "type": "int"},
				 {"label": _("Still to be delivered"), "value": sum(r[8] for r in rows), "type": "currency"},
				 {"label": _("Overdue orders"), "value": overdue, "type": "int"},
				 {"label": _("Overdue value"), "value": overdue_value, "type": "currency"},
				 {"label": _("Requests not ordered yet"), "value": len(mr), "type": "int"},
				 {"label": _("Ordered in the period"), "value": sum(flt(r.v) for r in trend), "type": "currency"}],
		"lines": [{"title": _("Purchases per week by category") if weekly else _("Purchases per month by category"), "labels": labels,
				   "type": "currency", "series": series}] if len(labels) > 1 else [],
		"tables": [
			{"title": _("Pending purchase orders"), "columns": [_("Order"), _("Outlet"), _("Supplier"), _("Status"), _("Ordered on"), _("Expected"),
															 _("Days late"), _("Order value"), _("Still to come")],
			 "types": ["text", "text", "text", "text", "date", "date", "int", "currency", "currency"], "rows": rows},
			{"title": _("Material requests waiting for an order"), "columns": [_("Request"), _("Outlet"), _("Status"), _("Priority"), _("Needed by"),
																			  _("Estimate")],
			 "types": ["text", "text", "text", "text", "date", "currency"],
			 "rows": [[r.name, r.outlet, _(r.status), _(r.priority or ""), r.required_by, r.total_estimate] for r in mr]},
		],
		"note": _("Pending orders and requests are today's, whatever the period. The trend is purchase orders placed in the period at the "
				  "order rate, before VAT."),
	}


def _r_supplier_invoices(o, f, t, fv=None):
	if not procurement.schema_ready():
		return _not_ready()
	p = {"o": _outlets(o, fv), "f": f, "t": t}
	rows = _sql("""select name, invoice_date, supplier, invoice_no, purchase, purchase_receipt, status, grand_amount, difference,
		problems, approved_by, decision_note, purchase_invoice from `tabRPOS Supplier Invoice`
		where outlet in %(o)s and invoice_date between %(f)s and %(t)s order by invoice_date desc, creation desc""", p)
	waiting = _sql("""select count(*) n, sum(d.grand_amount) v from `tabRPOS Purchase Delivery` d join `tabRPOS Purchase` p on p.name=d.parent
		where d.parenttype='RPOS Purchase' and p.outlet in %(o)s and ifnull(d.purchase_receipt, '') != '' and ifnull(d.purchase_invoice, '') = ''
		and not exists (select 1 from `tabRPOS Supplier Invoice` si where si.purchase_receipt=d.purchase_receipt and si.status != 'Rejected')""", p)[0]
	names = dict(frappe.db.sql("select name, supplier_name from `tabSupplier`"))
	staff = dict(frappe.db.sql("select name, staff_name from `tabRPOS Staff`"))
	return {
		"kpis": [{"label": _("Invoices"), "value": len(rows), "type": "int"},
				 {"label": _("Matched first time"), "value": sum(1 for r in rows if r.status == "Posted" and not r.approved_by), "type": "int"},
				 {"label": _("Waiting for an Admin"), "value": sum(1 for r in rows if r.status == "Mismatch"), "type": "int"},
				 {"label": _("Over-billed"), "value": sum(flt(r.difference) for r in rows), "type": "currency"},
				 {"label": _("Deliveries without an invoice"), "value": waiting.n or 0, "type": "int"},
				 {"label": _("Their value"), "value": flt(waiting.v), "type": "currency"}],
		"tables": [{"title": _("Supplier invoices"),
					"columns": [_("Entry"), _("Date"), _("Supplier"), _("Invoice no"), _("Order"), _("Status"), _("Total"), _("Over-billed"),
								_("Problems"), _("Decided by"), _("Note"), _("Purchase Invoice")],
					"types": ["text", "date", "text", "text", "text", "text", "currency", "currency", "text", "text", "text", "text"],
					"rows": [[r.name, r.invoice_date, names.get(r.supplier, r.supplier), r.invoice_no, r.purchase, _(r.status), r.grand_amount,
							  r.difference, r.problems, staff.get(r.approved_by, r.approved_by), r.decision_note, r.purchase_invoice] for r in rows]}],
		"note": _("Over-billed = billed above what was received at the order rate. Deliveries without an invoice: received into stock, "
				  "no Purchase Invoice yet (all outlets in the filter, any date)."),
	}
