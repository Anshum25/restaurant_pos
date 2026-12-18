"""Staff and outlet operations rules (blueprint 5.3), free of Frappe so they can be unit tested. Glue: staffops.py.

Checklists  which templates fall due on a day, how a filled run scores, what blocks finishing it.
Equipment   when planned service is due.
Attendance  worked / late / early / overtime minutes of a clock-in against the rostered shift.
Roster      overlapping shifts and shifts on approved leave.
Leave       days between two dates and overlap with other leave.
"""

from datetime import date, datetime, time, timedelta

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


# --------------------------------------------------------------------------- checklists
def is_due(frequency, day, weekday=None, month_day=None):
	"""Does a checklist template fall due on `day` (date)?"""
	if frequency == "Weekly":
		return (weekday or "Monday") == WEEKDAYS[day.weekday()]
	if frequency == "Monthly":
		md = int(month_day or 1)
		last = ((day.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)).day
		return day.day == min(max(md, 1), last)  # day 31 in a 30-day month: the last day
	return True


def out_of_range(value, lo, hi):
	"""A reading outside [lo, hi]. Both 0 / empty: no limits. The highest only counts when above the lowest, so
	lo 60, hi 0 means "at least 60" (hot holding) and lo 0, hi 5 means "0 to 5" (a fridge)."""
	if value is None or value == "":
		return False
	lo, hi, v = float(lo or 0), float(hi or 0), float(value)
	if lo == 0 and hi == 0:
		return False
	return v < lo or (hi > lo and v > hi)


def item_problem(it):
	"""What is missing on one task before the checklist can be finished, or None."""
	if not it.get("result"):
		return "answer every task"
	if it.get("result") == "N/A":
		return None
	if it.get("needs_value") and it.get("value") in (None, ""):
		return "enter the reading"
	if it.get("needs_photo") and not it.get("photo"):
		return "add the photo"
	if it.get("result") == "No" and not (it.get("note") or "").strip():
		return "say what is wrong"
	return None


def score(items):
	"""items [{result, critical, value, min_value, max_value}] -> {score %, issues, critical_failed, status}.
	A No or a reading out of range is an issue; N/A tasks are left out of the score."""
	counted = [i for i in items if i.get("result") in ("Yes", "No")]
	issues, critical = 0, 0
	for i in items:
		bad = i.get("result") == "No" or (i.get("needs_value") and out_of_range(i.get("value"), i.get("min_value"), i.get("max_value")))
		i["out_of_range"] = 1 if i.get("needs_value") and out_of_range(i.get("value"), i.get("min_value"), i.get("max_value")) else 0
		if bad:
			issues += 1
			critical += 1 if i.get("critical") else 0
	passed = sum(1 for i in counted if i.get("result") == "Yes" and not i.get("out_of_range"))
	return {"score": round(passed / len(counted) * 100, 1) if counted else 100.0, "issues": issues, "critical_failed": critical,
			"status": "Done with Issues" if issues else "Done"}


def finish_problem(items):
	for n, it in enumerate(items, 1):
		p = item_problem(it)
		if p:
			return f"Task {n} ({it.get('task')}): {p}"
	return None


def completion(runs):
	"""runs [{status, late}] -> counts and completion %."""
	n = len(runs)
	done = sum(1 for r in runs if r.get("status") in ("Done", "Done with Issues"))
	return {"runs": n, "done": done, "missed": sum(1 for r in runs if r.get("status") == "Missed"),
			"open": sum(1 for r in runs if r.get("status") == "Open"), "with_issues": sum(1 for r in runs if r.get("status") == "Done with Issues"),
			"late": sum(1 for r in runs if r.get("late")), "completion": round(done / n * 100, 1) if n else 0}


# --------------------------------------------------------------------------- equipment
def next_service(last, every_days, bought=None):
	if not every_days or int(every_days) <= 0:
		return None
	base = last or bought
	return base + timedelta(days=int(every_days)) if base else None


def service_state(next_due, today, warn_days=7):
	if not next_due:
		return None
	if next_due < today:
		return "overdue"
	if next_due <= today + timedelta(days=int(warn_days or 0)):
		return "due soon"
	return None


# --------------------------------------------------------------------------- attendance
def _dt(day, t):
	if isinstance(t, timedelta):  # MySQL TIME comes back as timedelta
		return datetime.combine(day, time()) + t
	if isinstance(t, str):
		parts = [int(float(x)) for x in t.split(":")]
		t = time(*(parts + [0, 0])[:3])
	return datetime.combine(day, t)


def shift_window(day, start, end):
	"""Rostered start and end as datetimes; an end before the start runs past midnight."""
	s, e = _dt(day, start), _dt(day, end)
	if e <= s:
		e += timedelta(days=1)
	return s, e


def attendance(clock_in, clock_out, roster=None, break_minutes=0, grace=10, overtime_after=15):
	"""clock_in/out datetimes, roster (start, end datetimes) or None -> minutes and status.
	Late: after start + grace (counted from the start). Early: left before the end. Overtime: past end + overtime_after
	(counted from the end). Without a roster nothing is late or overtime."""
	out = {"worked_minutes": 0, "late_minutes": 0, "early_minutes": 0, "overtime_minutes": 0, "status": "Present"}
	if clock_in and clock_out:
		out["worked_minutes"] = max(0, int((clock_out - clock_in).total_seconds() // 60) - int(break_minutes or 0))
	if roster and clock_in:
		s, e = roster
		late = int((clock_in - s).total_seconds() // 60)
		if late > int(grace or 0):
			out["late_minutes"] = late
			out["status"] = "Late"
		if clock_out:
			early = int((e - clock_out).total_seconds() // 60)
			if early > 0:
				out["early_minutes"] = early
			over = int((clock_out - e).total_seconds() // 60)
			if over > int(overtime_after or 0):
				out["overtime_minutes"] = over
		planned = int((e - s).total_seconds() // 60)
		if clock_out and out["worked_minutes"] and out["worked_minutes"] < planned / 2:
			out["status"] = "Half Day"
	return out


# --------------------------------------------------------------------------- roster and leave
def overlaps(a_start, a_end, b_start, b_end):
	return a_start < b_end and b_start < a_end


def roster_problems(shift, others, leaves):
	"""shift {staff, start, end (datetimes)}; others [{name, staff, start, end}]; leaves [{staff, from_date, to_date}]
	(approved) -> list of messages."""
	out = []
	for o in others:
		if o.get("staff") == shift["staff"] and o.get("name") != shift.get("name") and overlaps(shift["start"], shift["end"], o["start"], o["end"]):
			out.append(f"overlaps shift {o.get('name')} {o['start']:%H:%M}-{o['end']:%H:%M}")
	d = shift["start"].date()
	for lv in leaves:
		if lv.get("staff") == shift["staff"] and lv["from_date"] <= d <= lv["to_date"]:
			out.append(f"on approved leave {lv['from_date']} to {lv['to_date']}")
	return out


def leave_days(from_date, to_date, weekly_off=()):
	"""Calendar days from..to inclusive, without the weekly days off (names, e.g. ("Friday",))."""
	if to_date < from_date:
		return 0
	n, d = 0, from_date
	while d <= to_date:
		if WEEKDAYS[d.weekday()] not in weekly_off:
			n += 1
		d += timedelta(days=1)
	return n


def leave_problem(from_date, to_date, others):
	"""others: the staff's other Pending/Approved leave [{name, from_date, to_date}]."""
	if to_date < from_date:
		return "the end date is before the start date"
	for o in others:
		if o["from_date"] <= to_date and from_date <= o["to_date"]:
			return f"overlaps leave {o.get('name')} ({o['from_date']} to {o['to_date']})"
	return None


def week_dates(any_day):
	start = any_day - timedelta(days=any_day.weekday())
	return [start + timedelta(days=i) for i in range(7)]


def to_date(v):
	return v if isinstance(v, date) and not isinstance(v, datetime) else datetime.strptime(str(v)[:10], "%Y-%m-%d").date()
