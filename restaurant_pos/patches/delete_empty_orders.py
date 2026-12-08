"""One-time cleanup: orders that were opened but never given a dish.

The POS used to create the order as soon as a table or the takeaway screen was opened, so every
look at the POS left an empty order behind. Orders are now created with their first dish. These
never reached the kitchen or a bill: delete them and free their tables. Only running orders are
touched: the empty Cancelled orders merge_orders leaves behind are history and stay.
"""

import frappe

ACTIVE = ("Open", "On Hold", "Billed")


def execute():
	empty = frappe.db.sql_list(
		"""select o.name from `tabRPOS Order` o
		where o.status in %(active)s and ifnull(o.external_order_id, '') = ''
		and not exists (select 1 from `tabRPOS Order Item` i where i.parent = o.name and i.parenttype = 'RPOS Order')
		and not exists (select 1 from `tabRPOS Bill` b where b.`order` = o.name)
		and not exists (select 1 from `tabRPOS KOT` k where k.`order` = o.name)""",
		{"active": ACTIVE},
	)
	for name in empty:
		for t in frappe.get_all("RPOS Table", filters={"current_order": name}, pluck="name"):
			frappe.db.set_value("RPOS Table", t, {"status": "Available", "current_order": None}, update_modified=False)
		for r in frappe.get_all("RPOS Reservation", filters={"order": name}, pluck="name"):
			frappe.db.set_value("RPOS Reservation", r, "order", None, update_modified=False)
		frappe.delete_doc("RPOS Order", name, ignore_permissions=True, force=True)
	# tables left Occupied without a running order
	for t in frappe.get_all("RPOS Table", filters={"status": "Occupied"}, fields=["name", "current_order"]):
		if not t.current_order or frappe.db.get_value("RPOS Order", t.current_order, "status") not in ACTIVE:
			frappe.db.set_value("RPOS Table", t.name, {"status": "Available", "current_order": None}, update_modified=False)
