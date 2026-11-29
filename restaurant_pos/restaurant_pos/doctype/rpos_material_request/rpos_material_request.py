# Copyright (c) 2026, Restaurant POS and contributors
from frappe.model.document import Document
from frappe.utils import flt


class RPOSMaterialRequest(Document):
	def validate(self):
		total = 0
		for it in self.items:
			qty = flt(it.approved_qty) if self.status not in ("Pending", "Rejected", "Cancelled") else flt(it.qty)
			it.amount = flt(qty * flt(it.rate), 2)
			total += it.amount
		self.total_estimate = total
