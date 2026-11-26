# Copyright (c) 2026, Restaurant POS and contributors
import frappe
from frappe import _
from frappe.model.document import Document


class RPOSStaff(Document):
	def validate(self):
		pin = self.pin or ""
		# Password fields hold "*****" when unchanged; only validate a newly typed PIN.
		if pin and set(pin) != {"*"}:
			if not pin.isdigit() or not 4 <= len(pin) <= 6:
				frappe.throw(_("PIN must be 4 to 6 digits"))
