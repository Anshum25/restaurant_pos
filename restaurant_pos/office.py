"""Back office home: the owner's day at a glance (sales, payments, channels, leakage, to-dos) and the inventory home.

Money rules (the same as operations.order_register / controls / day_end)
* Sales are paid bills (status Paid or Refunded) of the business day (bill posting date), net of what was refunded on them:
  payable_amount - refunded_amount. Draft and cancelled bills are never sales.
* An order counts once per day however many of its bills were paid that day. Cancelled orders are counted apart.
* Payment methods come from the bill payment rows, which already have the change taken off the cash row.
* Complimentary = the rule of the Complimentary report (reports_ops._r_complimentary): a discount of the whole bill, or a
  discount reason containing complimentary, free, house, FOC or staff meal.
"""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, get_datetime, get_first_day, get_last_day, getdate, now_datetime, nowdate

from restaurant_pos import stock_ops
from restaurant_pos.api import ACTIVE_ORDER, MANAGER, _outlet, _settings, _staff, online_waiting_list
from restaurant_pos.insights import WASTE_ENTRY_TYPE
from restaurant_pos.operations import MAX_DAYS, _due_rows, _range, _sql, cash_totals

PAID = "b.status in ('Paid', 'Refunded')"
SALE = "(b.payable_amount - ifnull(b.refunded_amount, 0))"
COMP = """(b.discount_amount > 0 and (b.discount_amount >= b.net_total - 0.01
	or lower(ifnull(b.discount_reason, '')) regexp 'compliment|free|house|foc|staff meal'))"""
CHANNELS = ("Dine-in", "Takeaway", "Delivery")
BUCKET_START = 0  # the day is the calendar posting date, so its slots run 00:00 - 04:00 ... 20:00 - 24:00
TOP = 5
OPEN_DAYS_LOOKBACK = 30
RECENT = 8
LOW_MAX = 20


def _pct(part, whole):
	return flt(flt(part) / flt(whole) * 100, 1) if flt(whole) else 0


def _day(day):
	d = getdate(day or nowdate())
	if d > getdate(nowdate()):
		frappe.throw(_("This day has not happened yet"))
	return d


def _bucket_label(i):
	start = (BUCKET_START + 4 * i) % 24
	end = start + 4
	return f"{start:02d}:00 - {end if end == 24 else end % 24:02d}:00"


# --------------------------------------------------------------------------- home
@frappe.whitelist()
def home(day=None, item_days=30):
	"""Everything on the back office home for one business day."""
	_staff(None, MANAGER)
	o = _outlet()
	d = _day(day)
	item_from, _t = _range(add_days(d, -(min(MAX_DAYS, max(1, cint(item_days) or 30)) - 1)), d)
	p = {"o": o.name, "d": d, "d1": add_days(d, 1), "if": item_from}

	# one row per order with money paid this day
	orders = _sql(f"""select b.`order` name, coalesce(o.order_type, max(b.order_type)) order_type, o.status, o.creation,
		sum({SALE}) amount, max(timestamp(b.posting_date, b.posting_time)) paid_at, max({COMP}) comp
		from `tabRPOS Bill` b left join `tabRPOS Order` o on o.name=b.`order`
		where b.outlet=%(o)s and {PAID} and b.posting_date=%(d)s group by b.`order`""", p)
	total = flt(sum(flt(r.amount) for r in orders), 2)
	comp = sum(1 for r in orders if cint(r.comp))

	modes = _sql(f"""select pm.mode_of_payment mode, sum(pm.amount) amount, sum(if(pm.is_credit, pm.amount, 0)) credit
		from `tabRPOS Bill` b join `tabRPOS Bill Payment` pm on pm.parent=b.name and pm.parenttype='RPOS Bill'
		where b.outlet=%(o)s and {PAID} and b.posting_date=%(d)s group by pm.mode_of_payment order by amount desc""", p)
	paid_in = sum(flt(m.amount) for m in modes)

	unpaid = _sql("""select o.net_total,
		(select coalesce(sum(if(bx.status='Draft', bx.payable_amount, 0)), 0) from `tabRPOS Bill` bx where bx.`order`=o.name) draft,
		(select coalesce(sum(bx.net_total), 0) from `tabRPOS Bill` bx where bx.`order`=o.name and bx.status!='Cancelled') billed
		from `tabRPOS Order` o where o.outlet=%(o)s and o.status in %(active)s and o.posting_date=%(d)s""", dict(p, active=ACTIVE_ORDER))
	cancelled = cint(frappe.db.sql("""select count(*) from `tabRPOS Order` where outlet=%(o)s and status='Cancelled'
		and posting_date=%(d)s""", p)[0][0])

	cash = cash_totals(o.name, d, d)
	prev = add_days(d, -1)
	trend_from = add_days(prev, -6)
	daily = {str(r.d): r for r in _sql(f"""select b.posting_date d, sum({SALE}) v, count(distinct b.`order`) n from `tabRPOS Bill` b
		where b.outlet=%(o)s and {PAID} and b.posting_date between %(f)s and %(t)s group by b.posting_date""", dict(p, f=trend_from, t=prev))}
	before = daily.get(str(prev)) or {}

	return {
		"day": str(d),
		"total": total,
		"orders": len(orders),
		"modes": [{"mode": m.mode, "amount": flt(m.amount, 2), "pct": _pct(m.amount, paid_in)} for m in modes],
		"due": flt(sum(flt(m.credit) for m in modes), 2),
		"unpaid": flt(sum(flt(r.draft) + max(0, flt(r.net_total) - flt(r.billed)) for r in unpaid), 2),
		"status": {"successful": len(orders) - comp, "complimentary": comp, "cancelled": cancelled},
		"channels": _channels(orders, total),
		"buckets": _buckets(p),
		**_items(p),
		"item_from": str(item_from),
		"cash": {"expenses": cash["Expense"], "withdrawals": cash["Withdrawal"], "topups": cash["Top-up"],
				 "outflow": flt(cash["Expense"] + cash["Withdrawal"], 2)},
		"leakage": _leakage(p),
		"snapshot": {"day": str(prev), "total": flt(before.get("v"), 2), "orders": cint(before.get("n")),
					 "trend": [{"d": str(add_days(trend_from, i)), "v": flt((daily.get(str(add_days(trend_from, i))) or {}).get("v"), 2)}
							   for i in range(7)]},
		"actions": _actions(o),
	}


def _channels(orders, total):
	"""Dine-in, takeaway and delivery: money, orders, share and the average minutes from order to paid."""
	out = {t: {"amount": 0.0, "orders": 0, "mins": []} for t in CHANNELS}
	for r in orders:
		c = out.get(r.order_type)
		if not c:
			continue
		c["amount"] += flt(r.amount)
		c["orders"] += 1
		if r.status == "Paid" and r.creation and r.paid_at:
			mins = (get_datetime(r.paid_at) - get_datetime(r.creation)).total_seconds() / 60
			if mins >= 0:
				c["mins"].append(mins)
	return [{"type": t, "label": _(t), "amount": flt(c["amount"], 2), "orders": c["orders"], "pct": _pct(c["amount"], total),
			 "tat_min": flt(sum(c["mins"]) / len(c["mins"]), 1) if c["mins"] else None} for t, c in out.items()]


def _buckets(p):
	"""Sales of the day in six four-hour slots from midnight, by order type."""
	out = [{"label": _bucket_label(i), **{t: 0.0 for t in CHANNELS}} for i in range(6)]
	for r in _sql(f"""select hour(b.posting_time) h, coalesce(o.order_type, b.order_type) t, sum({SALE}) v from `tabRPOS Bill` b
			left join `tabRPOS Order` o on o.name=b.`order` where b.outlet=%(o)s and {PAID} and b.posting_date=%(d)s
			group by hour(b.posting_time), coalesce(o.order_type, b.order_type)""", p):
		if r.t in CHANNELS:
			slot = out[((cint(r.h) - BUCKET_START) % 24) // 4]
			slot[r.t] = flt(slot[r.t] + flt(r.v), 2)
	return out


def _items(p):
	"""Best and slowest dishes of the item period (paid bills, as operations.controls); slowest = sold, but least."""
	dishes = _sql("""select max(i.item_name) item_name, sum(i.qty) qty, sum(i.amount) amount from `tabRPOS Bill` b join `tabRPOS Bill Item` i
		on i.parent=b.name and i.parenttype='RPOS Bill' where b.outlet=%(o)s and b.status='Paid' and b.posting_date between %(if)s and %(d)s
		and ifnull(i.menu_item, '')!='' group by i.menu_item having sum(i.qty) > 0 order by qty desc, amount desc""", p)
	row = lambda r: {"item_name": r.item_name, "qty": flt(r.qty), "amount": flt(r.amount, 2)}  # noqa: E731
	return {"items_top": [row(r) for r in dishes[:TOP]], "items_low": [row(r) for r in dishes[TOP:][-TOP:][::-1]]}


def _leakage(p):
	"""Where money can leak this day, from the audit log and the bills."""
	logs = dict(frappe.db.sql("""select log_type, count(*) from `tabRPOS Audit Log` where outlet=%(o)s and creation >= %(d)s
		and creation < %(d1)s group by log_type""", p))
	n = lambda *types: sum(cint(logs.get(t)) for t in types)  # noqa: E731
	# a paid bill cancelled in accounting, or a printed bill thrown away: each bill once
	bills_modified = cint(frappe.db.sql("""select count(*) from (select bill x from `tabRPOS Audit Log` where outlet=%(o)s
		and log_type='Bill Cancel' and ifnull(bill, '')!='' and creation >= %(d)s and creation < %(d1)s
		union select name x from `tabRPOS Bill` where outlet=%(o)s and status='Cancelled' and print_count > 0
		and modified >= %(d)s and modified < %(d1)s) t""", p)[0][0])
	waived = flt(frappe.db.sql(f"""select coalesce(sum(b.discount_amount), 0) from `tabRPOS Bill` b where b.outlet=%(o)s and {PAID}
		and b.posting_date=%(d)s""", p)[0][0])
	return {"kot_cancelled": n("Item Void", "Order Cancel"), "kot_modified": n("Change After Pre-bill"),
			"kot_shifted": n("Table Transfer", "Table Merge"), "bills_modified": bills_modified,
			"bills_reprinted": n("Bill Reprint"), "waived_off": flt(waived, 2)}


def _actions(o):
	"""What needs someone now (always today, whatever day is shown). Only rows with something to do."""
	today = getdate(nowdate())
	q = lambda sql, *a: cint(frappe.db.sql(sql, a)[0][0])  # noqa: E731
	delay = cint(_settings().kot_delay_minutes) or 15
	rows = (
		("requests", _("Material requests waiting for approval"), "requests",
		 frappe.db.count("RPOS Material Request", {"outlet": o.name, "status": "Pending"})),
		("late_kitchen", _("Kitchen tickets running late"), "kitchen",
		 q("""select count(*) from `tabRPOS KOT` where outlet=%s and status in ('New', 'Preparing') and creation < %s""",
		   o.name, now_datetime() - timedelta(minutes=delay))),
		("online", _("Online orders waiting to be accepted"), "live", len(online_waiting_list(o.name))),
		("dues", _("Bills with money still due"), "dues", len(_due_rows(o.name))),
		("dayend", _("Previous days not closed"), "dayend",
		 q("""select count(distinct b.posting_date) from `tabRPOS Bill` b where b.outlet=%s and b.status in ('Paid', 'Refunded')
			and b.posting_date >= %s and b.posting_date < %s and not exists(select 1 from `tabRPOS Day End` de
			where de.outlet=b.outlet and de.business_date=b.posting_date)""", o.name, add_days(today, -OPEN_DAYS_LOOKBACK), today)),
		("stockcount", _("Stock counts waiting for approval"), "stockcount",
		 frappe.db.count("RPOS Stock Count", {"outlet": o.name, "status": "Pending Approval"})),
	)
	return [{"key": k, "label": label, "count": cint(c), "screen": s} for k, label, s, c in rows if cint(c) > 0]


# --------------------------------------------------------------------------- inventory home
def _month(month):
	text = str(month or "").strip()
	try:
		first = get_first_day(getdate(f"{text}-01" if len(text) == 7 else (text or nowdate())))
	except Exception:
		frappe.throw(_("Choose a month as YYYY-MM"))
	return first, get_last_day(first)


def _warehouses(o):
	"""The outlet's warehouse and, for a group warehouse, the ones under it."""
	if not o.warehouse:
		return []
	lr = frappe.db.get_value("Warehouse", o.warehouse, ["lft", "rgt"])
	if not lr or not lr[0]:
		return [o.warehouse]
	return frappe.get_all("Warehouse", filters={"lft": [">=", lr[0]], "rgt": ["<=", lr[1]]}, pluck="name") or [o.warehouse]


@frappe.whitelist()
def inventory_home(month=None):
	"""Stock count calendar of a month, stock worth, low stock, what to order and the latest stock movements."""
	_staff(None, MANAGER)
	o = _outlet()
	first, last = _month(month)
	today = getdate(nowdate())
	counted_days = {str(x) for x in frappe.get_all("RPOS Stock Count", filters={"outlet": o.name, "count_date": ["between", [first, last]],
																			   "status": ["!=", "Rejected"]}, pluck="count_date", distinct=True)}
	days = []
	for i in range((last - first).days + 1):
		x = add_days(first, i)
		state = "done" if str(x) in counted_days else "today" if x == today else "future" if x > today else "missed"
		days.append({"d": str(x), "state": state})
	counted = sum(1 for x in days if x["state"] == "done")
	# today counts once it is done; until then only the days already gone are judged
	judged = counted + sum(1 for x in days if x["state"] == "missed")

	worth, in_stock = 0.0, 0
	whs = _warehouses(o)
	if whs:
		r = frappe.db.sql("""select coalesce(sum(stock_value), 0), count(distinct if(actual_qty > 0, item_code, null)) from `tabBin`
			where warehouse in %s""", (whs,))[0]
		worth, in_stock = flt(r[0], 2), cint(r[1])

	low = []
	if o.warehouse:
		mats = [m for m in stock_ops._materials(o) if flt(m.par_level) > 0 and flt(m.on_hand) <= flt(m.par_level)]
		mats.sort(key=lambda m: (flt(m.on_hand) / flt(m.par_level), m.item_name or ""))
		low = [{"item_code": m.item, "item_name": m.item_name, "qty": flt(m.on_hand), "uom": m.uom, "reorder_level": flt(m.par_level)}
			   for m in mats[:LOW_MAX]]

	suggestions = [{"supplier": g["supplier"] or "", "supplier_name": g["supplier_name"] if g["supplier"] else _("No supplier"),
					"items": len(g["items"]), "amount": flt(g["amount"], 2)} for g in stock_ops.purchase_suggestions()["suppliers"]]

	return {
		"month": str(first)[:7], "days": days, "counted": counted, "missed": sum(1 for x in days if x["state"] == "missed"),
		"accuracy": cint(counted * 100 / judged) if judged else 0,
		"worth": worth, "items_in_stock": in_stock, "low": low, "suggestions": suggestions, "recent": _recent(o),
	}


def _recent(o):
	"""Latest stock counts, purchases and wastage of the outlet, newest first."""
	rows = []
	for c in frappe.get_all("RPOS Stock Count", filters={"outlet": o.name}, fields=["name", "count_date", "status", "creation"],
							order_by="creation desc", limit=RECENT):
		rows.append(("count", c.name, c.count_date or c.creation, _("Stock count: {0}").format(_(c.status or "")), c.creation))
	purchases = frappe.get_all("RPOS Purchase", filters={"outlet": o.name}, fields=["name", "supplier", "status", "order_date", "creation"],
							   order_by="creation desc", limit=RECENT)
	names = dict(frappe.get_all("Supplier", filters={"name": ["in", [x.supplier for x in purchases if x.supplier] or [""]]},
								fields=["name", "supplier_name"], as_list=True))
	for x in purchases:
		who = names.get(x.supplier) or x.supplier or _("No supplier")
		rows.append(("purchase", x.name, x.order_date or x.creation, f"{who} - {_(x.status or '')}", x.creation))
	if o.warehouse:
		for x in _sql("""select name, posting_date, remarks, creation from `tabStock Entry` where docstatus=1 and stock_entry_type=%(t)s
				and from_warehouse=%(w)s and posting_date >= %(since)s and remarks like 'Wastage (%%' order by creation desc limit %(n)s""",
				{"t": WASTE_ENTRY_TYPE, "w": o.warehouse, "since": add_days(nowdate(), -90), "n": RECENT}):
			rows.append(("waste", x.name, x.posting_date or x.creation, (x.remarks or "")[:140], x.creation))
	rows.sort(key=lambda r: get_datetime(r[4]), reverse=True)
	return [{"kind": k, "name": n, "date": str(getdate(d)), "title": t} for k, n, d, t, _c in rows[:RECENT]]
