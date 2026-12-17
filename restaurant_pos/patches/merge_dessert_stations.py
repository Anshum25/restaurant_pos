"""One dessert station, not two.

"Dessert" came with the first (Indian) set-up and "Desserts" with the Sufra one, so the kitchen saw two
dessert stations and dishes were split between them. Everything pointing at "Dessert" (dishes,
categories, order lines, kitchen tickets) moves to "Desserts" and "Dessert" is removed. Safe to re-run.
"""

import frappe

KEEP, DROP = "Desserts", "Dessert"


def execute():
	if not frappe.db.exists("RPOS Kitchen Station", DROP):
		return
	if not frappe.db.exists("RPOS Kitchen Station", KEEP):
		# only the old one exists: just give it the Sufra name
		frappe.rename_doc("RPOS Kitchen Station", DROP, KEEP, force=True, show_alert=False)
		frappe.db.set_value("RPOS Kitchen Station", KEEP, "station_name", KEEP)
		return
	# merge=True re-points every Link to "Dessert" (menu items, categories, order items, KOTs) at "Desserts"
	frappe.rename_doc("RPOS Kitchen Station", DROP, KEEP, merge=True, force=True, show_alert=False)
	frappe.db.set_value("RPOS Kitchen Station", KEEP, {"station_name": KEEP, "station_type": "Dessert"})
	frappe.clear_cache()
