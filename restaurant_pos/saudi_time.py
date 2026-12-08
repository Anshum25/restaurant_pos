"""Saudi time helpers for the reports: prayer times, Hijri dates and the demand calendar.

Pure Python (no Frappe import) so it can be unit-tested without a bench.

* Prayer times follow the Umm al-Qura convention used in Saudi Arabia: Fajr at 18.5 degrees below the
  horizon, Isha 90 minutes after Maghrib (120 in Ramadan), standard Asr shadow factor. Accurate to about
  a minute, which is enough for staffing and prep planning.
* Hijri dates use the `hijridate` package (official Umm al-Qura tables) when it is installed, otherwise
  the arithmetic Islamic calendar, which can differ from Umm al-Qura by a day.
"""

import math
from datetime import date, timedelta

MONTHS_SHORT = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def fmt_date(d, year=True):
	"""A date in the POS's one format, "08 Dec 2026" (rpos.js RP_DATE), whatever the server locale or
	System Settings say. Accepts a date / datetime or a "YYYY-MM-DD..." string; "" for nothing."""
	if not d:
		return ""
	if isinstance(d, str):
		d = date.fromisoformat(d[:10])
	out = f"{d.day:02d} {MONTHS_SHORT[d.month - 1]}"
	return f"{out} {d.year}" if year else out


# Riyadh (used when an outlet has no coordinates)
DEFAULT_LAT = 24.7136
DEFAULT_LNG = 46.6753
SAUDI_UTC_OFFSET = 3.0

PRAYERS = (
	("fajr", "Fajr"),
	("dhuhr", "Dhuhr"),
	("asr", "Asr"),
	("maghrib", "Maghrib"),
	("isha", "Isha"),
)


# --------------------------------------------------------------------------- prayer times
def _rad(d):
	return d * math.pi / 180


def _deg(r):
	return r * 180 / math.pi


def _fix(a, b):
	a -= b * math.floor(a / b)
	return a + b if a < 0 else a


def _julian(y, m, d):
	if m <= 2:
		y -= 1
		m += 12
	a = math.floor(y / 100)
	b = 2 - a + math.floor(a / 4)
	return math.floor(365.25 * (y + 4716)) + math.floor(30.6001 * (m + 1)) + d + b - 1524.5


def _sun(jd):
	d = jd - 2451545.0
	g = _fix(357.529 + 0.98560028 * d, 360)
	q = _fix(280.459 + 0.98564736 * d, 360)
	lon = _fix(q + 1.915 * math.sin(_rad(g)) + 0.02 * math.sin(_rad(2 * g)), 360)
	e = 23.439 - 0.00000036 * d
	ra = _fix(_deg(math.atan2(math.cos(_rad(e)) * math.sin(_rad(lon)), math.cos(_rad(lon)))) / 15, 24)
	return _deg(math.asin(math.sin(_rad(e)) * math.sin(_rad(lon)))), q / 15 - ra


def prayer_times(day, lat=None, lng=None, utc_offset=SAUDI_UTC_OFFSET, ramadan=None):
	"""Adhan times for one day as {prayer_id: hours after local midnight (float)}."""
	lat = DEFAULT_LAT if lat is None else float(lat)
	lng = DEFAULT_LNG if lng is None else float(lng)
	if ramadan is None:
		ramadan = hijri(day)[1] == 9
	jd = _julian(day.year, day.month, day.day) - lng / (15 * 24)

	def mid_day(t):
		return _fix(12 - _sun(jd + t)[1], 24)

	def angle_time(angle, t, before_noon=False):
		decl = _sun(jd + t)[0]
		c = (-math.sin(_rad(angle)) - math.sin(_rad(decl)) * math.sin(_rad(lat))) / (
			math.cos(_rad(decl)) * math.cos(_rad(lat))
		)
		span = _deg(math.acos(max(-1.0, min(1.0, c)))) / 15
		return mid_day(t) + (-span if before_noon else span)

	def asr_time(t):
		decl = _sun(jd + t)[0]
		angle = -_deg(math.atan(1 / (1 + math.tan(_rad(abs(lat - decl))))))
		return angle_time(angle, t)

	adj = utc_offset - lng / 15
	maghrib = angle_time(0.833, 18 / 24) + adj
	return {
		"fajr": angle_time(18.5, 5 / 24, True) + adj,
		"dhuhr": mid_day(12 / 24) + adj + 1 / 60,
		"asr": asr_time(13 / 24) + adj,
		"maghrib": maghrib,
		"isha": maghrib + (2 if ramadan else 1.5),
	}


def clock(hours):
	"""17.75 -> '17:45'"""
	total = round(hours * 60) % (24 * 60)
	return f"{total // 60:02d}:{total % 60:02d}"


# --------------------------------------------------------------------------- Hijri calendar
HIJRI_MONTHS = (
	"Muharram", "Safar", "Rabi al-Awwal", "Rabi al-Thani", "Jumada al-Ula", "Jumada al-Akhirah",
	"Rajab", "Shaban", "Ramadan", "Shawwal", "Dhu al-Qadah", "Dhu al-Hijjah",
)

try:  # official Umm al-Qura tables, if the package is installed on the bench
	from hijridate import Gregorian as _Gregorian
except ImportError:  # pragma: no cover - depends on the bench
	try:
		from hijri_converter import Gregorian as _Gregorian
	except ImportError:
		_Gregorian = None


def _hijri_arithmetic(day):
	"""Arithmetic (tabular) Islamic calendar. Within a day of Umm al-Qura."""
	jd = day.toordinal() + 1721425  # proleptic Gregorian ordinal -> Julian Day Number
	n = jd - 1948440 + 10632
	cycle = (n - 1) // 10631
	n = n - 10631 * cycle + 354
	j = ((10985 - n) // 5316) * ((50 * n) // 17719) + (n // 5670) * ((43 * n) // 15238)
	n = n - ((30 - j) // 15) * ((17719 * j) // 50) - (j // 16) * ((15238 * j) // 43) + 29
	month = (24 * n) // 709
	return 30 * cycle + j - 30, month, n - (709 * month) // 24


def hijri(day):
	"""(year, month, day) in the Hijri calendar."""
	if _Gregorian is not None:
		try:
			h = _Gregorian(day.year, day.month, day.day).to_hijri()
			return h.year, h.month, h.day
		except (ValueError, OverflowError):  # outside the Umm al-Qura table range
			pass
	return _hijri_arithmetic(day)


def hijri_label(day):
	y, m, d = hijri(day)
	try:  # translated on the Arabic screen; this module also works without frappe
		from frappe import _
	except ImportError:
		_ = str
	return f"{d} {_(HIJRI_MONTHS[m - 1])} {y}"


HIJRI_SOURCE = "Umm al-Qura" if _Gregorian is not None else "arithmetic Hijri calendar (may differ by one day)"


# --------------------------------------------------------------------------- demand calendar
# Sufra RMS demand model. Multipliers are planning assumptions: tune them to your own history.
PAYDAY = 27  # government payday
FALLBACK_WEEKDAY_INDEX = (0.86, 0.83, 0.87, 0.95, 1.24, 1.28, 1.12)  # Sun..Sat, used without sales history


def calendar_factor(day):
	"""Demand multiplier for paydays, Ramadan and the two Eids (1.0 = a normal day)."""
	f = 1.0
	if day.day >= PAYDAY or day.day <= 1:
		f *= 1.12
	if 20 <= day.day <= 25:
		f *= 0.95  # pre-payday dip
	_, hm, hd = hijri(day)
	if hm == 9:
		f *= 1.18  # Ramadan: iftar and suhoor peaks
	if hm == 10 and hd <= 3:
		f *= 1.35  # Eid al-Fitr
	if hm == 12 and 10 <= hd <= 13:
		f *= 1.3  # Eid al-Adha
	if (day.month, day.day) == (2, 22):
		f *= 1.2  # Founding Day
	if (day.month, day.day) == (9, 23):
		f *= 1.25  # National Day
	return f


def calendar_events(start, days):
	"""Dated events in [start, start + days) with expected impact and the action to take."""
	out = []
	for i in range(days):
		day = start + timedelta(days=i)
		_, hm, hd = hijri(day)
		if hm == 9 and hd == 1:
			out.append((day, "Ramadan begins", "+18% sales; iftar peak 17:30-19:30, suhoor 00:00-03:00",
						"Switch to the Ramadan menu and shift pattern; pre-order dates and laban"))
		if hm == 10 and hd == 1:
			out.append((day, "Eid al-Fitr", "+35% for 3 days, family tables full",
						"Open bookings for the family floor; add Eid platters"))
		if hm == 12 and hd == 10:
			out.append((day, "Eid al-Adha", "Lamb prices rise 2-3 weeks before",
						"Lock the lamb contract price 3 weeks ahead"))
		if day.day == PAYDAY:
			out.append((day, "Payday", "+12% for 3 days", "Add one server per floor for the payday weekend"))
		if (day.month, day.day) == (2, 22):
			out.append((day, "Founding Day", "Public holiday, +20% dine-in", "Heritage menu feature, extra qahwa stock"))
		if (day.month, day.day) == (9, 23):
			out.append((day, "Saudi National Day", "Public holiday, +25% in the evening",
						"Green packaging, rooftop bookings"))
	return out


def weekday_sun0(day):
	"""Weekday with Sunday = 0 (Saudi week starts on Sunday)."""
	return (day.weekday() + 1) % 7


WEEKDAYS_SUN0 = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")


def daterange(start, end):
	"""Every date from start to end, inclusive."""
	d = start
	while d <= end:
		yield d
		d += timedelta(days=1)


def to_date(v):
	return v if isinstance(v, date) else date.fromisoformat(str(v))
