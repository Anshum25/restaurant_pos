"""RPOS Admin must exist before the DocTypes that grant it permissions are synced."""

import frappe


def execute():
	if not frappe.db.exists("Role", "RPOS Admin"):
		frappe.get_doc({"doctype": "Role", "role_name": "RPOS Admin", "desk_access": 1}).insert(ignore_permissions=True)
