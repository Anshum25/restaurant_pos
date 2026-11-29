# Copyright (c) 2026, Restaurant POS and contributors
from frappe.model.document import Document
from frappe.utils import flt


class RPOSPurchase(Document):
	def validate(self):
		net = 0
		for it in self.items:
			it.amount = flt(flt(it.qty) * flt(it.rate), 2)
			net += it.amount
		self.net_total = net
		self.tax_amount = flt(net * flt(self.tax_rate) / 100, 2)
		self.grand_total = flt(net + self.tax_amount, 2)
