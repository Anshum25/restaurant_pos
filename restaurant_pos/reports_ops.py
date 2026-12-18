"""Operational reports: the day-to-day lists and breakdowns a restaurant manager opens most
(bill register, online orders, cancellations, discounts, add-ons, customers, dayparts, tips, ...).

Each `_r_<key>(outlet, from_date, to_date, filters)` returns the dict the portal's report screen renders
(kpis, charts, lines, tables, note), like the reports in reports.py and insights.py, and is registered there.

Most of them take an "Outlet" filter: Admins can pick "All outlets" (outlets in the same currency).
"Net sales" here is net of VAT: grand_total - tax_amount, as in insights.py.
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import add_days, add_years, cint, flt, getdate, nowdate

from restaurant_pos import saudi_time as st
from restaurant_pos.api import _staff

ALL = "__all__"
NET = "(b.grand_total - b.tax_amount)"
SCOPE = "b.outlet in %(outlets)s and b.status='Paid' and b.posting_date between %(from)s and %(to)s"
BILLS = f"from `tabRPOS Bill` b where {SCOPE}"
BILL_ITEMS = f"from `tabRPOS Bill` b join `tabRPOS Bill Item` i on i.parent=b.name and i.parenttype='RPOS Bill' where {SCOPE}"
ORDER_SCOPE = "o.outlet in %(outlets)s and o.posting_date between %(from)s and %(to)s"
CHANNEL = "coalesce(nullif(o.channel_name, ''), o.channel_source)"
MAX_ROWS = 2000


def _sql(q, p=None):
	return frappe.db.sql(q, p, as_dict=True)


def _pct(part, whole):
	return flt(part) / flt(whole) * 100 if flt(whole) else 0


def _change(cur, prev):
	return (flt(cur) - flt(prev)) / abs(flt(prev)) * 100 if flt(prev) else None


# --------------------------------------------------------------------------- outlet filter
def _same_currency_outlets(o):
	from restaurant_pos import pnl

	return pnl._outlets(o)


def outlet_filter(o):
	"""Admins with more than one outlet get an Outlet filter with "All outlets"; everyone else sees their own outlet."""
	if _staff(None, None).role_type != "Admin":
		return []
	outlets = _same_currency_outlets(o)
	opts = [[x.name, x.outlet_name] for x in outlets]
	if o.name not in {x.name for x in outlets}:
		opts.append([o.name, o.outlet_name])
	if len(opts) < 2:
		return []
	return [{"key": "outlet", "label": _("Outlet"), "default": o.name, "options": [[ALL, _("All outlets")], *_groups(outlets), *opts]}]


def _groups(outlets):
	"""Brand / region / zone choices for the outlet filter (head office, multioutlet.py): "brand:<name>" etc."""
	if not frappe.get_meta("RPOS Outlet").has_field("brand"):
		return []
	names = [x.name for x in outlets]
	rows = frappe.get_all("RPOS Outlet", filters={"name": ["in", names or [""]]}, fields=["brand", "region", "area_zone"])
	out = []
	for key, label in (("brand", _("Brand")), ("region", _("Region")), ("area_zone", _("Zone"))):
		for v in sorted({r[key] for r in rows if r[key]}):
			out.append([f"{'zone' if key == 'area_zone' else key}:{v}", f"{label}: {v}"])
	return out


def _outlets(o, fv):
	chosen = (fv or {}).get("outlet") or o.name
	if chosen == ALL:
		names = [x.name for x in _same_currency_outlets(o)]
		return tuple(names or [o.name])
	kind, sep, key = str(chosen).partition(":")
	if sep and kind in ("brand", "region", "zone"):
		from restaurant_pos import multioutlet

		names = multioutlet.outlets_in(kind, key, [x.name for x in _same_currency_outlets(o)])
		return tuple(names or [""])
	return (chosen,)


def _p(o, f, t, fv=None, **extra):
	return {"outlets": _outlets(o, fv), "from": f, "to": t, **extra}


def with_filters(*extra):
	"""Outlet filter plus report-specific selects (labels translated when the list is built)."""
	def spec(o):
		return outlet_filter(o) + [dict(x, label=_(x["label"]), options=[[v, _(lab)] for v, lab in x["options"]]) for x in extra]
	return spec


def _staff_names():
	return dict(frappe.db.sql("select name, staff_name from `tabRPOS Staff`"))


# --------------------------------------------------------------------------- 1. bill register
def _r_bills(o, f, t, fv=None):
	"""Every paid bill with its amounts, people, payments and invoice."""
	p = _p(o, f, t, fv)
	otype = (fv or {}).get("order_type") or ""
	extra = " and b.order_type=%(otype)s" if otype else ""
	p["otype"] = otype
	rows = _sql(f"""select b.name, timestamp(b.posting_date, b.posting_time) ts, b.order_type, b.table_name,
		{CHANNEL} channel, o.channel_display_id display, coalesce(c.customer_name, b.customer) customer,
		b.waiter, b.settled_by, b.net_total, b.discount_amount, b.tax_amount, b.tip_amount, b.payable_amount,
		b.print_count, coalesce(nullif(b.sales_invoice, ''), b.legacy_no) sales_invoice, b.outlet,
		(select group_concat(concat(pm.mode_of_payment, if(pm.is_credit, ' (credit)', '')) separator ', ')
			from `tabRPOS Bill Payment` pm where pm.parent=b.name and pm.parenttype='RPOS Bill') payments
		from `tabRPOS Bill` b left join `tabRPOS Order` o on o.name=b.`order` left join `tabCustomer` c on c.name=b.customer
		where {SCOPE}{extra} order by b.posting_date desc, b.posting_time desc limit {MAX_ROWS + 1}""", p)
	tot = _sql(f"""select count(*) n, coalesce(sum(b.net_total),0) gross, coalesce(sum(b.discount_amount),0) disc,
		coalesce(sum(b.tax_amount),0) tax, coalesce(sum(b.tip_amount),0) tips, coalesce(sum(b.payable_amount),0) total,
		coalesce(sum(b.print_count > 1),0) reprinted, coalesce(sum(ifnull(b.sales_invoice,'')='' and ifnull(b.legacy_no,'')=''),0) no_invoice
		{BILLS}{extra}""", p)[0]
	names = _staff_names()
	many = len(p["outlets"]) > 1
	cut = len(rows) > MAX_ROWS
	rows = rows[:MAX_ROWS]
	place = lambda r: f"{r.channel} #{r.display or ''}".strip(" #") if r.channel else (r.table_name or _(r.order_type or ""))  # noqa: E731
	return {
		"kpis": [
			{"label": _("Bills"), "value": tot.n, "type": "int"},
			{"label": _("Total collected"), "value": tot.total, "type": "currency"},
			{"label": _("Discounts"), "value": tot.disc, "type": "currency"},
			{"label": _("VAT"), "value": tot.tax, "type": "currency"},
			{"label": _("Tips"), "value": tot.tips, "type": "currency"},
			{"label": _("Printed more than once"), "value": tot.reprinted, "type": "int"},
			{"label": _("Without invoice"), "value": tot.no_invoice, "type": "int"},
		],
		"tables": [{
			"title": _("Bills"), "sub": _("Latest {0} shown. Narrow the period to see all.").format(MAX_ROWS) if cut else None,
			"columns": [_("Bill"), _("Time"), *([_("Outlet")] if many else []), _("Type"), _("Table / channel"), _("Customer"),
						_("Waiter"), _("Cashier"), _("Subtotal"), _("Discount"), _("VAT"), _("Tip"), _("Total"), _("Payment"),
						_("Prints"), _("Invoice")],
			"types": ["text", "datetime", *(["text"] if many else []), "text", "text", "text", "text", "text", "currency", "currency",
					  "currency", "currency", "currency", "text", "int", "text"],
			"rows": [[r.name, r.ts, *([r.outlet] if many else []), _(r.order_type or ""), place(r), r.customer,
					  names.get(r.waiter, r.waiter or ""), names.get(r.settled_by, r.settled_by or ""), r.net_total, r.discount_amount,
					  r.tax_amount, r.tip_amount, r.payable_amount, r.payments or "", r.print_count, r.sales_invoice or ""] for r in rows],
			"bad_above": {13 + (1 if many else 0): 1},
		}],
	}


ORDER_TYPE_FILTER = {"key": "order_type", "label": "Order type", "default": "",
					 "options": [["", "All order types"], ["Dine-in", "Dine-in"], ["Takeaway", "Takeaway"], ["Delivery", "Delivery"]]}


# --------------------------------------------------------------------------- 2. online orders
def _r_online(o, f, t, fv=None):
	"""Delivery-app orders by platform: received, accepted, rejected, cancelled, timings and top dishes."""
	p = _p(o, f, t, fv)
	base = f"""from `tabRPOS Order` o
		left join (select k.`order`, min(k.creation) first_kot, max(k.ready_time) ready from `tabRPOS KOT` k
			where k.outlet in %(outlets)s and date(k.creation) between %(from)s and date_add(%(to)s, interval 1 day) group by k.`order`) k
			on k.`order`=o.name
		where {ORDER_SCOPE} and ifnull(o.channel_source, '') != ''"""
	plat = _sql(f"""select {CHANNEL} label, count(*) orders,
		sum(o.status='Paid') completed,
		sum(o.status='Cancelled' and k.first_kot is null) rejected,
		sum(o.status='Cancelled' and k.first_kot is not null) cancelled,
		sum(o.status not in ('Paid', 'Cancelled')) open_now,
		sum(case when o.status != 'Cancelled' then o.net_total else 0 end) sales,
		sum(o.external_paid) paid_online,
		avg(timestampdiff(second, o.creation, k.first_kot)) / 60 accept_min,
		avg(timestampdiff(second, o.creation, k.ready)) / 60 ready_min
		{base} group by {CHANNEL} order by orders desc""", p)
	reasons = _sql(f"""select coalesce(nullif(o.cancel_reason, ''), %(none)s) label, count(*) n, sum(o.net_total) value
		{base} and o.status='Cancelled' group by label order by n desc""", dict(p, none=_("No reason given")))
	dishes = _sql(f"""select {CHANNEL} platform, oi.item_name, sum(oi.qty) qty, sum(oi.amount) amount
		from `tabRPOS Order` o join `tabRPOS Order Item` oi on oi.parent=o.name and oi.parenttype='RPOS Order'
		where {ORDER_SCOPE} and ifnull(o.channel_source, '') != '' and o.status != 'Cancelled' and oi.voided=0
		group by platform, oi.item_name order by platform, amount desc""", p)
	recent = _sql(f"""select o.creation, {CHANNEL} platform, o.channel_display_id display, o.order_type, o.status, o.net_total,
		o.external_paid, timestampdiff(second, o.creation, k.first_kot) / 60 accept_min,
		timestampdiff(second, o.creation, k.ready) / 60 ready_min, o.cancel_reason
		{base} order by o.creation desc limit 500""", p)
	top, seen = [], defaultdict(int)
	for r in dishes:
		if seen[r.platform] < 10:
			seen[r.platform] += 1
			top.append([r.platform, r.item_name, r.qty, r.amount])
	n = sum(cint(r.orders) for r in plat)
	done = sum(cint(r.orders) - cint(r.rejected) for r in plat)
	sales = sum(flt(r.sales) for r in plat)
	avg_acc = [flt(r.accept_min) * (cint(r.orders) - cint(r.rejected)) for r in plat if r.accept_min is not None]
	status = lambda r: _("Rejected") if r.status == "Cancelled" and r.accept_min is None else _(r.status)  # noqa: E731
	return {
		"kpis": [
			{"label": _("Online orders"), "value": n, "type": "int"},
			{"label": _("Sales (not cancelled)"), "value": sales, "type": "currency"},
			{"label": _("Average basket"), "value": sales / done if done else 0, "type": "currency"},
			{"label": _("Rejected"), "value": sum(cint(r.rejected) for r in plat), "type": "int",
			 "sub": _("{0}% of orders").format(round(_pct(sum(cint(r.rejected) for r in plat), n), 1))},
			{"label": _("Cancelled after accepting"), "value": sum(cint(r.cancelled) for r in plat), "type": "int"},
			{"label": _("Average time to accept"), "value": sum(avg_acc) / done if done and avg_acc else None, "type": "mins"},
		],
		"charts": [{"title": _("Orders by platform"), "rows": [{"label": r.label, "value": cint(r.orders)} for r in plat], "count": 1}],
		"tables": [
			{"title": _("By platform"),
			 "columns": [_("Platform"), _("Orders"), _("Completed"), _("Rejected"), _("Cancelled"), _("Still open"), _("Sales"),
						 _("Avg basket"), _("Paid online"), _("Time to accept"), _("Time to ready")],
			 "types": ["text", "int", "int", "int", "int", "int", "currency", "currency", "int", "mins", "mins"],
			 "rows": [[r.label, r.orders, r.completed, r.rejected, r.cancelled, r.open_now, r.sales,
					   flt(r.sales) / ((cint(r.orders) - cint(r.rejected) - cint(r.cancelled)) or 1), r.paid_online,
					   r.accept_min, r.ready_min] for r in plat]},
			{"title": _("Why orders were rejected or cancelled"), "columns": [_("Reason"), _("Orders"), _("Value")],
			 "types": ["text", "int", "currency"], "rows": [[r.label, r.n, r.value] for r in reasons]},
			{"title": _("Top dishes per platform"), "columns": [_("Platform"), _("Dish"), _("Qty"), _("Sales")],
			 "types": ["text", "text", "qty", "currency"], "rows": top},
			{"title": _("Orders"), "columns": [_("Time"), _("Platform"), _("Order #"), _("Type"), _("Status"), _("Value"), _("Paid online"),
											   _("Time to accept"), _("Time to ready"), _("Reason")],
			 "types": ["datetime", "text", "text", "text", "text", "currency", "text", "mins", "mins", "text"],
			 "rows": [[r.creation, r.platform, r.display, _(r.order_type or ""), status(r), r.net_total,
					   _("Yes") if r.external_paid else _("No"), r.accept_min, r.ready_min, r.cancel_reason or ""] for r in recent]},
		],
		"note": _("Minutes to accept = order received until the kitchen got the ticket (automatic accept counts as 0). "
				  "Rejected = cancelled before the kitchen got it."),
	}


# --------------------------------------------------------------------------- 3. cancellations and voids
def _r_cancels(o, f, t, fv=None):
	"""Cancelled orders and voided items: value lost, reasons, who did it and who approved."""
	p = _p(o, f, t, fv, none=_("No reason given"))
	orders = _sql(f"""select o.creation, o.name, o.order_type, o.`table` tbl, {CHANNEL} channel, o.channel_display_id display,
		o.net_total, o.cancel_reason, ac.staff, ac.approver,
		exists(select 1 from `tabRPOS Order Item` oi where oi.parent=o.name and oi.parenttype='RPOS Order'
			and ifnull(oi.kot, '') != '') cooked
		from `tabRPOS Order` o
		left join (select a.`order`, max(a.staff) staff, max(a.approved_by) approver from `tabRPOS Audit Log` a
			where a.log_type='Order Cancel' and a.outlet in %(outlets)s group by a.`order`) ac on ac.`order`=o.name
		where {ORDER_SCOPE} and o.status='Cancelled' order by o.creation desc limit {MAX_ROWS}""", p)
	voids = _sql(f"""select o.creation, o.name, oi.item_name, oi.void_qty qty, oi.void_qty * oi.rate value,
		coalesce(nullif(oi.void_reason, ''), %(none)s) reason, ifnull(oi.kot, '') != '' cooked
		from `tabRPOS Order` o join `tabRPOS Order Item` oi on oi.parent=o.name and oi.parenttype='RPOS Order'
		where {ORDER_SCOPE} and o.status != 'Cancelled' and oi.void_qty > 0 order by o.creation desc limit {MAX_ROWS}""", p)
	people = _sql("""select a.staff, a.approved_by, sum(a.log_type='Order Cancel') cancels, sum(a.log_type='Item Void') voids,
		sum(a.amount) value from `tabRPOS Audit Log` a
		where a.outlet in %(outlets)s and a.log_type in ('Order Cancel', 'Item Void') and date(a.creation) between %(from)s and %(to)s
		group by a.staff, a.approved_by order by value desc""", p)
	names = _staff_names()
	by_reason = defaultdict(lambda: [0, 0.0])
	for r in orders:
		k = r.cancel_reason or p["none"]
		by_reason[k][0] += 1
		by_reason[k][1] += flt(r.net_total)
	for r in voids:
		by_reason[r.reason][0] += 1
		by_reason[r.reason][1] += flt(r.value)
	lost = sum(flt(r.net_total) for r in orders)
	void_val = sum(flt(r.value) for r in voids)
	cooked = sum(flt(r.net_total) for r in orders if r.cooked) + sum(flt(r.value) for r in voids if r.cooked)
	place = lambda r: f"{r.channel} #{r.display or ''}".strip(" #") if r.channel else (r.tbl or _(r.order_type or ""))  # noqa: E731
	return {
		"kpis": [
			{"label": _("Cancelled orders"), "value": len(orders), "type": "int"},
			{"label": _("Value of cancelled orders"), "value": lost, "type": "currency"},
			{"label": _("Voided items value"), "value": void_val, "type": "currency"},
			{"label": _("Already with the kitchen"), "value": cooked, "type": "currency", "sub": _("food likely wasted")},
		],
		"charts": [{"title": _("By reason"), "horizontal": 1, "tone": "warn",
					"rows": [{"label": k, "value": v[1]} for k, v in sorted(by_reason.items(), key=lambda x: -x[1][1])]}],
		"tables": [
			{"title": _("Cancelled orders"), "columns": [_("Time"), _("Order"), _("Type"), _("Table / channel"), _("Value"), _("Kitchen had it"),
														  _("Reason"), _("By"), _("Approved by")],
			 "types": ["datetime", "text", "text", "text", "currency", "text", "text", "text", "text"],
			 "rows": [[r.creation, r.name, _(r.order_type or ""), place(r), r.net_total, _("Yes") if r.cooked else _("No"),
					   r.cancel_reason or "", names.get(r.staff, r.staff or ""), names.get(r.approver, r.approver or "")] for r in orders]},
			{"title": _("Voided items"), "columns": [_("Time"), _("Order"), _("Dish"), _("Qty"), _("Value"), _("Kitchen had it"), _("Reason")],
			 "types": ["datetime", "text", "text", "qty", "currency", "text", "text"],
			 "rows": [[r.creation, r.name, r.item_name, r.qty, r.value, _("Yes") if r.cooked else _("No"), r.reason] for r in voids]},
			{"title": _("By staff"), "columns": [_("Done by"), _("Approved by"), _("Cancels"), _("Voids"), _("Value")],
			 "types": ["text", "text", "int", "int", "currency"],
			 "rows": [[names.get(r.staff, r.staff or "-"), names.get(r.approved_by, r.approved_by or ""), r.cancels, r.voids, r.value]
					  for r in people]},
		],
	}


# --------------------------------------------------------------------------- 4. discounts
def _r_discounts(o, f, t, fv=None):
	"""Every discounted bill with its reason and approver."""
	p = _p(o, f, t, fv, none=_("No reason given"))
	rows = _sql(f"""select timestamp(b.posting_date, b.posting_time) ts, b.name, b.order_type, b.table_name, b.waiter, b.settled_by,
		b.net_total, b.discount_type, b.discount_value, b.discount_amount, coalesce(nullif(b.discount_reason, ''), %(none)s) reason,
		b.discount_approved_by {BILLS} and b.discount_amount > 0 order by b.posting_date desc, b.posting_time desc limit {MAX_ROWS}""", p)
	tot = _sql(f"select count(*) n, coalesce(sum(b.net_total),0) gross, coalesce(sum(b.discount_amount),0) disc {BILLS}", p)[0]
	names = _staff_names()
	by_reason, by_person = defaultdict(lambda: [0, 0.0]), defaultdict(lambda: [0, 0.0])
	for r in rows:
		by_reason[r.reason][0] += 1
		by_reason[r.reason][1] += flt(r.discount_amount)
		who = names.get(r.discount_approved_by) or names.get(r.settled_by) or "-"
		by_person[who][0] += 1
		by_person[who][1] += flt(r.discount_amount)
	disc = sum(flt(r.discount_amount) for r in rows)
	how = lambda r: f"{flt(r.discount_value):g}%" if r.discount_type == "Percent" else (r.discount_type or "")  # noqa: E731
	return {
		"kpis": [
			{"label": _("Discount given"), "value": disc, "type": "currency"},
			{"label": _("As % of sales before discount"), "value": _pct(tot.disc, tot.gross), "type": "pct"},
			{"label": _("Discounted bills"), "value": len(rows), "type": "int", "sub": _("{0}% of bills").format(round(_pct(len(rows), tot.n), 1))},
			{"label": _("Average discount"), "value": disc / len(rows) if rows else 0, "type": "currency"},
		],
		"charts": [{"title": _("By reason"), "horizontal": 1, "rows": [{"label": k, "value": v[1]} for k, v in
																	  sorted(by_reason.items(), key=lambda x: -x[1][1])]}],
		"tables": [
			{"title": _("By reason"), "columns": [_("Reason"), _("Bills"), _("Discount")], "types": ["text", "int", "currency"],
			 "rows": [[k, v[0], v[1]] for k, v in sorted(by_reason.items(), key=lambda x: -x[1][1])]},
			{"title": _("By approver (or cashier)"), "columns": [_("Staff"), _("Bills"), _("Discount")], "types": ["text", "int", "currency"],
			 "rows": [[k, v[0], v[1]] for k, v in sorted(by_person.items(), key=lambda x: -x[1][1])]},
			{"title": _("Discounted bills"), "columns": [_("Time"), _("Bill"), _("Type"), _("Table"), _("Waiter"), _("Cashier"), _("Before discount"),
														  _("Discount"), _("Amount"), _("% of bill"), _("Reason"), _("Approved by")],
			 "types": ["datetime", "text", "text", "text", "text", "text", "currency", "text", "currency", "pct", "text", "text"],
			 "rows": [[r.ts, r.name, _(r.order_type or ""), r.table_name or "", names.get(r.waiter, r.waiter or ""),
					   names.get(r.settled_by, r.settled_by or ""), r.net_total, how(r), r.discount_amount,
					   _pct(r.discount_amount, r.net_total), r.reason, names.get(r.discount_approved_by, r.discount_approved_by or "")]
					  for r in rows]},
		],
	}


# --------------------------------------------------------------------------- 5. item sales by hour / weekday / day
VIEW_FILTER = {"key": "view", "label": "Columns", "default": "hour",
			   "options": [["hour", "By hour"], ["weekday", "By weekday"], ["day", "By day"]]}
MEASURE_FILTER = {"key": "measure", "label": "Show", "default": "qty", "options": [["qty", "Quantity"], ["amount", "Sales"]]}


def _r_item_time(o, f, t, fv=None):
	"""Each dish's sales spread over the hours of the day, the weekdays or the days of the period."""
	fv = fv or {}
	view, measure = fv.get("view") or "hour", fv.get("measure") or "qty"
	if view == "day" and (t - f).days > 61:
		f = add_days(t, -61)
	p = _p(o, f, t, fv)
	key = {"hour": "hour(b.posting_time)", "weekday": "b.posting_date", "day": "b.posting_date"}[view]
	data = _sql(f"""select i.item_name dish, {key} k, sum(i.qty) qty, sum(i.amount) amount {BILL_ITEMS}
		group by i.item_name, {key}""", p)
	cells, totals = defaultdict(lambda: defaultdict(float)), defaultdict(float)
	for r in data:
		col = (st.weekday_sun0(getdate(r.k)) if view == "weekday" else str(r.k)) if view != "hour" else cint(r.k)
		v = flt(r[measure])
		cells[r.dish][col] += v
		totals[r.dish] += v
	if view == "hour":
		cols = sorted({c for d in cells.values() for c in d})
		labels = [f"{c:02d}:00" for c in cols]
	elif view == "weekday":
		cols = sorted({c for d in cells.values() for c in d})
		labels = [_(st.WEEKDAYS_SUN0[c]) for c in cols]
	else:
		cols = [str(d) for d in st.daterange(getdate(f), getdate(t))]
		labels = [getdate(c).strftime("%d %b") for c in cols]
	dishes = sorted(totals, key=lambda d: -totals[d])[:60]
	typ = "qty" if measure == "qty" else "currency"
	col_tot = [sum(cells[d].get(c, 0) for d in cells) for c in cols]
	peak = labels[max(range(len(cols)), key=lambda i: col_tot[i])] if cols else "-"
	col_name = {"hour": _("hour"), "weekday": _("weekday"), "day": _("day")}[view]
	what = _("quantity") if measure == "qty" else _("sales")
	return {
		"from_date": f,
		"kpis": [
			{"label": _("Dishes"), "value": len(totals), "type": "int"},
			{"label": _("Busiest {0}").format(col_name), "value": peak, "type": "text"},
			{"label": _("Best seller"), "value": dishes[0] if dishes else "-", "type": "text",
			 "sub": (f"{totals[dishes[0]]:g}" if measure == "qty" else None) if dishes else None},
			{"label": _("Total {0}").format(what), "value": sum(totals.values()), "type": typ},
		],
		"charts": [{"title": _("All dishes: {0} per {1}").format(what, col_name), "type": typ, "rows": [{"label": lab, "value": v} for lab, v in zip(labels, col_tot, strict=True)]}],
		"tables": [{
			"title": _("Dishes (top 60)"), "columns": [_("Dish"), *labels, _("Total")], "types": ["text", *[typ] * len(cols), typ],
			"rows": [[d, *[cells[d].get(c) or None for c in cols], totals[d]] for d in dishes],
		}],
		"note": _("By day shows at most the last 62 days of the period.") if view == "day"
		else _("Pick 7 days or more to compare every weekday.") if view == "weekday" and (t - f).days < 6 else None,
	}


# --------------------------------------------------------------------------- 6. add-ons and variants
def _r_addons(o, f, t, fv=None):
	"""Which add-ons (modifiers) and variants sell, and on which dishes."""
	p = _p(o, f, t, fv)
	lines = _sql(f"""select oi.item_name dish, oi.variant, oi.modifiers, oi.modifier_amount, oi.qty, oi.amount
		from `tabRPOS Order` o join `tabRPOS Order Item` oi on oi.parent=o.name and oi.parenttype='RPOS Order'
		where {ORDER_SCOPE} and o.status='Paid' and oi.voided=0 and oi.qty > 0""", p)
	prices = {}
	for r in frappe.db.sql("select modifier_name, max(price) from `tabRPOS Modifier` group by modifier_name"):
		prices[r[0]] = flt(r[1])
	mods = defaultdict(lambda: [0.0, 0.0, defaultdict(float)])  # name -> [qty, revenue, {dish: qty}]
	dish = defaultdict(lambda: [0, 0, 0.0])  # dish -> [lines, lines with add-ons, add-on revenue]
	variants = defaultdict(lambda: [0.0, 0.0])
	for r in lines:
		q = flt(r.qty)
		d = dish[r.dish]
		d[0] += 1
		if r.variant:
			variants[(r.dish, r.variant)][0] += q
			variants[(r.dish, r.variant)][1] += flt(r.amount)
		names = [x.strip() for x in (r.modifiers or "").split(",") if x.strip()]
		if not names:
			continue
		d[1] += 1
		d[2] += flt(r.modifier_amount) * q
		known = sum(prices.get(_strip_qty(n)[1], 0) * _strip_qty(n)[0] for n in names)
		for n in names:
			k, name = _strip_qty(n)
			m = mods[name]
			m[0] += q * k
			# the line only stores the total add-on price: share it by list price
			share = prices.get(name, 0) * k / known if known else 1 / len(names)
			m[1] += flt(r.modifier_amount) * q * share
			m[2][r.dish] += q * k
	rev = sum(m[1] for m in mods.values())
	with_mods = sum(d[1] for d in dish.values())
	total_lines = sum(d[0] for d in dish.values())
	top_dish = lambda m: max(m[2], key=m[2].get) if m[2] else ""  # noqa: E731
	return {
		"kpis": [
			{"label": _("Add-on revenue"), "value": rev, "type": "currency"},
			{"label": _("Lines with add-ons"), "value": _pct(with_mods, total_lines), "type": "pct"},
			{"label": _("Add-ons chosen"), "value": sum(m[0] for m in mods.values()), "type": "qty"},
			{"label": _("Most chosen"), "value": max(mods, key=lambda k: mods[k][0]) if mods else "-", "type": "text"},
		],
		"charts": [{"title": _("Add-on revenue"), "horizontal": 1,
					"rows": [{"label": k, "value": v[1]} for k, v in sorted(mods.items(), key=lambda x: -x[1][1])[:20]]}],
		"tables": [
			{"title": _("Add-ons"), "columns": [_("Add-on"), _("Times chosen"), _("Revenue"), _("Mostly on")],
			 "types": ["text", "qty", "currency", "text"],
			 "rows": [[k, v[0], v[1], top_dish(v)] for k, v in sorted(mods.items(), key=lambda x: -x[1][0])]},
			{"title": _("Dishes and their add-ons"), "columns": [_("Dish"), _("Lines"), _("With add-ons"), _("% with add-ons"), _("Add-on revenue")],
			 "types": ["text", "int", "int", "pct", "currency"],
			 "rows": [[k, v[0], v[1], _pct(v[1], v[0]), v[2]] for k, v in sorted(dish.items(), key=lambda x: -x[1][2]) if v[1]]},
			{"title": _("Variants"), "columns": [_("Dish"), _("Variant"), _("Qty"), _("Sales")], "types": ["text", "text", "qty", "currency"],
			 "rows": [[k[0], k[1], v[0], v[1]] for k, v in sorted(variants.items(), key=lambda x: -x[1][1])]},
		],
		"note": _("Paid orders only. A line stores its total add-on price; it is shared between its add-ons by their list prices."),
	}


def _strip_qty(label):
	"""'2x Cheese' -> (2, 'Cheese') as written by the online-order import; 'Cheese' -> (1, 'Cheese')."""
	head, _sep, rest = label.partition("x ")
	if rest and head.isdigit():
		return cint(head), rest.strip()
	return 1, label


# --------------------------------------------------------------------------- 7. customer spend
def _r_customers(o, f, t, fv=None):
	"""Named customers: visits, spend, first and last visit. Walk-ins and delivery platforms are left out."""
	p = _p(o, f, t, fv)
	skip = {x for x in frappe.db.sql_list("select customer from `tabRPOS Outlet` where ifnull(customer, '') != ''")}
	skip |= {x for x in frappe.db.sql_list("select customer from `tabRPOS Delivery Platform` where ifnull(customer, '') != ''")}
	p["skip"] = tuple(skip) or ("",)
	rows = _sql(f"""select b.customer, max(coalesce(c.customer_name, b.customer)) name, count(*) bills,
		count(distinct b.`order`) visits, sum({NET}) spend, min(b.posting_date) first_in, max(b.posting_date) last_in
		from `tabRPOS Bill` b join `tabRPOS Order` o on o.name=b.`order` left join `tabCustomer` c on c.name=b.customer
		where {SCOPE} and ifnull(o.channel_source, '') = '' and ifnull(b.customer, '') != '' and b.customer not in %(skip)s
		group by b.customer order by spend desc limit 1000""", p)
	first_ever = {}
	if rows:
		first_ever = dict(frappe.db.sql("""select b.customer, min(b.posting_date) from `tabRPOS Bill` b
			where b.status='Paid' and b.customer in %(c)s group by b.customer""", {"c": tuple(r.customer for r in rows)}))
	all_net = flt(frappe.db.sql(f"select coalesce(sum({NET}),0) {BILLS}", p)[0][0])
	spend = sum(flt(r.spend) for r in rows)
	new = sum(1 for r in rows if getdate(first_ever.get(r.customer) or r.first_in) >= getdate(f))
	repeat = sum(1 for r in rows if cint(r.visits) > 1)
	today = getdate(nowdate())
	return {
		"kpis": [
			{"label": _("Named customers"), "value": len(rows), "type": "int"},
			{"label": _("Their share of sales"), "value": _pct(spend, all_net), "type": "pct"},
			{"label": _("Average spend per customer"), "value": spend / len(rows) if rows else 0, "type": "currency"},
			{"label": _("Came more than once"), "value": _pct(repeat, len(rows)), "type": "pct"},
			{"label": _("New in this period"), "value": new, "type": "int"},
		],
		"charts": [{"title": _("Top 15 customers"), "horizontal": 1, "rows": [{"label": r.name, "value": flt(r.spend)} for r in rows[:15]]}],
		"tables": [{
			"title": _("Customers"), "columns": [_("Customer"), _("Visits"), _("Bills"), _("Net spend"), _("Per visit"), _("First visit ever"),
												 _("Last visit"), _("Days since"), _("New")],
			"types": ["text", "int", "int", "currency", "currency", "date", "date", "int", "text"],
			"rows": [[r.name, r.visits, r.bills, r.spend, flt(r.spend) / (cint(r.visits) or 1), first_ever.get(r.customer) or r.first_in,
					  r.last_in, (today - getdate(r.last_in)).days, _("Yes") if getdate(first_ever.get(r.customer) or r.first_in) >= getdate(f) else ""]
					 for r in rows],
		}],
		"note": _("Only bills with a named customer count. Delivery-app orders are left out (the platform is the customer on them)."),
	}


# --------------------------------------------------------------------------- 8. dayparts
DAYPARTS = ((5, 11, "Breakfast"), (11, 16, "Lunch"), (16, 22, "Dinner"), (22, 29, "Late night"))
RAMADAN_PARTS = ((5, 17, "Ramadan daytime"), (17, 21, "Iftar"), (21, 25, "Ramadan night"), (25, 29, "Suhoor"))


def _daypart(hour, ramadan):
	h = hour if hour >= 5 else hour + 24
	for a, b, name in RAMADAN_PARTS if ramadan else DAYPARTS:
		if a <= h < b:
			return name
	return "Late night"


def _r_dayparts(o, f, t, fv=None):
	"""Sales by breakfast, lunch, dinner and late night (iftar, night and suhoor on Ramadan days)."""
	days = list(st.daterange(getdate(f), getdate(t)))
	ram = tuple(str(d) for d in days if st.hijri(d)[1] == 9) or ("1900-01-01",)
	p = _p(o, f, t, fv, ram=ram)
	data = _sql(f"""select b.posting_date in %(ram)s ramadan, hour(b.posting_time) h, b.order_type, count(*) bills,
		sum({NET}) net, sum(o.guests) guests
		from `tabRPOS Bill` b left join `tabRPOS Order` o on o.name=b.`order` where {SCOPE}
		group by ramadan, h, b.order_type""", p)
	items = _sql(f"""select b.posting_date in %(ram)s ramadan, hour(b.posting_time) h, i.item_name, sum(i.qty) qty
		{BILL_ITEMS} group by ramadan, h, i.item_name""", p)
	parts = defaultdict(lambda: {"bills": 0, "net": 0.0, "guests": 0, "types": defaultdict(float)})
	for r in data:
		x = parts[_daypart(cint(r.h), cint(r.ramadan))]
		x["bills"] += cint(r.bills)
		x["net"] += flt(r.net)
		x["guests"] += cint(r.guests)
		x["types"][r.order_type] += flt(r.net)
	tops = defaultdict(lambda: defaultdict(float))
	for r in items:
		tops[_daypart(cint(r.h), cint(r.ramadan))][r.item_name] += flt(r.qty)
	order = [n for _a, _b, n in DAYPARTS + RAMADAN_PARTS if n in parts]
	total = sum(x["net"] for x in parts.values())
	types = ("Dine-in", "Takeaway", "Delivery")
	best = max(order, key=lambda n: parts[n]["net"]) if order else "-"
	return {
		"kpis": [
			{"label": _("Net sales"), "value": total, "type": "currency"},
			{"label": _("Strongest daypart"), "value": _(best), "type": "text"},
			*([{"label": _("Ramadan days in period"), "value": len([d for d in ram if d != "1900-01-01"]), "type": "int"}]
			  if ram != ("1900-01-01",) else []),
		],
		"charts": [{"title": _("Net sales by daypart"), "horizontal": 1, "rows": [{"label": _(n), "value": parts[n]["net"]} for n in order]}],
		"tables": [{
			"title": _("Dayparts"), "columns": [_("Daypart"), _("Bills"), _("Guests"), _("Net sales"), _("Share %"), _("Avg bill"),
												*[_(x) for x in types], _("Top dish")],
			"types": ["text", "int", "int", "currency", "pct", "currency", "currency", "currency", "currency", "text"],
			"rows": [[_(n), parts[n]["bills"], parts[n]["guests"], parts[n]["net"], _pct(parts[n]["net"], total),
					  parts[n]["net"] / (parts[n]["bills"] or 1), *[parts[n]["types"].get(x, 0) for x in types],
					  max(tops[n], key=tops[n].get) if tops[n] else ""] for n in order],
		}],
		"note": _("Breakfast 05-11, lunch 11-16, dinner 16-22, late night 22-05. On Ramadan days: daytime 05-17, iftar 17-21, "
				  "night 21-01, suhoor 01-05."),
	}


# --------------------------------------------------------------------------- 9. tips
def _r_tips(o, f, t, fv=None):
	"""Tips by day, waiter, cashier and payment method."""
	p = _p(o, f, t, fv)
	tot = _sql(f"select count(*) n, coalesce(sum(b.tip_amount),0) tips, coalesce(sum(b.tip_amount > 0),0) with_tip, coalesce(sum({NET}),0) net {BILLS}", p)[0]
	by_day = _sql(f"select b.posting_date d, sum(b.tip_amount) tips {BILLS} and b.tip_amount > 0 group by b.posting_date order by d", p)
	by_waiter = _sql(f"""select b.waiter k, count(*) n, sum(b.tip_amount) tips, sum({NET}) net {BILLS} and b.tip_amount > 0
		group by b.waiter order by tips desc""", p)
	by_cashier = _sql(f"select b.settled_by k, count(*) n, sum(b.tip_amount) tips {BILLS} and b.tip_amount > 0 group by b.settled_by order by tips desc", p)
	by_pay = _sql(f"""select coalesce((select pm.mode_of_payment from `tabRPOS Bill Payment` pm where pm.parent=b.name and pm.parenttype='RPOS Bill'
			order by pm.amount desc limit 1), '-') k, count(*) n, sum(b.tip_amount) tips
		{BILLS} and b.tip_amount > 0 group by k order by tips desc""", p)
	names = _staff_names()
	return {
		"kpis": [
			{"label": _("Tips"), "value": tot.tips, "type": "currency"},
			{"label": _("Bills with a tip"), "value": tot.with_tip, "type": "int", "sub": _("{0}% of bills").format(round(_pct(tot.with_tip, tot.n), 1))},
			{"label": _("Average tip"), "value": flt(tot.tips) / cint(tot.with_tip) if cint(tot.with_tip) else 0, "type": "currency"},
			{"label": _("Tips as % of net sales"), "value": _pct(tot.tips, tot.net), "type": "pct"},
		],
		"charts": [{"title": _("Tips by day"), "rows": [{"label": str(r.d), "value": flt(r.tips)} for r in by_day]}],
		"tables": [
			{"title": _("By waiter"), "columns": [_("Waiter"), _("Bills with tip"), _("Tips"), _("% of their sales")],
			 "types": ["text", "int", "currency", "pct"],
			 "rows": [[names.get(r.k, r.k or "-"), r.n, r.tips, _pct(r.tips, r.net)] for r in by_waiter]},
			{"title": _("By cashier"), "columns": [_("Cashier"), _("Bills with tip"), _("Tips")], "types": ["text", "int", "currency"],
			 "rows": [[names.get(r.k, r.k or "-"), r.n, r.tips] for r in by_cashier]},
			{"title": _("By payment method"), "columns": [_("Method"), _("Bills with tip"), _("Tips")], "types": ["text", "int", "currency"],
			 "rows": [[r.k, r.n, r.tips] for r in by_pay]},
		],
		"note": _("Payment method = the method that paid most of the bill."),
	}


# --------------------------------------------------------------------------- 10. outlet x dish
def _r_outlet_items(o, f, t, fv=None):
	"""Every dish's sales in every outlet side by side."""
	measure = (fv or {}).get("measure") or "qty"
	outlets = _same_currency_outlets(o) or [frappe._dict(name=o.name, outlet_name=o.outlet_name)]
	p = {"outlets": tuple(x.name for x in outlets), "from": f, "to": t}
	data = _sql(f"select i.item_name dish, b.outlet, sum(i.qty) qty, sum(i.amount) amount {BILL_ITEMS} group by i.item_name, b.outlet", p)
	cells, totals = defaultdict(dict), defaultdict(float)
	for r in data:
		cells[r.dish][r.outlet] = flt(r[measure])
		totals[r.dish] += flt(r[measure])
	typ = "qty" if measure == "qty" else "currency"
	dishes = sorted(totals, key=lambda d: -totals[d])[:150]
	col_tot = {x.name: sum(cells[d].get(x.name, 0) for d in cells) for x in outlets}
	return {
		"kpis": [{"label": _("Outlets"), "value": len(outlets), "type": "int"}, {"label": _("Dishes sold"), "value": len(totals), "type": "int"}],
		"charts": [{"title": _("Total by outlet"), "type": typ, "rows": [{"label": x.outlet_name, "value": col_tot[x.name]} for x in outlets]}],
		"tables": [{
			"title": _("Dishes by outlet (top 150)"), "columns": [_("Dish"), *[x.outlet_name for x in outlets], _("Total")],
			"types": ["text", *[typ] * len(outlets), typ],
			"rows": [[d, *[cells[d].get(x.name) for x in outlets], totals[d]] for d in dishes],
		}],
	}


# --------------------------------------------------------------------------- P2: changes after pre-bill and reprints
def _r_after_print(o, f, t, fv=None):
	"""Orders changed after the pre-bill was printed, and bills or tickets printed more than once."""
	p = _p(o, f, t, fv)
	ev = _sql("""select a.creation, a.log_type, a.`order`, a.bill, a.staff, a.approved_by, a.amount, a.reason, a.details
		from `tabRPOS Audit Log` a where a.outlet in %(outlets)s and date(a.creation) between %(from)s and %(to)s
		and a.log_type in ('Change After Pre-bill', 'Bill Reprint', 'KOT Reprint') order by a.creation desc limit 2000""", p)
	multi = _sql(f"""select timestamp(b.posting_date, b.posting_time) ts, b.name, b.table_name, b.settled_by, b.payable_amount, b.print_count
		{BILLS} and b.print_count > 1 order by b.print_count desc, b.posting_date desc limit 500""", p)
	names = _staff_names()
	count = defaultdict(int)
	per_staff = defaultdict(lambda: defaultdict(int))
	for r in ev:
		count[r.log_type] += 1
		per_staff[names.get(r.staff, r.staff or "-")][r.log_type] += 1
	changed = [r for r in ev if r.log_type == "Change After Pre-bill"]
	return {
		"kpis": [
			{"label": _("Changes after pre-bill"), "value": count["Change After Pre-bill"], "type": "int"},
			{"label": _("Value removed after pre-bill"), "value": -sum(flt(r.amount) for r in changed if flt(r.amount) < 0), "type": "currency"},
			{"label": _("Bill reprints"), "value": count["Bill Reprint"], "type": "int"},
			{"label": _("Kitchen ticket reprints"), "value": count["KOT Reprint"], "type": "int"},
		],
		"tables": [
			{"title": _("Changes after the pre-bill was printed"), "columns": [_("Time"), _("Order"), _("Change"), _("Details"), _("Value"), _("By"), _("Approved by")],
			 "types": ["datetime", "text", "text", "text", "currency", "text", "text"], "neg_red": 1,
			 "rows": [[r.creation, r.order, r.reason, r.details, r.amount, names.get(r.staff, r.staff or ""),
					   names.get(r.approved_by, r.approved_by or "")] for r in changed]},
			{"title": _("By staff"), "columns": [_("Staff"), _("Changes after pre-bill"), _("Bill reprints"), _("Ticket reprints")],
			 "types": ["text", "int", "int", "int"],
			 "rows": [[k, v["Change After Pre-bill"], v["Bill Reprint"], v["KOT Reprint"]] for k, v in
					  sorted(per_staff.items(), key=lambda x: -sum(x[1].values()))]},
			{"title": _("Bills printed more than once"), "columns": [_("Time"), _("Bill"), _("Table"), _("Cashier"), _("Total"), _("Prints")],
			 "types": ["datetime", "text", "text", "text", "currency", "int"],
			 "rows": [[r.ts, r.name, r.table_name or "", names.get(r.settled_by, r.settled_by or ""), r.payable_amount, r.print_count] for r in multi]},
			{"title": _("Reprints"), "columns": [_("Time"), _("Type"), _("Order"), _("Bill"), _("By"), _("Approved by"), _("Reason")],
			 "types": ["datetime", "text", "text", "text", "text", "text", "text"],
			 "rows": [[r.creation, _(r.log_type), r.order or "", r.bill or "", names.get(r.staff, r.staff or ""),
					   names.get(r.approved_by, r.approved_by or ""), r.reason or ""] for r in ev if r.log_type != "Change After Pre-bill"]},
		],
		"note": _("Changes after the pre-bill are recorded from this version on: items added to, or voided from, an order whose pre-bill "
				  "was already printed."),
	}


# --------------------------------------------------------------------------- P2: credit (due) payments
def _r_credit(o, f, t, fv=None):
	"""Bills paid on credit in the period, what has been collected since and what is still due."""
	p = _p(o, f, t, fv)
	rows = _sql(f"""select b.name, b.posting_date, b.customer, coalesce(c.customer_name, b.customer) cname, sum(pm.amount) credit,
		b.sales_invoice, max(si.outstanding_amount) outstanding, max(si.due_date) due_date, max(si.docstatus) si_status
		from `tabRPOS Bill` b join `tabRPOS Bill Payment` pm on pm.parent=b.name and pm.parenttype='RPOS Bill' and pm.is_credit=1
		left join `tabCustomer` c on c.name=b.customer left join `tabSales Invoice` si on si.name=b.sales_invoice
		where {SCOPE} group by b.name order by b.posting_date desc limit {MAX_ROWS}""", p)
	today = getdate(nowdate())
	per_cust = defaultdict(lambda: [0, 0.0, 0.0, None])
	out_rows = []
	for r in rows:
		credit = flt(r.credit)
		due = min(credit, max(flt(r.outstanding), 0)) if cint(r.si_status) == 1 else credit
		collected = credit - due
		late = due > 0 and r.due_date and getdate(r.due_date) < today
		c = per_cust[r.cname]
		c[0] += 1
		c[1] += credit
		c[2] += due
		if due > 0:
			c[3] = min(c[3], getdate(r.posting_date)) if c[3] else getdate(r.posting_date)
		out_rows.append([r.posting_date, r.name, r.cname, credit, collected, due, r.due_date, _("Overdue") if late else "", r.sales_invoice or ""])
	given = sum(flt(r.credit) for r in rows)
	still = sum(x[5] for x in out_rows)
	return {
		"kpis": [
			{"label": _("Credit given"), "value": given, "type": "currency"},
			{"label": _("Collected since"), "value": given - still, "type": "currency"},
			{"label": _("Still due"), "value": still, "type": "currency"},
			{"label": _("Overdue bills"), "value": sum(1 for x in out_rows if x[7]), "type": "int"},
		],
		"charts": [{"title": _("Still due by customer"), "horizontal": 1, "tone": "warn",
					"rows": [{"label": k, "value": v[2]} for k, v in sorted(per_cust.items(), key=lambda x: -x[1][2]) if v[2] > 0][:15]}],
		"tables": [
			{"title": _("By customer"), "columns": [_("Customer"), _("Bills"), _("Credit given"), _("Collected"), _("Still due"), _("Oldest unpaid")],
			 "types": ["text", "int", "currency", "currency", "currency", "date"],
			 "rows": [[k, v[0], v[1], v[1] - v[2], v[2], v[3]] for k, v in sorted(per_cust.items(), key=lambda x: -x[1][2])]},
			{"title": _("Credit bills"), "columns": [_("Date"), _("Bill"), _("Customer"), _("Credit"), _("Collected"), _("Still due"), _("Due date"),
													 _("Status"), _("Invoice")],
			 "types": ["date", "text", "text", "currency", "currency", "currency", "date", "badge", "text"],
			 "badges": {_("Overdue"): "bad"}, "rows": out_rows},
		],
		"note": _("Collected and still due come from the bill's Sales Invoice (its outstanding amount), so payments received in accounting "
				  "count here."),
	}


# --------------------------------------------------------------------------- P2: complimentary
def _r_complimentary(o, f, t, fv=None):
	"""Bills given away: fully discounted, or discounted with a complimentary / free / on-the-house reason."""
	p = _p(o, f, t, fv)
	rows = _sql(f"""select timestamp(b.posting_date, b.posting_time) ts, b.name, b.order_type, b.table_name,
		coalesce(c.customer_name, b.customer) customer, b.net_total, b.discount_amount, b.discount_reason, b.discount_approved_by, b.settled_by
		from `tabRPOS Bill` b left join `tabCustomer` c on c.name=b.customer
		where {SCOPE} and b.discount_amount > 0 and (b.discount_amount >= b.net_total - 0.01
			or lower(ifnull(b.discount_reason, '')) regexp 'compliment|free|house|foc|staff meal')
		order by b.posting_date desc, b.posting_time desc limit {MAX_ROWS}""", p)
	names = _staff_names()
	by_reason, by_person = defaultdict(lambda: [0, 0.0]), defaultdict(lambda: [0, 0.0])
	for r in rows:
		k = r.discount_reason or _("No reason given")
		by_reason[k][0] += 1
		by_reason[k][1] += flt(r.discount_amount)
		w = names.get(r.discount_approved_by) or names.get(r.settled_by) or "-"
		by_person[w][0] += 1
		by_person[w][1] += flt(r.discount_amount)
	return {
		"kpis": [
			{"label": _("Complimentary bills"), "value": len(rows), "type": "int"},
			{"label": _("Value given away"), "value": sum(flt(r.discount_amount) for r in rows), "type": "currency"},
			{"label": _("Fully free"), "value": sum(1 for r in rows if flt(r.discount_amount) >= flt(r.net_total) - 0.01), "type": "int"},
		],
		"tables": [
			{"title": _("By reason"), "columns": [_("Reason"), _("Bills"), _("Value")], "types": ["text", "int", "currency"],
			 "rows": [[k, v[0], v[1]] for k, v in sorted(by_reason.items(), key=lambda x: -x[1][1])]},
			{"title": _("By approver (or cashier)"), "columns": [_("Staff"), _("Bills"), _("Value")], "types": ["text", "int", "currency"],
			 "rows": [[k, v[0], v[1]] for k, v in sorted(by_person.items(), key=lambda x: -x[1][1])]},
			{"title": _("Bills"), "columns": [_("Time"), _("Bill"), _("Type"), _("Table"), _("Customer"), _("Menu value"), _("Given away"), _("Reason"),
											  _("Approved by"), _("Cashier")],
			 "types": ["datetime", "text", "text", "text", "text", "currency", "currency", "text", "text", "text"],
			 "rows": [[r.ts, r.name, _(r.order_type or ""), r.table_name or "", r.customer or "", r.net_total, r.discount_amount,
					   r.discount_reason or "", names.get(r.discount_approved_by, r.discount_approved_by or ""),
					   names.get(r.settled_by, r.settled_by or "")] for r in rows]},
		],
		"note": _("Counted as complimentary: a discount of the whole bill, or a discount reason containing complimentary, free, "
				  "house, FOC or staff meal. Add such a reason under Settings to tag partial giveaways."),
	}


# --------------------------------------------------------------------------- P2: growth
COMPARE_FILTER = {"key": "compare", "label": "Compare with", "default": "previous",
				  "options": [["previous", "Previous period"], ["year", "Same period last year"]]}


def _r_growth(o, f, t, fv=None):
	"""This period against the previous one (or last year): totals, by day, order type and category."""
	fv = fv or {}
	days = (t - f).days + 1
	if fv.get("compare") == "year":
		pf, pt, label = add_years(f, -1), add_years(t, -1), _("vs same period last year")
	else:
		pf, pt, label = add_days(f, -days), add_days(f, -1), _("vs previous period")
	cur, prev = _p(o, f, t, fv), _p(o, pf, pt, fv)

	def totals(p):
		r = _sql(f"""select count(*) bills, coalesce(sum({NET}),0) net, coalesce(sum(o.guests),0) guests
			from `tabRPOS Bill` b left join `tabRPOS Order` o on o.name=b.`order` where {SCOPE}""", p)[0]
		r.avg = flt(r.net) / cint(r.bills) if cint(r.bills) else 0
		return r

	def by(p, key, join=""):
		return {r.k: flt(r.net) for r in _sql(f"select {key} k, sum({NET}) net from `tabRPOS Bill` b {join} where {SCOPE} group by k", p)}

	def by_cat(p):
		return {r.k: flt(r.net) for r in _sql(f"""select coalesce(i.category, '-') k,
			sum(i.amount * (b.grand_total - b.tax_amount) / nullif(b.net_total, 0)) net {BILL_ITEMS} group by k""", p)}

	a, b = totals(cur), totals(prev)
	day_a, day_b = by(cur, "b.posting_date"), by(prev, "b.posting_date")
	cur_days = list(st.daterange(getdate(f), getdate(t)))
	prev_days = list(st.daterange(getdate(pf), getdate(pt)))
	typ_a, typ_b = by(cur, "b.order_type"), by(prev, "b.order_type")
	cat_a, cat_b = by_cat(cur), by_cat(prev)

	def kpi(lab, x, y, typ):
		return {"label": lab, "value": x, "type": typ, "delta": _change(x, y), "delta_label": label}

	def rows(ca, cb):
		keys = sorted(set(ca) | set(cb), key=lambda k: -(ca.get(k, 0)))
		return [[_(k) if k in ("Dine-in", "Takeaway", "Delivery") else k, ca.get(k, 0), cb.get(k, 0), ca.get(k, 0) - cb.get(k, 0),
				 _change(ca.get(k, 0), cb.get(k, 0))] for k in keys]

	return {
		"kpis": [
			kpi(_("Net sales"), a.net, b.net, "currency"), kpi(_("Bills"), a.bills, b.bills, "int"),
			kpi(_("Average bill"), a.avg, b.avg, "currency"), kpi(_("Guests"), a.guests, b.guests, "int"),
		],
		"lines": [{"title": _("Net sales by day"), "type": "currency", "labels": [d.strftime("%d %b") for d in cur_days],
				   "series": [{"name": _("This period"), "values": [day_a.get(d, 0) for d in cur_days], "color": "#0e5a4a"},
							  {"name": _("Compared period"), "values": [day_b.get(prev_days[i], 0) if i < len(prev_days) else None
																		for i in range(len(cur_days))], "color": "#b9a36b"}]}],
		"tables": [
			{"title": _("By order type"), "columns": [_("Type"), _("This period"), _("Compared"), _("Change"), _("Change %")],
			 "types": ["text", "currency", "currency", "currency", "spct"], "rows": rows(typ_a, typ_b), "neg_red": 1},
			{"title": _("By category"), "columns": [_("Category"), _("This period"), _("Compared"), _("Change"), _("Change %")],
			 "types": ["text", "currency", "currency", "currency", "spct"], "rows": rows(cat_a, cat_b), "neg_red": 1},
			{"title": _("By day"), "columns": [_("Date"), _("Weekday"), _("Net sales"), _("Compared day"), _("Its sales"), _("Change %")],
			 "types": ["date", "text", "currency", "date", "currency", "spct"],
			 "rows": [[d, _(st.WEEKDAYS_SUN0[st.weekday_sun0(d)]), day_a.get(d, 0), prev_days[i] if i < len(prev_days) else None,
					   day_b.get(prev_days[i], 0) if i < len(prev_days) else None,
					   _change(day_a.get(d, 0), day_b.get(prev_days[i], 0)) if i < len(prev_days) else None]
					  for i, d in enumerate(cur_days)]},
		],
		"note": _("Compared period: {0} to {1}.").format(pf, pt),
	}


# --------------------------------------------------------------------------- P2: stock opening / closing
def _r_stock(o, f, t, fv=None):
	"""Opening stock, stock in, stock out and closing stock of the outlet's warehouse, with what moved it."""
	outlets = _outlets(o, fv)
	whs = tuple(w for w in frappe.get_all("RPOS Outlet", filters={"name": ["in", outlets]}, pluck="warehouse") if w)
	if not whs:
		return {"kpis": [], "tables": [], "note": _("Set a warehouse on the outlet (Settings) to see its stock here.")}
	p = {"wh": whs, "from": f, "to": t}
	items = _sql("""select sle.item_code, max(it.item_name) name, max(it.stock_uom) uom,
		sum(case when sle.posting_date < %(from)s then sle.actual_qty else 0 end) open_qty,
		sum(case when sle.posting_date < %(from)s then sle.stock_value_difference else 0 end) open_val,
		sum(case when sle.posting_date >= %(from)s and sle.actual_qty > 0 then sle.actual_qty else 0 end) in_qty,
		sum(case when sle.posting_date >= %(from)s and sle.actual_qty > 0 then sle.stock_value_difference else 0 end) in_val,
		-sum(case when sle.posting_date >= %(from)s and sle.actual_qty < 0 then sle.actual_qty else 0 end) out_qty,
		-sum(case when sle.posting_date >= %(from)s and sle.actual_qty < 0 then sle.stock_value_difference else 0 end) out_val,
		sum(sle.actual_qty) close_qty, sum(sle.stock_value_difference) close_val
		from `tabStock Ledger Entry` sle join `tabItem` it on it.name=sle.item_code
		where sle.warehouse in %(wh)s and sle.is_cancelled=0 and sle.posting_date <= %(to)s
		group by sle.item_code order by close_val desc limit 1000""", p)
	moves = _sql("""select case when sle.voucher_type='Stock Entry' then coalesce(se.stock_entry_type, 'Stock Entry') else sle.voucher_type end label,
		sum(case when sle.actual_qty > 0 then sle.stock_value_difference else 0 end) val_in,
		-sum(case when sle.actual_qty < 0 then sle.stock_value_difference else 0 end) val_out, count(distinct sle.voucher_no) docs
		from `tabStock Ledger Entry` sle left join `tabStock Entry` se on se.name=sle.voucher_no and sle.voucher_type='Stock Entry'
		where sle.warehouse in %(wh)s and sle.is_cancelled=0 and sle.posting_date between %(from)s and %(to)s
		group by label order by val_out desc""", p)
	items = [r for r in items if any(abs(flt(r[k])) > 1e-9 for k in ("open_qty", "in_qty", "out_qty", "close_qty"))]
	return {
		"kpis": [
			{"label": _("Opening stock value"), "value": sum(flt(r.open_val) for r in items), "type": "currency"},
			{"label": _("Stock in"), "value": sum(flt(r.in_val) for r in items), "type": "currency"},
			{"label": _("Stock out"), "value": sum(flt(r.out_val) for r in items), "type": "currency"},
			{"label": _("Closing stock value"), "value": sum(flt(r.close_val) for r in items), "type": "currency"},
		],
		"charts": [{"title": _("Stock out by reason (value)"), "horizontal": 1, "rows": [{"label": r.label, "value": flt(r.val_out)} for r in moves if flt(r.val_out)]}],
		"tables": [
			{"title": _("What moved stock"), "columns": [_("Movement"), _("Documents"), _("Value in"), _("Value out")],
			 "types": ["text", "int", "currency", "currency"], "rows": [[r.label, r.docs, r.val_in, r.val_out] for r in moves]},
			{"title": _("Materials"), "columns": [_("Material"), _("Unit"), _("Opening qty"), _("Opening value"), _("In qty"), _("Out qty"),
												  _("Closing qty"), _("Closing value"), _("Avg cost")],
			 "types": ["text", "text", "float", "currency", "float", "float", "float", "currency", "currency"], "neg_red": 1,
			 "rows": [[r.name or r.item_code, r.uom, r.open_qty, r.open_val, r.in_qty, r.out_qty, r.close_qty, r.close_val,
					   flt(r.close_val) / flt(r.close_qty) if flt(r.close_qty) > 0 else None] for r in items]},
		],
		"note": _("From the stock ledger of warehouse {0}. Sales reduce stock only when the outlet updates stock on its invoices.").format(", ".join(whs)),
	}


# --------------------------------------------------------------------------- P2: suppliers
def _r_suppliers(o, f, t, fv=None):
	"""Per supplier: bought in the POS, invoiced and paid in the period, and what is still owed today."""
	p = {"company": o.company, "from": f, "to": t, "outlets": _outlets(o, fv), "today": nowdate()}
	from restaurant_pos.insights import RECEIVED

	bought = {r.k: flt(r.v) for r in _sql(f"""select rcv.supplier k, sum(rcv.grand) v from {RECEIVED}
		where rcv.outlet in %(outlets)s and rcv.d between %(from)s and %(to)s group by rcv.supplier""", p)}
	invoiced = {r.k: flt(r.v) for r in _sql("""select pi.supplier k, sum(pi.grand_total) v from `tabPurchase Invoice` pi
		where pi.docstatus=1 and pi.company=%(company)s and pi.posting_date between %(from)s and %(to)s group by pi.supplier""", p)}
	paid = {r.k: flt(r.v) for r in _sql("""select pe.party k, sum(pe.paid_amount) v from `tabPayment Entry` pe
		where pe.docstatus=1 and pe.company=%(company)s and pe.party_type='Supplier' and pe.payment_type='Pay'
		and pe.posting_date between %(from)s and %(to)s group by pe.party""", p)}
	owed = {r.k: r for r in _sql("""select pi.supplier k, sum(pi.outstanding_amount) v,
		sum(case when pi.due_date < %(today)s then pi.outstanding_amount else 0 end) overdue, min(pi.due_date) oldest
		from `tabPurchase Invoice` pi where pi.docstatus=1 and pi.company=%(company)s and pi.outstanding_amount != 0 group by pi.supplier""", p)}
	keys = set(bought) | set(invoiced) | set(paid) | set(owed)
	names = dict(frappe.db.sql("select name, supplier_name from `tabSupplier` where name in %(k)s", {"k": tuple(keys) or ("",)}))
	rows = sorted(([names.get(k, k), bought.get(k, 0), invoiced.get(k, 0), paid.get(k, 0), flt(owed[k].v) if k in owed else 0,
					flt(owed[k].overdue) if k in owed else 0, owed[k].oldest if k in owed else None] for k in keys), key=lambda r: -r[4])
	return {
		"kpis": [
			{"label": _("Received in the POS"), "value": sum(r[1] for r in rows), "type": "currency"},
			{"label": _("Invoiced"), "value": sum(r[2] for r in rows), "type": "currency"},
			{"label": _("Paid"), "value": sum(r[3] for r in rows), "type": "currency"},
			{"label": _("Owed today"), "value": sum(r[4] for r in rows), "type": "currency"},
			{"label": _("Of which overdue"), "value": sum(r[5] for r in rows), "type": "currency"},
		],
		"charts": [{"title": _("Owed by supplier"), "horizontal": 1, "tone": "warn", "rows": [{"label": r[0], "value": r[4]} for r in rows if r[4] > 0][:15]}],
		"tables": [{
			"title": _("Suppliers"), "columns": [_("Supplier"), _("Received in POS"), _("Invoiced"), _("Paid"), _("Owed today"), _("Overdue"), _("Oldest due date")],
			"types": ["text", "currency", "currency", "currency", "currency", "currency", "date"], "rows": rows,
		}],
		"note": _("Invoiced, paid and owed come from accounting (Purchase Invoices and Payment Entries of company {0}); "
				  "received comes from the POS purchases of the chosen outlet.").format(o.company),
	}


# --------------------------------------------------------------------------- supplier statement of account
def supplier_filter(o):
	"""Supplier select for the statement (the suppliers of the company's ledger, then every enabled supplier)."""
	rows = frappe.db.sql("""select s.name, s.supplier_name from `tabSupplier` s where s.disabled=0
		order by exists (select 1 from `tabGL Entry` g where g.party_type='Supplier' and g.party=s.name and g.company=%s) desc,
		s.supplier_name limit 1000""", o.company)
	return [{"key": "supplier", "label": _("Supplier"), "default": "",
			 "options": [["", _("Choose a supplier")], *[[n, label or n] for n, label in rows]]}]


def _voucher_details(lines):
	"""Supplier invoice number, payment reference or remark for each voucher on the statement."""
	by_type = defaultdict(set)
	for r in lines:
		by_type[r.voucher_type].add(r.voucher_no)
	out = {}
	if by_type.get("Purchase Invoice"):
		for r in _sql("""select name, bill_no, due_date, is_return from `tabPurchase Invoice` where name in %(n)s""",
					  {"n": tuple(by_type["Purchase Invoice"])}):
			bits = [_("Debit note") if r.is_return else _("Invoice")]
			if r.bill_no:
				bits.append(_("supplier no. {0}").format(r.bill_no))
			if r.due_date and not r.is_return:
				bits.append(_("due {0}").format(frappe.format_value(r.due_date, {"fieldtype": "Date"})))
			out[("Purchase Invoice", r.name)] = ", ".join(bits)
	if by_type.get("Payment Entry"):
		for r in _sql("""select name, payment_type, mode_of_payment, reference_no from `tabPayment Entry` where name in %(n)s""",
					  {"n": tuple(by_type["Payment Entry"])}):
			label = _("Payment") if r.payment_type == "Pay" else _("Refund from supplier")
			out[("Payment Entry", r.name)] = " ".join(x for x in (label, r.mode_of_payment, r.reference_no and f"({r.reference_no})") if x)
	if by_type.get("Journal Entry"):
		for r in _sql("""select name, user_remark from `tabJournal Entry` where name in %(n)s""", {"n": tuple(by_type["Journal Entry"])}):
			out[("Journal Entry", r.name)] = (r.user_remark or _("Journal Entry"))[:140]
	return out


def _r_supplier_statement(o, f, t, fv=None):
	"""Statement of account for one supplier: opening balance, every ledger line with a running balance, closing balance."""
	sup = (fv or {}).get("supplier") or ""
	if not sup or not frappe.db.exists("Supplier", sup):
		return {"kpis": [], "charts": [], "tables": [], "note": _("Choose a supplier to see their statement of account.")}
	name = frappe.db.get_value("Supplier", sup, "supplier_name") or sup
	p = {"company": o.company, "party": sup, "from": f, "to": t, "today": nowdate()}
	base = """from `tabGL Entry` g where g.company=%(company)s and g.party_type='Supplier' and g.party=%(party)s and g.is_cancelled=0"""
	# what we owe the supplier = credit - debit on their payable account
	opening = flt(frappe.db.sql(f"select coalesce(sum(g.credit - g.debit), 0) {base} and g.posting_date < %(from)s", p)[0][0])
	lines = _sql(f"""select g.posting_date, g.voucher_type, g.voucher_no, sum(g.debit) debit, sum(g.credit) credit, min(g.creation) created
		{base} and g.posting_date between %(from)s and %(to)s
		group by g.posting_date, g.voucher_type, g.voucher_no order by g.posting_date, created, g.voucher_no""", p)
	details = _voucher_details(lines)
	rows, bal = [[f, _("Opening balance"), "", "", None, None, opening]], opening
	for r in lines:
		bal = flt(bal + flt(r.credit) - flt(r.debit), 2)
		rows.append([r.posting_date, _(r.voucher_type), r.voucher_no, details.get((r.voucher_type, r.voucher_no), ""),
					 flt(r.debit) or None, flt(r.credit) or None, bal])
	debits, credits = sum(flt(r.debit) for r in lines), sum(flt(r.credit) for r in lines)
	rows.append([t, _("Closing balance"), "", "", debits or None, credits or None, bal])
	open_inv = _sql("""select name, bill_no, posting_date, due_date, grand_total, outstanding_amount,
		datediff(%(today)s, due_date) days_over from `tabPurchase Invoice`
		where docstatus=1 and company=%(company)s and supplier=%(party)s and outstanding_amount != 0
		order by due_date, posting_date""", p)
	overdue = sum(flt(r.outstanding_amount) for r in open_inv if cint(r.days_over) > 0)
	return {
		"kpis": [
			{"label": _("Opening balance"), "value": opening, "type": "currency"},
			{"label": _("Invoiced"), "value": credits, "type": "currency"},
			{"label": _("Paid / returned"), "value": debits, "type": "currency"},
			{"label": _("Closing balance"), "value": bal, "type": "currency"},
			{"label": _("Overdue today"), "value": overdue, "type": "currency"},
		],
		"charts": [],
		"tables": [
			{"title": _("Statement of account: {0}").format(name),
			 "columns": [_("Date"), _("Type"), _("Document"), _("Details"), _("Debit (paid)"), _("Credit (invoiced)"), _("Balance")],
			 "types": ["date", "text", "text", "text", "currency", "currency", "currency"], "rows": rows},
			{"title": _("Open invoices"),
			 "columns": [_("Invoice"), _("Supplier no."), _("Date"), _("Due"), _("Amount"), _("Outstanding"), _("Days overdue")],
			 "types": ["text", "text", "date", "date", "currency", "currency", "int"],
			 "rows": [[r.name, r.bill_no, r.posting_date, r.due_date, r.grand_total, r.outstanding_amount, max(cint(r.days_over), 0) or None]
					  for r in open_inv]},
		],
		"note": _("From the accounting ledger of {0} (Purchase Invoices, debit notes, Payment Entries and Journal Entries). "
				  "Balance = what is owed to the supplier; a negative balance is an advance or credit with them.").format(o.company),
	}
