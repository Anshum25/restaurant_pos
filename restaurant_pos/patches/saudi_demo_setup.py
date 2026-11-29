"""One-time Saudi restaurant setup (SAR company, VAT, menu with photos, floors, suppliers, materials).

Never fails the migrate: problems are printed and logged, and the Admin can re-run it from POS > Settings.
"""

import frappe


def execute():
	from restaurant_pos.install import create_roles

	create_roles()
	try:
		from restaurant_pos.saudi_setup import run

		for line in run():
			print(f"Restaurant POS Saudi setup: {line}")
	except Exception:
		frappe.log_error(title="Restaurant POS: Saudi setup patch")
		print("Restaurant POS Saudi setup failed; see Error Log. Re-run it from POS > Settings.")
