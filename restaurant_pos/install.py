"""Install / uninstall helpers. Everything here is defensive: install must never fail."""

import frappe
from frappe import _

# Only two desk roles. What a person can do on the POS screen comes from their RPOS Staff
# "POS Role" (Waiter / Cashier / Kitchen / Manager), chosen when they log in with their PIN.
#   RPOS Manager: back office (menu, staff, outlet settings, reports) + POS
#   RPOS User:    the shared POS tablet / counter login (POS screen only)
ROLES = ["RPOS Manager", "RPOS User"]
OLD_ROLES = ["RPOS Owner", "RPOS Cashier", "RPOS Waiter", "RPOS Kitchen", "RPOS Inventory"]


def before_install():
	create_roles()


def after_install():
	ensure_roles()
	frappe.db.savepoint("rpos_auto_setup")
	try:
		auto_setup()
	except Exception:
		frappe.db.rollback(save_point="rpos_auto_setup")
		# A brand-new site may not have a company yet; the POS shows a Setup screen instead.
		frappe.log_error(title="Restaurant POS: automatic setup skipped")
	frappe.db.commit()


def after_migrate():
	ensure_roles()


def create_roles():
	for role in ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(ignore_permissions=True)


def ensure_roles():
	"""Roles + default stations and discount reasons (safe to run repeatedly)."""
	create_roles()
	for station, stype in (("Kitchen", "Kitchen"), ("Bar", "Bar")):
		if not frappe.db.exists("RPOS Kitchen Station", station):
			frappe.get_doc({"doctype": "RPOS Kitchen Station", "station_name": station, "station_type": stype}).insert(
				ignore_permissions=True
			)
	for reason in ("Regular Customer", "Complaint", "Staff Meal", "Manager Special"):
		if not frappe.db.exists("RPOS Discount Reason", reason):
			frappe.get_doc({"doctype": "RPOS Discount Reason", "reason": reason}).insert(ignore_permissions=True)


def auto_setup():
	"""Create a ready-to-use outlet from the default company, if one exists."""
	if frappe.db.count("RPOS Outlet"):
		return
	company = frappe.defaults.get_global_default("company") or frappe.db.get_value("Company", {}, "name")
	if not company:
		return
	from restaurant_pos.api import do_quick_setup

	do_quick_setup(
		company=company,
		outlet_name=_("Main Restaurant"),
		tables=10,
		import_items=0,
		manager_pin=None,
	)


def before_uninstall():
	# Our DocTypes are removed by Frappe. Standard Sales Invoices / Payment Entries created by the
	# POS remain as normal accounting documents. Only remove our roles' assignment is left to the admin.
	pass
