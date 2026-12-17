"""Put the site on Saudi time and drop the prayer-time cache that was built on another clock.

The bench was installed on Indian time, so every Datetime Frappe stored -- bill posting times,
shift opens, ticket ages -- was recorded on a clock 2.5 hours ahead of the restaurant, and the
cached prayer rows were anchored to whatever time zone the prayer-times API inferred. Both are
corrected here. The cache is deleted rather than rewritten so `prayer.refresh_schedule` rebuilds
it from the API with the time zone sent explicitly.

Only runs where the site is not already on Saudi time, and it says in the log what it changed, so
an administrator who has deliberately chosen another zone can see what happened and set it back.
"""

import frappe

TZ = "Asia/Riyadh"


def execute():
	s = frappe.get_single("System Settings")
	was = s.time_zone
	if was == TZ:
		return
	s.time_zone = TZ
	s.flags.ignore_mandatory = True
	s.save(ignore_permissions=True)
	frappe.clear_cache()
	# the rows carry a timezone the code no longer trusts; refetch them against the right one
	frappe.db.delete("RPOS Prayer Time")
	frappe.enqueue("restaurant_pos.prayer.refresh_schedule", queue="long", enqueue_after_commit=True)
	print(f"Restaurant POS: site time zone {was or '(unset)'} -> {TZ}; prayer-time cache cleared for refetch")
