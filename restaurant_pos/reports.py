"""Reports shown inside the POS portal (no ERPNext desk needed).

Every report is one or a few aggregate SQL queries on indexed columns (outlet, status, posting_date),
so they stay fast with years of bills. All amounts are in the company currency.

The analytics reports designed in Sufra RMS (menu engineering, prayer-time rhythm, RevPASH, ...) live in
restaurant_pos/insights.py and are registered here next to the original POS reports.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, nowdate

from restaurant_pos import crm_reports, erpnext_reports as erp, finance_reports, ops2_reports, inventory_reports, insights, pnl, procurement_reports, recipes, reports_ops as ops
from restaurant_pos.ksa import vat_return, zakat
from restaurant_pos.channels import settlement
from restaurant_pos.api import ADMIN, MANAGER, _outlet, _staff

# Departments, shown as tabs on the report screen in this order
GROUPS = {
	"sales": "Sales",
	"billing": "Bills & payments",
	"online": "Online & delivery",
	"kitchen": "Kitchen & staff",
	"inventory": "Inventory & purchasing",
	"accounting": "Accounting & tax",
	"audit": "Audit & control",
	"customers": "Customers & outlets",
}
REPORTS = {
	# key: (title, allowed roles, department, period hint)
	"sales": ("Sales summary", MANAGER, "sales", None),
	"daily": ("Daily sales rhythm", MANAGER, "sales", "Best with 30 days or more"),
	"items": ("Item sales", MANAGER, "sales", None),
	"item_time": ("Item sales by hour & day", MANAGER, "sales", None),
	"addons": ("Add-ons & variants", MANAGER, "sales", None),
	"dayparts": ("Dayparts", MANAGER, "sales", None),
	"growth": ("Growth vs earlier period", MANAGER, "sales", None),
	"floors": ("Floors & tables", MANAGER, "sales", None),
	"revpash": ("Revenue per seat-hour", MANAGER, "sales", None),
	"calendar": ("Saudi demand calendar", MANAGER, "sales", "Looks 120 days ahead"),
	"bills": ("Bill register", MANAGER, "billing", None),
	"discounts": ("Discounts", MANAGER, "billing", None),
	"complimentary": ("Complimentary bills", MANAGER, "billing", None),
	"credit": ("Credit & due payments", MANAGER, "billing", None),
	"tips": ("Tips", MANAGER, "billing", None),
	"cancels": ("Cancellations & voids", MANAGER, "billing", None),
	"after_print": ("Changes after pre-bill & reprints", MANAGER, "billing", None),
	"online": ("Online orders", MANAGER, "online", None),
	"delivery": ("Delivery & takeaway profit", ADMIN, "online", None),
	"deliveries": ("Deliveries: riders, time, failures", MANAGER, "online", None),
	"reservations": ("Reservations: no-shows, conversion, waitlist", MANAGER, "sales", None),
	"checklists": ("Checklist completion", MANAGER, "kitchen", None),
	"attendance": ("Attendance, lateness & roster", MANAGER, "kitchen", None),
	"maintenance": ("Maintenance & incidents", MANAGER, "kitchen", None),
	"outlet_rollup": ("Outlets by brand, region & zone", ADMIN, "sales", "Group outlets in Masters > Brands, regions & zones"),
	"transfers": ("Stock transfers & central kitchen", MANAGER, "inventory", None),
	"master_changes": ("Master-data change history", ADMIN, "audit", None),
	"platform_reconciliation": ("Platform commission check", ADMIN, "online", "Import statements in Masters > Month-end"),
	"tickets": ("Kitchen ticket times", MANAGER, "kitchen", None),
	"staff": ("Staff performance", MANAGER, "kitchen", None),
	"shifts": ("Shifts and cash variance", MANAGER, "kitchen", None),
	"labor": ("Sales per labor hour", MANAGER, "kitchen", "Best with 30 days or more"),
	"prayer": ("Prayer-time rhythm", MANAGER, "kitchen", "Best with 30 days or more"),
	"nitaqat": ("Workforce cost & Saudization", ADMIN, "kitchen", None),
	"stock": ("Stock opening & closing", ADMIN, "inventory", None),
	"waste": ("Waste & write-offs", MANAGER, "inventory", None),
	"counts": ("Stock counts & variance", MANAGER, "inventory", None),
	"expiry": ("Lots & expiry", MANAGER, "inventory", "Shows today's stock, whatever the period"),
	"receiving": ("Receiving quality checks", MANAGER, "inventory", None),
	"staff_meals": ("Staff meals & complimentary food", MANAGER, "inventory", None),
	"variance": ("Recipe vs actual usage", ADMIN, "inventory", None),
	"purchases": ("Purchases & requests", ADMIN, "inventory", None),
	"suppliers": ("Supplier balances", ADMIN, "inventory", None),
	"supplier_statement": ("Supplier statement of account", MANAGER, "inventory", None),
	"supplier_performance": ("Supplier performance", MANAGER, "inventory", "Best with 90 days or more"),
	"purchase_budget": ("Purchase budgets & approvals", MANAGER, "inventory", None),
	"supplier_invoices": ("Supplier invoices & matching", MANAGER, "inventory", None),
	"open_orders": ("Pending orders & purchase trend", MANAGER, "inventory", "Pending orders are today's, whatever the period"),
	"prices": ("Supplier price index", ADMIN, "inventory", "Best with 90 days or more"),
	"pnl": ("Profit & loss", ADMIN, "accounting", None),
	"budget_actual": ("Budget vs actual", MANAGER, "accounting", "Whole months"),
	"petty_cash": ("Petty cash & cash movements", MANAGER, "accounting", None),
	"bank_rec": ("Bank reconciliation", ADMIN, "accounting", None),
	"day_close": ("Day-end close & head-office summary", MANAGER, "audit", None),
	"vat": ("VAT & ZATCA", ADMIN, "accounting", None),
	"vat_return": ("VAT return (ZATCA form)", ADMIN, "accounting", "One VAT period: a month or a quarter"),
	"zakat": ("Zakat", ADMIN, "accounting", "The company's financial year"),
	"prime": ("Prime cost trend", ADMIN, "accounting", None),
	"menu_eng": ("Menu engineering", ADMIN, "accounting", "Best with 30 days or more"),
	"recipe_cost": ("Recipe cost & profit per dish", ADMIN, "accounting", None),
	"control": ("Voids & discounts", MANAGER, "audit", None),
	"loss": ("Loss prevention", MANAGER, "audit", None),
	"customers": ("Customer spend", MANAGER, "customers", None),
	"cohorts": ("Guest retention", MANAGER, "customers", "Best with 90 days or more"),
	"guest_value": ("Guest value & churn risk", MANAGER, "customers", "Uses every visit up to the end of the period"),
	"feedback": ("Feedback & complaints", MANAGER, "customers", None),
	"coupons": ("Coupons & campaigns", MANAGER, "customers", None),
	"outlet_items": ("Dishes by outlet", ADMIN, "customers", None),
	"branches": ("Outlet league table", ADMIN, "customers", None),
}
# Description, data sources and "new" flag shown on the report screen (texts from the Sufra RMS design)
META = {
	"sales": ("Net sales, bills, guests, discounts and tax, by day, hour, order type and payment method.", ["RPOS Bill", "RPOS Bill Payment"], 0),
	"items": ("What sold, by dish and category.", ["RPOS Bill Item"], 0),
	"floors": ("Dine-in sales by floor and table, with sitting time.", ["RPOS Bill", "RPOS Order", "RPOS Table"], 0),
	"revpash": ("Which floor and hour earns the most per seat: family floor vs rooftop vs main hall.", ["RPOS Bill", "RPOS Order (guests)", "RPOS Table"], 1),
	"tickets": ("Average minutes from order to pass, by station and hour.", ["RPOS KOT"], 0),
	"labor": ("Where the roster is heavy or thin against demand.", ["Employee Checkin", "RPOS Bill"], 0),
	"staff": ("Sales per waiter and cashier, with their voids and discounts.", ["RPOS Bill", "RPOS Audit Log"], 0),
	"shifts": ("Every shift with expected vs counted per payment method, the variance per cashier and who approved it.",
			   ["RPOS Shift", "RPOS Shift Payment"], 1),
	"pnl": ("Revenue, cost of sales, gross profit, operating expenses and net profit, for one outlet or the whole restaurant.",
			["RPOS Bill", "BOM / Stock Ledger / RPOS Purchase", "RPOS Staff", "RPOS Delivery Platform", "GL Entry"], 1),
	"menu_eng": ("Popularity vs contribution margin for every dish, with what to do about each.", ["RPOS Bill Item", "BOM", "Item"], 0),
	"recipe_cost": ("How much of each raw material goes into every dish, what it costs, and the profit and margin each plate makes.",
					["BOM (recipe)", "RPOS Raw Material", "Bin / RPOS Purchase", "RPOS Bill Item"], 1),
	"variance": ("Where stock disappears beyond what recipes explain.", ["Stock Ledger Entry", "Stock Reconciliation", "BOM"], 0),
	"delivery": ("Where every delivery riyal goes, platform by platform.", ["RPOS Bill (Delivery)", "RPOS Delivery Platform", "BOM"], 0),
	"platform_reconciliation": ("Commission each platform charged against your agreed terms, statement by statement, and delivered orders not paid out yet.",
								["RPOS Platform Settlement", "RPOS Order", "RPOS Delivery Platform"], 1),
	"prime": ("Food plus labor as a share of sales, day by day.", ["RPOS Bill Item", "BOM", "Salary Slip", "RPOS Staff"], 0),
	"prayer": ("How orders dip and surge around each adhan, so breaks and prep land at the right time.", ["RPOS Order (creation)", "Umm al-Qura prayer times"], 1),
	"calendar": ("The next 120 days scored for demand: Ramadan, Eid, paydays, holidays.", ["Hijri calendar", "Sales history model"], 1),
	"vat": ("Output and input VAT for the period and the state of every e-invoice.", ["RPOS Bill Tax", "RPOS Purchase", "Sales Invoice Additional Fields"], 0),
	"vat_return": ("Boxes 1-16 of ZATCA's VAT return from the posted invoices, credit notes and journal entries, tied to the VAT ledger accounts.",
				   ["Sales Invoice", "Purchase Invoice", "Journal Entry", "GL Entry"], 1),
	"zakat": ("Zakat base and Zakat due for the annual Zakat return: sources of funds, adjusted net profit and deductible assets.",
			  ["GL Entry", "Account"], 1),
	"nitaqat": ("Payroll, GOSI and expat levy, with the Saudization ratio Qiwa will count.", ["RPOS Staff", "Salary Slip", "RPOS Settings (GOSI rates)"], 1),
	"control": ("Voids, discounts, cancels and reprints, event by event.", ["RPOS Audit Log"], 0),
	"loss": ("Voids, discounts, reprints and cancels by staff member, with a risk score.", ["RPOS Audit Log", "RPOS Bill"], 1),
	"waste": ("Logged waste by reason and the dishes that drive it.", ["RPOS Order Item (voided)", "Stock Entry (Wastage)"], 0),
	"counts": ("Every stock count with its shortage and excess at cost, who counted and who approved, and the materials that go missing.",
			   ["RPOS Stock Count", "Stock Reconciliation"], 1),
	"expiry": ("Lots on the shelf with their expiry date, what is left of each and its value; expired stock written off.",
			   ["RPOS Stock Lot", "Bin", "Stock Entry (Wastage)"], 1),
	"receiving": ("Deliveries checked on arrival: accepted, rejected and why, temperature, by supplier.", ["RPOS Receiving Check"], 1),
	"staff_meals": ("Food taken out of stock for staff meals or given away outside a bill, at cost.", ["Stock Entry"], 1),
	"purchases": ("Purchase orders, receiving and material requests.", ["RPOS Purchase", "RPOS Material Request"], 0),
	"supplier_performance": ("Each supplier's on-time deliveries, fill rate, quality checks passed, invoices matched and a score.",
							 ["RPOS Purchase", "RPOS Receiving Check", "RPOS Supplier Invoice"], 1),
	"purchase_budget": ("Month budgets against what was ordered, budget overrides and orders placed with price alerts.",
						["RPOS Purchase Budget", "RPOS Purchase", "RPOS Audit Log"], 1),
	"supplier_invoices": ("Supplier invoices matched against the order and the delivery, what was over-billed and who approved it.",
						  ["RPOS Supplier Invoice", "Purchase Invoice"], 1),
	"open_orders": ("Purchase orders still to be delivered, the overdue ones, requests not ordered yet, and spend per week or month by category.",
					["RPOS Purchase", "RPOS Material Request"], 1),
	"outlet_rollup": ("Every outlet's sales, bills, discounts, voids, purchases and transfers, summed by brand, region or zone.",
					  ["RPOS Bill", "RPOS Purchase", "RPOS Stock Transfer"], 1),
	"transfers": ("Inter-outlet and central-kitchen transfers: routes, value moved, in transit, short and damaged stock.", ["RPOS Stock Transfer"], 1),
	"master_changes": ("Who changed which master record (menu, prices, outlets, staff, settings, suppliers, rules), field by field.", ["RPOS Audit Log"], 1),
	"checklists": ("Opening, closing, cleaning, hygiene and food-safety checklists: completion, late and missed runs, failed tasks and readings out of range.",
				   ["RPOS Checklist Run"], 1),
	"attendance": ("Hours worked against the roster, late arrivals, early leaving, absences, overtime and leave, per staff member.",
				   ["RPOS Attendance", "RPOS Roster Shift", "RPOS Leave Request"], 1),
	"maintenance": ("Equipment breakdowns, hours to fix, repair cost, planned service due, and incidents by type and severity with their close-out.",
					["RPOS Maintenance Log", "RPOS Equipment", "RPOS Incident"], 1),
	"reservations": ("Bookings by channel and weekday: conversion, no-shows and cancellations, spend, deposits held, refunded and kept, and the waitlist's quoted against real wait.",
					 ["RPOS Reservation", "RPOS Waitlist", "RPOS Bill"], 1),
	"deliveries": ("Own deliveries: minutes order to door, on time, failed and returned, rider workload and cash, zones, complaints.",
				   ["RPOS Delivery Assignment", "RPOS Feedback"], 1),
	"budget_actual": ("Each month's budget for sales, food cost, labour, other expenses and petty cash against the actual figures.",
					  ["RPOS Outlet Budget", "Profit & loss"], 1),
	"petty_cash": ("Expenses paid from the drawer, pay-ins, pay-outs and bank deposits, with who recorded and approved them.",
				   ["RPOS Cash Movement", "Journal Entry"], 1),
	"bank_rec": ("Bank statement lines matched to deposits, card settlements, payouts and payments; the unmatched queue and card fees.",
				 ["RPOS Bank Line", "GL Entry"], 1),
	"day_close": ("Every day-end close with its exceptions and overrides, trading days not closed, and the head-office summary of all outlets.",
				  ["RPOS Day Close", "RPOS Bill", "RPOS Shift"], 1),
	"prices": ("Purchase price inflation by category over the period.", ["RPOS Purchase Item", "RPOS Raw Material"], 0),
	"daily": ("Net sales by day with the weekly rhythm.", ["RPOS Bill"], 0),
	"bills": ("Every paid bill with time, table or channel, customer, waiter, cashier, amounts, payment, print count and invoice.",
			  ["RPOS Bill", "RPOS Bill Payment"], 1),
	"online": ("Delivery-app orders by platform: received, rejected, cancelled, minutes to accept and to ready, reasons and top dishes.",
			   ["RPOS Order (channel)", "RPOS KOT", "RPOS Order Item"], 1),
	"cancels": ("Cancelled orders and voided items with value lost, reason, who did it and who approved.",
				["RPOS Order", "RPOS Order Item", "RPOS Audit Log"], 1),
	"discounts": ("Every discounted bill with reason and approver, by reason and by person.", ["RPOS Bill"], 1),
	"complimentary": ("Bills given away (fully discounted or with a complimentary reason).", ["RPOS Bill"], 1),
	"credit": ("Bills paid on credit, collected since and still due, by customer.", ["RPOS Bill Payment (credit)", "Sales Invoice"], 1),
	"after_print": ("Orders changed after the pre-bill was printed, and bills or kitchen tickets printed more than once.",
					["RPOS Audit Log", "RPOS Bill (print count)"], 1),
	"tips": ("Tips by day, waiter, cashier and payment method.", ["RPOS Bill"], 1),
	"item_time": ("Each dish across the hours of the day, the weekdays or the days of the period.", ["RPOS Bill Item"], 1),
	"addons": ("Which add-ons and portions sell, their revenue and the dishes they go with.", ["RPOS Order Item (modifiers, variant)"], 1),
	"dayparts": ("Breakfast, lunch, dinner and late night (iftar, night and suhoor on Ramadan days).", ["RPOS Bill", "Hijri calendar"], 1),
	"growth": ("This period against the previous one or last year: totals, by day, order type and category.", ["RPOS Bill", "RPOS Bill Item"], 1),
	"customers": ("Named customers: visits, spend, first and last visit, new or returning.", ["RPOS Bill", "Customer"], 1),
	"outlet_items": ("Every dish's quantity or sales in every outlet side by side.", ["RPOS Bill Item"], 1),
	"stock": ("Opening stock, stock in and out, closing stock and what moved it, for the outlet's warehouse.",
			  ["Stock Ledger Entry", "Stock Entry"], 1),
	"suppliers": ("Per supplier: received in the POS, invoiced, paid, owed and overdue.",
				  ["RPOS Purchase", "Purchase Invoice", "Payment Entry"], 1),
	"supplier_statement": ("One supplier's statement: opening balance, every invoice, debit note and payment with a running balance, "
						   "closing balance and open invoices.", ["GL Entry", "Purchase Invoice", "Payment Entry"], 1),
	"cohorts": ("How many named guests come back, by the month they first came.", ["RPOS Bill", "Customer"], 0),
	"guest_value": ("Every named guest's segment (VIP, loyal, regular, new, at risk, lapsed), yearly value and lifetime value.",
					["RPOS Bill", "Customer"], 1),
	"feedback": ("Ratings from receipts and staff, complaints, how fast they were resolved and the vouchers given.",
				 ["RPOS Feedback"], 1),
	"coupons": ("Coupon and voucher use, the discount they cost and the sales they brought; campaign sends and redemptions.",
				["RPOS Bill", "RPOS Coupon", "RPOS Campaign Send"], 1),
	"branches": ("Every outlet on sales, growth, prime cost, waste and ticket time.", ["RPOS Bill", "RPOS KOT", "RPOS Staff", "BOM"], 0),
}
MAX_DAYS = 400
# Reports with their own filters: key -> fn(outlet) returning [{key, label, default, options: [[value, label]]}].
# The report function then gets a 4th argument {filter key: chosen value}.
FILTERS = {
	"pnl": pnl.filters,
	"recipe_cost": recipes.filters,
	"sales": ops.with_filters(),
	"items": ops.with_filters(),
	"bills": ops.with_filters(ops.ORDER_TYPE_FILTER),
	"online": ops.with_filters(),
	"cancels": ops.with_filters(),
	"discounts": ops.with_filters(),
	"complimentary": ops.with_filters(),
	"credit": ops.with_filters(),
	"after_print": ops.with_filters(),
	"tips": ops.with_filters(),
	"item_time": ops.with_filters(ops.VIEW_FILTER, ops.MEASURE_FILTER),
	"addons": ops.with_filters(),
	"dayparts": ops.with_filters(),
	"growth": ops.with_filters(ops.COMPARE_FILTER),
	"customers": ops.with_filters(),
	"guest_value": ops.with_filters(),
	"feedback": ops.with_filters(),
	"coupons": ops.with_filters(),
	"counts": ops.with_filters(),
	"receiving": ops.with_filters(),
	"staff_meals": ops.with_filters(),
	"supplier_performance": ops.with_filters(),
	"purchase_budget": ops.with_filters(),
	"supplier_invoices": ops.with_filters(),
	"open_orders": ops.with_filters(),
	"budget_actual": ops.with_filters(),
	"deliveries": ops.with_filters(),
	"reservations": ops.with_filters(),
	"checklists": ops.with_filters(),
	"outlet_rollup": ops.with_filters({"key": "level", "label": "Group by", "default": "region",
									   "options": [["brand", "Brand"], ["region", "Region"], ["area_zone", "Zone"], ["outlet", "Outlet"]]}),
	"transfers": ops.with_filters(),
	"attendance": ops.with_filters(),
	"maintenance": ops.with_filters(),
	"petty_cash": ops.with_filters(),
	"bank_rec": ops.with_filters(),
	"day_close": ops.with_filters(),
	"outlet_items": lambda o: [dict(ops.MEASURE_FILTER, label=_(ops.MEASURE_FILTER["label"]),
									 options=[[v, _(lab)] for v, lab in ops.MEASURE_FILTER["options"]])],
	"stock": ops.with_filters(),
	"suppliers": ops.with_filters(),
	"supplier_statement": ops.supplier_filter,
	"zakat": zakat.filters,
}


def _period(from_date, to_date):
	to_date = getdate(to_date or nowdate())
	from_date = getdate(from_date or to_date)
	if from_date > to_date:
		from_date, to_date = to_date, from_date
	if (to_date - from_date).days > MAX_DAYS:
		frappe.throw(_("Choose a period of at most {0} days").format(MAX_DAYS))
	return from_date, to_date


def _paid(o, f, t):
	return {"outlet": o, "from": f, "to": t}


BILLS = "from `tabRPOS Bill` b where b.outlet=%(outlet)s and b.status='Paid' and b.posting_date between %(from)s and %(to)s"
BILLS_IN = BILLS.replace("b.outlet=%(outlet)s", "b.outlet in %(outlets)s")


@frappe.whitelist()
def report_list(all_erp=0):
	"""Every report this user may open: the POS reports first, then ERPNext's own accounting, selling,
	buying and stock reports (Admins only), grouped into the departments of the report screen.

	Of ERPNext's reports only those that actually run for this company and have something to show are
	listed, unless `all_erp` asks for the rest too (see erpnext_reports.available). `scan` says how many
	are still to be tried, so the screen can ask again until the list is complete.
	"""
	me = _staff(None, MANAGER)
	order = list(GROUPS)
	allowed = sorted(((k, v) for k, v in REPORTS.items() if me.role_type in v[1]), key=lambda kv: order.index(kv[1][2]))
	o = _outlet() if any(k in FILTERS for k, _v in allowed) else None
	out = [
		{"key": k, "title": _(v[0]), "group": v[2], "group_title": _(GROUPS[v[2]]), "hint": _(v[3]) if v[3] else None,
		 "desc": _(META[k][0]), "src": META[k][1], "is_new": META[k][2], "filters": FILTERS[k](o) if k in FILTERS else None}
		for k, v in allowed
	]
	scan = None
	if me.role_type in ADMIN:
		try:
			if cint(all_erp):
				erp_entries = erp.catalog()
				pending, total = 0, len(erp_entries)
			else:
				erp_entries, pending, total = erp.available(o or _outlet())
			out += [dict(r, hint=None, is_new=0, filters=None, source="erpnext") for r in erp_entries]
			scan = {"pending": pending, "total": total, "shown": len(erp_entries), "all": cint(all_erp)}
		except Exception:
			frappe.log_error(title="Restaurant POS: standard report list")
	return {"reports": out, "scan": scan}


def _report_fn(report):
	return (globals().get(f"_r_{report}") or getattr(ops, f"_r_{report}", None) or getattr(pnl, f"_r_{report}", None)
			or getattr(vat_return, f"_r_{report}", None) or getattr(zakat, f"_r_{report}", None)
			or getattr(recipes, f"_r_{report}", None) or getattr(settlement, f"_r_{report}", None)
			or getattr(crm_reports, f"_r_{report}", None) or getattr(inventory_reports, f"_r_{report}", None)
			or getattr(procurement_reports, f"_r_{report}", None) or getattr(finance_reports, f"_r_{report}", None)
			or getattr(ops2_reports, f"_r_{report}", None)
			or getattr(insights, f"_r_{report}"))


def _clean_filters(spec, raw):
	"""Chosen filter values, each checked against its options (an unknown value falls back to the default)."""
	raw = frappe.parse_json(raw) if isinstance(raw, str) and raw else raw or {}
	if not isinstance(raw, dict):
		raw = {}
	chosen = {}
	for fl in spec:
		val = raw.get(fl["key"])
		val = "" if val is None else str(val)
		chosen[fl["key"]] = val if val in {str(v) for v, _l in fl["options"]} else fl["default"]
	return chosen


@frappe.whitelist()
def get_report(report, from_date=None, to_date=None, filters=None):
	if erp.is_erp(report):
		return _erp_report(report, from_date, to_date)
	if report not in REPORTS:
		frappe.throw(_("Unknown report"))
	_staff(None, REPORTS[report][1])
	o = _outlet()
	f, t = _period(from_date, to_date)
	out = {"report": report, "title": _(REPORTS[report][0]), "from_date": f, "to_date": t,
		   "currency": frappe.get_cached_value("Company", o.company, "default_currency"), "outlet": o.outlet_name}
	args = [o, f, t]
	if report in FILTERS:
		spec = FILTERS[report](o)
		chosen = _clean_filters(spec, filters)
		args.append(chosen)
		out["filters"] = chosen
		out["filter_text"] = " · ".join(
			f"{fl['label']}: {next(lab for v, lab in fl['options'] if str(v) == chosen[fl['key']])}" for fl in spec)
	out.update(_report_fn(report)(*args))  # a report may set its own from/to (the calendar looks ahead)
	return out


def _erp_report(report, from_date, to_date):
	"""One of ERPNext's own reports, run with the period chosen in the POS."""
	_staff(None, ADMIN)
	o = _outlet()
	f, t = _period(from_date, to_date)
	entry = erp._entry(report)
	out = {"report": report, "title": entry["title"], "from_date": f, "to_date": t,
		   "currency": frappe.get_cached_value("Company", o.company, "default_currency"), "outlet": o.outlet_name}
	out.update(erp.run(report, o, f, t))
	return out


def _sql(q, p):
	return frappe.db.sql(q, p, as_dict=True)


# --------------------------------------------------------------------------- sales
def _r_sales(o, f, t, fv=None):
	p = dict(_paid(o.name, f, t), outlets=ops._outlets(o, fv))
	tot = _sql(f"""select count(*) bills, coalesce(sum(b.net_total),0) gross, coalesce(sum(b.discount_amount),0) discount,
		coalesce(sum(b.tax_amount),0) tax, coalesce(sum(b.payable_amount),0) sales, coalesce(sum(b.tip_amount),0) tips {BILLS_IN}""", p)[0]
	guests = frappe.db.sql(f"""select coalesce(sum(o.guests),0) from `tabRPOS Order` o
		where o.name in (select distinct b.`order` {BILLS_IN})""", p)[0][0]
	days = (t - f).days + 1
	prev = dict(_paid(o.name, add_days(f, -days), add_days(f, -1)), outlets=p["outlets"])
	prev_sales = frappe.db.sql(f"select coalesce(sum(b.payable_amount),0) {BILLS_IN}", prev)[0][0]
	by_day = _sql(f"select b.posting_date d, count(*) bills, sum(b.payable_amount) sales {BILLS_IN} group by b.posting_date order by b.posting_date", p)
	by_hour = _sql(f"select hour(b.posting_time) h, count(*) bills, sum(b.payable_amount) sales {BILLS_IN} group by hour(b.posting_time) order by h", p)
	by_type = _sql(f"select b.order_type label, count(*) bills, sum(b.payable_amount) sales {BILLS_IN} group by b.order_type order by sales desc", p)
	by_pay = _sql("""select pm.mode_of_payment label, count(distinct b.name) bills, sum(pm.amount) sales
		from `tabRPOS Bill` b join `tabRPOS Bill Payment` pm on pm.parent=b.name and pm.parenttype='RPOS Bill'
		where b.outlet in %(outlets)s and b.status='Paid' and b.posting_date between %(from)s and %(to)s
		group by pm.mode_of_payment order by sales desc""", p)
	bills = cint(tot.bills)
	return {
		"kpis": [
			{"label": _("Net sales"), "value": tot.sales, "type": "currency",
			 "delta": (flt(tot.sales) - flt(prev_sales)) / flt(prev_sales) * 100 if flt(prev_sales) else None},
			{"label": _("Bills"), "value": bills, "type": "int"},
			{"label": _("Average bill"), "value": flt(tot.sales) / bills if bills else 0, "type": "currency"},
			{"label": _("Guests"), "value": cint(guests), "type": "int"},
			{"label": _("Discounts"), "value": tot.discount, "type": "currency"},
			{"label": _("Tax collected"), "value": tot.tax, "type": "currency"},
		],
		"charts": [
			{"title": _("Sales by day"), "rows": [{"label": str(r.d), "value": flt(r.sales)} for r in by_day]},
			{"title": _("Sales by hour"), "rows": [{"label": f"{cint(r.h):02d}:00", "value": flt(r.sales)} for r in by_hour]},
		],
		"tables": [
			{"title": _("By order type"), "columns": [_("Type"), _("Bills"), _("Sales")], "types": ["text", "int", "currency"],
			 "rows": [[r.label, r.bills, r.sales] for r in by_type]},
			{"title": _("By payment method"), "columns": [_("Method"), _("Bills"), _("Amount")], "types": ["text", "int", "currency"],
			 "rows": [[r.label, r.bills, r.sales] for r in by_pay]},
		],
	}


# --------------------------------------------------------------------------- items
def _r_items(o, f, t, fv=None):
	p = dict(_paid(o.name, f, t), outlets=ops._outlets(o, fv))
	join = """from `tabRPOS Bill` b join `tabRPOS Bill Item` i on i.parent=b.name and i.parenttype='RPOS Bill'
		where b.outlet in %(outlets)s and b.status='Paid' and b.posting_date between %(from)s and %(to)s"""
	items = _sql(f"""select coalesce(i.menu_item, i.item_code) code, max(i.item_name) name, max(i.category) category,
		sum(i.qty) qty, sum(i.amount) amount {join} group by coalesce(i.menu_item, i.item_code) order by amount desc limit 200""", p)
	cats = _sql(f"select coalesce(i.category, %(none)s) label, sum(i.qty) qty, sum(i.amount) amount {join} group by i.category order by amount desc",
				dict(p, none=_("Other")))
	total = sum(flt(r.amount) for r in items) or 1
	return {
		"kpis": [
			{"label": _("Items sold"), "value": sum(flt(r.qty) for r in items), "type": "float"},
			{"label": _("Dishes on the menu sold"), "value": len(items), "type": "int"},
			{"label": _("Best seller"), "value": items[0].name if items else "-", "type": "text"},
		],
		"charts": [{"title": _("Sales by category"), "rows": [{"label": r.label, "value": flt(r.amount)} for r in cats]}],
		"tables": [
			{"title": _("Dishes"), "columns": [_("Dish"), _("Category"), _("Qty"), _("Sales"), _("Share %")],
			 "types": ["text", "text", "qty", "currency", "pct"],
			 "rows": [[r.name, r.category, r.qty, r.amount, flt(r.amount) / total * 100] for r in items]},
		],
	}


# --------------------------------------------------------------------------- floors & tables
def _r_floors(o, f, t):
	p = _paid(o.name, f, t)
	base = """from `tabRPOS Bill` b join `tabRPOS Order` o on o.name=b.`order`
		left join `tabRPOS Table` tb on tb.name=o.`table` left join `tabRPOS Floor` fl on fl.name=tb.floor
		where b.outlet=%(outlet)s and b.status='Paid' and b.posting_date between %(from)s and %(to)s and b.order_type='Dine-in'"""
	floors = _sql(f"""select coalesce(fl.floor_name, %(none)s) label, count(*) bills, sum(b.payable_amount) sales,
		sum(o.guests) guests {base} group by fl.name order by sales desc""", dict(p, none=_("No floor")))
	seats = dict(frappe.db.sql("""select coalesce(fl.floor_name, %s), sum(t.capacity) from `tabRPOS Table` t
		left join `tabRPOS Floor` fl on fl.name=t.floor where t.outlet=%s and t.disabled=0 group by fl.name""", (_("No floor"), o.name)))
	tables = _sql(f"""select tb.table_name label, coalesce(fl.floor_name, '') floor, max(tb.capacity) seats, count(*) bills,
		sum(b.payable_amount) sales, avg(timestampdiff(minute, o.creation, timestamp(b.posting_date, b.posting_time))) minutes
		{base} and tb.name is not null group by tb.name order by sales desc""", p)
	days = (t - f).days + 1
	return {
		"kpis": [
			{"label": _("Dine-in sales"), "value": sum(flt(r.sales) for r in floors), "type": "currency"},
			{"label": _("Dine-in bills"), "value": sum(cint(r.bills) for r in floors), "type": "int"},
			{"label": _("Average sitting (min)"), "value": (sum(flt(r.minutes) * cint(r.bills) for r in tables) /
															 (sum(cint(r.bills) for r in tables) or 1)), "type": "int"},
		],
		"charts": [{"title": _("Sales by floor"), "rows": [{"label": r.label, "value": flt(r.sales)} for r in floors]}],
		"tables": [
			{"title": _("Floors"), "columns": [_("Floor"), _("Seats"), _("Bills"), _("Guests"), _("Sales"), _("Sales per seat per day")],
			 "types": ["text", "int", "int", "int", "currency", "currency"],
			 "rows": [[r.label, cint(seats.get(r.label)), r.bills, r.guests, r.sales,
					   flt(r.sales) / (cint(seats.get(r.label)) or 1) / days] for r in floors]},
			{"title": _("Tables"), "columns": [_("Table"), _("Floor"), _("Seats"), _("Bills"), _("Sales"), _("Avg bill"), _("Avg minutes")],
			 "types": ["text", "text", "int", "int", "currency", "currency", "int"],
			 "rows": [[r.label, r.floor, r.seats, r.bills, r.sales, flt(r.sales) / (cint(r.bills) or 1), r.minutes] for r in tables]},
		],
	}


# --------------------------------------------------------------------------- staff
def _r_staff(o, f, t):
	p = _paid(o.name, f, t)
	waiters = _sql("""select coalesce(s.staff_name, %(none)s) label, count(*) bills, sum(b.payable_amount) sales
		from `tabRPOS Bill` b left join `tabRPOS Staff` s on s.name=b.waiter
		where b.outlet=%(outlet)s and b.status='Paid' and b.posting_date between %(from)s and %(to)s
		group by b.waiter order by sales desc""", dict(p, none=_("Unknown")))
	cashiers = _sql("""select coalesce(s.staff_name, %(none)s) label, count(*) bills, sum(b.payable_amount) sales
		from `tabRPOS Bill` b left join `tabRPOS Staff` s on s.name=b.settled_by
		where b.outlet=%(outlet)s and b.status='Paid' and b.posting_date between %(from)s and %(to)s
		group by b.settled_by order by sales desc""", dict(p, none=_("Unknown")))
	audit = _sql("""select coalesce(s.staff_name, '-') label,
		sum(a.log_type='Item Void') voids, sum(case when a.log_type='Item Void' then a.amount else 0 end) void_amt,
		sum(a.log_type='Discount') discounts, sum(case when a.log_type='Discount' then a.amount else 0 end) disc_amt,
		sum(a.log_type='Order Cancel') cancels
		from `tabRPOS Audit Log` a left join `tabRPOS Staff` s on s.name=a.staff
		where a.outlet=%(outlet)s and date(a.creation) between %(from)s and %(to)s group by a.staff order by void_amt desc""", p)
	return {
		"kpis": [{"label": _("Staff with sales"), "value": len(waiters), "type": "int"}],
		"charts": [{"title": _("Sales by waiter"), "rows": [{"label": r.label, "value": flt(r.sales)} for r in waiters]}],
		"tables": [
			{"title": _("Waiters (orders taken)"), "columns": [_("Staff"), _("Bills"), _("Sales"), _("Avg bill")],
			 "types": ["text", "int", "currency", "currency"],
			 "rows": [[r.label, r.bills, r.sales, flt(r.sales) / (cint(r.bills) or 1)] for r in waiters]},
			{"title": _("Cashiers (payments taken)"), "columns": [_("Staff"), _("Bills"), _("Amount")],
			 "types": ["text", "int", "currency"], "rows": [[r.label, r.bills, r.sales] for r in cashiers]},
			{"title": _("Voids, discounts, cancels"), "columns": [_("Staff"), _("Voids"), _("Void value"), _("Discounts"), _("Discount value"), _("Cancels")],
			 "types": ["text", "int", "currency", "int", "currency", "int"],
			 "rows": [[r.label, r.voids, r.void_amt, r.discounts, r.disc_amt, r.cancels] for r in audit]},
		],
	}


# --------------------------------------------------------------------------- control
def _r_control(o, f, t):
	p = _paid(o.name, f, t)
	by_type = _sql("""select a.log_type label, count(*) n, sum(a.amount) amount from `tabRPOS Audit Log` a
		where a.outlet=%(outlet)s and date(a.creation) between %(from)s and %(to)s group by a.log_type order by n desc""", p)
	recent = _sql("""select a.creation, a.log_type, coalesce(s.staff_name,'') staff, coalesce(m.staff_name,'') approver,
		a.amount, coalesce(a.reason,'') reason, coalesce(a.details,'') details
		from `tabRPOS Audit Log` a left join `tabRPOS Staff` s on s.name=a.staff left join `tabRPOS Staff` m on m.name=a.approved_by
		where a.outlet=%(outlet)s and date(a.creation) between %(from)s and %(to)s and a.log_type!='Staff Change'
		order by a.creation desc limit 300""", p)
	sales = flt(frappe.db.sql(f"select coalesce(sum(b.payable_amount),0) {BILLS}", p)[0][0])
	val = {r.label: flt(r.amount) for r in by_type}
	return {
		"kpis": [
			{"label": _("Void value"), "value": val.get("Item Void", 0), "type": "currency"},
			{"label": _("Discount value"), "value": val.get("Discount", 0), "type": "currency"},
			{"label": _("Discounts as % of sales"), "value": val.get("Discount", 0) / sales * 100 if sales else 0, "type": "pct"},
			{"label": _("Cancelled orders"), "value": sum(cint(r.n) for r in by_type if r.label == "Order Cancel"), "type": "int"},
		],
		"charts": [{"title": _("Events by type"), "rows": [{"label": r.label, "value": cint(r.n)} for r in by_type], "count": 1}],
		"tables": [
			{"title": _("Latest events"), "columns": [_("Time"), _("Type"), _("Staff"), _("Approved by"), _("Amount"), _("Reason"), _("Details")],
			 "types": ["datetime", "text", "text", "text", "currency", "text", "text"],
			 "rows": [[r.creation, r.log_type, r.staff, r.approver, r.amount, r.reason, r.details] for r in recent]},
		],
	}


# --------------------------------------------------------------------------- purchases
def _r_purchases(o, f, t):
	p = _paid(o.name, f, t)
	pur = "from `tabRPOS Purchase` pu where pu.outlet=%(outlet)s and pu.status in ('Ordered','Partly Received','Received') and pu.order_date between %(from)s and %(to)s"
	tot = _sql(f"""select count(*) n, coalesce(sum(pu.grand_total),0) total,
		0 received {pur}""", p)[0]
	tot.received = flt(_sql(f"select coalesce(sum(rcv.grand), 0) v from {insights.RECEIVED} where rcv.outlet=%(outlet)s "
							"and rcv.d between %(from)s and %(to)s", p)[0].v)
	by_sup = _sql("""select coalesce(s.supplier_name, pu.supplier) label, count(*) n, sum(pu.grand_total) total
		from `tabRPOS Purchase` pu left join `tabSupplier` s on s.name=pu.supplier
		where pu.outlet=%(outlet)s and pu.status in ('Ordered','Partly Received','Received') and pu.order_date between %(from)s and %(to)s
		group by pu.supplier order by total desc""", p)
	by_item = _sql("""select max(i.item_name) label, max(i.uom) uom, sum(i.qty) qty, sum(i.amount) amount, avg(i.rate) rate
		from `tabRPOS Purchase` pu join `tabRPOS Purchase Item` i on i.parent=pu.name and i.parenttype='RPOS Purchase'
		where pu.outlet=%(outlet)s and pu.status in ('Ordered','Partly Received','Received') and pu.order_date between %(from)s and %(to)s
		group by i.item order by amount desc limit 200""", p)
	mr = _sql("""select status label, count(*) n, sum(total_estimate) total from `tabRPOS Material Request`
		where outlet=%(outlet)s and date(creation) between %(from)s and %(to)s group by status""", p)
	pending = sum(cint(r.n) for r in mr if r.label == "Pending")
	return {
		"kpis": [
			{"label": _("Purchases ordered"), "value": tot.total, "type": "currency"},
			{"label": _("Received"), "value": tot.received, "type": "currency"},
			{"label": _("Purchase orders"), "value": tot.n, "type": "int"},
			{"label": _("Requests waiting for approval"), "value": pending, "type": "int"},
		],
		"charts": [{"title": _("Spend by supplier"), "rows": [{"label": r.label, "value": flt(r.total)} for r in by_sup]}],
		"tables": [
			{"title": _("Materials bought"), "columns": [_("Material"), _("Unit"), _("Qty"), _("Avg rate"), _("Amount")],
			 "types": ["text", "text", "float", "currency", "currency"],
			 "rows": [[r.label, r.uom, r.qty, r.rate, r.amount] for r in by_item]},
			{"title": _("Material requests"), "columns": [_("Status"), _("Requests"), _("Estimated value")],
			 "types": ["text", "int", "currency"], "rows": [[r.label, r.n, r.total] for r in mr]},
		],
	}


# --------------------------------------------------------------------------- VAT
def _r_vat(o, f, t):
	p = _paid(o.name, f, t)
	out = _sql("""select tx.description label, tx.rate, sum(tx.tax_amount) amount
		from `tabRPOS Bill` b join `tabRPOS Bill Tax` tx on tx.parent=b.name and tx.parenttype='RPOS Bill'
		where b.outlet=%(outlet)s and b.status='Paid' and b.posting_date between %(from)s and %(to)s
		group by tx.description, tx.rate order by amount desc""", p)
	sales = _sql(f"select coalesce(sum(b.payable_amount),0) gross, coalesce(sum(b.tax_amount),0) tax {BILLS}", p)[0]
	inp = _sql(f"""select coalesce(sum(rcv.net),0) net, coalesce(sum(rcv.grand - rcv.net),0) tax from {insights.RECEIVED}
		where rcv.outlet=%(outlet)s and rcv.d between %(from)s and %(to)s""", p)[0]
	vat_out = sum(flt(r.amount) for r in out if "vat" in (r.label or "").lower()) or flt(sales.tax)
	zatca = insights.zatca_section(o, p)
	return {
		"kpis": [
			{"label": _("Sales incl. tax"), "value": sales.gross, "type": "currency"},
			{"label": _("Output VAT"), "value": vat_out, "type": "currency"},
			{"label": _("Input VAT (purchases received)"), "value": inp.tax, "type": "currency"},
			{"label": _("VAT payable"), "value": vat_out - flt(inp.tax), "type": "currency"},
			*(zatca["kpis"] if zatca else []),
		],
		"charts": [],
		"tables": [
			{"title": _("Taxes and charges on bills"), "columns": [_("Description"), _("Rate %"), _("Amount")],
			 "types": ["text", "float", "currency"], "rows": [[r.label, r.rate, r.amount] for r in out]},
			*(zatca["tables"] if zatca else []),
		],
		"note": " ".join([
			_("Official VAT returns come from the posted Sales and Purchase Invoices in accounting."),
			"" if zatca else _("Install the KSA compliance app (ZATCA e-invoicing) to see the e-invoice status of every bill here."),
		]).strip(),
	}


# --------------------------------------------------------------------------- shifts
def _r_shifts(o, f, t):
	"""Shifts and cash control: each shift, expected vs counted per payment method, who closed and who approved the
	variance, and a summary per cashier (the person who closed the shift is accountable for the count)."""
	p = _paid(o.name, f, t)
	from restaurant_pos.api import _has_field

	# drawer-count columns are newer: before the site is migrated the report shows blanks for them
	new = _has_field("RPOS Shift", "variance_approved_by")
	extra = "s.cash_refunds, coalesce(v.staff_name,'') approved_by" if new else "0 cash_refunds, '' approved_by"
	join = "left join `tabRPOS Staff` v on v.name=s.variance_approved_by" if new else ""
	rows = _sql(f"""select s.name, s.opening_time, s.closing_time, s.status, s.bill_count, s.total_sales, s.total_difference,
		s.opening_cash, {extra}, coalesce(a.staff_name,'') opened_by, coalesce(c.staff_name,'') closed_by
		from `tabRPOS Shift` s left join `tabRPOS Staff` a on a.name=s.opened_by left join `tabRPOS Staff` c on c.name=s.closed_by
		{join}
		where s.outlet=%(outlet)s and date(s.opening_time) between %(from)s and %(to)s order by s.opening_time desc limit 500""", p)
	modes = _sql("""select sp.parent shift, sp.mode_of_payment, sp.expected_amount, sp.counted_amount, sp.difference
		from `tabRPOS Shift Payment` sp join `tabRPOS Shift` s on s.name=sp.parent and sp.parenttype='RPOS Shift'
		where s.outlet=%(outlet)s and s.status='Closed' and date(s.opening_time) between %(from)s and %(to)s
		order by s.opening_time desc, sp.idx limit 3000""", p)
	cash = {m.mode_of_payment for m in o.payment_modes if m.is_cash}
	closed = [r for r in rows if r.status == "Closed"]
	by_cashier = {}
	for r in closed:
		c = by_cashier.setdefault(r.closed_by or _("Unknown"), {"shifts": 0, "short": 0.0, "over": 0.0, "net": 0.0, "approved": 0})
		c["shifts"] += 1
		d = sum(flt(m.difference) for m in modes if m.shift == r.name and m.mode_of_payment in cash)
		c["short" if d < 0 else "over"] += d
		c["net"] += flt(r.total_difference)
		c["approved"] += 1 if r.approved_by else 0
	cash_diff = sum(flt(m.difference) for m in modes if m.mode_of_payment in cash)
	return {
		"kpis": [
			{"label": _("Shifts"), "value": len(rows), "type": "int"},
			{"label": _("Cash variance"), "value": cash_diff, "type": "currency"},
			{"label": _("All differences"), "value": sum(flt(r.total_difference) for r in closed), "type": "currency"},
			{"label": _("Shifts with a difference"), "value": sum(1 for r in closed if abs(flt(r.total_difference)) >= 0.01), "type": "int"},
			{"label": _("Approved by a manager"), "value": sum(1 for r in closed if r.approved_by), "type": "int"},
		],
		"charts": [{"title": _("Cash variance by cashier"),
					"rows": [{"label": k, "value": flt(v["short"] + v["over"], 2)} for k, v in by_cashier.items()]}] if by_cashier else [],
		"tables": [
			{"title": _("Shifts"), "columns": [_("Shift"), _("Opened"), _("Closed"), _("Status"), _("Opened by"), _("Closed by"),
											   _("Bills"), _("Sales"), _("Opening cash"), _("Cash refunds"), _("Difference"), _("Approved by")],
			 "types": ["text", "datetime", "datetime", "text", "text", "text", "int", "currency", "currency", "currency", "currency", "text"],
			 "neg_red": 1,
			 "rows": [[r.name, r.opening_time, r.closing_time, r.status, r.opened_by, r.closed_by, r.bill_count, r.total_sales,
					   r.opening_cash, r.cash_refunds, r.total_difference, r.approved_by] for r in rows]},
			{"title": _("Expected vs counted, per payment method"),
			 "columns": [_("Shift"), _("Method"), _("Expected"), _("Counted"), _("Difference")],
			 "types": ["text", "text", "currency", "currency", "currency"], "neg_red": 1,
			 "rows": [[m.shift, m.mode_of_payment, m.expected_amount, m.counted_amount, m.difference] for m in modes]},
			{"title": _("By cashier (who closed the shift)"),
			 "columns": [_("Cashier"), _("Shifts"), _("Cash short"), _("Cash over"), _("Net difference"), _("Approved")],
			 "types": ["text", "int", "currency", "currency", "currency", "int"], "neg_red": 1,
			 "rows": [[k, v["shifts"], flt(v["short"], 2), flt(v["over"], 2), flt(v["net"], 2), v["approved"]]
					  for k, v in sorted(by_cashier.items(), key=lambda kv: kv[1]["short"])]},
		],
		"note": _("Expected = payments taken on the shift's bills - refunds paid back while it was open + opening cash. "
				  "A difference below zero is money missing."),
	}
