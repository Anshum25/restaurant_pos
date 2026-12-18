"""Install / uninstall helpers. Everything here is defensive: install must never fail."""

import frappe
from frappe import _

# Every staff member is a normal ERPNext User who logs in at /login and lands on the POS portal.
# Three user types: Admin, Manager, Staff (Staff = Cashier / Waiter / Kitchen).
#   RPOS User:    base role every POS user has (POS page + read access)
#   RPOS Admin:   owner / back office: all users, menu, purchasing, approves material requests, settings
#   RPOS Manager: runs the floor: staff users, tables & floor plan, reports, raises material requests
#   RPOS Cashier: orders + payments, bills, shift
#   RPOS Waiter:  tables, orders, send to kitchen, pre-bill
#   RPOS Kitchen: kitchen screen + sold-out items only
ROLES = ["RPOS Admin", "RPOS Manager", "RPOS User", "RPOS Cashier", "RPOS Waiter", "RPOS Kitchen"]
OLD_ROLES = ["RPOS Owner", "RPOS Inventory"]

# One demo user per POS role (created by the create_pos_users patch).
# A random password is generated and printed once in the `bench migrate` output.
DEMO_USERS = [
	("admin@rpos.local", "POS Admin", "Admin"),
	("manager@rpos.local", "POS Manager", "Manager"),
	("cashier@rpos.local", "POS Cashier", "Cashier"),
	("waiter@rpos.local", "POS Waiter", "Waiter"),
	("kitchen@rpos.local", "POS Kitchen", "Kitchen"),
]


def before_install():
	create_roles()


def after_install():
	ensure_roles()
	try:
		ensure_erp_fields()
	except Exception:
		frappe.log_error(title="Restaurant POS: ERPNext reference fields skipped")
	frappe.db.savepoint("rpos_auto_setup")
	try:
		auto_setup()
	except Exception:
		frappe.db.rollback(save_point="rpos_auto_setup")
		# A brand-new site may not have a company yet; the POS shows a Setup screen instead.
		frappe.log_error(title="Restaurant POS: automatic setup skipped")
	try:
		create_demo_users()
	except Exception:
		frappe.log_error(title="Restaurant POS: demo users skipped")
	frappe.db.commit()


def after_migrate():
	ensure_roles()
	try:
		ensure_erp_fields()
	except Exception:
		frappe.log_error(title="Restaurant POS: ERPNext reference fields skipped")
	try:
		ensure_eatapp()
	except Exception:
		frappe.log_error(title="Restaurant POS: Eat App setup skipped")


def ensure_erp_fields():
	"""Reference back to the POS on ERPNext documents that have no field for it (safe to run repeatedly)."""
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	create_custom_fields({"Stock Reconciliation": [{
		"fieldname": "rpos_stock_count", "label": "POS Stock Count", "fieldtype": "Data",
		"insert_after": "purpose", "read_only": 1, "no_copy": 1, "in_standard_filter": 1}]}, update=True)


def ensure_eatapp():
	"""Read-only reference field on Sales Invoice + default status mapping (safe to run repeatedly)."""
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	create_custom_fields({"Sales Invoice": [{
		"fieldname": "rpos_eat_reservation_id", "label": "Eat App Reservation ID", "fieldtype": "Data",
		"insert_after": "remarks", "read_only": 1, "no_copy": 1, "print_hide": 1, "allow_on_submit": 1}]}, update=True)
	if not frappe.db.exists("DocType", "RPOS Eat App Settings"):
		return
	from restaurant_pos.eatapp.core import DEFAULT_STATUS_MAP

	s = frappe.get_single("RPOS Eat App Settings")
	if not s.status_map:
		for eat, pos, out in DEFAULT_STATUS_MAP:
			s.append("status_map", {"eat_status": eat, "pos_status": pos, "use_for_outbound": out})
		s.flags.ignore_permissions = True
		s.save()
	frappe.db.commit()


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
	ensure_wastage_type()
	from restaurant_pos.consumption import ensure_entry_type

	ensure_entry_type()
	ensure_workforce_defaults()
	from restaurant_pos.operations import ensure_cash_reasons

	ensure_cash_reasons()


def ensure_workforce_defaults():
	"""GOSI / levy defaults on sites that had RPOS Settings before these fields existed (never overwrites a value)."""
	# tabSingles has no creation column, so query it directly (frappe.db.get_value would order by creation)
	for field, value in (("gosi_saudi_percent", 12), ("gosi_expat_percent", 2), ("expat_levy", 800), ("void_wastage_entry", 1),
					   ("consume_stock_on_sale", 1)):
		if not frappe.db.sql("select 1 from `tabSingles` where doctype=%s and field=%s", ("RPOS Settings", field)):
			frappe.db.set_single_value("RPOS Settings", field, value)


def ensure_wastage_type():
	"""Stock Entry Type for spoiled / expired stock, read by the Waste report. A normal record, no core change."""
	from restaurant_pos.insights import WASTE_ENTRY_TYPE

	if frappe.db.exists("Stock Entry Type", WASTE_ENTRY_TYPE):
		return
	try:
		frappe.get_doc({"doctype": "Stock Entry Type", "purpose": "Material Issue"}).insert(
			ignore_permissions=True, set_name=WASTE_ENTRY_TYPE
		)
	except Exception:
		frappe.log_error(title="Restaurant POS: could not create the Wastage stock entry type")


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


def create_demo_users():
	"""One ERPNext user per POS role, linked to an RPOS Staff record (reuses an unlinked staff of that role)."""
	from restaurant_pos.api import create_pos_user

	create_roles()
	for email, full_name, role_type in DEMO_USERS:
		if frappe.db.exists("RPOS Staff", {"user": email}):
			continue
		password = None
		if not frappe.db.exists("User", email):
			password = frappe.generate_hash(length=12)
			print(f"Restaurant POS demo user: {email} / {password}")
		create_pos_user(email, full_name, role_type, password)
		staff = frappe.db.get_value("RPOS Staff", {"role_type": role_type, "user": ["is", "not set"]}, "name")
		doc = frappe.get_doc("RPOS Staff", staff) if staff else frappe.new_doc("RPOS Staff")
		doc.update({"staff_name": doc.staff_name or full_name, "role_type": role_type, "user": email, "enabled": 1})
		doc.flags.ignore_mandatory = True
		doc.save(ignore_permissions=True)


def before_uninstall():
	# Our DocTypes are removed by Frappe. Standard Sales Invoices / Payment Entries created by the
	# POS remain as normal accounting documents. Only remove our roles' assignment is left to the admin.
	pass
