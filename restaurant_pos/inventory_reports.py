"""Inventory reports for the POS report screen (registered in reports.py): stock counts & variance, lots & expiry,
receiving quality checks, staff meals & complimentary food."""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt

from restaurant_pos import inventory, inventory_core as core
from restaurant_pos.reports_ops import _outlets, _pct, _sql


def _not_ready():
	return {"kpis": [], "note": _("Run bench migrate to finish installing the inventory features.")}


def _r_counts(o, f, t, fv=None):
	if not inventory.schema_ready():
		return _not_ready()
	p = {"o": _outlets(o, fv), "f": f, "t": t}
	counts = _sql("""select c.name, date(c.counted_on) d, c.status, c.category, c.shortage_value, c.excess_value, c.net_value,
		c.abs_value, c.submitted_by, c.approved_by, c.stock_reconciliation from `tabRPOS Stock Count` c
		where c.outlet in %(o)s and c.status in ('Approved', 'Rejected', 'Pending Approval') and date(c.counted_on) between %(f)s and %(t)s
		order by c.counted_on desc""", p)
	items = _sql("""select i.item_name, count(*) n, sum(i.variance_qty) vq, sum(i.variance_value) vv, max(i.uom) uom,
		sum(case when i.variance_value < 0 then i.variance_value else 0 end) short
		from `tabRPOS Stock Count Item` i join `tabRPOS Stock Count` c on c.name=i.parent
		where c.outlet in %(o)s and c.status='Approved' and i.counted=1 and date(c.counted_on) between %(f)s and %(t)s
		group by i.item, i.item_name having abs(sum(i.variance_value)) >= 0.005 order by short asc limit 200""", p)
	names = dict(frappe.db.sql("select name, staff_name from `tabRPOS Staff`"))
	approved = [c for c in counts if c.status == "Approved"]
	return {
		"kpis": [
			{"label": _("Approved counts"), "value": len(approved), "type": "int"},
			{"label": _("Shortage"), "value": sum(flt(c.shortage_value) for c in approved), "type": "currency"},
			{"label": _("Excess"), "value": sum(flt(c.excess_value) for c in approved), "type": "currency"},
			{"label": _("Net variance"), "value": sum(flt(c.net_value) for c in approved), "type": "currency"},
			{"label": _("Waiting for approval"), "value": sum(1 for c in counts if c.status == "Pending Approval"), "type": "int"},
		],
		"charts": [{"title": _("Biggest shortages"), "horizontal": 1,
					"rows": [{"label": r.item_name, "value": -flt(r.short)} for r in items[:15] if flt(r.short) < 0]}],
		"tables": [
			{"title": _("Counts"), "columns": [_("Count"), _("Date"), _("Status"), _("Category"), _("Shortage"), _("Excess"), _("Net"),
											  _("Counted by"), _("Decided by"), _("Stock Reconciliation")],
			 "types": ["text", "date", "text", "text", "currency", "currency", "currency", "text", "text", "text"],
			 "rows": [[c.name, c.d, _(c.status), c.category or _("All"), c.shortage_value, c.excess_value, c.net_value,
					   names.get(c.submitted_by, c.submitted_by), names.get(c.approved_by, c.approved_by), c.stock_reconciliation] for c in counts]},
			{"title": _("Items with variance (approved counts)"), "columns": [_("Material"), _("Counts"), _("Variance qty"), _("UOM"), _("Variance value")],
			 "types": ["text", "int", "qty", "text", "currency"],
			 "rows": [[r.item_name, r.n, r.vq, r.uom, r.vv] for r in items]},
		],
		"note": _("Variance = counted minus what the system expected at the moment of the count, at the valuation rate. "
				  "Approved counts set the stock with an ERPNext Stock Reconciliation."),
	}


def _r_expiry(o, f, t, fv=None):
	"""Point in time (today): open lots still on the shelf."""
	if not inventory.schema_ready():
		return _not_ready()
	rows, _used = inventory._lot_rows(o, include_ok=True)
	rows.sort(key=lambda r: (r.days_left is None, r.days_left if r.days_left is not None else 0))
	rate = {r.item_code: flt(r.valuation_rate) for r in frappe.get_all(
		"Bin", filters={"warehouse": o.warehouse, "item_code": ["in", list({r.item for r in rows}) or [""]]},
		fields=["item_code", "valuation_rate"])} if o.warehouse else {}
	expired = [r for r in rows if r.state == "Expired"]
	expiring = [r for r in rows if r.state == "Expiring"]

	def value(rs):
		return sum(flt(r.remaining) * rate.get(r.item, 0) for r in rs)

	written = flt(frappe.db.sql("""select coalesce(sum(se.total_outgoing_value), 0) from `tabStock Entry` se
		where se.docstatus=1 and se.stock_entry_type='Wastage' and se.company=%s and se.posting_date between %s and %s
		and se.remarks like %s""", (o.company, f, t, "Wastage (Expired)%"))[0][0])
	return {
		"kpis": [
			{"label": _("Lots on the shelf"), "value": len(rows), "type": "int"},
			{"label": _("Expired, still on the shelf"), "value": len(expired), "type": "int"},
			{"label": _("Value expired"), "value": value(expired), "type": "currency"},
			{"label": _("Expiring soon"), "value": len(expiring), "type": "int"},
			{"label": _("Written off as expired (period)"), "value": written, "type": "currency"},
		],
		"tables": [{"title": _("Lots"), "columns": [_("Material"), _("Lot"), _("Received"), _("Expiry"), _("Days left"), _("State"),
													 _("Left (estimate)"), _("UOM"), _("Value"), _("Source")],
					"types": ["text", "text", "date", "date", "int", "text", "qty", "text", "currency", "text"],
					"row_cls": ["bad" if r.state == "Expired" else "warn" if r.state == "Expiring" else "" for r in rows],
					"rows": [[r.item_name, r.lot_no, r.received_on, r.expiry_date, r.days_left, _(r.state) if r.state else "",
							  r.remaining, r.uom, flt(r.remaining) * rate.get(r.item, 0), _(r.source)] for r in rows]}],
		"note": _("Today's lots, whatever the period. What is left of each lot is an estimate: the stock on hand is taken to be "
				  "the newest lots (oldest used first)."),
	}


def _r_receiving(o, f, t, fv=None):
	if not inventory.schema_ready():
		return _not_ready()
	p = {"o": _outlets(o, fv), "f": f, "t": t}
	rows = _sql("""select date(q.creation) d, q.purchase, q.supplier, s.supplier_name, q.item_name, q.delivered_qty, q.accepted_qty,
		q.rejected_qty, q.rejected_value, q.reject_reason, q.temperature, q.result, q.lot_no, q.expiry_date
		from `tabRPOS Receiving Check` q left join `tabSupplier` s on s.name=q.supplier
		where q.outlet in %(o)s and date(q.creation) between %(f)s and %(t)s order by q.creation desc limit 5000""", p)
	by_sup = defaultdict(lambda: [0, 0, 0.0, ""])
	for r in rows:
		x = by_sup[r.supplier]
		x[0] += 1
		x[1] += 1 if r.result == "Pass" else 0
		x[2] += flt(r.rejected_value)
		x[3] = r.supplier_name or r.supplier
	return {
		"kpis": [
			{"label": _("Lines checked"), "value": len(rows), "type": "int"},
			{"label": _("Passed"), "value": _pct(sum(1 for r in rows if r.result == "Pass"), len(rows)), "type": "pct"},
			{"label": _("Rejected value"), "value": sum(flt(r.rejected_value) for r in rows), "type": "currency"},
		],
		"tables": [
			{"title": _("By supplier"), "columns": [_("Supplier"), _("Lines"), _("Passed"), _("Rejected value")],
			 "types": ["text", "int", "pct", "currency"],
			 "rows": sorted(([v[3], v[0], _pct(v[1], v[0]), v[2]] for v in by_sup.values()), key=lambda x: x[2])},
			{"title": _("Checks"), "columns": [_("Date"), _("Purchase"), _("Supplier"), _("Material"), _("Delivered"), _("Accepted"),
											  _("Rejected"), _("Reason"), _("°C"), _("Result"), _("Lot"), _("Expiry")],
			 "types": ["date", "text", "text", "text", "qty", "qty", "qty", "text", "float", "text", "text", "date"],
			 "rows": [[r.d, r.purchase, r.supplier_name or r.supplier, r.item_name, r.delivered_qty, r.accepted_qty, r.rejected_qty,
					   r.reject_reason, r.temperature, _(r.result), r.lot_no, r.expiry_date] for r in rows]},
		],
		"note": _("Every delivery line checked on arrival. Rejected goods went back to the supplier and were not received into stock."),
	}


def _r_staff_meals(o, f, t, fv=None):
	types = tuple(et for _k, et in core.ISSUE_PURPOSES.values() if et != "Wastage")
	rows = _sql("""select se.posting_date d, se.name, se.stock_entry_type purpose, se.remarks, se.total_outgoing_value value
		from `tabStock Entry` se join `tabRPOS Outlet` ou on ou.warehouse=se.from_warehouse and ou.name in %(o)s
		where se.docstatus=1 and se.stock_entry_type in %(types)s and se.posting_date between %(f)s and %(t)s
		order by se.posting_date desc""", {"o": _outlets(o, fv), "f": f, "t": t, "types": types})
	by = defaultdict(float)
	for r in rows:
		by[r.purpose] += flt(r.value)
	sales = flt(frappe.db.sql("""select coalesce(sum(grand_total - tax_amount), 0) from `tabRPOS Bill` where outlet in %(o)s
		and status='Paid' and posting_date between %(f)s and %(t)s""", {"o": _outlets(o, fv), "f": f, "t": t})[0][0])
	return {
		"kpis": [
			{"label": _("Staff meals"), "value": by.get("Staff Meal", 0), "type": "currency"},
			{"label": _("Complimentary food"), "value": by.get("Complimentary", 0), "type": "currency"},
			{"label": _("Share of net sales"), "value": _pct(sum(by.values()), sales), "type": "pct"},
		],
		"tables": [{"title": _("Issues"), "columns": [_("Date"), _("Entry"), _("Purpose"), _("What"), _("Cost")],
					"types": ["date", "text", "text", "text", "currency"],
					"rows": [[r.d, r.name, _(r.purpose), r.remarks, r.value] for r in rows]}],
		"note": _("Stock taken out for staff meals or given away outside a bill, at cost. Complimentary bills on the POS are in "
				  "the Complimentary bills report."),
	}

