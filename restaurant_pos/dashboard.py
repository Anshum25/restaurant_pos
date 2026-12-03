"""Command center (dashboard), sidebar badges and the floor side panel's "floor today" numbers.

Everything is read from the POS's own tables with a handful of aggregate queries:
  * forecast = average of the same weekday over the last 4 weeks, by hour, times the Saudi calendar factor
  * food cost = sold qty x unit cost (default BOM, else Item valuation rate) / net sales (as in insights.py)
  * labor = monthly workforce cost (insights._workforce) / net sales
Amounts are net of VAT (grand total - taxes), like the analytics reports.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, get_datetime, getdate, now_datetime, nowdate

from restaurant_pos import saudi_time as st
from restaurant_pos.api import ADMIN, MANAGER, WAITER, _outlet, _settings, _staff

NET = "(b.grand_total - b.tax_amount)"
FOOD_COST_TARGET = 32
LONG_STAY_MIN = 90


def _hourly(outlet, day):
	rows = frappe.db.sql(
		f"""select hour(b.posting_time) h, sum({NET}) v from `tabRPOS Bill` b
		where b.outlet=%s and b.status='Paid' and b.posting_date=%s group by hour(b.posting_time)""",
		(outlet, day),
	)
	out = [0.0] * 24
	for h, v in rows:
		out[cint(h) % 24] = flt(v)
	return out


@frappe.whitelist()
def get_badges():
	"""Counts shown on the sidebar (refreshed every minute and on live updates)."""
	me = _staff(None, None)
	o = _outlet()
	delay = cint(_settings().kot_delay_minutes) or 15
	kots = frappe.db.sql(
		"""select count(*), sum(creation < %s) from `tabRPOS KOT` where outlet=%s and status in ('New','Preparing')""",
		(add_minutes(now_datetime(), -delay), o.name),
	)[0]
	return {
		"kitchen": cint(kots[0]),
		"late": cint(kots[1]),
		"waitlist": frappe.db.count("RPOS Waitlist", {"outlet": o.name, "status": "Waiting"}),
		"requests": frappe.db.count("RPOS Material Request", {"outlet": o.name, "status": "Pending"})
		if me.role_type in MANAGER else 0,
		"occupied": frappe.db.count("RPOS Table", {"outlet": o.name, "disabled": 0, "status": "Occupied"}),
		"online_waiting": _online_waiting(o.name) if me.role_type in WAITER else [],
	}


def _online_waiting(outlet):
	"""Delivery-app orders that arrived with "accept automatically" off and nobody accepted or rejected yet."""
	return frappe.db.sql(
		"""select o.name as `order`, o.channel_name as channel, o.channel_display_id as display
		from `tabRPOS Order` o
		where o.outlet=%s and o.status in ('Open', 'On Hold', 'Billed') and ifnull(o.external_order_id, '') != ''
			and exists (select 1 from `tabRPOS Order Item` i where i.parent=o.name and i.parenttype='RPOS Order' and i.voided=0)
			and not exists (select 1 from `tabRPOS Order Item` i where i.parent=o.name and i.parenttype='RPOS Order'
				and i.voided=0 and i.kot_status != 'Pending')
		order by o.creation limit 20""",
		outlet, as_dict=True,
	)


def add_minutes(dt, minutes):
	from datetime import timedelta

	return dt + timedelta(minutes=minutes)


@frappe.whitelist()
def get_dashboard():
	me = _staff(None, MANAGER)
	o = _outlet()
	now = now_datetime()
	today = getdate(nowdate())
	hour_now = now.hour + now.minute / 60
	p = {"outlet": o.name, "today": today}

	tot = frappe.db.sql(
		f"""select count(*) bills, coalesce(sum({NET}),0) net from `tabRPOS Bill` b
		where b.outlet=%(outlet)s and b.status='Paid' and b.posting_date=%(today)s""", p, as_dict=True)[0]
	covers_paid = cint(frappe.db.sql(
		"""select coalesce(sum(o.guests),0) from `tabRPOS Order` o where o.outlet=%(outlet)s and o.status='Paid'
		and o.order_type='Dine-in' and o.posting_date=%(today)s""", p)[0][0])
	open_orders = frappe.db.sql(
		"""select name, order_type, guests, `table`, creation, net_total, status, prebill_printed from `tabRPOS Order`
		where outlet=%(outlet)s and status in ('Open','On Hold','Billed')""", p, as_dict=True)
	in_now = sum(cint(r.guests) for r in open_orders if r.order_type == "Dine-in")
	dine_bills = cint(frappe.db.sql(
		"""select count(*) from `tabRPOS Bill` b where b.outlet=%(outlet)s and b.status='Paid' and b.posting_date=%(today)s
		and b.order_type='Dine-in'""", p)[0][0])
	dine_net = flt(frappe.db.sql(
		f"""select coalesce(sum({NET}),0) from `tabRPOS Bill` b where b.outlet=%(outlet)s and b.status='Paid'
		and b.posting_date=%(today)s and b.order_type='Dine-in'""", p)[0][0])

	# forecast: same weekday of the last 4 weeks, by hour, scaled by the Saudi demand calendar
	actual = _hourly(o.name, today)
	last_week = _hourly(o.name, add_days(today, -7))
	kept = [(k, w) for k, w in ((k, _hourly(o.name, add_days(today, -7 * k))) for k in range(1, 5)) if sum(w)]
	weeks = [w for _k, w in kept] or [[0.0] * 24]
	past = [st.calendar_factor(add_days(today, -7 * k)) for k, _w in kept] or [1.0]
	factor = st.calendar_factor(today) / (sum(past) / len(past))
	forecast = [sum(w[h] for w in weeks) / len(weeks) * factor for h in range(24)]
	upto = int(hour_now)
	fc_so_far = sum(forecast[: upto + 1])
	act_so_far = sum(actual[: upto + 1])
	vs_fc = (act_so_far - fc_so_far) / fc_so_far * 100 if fc_so_far else None

	# food cost and labor over 28 days
	f28 = add_days(today, -27)
	p28 = {"outlet": o.name, "from": f28, "to": today}
	net28 = flt(frappe.db.sql(
		f"""select coalesce(sum({NET}),0) from `tabRPOS Bill` b where b.outlet=%(outlet)s and b.status='Paid'
		and b.posting_date between %(from)s and %(to)s""", p28)[0][0])
	food_pct = labor_pct = None
	try:
		from restaurant_pos.insights import _unit_costs, _workforce

		lines = frappe.db.sql(
			"""select i.item_code, sum(i.qty) qty from `tabRPOS Bill` b join `tabRPOS Bill Item` i on i.parent=b.name
			and i.parenttype='RPOS Bill' where b.outlet=%(outlet)s and b.status='Paid' and b.posting_date between %(from)s and %(to)s
			group by i.item_code""", p28, as_dict=True)
		costs = _unit_costs(r.item_code for r in lines)
		food = sum(flt(r.qty) * costs.get(r.item_code, 0) for r in lines)
		if net28 and costs:
			food_pct = food / net28 * 100
		people, _r = _workforce(o)
		monthly = sum(x["total"] for x in people)
		if net28 and monthly:
			labor_pct = monthly * 28 / 30 / net28 * 100
	except Exception:
		frappe.log_error(title="Restaurant POS dashboard: food / labor cost")

	# floors right now
	tables = frappe.get_all("RPOS Table", filters={"outlet": o.name, "disabled": 0},
							fields=["name", "table_name", "floor", "capacity", "status", "current_order"])
	by_order = {r.name: r for r in open_orders}
	floors = []
	for f in frappe.get_all("RPOS Floor", filters={"outlet": o.name}, fields=["name", "floor_name"], order_by="sort_order asc"):
		ft = [t for t in tables if t.floor == f.name]
		seated = sum(cint(by_order[t.current_order].guests) for t in ft if t.current_order in by_order)
		bills = sum(1 for t in ft if t.current_order in by_order and (by_order[t.current_order].status == "Billed"
																	  or cint(by_order[t.current_order].prebill_printed)))
		floors.append({"name": f.name, "label": f.floor_name, "seats": sum(cint(t.capacity) for t in ft), "seated": seated,
					   "tables": len(ft), "busy": sum(1 for t in ft if t.current_order in by_order), "bills": bills})

	delay = cint(_settings().kot_delay_minutes) or 15
	kot = frappe.db.sql("""select count(*), sum(creation < %s) from `tabRPOS KOT` where outlet=%s and status in ('New','Preparing')""",
						(add_minutes(now, -delay), o.name))[0]
	waiting = frappe.get_all("RPOS Waitlist", filters={"outlet": o.name, "status": "Waiting"},
							 fields=["guest_name", "party_size", "creation"], order_by="creation asc")

	channels = frappe.db.sql(
		f"""select b.order_type label, count(*) bills, sum({NET}) net from `tabRPOS Bill` b
		where b.outlet=%(outlet)s and b.status='Paid' and b.posting_date=%(today)s group by b.order_type order by net desc""",
		p, as_dict=True)
	top = frappe.db.sql(
		"""select max(i.item_name) name, sum(i.qty) qty, sum(i.amount) amount from `tabRPOS Bill` b join `tabRPOS Bill Item` i
		on i.parent=b.name and i.parenttype='RPOS Bill' where b.outlet=%(outlet)s and b.status='Paid' and b.posting_date=%(today)s
		group by i.item_code order by qty desc limit 6""", p, as_dict=True)

	more = _more(o, today, p)
	try:
		from restaurant_pos.prayer import boot_info

		prayer = boot_info(o.name)
	except Exception:
		prayer = {"enabled": 0}
	decisions = _decisions(o, me, now, open_orders, cint(kot[1]), waiting, food_pct, p)
	events = [{"date": str(d), "days": (d - today).days, "title": t, "impact": imp, "action": act}
			  for d, t, imp, act in st.calendar_events(today, 120)][:4]

	bills = cint(tot.bills)
	return {
		"outlet": o.outlet_name,
		"updated": now.strftime("%H:%M"),
		"headline": _headline(vs_fc, food_pct, cint(kot[1]), len(waiting)),
		"kpis": {
			"net": flt(tot.net), "vs_forecast": vs_fc, "forecast": sum(forecast), "bills": bills,
			"covers": covers_paid + in_now, "in_now": in_now,
			"avg_check": dine_net / dine_bills if dine_bills else (flt(tot.net) / bills if bills else 0),
			"food_pct": food_pct, "labor_pct": labor_pct, "food_target": FOOD_COST_TARGET,
			"prime_pct": (food_pct or 0) + (labor_pct or 0) if food_pct is not None or labor_pct is not None else None,
		},
		"hourly": {"actual": actual, "forecast": forecast, "last_week": last_week, "now": hour_now},
		"floors": floors,
		"kitchen": {"open": cint(kot[0]), "late": cint(kot[1])},
		"waitlist": len(waiting),
		"channels": channels,
		"top": top,
		"decisions": decisions,
		"events": events,
		"is_admin": me.role_type in ADMIN,
		"more": more,
		"prayer": prayer,
	}


def _more(o, today, p):
	"""Second row of numbers and the extra panels: 14-day trend, payment mix, staff, kitchen speed, stock."""
	q = lambda sql, params=p: frappe.db.sql(sql, params, as_dict=True)  # noqa: E731
	f14 = add_days(today, -13)
	daily = {str(r.d): flt(r.net) for r in q(f"""select b.posting_date d, sum({NET}) net from `tabRPOS Bill` b
		where b.outlet=%(outlet)s and b.status='Paid' and b.posting_date between %(f)s and %(today)s group by b.posting_date""",
		dict(p, f=f14))}
	trend = [{"d": str(add_days(f14, i)), "net": daily.get(str(add_days(f14, i)), 0)} for i in range(14)]
	pay = q("""select pm.mode_of_payment label, sum(pm.amount) amount from `tabRPOS Bill` b join `tabRPOS Bill Payment` pm
		on pm.parent=b.name and pm.parenttype='RPOS Bill' where b.outlet=%(outlet)s and b.status='Paid' and b.posting_date=%(today)s
		group by pm.mode_of_payment order by amount desc""")
	staff = q(f"""select coalesce(s.staff_name,'-') name, count(*) bills, sum({NET}) net from `tabRPOS Bill` b
		left join `tabRPOS Staff` s on s.name=b.waiter where b.outlet=%(outlet)s and b.status='Paid' and b.posting_date=%(today)s
		group by b.waiter order by net desc limit 5""")
	kitchen = q("""select coalesce(station,'-') station, count(*) n, avg(timestampdiff(minute, creation, ready_time)) mins
		from `tabRPOS KOT` where outlet=%(outlet)s and date(creation)=%(today)s and ready_time is not null
		group by station order by n desc""")
	counts = q(f"""select count(*) bills, sum(b.order_type='Delivery') delivery, sum(b.order_type='Dine-in') dine,
		coalesce(sum(b.discount_amount),0) discount, coalesce(sum({NET}),0) net from `tabRPOS Bill` b
		where b.outlet=%(outlet)s and b.status='Paid' and b.posting_date=%(today)s""")[0]
	voids = frappe.db.sql("""select count(*), coalesce(sum(amount),0) from `tabRPOS Audit Log` where outlet=%(outlet)s
		and log_type='Item Void' and date(creation)=%(today)s""", p)[0]
	tables = frappe.db.count("RPOS Table", {"outlet": o.name, "disabled": 0}) or 1
	ticket = flt(frappe.db.sql("""select avg(timestampdiff(minute, creation, ready_time)) from `tabRPOS KOT`
		where outlet=%(outlet)s and date(creation)=%(today)s and ready_time is not null""", p)[0][0])
	low = []
	try:
		from restaurant_pos.purchasing import _stock_map

		mats = frappe.get_all("RPOS Raw Material", filters={"disabled": 0, "par_level": [">", 0]},
							  fields=["item", "item_name", "uom", "par_level"])
		stock = _stock_map([m.item for m in mats], o.warehouse)
		for m in mats:
			m.on_hand = flt(stock.get(m.item))
			m.pct = m.on_hand / flt(m.par_level) * 100
		low = sorted([m for m in mats if m.pct < 60], key=lambda m: m.pct)[:6]
	except Exception:
		pass
	bills = cint(counts.bills)
	return {
		"trend": trend,
		"payments": pay,
		"staff": staff,
		"kitchen": kitchen,
		"low_stock": [{"name": m.item_name, "on_hand": m.on_hand, "par": m.par_level, "uom": m.uom, "pct": m.pct} for m in low],
		"stats": {
			"bills": bills,
			"turns": cint(counts.dine) / tables,
			"ticket_min": ticket,
			"delivery_pct": cint(counts.delivery) / bills * 100 if bills else 0,
			"discount": flt(counts.discount),
			"voids": cint(voids[0]),
			"void_amount": flt(voids[1]),
		},
	}


def _headline(vs_fc, food_pct, late, waiting):
	parts = []
	if vs_fc is not None:
		parts.append(_("Sales are {0}% {1} forecast").format(abs(round(vs_fc)), _("ahead of") if vs_fc >= 0 else _("behind")))
	if late:
		parts.append(_("{0} kitchen tickets are running late").format(late))
	elif waiting:
		parts.append(_("{0} parties are waiting for a table").format(waiting))
	if food_pct is not None and food_pct > FOOD_COST_TARGET:
		parts.append(_("food cost is {0}%, above the {1}% target").format(round(food_pct, 1), FOOD_COST_TARGET))
	return "; ".join(parts[:2]) + "." if parts else _("A quiet start: no sales recorded yet today.")


def _decisions(o, me, now, open_orders, late, waiting, food_pct, p):
	out = []
	long_stay = [r for r in open_orders if r.order_type == "Dine-in"
				 and (now - get_datetime(r.creation)).total_seconds() / 60 > LONG_STAY_MIN]
	if late:
		out.append({"icon": "monitor", "tone": "bad", "title": _("{0} kitchen tickets are late").format(late),
					"detail": _("Older than the {0}-minute target. Check the pass and the busiest station.").format(cint(_settings().kot_delay_minutes) or 15),
					"action": "kitchen", "label": _("Open kitchen")})
	if waiting:
		w = waiting[0]
		mins = int((now - get_datetime(w.creation)).total_seconds() / 60)
		out.append({"icon": "users", "tone": "warn", "title": _("{0} parties waiting, longest {1} min").format(len(waiting), mins),
					"detail": _("{0} ({1} guests) is first in line. Seat them at the best-fit table.").format(w.guest_name, w.party_size),
					"action": "floor", "label": _("Seat guests")})
	if long_stay:
		amount = sum(flt(r.net_total) for r in long_stay)
		out.append({"icon": "clock", "tone": "warn", "title": _("{0} tables seated over {1} minutes").format(len(long_stay), LONG_STAY_MIN),
					"detail": _("{0} on these tables. Offer dessert or the bill to turn them.").format(frappe.format_value(amount, {"fieldtype": "Currency"})),
					"action": "floor", "label": _("View floor")})
	if me.role_type in MANAGER:
		pending = frappe.db.count("RPOS Material Request", {"outlet": o.name, "status": "Pending"})
		if pending:
			out.append({"icon": "clipboard", "tone": "info", "title": _("{0} material requests waiting for approval").format(pending),
						"detail": _("Approve today so suppliers can deliver tomorrow morning."), "action": "requests", "label": _("Review")})
		try:
			from restaurant_pos.purchasing import _stock_map

			mats = frappe.get_all("RPOS Raw Material", filters={"disabled": 0, "par_level": [">", 0]}, fields=["item", "item_name", "par_level"])
			stock = _stock_map([m.item for m in mats], o.warehouse)
			low = [m for m in mats if flt(stock.get(m.item)) < flt(m.par_level) * 0.5]
			if low:
				out.append({"icon": "package", "tone": "bad", "title": _("{0} materials below half their par level").format(len(low)),
							"detail": ", ".join(m.item_name for m in low[:4]) + (" ..." if len(low) > 4 else ""),
							"action": "purchasing", "label": _("Request stock")})
		except Exception:
			pass
	voids = frappe.db.sql("""select count(*), coalesce(sum(amount),0) from `tabRPOS Audit Log` where outlet=%(outlet)s
		and log_type in ('Item Void','Order Cancel') and date(creation)=%(today)s""", p)[0]
	if cint(voids[0]) >= 3:
		out.append({"icon": "slash", "tone": "warn", "title": _("{0} voids and cancels today").format(cint(voids[0])),
					"detail": _("{0} written off. See who and why in Voids & discounts.").format(frappe.format_value(voids[1], {"fieldtype": "Currency"})),
					"action": "reports", "label": _("Open report")})
	if food_pct is not None and food_pct > FOOD_COST_TARGET:
		out.append({"icon": "chart", "tone": "warn", "title": _("Food cost {0}% vs target {1}%").format(round(food_pct, 1), FOOD_COST_TARGET),
					"detail": _("Over the last 28 days. Menu engineering shows which dishes to reprice."),
					"action": "reports", "label": _("Menu engineering")})
	return out


@frappe.whitelist()
def floor_today(floor=None):
	"""Side panel numbers for one floor (or all floors) today: revenue per seat-hour, dwell, turns, average check."""
	_staff(None, WAITER)
	o = _outlet()
	today = nowdate()
	cond = "and t.floor=%(floor)s" if floor else ""
	p = {"outlet": o.name, "today": today, "floor": floor}
	r = frappe.db.sql(
		f"""select count(*) bills, coalesce(sum({NET}),0) net,
		avg(timestampdiff(minute, o.creation, timestamp(b.posting_date, b.posting_time))) dwell
		from `tabRPOS Bill` b join `tabRPOS Order` o on o.name=b.`order` join `tabRPOS Table` t on t.name=o.`table`
		where b.outlet=%(outlet)s and b.status='Paid' and b.posting_date=%(today)s and b.order_type='Dine-in' {cond}""",
		p, as_dict=True)[0]
	tables = frappe.db.sql(f"""select count(*), coalesce(sum(capacity),0) from `tabRPOS Table` t
		where t.outlet=%(outlet)s and t.disabled=0 {cond}""", p)[0]
	now = now_datetime()
	open_hours = max(1.0, now.hour + now.minute / 60 - 11)  # service from 11:00
	reserved = frappe.get_all("RPOS Table", filters={"outlet": o.name, "disabled": 0, "status": "Reserved", **({"floor": floor} if floor else {})},
							  fields=["name", "table_name", "capacity", "floor"], limit=8)
	fnames = dict(frappe.get_all("RPOS Floor", filters={"outlet": o.name}, fields=["name", "floor_name"], as_list=True))
	for t in reserved:
		t.floor_name = fnames.get(t.floor)
	bills = cint(r.bills)
	return {
		"revenue_seat_hour": flt(r.net) / (cint(tables[1]) or 1) / open_hours,
		"dwell": cint(r.dwell),
		"turns": bills / (cint(tables[0]) or 1),
		"avg_check": flt(r.net) / bills if bills else 0,
		"revenue": flt(r.net),
		"bills": bills,
		"reserved": reserved,
	}

