"""Staff now log in with their own ERPNext user. Create the per-role roles and one demo user per role."""

import frappe

from restaurant_pos.install import create_demo_users


def execute():
	frappe.flags.in_patch = True
	create_demo_users()
