"""Give each outlet its own menu and (re)create the Sufra dishes. Re-runs the idempotent Saudi setup."""

import frappe


def execute():
	try:
		from restaurant_pos.saudi_setup import run

		for line in run():
			print(f"Restaurant POS Saudi setup: {line}")
	except Exception:
		frappe.log_error(title="Restaurant POS: Saudi menu per outlet patch")
		print("Restaurant POS Saudi setup failed; see Error Log. Re-run it from POS > Settings.")
