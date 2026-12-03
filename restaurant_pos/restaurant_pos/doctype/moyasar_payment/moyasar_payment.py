# Copyright (c) 2026, Restaurant POS and contributors
"""Moyasar Payment: one row per payment attempt. Written only by restaurant_pos.moyasar code; its status
is driven only by responses fetched from the Moyasar API (see moyasar/processing.py)."""

import frappe
from frappe import _
from frappe.model.document import Document


class MoyasarPayment(Document):
	def on_trash(self):
		frappe.throw(_("Moyasar Payment records are an audit trail and cannot be deleted."))
