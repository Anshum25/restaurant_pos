# Copyright (c) 2026, Restaurant POS and contributors
import frappe
from frappe import _
from frappe.model.document import Document


class RPOSTable(Document):
	def validate(self):
		if self.floor and frappe.db.get_value("RPOS Floor", self.floor, "outlet") != self.outlet:
			frappe.throw(_("Floor {0} belongs to another outlet").format(self.floor))
		if self.status == "Available":
			self.current_order = None
