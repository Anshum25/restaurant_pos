# Copyright (c) 2026, Restaurant POS and contributors
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class RPOSOutlet(Document):
	def validate(self):
		if flt(self.service_charge_percent) and not self.service_charge_account:
			frappe.throw(_("Please set a Service Charge Account (an income or liability account)."))
		if flt(self.packaging_charge) and not self.packaging_account:
			frappe.throw(_("Please set a Packaging Charge Account."))
		for fld in ("warehouse", "cost_center", "income_account", "service_charge_account", "packaging_account", "tip_account"):
			val = self.get(fld)
			if not val:
				continue
			dt = "Warehouse" if fld == "warehouse" else ("Cost Center" if fld == "cost_center" else "Account")
			if frappe.db.get_value(dt, val, "company") != self.company:
				frappe.throw(_("{0} {1} does not belong to company {2}").format(_(dt), val, self.company))
		if not self.payment_modes:
			self.append("payment_modes", {"mode_of_payment": "Cash", "is_cash": 1})
		seen = set()
		for p in self.payment_modes:
			if p.mode_of_payment in seen:
				frappe.throw(_("Mode of Payment {0} is listed twice").format(p.mode_of_payment))
			seen.add(p.mode_of_payment)

	def on_update(self):
		frappe.clear_document_cache(self.doctype, self.name)
