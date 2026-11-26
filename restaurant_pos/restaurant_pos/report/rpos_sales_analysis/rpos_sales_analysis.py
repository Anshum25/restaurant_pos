# Copyright (c) 2026, Restaurant POS and contributors
from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt


def _key(group_by, item, bill, staff):
	if group_by == "Item":
		return item.item_name
	if group_by == "Category":
		return item.category
	if group_by == "Waiter":
		return staff.get(bill.waiter, bill.waiter)
	if group_by == "Table":
		return bill.table_name
	if group_by == "Hour":
		return str(bill.posting_time or "0").split(":")[0].zfill(2) + ":00"
	if group_by == "Order Type":
		return bill.order_type
	return str(bill.posting_date)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	group_by = filters.group_by or "Item"
	bill_filters = {"status": "Paid", "posting_date": ["between", [filters.from_date, filters.to_date]]}
	if filters.outlet:
		bill_filters["outlet"] = filters.outlet
	bills = {
		b.name: b
		for b in frappe.get_all(
			"RPOS Bill",
			filters=bill_filters,
			fields=["name", "waiter", "table_name", "order_type", "posting_date", "posting_time"],
			limit=100000,
		)
	}
	staff = dict(frappe.get_all("RPOS Staff", fields=["name", "staff_name"], as_list=True))
	agg = defaultdict(lambda: {"qty": 0.0, "amount": 0.0, "bills": set()})
	if bills:
		for it in frappe.get_all(
			"RPOS Bill Item",
			filters={"parent": ["in", list(bills)], "parenttype": "RPOS Bill"},
			fields=["parent", "item_name", "category", "qty", "amount"],
			limit=1000000,
		):
			key = _key(group_by, it, bills[it.parent], staff) or _("(not set)")
			a = agg[key]
			a["qty"] += flt(it.qty)
			a["amount"] += flt(it.amount)
			a["bills"].add(it.parent)
	total = sum(a["amount"] for a in agg.values()) or 1
	rows = [
		{"group": k, "qty": a["qty"], "amount": a["amount"], "bills": len(a["bills"]), "share": a["amount"] / total * 100}
		for k, a in agg.items()
	]
	if group_by in ("Hour", "Date"):
		rows.sort(key=lambda r: r["group"])
	else:
		rows.sort(key=lambda r: -r["amount"])
	columns = [
		{"fieldname": "group", "label": _(group_by), "fieldtype": "Data", "width": 260},
		{"fieldname": "qty", "label": _("Qty Sold"), "fieldtype": "Float", "width": 110},
		{"fieldname": "amount", "label": _("Sales (before bill discount)"), "fieldtype": "Currency", "width": 200},
		{"fieldname": "bills", "label": _("Bills"), "fieldtype": "Int", "width": 90},
		{"fieldname": "share", "label": _("Share %"), "fieldtype": "Percent", "width": 100},
	]
	chart = {
		"data": {
			"labels": [r["group"] for r in rows[:15]],
			"datasets": [{"name": _("Sales"), "values": [r["amount"] for r in rows[:15]]}],
		},
		"type": "bar",
	}
	return columns, rows, None, chart
