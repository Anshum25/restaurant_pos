"""Operational reports added with the blueprint modules (registered in reports.py): deliveries (M6), reservations
(M8), staff operations (M9)."""

import frappe
from frappe import _
from frappe.utils import cint, flt

from restaurant_pos.reports_ops import _outlets, _pct, _sql


def _table_ready(dt):
	return frappe.db.table_exists(dt)


# =========================================================================== M6 deliveries
def _r_deliveries(o, f, t, fv=None):
	if not _table_ready("RPOS Delivery Assignment"):
		return {"kpis": [], "note": _("Run bench migrate to finish installing delivery management.")}
	p = {"o": _outlets(o, fv), "f": f, "t": t}
	rows = _sql("""select a.name, a.order, a.status, a.rider, a.partner, a.zone, a.minutes, a.late, a.cash_collected, a.cash_handed_in,
		a.fail_reason, a.ordered_at, a.delivered_at, a.proof_method, hour(a.ordered_at) h, o.delivery_charge
		from `tabRPOS Delivery Assignment` a left join `tabRPOS Order` o on o.name=a.order
		where a.outlet in %(o)s and date(a.ordered_at) between %(f)s and %(t)s""", p)
	riders = dict(frappe.db.sql("select name, rider_name from `tabRPOS Rider`"))
	zones = dict(frappe.db.sql("select name, zone_name from `tabRPOS Delivery Zone`"))
	done = [r for r in rows if r.status == "Delivered"]
	failed = [r for r in rows if r.status in ("Failed", "Returned")]
	mins = [cint(r.minutes) for r in done if r.minutes is not None]
	by_rider, by_zone, by_hour = {}, {}, {}
	for r in rows:
		k = riders.get(r.rider) or r.partner or _("Not assigned")
		x = by_rider.setdefault(k, {"n": 0, "done": 0, "failed": 0, "mins": [], "late": 0, "cash": 0.0, "out": 0.0})
		x["n"] += 1
		if r.status == "Delivered":
			x["done"] += 1
			x["late"] += cint(r.late)
			if r.minutes is not None:
				x["mins"].append(cint(r.minutes))
			x["cash"] += flt(r.cash_collected)
			if not r.cash_handed_in:
				x["out"] += flt(r.cash_collected)
		elif r.status in ("Failed", "Returned"):
			x["failed"] += 1
		z = by_zone.setdefault(zones.get(r.zone) or _("No zone"), {"n": 0, "charge": 0.0, "mins": []})
		z["n"] += 1
		z["charge"] += flt(r.delivery_charge)
		if r.status == "Delivered" and r.minutes is not None:
			z["mins"].append(cint(r.minutes))
			by_hour.setdefault(cint(r.h), []).append(cint(r.minutes))
	avg = lambda xs: round(sum(xs) / len(xs), 1) if xs else None  # noqa: E731
	orders = [r.order for r in rows]
	complaints = _sql("""select name, creation, `order`, rating, comment, status from `tabRPOS Feedback` where kind='Complaint'
		and `order` in %(orders)s order by creation desc""", {"orders": tuple(orders) or ("",)})
	return {
		"kpis": [{"label": _("Deliveries"), "value": len(rows), "type": "int"},
				 {"label": _("Delivered"), "value": len(done), "type": "int"},
				 {"label": _("Average minutes order to door"), "value": avg(mins) or 0, "type": "float"},
				 {"label": _("On time"), "value": _pct(len(done) - sum(cint(r.late) for r in done), len(done)), "type": "pct"},
				 {"label": _("Failed or returned"), "value": len(failed), "type": "int"},
				 {"label": _("Complaints"), "value": len(complaints), "type": "int"},
				 {"label": _("Cash with riders"), "value": sum(x["out"] for x in by_rider.values()), "type": "currency"},
				 {"label": _("Delivery charges"), "value": sum(z["charge"] for z in by_zone.values()), "type": "currency"}],
		"charts": [{"title": _("Average delivery minutes by hour ordered"), "rows": [{"label": f"{h:02d}:00", "value": avg(v)} for h, v in sorted(by_hour.items())]}],
		"tables": [
			{"title": _("Riders: workload and time"), "columns": [_("Rider / partner"), _("Deliveries"), _("Delivered"), _("Failed"), _("Avg minutes"),
																_("Late"), _("Cash collected"), _("Not handed in")],
			 "types": ["text", "int", "int", "int", "float", "int", "currency", "currency"],
			 "rows": sorted(([k, x["n"], x["done"], x["failed"], avg(x["mins"]), x["late"], x["cash"], x["out"]] for k, x in by_rider.items()),
							key=lambda r: -r[1])},
			{"title": _("Zones"), "columns": [_("Zone"), _("Deliveries"), _("Charges"), _("Avg minutes")], "types": ["text", "int", "currency", "float"],
			 "rows": [[k, z["n"], z["charge"], avg(z["mins"])] for k, z in sorted(by_zone.items(), key=lambda x: -x[1]["n"])]},
			{"title": _("Failed and returned"), "columns": [_("Delivery"), _("Order"), _("Status"), _("Rider"), _("What happened")],
			 "types": ["text", "text", "text", "text", "text"],
			 "rows": [[r.name, r.order, _(r.status), riders.get(r.rider) or r.partner, r.fail_reason] for r in failed]},
			{"title": _("Complaints about delivery orders"), "columns": [_("Feedback"), _("Date"), _("Order"), _("Rating"), _("Comment"), _("Status")],
			 "types": ["text", "datetime", "text", "int", "text", "text"],
			 "rows": [[c.name, c.creation, c.order, c.rating, c.comment, _(c.status)] for c in complaints]},
		],
		"note": _("Minutes run from the order to the door. Late = after the zone's promised minutes. Cash not handed in: collected at "
				  "the door, not yet given to the cashier (Deliveries > Cash handed in)."),
	}


# =========================================================================== M8 reservations & waitlist
def _r_reservations(o, f, t, fv=None):
	from restaurant_pos import reservations_core as core

	p = {"o": _outlets(o, fv), "f": f, "t": t}
	dep = frappe.get_meta("RPOS Reservation").has_field("deposit_status")
	rows = _sql(f"""select r.name, r.guest_name, r.party_size, r.status, coalesce(nullif(r.channel, ''), 'Direct') channel,
		r.start_time, dayofweek(r.start_time) wd, r.order, ob.grand_total spend
		{", r.deposit_amount, r.deposit_status" if dep else ", 0 deposit_amount, '' deposit_status"}
		from `tabRPOS Reservation` r
		left join (select `order`, sum(grand_total) grand_total from `tabRPOS Bill` where status='Paid' group by `order`) ob on ob.`order`=r.order
		where r.outlet in %(o)s and date(r.start_time) between %(f)s and %(t)s""", p)
	tot = core.rates(rows)
	by_ch, by_wd = {}, {}
	days = [_("Sunday"), _("Monday"), _("Tuesday"), _("Wednesday"), _("Thursday"), _("Friday"), _("Saturday")]
	for r in rows:
		by_ch.setdefault(r.channel, []).append(r)
		by_wd.setdefault(cint(r.wd), []).append(r)
	spend = [flt(r.spend) for r in rows if r.spend]
	deps = {}
	for r in rows:
		if r.deposit_status:
			x = deps.setdefault(r.deposit_status, [0, 0.0])
			x[0] += 1
			x[1] += flt(r.deposit_amount)
	wl = _sql("""select name, guest_name, party_size, status, quoted_minutes, creation, seated_on,
		timestampdiff(minute, creation, coalesce(seated_on, modified)) waited from `tabRPOS Waitlist`
		where outlet in %(o)s and date(creation) between %(f)s and %(t)s and ifnull(is_demo, 0)=0""", p) \
		if frappe.get_meta("RPOS Waitlist").has_field("quoted_minutes") else []
	seated = [w for w in wl if w.status == "Seated"]
	quoted = [w for w in seated if w.quoted_minutes is not None]
	avg = lambda xs: round(sum(xs) / len(xs), 1) if xs else 0  # noqa: E731
	line = lambda k, rs: [k, *(lambda x: [x["bookings"], x["came"], x["conversion"], x["no_show"], x["no_show_rate"], x["cancelled"]])(core.rates(rs)),  # noqa: E731
						  sum(cint(r.party_size) for r in rs if r.status in core.CAME)]
	cols = [_("Bookings"), _("Came"), _("Conversion %"), _("No-shows"), _("No-show %"), _("Cancelled"), _("Covers")]
	types = ["int", "int", "pct", "int", "pct", "int", "int"]
	return {
		"kpis": [{"label": _("Bookings"), "value": tot["bookings"], "type": "int"},
				 {"label": _("Converted (came)"), "value": tot["conversion"], "type": "pct"},
				 {"label": _("No-show rate"), "value": tot["no_show_rate"], "type": "pct"},
				 {"label": _("Cancelled"), "value": tot["cancel_rate"], "type": "pct"},
				 {"label": _("Average spend per booking"), "value": avg(spend), "type": "currency"},
				 {"label": _("Deposits held"), "value": (deps.get("Held") or [0, 0])[1], "type": "currency"},
				 {"label": _("Deposits kept (forfeited)"), "value": (deps.get("Forfeited") or [0, 0])[1], "type": "currency"},
				 {"label": _("Walk-ins seated from the queue"), "value": len(seated), "type": "int"},
				 {"label": _("Average real wait (min)"), "value": avg([cint(w.waited) for w in seated]), "type": "float"},
				 {"label": _("Average wait quoted (min)"), "value": avg([cint(w.quoted_minutes) for w in quoted]), "type": "float"}],
		"charts": [{"title": _("No-show % by weekday"), "rows": [{"label": days[d - 1], "value": core.rates(rs)["no_show_rate"]} for d, rs in sorted(by_wd.items())]}],
		"tables": [
			{"title": _("By channel"), "columns": [_("Channel"), *cols], "types": ["text", *types],
			 "rows": [line(k, rs) for k, rs in sorted(by_ch.items(), key=lambda x: -len(x[1]))]},
			{"title": _("By weekday"), "columns": [_("Weekday"), *cols], "types": ["text", *types],
			 "rows": [line(days[d - 1], rs) for d, rs in sorted(by_wd.items())]},
			{"title": _("Deposits"), "columns": [_("Status"), _("Bookings"), _("Amount")], "types": ["text", "int", "currency"],
			 "rows": [[_(k), v[0], v[1]] for k, v in deps.items()]},
			{"title": _("No-shows"), "columns": [_("Booking"), _("Guest"), _("Time"), _("Covers"), _("Channel"), _("Deposit")],
			 "types": ["text", "text", "datetime", "int", "text", "text"],
			 "rows": [[r.name, r.guest_name, r.start_time, r.party_size, r.channel, f"{flt(r.deposit_amount)} {_(r.deposit_status)}" if r.deposit_status else ""]
					  for r in rows if r.status == "No-show"]},
			{"title": _("Waitlist: quoted against real wait"), "columns": [_("Guest"), _("Party"), _("Joined"), _("Status"), _("Quoted min"), _("Waited min"), _("Off by")],
			 "types": ["text", "int", "datetime", "text", "int", "int", "int"],
			 "rows": [[w.guest_name, w.party_size, w.creation, _(w.status), w.quoted_minutes, w.waited,
					   (cint(w.waited) - cint(w.quoted_minutes)) if w.quoted_minutes is not None and w.status == "Seated" else None] for w in wl]},
		],
		"note": _("Conversion = bookings that arrived, were seated or completed, of all bookings. No-show % leaves cancelled bookings out. "
				  "Spend = paid bills of the booking's order. Waitlist: the wait quoted when the party joined against the minutes until seated."),
	}


# =========================================================================== M9 staff operations
def _staff_names():
	return dict(frappe.db.sql("select name, staff_name from `tabRPOS Staff`"))


def _r_checklists(o, f, t, fv=None):
	from restaurant_pos import staffops_core as core

	if not _table_ready("RPOS Checklist Run"):
		return {"kpis": [], "note": _("Run bench migrate to finish installing staff operations.")}
	p = {"o": _outlets(o, fv), "f": f, "t": t}
	runs = _sql("""select name, title, kind, run_date, status, late, score, issues, completed_by, verified_by, needs_verification
		from `tabRPOS Checklist Run` where outlet in %(o)s and run_date between %(f)s and %(t)s order by run_date""", p)
	tot = core.completion(runs)
	by_kind, by_title, by_day = {}, {}, {}
	for r in runs:
		by_kind.setdefault(r.kind or _("Other"), []).append(r)
		by_title.setdefault(r.title, []).append(r)
		by_day.setdefault(str(r.run_date), []).append(r)
	fails = _sql("""select r.run_date, r.title, i.task, i.result, i.value, i.unit, i.min_value, i.max_value, i.critical, i.note
		from `tabRPOS Checklist Run Item` i join `tabRPOS Checklist Run` r on r.name=i.parent
		where r.outlet in %(o)s and r.run_date between %(f)s and %(t)s and (i.result='No' or i.out_of_range=1)
		order by i.critical desc, r.run_date desc limit 300""", p)
	names = _staff_names()
	who = {}
	for r in runs:
		if r.completed_by:
			who[names.get(r.completed_by, r.completed_by)] = who.get(names.get(r.completed_by, r.completed_by), 0) + 1
	scored = [flt(r.score) for r in runs if r.status in ("Done", "Done with Issues")]
	line = lambda k, rs: [k, *(lambda c: [c["runs"], c["done"], c["completion"], c["late"], c["missed"], c["with_issues"]])(core.completion(rs))]  # noqa: E731
	cols, types = [_("Runs"), _("Done"), _("Completion %"), _("Late"), _("Missed"), _("With issues")], ["int", "int", "pct", "int", "int", "int"]
	return {
		"kpis": [{"label": _("Checklists due"), "value": tot["runs"], "type": "int"},
				 {"label": _("Completion"), "value": tot["completion"], "type": "pct"},
				 {"label": _("Done late"), "value": tot["late"], "type": "int"},
				 {"label": _("Missed"), "value": tot["missed"], "type": "int"},
				 {"label": _("Done with issues"), "value": tot["with_issues"], "type": "int"},
				 {"label": _("Average tasks passed"), "value": round(sum(scored) / len(scored), 1) if scored else 0, "type": "pct"},
				 {"label": _("Failed critical tasks"), "value": sum(1 for x in fails if x.critical), "type": "int"},
				 {"label": _("Waiting for verification"), "value": sum(1 for r in runs if r.needs_verification and not r.verified_by and r.status != "Missed"), "type": "int"}],
		"charts": [{"title": _("Completion % by day"), "rows": [{"label": d, "value": core.completion(rs)["completion"]} for d, rs in sorted(by_day.items())]}],
		"tables": [
			{"title": _("By kind"), "columns": [_("Kind"), *cols], "types": ["text", *types], "rows": [line(_(k), rs) for k, rs in sorted(by_kind.items())]},
			{"title": _("By checklist"), "columns": [_("Checklist"), *cols], "types": ["text", *types], "rows": [line(k, rs) for k, rs in sorted(by_title.items())]},
			{"title": _("Failed tasks and readings out of range"), "columns": [_("Date"), _("Checklist"), _("Task"), _("Result"), _("Reading"), _("Allowed"), _("Critical"), _("Note")],
			 "types": ["date", "text", "text", "text", "text", "text", "text", "text"],
			 "rows": [[x.run_date, x.title, x.task, _(x.result or ""), f"{x.value} {x.unit or ''}" if x.value is not None else "",
					   f"{x.min_value}-{x.max_value}" if (x.min_value or x.max_value) else "", _("Yes") if x.critical else "", x.note] for x in fails]},
			{"title": _("Done by"), "columns": [_("Staff"), _("Checklists")], "types": ["text", "int"], "rows": sorted(([k, v] for k, v in who.items()), key=lambda r: -r[1])},
		],
		"note": _("Completion = runs done (with or without issues) of all runs due. Late = finished after the due time. Missed = still "
				  "open the next day. A No, or a reading outside the allowed range, is an issue."),
	}


def _r_attendance(o, f, t, fv=None):
	if not _table_ready("RPOS Attendance"):
		return {"kpis": [], "note": _("Run bench migrate to finish installing staff operations.")}
	p = {"o": _outlets(o, fv), "f": f, "t": t}
	att = _sql("""select staff, att_date, status, worked_minutes, late_minutes, early_minutes, overtime_minutes, roster_shift, clock_in, clock_out, source
		from `tabRPOS Attendance` where outlet in %(o)s and att_date between %(f)s and %(t)s""", p)
	ros = _sql("""select staff, shift_date, start_time, end_time, break_minutes from `tabRPOS Roster Shift`
		where outlet in %(o)s and shift_date between %(f)s and %(t)s and status='Published'""", p)
	leave = _sql("""select staff, leave_type, from_date, to_date, days, status from `tabRPOS Leave Request`
		where outlet in %(o)s and from_date <= %(t)s and to_date >= %(f)s and status in ('Approved', 'Pending')""", p)
	from restaurant_pos.staffops_core import shift_window
	names = _staff_names()
	per = {}
	blank = lambda: {"days": 0, "late": 0, "late_min": 0, "absent": 0, "leave": 0, "worked": 0, "over": 0, "early": 0, "planned": 0, "half": 0, "open": 0}  # noqa: E731
	for a in att:
		x = per.setdefault(a.staff, blank())
		if a.status in ("Present", "Late", "Half Day"):
			x["days"] += 1
		x["late"] += 1 if a.status == "Late" else 0
		x["half"] += 1 if a.status == "Half Day" else 0
		x["absent"] += 1 if a.status == "Absent" else 0
		x["leave"] += 1 if a.status == "On Leave" else 0
		x["late_min"] += cint(a.late_minutes)
		x["early"] += cint(a.early_minutes)
		x["worked"] += cint(a.worked_minutes)
		x["over"] += cint(a.overtime_minutes)
		x["open"] += 1 if a.clock_in and not a.clock_out else 0
	for r in ros:
		s, e = shift_window(r.shift_date, r.start_time, r.end_time)
		per.setdefault(r.staff, blank())["planned"] += int((e - s).total_seconds() // 60) - cint(r.break_minutes)
	h = lambda m: round(m / 60, 1)  # noqa: E731
	tw, tp = sum(x["worked"] for x in per.values()), sum(x["planned"] for x in per.values())
	by_day = {}
	for a in att:
		by_day.setdefault(str(a.att_date), [0, 0])
		by_day[str(a.att_date)][0] += cint(a.worked_minutes)
		by_day[str(a.att_date)][1] += 1 if a.status == "Late" else 0
	return {
		"kpis": [{"label": _("Hours worked"), "value": h(tw), "type": "float"},
				 {"label": _("Hours rostered"), "value": h(tp), "type": "float"},
				 {"label": _("Worked of rostered"), "value": _pct(tw, tp), "type": "pct"},
				 {"label": _("Late arrivals"), "value": sum(x["late"] for x in per.values()), "type": "int"},
				 {"label": _("Absences"), "value": sum(x["absent"] for x in per.values()), "type": "int"},
				 {"label": _("Overtime hours"), "value": h(sum(x["over"] for x in per.values())), "type": "float"},
				 {"label": _("Leave days in the period"), "value": sum(flt(lv.days) for lv in leave if lv.status == "Approved"), "type": "float"},
				 {"label": _("Missing clock-outs"), "value": sum(x["open"] for x in per.values()), "type": "int"}],
		"charts": [{"title": _("Hours worked by day"), "rows": [{"label": d, "value": h(v[0])} for d, v in sorted(by_day.items())]}],
		"tables": [
			{"title": _("By staff"), "columns": [_("Staff"), _("Days present"), _("Late"), _("Late minutes"), _("Left early min"), _("Half days"), _("Absent"), _("On leave"),
											   _("Hours rostered"), _("Hours worked"), _("Overtime hours")],
			 "types": ["text", "int", "int", "int", "int", "int", "int", "int", "float", "float", "float"],
			 "rows": sorted(([names.get(k, k), x["days"], x["late"], x["late_min"], x["early"], x["half"], x["absent"], x["leave"], h(x["planned"]), h(x["worked"]), h(x["over"])]
							 for k, x in per.items()), key=lambda r: r[0] or "")},
			{"title": _("Leave"), "columns": [_("Staff"), _("Type"), _("From"), _("To"), _("Days"), _("Status")], "types": ["text", "text", "date", "date", "float", "text"],
			 "rows": [[names.get(lv.staff, lv.staff), _(lv.leave_type), lv.from_date, lv.to_date, lv.days, _(lv.status)] for lv in leave]},
			{"title": _("Late and absent"), "columns": [_("Date"), _("Staff"), _("Status"), _("Late min"), _("Clock in"), _("Clock out")],
			 "types": ["date", "text", "text", "int", "datetime", "datetime"],
			 "rows": [[a.att_date, names.get(a.staff, a.staff), _(a.status), a.late_minutes, a.clock_in, a.clock_out]
					  for a in sorted(att, key=lambda a: str(a.att_date), reverse=True) if a.status in ("Late", "Absent", "Half Day")][:300]},
		],
		"note": _("From POS clock-in / out (Service > Tasks > Time clock) against published roster shifts. Late = after the grace minutes "
				  "in Settings; overtime counts after the set minutes past the shift end. Absent: rostered, no clock-in (daily job)."),
	}


def _r_maintenance(o, f, t, fv=None):
	if not _table_ready("RPOS Maintenance Log"):
		return {"kpis": [], "note": _("Run bench migrate to finish installing staff operations.")}
	p = {"o": _outlets(o, fv), "f": f, "t": t}
	jobs = _sql("""select m.name, m.equipment, e.equipment_name, e.category, m.kind, m.priority, m.status, m.reported_on, m.done_on, m.downtime_hours,
		m.cost, m.issue, m.work_done from `tabRPOS Maintenance Log` m left join `tabRPOS Equipment` e on e.name=m.equipment
		where m.outlet in %(o)s and date(m.reported_on) between %(f)s and %(t)s order by m.reported_on desc""", p)
	inc = _sql("""select name, incident_type, severity, status, occurred_at, description, root_cause, corrective_action, closed_on
		from `tabRPOS Incident` where outlet in %(o)s and date(occurred_at) between %(f)s and %(t)s order by occurred_at desc""", p)
	due = _sql("""select equipment_name, category, next_service, status from `tabRPOS Equipment` where outlet in %(o)s and status!='Retired'
		and next_service is not null and next_service <= date_add(%(t)s, interval 14 day) order by next_service""", p)
	by_eq, by_type = {}, {}
	for j in jobs:
		x = by_eq.setdefault(j.equipment_name or j.equipment, {"jobs": 0, "breakdowns": 0, "down": 0.0, "cost": 0.0, "cat": j.category})
		x["jobs"] += 1
		x["breakdowns"] += 1 if j.kind == "Breakdown" else 0
		x["down"] += flt(j.downtime_hours)
		x["cost"] += flt(j.cost)
	for i in inc:
		x = by_type.setdefault(i.incident_type, {"n": 0, "high": 0, "open": 0})
		x["n"] += 1
		x["high"] += 1 if i.severity in ("High", "Critical") else 0
		x["open"] += 1 if i.status != "Closed" else 0
	fixed = [j for j in jobs if j.status == "Done" and j.kind in ("Breakdown", "Repair") and j.downtime_hours is not None]
	return {
		"kpis": [{"label": _("Maintenance jobs"), "value": len(jobs), "type": "int"},
				 {"label": _("Breakdowns"), "value": sum(1 for j in jobs if j.kind == "Breakdown"), "type": "int"},
				 {"label": _("Still open"), "value": sum(1 for j in jobs if j.status in ("Reported", "In Progress")), "type": "int"},
				 {"label": _("Average hours to fix"), "value": round(sum(flt(j.downtime_hours) for j in fixed) / len(fixed), 1) if fixed else 0, "type": "float"},
				 {"label": _("Repair cost"), "value": sum(flt(j.cost) for j in jobs), "type": "currency"},
				 {"label": _("Incidents"), "value": len(inc), "type": "int"},
				 {"label": _("High / critical incidents"), "value": sum(1 for i in inc if i.severity in ("High", "Critical")), "type": "int"},
				 {"label": _("Incidents open"), "value": sum(1 for i in inc if i.status != "Closed"), "type": "int"}],
		"tables": [
			{"title": _("By equipment"), "columns": [_("Equipment"), _("Category"), _("Jobs"), _("Breakdowns"), _("Hours out of use"), _("Cost")],
			 "types": ["text", "text", "int", "int", "float", "currency"],
			 "rows": sorted(([k, _(x["cat"] or ""), x["jobs"], x["breakdowns"], round(x["down"], 1), x["cost"]] for k, x in by_eq.items()), key=lambda r: -r[5])},
			{"title": _("Planned service due (next 14 days and overdue)"), "columns": [_("Equipment"), _("Category"), _("Due"), _("Status")],
			 "types": ["text", "text", "date", "text"], "rows": [[d.equipment_name, _(d.category or ""), d.next_service, _(d.status)] for d in due]},
			{"title": _("Jobs"), "columns": [_("Job"), _("Equipment"), _("Kind"), _("Priority"), _("Status"), _("Reported"), _("Fixed"), _("Cost"), _("Problem")],
			 "types": ["text", "text", "text", "text", "text", "datetime", "datetime", "currency", "text"],
			 "rows": [[j.name, j.equipment_name, _(j.kind), _(j.priority), _(j.status), j.reported_on, j.done_on, j.cost, j.issue] for j in jobs[:300]]},
			{"title": _("Incidents by type"), "columns": [_("Type"), _("Incidents"), _("High / critical"), _("Open")], "types": ["text", "int", "int", "int"],
			 "rows": [[_(k), x["n"], x["high"], x["open"]] for k, x in sorted(by_type.items(), key=lambda x: -x[1]["n"])]},
			{"title": _("Incidents"), "columns": [_("Incident"), _("When"), _("Type"), _("Severity"), _("Status"), _("What happened"), _("Corrective action")],
			 "types": ["text", "datetime", "text", "text", "text", "text", "text"],
			 "rows": [[i.name, i.occurred_at, _(i.incident_type), _(i.severity), _(i.status), i.description, i.corrective_action] for i in inc[:300]]},
		],
		"note": _("Hours to fix: breakdown or repair reported until marked done. Planned service jobs are raised by the daily job ahead of the due date."),
	}


# =========================================================================== M10 head office
def _r_outlet_rollup(o, f, t, fv=None):
	"""Sales, bills, discounts, voids and purchases by brand, region, zone and outlet."""
	from restaurant_pos import multioutlet, multioutlet_core as core

	p = {"o": _outlets(o, fv) if (fv or {}).get("outlet") else _outlets(o, {"outlet": "__all__"}), "f": f, "t": t}
	sales = {r.outlet: r for r in _sql("""select outlet, sum(net_total) sales, count(*) bills, sum(discount_amount) discounts, sum(tax_amount) tax
		from `tabRPOS Bill` where status='Paid' and outlet in %(o)s and posting_date between %(f)s and %(t)s group by outlet""", p)}
	voids = dict(frappe.db.sql("""select outlet, sum(amount) from `tabRPOS Audit Log` where log_type in ('Void', 'Item Void') and outlet in %(o)s
		and date(creation) between %(f)s and %(t)s group by outlet""", p))
	buys = dict(frappe.db.sql("""select outlet, sum(grand_total) from `tabRPOS Purchase` where status!='Cancelled' and outlet in %(o)s
		and order_date between %(f)s and %(t)s group by outlet""", p))
	moves = {}
	if _table_ready("RPOS Stock Transfer"):
		for r in _sql("""select from_outlet, to_outlet, transfer_value, variance_value from `tabRPOS Stock Transfer`
			where status in ('Dispatched', 'Received', 'Received with Variance') and date(dispatched_on) between %(f)s and %(t)s""", p):
			moves.setdefault(r.from_outlet, [0, 0, 0])[0] += flt(r.transfer_value)
			moves.setdefault(r.to_outlet, [0, 0, 0])[1] += flt(r.transfer_value)
			moves.setdefault(r.to_outlet, [0, 0, 0])[2] += flt(r.variance_value)
	names = dict(frappe.db.sql("select name, outlet_name from `tabRPOS Outlet`"))
	rows = []
	for x in p["o"]:
		s = sales.get(x) or {}
		m = moves.get(x) or [0, 0, 0]
		rows.append({"outlet": x, "sales": flt(s.get("sales")), "bills": cint(s.get("bills")), "discounts": flt(s.get("discounts")), "voids": flt(voids.get(x)),
					 "purchases": flt(buys.get(x)), "sent": m[0], "received": m[1], "variance": m[2]})
	meta = multioutlet.outlet_meta()
	level = (fv or {}).get("level") or "region"
	groups = core.rollup(rows, meta, level)
	label = {"brand": _("Brand"), "region": _("Region"), "area_zone": _("Zone"), "outlet": _("Outlet")}[level]
	cols = [_("Outlets"), _("Net sales"), _("Bills"), _("Average bill"), _("Discounts"), _("Discount %"), _("Voids"), _("Purchases"), _("Purchases % of sales"),
			_("Transfers out"), _("Transfers in"), _("Transfer variance")]
	types = ["int", "currency", "int", "currency", "currency", "pct", "currency", "currency", "pct", "currency", "currency", "currency"]
	line = lambda k, g: [k, g["outlets"], g.get("sales", 0), g.get("bills", 0), (g.get("sales", 0) / g["bills"]) if g.get("bills") else 0, g.get("discounts", 0),  # noqa: E731
						 _pct(g.get("discounts", 0), g.get("sales", 0) + g.get("discounts", 0)), g.get("voids", 0), g.get("purchases", 0), _pct(g.get("purchases", 0), g.get("sales", 0)),
						 g.get("sent", 0), g.get("received", 0), g.get("variance", 0)]
	tot = {k: sum(r[k] for r in rows) for k in ("sales", "bills", "discounts", "voids", "purchases", "variance")}
	return {
		"kpis": [{"label": _("Outlets"), "value": len(rows), "type": "int"}, {"label": _("Net sales"), "value": tot["sales"], "type": "currency"},
				 {"label": _("Bills"), "value": tot["bills"], "type": "int"}, {"label": _("Discounts"), "value": tot["discounts"], "type": "currency"},
				 {"label": _("Voids"), "value": tot["voids"], "type": "currency"}, {"label": _("Purchases"), "value": tot["purchases"], "type": "currency"},
				 {"label": _("Transfer variance"), "value": tot["variance"], "type": "currency"}],
		"charts": [{"title": _("Net sales by {0}").format(label.lower()), "rows": [{"label": g["key"] or _("Not set"), "value": g.get("sales", 0)} for g in groups]}],
		"tables": [
			{"title": _("By {0}").format(label.lower()), "columns": [label, *cols], "types": ["text", *types],
			 "rows": [line((names.get(g["key"]) if level == "outlet" else g["key"]) or _("Not set"), g) for g in groups]},
			{"title": _("Every outlet"), "columns": [_("Outlet"), _("Brand"), _("Region"), _("Zone"), *cols[1:]], "types": ["text", "text", "text", "text", *types[1:]],
			 "rows": [[names.get(r["outlet"]), *((meta.get(r["outlet"]) or {}).get(k) or "" for k in ("brand", "region", "area_zone")),
					   *line("", dict(r, outlets=1))[2:]] for r in sorted(rows, key=lambda r: -r["sales"])]},
		],
		"note": _("Group outlets under Masters > Brands, regions & zones. The outlet filter of every report also offers a brand, region or zone. "
				  "Voids from the audit log; purchases are orders placed in the period."),
	}


def _r_transfers(o, f, t, fv=None):
	if not _table_ready("RPOS Stock Transfer"):
		return {"kpis": [], "note": _("Run bench migrate to finish installing head office features.")}
	outs = _outlets(o, fv)
	p = {"o": outs, "f": f, "t": t}
	rows = _sql("""select name, kind, from_outlet, to_outlet, status, date(creation) d, dispatched_on, received_on, transfer_value, variance_value, decision_note
		from `tabRPOS Stock Transfer` where (from_outlet in %(o)s or to_outlet in %(o)s) and date(creation) between %(f)s and %(t)s order by creation desc""", p)
	items = _sql("""select i.item_name, i.uom, sum(i.qty_sent) sent, sum(i.qty_received) got, sum(i.variance_qty) var, sum(i.variance_qty * i.rate) var_val
		from `tabRPOS Stock Transfer Item` i join `tabRPOS Stock Transfer` s on s.name=i.parent
		where (s.from_outlet in %(o)s or s.to_outlet in %(o)s) and date(s.creation) between %(f)s and %(t)s and s.status in ('Received', 'Received with Variance')
		group by i.item, i.item_name, i.uom order by var_val desc""", p)
	names = dict(frappe.db.sql("select name, outlet_name from `tabRPOS Outlet`"))
	lanes = {}
	for r in rows:
		if r.status in ("Dispatched", "Received", "Received with Variance"):
			k = f"{names.get(r.from_outlet)} -> {names.get(r.to_outlet)}"
			x = lanes.setdefault(k, [0, 0.0, 0.0, []])
			x[0] += 1
			x[1] += flt(r.transfer_value)
			x[2] += flt(r.variance_value)
			if r.dispatched_on and r.received_on:
				x[3].append((r.received_on - r.dispatched_on).total_seconds() / 3600)
	return {
		"kpis": [{"label": _("Transfers"), "value": len(rows), "type": "int"},
				 {"label": _("Value moved"), "value": sum(flt(r.transfer_value) for r in rows if r.status not in ("Rejected", "Cancelled")), "type": "currency"},
				 {"label": _("In transit now"), "value": sum(flt(r.transfer_value) for r in rows if r.status == "Dispatched"), "type": "currency"},
				 {"label": _("Short / damaged"), "value": sum(flt(r.variance_value) for r in rows), "type": "currency"},
				 {"label": _("Waiting approval"), "value": sum(1 for r in rows if r.status == "Requested"), "type": "int"},
				 {"label": _("Central kitchen supply"), "value": sum(flt(r.transfer_value) for r in rows if r.kind == "Central kitchen supply"), "type": "currency"}],
		"tables": [
			{"title": _("Routes"), "columns": [_("From -> to"), _("Transfers"), _("Value"), _("Variance"), _("Avg hours in transit")], "types": ["text", "int", "currency", "currency", "float"],
			 "rows": [[k, x[0], x[1], x[2], round(sum(x[3]) / len(x[3]), 1) if x[3] else None] for k, x in sorted(lanes.items(), key=lambda y: -y[1][1])]},
			{"title": _("Items received"), "columns": [_("Item"), _("Unit"), _("Sent"), _("Received"), _("Short / damaged"), _("Variance value")],
			 "types": ["text", "text", "float", "float", "float", "currency"], "rows": [[i.item_name, i.uom, i.sent, i.got, i.var, i.var_val] for i in items]},
			{"title": _("Transfers"), "columns": [_("Transfer"), _("Date"), _("Kind"), _("From"), _("To"), _("Status"), _("Value"), _("Variance"), _("Note")],
			 "types": ["text", "date", "text", "text", "text", "text", "currency", "currency", "text"],
			 "rows": [[r.name, r.d, _(r.kind), names.get(r.from_outlet), names.get(r.to_outlet), _(r.status), r.transfer_value, r.variance_value, r.decision_note] for r in rows[:300]]},
		],
		"note": _("Stock leaves the sending outlet into goods in transit at dispatch and reaches the receiving outlet when counted in; "
				  "what is short or damaged is written off from transit."),
	}


def _r_master_changes(o, f, t, fv=None):
	p = {"f": f, "t": t}
	rows = _sql("""select creation, outlet, staff, reason, details from `tabRPOS Audit Log` where log_type in ('Master Data Change', 'Menu Publication', 'Menu Override')
		and date(creation) between %(f)s and %(t)s order by creation desc limit 2000""", p)
	names = _staff_names()
	by_dt, by_who = {}, {}
	for r in rows:
		dt = (r.reason or "").split(":")[0] or _("Other")
		by_dt[dt] = by_dt.get(dt, 0) + 1
		w = names.get(r.staff) or (r.details or "").split(" · ")[0]
		by_who[w] = by_who.get(w, 0) + 1
	return {
		"kpis": [{"label": _("Changes"), "value": len(rows), "type": "int"}, {"label": _("Records touched"), "value": len({r.reason for r in rows}), "type": "int"},
				 {"label": _("People"), "value": len(by_who), "type": "int"}],
		"tables": [
			{"title": _("By record type"), "columns": [_("Type"), _("Changes")], "types": ["text", "int"], "rows": sorted(([k, v] for k, v in by_dt.items()), key=lambda r: -r[1])},
			{"title": _("By person"), "columns": [_("Who"), _("Changes")], "types": ["text", "int"], "rows": sorted(([k, v] for k, v in by_who.items()), key=lambda r: -r[1])},
			{"title": _("Change history"), "columns": [_("When"), _("Record"), _("Who"), _("Outlet"), _("What changed")], "types": ["datetime", "text", "text", "text", "text"],
			 "rows": [[r.creation, r.reason, names.get(r.staff) or "", r.outlet, r.details] for r in rows]},
		],
		"note": _("Menu, prices, outlets, staff, settings, suppliers, rules and other master records: who changed which field, from what to what. "
				  "Passwords and keys are never recorded. Turn off in Settings > Head office."),
	}
