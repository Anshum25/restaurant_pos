# Copyright (c) 2026, Restaurant POS and contributors
import frappe
from frappe.model.document import Document


class RPOSSettings(Document):
	def on_update(self):
		frappe.clear_document_cache(self.doctype, self.name)
