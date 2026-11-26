"""Move users from the old 6 POS roles to the 2 new ones and drop the separate Kitchen Display page."""

import frappe

from restaurant_pos.install import OLD_ROLES, create_roles


def execute():
	create_roles()
	for user, role in frappe.get_all(
		"Has Role", filters={"role": ["in", OLD_ROLES], "parenttype": "User"}, fields=["parent", "role"], as_list=True
	):
		new = "RPOS Manager" if role == "RPOS Owner" else "RPOS User"
		if not frappe.db.exists("Has Role", {"parent": user, "role": new, "parenttype": "User"}):
			u = frappe.get_doc("User", user)
			u.append("roles", {"role": new})
			u.save(ignore_permissions=True)
	for role in OLD_ROLES:
		frappe.db.delete("Has Role", {"role": role})
		frappe.db.delete("Custom DocPerm", {"role": role})
		if frappe.db.exists("Role", role):
			frappe.delete_doc("Role", role, force=True, ignore_permissions=True)
	if frappe.db.exists("Page", "rpos-kds"):
		frappe.delete_doc("Page", "rpos-kds", force=True, ignore_permissions=True)
	# PINs are now exactly 4 digits. Staff with an older 5-6 digit PIN must get a new one
	# (Manager → Staff on the POS screen).
