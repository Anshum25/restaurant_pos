"""Prayer-time automation: the "dip" before each adhan and the "bounce" after it.

Times come from the AlAdhan API with the Umm al-Qura method (method=4) for each outlet's coordinates.
A 30-day rolling schedule is cached in RPOS Prayer Time (refreshed daily by the scheduler), so the POS keeps
working if the internet drops. Without a cached day, times are calculated locally (saudi_time.prayer_times).

Each of the five prayers splits into three phases (minutes are RPOS Settings):
  pre     adhan - pre_prayer_minutes  -> adhan                 KDS prep / batch mode: restock, pre-portion, clear tickets
  prayer  adhan -> adhan + prayer_window_minutes                  kitchen timers paused, new delivery tickets are HELD
  bounce  end of prayer -> + bounce_minutes                       held tickets fire in staggered batches, rush alert on POS

All comparisons use timezone-aware datetimes: prayer times are local to the outlet (e.g. Asia/Riyadh)
while the server may run in another time zone.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, get_system_timezone, getdate

from restaurant_pos import saudi_time as st

API = "https://api.aladhan.com/v1/calendar/{year}/{month}"
PRAYERS = ("fajr", "dhuhr", "asr", "maghrib", "isha")
DEFAULT_TZ = "Asia/Riyadh"
CACHE_DAYS = 30


def _tz(name):
	try:
		return ZoneInfo(name or DEFAULT_TZ)
	except (ZoneInfoNotFoundError, ValueError):
		return ZoneInfo(DEFAULT_TZ)


def outlet_tz(outlet=None):
	"""The clock the restaurant itself runs on. Always Saudi time.

	Deliberately not the site's time zone: a bench may have been installed in another country and
	left there, and anchoring a prayer window to it shifts every window by the difference between
	the two zones -- which shows prayers as "Done" hours before they happen. Also not the time zone
	the prayer-times API reports, which it infers from the outlet's coordinates and gets wrong when
	those coordinates are wrong. If outlets outside Saudi Arabia are ever supported, this is the one
	place that has to learn about them.
	"""
	return DEFAULT_TZ


def outlet_now(outlet=None):
	"""Now, on the restaurant's clock."""
	return datetime.now(_tz(outlet_tz(outlet)))


def _coords(o):
	lat, lng = flt(o.get("latitude")), flt(o.get("longitude"))
	return (lat, lng) if (lat or lng) else (st.DEFAULT_LAT, st.DEFAULT_LNG)


def _settings():
	s = frappe.get_cached_doc("RPOS Settings")

	def num(field, default):
		v = s.get(field)
		return default if v in (None, "") else max(0, cint(v))

	return frappe._dict(
		enabled=cint(s.get("prayer_automation")) if s.get("prayer_automation") is not None else 1,
		pre=num("pre_prayer_minutes", 15),
		window=num("prayer_window_minutes", 20) or 20,
		bounce=num("bounce_minutes", 25),
		hold=cint(s.get("hold_delivery_in_prayer")) if s.get("hold_delivery_in_prayer") is not None else 1,
		batch=max(1, cint(s.get("fire_batch_size")) or 3),
		stagger=max(1, cint(s.get("fire_stagger_minutes")) or 2),
	)


# --------------------------------------------------------------------------- schedule (API + cache)
def _fetch_month(lat, lng, year, month, tz=None):
	import requests

	# timezonestring is sent explicitly: without it the API returns the times in whatever zone it
	# infers from the coordinates, so one mistyped latitude silently moves every prayer of the month.
	tz = tz or DEFAULT_TZ
	r = requests.get(API.format(year=year, month=month),
					 params={"latitude": lat, "longitude": lng, "method": 4, "timezonestring": tz}, timeout=15)
	r.raise_for_status()
	out = {}
	for d in r.json().get("data") or []:
		day = datetime.strptime(d["date"]["gregorian"]["date"], "%d-%m-%Y").date()
		t = d["timings"]
		out[day] = ({k: t[k.title()][:5] for k in PRAYERS}, tz)
	return out


def refresh_schedule(outlet=None, days=CACHE_DAYS):
	"""Cache the next `days` days of prayer times per outlet (daily scheduler job; also an Admin button)."""
	outlets = [outlet] if outlet else frappe.get_all("RPOS Outlet", filters={"disabled": 0}, pluck="name")
	log = []
	for name in outlets:
		o = frappe.get_cached_doc("RPOS Outlet", name)
		lat, lng = _coords(o)
		tz = outlet_tz(name)
		start = outlet_now(name).date()
		end = add_days(start, days - 1)
		got, source = {}, "AlAdhan (Umm al-Qura)"
		try:
			months = {(start.year, start.month), (end.year, end.month)}
			for y, m in sorted(months):
				got.update(_fetch_month(lat, lng, y, m, tz))
		except Exception as e:
			frappe.log_error(title=f"Restaurant POS: prayer times API failed for {name}")
			source = "Local calculation (API unavailable)"
			log.append(f"{name}: API failed ({str(e)[:120]}), using local calculation")
		for i in range(days):
			day = add_days(start, i)
			if day in got:
				times, _tz_reported = got[day]
				src = source
			else:
				pt = st.prayer_times(day, lat, lng)
				times, src = {k: st.clock(pt[k]) for k in PRAYERS}, "Local calculation"
			key = f"{name}::{day}"  # one row per outlet and date, even if refreshes overlap
			for dup in frappe.get_all("RPOS Prayer Time", filters={"outlet": name, "date": day, "name": ["!=", key]}, pluck="name"):
				frappe.delete_doc("RPOS Prayer Time", dup, ignore_permissions=True, force=True)
			values = {"outlet": name, "date": day, "source": src, "timezone": tz, **times}
			if frappe.db.exists("RPOS Prayer Time", key):
				frappe.db.set_value("RPOS Prayer Time", key, values)
			else:
				try:
					frappe.get_doc({"doctype": "RPOS Prayer Time", **values}).insert(ignore_permissions=True, set_name=key)
				except frappe.DuplicateEntryError:
					frappe.db.set_value("RPOS Prayer Time", key, values)
		frappe.db.delete("RPOS Prayer Time", {"outlet": name, "date": ["<", add_days(start, -7)]})
		log.append(f"{name}: {days} days cached ({source})")
	frappe.db.commit()
	return log


def times_for(outlet, day):
	"""({prayer: 'HH:MM'}, timezone, source) for one day: cache first, else local calculation."""
	row = frappe.db.get_value("RPOS Prayer Time", {"outlet": outlet, "date": day}, [*PRAYERS, "timezone", "source"], as_dict=True)
	if row and all(row.get(k) for k in PRAYERS):
		# The stored timezone is recorded for diagnosis only. Anchoring to it would make a row
		# cached while the API reported another zone move that whole day's windows, so the times
		# are read as what they are: wall-clock times on the restaurant's own clock.
		return {k: row[k] for k in PRAYERS}, outlet_tz(outlet), row.source
	lat, lng = _coords(frappe.get_cached_doc("RPOS Outlet", outlet))
	pt = st.prayer_times(getdate(day), lat, lng)
	return {k: st.clock(pt[k]) for k in PRAYERS}, outlet_tz(outlet), "Local calculation"


# --------------------------------------------------------------------------- phases
def windows(outlet, around=None):
	"""Prayer windows from yesterday to tomorrow as aware datetimes (enough to answer "what phase is it now")."""
	cfg = _settings()
	out = []
	# the restaurant's date: on a bench in another time zone the server's date can already be
	# tomorrow (or still yesterday) while the restaurant is mid-service
	base = getdate(around) if around else outlet_now(outlet).date()
	for offset in (-1, 0, 1):
		day = add_days(base, offset)
		times, tz, source = times_for(outlet, day)
		zone = _tz(tz)
		for k in PRAYERS:
			hh, mm = (int(x) for x in times[k].split(":"))
			adhan = datetime(day.year, day.month, day.day, hh, mm, tzinfo=zone)
			out.append(frappe._dict(prayer=k, adhan=adhan, pre=adhan - timedelta(minutes=cfg.pre),
									end=adhan + timedelta(minutes=cfg.window),
									bounce_end=adhan + timedelta(minutes=cfg.window + cfg.bounce), source=source, tz=tz))
	return out, cfg


def phase(outlet, now=None):
	"""Current phase: {'phase': 'pre'|'prayer'|'bounce'|None, 'prayer', 'adhan', 'end'...} (aware datetimes)."""
	zone = _tz(outlet_tz(outlet))
	# windows around the instant asked about, not around today
	wins, cfg = windows(outlet, around=now.astimezone(zone).date() if now else None)
	now = now or datetime.now(zone)
	for w in wins:
		if w.pre <= now < w.adhan:
			return frappe._dict(phase="pre", win=w, cfg=cfg)
		if w.adhan <= now < w.end:
			return frappe._dict(phase="prayer", win=w, cfg=cfg)
		if w.end <= now < w.bounce_end:
			return frappe._dict(phase="bounce", win=w, cfg=cfg)
	return frappe._dict(phase=None, win=None, cfg=cfg)


def _ms(dt):
	return int(dt.timestamp() * 1000)


def _to_system(dt):
	"""Aware datetime -> naive datetime in the site's time zone (how Frappe stores Datetime fields)."""
	return dt.astimezone(_tz(get_system_timezone())).replace(tzinfo=None)


def boot_info(outlet):
	"""For the POS screens: today's windows as epoch milliseconds, so the browser can show the phase in any time zone."""
	try:
		wins, cfg = windows(outlet)
	except Exception:
		frappe.log_error(title="Restaurant POS: prayer windows")
		return {"enabled": 0}
	tz_now = datetime.now(_tz(wins[0].tz if wins else DEFAULT_TZ))
	today = tz_now.date()  # the outlet's date, not the server's
	return {
		# UTC offsets (minutes) so the browser shows times in the outlet's clock and charts in the server's clock
		"outlet_offset": int(tz_now.utcoffset().total_seconds() // 60),
		"server_offset": int(datetime.now(_tz(get_system_timezone())).utcoffset().total_seconds() // 60),
		"enabled": cfg.enabled,
		"hold": cfg.hold,
		"source": wins[5].source if len(wins) > 5 else "",
		"windows": [{"prayer": w.prayer, "label": _(w.prayer.title()), "adhan": w.adhan.strftime("%H:%M"),
					 "pre": _ms(w.pre), "at": _ms(w.adhan), "end": _ms(w.end), "bounce_end": _ms(w.bounce_end),
					 "today": w.adhan.date() == today} for w in wins],
		"held": frappe.db.count("RPOS KOT", {"outlet": outlet, "status": "Held"}),
	}


# --------------------------------------------------------------------------- holding and firing tickets
def maybe_hold(kot, order, outlet):
	"""Called when a ticket is created: delivery tickets created during a prayer window wait for the bounce."""
	if order.order_type != "Delivery":
		return False
	ph = phase(outlet)
	if not (ph.cfg.enabled and ph.cfg.hold and ph.phase == "prayer"):
		return False
	same = frappe.db.get_value("RPOS KOT", {"order": order.name, "status": "Held", "name": ["!=", kot]}, "fire_at")
	if same:
		fire_at_sys = same  # all station tickets of one order fire together
	else:
		orders = cint(frappe.db.sql("""select count(distinct `order`) from `tabRPOS KOT` where outlet=%s and status='Held'
			and name != %s""", (outlet, kot))[0][0])
		fire_at_sys = _to_system(ph.win.end + timedelta(minutes=(orders // ph.cfg.batch) * ph.cfg.stagger))
	frappe.db.set_value("RPOS KOT", kot, {"status": "Held", "fire_at": fire_at_sys, "held_for": ph.win.prayer.title()},
						update_modified=False)
	return True


def to_ms(naive_system_dt):
	"""Naive site-time Datetime (as stored) -> epoch milliseconds, for the browser."""
	if not naive_system_dt:
		return None
	dt = frappe.utils.get_datetime(naive_system_dt).replace(tzinfo=_tz(get_system_timezone()))
	return _ms(dt)


def fire_due(outlet=None):
	"""Release held tickets whose fire time has come (scheduler every minute, and lazily from the KDS)."""
	filters = {"status": "Held", "fire_at": ["<=", frappe.utils.now_datetime()]}
	if outlet:
		filters["outlet"] = outlet
	due = frappe.get_all("RPOS KOT", filters=filters, fields=["name", "outlet"], order_by="fire_at asc, creation asc", limit=200)
	for k in due:
		_fire(k.name)
	if due:
		from restaurant_pos.api import _publish

		for o in {k.outlet for k in due}:
			_publish(o, "kot", fired=[k.name for k in due if k.outlet == o])
	return len(due)


def _fire(kot):
	now = frappe.utils.now_datetime()
	# the kitchen timer starts when the ticket is fired, not when it was held
	frappe.db.sql("update `tabRPOS KOT` set status='New', creation=%s, modified=%s where name=%s and status='Held'", (now, now, kot))


def fire_due_all():
	"""Scheduler (every minute)."""
	fire_due()
	frappe.db.commit()


@frappe.whitelist()
def fire_now(kot):
	from restaurant_pos.api import KITCHEN, _publish, _staff

	from restaurant_pos.api import _outlet

	_staff(None, KITCHEN)
	k = frappe.db.get_value("RPOS KOT", kot, ["outlet", "order", "status"], as_dict=True)
	if not k or k.outlet != _outlet().name:
		frappe.throw(_("Ticket not found"))
	if k.status != "Held":
		return False
	names = frappe.get_all("RPOS KOT", filters={"order": k.order, "status": "Held"}, pluck="name")
	for n in names:
		_fire(n)
	_publish(k.outlet, "kot", kots=names, fired=names)
	return True


@frappe.whitelist()
def get_prayer_info():
	from restaurant_pos.api import WAITER, _outlet, _staff

	_staff(None, WAITER)
	return boot_info(_outlet().name)


@frappe.whitelist()
def refresh_now():
	from restaurant_pos.api import ADMIN, _outlet, _staff

	_staff(None, ADMIN)
	frappe.enqueue("restaurant_pos.prayer.refresh_schedule", queue="short", outlet=_outlet().name, enqueue_after_commit=True)
	return [_("Refreshing prayer times in the background. They update within a minute.")]
