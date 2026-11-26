# Copyright (c) 2026, Restaurant POS and contributors
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint


class RPOSModifierGroup(Document):
	def validate(self):
		if cint(self.max_select) and cint(self.min_select) > cint(self.max_select):
			frappe.throw(_("Minimum choices cannot be more than maximum choices"))
