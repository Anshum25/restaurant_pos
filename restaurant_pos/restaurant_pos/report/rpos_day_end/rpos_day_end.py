# Copyright (c) 2026, Restaurant POS and contributors
from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt


def execute(filters=None):
	filters = frappe._dict(filters or {})
	bill_filters = {"status": "Paid", "posting_date": ["between", [filters.from_date, filters.to_date]]}
	if filters.outlet:
		bill_filters["outlet"] = filters.outlet
	if filters.shift:
		bill_filters["shift"] = filters.shift
	bills = frappe.get_all(
		"RPOS Bill",
		filters=bill_filters,
		fields=["name", "net_total", "discount_amount", "tax_amount", "rounding_adjustment", "payable_amount", "order_type"],
		limit=100000,
	)
	names = [b.name for b in bills]
	taxes, pays, types = defaultdict(float), defaultdict(float), defaultdict(float)
	if names:
		for t in frappe.get_all(
			"RPOS Bill Tax", filters={"parent": ["in", names], "parenttype": "RPOS Bill"}, fields=["description", "tax_amount"], limit=1000000
		):
			taxes[t.description] += flt(t.tax_amount)
		for p in frappe.get_all(
			"RPOS Bill Payment", filters={"parent": ["in", names], "parenttype": "RPOS Bill"}, fields=["mode_of_payment", "amount"], limit=1000000
		):
			pays[p.mode_of_payment] += flt(p.amount)
	for b in bills:
		types[b.order_type] += flt(b.payable_amount)

	log_filters = {"creation": ["between", [f"{filters.from_date} 00:00:00", f"{filters.to_date} 23:59:59"]]}
	if filters.outlet:
		log_filters["outlet"] = filters.outlet
	logs = defaultdict(lambda: [0, 0.0])
	for lg in frappe.get_all("RPOS Audit Log", filters=log_filters, fields=["log_type", "amount"], limit=100000):
		logs[lg.log_type][0] += 1
		logs[lg.log_type][1] += flt(lg.amount)

	total = sum(flt(b.payable_amount) for b in bills)
	discounts = sum(flt(b.discount_amount) for b in bills)
	rows = []

	def add(label, value=None, count=None, bold=0, indent=0):
		rows.append({"metric": label, "value": value, "count": count, "bold": bold, "indent": indent})

	add(_("Sales"), bold=1)
	add(_("Bills"), None, len(bills), indent=1)
	add(_("Items total (before discount)"), sum(flt(b.net_total) for b in bills), indent=1)
	add(_("Discounts"), -discounts, indent=1)
	for desc, amt in sorted(taxes.items()):
		add(desc, amt, indent=1)
	add(_("Round off"), sum(flt(b.rounding_adjustment) for b in bills), indent=1)
	add(_("Net collection"), total, bold=1, indent=1)
	add(_("Average bill"), total / len(bills) if bills else 0, indent=1)
	add(_("By order type"), bold=1)
	for k, v in sorted(types.items()):
		add(_(k), v, indent=1)
	add(_("Payment modes"), bold=1)
	for k, v in sorted(pays.items()):
		add(k, v, indent=1)
	add(_("Exceptions"), bold=1)
	for k in ("Item Void", "Order Cancel", "Discount", "Bill Reprint", "KOT Reprint", "Bill Cancel"):
		add(_(k), logs[k][1], logs[k][0], indent=1)

	columns = [
		{"fieldname": "metric", "label": _("Metric"), "fieldtype": "Data", "width": 300},
		{"fieldname": "value", "label": _("Amount"), "fieldtype": "Currency", "width": 160},
		{"fieldname": "count", "label": _("Count"), "fieldtype": "Int", "width": 100},
	]
	summary = [
		{"label": _("Net collection"), "value": total, "datatype": "Currency", "indicator": "Green"},
		{"label": _("Bills"), "value": len(bills), "datatype": "Int", "indicator": "Blue"},
		{"label": _("Discounts"), "value": discounts, "datatype": "Currency", "indicator": "Orange"},
		{"label": _("Voids"), "value": logs["Item Void"][1], "datatype": "Currency", "indicator": "Red"},
	]
	return columns, rows, None, None, summary
