"""Create the records the Moyasar gateway needs: Mode of Payment "Moyasar" and, when the Frappe `payments` app
provides the DocType, the Payment Gateway "Moyasar". No keys are written here."""

import frappe


def execute():
	from restaurant_pos.moyasar.setup import ensure_mode_of_payment, ensure_payment_gateway

	frappe.reload_doc("restaurant_pos", "doctype", "moyasar_settings")
	frappe.reload_doc("restaurant_pos", "doctype", "moyasar_payment")
	frappe.reload_doc("restaurant_pos", "doctype", "moyasar_webhook_log")
	ensure_mode_of_payment()
	ensure_payment_gateway()
