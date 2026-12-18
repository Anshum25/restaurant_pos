"""Sufra RMS analytics reports, built on Restaurant POS data.

The Sufra RMS prototype designed these reports (menu engineering, recipe variance, delivery profit,
prime cost, revenue per seat-hour, kitchen ticket times, labor, prayer-time rhythm, Saudi demand
calendar, loss prevention, supplier prices, waste, outlet league, guest retention, daily rhythm).
Here each one reads the POS's own tables (RPOS Bill / Order / KOT / Audit Log / Purchase) and the
standard ERPNext documents that already exist (BOM, Stock Ledger Entry, Stock Entry, Salary Slip,
Employee Checkin). No custom field is added to any standard DocType.

Each `_r_<key>(outlet, from_date, to_date)` returns the dict that the portal's report screen renders:
kpis, insights, scatter, heatmaps, lines, charts, tables, note. See reports.get_report.

Amounts are net of VAT unless a column says otherwise: net = grand_total - taxes, so the VAT included
in menu prices, service charge and tips are all excluded.
"""

import math
from collections import defaultdict
from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, fmt_money, getdate, nowdate

from restaurant_pos import saudi_time as st

PAID = "b.outlet=%(outlet)s and b.status='Paid' and b.posting_date between %(from)s and %(to)s"
BILL_ITEMS = "from `tabRPOS Bill` b join `tabRPOS Bill Item` i on i.parent=b.name and i.parenttype='RPOS Bill'"
ITEMS = f"{BILL_ITEMS} where {PAID}"
BILL_NET = "(b.grand_total - b.tax_amount)"
ITEM_NET = "(i.amount * (b.grand_total - b.tax_amount) / nullif(b.net_total, 0))"
# Stock Entry Type (purpose Material Issue) for spoiled / expired stock. Created by install.ensure_roles.
WASTE_ENTRY_TYPE = "Wastage"
# Remarks of the Wastage entries ksa.posting writes: "Wastage (<reason>): <note>". Entries for a dish voided after the
# kitchen got it start with VOID_WASTE_REMARK; the void itself is already counted from the order, so reports that add
# voided dishes leave those entries out (NOT_VOID_WASTE) to count each plate once.
VOID_WASTE_REMARK = "Wastage (void after kitchen)"
NOT_VOID_WASTE = "ifnull(se.remarks, '') not like 'Wastage (void after kitchen)%%'"


# What was actually received from suppliers, one row per delivery: (d, outlet, supplier, net, grand). Purchases
# received before deliveries were recorded (one full receipt) count from their header.
RECEIVED = """(select date(dv.received_on) d, pu.outlet, pu.supplier, dv.net_amount net, dv.grand_amount grand
	from `tabRPOS Purchase Delivery` dv join `tabRPOS Purchase` pu on pu.name=dv.parent and dv.parenttype='RPOS Purchase'
	where pu.status != 'Cancelled'
	union all
	select date(pu.received_on) d, pu.outlet, pu.supplier, pu.net_total net, pu.grand_total grand from `tabRPOS Purchase` pu
	where pu.status='Received' and not exists (select 1 from `tabRPOS Purchase Delivery` dv
		where dv.parent=pu.name and dv.parenttype='RPOS Purchase')) rcv"""
LIVE_PURCHASE = "('Ordered', 'Partly Received', 'Received')"


def waste_reason(remarks, default=None):
	"""The reason in a Wastage entry's remarks ("Wastage (Expired): note" -> "Expired")."""
	text = (remarks or "").strip()
	if text.startswith("Wastage (") and ")" in text:
		reason = text[len("Wastage ("):text.index(")")].strip()
		if reason:
			return reason
	return default


def _sql(q, p=None):
	return frappe.db.sql(q, p or {}, as_dict=True)


def _p(o, f, t, **extra):
	return {"outlet": o.name, "from": f, "to": t, **extra}


def _days(f, t):
	return (getdate(t) - getdate(f)).days + 1


def _currency(o):
	return frappe.get_cached_value("Company", o.company, "default_currency")


def _money(o, v):
	return fmt_money(flt(v), precision=0, currency=_currency(o))


def _pct(part, whole):
	return flt(part) / flt(whole) * 100 if flt(whole) else None


def _net_sales(p):
	return flt(frappe.db.sql(f"select coalesce(sum({BILL_NET}),0) from `tabRPOS Bill` b where {PAID}", p)[0][0])


def _hour_order(h):
	"""Restaurant day runs 06:00 -> 05:59, so late-night hours sort after 23:00."""
	return (cint(h) - 6) % 24


def _unit_costs(item_codes):
	"""Cost of one unit of each dish: its default BOM, else the Item valuation rate."""
	codes = tuple({c for c in item_codes if c})
	if not codes:
		return {}
	costs = {}
	for r in _sql(
		"""select item, total_cost / nullif(quantity, 0) cost from `tabBOM`
		where item in %(codes)s and is_default=1 and is_active=1 and docstatus=1""",
		{"codes": codes},
	):
		if flt(r.cost) > 0:
			costs[r.item] = flt(r.cost)
	rest = tuple(c for c in codes if c not in costs)
	if rest:
		# a combo / meal deal costs what its dishes cost (menu_rules)
		from restaurant_pos import menu_rules

		costs.update(menu_rules.combo_unit_costs(rest, _unit_costs))
		rest = tuple(c for c in rest if c not in costs)
	if rest:
		for r in _sql("select name, valuation_rate from `tabItem` where name in %(codes)s and valuation_rate > 0", {"codes": rest}):
			costs[r.name] = flt(r.valuation_rate)
	return costs


def _rates():
	"""GOSI employer % and expat levy from RPOS Settings (fractions / amount per month)."""
	# 0 is a real choice ("no levy"); install.ensure_workforce_defaults fills in values that were never set
	g = frappe.db.get_single_value
	return {
		"saudi": flt(g("RPOS Settings", "gosi_saudi_percent")) / 100,
		"expat": flt(g("RPOS Settings", "gosi_expat_percent")) / 100,
		"levy": flt(g("RPOS Settings", "expat_levy")),
	}


def _workforce(o, outlet_only=False):
	"""Monthly cost of each enabled staff member of the outlet: gross (latest submitted Salary Slip of the
	linked Employee, else RPOS Staff.monthly_wage) + employer GOSI + expat levy."""
	rates = _rates()
	staff = [s for s in _sql("""select name, staff_name, role_type, job_title, outlet, employee, is_saudi, qiwa_documented,
		monthly_wage, gosi_wage from `tabRPOS Staff` where enabled=1""")
			 if s.outlet == o.name or (not outlet_only and not s.outlet)]
	slips = {}
	emps = tuple({s.employee for s in staff if s.employee})
	if emps and frappe.db.table_exists("Salary Slip"):
		for r in _sql("select employee, gross_pay from `tabSalary Slip` where docstatus=1 and employee in %(e)s order by end_date desc", {"e": emps}):
			slips.setdefault(r.employee, flt(r.gross_pay))
	people = []
	for s in staff:
		gross = slips.get(s.employee) if s.employee in slips else flt(s.monthly_wage)
		saudi = cint(s.is_saudi)
		gosi = (flt(s.gosi_wage) or gross) * (rates["saudi"] if saudi else rates["expat"])
		# no wage = a login, not a paid employee (Administrator, owner): no levy either
		levy = rates["levy"] if gross and not saudi else 0
		people.append({"name": s.staff_name, "role": s.job_title or _(s.role_type or ""), "saudi": saudi,
					   "qiwa": saudi and cint(s.qiwa_documented), "gross": gross, "gosi": gosi, "levy": levy,
					   "total": gross + gosi + levy, "has_wage": bool(gross), "from_slip": s.employee in slips})
	return people, rates


def _no_cost_note(missing):
	if not missing:
		return ""
	return _("{0} dishes have no cost yet (no default BOM and no valuation rate on the Item), so they count as zero food cost. "
			 "Add a BOM (recipe) to each menu Item for real margins.").format(missing)


def _join(*parts):
	return " ".join(p for p in parts if p)


# =========================================================================== PROFIT
def _me_classes():
	"""Menu engineering classes: label, badge tone, what to do (translated per request)."""
	return {
		"star": (_("Star"), "ok", _("Keep it visible, protect the recipe and the price.")),
		"plowhorse": (_("Plowhorse"), "warn", _("Popular but thin: re-engineer the portion or raise the price in small steps.")),
		"puzzle": (_("Puzzle"), "info", _("Profitable but overlooked: move it up the menu and have servers suggest it.")),
		"dog": (_("Dog"), "bad", _("Low on both: replace it, fold it into a combo, or remove it.")),
	}


def _r_menu_eng(o, f, t):
	"""Menu engineering (Kasavana & Smith): popularity vs contribution margin for every dish."""
	p = _p(o, f, t)
	rows = _sql(f"""select coalesce(i.menu_item, i.item_code) code, max(i.item_code) item_code, max(i.item_name) name,
		max(i.category) category, sum(i.qty) qty, coalesce(sum({ITEM_NET}), 0) net {ITEMS}
		group by coalesce(i.menu_item, i.item_code) having sum(i.qty) > 0""", p)
	if not rows:
		return {"kpis": [], "tables": [], "note": _("No dishes were sold in this period.")}
	ME_CLASSES = _me_classes()
	costs = _unit_costs(r.item_code for r in rows)
	units = sum(flt(r.qty) for r in rows)
	dishes = []
	for r in rows:
		qty = flt(r.qty)
		price = flt(r.net) / qty
		cost = costs.get(r.item_code, 0.0)
		dishes.append({"name": r.name, "category": r.category or "", "qty": qty, "mix": qty / units, "price": price,
					   "cost": cost, "cm": price - cost, "profit": (price - cost) * qty, "net": flt(r.net),
					   "has_cost": r.item_code in costs})
	avg_cm = sum(d["profit"] for d in dishes) / units
	pop_line = 0.7 / len(dishes)  # popular = at least 70% of an even share of units
	for d in dishes:
		high_pop, high_cm = d["mix"] >= pop_line, d["cm"] >= avg_cm
		d["cls"] = "star" if high_pop and high_cm else "plowhorse" if high_pop else "puzzle" if high_cm else "dog"
	dishes.sort(key=lambda d: -d["profit"])
	by_cls = defaultdict(list)
	for d in dishes:
		by_cls[d["cls"]].append(d)
	total_profit = sum(d["profit"] for d in dishes)
	food_cost = sum(d["cost"] * d["qty"] for d in dishes)
	total_net = sum(d["net"] for d in dishes)
	missing = sum(1 for d in dishes if not d["has_cost"])

	insights = []
	if by_cls["star"]:
		insights.append(_("Stars ({0}) earn {1}% of the total margin: {2}.").format(
			len(by_cls["star"]), round(_pct(sum(d["profit"] for d in by_cls["star"]), total_profit) or 0),
			", ".join(d["name"] for d in by_cls["star"][:4])))
	if by_cls["plowhorse"]:
		top = max(by_cls["plowhorse"], key=lambda d: d["net"])
		insights.append(_("{0} is the most popular plowhorse ({1} sold): every {2} added to its menu price brings in about {3} more per period.")
						.format(top["name"], cint(top["qty"]), _money(o, 1), _money(o, top["qty"])))
	if by_cls["dog"]:
		insights.append(_("Review the dogs: {0}.").format(", ".join(d["name"] for d in sorted(by_cls["dog"], key=lambda d: d["profit"])[:4])))

	return {
		"kpis": [
			{"label": _("Dishes sold"), "value": len(dishes), "type": "int"},
			{"label": _("Average margin per plate"), "value": avg_cm, "type": "currency"},
			{"label": _("Total margin"), "value": total_profit, "type": "currency"},
			{"label": _("Stars"), "value": len(by_cls["star"]), "type": "int"},
			{"label": _("Dogs"), "value": len(by_cls["dog"]), "type": "int"},
			*([{"label": _("Food cost %"), "value": _pct(food_cost, total_net), "type": "pct"}] if food_cost else []),
		],
		"insights": insights,
		"scatter": [{
			"title": _("Menu engineering matrix"),
			"sub": _("Popularity line at {0}% of units · average margin {1} per plate").format(round(pop_line * 100, 1), _money(o, avg_cm)),
			"x_label": _("Share of units sold (%)"), "y_label": _("Margin per plate"),
			"x_split": pop_line * 100, "y_split": avg_cm, "y_type": "currency",
			"quads": [_("Puzzles"), _("Stars"), _("Dogs"), _("Plowhorses")],
			"points": [{"label": d["name"], "x": d["mix"] * 100, "y": d["cm"], "tone": ME_CLASSES[d["cls"]][1],
						"tip": f"{ME_CLASSES[d['cls']][0]}: {ME_CLASSES[d['cls']][2]}"} for d in dishes],
			"hint": _("Tap a dish to see what to do about it."),
		}],
		"tables": [{
			"title": _("Detail"),
			"columns": [_("Dish"), _("Sold"), _("Mix"), _("Margin / plate"), _("Total margin"), _("Food cost"), _("Class")],
			"types": ["text", "int", "pct", "currency", "currency", "pct", "badge"],
			"badges": {v[0]: v[1] for v in ME_CLASSES.values()},
			"rows": [[d["name"], d["qty"], d["mix"] * 100, d["cm"], d["profit"], _pct(d["cost"], d["price"]) if d["has_cost"] else None,
					  ME_CLASSES[d["cls"]][0]] for d in dishes],
		}],
		"note": _join(_("Prices are net of VAT and bill discounts. Cost comes from each dish's default BOM."), _no_cost_note(missing)),
	}


def _r_variance(o, f, t):
	"""Recipe vs actual usage: ingredients used beyond what the recipes of the dishes sold explain."""
	p = _p(o, f, t, wh=o.warehouse)
	theo = _sql(f"""select bi.item_code code, max(bi.item_name) name, max(bi.stock_uom) uom,
		sum(i.qty * bi.stock_qty / nullif(bom.quantity, 0)) qty
		{BILL_ITEMS}
		join `tabBOM` bom on bom.item=i.item_code and bom.is_default=1 and bom.is_active=1 and bom.docstatus=1
		join `tabBOM Item` bi on bi.parent=bom.name and bi.parenttype='BOM'
		where {PAID} group by bi.item_code""", p)
	actual = []
	if o.warehouse:
		actual = _sql("""select sle.item_code code, -sum(sle.actual_qty) qty, -sum(sle.stock_value_difference) value
			from `tabStock Ledger Entry` sle
			where sle.warehouse=%(wh)s and sle.is_cancelled=0 and sle.actual_qty < 0
			  and sle.posting_date between %(from)s and %(to)s
			  and sle.voucher_type in ('Stock Entry', 'Stock Reconciliation', 'Sales Invoice', 'Delivery Note', 'POS Invoice')
			  and not exists (select 1 from `tabStock Entry` se where sle.voucher_type='Stock Entry' and se.name=sle.voucher_no
				and se.purpose in ('Material Transfer', 'Material Transfer for Manufacture', 'Send to Subcontractor'))
			group by sle.item_code""", p)
	act = {r.code: r for r in actual}
	raw = set(frappe.get_all("RPOS Raw Material", filters={"disabled": 0}, pluck="item"))
	codes = [r.code for r in theo] + [c for c in act if c in raw and c not in {r.code for r in theo}]
	info = {r.name: r for r in _sql("select name, item_name, stock_uom, valuation_rate from `tabItem` where name in %(c)s",
									{"c": tuple(codes) or ("",)})}
	th = {r.code: flt(r.qty) for r in theo}
	rows = []
	for c in codes:
		a = act.get(c)
		aq = flt(a.qty) if a else 0.0
		tq = th.get(c, 0.0)
		rate = flt(a.value) / aq if a and aq else flt(info[c].valuation_rate) if c in info else 0.0
		gap = (aq - tq) * rate
		note = _("Not in any recipe") if not tq else _("No stock leaving the warehouse recorded") if not aq else ""
		rows.append([info[c].item_name if c in info else c, info[c].stock_uom if c in info else "", tq, aq,
					 (aq / tq - 1) * 100 if tq and aq else None, gap, note])
	rows.sort(key=lambda r: -(r[5] or 0))
	unexplained = sum(r[5] for r in rows if r[5] > 0)
	net = _net_sales(p)
	top = next((r for r in rows if r[5] > 0 and r[4] is not None), None)
	notes = [_("Recipe usage = dishes sold x their default BOM. Actual usage = stock leaving warehouse {0} "
			   "(stock issues, stock counts and sales that update stock), not transfers.").format(o.warehouse or "-")]
	if not theo:
		notes.append(_("No dish sold in this period has a default BOM yet. Add recipes (BOMs) to the menu Items to use this report."))
	return {
		"kpis": [
			{"label": _("Unexplained usage"), "value": unexplained, "type": "currency"},
			{"label": _("As % of net sales"), "value": _pct(unexplained, net), "type": "pct"},
			{"label": _("Ingredients compared"), "value": len(rows), "type": "int"},
			{"label": _("Biggest gap"), "value": f"{top[0]} ({top[4]:+.0f}%)" if top else "-", "type": "text"},
		],
		"charts": [{"title": _("Largest gaps by value"), "rows": [{"label": r[0], "value": r[5], "tone": "bad" if (r[4] or 0) > 6 else "warn"}
																   for r in rows if r[5] > 0][:10]}],
		"tables": [{
			"title": _("Ingredients"),
			"columns": [_("Ingredient"), _("Unit"), _("Recipe usage"), _("Actual usage"), _("Variance %"), _("Gap value"), _("Note")],
			"types": ["text", "text", "float", "float", "pct", "currency", "text"],
			"rows": rows,
		}],
		"note": _join(*notes),
	}


def _channel_rows(o, p):
	"""Net sales and food cost per (order type, customer)."""
	bills = _sql(f"""select b.order_type ch, b.customer, max(c.customer_name) cname, count(*) bills,
		coalesce(sum(b.payable_amount), 0) gross, coalesce(sum({BILL_NET}), 0) net
		from `tabRPOS Bill` b left join `tabCustomer` c on c.name=b.customer where {PAID}
		group by b.order_type, b.customer""", p)
	lines = _sql(f"select b.order_type ch, b.customer, i.item_code, sum(i.qty) qty {ITEMS} group by b.order_type, b.customer, i.item_code", p)
	costs = _unit_costs(r.item_code for r in lines)
	food = defaultdict(float)
	for r in lines:
		food[(r.ch, r.customer)] += flt(r.qty) * costs.get(r.item_code, 0)
	missing = len({r.item_code for r in lines} - set(costs))
	for b in bills:
		b.food = food[(b.ch, b.customer)]
	return bills, missing


def _profit_row(label, bills, gross, net, food):
	margin = net - food
	return [label, bills, gross, net, food, _pct(food, net), margin, _pct(margin, net), gross / bills if bills else 0]


DELIVERY_COLORS = ["#7d4f27", "#a3241c", "#d9961a", "#9aa39e", "#0e5a4a"]


def _r_delivery(o, f, t):
	"""Delivery profit: where every delivery riyal goes, platform by platform, after the platform's contract terms."""
	p = _p(o, f, t)
	bills, missing = _channel_rows(o, p)
	terms = {x.customer: x for x in o.get("delivery_platforms") or []}
	ch = defaultdict(lambda: [0, 0.0, 0.0, 0.0])
	for b in bills:
		c = ch[b.ch or _("Other")]
		c[0] += cint(b.bills)
		c[1] += flt(b.gross)
		c[2] += flt(b.net)
		c[3] += b.food
	plats = []
	for b in sorted((b for b in bills if b.ch == "Delivery"), key=lambda b: -flt(b.net)):
		tm = terms.get(b.customer)
		net, orders = flt(b.net), cint(b.bills)
		commission = net * flt(tm.commission_percent) / 100 if tm else 0.0
		promo = net * flt(tm.promo_percent) / 100 if tm else 0.0
		fees = orders * flt(tm.cost_per_order) if tm else 0.0
		profit = net - b.food - commission - promo - fees
		label = _("Direct (walk-in)") if b.customer == o.customer else (b.cname or b.customer or _("Unknown"))
		plats.append({"label": label, "orders": orders, "gross": flt(b.gross), "net": net, "food": b.food, "commission": commission,
					  "promo": promo, "fees": fees, "profit": profit, "terms": bool(tm) or b.customer == o.customer})
	total_net = sum(c[2] for c in ch.values())
	dl = ch.get("Delivery", [0, 0, 0, 0])
	d_profit = sum(x["profit"] for x in plats)
	insights = []
	ranked = [x for x in plats if x["net"] and x["terms"] and x["label"] != _("Direct (walk-in)")]
	if len(ranked) > 1:
		best = max(ranked, key=lambda x: x["profit"] / x["net"])
		worst = min(ranked, key=lambda x: x["profit"] / x["net"])
		insights.append(_("{0} keeps {1}% of each riyal as profit; {2} keeps {3}%.").format(
			best["label"], round(best["profit"] / best["net"] * 100), worst["label"], round(worst["profit"] / worst["net"] * 100)))
	no_terms = [x["label"] for x in plats if not x["terms"]]
	cols = [_("Bills"), _("Sales incl. tax"), _("Net sales"), _("Food cost"), _("Food cost %"), _("Gross margin"), _("Margin %"), _("Avg basket")]
	types = ["int", "currency", "currency", "currency", "pct", "currency", "pct", "currency"]
	return {
		"kpis": [
			{"label": _("Delivery net sales"), "value": dl[2], "type": "currency"},
			{"label": _("Delivery share of net sales"), "value": _pct(dl[2], total_net), "type": "pct"},
			{"label": _("Delivery net profit"), "value": d_profit, "type": "currency", "sub": _("{0}% of delivery net sales").format(round(_pct(d_profit, dl[2]) or 0, 1)),
			 "tone": "down" if d_profit < 0 else "up"},
			{"label": _("Average delivery basket"), "value": dl[1] / dl[0] if dl[0] else 0, "type": "currency"},
		],
		"insights": insights,
		"columns": [{
			"title": _("Where each riyal goes"), "sub": _("Net sales split into costs and profit"), "type": "currency",
			"names": [_("Food cost"), _("Commission"), _("Promo funding"), _("Packaging & fees"), _("Profit")], "colors": DELIVERY_COLORS,
			"rows": [{"label": x["label"], "values": [x["food"], x["commission"], x["promo"], x["fees"], max(0.0, x["profit"])]} for x in plats],
		}] if plats else [],
		"tables": [
			{"title": _("By platform"),
			 "columns": [_("Platform"), _("Orders"), _("Net sales"), _("Food cost"), _("Commission"), _("Promo funding"), _("Packaging & fees"),
						 _("Net profit"), _("Margin %"), _("Avg basket")],
			 "types": ["text", "int", "currency", "currency", "currency", "currency", "currency", "currency", "spct", "currency"],
			 "rows": [[x["label"], x["orders"], x["net"], x["food"], x["commission"], x["promo"], x["fees"], x["profit"],
					   _pct(x["profit"], x["net"]), x["gross"] / x["orders"] if x["orders"] else 0] for x in plats]},
			{"title": _("By channel (before platform terms)"), "columns": [_("Channel"), *cols], "types": ["text", *types],
			 "rows": [_profit_row(_(k), *v) for k, v in sorted(ch.items(), key=lambda x: -x[1][2])]},
		],
		"note": _join(
			_("Platforms are the customers on delivery bills; their commission, promo co-funding and per-order costs come from Settings > Delivery platforms."),
			_("No terms set yet for: {0}, so they show no commission.").format(", ".join(no_terms)) if no_terms else "",
			_no_cost_note(missing)),
	}


def _r_prime(o, f, t):
	"""Prime cost: food cost plus labor as a share of net sales, day by day."""
	p = _p(o, f, t)
	sales = {getdate(r.d): flt(r.net) for r in _sql(f"select b.posting_date d, sum({BILL_NET}) net from `tabRPOS Bill` b where {PAID} group by b.posting_date", p)}
	lines = _sql(f"select b.posting_date d, i.item_code, sum(i.qty) qty {ITEMS} group by b.posting_date, i.item_code", p)
	costs = _unit_costs(r.item_code for r in lines)
	food = defaultdict(float)
	for r in lines:
		food[getdate(r.d)] += flt(r.qty) * costs.get(r.item_code, 0)
	labor = defaultdict(float)
	has_payroll = frappe.db.table_exists("Salary Slip")
	if has_payroll:
		for s in _sql("""select start_date, end_date, gross_pay from `tabSalary Slip`
			where company=%(company)s and docstatus=1 and start_date <= %(to)s and end_date >= %(from)s""", dict(p, company=o.company)):
			start, end = getdate(s.start_date), getdate(s.end_date)
			per_day = flt(s.gross_pay) / ((end - start).days + 1)
			for d in st.daterange(max(start, getdate(f)), min(end, getdate(t))):
				labor[d] += per_day
		has_payroll = bool(labor)
	labor_src = "slips" if has_payroll else None
	if not has_payroll:
		people, _rt = _workforce(o)
		monthly = sum(x["total"] for x in people)
		if monthly:
			for d in st.daterange(getdate(f), getdate(t)):
				labor[d] = monthly / 30
			has_payroll, labor_src = True, "wages"
	days = list(st.daterange(getdate(f), getdate(t)))
	rows = []
	for d in days:
		s = sales.get(d, 0)
		rows.append([d, s, food[d], _pct(food[d], s), labor[d] if has_payroll else None,
					 _pct(labor[d], s) if has_payroll else None, _pct(food[d] + labor[d], s)])
	tot_s, tot_f, tot_l = sum(sales.values()), sum(food.values()), sum(labor.values())
	series = [{"name": _("Prime cost %"), "values": [r[6] for r in rows], "color": "#1b2320", "width": 2.6},
			  {"name": _("Food cost %"), "values": [r[3] for r in rows], "color": "#7d4f27"}]
	if has_payroll:
		series.append({"name": _("Labor %"), "values": [r[5] for r in rows], "color": "#2f4a86"})
	missing = len({r.item_code for r in lines} - set(costs))
	return {
		"kpis": [
			{"label": _("Net sales"), "value": tot_s, "type": "currency"},
			{"label": _("Food cost %"), "value": _pct(tot_f, tot_s), "type": "pct"},
			*([{"label": _("Labor cost %"), "value": _pct(tot_l, tot_s), "type": "pct"}] if has_payroll else []),
			{"label": _("Prime cost %"), "value": _pct(tot_f + tot_l, tot_s), "type": "pct"},
		],
		"lines": [{"title": _("Food and labor cost, daily"), "sub": _("Quieter weekdays push the labor share up"), "labels": [str(d) for d in days],
				   "series": series, "type": "pct"}] if len(days) > 1 else [],
		"tables": [{
			"title": _("By day"),
			"columns": [_("Date"), _("Net sales"), _("Food cost"), _("Food %"), _("Labor"), _("Labor %"), _("Prime %")],
			"types": ["date", "currency", "currency", "pct", "currency", "pct", "pct"],
			"rows": rows,
		}],
		"note": _join(
			_("Food cost = recipe (BOM) cost of the dishes sold."),
			_("Labor = submitted Salary Slips of {0}, spread evenly over their pay period.").format(o.company) if labor_src == "slips"
			else _("Labor = monthly wages + GOSI + levy of the outlet's staff (RPOS Staff), per day.") if labor_src == "wages"
			else _("No Salary Slips and no staff wages found, so labor is not included. Add wages on the Users screen."),
			_no_cost_note(missing),
		),
	}


# =========================================================================== FLOOR & SERVICE
def _r_revpash(o, f, t):
	"""Revenue per available seat-hour, per floor and hour."""
	p = _p(o, f, t)
	days = _days(f, t)
	base = f"""from `tabRPOS Bill` b join `tabRPOS Order` o on o.name=b.`order` join `tabRPOS Table` tb on tb.name=o.`table`
		where {PAID} and b.order_type='Dine-in'"""
	by_hour = _sql(f"select coalesce(tb.floor, '') floor, hour(b.posting_time) h, sum({BILL_NET}) net {base} group by tb.floor, hour(b.posting_time)", p)
	by_floor = _sql(f"""select coalesce(tb.floor, '') floor, count(*) bills, sum({BILL_NET}) net,
		avg(timestampdiff(minute, o.creation, timestamp(b.posting_date, b.posting_time))) mins {base} group by tb.floor""", p)
	guests = dict(frappe.db.sql(f"""select coalesce(tb.floor, ''), sum(o.guests) from `tabRPOS Order` o join `tabRPOS Table` tb on tb.name=o.`table`
		where o.name in (select distinct b.`order` from `tabRPOS Bill` b where {PAID} and b.order_type='Dine-in') group by tb.floor""", p))
	seats = {r.floor: r for r in _sql("""select coalesce(floor, '') floor, sum(capacity) seats, count(*) tables from `tabRPOS Table`
		where outlet=%(outlet)s and disabled=0 group by floor""", p)}
	names = {r.name: r.floor_name for r in frappe.get_all("RPOS Floor", filters={"outlet": o.name}, fields=["name", "floor_name"])}
	names[""] = _("No floor")
	hours = sorted({cint(r.h) for r in by_hour}, key=_hour_order)
	cells = {(r.floor, cint(r.h)): flt(r.net) for r in by_hour}
	floors = sorted(by_floor, key=lambda r: -flt(r.net))
	summary = []
	for r in floors:
		s = cint(seats[r.floor].seats) if r.floor in seats else 0
		g = cint(guests.get(r.floor))
		summary.append({"label": names.get(r.floor, r.floor), "seats": s, "tables": cint(seats[r.floor].tables) if r.floor in seats else 0,
						"bills": cint(r.bills), "guests": g, "net": flt(r.net), "check": flt(r.net) / cint(r.bills) if cint(r.bills) else 0,
						"mins": flt(r.mins), "turns": g / s / days if s else None,
						"revpash": flt(r.net) / (s * len(hours) * days) if s and hours else None})
	insights, finding = [], None
	ranked = [x for x in summary if x["revpash"]]
	if len(ranked) > 1:
		best = max(ranked, key=lambda x: x["revpash"])
		worst = min(ranked, key=lambda x: x["revpash"])
		finding = (_("{0} earns the most per seat even though guests stay longer.").format(best["label"]) if best["mins"] >= worst["mins"] + 5
				   else _("{0} earns the most per seat.").format(best["label"]))
		insights.append(_("{0}: {1} per seat-hour, against {2} on {3}.").format(
			best["label"], fmt_money(best["revpash"], 2, _currency(o)), fmt_money(worst["revpash"], 2, _currency(o)), worst["label"]))
	return {
		"kpis": [
			{"label": _("Dine-in net sales"), "value": sum(x["net"] for x in summary), "type": "currency"},
			{"label": _("Seats"), "value": sum(cint(r.seats) for r in seats.values()), "type": "int"},
			{"label": _("Revenue per seat-hour"), "value": sum(x["net"] for x in summary) / (sum(cint(r.seats) for r in seats.values()) * len(hours) * days)
				if seats and hours else 0, "type": "currency"},
		],
		"finding": finding,
		"insights": insights,
		"heatmaps": [{
			"title": _("Revenue per seat, by hour"), "sub": _("Net sales per available seat in that hour, per day"),
			"cols": [f"{h:02d}" for h in hours], "type": "currency",
			"rows": [{"label": x["label"], "cells": [{"v": cells.get((r.floor, h), 0) / (x["seats"] or 1) / days} for h in hours]}
					 for x, r in zip(summary, floors, strict=True)],
		}] if hours else [],
		"tables": [{
			"title": _("Floors"),
			"columns": [_("Floor"), _("Seats"), _("Tables"), _("Bills"), _("Guests"), _("Net sales"), _("Avg check"),
						_("Dwell"), _("Seat turns / day"), _("RevPASH")],
			"types": ["text", "int", "int", "int", "int", "currency", "currency", "mins", "times", "currency"],
			"rows": [[x["label"], x["seats"], x["tables"], x["bills"], x["guests"], x["net"], x["check"], x["mins"], x["turns"], x["revpash"]] for x in summary],
		}],
		"note": _("Seat-hours count only the hours in which the outlet had dine-in sales ({0} hours a day).").format(len(hours)),
	}


def _r_tickets(o, f, t):
	"""Kitchen ticket times by station and hour."""
	target = cint(frappe.db.get_single_value("RPOS Settings", "kot_delay_minutes")) or 15
	p = _p(o, f, t, target=target * 60)
	where = """k.outlet=%(outlet)s and date(k.creation) between %(from)s and %(to)s"""
	rows = _sql(f"""select coalesce(k.station, '') station, hour(k.creation) h, count(*) n,
		avg(timestampdiff(second, k.creation, k.ready_time)) / 60 mins,
		sum(timestampdiff(second, k.creation, k.ready_time) > %(target)s) late
		from `tabRPOS KOT` k where {where} and k.ready_time is not null and k.ready_time >= k.creation
		group by k.station, hour(k.creation)""", p)
	not_ready = cint(frappe.db.sql(f"""select count(*) from `tabRPOS KOT` k where {where}
		and k.ready_time is null and k.status != 'Cancelled'""", p)[0][0])
	hours = sorted({cint(r.h) for r in rows}, key=_hour_order)
	st_tot = defaultdict(lambda: [0, 0.0, 0])
	cell = {}
	for r in rows:
		s = st_tot[r.station]
		s[0] += cint(r.n)
		s[1] += flt(r.mins) * cint(r.n)
		s[2] += cint(r.late)
		cell[(r.station, cint(r.h))] = flt(r.mins)
	stations = sorted(st_tot, key=lambda s: -st_tot[s][1] / st_tot[s][0])
	n = sum(v[0] for v in st_tot.values())
	avg = sum(v[1] for v in st_tot.values()) / n if n else 0
	late = sum(v[2] for v in st_tot.values())
	insights = []
	if stations and st_tot[stations[0]][1] / st_tot[stations[0]][0] > target:
		s = stations[0]
		insights.append(_("{0} averages {1} min per ticket, over the {2}-minute target.").format(s or _("No station"), round(st_tot[s][1] / st_tot[s][0], 1), target))
	peak = max(cell.items(), key=lambda x: x[1]) if cell else None
	if peak and peak[1] > target:
		insights.append(_("Slowest hour: {0} at {1}:00 ({2} min on average).").format(peak[0][0] or _("No station"), f"{peak[0][1]:02d}", round(peak[1], 1)))
	return {
		"kpis": [
			{"label": _("Tickets timed"), "value": n, "type": "int"},
			{"label": _("Average ticket (min)"), "value": avg, "type": "float"},
			{"label": _("Late (over {0} min)").format(target), "value": _pct(late, n), "type": "pct"},
			{"label": _("Slowest station"), "value": stations[0] if stations else "-", "type": "text"},
		],
		"insights": insights,
		"heatmaps": [{
			"title": _("Average minutes from order to ready"), "sub": _("Target {0} min").format(target),
			"cols": [f"{h:02d}:00" for h in hours], "type": "float", "tone": "red", "min": target / 5, "max": target * 1.27,
			"rows": [{"label": s or _("No station"), "cells": [{"v": cell.get((s, h))} for h in hours]} for s in stations],
		}] if hours else [],
		"tables": [{
			"title": _("By station"),
			"columns": [_("Station"), _("Tickets"), _("Avg minutes"), _("Late"), _("Late %")],
			"types": ["text", "int", "float", "int", "pct"],
			"rows": [[s or _("No station"), v[0], v[1] / v[0], v[2], _pct(v[2], v[0])] for s, v in ((s, st_tot[s]) for s in stations)],
		}],
		"note": _("Timed from the moment the ticket is sent to the kitchen until it is marked Ready. {0} tickets were never marked Ready and are not included.").format(not_ready)
		if not_ready else _("Timed from the moment the ticket is sent to the kitchen until it is marked Ready."),
	}


def _checkin_hours(o, f, t):
	"""Staff hours on duty per (date, hour) from HRMS Employee Checkin, for staff linked to an Employee."""
	if not frappe.db.table_exists("Employee Checkin"):
		return None
	emps = [r[0] for r in frappe.db.sql("""select distinct employee from `tabRPOS Staff`
		where ifnull(employee, '') != '' and enabled=1 and (outlet=%s or ifnull(outlet, '')='')""", o.name)]
	if not emps:
		return None
	logs = _sql("""select employee, log_type, time from `tabEmployee Checkin`
		where employee in %(e)s and time >= %(a)s and time < %(b)s order by employee, time""",
				{"e": tuple(emps), "a": f"{f} 00:00:00", "b": f"{add_days(t, 1)} 00:00:00"})
	hours = defaultdict(float)
	start = {}
	for lg in logs:
		kind = (lg.log_type or "").upper() or ("OUT" if lg.employee in start else "IN")
		if kind == "IN":
			start[lg.employee] = lg.time
		elif lg.employee in start:
			a, b = start.pop(lg.employee), lg.time
			if (b - a).total_seconds() > 16 * 3600:
				continue  # missed checkout
			cur = a
			while cur < b:
				nxt = min(b, cur.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
				hours[(cur.date(), cur.hour)] += (nxt - cur).total_seconds() / 3600
				cur = nxt
	return hours or None


def _r_labor(o, f, t):
	"""Sales per labor hour by weekday and hour (needs HRMS check-ins), else the demand map for rostering."""
	p = _p(o, f, t)
	sales = defaultdict(float)
	for r in _sql(f"select b.posting_date d, hour(b.posting_time) h, sum({BILL_NET}) net from `tabRPOS Bill` b where {PAID} group by b.posting_date, hour(b.posting_time)", p):
		sales[(getdate(r.d), cint(r.h))] = flt(r.net)
	staff = _checkin_hours(o, f, t)
	keys = set(sales) | set(staff or {})
	hours = sorted({h for _d, h in keys}, key=_hour_order)
	wd_count = defaultdict(int)
	for d in st.daterange(getdate(f), getdate(t)):
		wd_count[st.weekday_sun0(d)] += 1
	agg = defaultdict(lambda: [0.0, 0.0])
	for k in keys:
		a = agg[(st.weekday_sun0(k[0]), k[1])]
		a[0] += sales.get(k, 0)
		a[1] += (staff or {}).get(k, 0)

	def val(wd, h):
		s, lh = agg.get((wd, h), (0, 0))
		if staff:
			return s / lh if lh else None
		return s / wd_count[wd] if wd_count[wd] else None

	by_wd = [[st.WEEKDAYS_SUN0[wd], sum(agg[(wd, h)][0] for h in hours if (wd, h) in agg),
			  sum(agg[(wd, h)][1] for h in hours if (wd, h) in agg) if staff else None] for wd in range(7)]
	for r in by_wd:
		r.append(r[1] / r[2] if staff and r[2] else None)
	tot_s = sum(sales.values())
	tot_h = sum(staff.values()) if staff else 0
	return {
		"kpis": [
			{"label": _("Net sales"), "value": tot_s, "type": "currency"},
			*([{"label": _("Staff hours"), "value": tot_h, "type": "float"},
			   {"label": _("Sales per labor hour"), "value": tot_s / tot_h if tot_h else 0, "type": "currency"}] if staff else []),
		],
		"heatmaps": [{
			"title": _("Sales per labor hour") if staff else _("Average net sales per hour"),
			"sub": _("Light cells: more staff on than demand needs") if staff else _("Where the roster needs the most people"),
			"cols": [f"{h:02d}" for h in hours], "type": "currency",
			"rows": [{"label": st.WEEKDAYS_SUN0[wd], "cells": [{"v": val(wd, h)} for h in hours]} for wd in range(7)],
		}] if hours else [],
		"tables": [{
			"title": _("By weekday"), "columns": [_("Weekday"), _("Net sales"), _("Staff hours"), _("Sales per labor hour")],
			"types": ["text", "currency", "float", "currency"], "rows": by_wd,
		}] if staff else [],
		"note": _("Staff hours come from HRMS Employee Checkin (IN / OUT) of the POS staff linked to an Employee.") if staff
		else _("No staff check-ins found. Link each RPOS Staff to an Employee and record Employee Checkins (HRMS) to see sales per labor hour; "
			   "until then this shows the average sales per hour, which is the demand the roster should follow."),
	}


# =========================================================================== SAUDI OPERATIONS
def _coords(o):
	lat, lng = flt(o.get("latitude")), flt(o.get("longitude"))
	if not lat and not lng:
		return st.DEFAULT_LAT, st.DEFAULT_LNG, True
	return lat, lng, False


def _utc_offset(d):
	"""Hours ahead of UTC for the site's time zone on that day (POS times are stored in site time)."""
	from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

	from frappe.utils import get_system_timezone

	try:
		return ZoneInfo(get_system_timezone()).utcoffset(datetime(d.year, d.month, d.day, 12)).total_seconds() / 3600
	except (ZoneInfoNotFoundError, ValueError, TypeError):
		return st.SAUDI_UTC_OFFSET


def _r_prayer(o, f, t):
	"""How orders dip and rebound around each adhan, for dine-in and for takeaway / delivery."""
	p = _p(o, f, t)
	counts = defaultdict(int)  # (date, minute of day, dine-in) -> orders opened
	for r in _sql("""select date(o.creation) d, hour(o.creation) * 60 + minute(o.creation) m, o.order_type='Dine-in' di, count(*) n
		from `tabRPOS Order` o where o.outlet=%(outlet)s and o.status != 'Cancelled' and date(o.creation) between %(from)s and %(to)s
		group by date(o.creation), hour(o.creation) * 60 + minute(o.creation), o.order_type='Dine-in'""", p):
		counts[(getdate(r.d), cint(r.m), cint(r.di))] += cint(r.n)
	lat, lng, default = _coords(o)
	win = defaultdict(lambda: [0, 0, 0])  # (prayer, dine-in) -> before, after, rebound
	adhan = defaultdict(list)
	for d in st.daterange(getdate(f), getdate(t)):
		for pid, at in st.prayer_times(d, lat, lng, _utc_offset(d)).items():
			a = round(at * 60)
			adhan[pid].append(a)
			for di in (0, 1):
				w = win[(pid, di)]
				for m in range(a - 20, a + 40):
					c = counts.get((d, m, di), 0)
					w[0 if m < a else 1 if m < a + 20 else 2] += c

	def ch(pid, di, i):
		w = win[(pid, di)]
		return (w[i] / w[0] - 1) * 100 if w[0] else None

	rows = []
	for pid, name in st.PRAYERS:
		avg_at = sum(adhan[pid]) / len(adhan[pid]) / 60 if adhan[pid] else 0
		# 0 name, 1 time, 2/3 dine-in before/after, 4 dine-in change, 5 takeaway+delivery change, 6 dine-in rebound, 7 t+d rebound
		rows.append([_(name), st.clock(avg_at), win[(pid, 1)][0], win[(pid, 1)][1], ch(pid, 1, 1), ch(pid, 0, 1), ch(pid, 1, 2), ch(pid, 0, 2)])
	total = sum(counts.values())
	actions, finding = [], None
	dips = sorted((r for r in rows if r[4] is not None), key=lambda r: r[4])
	if dips and dips[0][4] < 0:
		r = dips[0]
		finding = _("Dine-in orders drop {0}% after the {1} adhan, then move {2}% in the next 20 minutes.").format(
			f"{abs(r[4]):.0f}", r[0], f"{r[6]:+.0f}" if r[6] is not None else "-")
		actions.append(_("Schedule staff breaks in the first 15 minutes after the {0} calls.").format(_(" and ").join(x[0] for x in dips[:2] if x[4] < 0)))
	rebound = max((r for r in rows if r[6] is not None), key=lambda r: r[6], default=None)
	if rebound and rebound[6] > 0:
		actions.append(_("Fire long-cooking dishes about 25 minutes before {0} ({1}) to meet the rebound.").format(rebound[0], rebound[1]))
	takeaway = [r[5] for r in rows if r[5] is not None]
	if takeaway and max(abs(x) for x in takeaway) < 25:
		actions.append(_("Takeaway and delivery barely move: keep the packing station staffed through prayer times."))
	notes = [_("Orders are counted when they are opened: 20 minutes before each adhan vs the 20 minutes after it, and 20-40 minutes after (rebound)."),
			 _("Prayer times: Umm al-Qura method for {0}, {1}.").format(round(lat, 4), round(lng, 4))]
	if default:
		notes.append(_("The outlet has no coordinates, so Riyadh is used. Set latitude and longitude in Settings."))
	if total < 200:
		notes.append(_("Only {0} orders in this period: choose a longer period for a reliable pattern.").format(total))
	return {
		"kpis": [{"label": _("Orders analysed"), "value": total, "type": "int"}],
		"finding": finding,
		"actions": actions,
		"actions_icon": "moon",
		"tables": [{
			"title": _("Change in orders around each prayer"),
			"sub": _("20 minutes after the adhan vs the 20 minutes before"),
			"columns": [_("Prayer"), _("Dine-in"), _("Takeaway & delivery"), _("Rebound after")],
			"types": ["text", "sbar", "sbar", "sbar"],
			"icons": {"0": "moon"},
			"rows": [[f"{r[0]} · {r[1]}", r[4], r[5], r[6]] for r in rows],
		}, {
			"title": _("Orders counted"), "sub": _("Dine-in orders opened in each 20-minute window"),
			"columns": [_("Prayer"), _("Avg adhan"), _("Before"), _("After"), _("20-40 min after")],
			"types": ["text", "text", "int", "int", "int"],
			"rows": [[r[0], r[1], win[(pid, 1)][0], win[(pid, 1)][1], win[(pid, 1)][2]] for r, (pid, _n) in zip(rows, st.PRAYERS, strict=True)],
		}],
		"note": _join(*notes),
	}


def _r_calendar(o, f, t):
	"""Next 120 days scored for demand: weekday rhythm from the last 8 weeks x Saudi calendar events."""
	today = getdate(nowdate())
	hist_from = add_days(today, -56)
	hist = {getdate(r.d): flt(r.net) for r in _sql(f"""select b.posting_date d, sum({BILL_NET}) net from `tabRPOS Bill` b
		where b.outlet=%(outlet)s and b.status='Paid' and b.posting_date between %(from)s and %(to)s group by b.posting_date""",
		{"outlet": o.name, "from": hist_from, "to": add_days(today, -1)})}
	# remove calendar effects from history so the weekday rhythm is not counted twice
	base = defaultdict(list)
	for d, v in hist.items():
		if v > 0:
			base[st.weekday_sun0(d)].append(v / st.calendar_factor(d))
	use_history = len(hist) >= 14 and all(base[w] for w in range(7))
	if use_history:
		wd_avg = [sum(base[w]) / len(base[w]) for w in range(7)]
		avg_day = sum(wd_avg) / 7
		wd_index = [x / avg_day for x in wd_avg]
	else:
		wd_index = list(st.FALLBACK_WEEKDAY_INDEX)
		avg_day = sum(hist.values()) / len(hist) if hist else 0
	horizon = 120
	days = [today + timedelta(days=i) for i in range(horizon)]
	index = {d: wd_index[st.weekday_sun0(d)] * st.calendar_factor(d) for d in days}
	# heatmap: one row per week, Sunday first
	first = today - timedelta(days=st.weekday_sun0(today))
	weeks = []
	w = first
	while w <= days[-1]:
		weeks.append(w)
		w += timedelta(days=7)
	events = st.calendar_events(today, horizon)
	ramadan_days = sum(1 for d in days if st.hijri(d)[1] == 9)
	major = next((e for e in events if e[1] != "Payday"), None)
	weekly = []
	for w in weeks:
		ds = [w + timedelta(days=i) for i in range(7) if w + timedelta(days=i) in index]
		best = max(ds, key=lambda d: index[d])
		weekly.append([w, sum(avg_day * index[d] for d in ds), f"{st.WEEKDAYS_SUN0[st.weekday_sun0(best)]} {st.fmt_date(best, year=False)}", len(ds)])
	return {
		"from_date": today, "to_date": days[-1],
		"kpis": [
			{"label": _("Average day, last 8 weeks (net)"), "value": avg_day, "type": "currency"},
			{"label": _("Busiest weekday"), "value": _(st.WEEKDAYS_SUN0[max(range(7), key=lambda i: wd_index[i])]), "type": "text"},
			{"label": _("Next major event"), "value": f"{_(major[1])} · {st.fmt_date(major[0])}" if major else "-", "type": "text"},
			{"label": _("Ramadan days ahead"), "value": ramadan_days, "type": "int"},
		],
		"heatmaps": [{
			"title": _("Demand index, next {0} days").format(horizon), "sub": _("Darker = busier · 1.00 = an average day"),
			"legend": _("Ramadan days"),
			"cols": [_(x) for x in st.WEEKDAYS_SUN0], "type": "float",
			"rows": [{"label": w.strftime("%d %b"), "cells": [
				{"v": index[w + timedelta(days=i)], "t": str((w + timedelta(days=i)).day), "o": 1 if st.hijri(w + timedelta(days=i))[1] == 9 else 0}
				if (w + timedelta(days=i)) in index else None
				for i in range(7)]} for w in weeks],
		}],
		"tables": [
			{"title": _("Events and what to do"), "columns": [_("Date"), _("Hijri"), _("Event"), _("Expected impact"), _("What to do")],
			 "types": ["date", "text", "text", "text", "text"],
			 "rows": [[d, st.hijri_label(d), _(name), _(impact), _(action)] for d, name, impact, action in events]},
			{"title": _("Forecast by week"), "columns": [_("Week starting"), _("Forecast net sales"), _("Busiest day"), _("Days")],
			 "types": ["date", "currency", "text", "int"], "rows": weekly},
		],
		"note": _join(
			_("Looks ahead from today; the period buttons do not apply."),
			_("Weekday rhythm from the last 8 weeks of sales.") if use_history else _("Not enough sales history yet, so a typical Riyadh weekday rhythm is used."),
			_("Event multipliers (payday +12%, Ramadan +18%, Eid al-Fitr +35%, Eid al-Adha +30%, Founding Day +20%, National Day +25%) are planning assumptions from Sufra RMS."),
			_("Hijri dates: {0}.").format(st.HIJRI_SOURCE),
		),
	}


def zatca_section(o, p):
	"""ZATCA e-invoice status of the bills' Sales Invoices, when the KSA compliance app is installed."""
	dt = "Sales Invoice Additional Fields"
	if not (frappe.db.table_exists(dt) and frappe.db.has_column(dt, "integration_status") and frappe.db.has_column(dt, "sales_invoice")):
		return None
	latest = "and a.is_latest=1" if frappe.db.has_column(dt, "is_latest") else ""
	join = f"from `tabRPOS Bill` b join `tab{dt}` a on a.sales_invoice=b.sales_invoice {latest} where {PAID}"
	by_status = _sql(f"select coalesce(nullif(a.integration_status, ''), 'Unknown') label, count(*) n {join} group by a.integration_status order by n desc", p)
	issues = _sql(f"""select b.sales_invoice, b.name bill, b.posting_date, b.payable_amount, a.integration_status
		{join} and coalesce(a.integration_status, '') not like 'Accepted%%' order by b.posting_date desc limit 200""", p)
	missing = cint(frappe.db.sql(f"""select count(*) from `tabRPOS Bill` b where {PAID} and ifnull(b.sales_invoice, '') != ''
		and not exists (select 1 from `tab{dt}` a where a.sales_invoice=b.sales_invoice)""", p)[0][0])
	n = sum(cint(r.n) for r in by_status)
	ok = sum(cint(r.n) for r in by_status if str(r.label).startswith("Accepted"))
	return {
		"kpis": [{"label": _("E-invoices reported"), "value": n, "type": "int", "sub": _("{0}% accepted").format(round(_pct(ok, n) or 0, 2)),
				  "tone": "up" if ok == n else "down"},
				 {"label": _("E-invoices needing action"), "value": len(issues) + missing, "type": "int"}],
		"tables": [
			{"title": _("ZATCA status"), "columns": [_("Status"), _("Invoices")], "types": ["text", "int"],
			 "rows": [[r.label, r.n] for r in by_status] + ([[_("Not sent to ZATCA"), missing]] if missing else [])},
			{"title": _("Invoices needing action"), "columns": [_("Invoice"), _("Bill"), _("Type"), _("Date"), _("Amount"), _("Status")],
			 "types": ["text", "text", "text", "date", "currency", "badge"],
			 "badges": {"Rejected": "bad"}, "badge_default": "warn",
			 "rows": [[r.sales_invoice, r.bill, _("Simplified"), r.posting_date, r.payable_amount, r.integration_status or _("Unknown")] for r in issues]},
		],
	}


def _r_nitaqat(o, f, t):
	"""Workforce cost & Saudization: monthly payroll, employer GOSI, expat levy and the Saudization ratio Qiwa counts."""
	people, rates = _workforce(o)
	head = len(people)
	counted = sum(1 for x in people if x["qiwa"])
	saudis = sum(1 for x in people if x["saudi"])
	gross = sum(x["gross"] for x in people)
	gosi = sum(x["gosi"] for x in people)
	levy = sum(x["levy"] for x in people)
	by_role = defaultdict(float)
	for x in people:
		by_role[x["role"] or _("Other")] += x["total"]
	no_wage = sum(1 for x in people if not x["has_wage"])
	finding = None
	if head and saudis > counted:
		finding = _("{0} of {1} Saudi staff are not documented in Qiwa, so Nitaqat counts only {2} of {3} people as Saudi.").format(
			saudis - counted, saudis, counted, head)
	return {
		"kpis": [
			{"label": _("Monthly gross payroll"), "value": gross, "type": "currency"},
			{"label": _("GOSI (employer)"), "value": gosi, "type": "currency",
			 "sub": _("{0}% Saudi · {1}% expat").format(round(rates["saudi"] * 100, 2), round(rates["expat"] * 100, 2))},
			{"label": _("Expat levy"), "value": levy, "type": "currency", "sub": _("{0} per worker (configurable)").format(_money(o, rates["levy"]))},
			{"label": _("Saudization Qiwa counts"), "value": _pct(counted, head), "type": "pct", "sub": f"{counted}/{head}"},
		],
		"finding": finding,
		"charts": [{"title": _("Cost by role"), "sub": _("Gross + GOSI + levy, per month"), "horizontal": 1,
					"rows": [{"label": k, "value": v} for k, v in sorted(by_role.items(), key=lambda x: -x[1])]}],
		"tables": [{
			"title": _("Staff"), "columns": [_("Name"), _("Role"), _("Saudi"), _("In Qiwa"), _("Gross"), _("GOSI"), _("Levy"), _("Total / month"), _("Wage from")],
			"types": ["text", "text", "text", "text", "currency", "currency", "currency", "currency", "text"],
			"rows": [[x["name"], x["role"], _("Yes") if x["saudi"] else _("No"), _("Yes") if x["qiwa"] else "-", x["gross"], x["gosi"], x["levy"], x["total"],
					  _("Salary Slip") if x["from_slip"] else _("Staff record") if x["has_wage"] else _("Missing")]
					 for x in sorted(people, key=lambda x: -x["total"])],
		}],
		"note": _join(
			_("A monthly view: the period buttons do not apply. Wages come from the latest submitted Salary Slip of the linked Employee, "
			  "otherwise from the wage on the Users screen. Only Saudis whose contract is documented in Qiwa count for Nitaqat."),
			_("{0} staff have no wage yet.").format(no_wage) if no_wage else "",
			_("GOSI rates, the levy and Nitaqat bands change: confirm the current official values in Settings."),
		),
	}


# =========================================================================== CONTROL
def _zscores(values):
	if len(values) < 2:
		return [0.0] * len(values)
	mean = sum(values) / len(values)
	sd = math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))
	return [(v - mean) / sd if sd else 0.0 for v in values]


RISK_WEIGHTS = (("void_amt", 22), ("disc_amt", 12), ("reprints", 8), ("cancels", 6))


def risk_scores(people):
	"""Loss-prevention score 0-100 per person, compared with peers in the same outlet and period.

	people: dicts with days worked and void_amt, disc_amt, reprints, cancels. Each signal is taken per
	working day and turned into a z-score against the others, so the score does not grow with the length
	of the period. 35 = average; void value weighs most, then discount value, paid-bill reprints, cancels."""
	score = [35.0] * len(people)
	for key, weight in RISK_WEIGHTS:
		for i, z in enumerate(_zscores([x[key] / max(x["days"], 1) for x in people])):
			score[i] += weight * z
	return [max(0, min(100, round(s))) for s in score]


def _r_loss(o, f, t):
	"""Voids, discounts, cancels and reprints by staff member, with a risk score against peers."""
	p = _p(o, f, t)
	ev = {r.staff: r for r in _sql("""select a.staff,
		sum(a.log_type='Item Void') voids, sum(case when a.log_type='Item Void' then a.amount else 0 end) void_amt,
		sum(a.log_type='Discount') discounts, sum(case when a.log_type='Discount' then a.amount else 0 end) disc_amt,
		sum(a.log_type='Order Cancel') cancels, sum(case when a.log_type='Order Cancel' then a.amount else 0 end) cancel_amt,
		sum(a.log_type='Bill Reprint') reprints
		from `tabRPOS Audit Log` a where a.outlet=%(outlet)s and date(a.creation) between %(from)s and %(to)s
		and ifnull(a.staff, '') != '' group by a.staff""", p)}
	worked = dict(frappe.db.sql(f"""select s, count(distinct d) from (
		select b.waiter s, b.posting_date d from `tabRPOS Bill` b where {PAID}
		union select b.settled_by s, b.posting_date d from `tabRPOS Bill` b where {PAID}) x
		where ifnull(s, '') != '' group by s""", p))
	# discounts are given when the bill is settled, so compare them with the sales each person settled
	sales = dict(frappe.db.sql(f"select b.settled_by, sum({BILL_NET}) from `tabRPOS Bill` b where {PAID} and ifnull(b.settled_by, '') != '' group by b.settled_by", p))
	ids = set(ev) | set(worked)
	info = {r.name: r for r in frappe.get_all("RPOS Staff", filters={"name": ["in", list(ids) or [""]]}, fields=["name", "staff_name", "role_type"])}
	people = []
	for s in ids:
		e = ev.get(s) or frappe._dict()
		people.append({"id": s, "name": info[s].staff_name if s in info else s, "role": _(info[s].role_type) if s in info else "",
					   "days": cint(worked.get(s)), "voids": cint(e.voids), "void_amt": flt(e.void_amt), "discounts": cint(e.discounts),
					   "disc_amt": flt(e.disc_amt), "cancels": cint(e.cancels), "cancel_amt": flt(e.cancel_amt),
					   "reprints": cint(e.reprints), "sales": flt(sales.get(s))})
	for x, score in zip(people, risk_scores(people), strict=True):
		x["score"] = score
	people.sort(key=lambda x: -x["score"])
	finding = None
	if people and people[0]["score"] >= 70:
		x = people[0]
		finding = _("{0} voided {1}, discounted {2} and reprinted {3} paid bills in {4} working days. Review those shifts.").format(
			x["name"], _money(o, x["void_amt"]), _money(o, x["disc_amt"]), x["reprints"], x["days"])
	return {
		"kpis": [
			{"label": _("Staff reviewed"), "value": len(people), "type": "int"},
			{"label": _("High risk (70+)"), "value": sum(1 for x in people if x["score"] >= 70), "type": "int"},
			{"label": _("Void value"), "value": sum(x["void_amt"] for x in people), "type": "currency"},
			{"label": _("Discount value"), "value": sum(x["disc_amt"] for x in people), "type": "currency"},
		],
		"finding": finding,
		"tables": [{
			"title": _("By staff member"), "sub": _("The score compares each person with peers in the same period"),
			"columns": [_("Staff"), _("Role"), _("Days worked"), _("Voids"), _("Void value"), _("Discounts"), _("Discount value"),
						_("Discount % of sales settled"), _("Cancelled orders"), _("Paid-bill reprints"), _("Risk score")],
			"types": ["text", "text", "int", "int", "currency", "int", "currency", "pct", "int", "int", "score"],
			"rows": [[x["name"], x["role"], x["days"], x["voids"], x["void_amt"], x["discounts"], x["disc_amt"], _pct(x["disc_amt"], x["sales"]),
					  x["cancels"], x["reprints"], x["score"]] for x in people],
		}],
		"note": _("The score compares each person with the others in this outlet over the same period: 35 is average. Void value per "
				  "working day weighs most, then discount value, paid-bill reprints and cancelled orders. A high score is a reason to look, not proof."),
	}


PRICE_COLORS = ["#a3241c", "#7d4f27", "#0e5a4a", "#2f4a86", "#d9961a", "#66716c", "#6a3d7a"]


def _r_prices(o, f, t):
	"""Purchase price index by material category (first month = 100)."""
	p = _p(o, f, t)
	rows = _sql("""select date_format(pu.order_date, '%%Y-%%m') m, pi.item, max(pi.item_name) name, max(pi.uom) uom,
		sum(pi.amount) amount, sum(pi.qty) qty
		from `tabRPOS Purchase` pu join `tabRPOS Purchase Item` pi on pi.parent=pu.name and pi.parenttype='RPOS Purchase'
		where pu.outlet=%(outlet)s and pu.status in ('Ordered', 'Partly Received', 'Received') and pu.order_date between %(from)s and %(to)s and pi.qty > 0
		group by date_format(pu.order_date, '%%Y-%%m'), pi.item""", p)
	items = {r.item for r in rows}
	cat = {r.item: r.category for r in frappe.get_all("RPOS Raw Material", filters={"item": ["in", list(items) or [""]]}, fields=["item", "category"])}
	for r in _sql("select name, item_group from `tabItem` where name in %(i)s", {"i": tuple(items) or ("",)}):
		cat.setdefault(r.name, r.item_group)
		cat[r.name] = cat[r.name] or r.item_group
	months = sorted({r.m for r in rows})
	series = defaultdict(dict)  # item -> month -> (rate, amount)
	meta = {}
	for r in rows:
		series[r.item][r.m] = (flt(r.amount) / flt(r.qty), flt(r.amount))
		meta[r.item] = r
	idx = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0]))  # category -> month -> [weighted index, weight]
	table = []
	for it, by_m in series.items():
		first = min(by_m)
		base_rate, base_amt = by_m[first]
		last = max(by_m)
		for m, (rate, _amt) in by_m.items():
			for c in (cat.get(it) or _("Other"), "__all"):
				idx[c][m][0] += rate / base_rate * 100 * base_amt
				idx[c][m][1] += base_amt
		table.append([meta[it].name, cat.get(it) or _("Other"), meta[it].uom, first, base_rate, by_m[last][0],
					  (by_m[last][0] / base_rate - 1) * 100 if last != first else None, sum(a for _r, a in by_m.values()), len(by_m)])
	table.sort(key=lambda r: -(r[6] or 0))

	def line(c):
		return [idx[c][m][0] / idx[c][m][1] if idx[c][m][1] else None for m in months]

	spend = defaultdict(float)
	for r in table:
		spend[r[1]] += r[7]
	top_cats = sorted(spend, key=lambda c: -spend[c])[:7]
	overall = line("__all") if months else []
	riser = next((r for r in table if r[6] is not None), None)
	return {
		"kpis": [
			{"label": _("Materials tracked"), "value": len(table), "type": "int"},
			{"label": _("Overall price change"), "value": overall[-1] - 100 if overall and overall[-1] else None, "type": "pct"},
			{"label": _("Biggest riser"), "value": f"{riser[0]} ({riser[6]:+.0f}%)" if riser else "-", "type": "text"},
			{"label": _("Months"), "value": len(months), "type": "int"},
		],
		"lines": [{"title": _("Price index by category (first month = 100)"), "labels": months, "type": "float",
				   "series": [{"name": _("All materials"), "values": overall, "color": "#1b2320", "width": 2.6}]
				   + [{"name": c, "values": line(c), "color": PRICE_COLORS[i % len(PRICE_COLORS)]} for i, c in enumerate(top_cats)]}] if len(months) > 1 else [],
		"tables": [{
			"title": _("Materials"),
			"columns": [_("Material"), _("Category"), _("Unit"), _("First month"), _("First rate"), _("Latest rate"), _("Change %"), _("Spend"), _("Months bought")],
			"types": ["text", "text", "text", "text", "currency", "currency", "pct", "currency", "int"],
			"rows": table,
		}],
		"note": _join(_("Each material's average purchase rate per month, compared with the first month it was bought in this period. "
						"Categories are weighted by spend."),
					  _("Choose a longer period (for example Custom, 6 months) to see a trend.") if len(months) < 3 else ""),
	}


def _r_waste(o, f, t):
	"""Food prepared and thrown away (voided after the kitchen got it) plus stock written off."""
	p = _p(o, f, t, wh=o.warehouse, none=_("No reason"), wtype=WASTE_ENTRY_TYPE)
	voided = _sql("""select coalesce(nullif(oi.void_reason, ''), %(none)s) reason, oi.item_code, max(oi.item_name) name,
		sum(oi.void_qty) qty, sum(oi.void_qty * oi.rate) amount
		from `tabRPOS Order` o join `tabRPOS Order Item` oi on oi.parent=o.name and oi.parenttype='RPOS Order'
		where o.outlet=%(outlet)s and o.posting_date between %(from)s and %(to)s and oi.void_qty > 0 and ifnull(oi.kot, '') != ''
		group by coalesce(nullif(oi.void_reason, ''), %(none)s), oi.item_code""", p)
	cancelled = _sql("""select oi.item_code, max(oi.item_name) name, sum(oi.qty) qty, sum(oi.qty * oi.rate) amount
		from `tabRPOS Order` o join `tabRPOS Order Item` oi on oi.parent=o.name and oi.parenttype='RPOS Order'
		where o.outlet=%(outlet)s and o.status='Cancelled' and o.posting_date between %(from)s and %(to)s
		and oi.qty > 0 and ifnull(oi.kot, '') != '' group by oi.item_code""", p)
	for r in cancelled:
		r.reason = _("Order cancelled")
	dishes = voided + cancelled
	costs = _unit_costs(r.item_code for r in dishes)
	for r in dishes:
		r.cost = flt(r.qty) * costs.get(r.item_code, 0)
	issued, lines = [], []
	if o.warehouse:
		# stock written off (spoiled, expired, ...), without the entries of voided dishes: those are counted above
		lines = _sql(f"""select se.name entry, se.remarks, sed.item_code, sed.item_name name, sed.stock_uom uom,
			sed.transfer_qty qty, sed.amount
			from `tabStock Entry` se join `tabStock Entry Detail` sed on sed.parent=se.name
			where se.docstatus=1 and se.stock_entry_type=%(wtype)s and sed.s_warehouse=%(wh)s
			and se.posting_date between %(from)s and %(to)s and {NOT_VOID_WASTE}""", p)
		agg = {}
		for r in lines:
			r.reason = waste_reason(r.remarks, p["none"])
			key = (r.item_code, r.reason)
			a = agg.setdefault(key, frappe._dict(name=r.name, uom=r.uom, reason=r.reason, qty=0, amount=0, entries=set()))
			a.qty += flt(r.qty)
			a.amount += flt(r.amount)
			a.entries.add(r.entry)
		issued = sorted(agg.values(), key=lambda r: -r.amount)[:300]
	by_reason = defaultdict(float)  # at food cost, so dishes and stock write-offs add up
	for r in dishes:
		by_reason[r.reason] += flt(r.cost)
	for r in lines:
		by_reason[r.reason] += flt(r.amount)
	food = sum(r.cost for r in dishes)
	written = sum(flt(r.amount) for r in issued)
	net = _net_sales(p)
	return {
		"kpis": [
			{"label": _("Dishes thrown away (menu value)"), "value": sum(flt(r.amount) for r in dishes), "type": "currency"},
			{"label": _("Their food cost"), "value": food, "type": "currency"},
			{"label": _("Stock written off"), "value": written, "type": "currency"},
			{"label": _("Waste as % of net sales"), "value": _pct(food + written, net), "type": "pct"},
		],
		"layout": "grid-2",
		"charts": [{"title": _("By reason"), "sub": _("food cost: voided dishes and stock written off"), "tone": "warn", "horizontal": 1,
					"rows": [{"label": k, "value": v} for k, v in sorted(by_reason.items(), key=lambda x: -x[1]) if v]}],
		"tables": [
			{"title": _("Dishes voided after the kitchen got them"), "columns": [_("Dish"), _("Reason"), _("Qty"), _("Menu value"), _("Food cost")],
			 "types": ["text", "text", "qty", "currency", "currency"],
			 "rows": [[r.name, r.reason, r.qty, r.amount, r.cost or None] for r in sorted(dishes, key=lambda r: -flt(r.amount))]},
			{"title": _("Stock written off"), "columns": [_("Material"), _("Reason"), _("Unit"), _("Qty"), _("Value"), _("Entries")],
			 "types": ["text", "text", "text", "float", "currency", "int"],
			 "rows": [[r.name, r.reason, r.uom, r.qty, r.amount, len(r.entries)] for r in issued]},
		],
		"note": _("Record spoiled or expired stock in ERPNext as a Stock Entry of type \"{0}\" from warehouse {1} so it shows here. "
				  "Other stock issues count as normal kitchen use (see Recipe vs actual usage).").format(WASTE_ENTRY_TYPE, o.warehouse or "-"),
	}


# =========================================================================== GROWTH
def _r_branches(o, f, t):
	"""Every outlet (same currency) on sales, growth, food cost, discounts, voids and ticket time."""
	cur = _currency(o)
	outlets = [x for x in frappe.get_all("RPOS Outlet", filters={"disabled": 0}, fields=["name", "outlet_name", "company", "warehouse"])
			   if frappe.get_cached_value("Company", x.company, "default_currency") == cur]
	names = tuple(x.name for x in outlets) or ("",)
	days = _days(f, t)
	q = """select b.outlet, count(*) bills, coalesce(sum(b.grand_total - b.tax_amount), 0) net, coalesce(sum(b.discount_amount), 0) disc
		from `tabRPOS Bill` b where b.outlet in %(o)s and b.status='Paid' and b.posting_date between %(from)s and %(to)s group by b.outlet"""
	now = {r.outlet: r for r in _sql(q, {"o": names, "from": f, "to": t})}
	prev = {r.outlet: r for r in _sql(q, {"o": names, "from": add_days(f, -days), "to": add_days(f, -1)})}
	voids = dict(frappe.db.sql("""select outlet, sum(amount) from `tabRPOS Audit Log` where outlet in %(o)s and log_type='Item Void'
		and date(creation) between %(from)s and %(to)s group by outlet""", {"o": names, "from": f, "to": t}))
	ticket = dict(frappe.db.sql("""select outlet, avg(timestampdiff(second, creation, ready_time)) / 60 from `tabRPOS KOT`
		where outlet in %(o)s and ready_time is not null and ready_time >= creation and date(creation) between %(from)s and %(to)s
		group by outlet""", {"o": names, "from": f, "to": t}))
	lines = _sql(f"""select b.outlet, i.item_code, sum(i.qty) qty {BILL_ITEMS}
		where b.outlet in %(o)s and b.status='Paid' and b.posting_date between %(from)s and %(to)s group by b.outlet, i.item_code""",
				 {"o": names, "from": f, "to": t})
	costs = _unit_costs(r.item_code for r in lines)
	food = defaultdict(float)
	for r in lines:
		food[r.outlet] += flt(r.qty) * costs.get(r.item_code, 0)
	# waste = food cost of dishes voided after the kitchen got them + Wastage stock entries from the outlet warehouse
	wasted = _sql("""select o.outlet, oi.item_code, sum(oi.void_qty) qty from `tabRPOS Order` o
		join `tabRPOS Order Item` oi on oi.parent=o.name and oi.parenttype='RPOS Order'
		where o.outlet in %(o)s and o.posting_date between %(from)s and %(to)s and oi.void_qty > 0 and ifnull(oi.kot, '') != ''
		group by o.outlet, oi.item_code""", {"o": names, "from": f, "to": t})
	wcost = _unit_costs(r.item_code for r in wasted)
	waste = defaultdict(float)
	for r in wasted:
		waste[r.outlet] += flt(r.qty) * wcost.get(r.item_code, 0)
	for oname, wh in ((x.name, x.warehouse) for x in outlets):
		if wh:
			waste[oname] += flt(frappe.db.sql("""select coalesce(sum(sed.amount), 0) from `tabStock Entry` se
				join `tabStock Entry Detail` sed on sed.parent=se.name where se.docstatus=1 and se.stock_entry_type=%s
				and sed.s_warehouse=%s and se.posting_date between %s and %s and {NOT_VOID_WASTE}""".format(NOT_VOID_WASTE=NOT_VOID_WASTE),
				(WASTE_ENTRY_TYPE, wh, f, t))[0][0])
	rows = []
	for x in outlets:
		n = now.get(x.name)
		net = flt(n.net) if n else 0
		pn = flt(prev[x.name].net) if x.name in prev else 0
		people, _rt = _workforce(frappe._dict(name=x.name), outlet_only=x.name != o.name)
		labor = sum(p["total"] for p in people) * days / 30
		fp, lp = _pct(food[x.name], net) if food[x.name] else None, _pct(labor, net) if labor else None
		rows.append([x.outlet_name, net, (net / pn - 1) * 100 if pn else None, cint(n.bills) if n else 0,
					 net / cint(n.bills) if n and cint(n.bills) else 0, fp, lp, (fp or 0) + (lp or 0) if fp is not None or lp is not None else None,
					 _pct(waste[x.name], net), _pct(voids.get(x.name), net), flt(ticket.get(x.name)) or None])
	rows.sort(key=lambda r: -r[1])
	insights = []
	grow = [r for r in rows if r[2] is not None]
	if len(grow) > 1:
		b = max(grow, key=lambda r: r[2])
		w = min(grow, key=lambda r: r[2])
		insights.append(_("{0} grew fastest ({1}%); {2} is at {3}% vs the previous {4} days.").format(
			b[0], f"{b[2]:+.1f}", w[0], f"{w[2]:+.1f}", days))
	return {
		"kpis": [
			{"label": _("Outlets"), "value": len(rows), "type": "int"},
			{"label": _("Total net sales"), "value": sum(r[1] for r in rows), "type": "currency"},
		],
		"insights": insights,
		"charts": [{"title": _("Net sales by outlet"), "rows": [{"label": r[0], "value": r[1]} for r in rows]}],
		"tables": [{
			"title": _("Outlets"),
			"columns": [_("Outlet"), _("Net sales"), _("Growth"), _("Bills"), _("Avg check"), _("Food"), _("Labor"), _("Prime"), _("Waste"),
						_("Voids"), _("Ticket time")],
			"types": ["text", "currency", "spct", "int", "currency", "pct", "pct", "pct", "pct", "pct", "mins"],
			"bad_above": {"7": 58},
			"rows": rows,
		}],
		"note": _("Growth compares with the {0} days before this period. Labor = monthly wages + GOSI + levy of each outlet's staff for "
				  "the period. Prime above 58% is flagged. Outlets in another currency are left out.").format(days),
	}


def _r_cohorts(o, f, t):
	"""How many named guests come back, by the month of their first visit."""
	walkin = {o.customer} | set(frappe.get_all("Customer", filters={"customer_name": ["like", "walk%in%"]}, pluck="name"))
	rows = _sql("""select b.customer, date_format(b.posting_date, '%%Y-%%m') m, count(*) n
		from `tabRPOS Bill` b join (
			select customer from `tabRPOS Bill` where outlet=%(outlet)s and status='Paid' and ifnull(customer, '') != ''
			group by customer having min(posting_date) between %(from)s and %(to)s
		) c on c.customer=b.customer
		where b.outlet=%(outlet)s and b.status='Paid' and b.posting_date <= %(to)s
		group by b.customer, date_format(b.posting_date, '%%Y-%%m')""", _p(o, f, t))
	visits = defaultdict(dict)
	for r in rows:
		if r.customer not in walkin:
			visits[r.customer][r.m] = cint(r.n)

	def mi(m):
		y, mo = m.split("-")
		return int(y) * 12 + int(mo) - 1

	last = mi(str(getdate(t))[:7])
	cohorts = defaultdict(list)
	for c, by_m in visits.items():
		cohorts[min(by_m)].append(c)
	span = min(12, max((last - mi(m) for m in cohorts), default=0) + 1)
	heat = []
	for m in sorted(cohorts):
		members = cohorts[m]
		cells = []
		for k in range(span):
			if mi(m) + k > last:
				cells.append(None)
				continue
			target = mi(m) + k
			active = sum(1 for c in members if any(mi(x) == target for x in visits[c]))
			cells.append({"v": active / len(members) * 100})
		heat.append({"label": f"{m} · {len(members)}", "cells": cells})
	guests = len(visits)
	returning = sum(1 for by_m in visits.values() if sum(by_m.values()) > 1)
	total_visits = sum(sum(by_m.values()) for by_m in visits.values())
	return {
		"kpis": [
			{"label": _("New named guests"), "value": guests, "type": "int"},
			{"label": _("Came back at least once"), "value": _pct(returning, guests), "type": "pct"},
			{"label": _("Visits per guest"), "value": total_visits / guests if guests else 0, "type": "float"},
		],
		"heatmaps": [{"title": _("Share of guests visiting, by month after their first visit"), "sub": _("Row = month of first visit · number of guests"),
					  "cols": [f"M{k}" for k in range(span)], "type": "pct", "min": 0, "max": 100, "rows": heat}] if heat else [],
		"note": _("Only bills with a named customer count (walk-in customers are left out). Guests whose first visit falls in this period "
				  "are followed up to the end of the period, so choose 6 months or more."),
	}


def _r_daily(o, f, t):
	"""Net sales by day with the weekly rhythm."""
	p = _p(o, f, t)
	by = {getdate(r.d): r for r in _sql(f"""select b.posting_date d, count(*) bills, sum({BILL_NET}) net from `tabRPOS Bill` b
		where {PAID} group by b.posting_date""", p)}
	days = list(st.daterange(getdate(f), getdate(t)))
	net = [flt(by[d].net) if d in by else 0.0 for d in days]
	wd = defaultdict(lambda: [0, 0.0, 0])
	for d, v in zip(days, net, strict=True):
		w = wd[st.weekday_sun0(d)]
		w[0] += 1
		w[1] += v
		w[2] += cint(by[d].bills) if d in by else 0
	avg = sum(net) / len(net) if net else 0
	wd_rows = [[_(st.WEEKDAYS_SUN0[i]), wd[i][0], wd[i][1] / wd[i][0], wd[i][2] / wd[i][0], (wd[i][1] / wd[i][0]) / avg if avg else None]
			   for i in range(7) if wd[i][0]]
	best = max(range(len(days)), key=lambda i: net[i]) if days else None
	moving = [sum(net[max(0, i - 6): i + 1]) / len(net[max(0, i - 6): i + 1]) for i in range(len(net))]
	return {
		"kpis": [
			{"label": _("Average day (net)"), "value": avg, "type": "currency"},
			{"label": _("Best day"), "value": f"{_(st.WEEKDAYS_SUN0[st.weekday_sun0(days[best])])} {st.fmt_date(days[best], year=False)}" if best is not None and net[best] else "-", "type": "text"},
			{"label": _("Busiest weekday"), "value": max(wd_rows, key=lambda r: r[2])[0] if wd_rows else "-", "type": "text"},
		],
		"columns": [{"title": _("Net sales by day"), "type": "currency", "colors": ["#0e5a4a"], "names": [_("Net sales")],
					 "rows": [{"label": str(d), "values": [v]} for d, v in zip(days, net, strict=True)]}],
		"lines": [{"title": _("7-day average"), "labels": [str(d) for d in days], "type": "currency",
				   "series": [{"name": _("7-day average"), "values": moving, "color": "#0e5a4a"}]}] if len(days) > 13 else [],
		"tables": [{
			"title": _("Weekly rhythm"), "columns": [_("Weekday"), _("Days"), _("Avg net sales"), _("Avg bills"), _("Index (1.00 = average day)")],
			"types": ["text", "int", "currency", "float", "float"], "rows": wd_rows,
		}],
	}
