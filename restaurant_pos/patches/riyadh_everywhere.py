"""Finish moving the site to Saudi time (follows saudi_timezone).

saudi_timezone switched the site's zone, but each user still carried their own (Asia/Kolkata from the
first install). Frappe prefers a user's zone over the site's in the desk and merges it into
frappe.sys_defaults, so dates, "today" and ages on screen were still read on Indian time. And
scheduled jobs last run on the old clock, 2.5 hours ahead, looked "already run" until the new
clock caught up, which stalled every job, including releasing tickets held for prayer.
"""

import frappe
from frappe.utils import now_datetime

TZ = "Asia/Riyadh"


def execute():
	# direct SQL: saving each User would send emails / run validations for no reason
	frappe.db.sql("update `tabUser` set time_zone=%s where ifnull(time_zone, '') != %s", (TZ, TZ))
	frappe.db.sql("update `tabDefaultValue` set defvalue=%s where defkey='time_zone' and defvalue != %s", (TZ, TZ))
	now = now_datetime()
	frappe.db.sql("update `tabScheduled Job Type` set last_execution=%s where last_execution > %s", (now, now))
	frappe.clear_cache()
