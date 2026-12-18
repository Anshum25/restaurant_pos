"""Staff and outlet operations (blueprint 5.3). Rules: staffops_core.py. Screen: rpos_staffops.js (Service > Tasks,
Masters > Staff operations). Reports: checklists, attendance, maintenance & incidents (ops2_reports.py).

Checklists   Managers set templates (opening, closing, cleaning, hygiene, food safety...) with tasks; each day the
             ones due become runs. Staff tick each task (photo / reading where asked); a No needs a note, a reading
             out of range or a failed critical task marks the run "Done with Issues" and alerts the manager. Not done
             by the due time: late; not done by the next day: Missed (daily job).
Equipment    Register with planned service. Anyone reports a breakdown; the manager tracks it to Done with cost
             (optionally paid from petty cash, finance.py); planned service raises a Preventive job ahead (daily).
Incidents    Injury, food safety, security...: reported by anyone, High/Critical alert the manager at once; closing
             a High/Critical one needs a root cause and a corrective action.
Roster       Weekly shifts per staff; warns of overlaps and approved leave; published shifts are what attendance
             is measured against.
Attendance   Clock in / out on the POS (own login, or a shared device with the staff PIN); late, early, overtime
             and worked minutes against the roster; HRMS Employee Checkin written too when the staff is an Employee.
             Rostered but never clocked in: Absent (or On Leave) by the daily job. Managers correct with a note.
Leave        Requested by staff, approved or rejected by a manager; approval cancels the rostered shifts in it.
"""

import base64

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, get_datetime, getdate, now_datetime, nowdate

from restaurant_pos import staffops_core as core
from restaurant_pos.api import MANAGER, _as_system, _check_pin, _log, _log_type_ready, _outlet, _publish, _settings, _staff

ANY = ("Waiter", "Cashier", "Kitchen", "Manager", "Admin")


def schema_ready():
	return frappe.db.table_exists("RPOS Checklist Run") and frappe.db.table_exists("RPOS Attendance")


def _need_schema():
	if not schema_ready():
		frappe.throw(_("Run bench migrate to finish installing staff operations"))


def _audit(kind, outlet, staff, **kw):
	if _log_type_ready(kind):
		_log(kind, outlet, staff, **kw)


def _photo(doctype, name, photo, label="photo"):
	"""A data URL from the POS camera saved privately on the record; a URL already uploaded is kept."""
	if not photo:
		return None
	if str(photo).startswith(("/", "http")):
		return photo
	head, _sep, data = str(photo).partition(",")
	if "image/" not in head or len(data) > 4_500_000:
		frappe.throw(_("The photo must be an image under 3 MB"))
	f = frappe.get_doc({"doctype": "File", "file_name": f"{name}-{label}.jpg", "attached_to_doctype": doctype, "attached_to_name": name,
						"is_private": 1, "content": base64.b64decode(data)})
	f.flags.ignore_permissions = True
	f.insert()
	return f.file_url


def _alert(o, subject, message, kind="ops_alert", **data):
	"""Realtime to the outlet's screens and an email to Settings > Staff operations recipients."""
	_publish(o.name, kind, subject=subject, **data)
	to = [x.strip() for x in (_settings().get("ops_recipients") or "").replace(";", ",").replace("\n", ",").split(",") if x.strip()]
	if to:
		frappe.sendmail(recipients=to, subject=f"{subject} · {o.outlet_name}", message=message, delayed=True)


# =========================================================================== checklists
@frappe.whitelist()
def list_templates():
	_staff(None, MANAGER)
	_need_schema()
	o = _outlet()
	rows = frappe.get_all("RPOS Checklist Template", filters={"outlet": ["in", [o.name, "", None]]}, fields=["*"], order_by="kind, title")
	for r in rows:
		r["items"] = frappe.get_all("RPOS Checklist Template Item", filters={"parent": r.name, "parenttype": "RPOS Checklist Template"},
									fields=["task", "critical", "needs_photo", "needs_value", "unit", "min_value", "max_value"], order_by="idx")
	return rows


@frappe.whitelist(methods=["POST"])
def save_template(data):
	staff = _staff(None, MANAGER)
	_need_schema()
	d = frappe.parse_json(data)
	items = [i for i in (d.get("items") or []) if (i.get("task") or "").strip()]
	if not (d.get("title") or "").strip() or not items:
		frappe.throw(_("Give the checklist a name and at least one task"))
	doc = frappe.get_doc("RPOS Checklist Template", d["name"]) if d.get("name") else frappe.new_doc("RPOS Checklist Template")
	doc.update({k: d.get(k) for k in ("title", "kind", "role_type", "frequency", "weekday", "month_day", "due_time", "needs_verification", "enabled")})
	doc.outlet = None if d.get("all_outlets") else _outlet().name
	doc.set("items", [{k: i.get(k) for k in ("task", "critical", "needs_photo", "needs_value", "unit", "min_value", "max_value")} for i in items])
	doc.flags.ignore_permissions = True
	doc.save()
	_audit("Checklist", _outlet().name, staff.name, reason=_("Template saved"), details=doc.title)
	return doc.name


def _ensure_runs(o, day):
	"""Create today's runs from the templates due (idempotent)."""
	templates = frappe.get_all("RPOS Checklist Template", filters={"enabled": 1, "outlet": ["in", [o.name, "", None]]},
							   fields=["name", "title", "kind", "frequency", "weekday", "month_day", "due_time", "needs_verification"])
	have = set(frappe.get_all("RPOS Checklist Run", filters={"outlet": o.name, "run_date": day}, pluck="template"))
	for t in templates:
		if t.name in have or not core.is_due(t.frequency, day, t.weekday, t.month_day):
			continue
		items = frappe.get_all("RPOS Checklist Template Item", filters={"parent": t.name, "parenttype": "RPOS Checklist Template"},
							   fields=["task", "critical", "needs_photo", "needs_value", "unit", "min_value", "max_value"], order_by="idx")
		run = frappe.get_doc({"doctype": "RPOS Checklist Run", "outlet": o.name, "template": t.name, "title": t.title, "kind": t.kind,
							  "run_date": day, "status": "Open", "needs_verification": t.needs_verification,
							  "due_at": get_datetime(f"{day} {t.due_time}") if t.due_time else None, "items": items})
		run.flags.ignore_permissions = True
		run.insert()


@frappe.whitelist()
def today(day=None):
	"""The checklists for a day (default today) that this staff member may do; managers see all."""
	staff = _staff(None, ANY)
	if not schema_ready():
		return {"ready": False}
	o = _outlet()
	day = getdate(day or nowdate())
	if day == getdate(nowdate()):
		_ensure_runs(o, day)
	roles = dict(frappe.get_all("RPOS Checklist Template", fields=["name", "role_type"], as_list=True))
	runs = frappe.get_all("RPOS Checklist Run", filters={"outlet": o.name, "run_date": day},
						  fields=["name", "template", "title", "kind", "status", "due_at", "completed_by", "completed_at", "late", "score", "issues",
								  "needs_verification", "verified_by"], order_by="title asc")
	# runs with a due time first, earliest first (Frappe does not accept "due_at is null" in order_by)
	runs.sort(key=lambda r: (r.due_at is None, get_datetime(r.due_at) if r.due_at else 0, r.title or ""))
	if staff.role_type not in MANAGER:
		runs = [r for r in runs if not roles.get(r.template) or roles.get(r.template) == staff.role_type]
	names = dict(frappe.get_all("RPOS Staff", fields=["name", "staff_name"], as_list=True))
	now = now_datetime()
	for r in runs:
		r["completed_by_name"] = names.get(r.completed_by)
		r["overdue"] = r.status == "Open" and r.due_at and get_datetime(r.due_at) < now
	return {"ready": True, "day": str(day), "runs": runs, "is_manager": staff.role_type in MANAGER}


@frappe.whitelist()
def get_run(name):
	_staff(None, ANY)
	doc = frappe.get_doc("RPOS Checklist Run", name)
	if doc.outlet != _outlet().name:
		frappe.throw(_("This checklist belongs to another outlet"))
	return doc.as_dict()


@frappe.whitelist(methods=["POST"])
def save_run(name, items, finish=0, remarks=None):
	"""Save the answers; with finish=1 check every task, score it and close the run."""
	staff = _staff(None, ANY)
	o = _outlet()
	doc = frappe.get_doc("RPOS Checklist Run", name, for_update=True)
	if doc.outlet != o.name:
		frappe.throw(_("This checklist belongs to another outlet"))
	if doc.status not in ("Open", "Missed") and staff.role_type not in MANAGER:
		frappe.throw(_("This checklist is already done"))
	answers = {cint(a.get("idx")): a for a in frappe.parse_json(items) or []}
	for it in doc.items:
		a = answers.get(it.idx)
		if not a:
			continue
		it.result = a.get("result") or ""
		it.value = flt(a["value"]) if a.get("value") not in (None, "") else None
		it.note = a.get("note")
		if a.get("photo"):
			it.photo = _photo("RPOS Checklist Run", doc.name, a["photo"], f"task{it.idx}")
	if remarks is not None:
		doc.remarks = remarks
	alert = None
	if cint(finish):
		rows = [it.as_dict() for it in doc.items]
		p = core.finish_problem(rows)
		if p:
			frappe.throw(_(p))
		sc = core.score(rows)
		for it, r in zip(doc.items, rows):
			it.out_of_range = r["out_of_range"]
		now = now_datetime()
		doc.update({"status": sc["status"], "score": sc["score"], "issues": sc["issues"], "completed_by": staff.name, "completed_at": now,
					"late": 1 if doc.due_at and now > get_datetime(doc.due_at) else 0})
		if sc["critical_failed"] or sc["issues"]:
			alert = sc
	doc.flags.ignore_permissions = True
	doc.save()
	if cint(finish):
		_audit("Checklist", o.name, staff.name, reason=_(doc.status), details=f"{doc.title}: {doc.score}% · {doc.issues} issue(s)")
		flag = _settings().get("checklist_alert_critical")
		if alert and alert["critical_failed"] and cint(1 if flag is None else flag):
			esc = frappe.utils.escape_html
			bad = "".join("<li>{0}: {1}{2} {3}</li>".format(esc(i.task), i.result, f" ({i.value} {i.unit or ''})" if i.needs_value else "", esc(i.note or ""))
						  for i in doc.items if i.result == "No" or i.out_of_range)
			_alert(o, _("Failed critical check: {0}").format(doc.title), f"<p>{doc.title} · {doc.run_date} · {staff.staff_name}</p><ul>{bad}</ul>",
				   run=doc.name)
		_publish(o.name, "checklists", by=staff.name)
	return {"status": doc.status, "score": doc.score, "issues": doc.issues}


@frappe.whitelist(methods=["POST"])
def verify_run(name):
	staff = _staff(None, MANAGER)
	doc = frappe.get_doc("RPOS Checklist Run", name)
	if doc.status not in ("Done", "Done with Issues"):
		frappe.throw(_("Only a finished checklist can be verified"))
	doc.db_set({"verified_by": staff.name, "verified_at": now_datetime()})
	_audit("Checklist", doc.outlet, staff.name, reason=_("Verified"), details=doc.title)
	return True


# =========================================================================== equipment & maintenance
@frappe.whitelist()
def list_equipment():
	_staff(None, ANY)
	if not frappe.db.table_exists("RPOS Equipment"):
		return {"ready": False}
	o = _outlet()
	rows = frappe.get_all("RPOS Equipment", filters={"outlet": o.name, "status": ["!=", "Retired"]}, fields=["*"], order_by="equipment_name")
	open_jobs = {}
	for j in frappe.get_all("RPOS Maintenance Log", filters={"outlet": o.name, "status": ["in", ["Reported", "In Progress"]]}, fields=["equipment"]):
		open_jobs[j.equipment] = open_jobs.get(j.equipment, 0) + 1
	today_ = getdate(nowdate())
	warn = cint(_settings().get("maintenance_warn_days") or 7)
	for r in rows:
		r["open_jobs"] = open_jobs.get(r.name, 0)
		r["service_state"] = core.service_state(getdate(r.next_service) if r.next_service else None, today_, warn)
	return {"ready": True, "rows": rows}


@frappe.whitelist(methods=["POST"])
def save_equipment(data):
	staff = _staff(None, MANAGER)
	d = frappe.parse_json(data)
	if not (d.get("equipment_name") or "").strip():
		frappe.throw(_("Name the equipment"))
	doc = frappe.get_doc("RPOS Equipment", d["name"]) if d.get("name") else frappe.new_doc("RPOS Equipment")
	doc.update({k: d.get(k) for k in ("equipment_name", "category", "location", "status", "serial_no", "supplier", "purchase_date",
									  "warranty_until", "service_every_days", "last_service", "notes") if k in d})
	doc.outlet = doc.outlet or _outlet().name
	ns = core.next_service(getdate(doc.last_service) if doc.last_service else None, cint(doc.service_every_days),
						   getdate(doc.purchase_date) if doc.purchase_date else None)
	doc.next_service = ns
	doc.flags.ignore_permissions = True
	doc.save()
	_audit("Maintenance", doc.outlet, staff.name, reason=_("Equipment saved"), details=doc.equipment_name)
	return doc.name


@frappe.whitelist(methods=["POST"])
def report_issue(equipment, issue, kind="Breakdown", priority="Normal", out_of_service=0, photo=None):
	"""Anyone on duty reports a problem with a piece of equipment."""
	staff = _staff(None, ANY)
	o = _outlet()
	eq = frappe.get_doc("RPOS Equipment", equipment)
	if eq.outlet != o.name:
		frappe.throw(_("This equipment belongs to another outlet"))
	if not (issue or "").strip():
		frappe.throw(_("Describe the problem"))
	doc = frappe.get_doc({"doctype": "RPOS Maintenance Log", "outlet": o.name, "equipment": equipment, "kind": kind, "priority": priority,
						  "status": "Reported", "reported_by": staff.name, "reported_on": now_datetime(), "issue": issue.strip()})
	doc.insert(ignore_permissions=True)
	if photo:
		doc.db_set("photo", _photo("RPOS Maintenance Log", doc.name, photo))
	if kind in ("Breakdown", "Repair"):
		eq.db_set("status", "Out of Service" if cint(out_of_service) else "Needs Repair")
	_audit("Maintenance", o.name, staff.name, reason=_(kind), details=f"{eq.equipment_name}: {issue}"[:500])
	if priority in ("High", "Urgent") or cint(out_of_service):
		_alert(o, _("{0}: {1}").format(_(kind), eq.equipment_name), f"<p>{frappe.utils.escape_html(issue)}</p><p>{staff.staff_name} · {_(priority)}</p>",
			   job=doc.name)
	return doc.name


@frappe.whitelist()
def list_maintenance(status=None, equipment=None):
	_staff(None, ANY)
	o = _outlet()
	f = {"outlet": o.name}
	if status == "open":
		f["status"] = ["in", ["Reported", "In Progress"]]
	elif status:
		f["status"] = status
	if equipment:
		f["equipment"] = equipment
	rows = frappe.get_all("RPOS Maintenance Log", filters=f, fields=["*"], order_by="reported_on desc", limit=200)
	eq = dict(frappe.get_all("RPOS Equipment", filters={"outlet": o.name}, fields=["name", "equipment_name"], as_list=True))
	names = dict(frappe.get_all("RPOS Staff", fields=["name", "staff_name"], as_list=True))
	for r in rows:
		r["equipment_name"] = eq.get(r.equipment)
		r["reported_by_name"] = names.get(r.reported_by)
	return rows


@frappe.whitelist(methods=["POST"])
def update_maintenance(name, status, work_done=None, cost=0, assigned_to=None, pay_from_petty=0):
	staff = _staff(None, MANAGER)
	doc = frappe.get_doc("RPOS Maintenance Log", name, for_update=True)
	o = _outlet()
	if doc.outlet != o.name:
		frappe.throw(_("This job belongs to another outlet"))
	if status not in ("Reported", "In Progress", "Done", "Cancelled"):
		frappe.throw(_("Unknown status"))
	if status == "Done" and not (work_done or doc.work_done or "").strip():
		frappe.throw(_("Say what was done"))
	doc.update({"status": status, "work_done": work_done or doc.work_done, "cost": flt(cost) or doc.cost, "assigned_to": assigned_to or doc.assigned_to})
	eq = frappe.get_doc("RPOS Equipment", doc.equipment)
	if status == "Done":
		doc.done_on = now_datetime()
		doc.closed_by = staff.name
		if doc.kind in ("Breakdown", "Repair") and doc.reported_on:
			doc.downtime_hours = round((doc.done_on - get_datetime(doc.reported_on)).total_seconds() / 3600, 1)
		eq.status = "Working"
		if doc.kind in ("Preventive", "Inspection") or cint(eq.service_every_days):
			eq.last_service = getdate(nowdate())
			eq.next_service = core.next_service(eq.last_service, cint(eq.service_every_days))
		eq.flags.ignore_permissions = True
		eq.save()
		if cint(pay_from_petty) and flt(doc.cost) > 0 and not doc.cash_movement:
			from restaurant_pos import finance

			r = finance.record_movement("Expense", flt(doc.cost), category="repairs", description=f"{eq.equipment_name}: {doc.work_done}"[:140],
										party=doc.assigned_to, reference=doc.name)
			if isinstance(r, dict) and r.get("needs_approval"):
				frappe.throw(_("Petty cash above the limit needs a manager PIN: record it on the Cash book screen."))
			doc.cash_movement = r.get("name") if isinstance(r, dict) else r
	elif status == "Cancelled" and eq.status != "Working" and not frappe.db.count(
			"RPOS Maintenance Log", {"equipment": eq.name, "status": ["in", ["Reported", "In Progress"]], "name": ["!=", doc.name]}):
		eq.db_set("status", "Working")
	doc.flags.ignore_permissions = True
	doc.save()
	_audit("Maintenance", o.name, staff.name, amount=flt(doc.cost), reason=_(status), details=f"{eq.equipment_name}: {doc.work_done or doc.issue}"[:500])
	return doc.status


def _service_jobs():
	"""Daily: raise a Preventive job for equipment whose planned service falls within the warning days."""
	warn = cint(frappe.db.get_single_value("RPOS Settings", "maintenance_warn_days") or 7)
	horizon = add_days(nowdate(), warn)
	for e in frappe.get_all("RPOS Equipment", filters={"status": ["!=", "Retired"], "next_service": ["<=", horizon], "service_every_days": [">", 0]},
							fields=["name", "outlet", "equipment_name", "next_service"]):
		if frappe.db.exists("RPOS Maintenance Log", {"equipment": e.name, "kind": "Preventive", "status": ["in", ["Reported", "In Progress"]]}):
			continue
		frappe.get_doc({"doctype": "RPOS Maintenance Log", "outlet": e.outlet, "equipment": e.name, "kind": "Preventive", "priority": "Normal",
						"status": "Reported", "reported_on": now_datetime(), "issue": _("Planned service due {0}").format(e.next_service)}).insert(ignore_permissions=True)


# =========================================================================== incidents
@frappe.whitelist(methods=["POST"])
def report_incident(data):
	staff = _staff(None, ANY)
	o = _outlet()
	d = frappe.parse_json(data)
	if not (d.get("description") or "").strip() or not d.get("incident_type"):
		frappe.throw(_("Choose the type and describe what happened"))
	doc = frappe.get_doc({"doctype": "RPOS Incident", "outlet": o.name, "reported_by": staff.name, "status": "Open",
						  "occurred_at": d.get("occurred_at") or now_datetime(),
						  **{k: d.get(k) for k in ("incident_type", "severity", "location", "people_involved", "staff_involved", "order", "equipment",
												   "description", "action_taken")}})
	doc.insert(ignore_permissions=True)
	if d.get("photo"):
		doc.db_set("photo", _photo("RPOS Incident", doc.name, d["photo"]))
	_audit("Incident", o.name, staff.name, order=doc.order, reason=f"{_(doc.incident_type)} · {_(doc.severity)}", details=doc.description[:500])
	if doc.severity in ("High", "Critical"):
		_alert(o, _("{0} incident: {1}").format(_(doc.severity), _(doc.incident_type)),
			   f"<p>{frappe.utils.escape_html(doc.description)}</p><p>{_('Action taken')}: {frappe.utils.escape_html(doc.action_taken or '-')}</p><p>{staff.staff_name} · {doc.occurred_at}</p>",
			   incident=doc.name)
	return doc.name


@frappe.whitelist()
def list_incidents(status=None):
	_staff(None, MANAGER)
	o = _outlet()
	f = {"outlet": o.name}
	if status:
		f["status"] = ["in", ["Open", "Investigating"]] if status == "open" else status
	rows = frappe.get_all("RPOS Incident", filters=f, fields=["*"], order_by="occurred_at desc", limit=200)
	names = dict(frappe.get_all("RPOS Staff", fields=["name", "staff_name"], as_list=True))
	for r in rows:
		r["reported_by_name"] = names.get(r.reported_by)
	return rows


@frappe.whitelist(methods=["POST"])
def update_incident(name, status, root_cause=None, corrective_action=None):
	staff = _staff(None, MANAGER)
	doc = frappe.get_doc("RPOS Incident", name, for_update=True)
	if doc.outlet != _outlet().name:
		frappe.throw(_("This incident belongs to another outlet"))
	doc.root_cause = root_cause if root_cause is not None else doc.root_cause
	doc.corrective_action = corrective_action if corrective_action is not None else doc.corrective_action
	if status == "Closed":
		if doc.severity in ("High", "Critical") and not ((doc.root_cause or "").strip() and (doc.corrective_action or "").strip()):
			frappe.throw(_("A {0} incident is closed with its root cause and what will stop it happening again").format(_(doc.severity)))
		doc.closed_by, doc.closed_on = staff.name, now_datetime()
	doc.status = status
	doc.flags.ignore_permissions = True
	doc.save()
	_audit("Incident", doc.outlet, staff.name, reason=_(status), details=f"{doc.name}: {doc.corrective_action or ''}"[:500])
	return doc.status


# =========================================================================== roster
def _shift_dt(s):
	return core.shift_window(getdate(s.shift_date), s.start_time, s.end_time)


def _approved_leave(outlet, f, t):
	return frappe.get_all("RPOS Leave Request", filters={"outlet": outlet, "status": "Approved", "from_date": ["<=", t], "to_date": [">=", f]},
						  fields=["name", "staff", "from_date", "to_date", "leave_type"])


@frappe.whitelist()
def roster_week(day=None):
	staff = _staff(None, ANY)
	_need_schema()
	o = _outlet()
	days = core.week_dates(getdate(day or nowdate()))
	f, t = days[0], days[-1]
	people = frappe.get_all("RPOS Staff", filters={"enabled": 1, "outlet": ["in", [o.name, "", None]], "is_demo": 0},
							fields=["name", "staff_name", "role_type", "job_title"], order_by="role_type, staff_name")
	shifts = frappe.get_all("RPOS Roster Shift", filters={"outlet": o.name, "shift_date": ["between", [f, t]], "status": ["!=", "Cancelled"]},
							fields=["name", "staff", "shift_date", "start_time", "end_time", "station", "break_minutes", "status", "note"])
	if staff.role_type not in MANAGER:
		shifts = [s for s in shifts if s.status == "Published"]
	for s in shifts:
		s["start_time"], s["end_time"] = str(s.start_time)[:5].rjust(5, "0"), str(s.end_time)[:5].rjust(5, "0")
		st, en = _shift_dt(s)
		s["minutes"] = int((en - st).total_seconds() // 60) - cint(s.break_minutes)
	return {"days": [str(d) for d in days], "staff": people, "shifts": shifts, "leave": _approved_leave(o.name, f, t),
			"is_manager": staff.role_type in MANAGER, "me": staff.name}


@frappe.whitelist(methods=["POST"])
def save_shift(data, force=0):
	staff = _staff(None, MANAGER)
	o = _outlet()
	d = frappe.parse_json(data)
	doc = frappe.get_doc("RPOS Roster Shift", d["name"]) if d.get("name") else frappe.new_doc("RPOS Roster Shift")
	doc.update({k: d.get(k) for k in ("staff", "shift_date", "start_time", "end_time", "station", "break_minutes", "note") if k in d})
	doc.outlet = o.name
	doc.status = d.get("status") or doc.status or "Draft"
	st, en = _shift_dt(doc)
	others = []
	for s in frappe.get_all("RPOS Roster Shift", filters={"staff": doc.staff, "status": ["!=", "Cancelled"],
														   "shift_date": ["between", [add_days(doc.shift_date, -1), add_days(doc.shift_date, 1)]]},
							fields=["name", "staff", "shift_date", "start_time", "end_time"]):
		a, b = _shift_dt(s)
		others.append({"name": s.name, "staff": s.staff, "start": a, "end": b})
	leaves = [dict(lv, from_date=getdate(lv.from_date), to_date=getdate(lv.to_date)) for lv in _approved_leave(o.name, doc.shift_date, doc.shift_date)]
	problems = core.roster_problems({"name": doc.name, "staff": doc.staff, "start": st, "end": en}, others, leaves)
	if problems and not cint(force):
		return {"warnings": problems}
	doc.flags.ignore_permissions = True
	doc.save()
	_audit("Roster", o.name, staff.name, reason=_("Shift saved"), details=f"{doc.staff} {doc.shift_date} {doc.start_time}-{doc.end_time}"
		   + (f" ({'; '.join(problems)})" if problems else ""))
	return {"name": doc.name}


@frappe.whitelist(methods=["POST"])
def delete_shift(name):
	staff = _staff(None, MANAGER)
	doc = frappe.get_doc("RPOS Roster Shift", name)
	if frappe.db.exists("RPOS Attendance", {"roster_shift": name}):
		doc.db_set("status", "Cancelled")
	else:
		frappe.delete_doc("RPOS Roster Shift", name, ignore_permissions=True)
	_audit("Roster", doc.outlet, staff.name, reason=_("Shift removed"), details=f"{doc.staff} {doc.shift_date}")
	return True


@frappe.whitelist(methods=["POST"])
def copy_week(day, to_day):
	"""Copy a week's shifts (not cancelled) to the week of `to_day`, skipping staff who already have a shift that day."""
	staff = _staff(None, MANAGER)
	o = _outlet()
	src, dst = core.week_dates(getdate(day)), core.week_dates(getdate(to_day))
	shift = (dst[0] - src[0]).days
	if not shift:
		frappe.throw(_("Choose another week"))
	have = {(s.staff, str(s.shift_date)) for s in frappe.get_all("RPOS Roster Shift", filters={"outlet": o.name, "status": ["!=", "Cancelled"],
								"shift_date": ["between", [dst[0], dst[-1]]]}, fields=["staff", "shift_date"])}
	n = 0
	for s in frappe.get_all("RPOS Roster Shift", filters={"outlet": o.name, "status": ["!=", "Cancelled"], "shift_date": ["between", [src[0], src[-1]]]},
							fields=["staff", "shift_date", "start_time", "end_time", "station", "break_minutes", "note"]):
		d = add_days(s.shift_date, shift)
		if (s.staff, str(d)) in have:
			continue
		frappe.get_doc({"doctype": "RPOS Roster Shift", "outlet": o.name, **s, "shift_date": d, "status": "Draft"}).insert(ignore_permissions=True)
		n += 1
	_audit("Roster", o.name, staff.name, reason=_("Week copied"), details=f"{src[0]} -> {dst[0]}: {n}")
	return n


@frappe.whitelist(methods=["POST"])
def publish_week(day):
	staff = _staff(None, MANAGER)
	o = _outlet()
	days = core.week_dates(getdate(day))
	names = frappe.get_all("RPOS Roster Shift", filters={"outlet": o.name, "status": "Draft", "shift_date": ["between", [days[0], days[-1]]]}, pluck="name")
	for n in names:
		frappe.db.set_value("RPOS Roster Shift", n, "status", "Published")
	_audit("Roster", o.name, staff.name, reason=_("Published"), details=f"{days[0]}: {len(names)}")
	_publish(o.name, "roster", by=staff.name)
	return len(names)


# =========================================================================== attendance
def _roster_for(staff_name, at):
	"""The published (or draft) shift of today, or of yesterday still running past midnight, nearest to `at`."""
	best = None
	for s in frappe.get_all("RPOS Roster Shift", filters={"staff": staff_name, "status": ["!=", "Cancelled"],
														   "shift_date": ["between", [add_days(at.date(), -1), at.date()]]},
							fields=["name", "shift_date", "start_time", "end_time", "break_minutes"]):
		st, en = _shift_dt(s)
		gap = 0 if st <= at <= en else min(abs((at - st).total_seconds()), abs((at - en).total_seconds()))
		if gap <= 4 * 3600 and (best is None or gap < best[0]):
			best = (gap, s, st, en)
	return best and {"shift": best[1], "window": (best[2], best[3])}


def _hrms_checkin(staff, log_type, at):
	emp = frappe.db.get_value("RPOS Staff", staff.name, "employee")
	if not emp or not frappe.db.table_exists("Employee Checkin"):
		return
	try:
		_as_system(lambda: frappe.get_doc({"doctype": "Employee Checkin", "employee": emp, "log_type": log_type, "time": at,
										   "device_id": "Restaurant POS"}).insert(ignore_permissions=True))
	except Exception:
		frappe.log_error(title=f"Restaurant POS: HRMS check-in of {staff.name}")


def _open_attendance(staff_name):
	return frappe.db.get_value("RPOS Attendance", {"staff": staff_name, "clock_in": ["is", "set"], "clock_out": ["is", "not set"],
												  "att_date": [">=", add_days(nowdate(), -1)]}, "name")


def _compute(doc):
	s = _settings()
	win = None
	if doc.roster_shift:
		rs = frappe.db.get_value("RPOS Roster Shift", doc.roster_shift, ["shift_date", "start_time", "end_time", "break_minutes"], as_dict=True)
		if rs:
			win = _shift_dt(rs)
			doc.break_minutes = doc.break_minutes or rs.break_minutes
	r = core.attendance(get_datetime(doc.clock_in) if doc.clock_in else None, get_datetime(doc.clock_out) if doc.clock_out else None, win,
						cint(doc.break_minutes), cint(s.get("late_grace_minutes") or 10), cint(s.get("overtime_after_minutes") or 15))
	doc.update(r if doc.status not in ("Absent", "On Leave") or doc.clock_in else {})


@frappe.whitelist(methods=["POST"])
def clock(action, staff=None, pin=None):
	"""Clock in or out: yourself, or (shared device) another staff member with their PIN."""
	me = _staff(None, ANY)
	_need_schema()
	o = _outlet()
	who = me
	if staff and staff != me.name:
		if not _check_pin(staff, pin):
			frappe.throw(_("Wrong PIN"), frappe.PermissionError)
		who = frappe.get_cached_doc("RPOS Staff", staff)
		if not who.enabled:
			frappe.throw(_("This staff member is disabled"))
	now = now_datetime()
	open_ = _open_attendance(who.name)
	if action == "in":
		if open_:
			frappe.throw(_("{0} is already clocked in").format(who.staff_name))
		ro = _roster_for(who.name, now)
		doc = frappe.get_doc({"doctype": "RPOS Attendance", "outlet": o.name, "staff": who.name, "clock_in": now, "source": "POS",
							  "att_date": ro["shift"].shift_date if ro else now.date(), "roster_shift": ro["shift"].name if ro else None})
		_compute(doc)
		doc.insert(ignore_permissions=True)
		_hrms_checkin(who, "IN", now)
		_audit("Clock In", o.name, who.name, approved_by=me.name if who.name != me.name else None, reason=_(doc.status),
			   details=f"{doc.late_minutes} min late" if doc.late_minutes else None)
		warn = None if ro or not cint(_settings().get("clock_in_needs_roster")) else _("No rostered shift found for now")
		return {"status": doc.status, "late_minutes": doc.late_minutes, "warning": warn, "name": doc.name, "staff_name": who.staff_name}
	if action == "out":
		if not open_:
			frappe.throw(_("{0} is not clocked in").format(who.staff_name))
		doc = frappe.get_doc("RPOS Attendance", open_, for_update=True)
		doc.clock_out = now
		_compute(doc)
		doc.flags.ignore_permissions = True
		doc.save()
		_hrms_checkin(who, "OUT", now)
		_audit("Clock Out", o.name, who.name, reason=_(doc.status), details=f"{doc.worked_minutes} min worked")
		return {"status": doc.status, "worked_minutes": doc.worked_minutes, "overtime_minutes": doc.overtime_minutes, "staff_name": who.staff_name}
	frappe.throw(_("Unknown action"))


@frappe.whitelist()
def clock_status():
	me = _staff(None, ANY)
	if not schema_ready():
		return {"ready": False}
	o = _outlet()
	on = frappe.get_all("RPOS Attendance", filters={"outlet": o.name, "clock_in": ["is", "set"], "clock_out": ["is", "not set"],
												   "att_date": [">=", add_days(nowdate(), -1)]}, fields=["name", "staff", "clock_in", "status"])
	names = dict(frappe.get_all("RPOS Staff", fields=["name", "staff_name"], as_list=True))
	for r in on:
		r["staff_name"] = names.get(r.staff)
	ro = _roster_for(me.name, now_datetime())
	return {"ready": True, "me": me.name, "me_in": any(r.staff == me.name for r in on), "on_duty": on,
			"staff": frappe.get_all("RPOS Staff", filters={"enabled": 1, "outlet": ["in", [o.name, "", None]], "is_demo": 0},
									fields=["name", "staff_name"], order_by="staff_name"),
			"my_shift": {"start": str(ro["window"][0]), "end": str(ro["window"][1])} if ro else None}


@frappe.whitelist()
def list_attendance(from_date=None, to_date=None, staff=None):
	_staff(None, MANAGER)
	o = _outlet()
	f = {"outlet": o.name, "att_date": ["between", [from_date or add_days(nowdate(), -6), to_date or nowdate()]]}
	if staff:
		f["staff"] = staff
	rows = frappe.get_all("RPOS Attendance", filters=f, fields=["*"], order_by="att_date desc, clock_in desc", limit=1000)
	names = dict(frappe.get_all("RPOS Staff", fields=["name", "staff_name"], as_list=True))
	for r in rows:
		r["staff_name"] = names.get(r.staff)
	return rows


@frappe.whitelist(methods=["POST"])
def edit_attendance(name=None, staff=None, att_date=None, clock_in=None, clock_out=None, status=None, note=None):
	"""A manager corrects a record (forgotten clock-out, wrong status) or adds one; a note is required."""
	me = _staff(None, MANAGER)
	if not (note or "").strip():
		frappe.throw(_("Say why the record is corrected"))
	o = _outlet()
	doc = frappe.get_doc("RPOS Attendance", name) if name else frappe.get_doc({"doctype": "RPOS Attendance", "outlet": o.name, "staff": staff,
																			 "att_date": att_date or nowdate()})
	before = f"{doc.clock_in}-{doc.clock_out} {doc.status}"
	doc.clock_in = clock_in or None
	doc.clock_out = clock_out or None
	if doc.clock_in and not doc.roster_shift:
		ro = _roster_for(doc.staff, get_datetime(doc.clock_in))
		doc.roster_shift = ro["shift"].name if ro else None
	doc.status = status or doc.status or "Present"
	if doc.clock_in:
		_compute(doc)
		if status in ("Absent", "On Leave", "Half Day"):
			doc.status = status
	doc.update({"source": "Manual", "edited_by": me.name, "note": note.strip()})
	doc.flags.ignore_permissions = True
	doc.save()
	_audit("Attendance Edit", o.name, me.name, reason=note.strip()[:140], details=f"{doc.staff} {doc.att_date}: {before} -> {doc.clock_in}-{doc.clock_out} {doc.status}")
	return doc.name


def _mark_absent(day):
	"""Daily: published shifts of `day` nobody clocked in for become Absent, or On Leave under approved leave."""
	for s in frappe.get_all("RPOS Roster Shift", filters={"shift_date": day, "status": "Published"}, fields=["name", "outlet", "staff", "shift_date"]):
		if frappe.db.exists("RPOS Attendance", {"staff": s.staff, "att_date": day}):
			continue
		on_leave = frappe.db.exists("RPOS Leave Request", {"staff": s.staff, "status": "Approved", "from_date": ["<=", day], "to_date": [">=", day]})
		frappe.get_doc({"doctype": "RPOS Attendance", "outlet": s.outlet, "staff": s.staff, "att_date": day, "roster_shift": s.name,
						"status": "On Leave" if on_leave else "Absent", "source": "POS",
						"note": _("No clock-in for the rostered shift")}).insert(ignore_permissions=True)
	# still clocked in after a day: flagged for the manager to correct
	for a in frappe.get_all("RPOS Attendance", filters={"clock_in": ["is", "set"], "clock_out": ["is", "not set"], "att_date": ["<", day]},
							fields=["name", "note"]):
		if "No clock-out" not in (a.note or ""):
			frappe.db.set_value("RPOS Attendance", a.name, "note", f"{a.note or ''} {_('No clock-out: correct it')}".strip())


# =========================================================================== leave
@frappe.whitelist(methods=["POST"])
def request_leave(leave_type, from_date, to_date, reason=None, staff=None):
	me = _staff(None, ANY)
	_need_schema()
	o = _outlet()
	who = staff if staff and me.role_type in MANAGER else me.name
	f, t = getdate(from_date), getdate(to_date)
	others = [dict(x, from_date=getdate(x.from_date), to_date=getdate(x.to_date)) for x in frappe.get_all(
		"RPOS Leave Request", filters={"staff": who, "status": ["in", ["Pending", "Approved"]]}, fields=["name", "from_date", "to_date"])]
	p = core.leave_problem(f, t, others)
	if p:
		frappe.throw(_(p))
	doc = frappe.get_doc({"doctype": "RPOS Leave Request", "outlet": o.name, "staff": who, "leave_type": leave_type, "from_date": f, "to_date": t,
						  "days": core.leave_days(f, t), "reason": reason, "status": "Pending"}).insert(ignore_permissions=True)
	_audit("Leave", o.name, who, reason=_("Requested"), details=f"{leave_type} {f} - {t}")
	_publish(o.name, "leave", by=me.name)
	return doc.name


@frappe.whitelist()
def list_leave(status=None, mine=0):
	me = _staff(None, ANY)
	o = _outlet()
	f = {"outlet": o.name}
	if cint(mine) or me.role_type not in MANAGER:
		f["staff"] = me.name
	if status:
		f["status"] = status
	rows = frappe.get_all("RPOS Leave Request", filters=f, fields=["*"], order_by="from_date desc", limit=300)
	names = dict(frappe.get_all("RPOS Staff", fields=["name", "staff_name"], as_list=True))
	for r in rows:
		r["staff_name"] = names.get(r.staff)
		r["shifts_inside"] = frappe.db.count("RPOS Roster Shift", {"staff": r.staff, "status": ["!=", "Cancelled"],
																   "shift_date": ["between", [r.from_date, r.to_date]]}) if r.status == "Pending" else 0
	return rows


@frappe.whitelist(methods=["POST"])
def decide_leave(name, approve, note=None):
	me = _staff(None, MANAGER)
	doc = frappe.get_doc("RPOS Leave Request", name, for_update=True)
	if doc.outlet != _outlet().name or doc.status != "Pending":
		frappe.throw(_("Only a pending request can be decided"))
	if doc.staff == me.name and me.role_type != "Admin":
		frappe.throw(_("Another manager decides your own leave"))
	doc.update({"status": "Approved" if cint(approve) else "Rejected", "decided_by": me.name, "decided_on": now_datetime(), "decision_note": note})
	doc.flags.ignore_permissions = True
	doc.save()
	cancelled = 0
	if doc.status == "Approved":
		for s in frappe.get_all("RPOS Roster Shift", filters={"staff": doc.staff, "status": ["!=", "Cancelled"],
															   "shift_date": ["between", [doc.from_date, doc.to_date]]}, pluck="name"):
			frappe.db.set_value("RPOS Roster Shift", s, {"status": "Cancelled", "note": _("On leave {0}").format(doc.name)})
			cancelled += 1
	_audit("Leave", doc.outlet, doc.staff, approved_by=me.name, reason=_(doc.status), details=f"{doc.leave_type} {doc.from_date} - {doc.to_date} · {note or ''}")
	_publish(doc.outlet, "leave", by=me.name)
	return {"status": doc.status, "shifts_cancelled": cancelled}


@frappe.whitelist(methods=["POST"])
def cancel_leave(name):
	me = _staff(None, ANY)
	doc = frappe.get_doc("RPOS Leave Request", name)
	if doc.staff != me.name and me.role_type not in MANAGER:
		frappe.throw(_("Only the requester or a manager cancels a leave request"))
	if doc.status not in ("Pending", "Approved") or (doc.status == "Approved" and me.role_type not in MANAGER):
		frappe.throw(_("This request cannot be cancelled"))
	doc.db_set("status", "Cancelled")
	_audit("Leave", doc.outlet, doc.staff, approved_by=me.name, reason=_("Cancelled"), details=f"{doc.from_date} - {doc.to_date}")
	return True


# =========================================================================== daily job
def daily():
	"""hooks daily: yesterday's open checklists -> Missed; absences; planned service jobs."""
	if not schema_ready():
		return
	yesterday = add_days(nowdate(), -1)
	for n in frappe.get_all("RPOS Checklist Run", filters={"status": "Open", "run_date": ["<=", yesterday]}, pluck="name"):
		frappe.db.set_value("RPOS Checklist Run", n, "status", "Missed")
	_mark_absent(getdate(yesterday))
	_service_jobs()
	frappe.db.commit()
