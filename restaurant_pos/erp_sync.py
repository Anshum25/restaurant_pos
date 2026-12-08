"""Purchasing documents of the POS, mirrored as standard ERPNext documents.

    POS                                   ERPNext
    RPOS Material Request  raised    ->  Material Request (Purchase), draft
                           approved  ->  the same, with the approved quantities, submitted
                           rejected / cancelled  ->  the draft is deleted
    RPOS Purchase          placed    ->  Purchase Order, submitted, its rows tied to the Material Request
                           received  ->  Purchase Receipt (and Purchase Invoice) against that Purchase Order
                           closed short / cancelled  ->  Purchase Order closed / cancelled

So ERPNext's own Material Request, Purchase Order and buying reports show the POS purchasing as it happens, with
their ordered / received / billed status kept by ERPNext itself.

Nothing here may stop the POS: each step runs under a savepoint, and a failure is logged and returned as a note
for the screen (the POS record is kept either way). Steps run as the system user (POS users have no ERPNext roles).
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

from restaurant_pos.api import _as_system

MR_FIELD = "erp_material_request"  # on RPOS Material Request
PO_FIELD = "purchase_order"  # on RPOS Purchase


def _guard(label, doc, fn, *args):
	"""Run one ERPNext step; on failure roll it back alone, log it and return (None, note)."""
	frappe.db.savepoint("rpos_erp")
	try:
		return _as_system(fn, *args), None
	except Exception as e:
		frappe.db.rollback(save_point="rpos_erp")
		frappe.clear_messages()
		# staff never see ERPNext's own messages: the reason goes to the Error Log, the screen gets a plain note
		frappe.log_error(title=f"Restaurant POS: {label} for {doc.name} failed")
		return None, _("Saved in the POS, but its {0} for the accounts could not be made. Your administrator can see why in the Error Log.").format(_(label))


def _ready(doc, field):
	# the link field exists only after `bench migrate`; until then the POS works as before
	return doc.meta.has_field(field)


def _uom(item):
	return frappe.get_cached_value("Item", item, "stock_uom")


def _schedule(day):
	today = getdate(nowdate())
	return max(getdate(day), today) if day else today


def _currency_setup(d, company):
	"""Company currency and a buying price list in it, so no exchange-rate lookup is needed."""
	currency = frappe.get_cached_value("Company", company, "default_currency")
	d.currency = currency
	d.buying_price_list = frappe.db.get_value("Price List", {"buying": 1, "enabled": 1, "currency": currency}, "name")
	return currency


def _fix_currency(d, currency):
	if d.get("price_list_currency") and d.price_list_currency != currency:
		d.buying_price_list = None
		d.price_list_currency = currency
		d.plc_conversion_rate = 1
	d.conversion_rate = 1


# --------------------------------------------------------------------------- Material Request
def _mr_rows(mr, doc, o, approved):
	mr.set("items", [])
	for it in doc.items:
		qty = flt(it.approved_qty) if approved else flt(it.qty)
		if qty <= 0:
			continue
		row = {"item_code": it.item, "qty": qty, "uom": _uom(it.item), "conversion_factor": 1,
			   "schedule_date": mr.schedule_date, "warehouse": o.warehouse}
		if flt(it.rate):
			row["rate"] = flt(it.rate)
		if o.get("cost_center"):
			row["cost_center"] = o.cost_center
		mr.append("items", row)


def _mr_new(doc, o):
	mr = frappe.new_doc("Material Request")
	mr.material_request_type = "Purchase"
	mr.company = o.company
	mr.transaction_date = nowdate()
	mr.schedule_date = _schedule(doc.required_by)
	mr.set_warehouse = o.warehouse
	_mr_rows(mr, doc, o, approved=False)
	if doc.meta.has_field("notes") and doc.notes and mr.meta.has_field("remarks"):
		mr.remarks = doc.notes
	mr.insert(ignore_permissions=True)
	return mr.name


def mr_raised(doc, o):
	"""New POS request: a draft Material Request in ERPNext. Returns a note when it could not be made."""
	if not _ready(doc, MR_FIELD):
		return None
	if not o.warehouse:
		return _("Saved in the POS, but its Material Request for the accounts needs a warehouse on the outlet (Settings).")
	name, note = _guard("Material Request", doc, _mr_new, doc, o)
	if name:
		frappe.db.set_value(doc.doctype, doc.name, MR_FIELD, name, update_modified=False)
		doc.set(MR_FIELD, name)
	return note


def _mr_submit(doc, o):
	mr = frappe.get_doc("Material Request", doc.get(MR_FIELD))
	if mr.docstatus == 0:
		mr.schedule_date = _schedule(doc.required_by)
		_mr_rows(mr, doc, o, approved=True)
		mr.save(ignore_permissions=True)
		mr.submit()
	return mr.name


def mr_approved(doc, o):
	"""Approved: the draft gets the approved quantities and is submitted (made now if it was never made)."""
	if not _ready(doc, MR_FIELD):
		return None
	if not doc.get(MR_FIELD) or not frappe.db.exists("Material Request", doc.get(MR_FIELD)):
		note = mr_raised(doc, o)
		if note:
			return note
	_name, note = _guard("Material Request", doc, _mr_submit, doc, o)
	return note


def _mr_drop(name):
	if frappe.db.get_value("Material Request", name, "docstatus") == 0:
		frappe.delete_doc("Material Request", name, ignore_permissions=True, force=True)


def mr_dropped(doc):
	"""Rejected or cancelled before approval: the draft never became a real request, so it is deleted."""
	if not _ready(doc, MR_FIELD) or not doc.get(MR_FIELD):
		return None
	_ok, note = _guard("Material Request", doc, _mr_drop, doc.get(MR_FIELD))
	if not note:
		frappe.db.set_value(doc.doctype, doc.name, MR_FIELD, None, update_modified=False)
	return note


# --------------------------------------------------------------------------- Purchase Order
def _po_new(doc, o, erp_mr):
	po = frappe.new_doc("Purchase Order")
	po.company = o.company
	po.supplier = doc.supplier
	po.transaction_date = nowdate()
	po.schedule_date = _schedule(doc.expected_date)
	po.set_warehouse = o.warehouse
	currency = _currency_setup(po, o.company)
	# rows of the submitted ERPNext Material Request this order comes from, so ERPNext tracks it as ordered
	mr_rows = []
	if erp_mr and frappe.db.get_value("Material Request", erp_mr, "docstatus") == 1:
		mr_rows = frappe.get_all("Material Request Item", filters={"parent": erp_mr},
								 fields=["name", "item_code", "qty", "ordered_qty"], order_by="idx")
	for it in doc.items:
		row = {"item_code": it.item, "qty": flt(it.qty), "rate": flt(it.rate), "uom": _uom(it.item), "conversion_factor": 1,
			   "schedule_date": po.schedule_date, "warehouse": o.warehouse}
		if o.get("cost_center"):
			row["cost_center"] = o.cost_center
		m = next((r for r in mr_rows if r.item_code == it.item and flt(it.qty) <= flt(r.qty) - flt(r.ordered_qty)), None)
		if m:
			row["material_request"] = erp_mr
			row["material_request_item"] = m.name
			mr_rows.remove(m)
		po.append("items", row)
	from restaurant_pos.ksa.posting import purchase_taxes

	purchase_taxes(po, o, doc.tax_rate)
	po.set_missing_values()
	_fix_currency(po, currency)
	if doc.notes and po.meta.has_field("terms"):
		po.terms = doc.notes
	po.insert(ignore_permissions=True)
	po.submit()
	return po.name


def po_placed(doc, o, pos_mr=None):
	"""New POS purchase: a submitted Purchase Order, tied to the request's ERPNext Material Request."""
	if not _ready(doc, PO_FIELD):
		return None
	erp_mr = pos_mr.get(MR_FIELD) if pos_mr is not None and pos_mr.meta.has_field(MR_FIELD) else None
	name, note = _guard("Purchase Order", doc, _po_new, doc, o, erp_mr)
	if name:
		frappe.db.set_value(doc.doctype, doc.name, PO_FIELD, name, update_modified=False)
		doc.set(PO_FIELD, name)
	return note


def link_receipt(pr, doc):
	"""Tie Purchase Receipt rows to the Purchase Order. A row whose rate changed at receiving, or that brings more
	than is still open on the order, stays untied (ERPNext would refuse it); it is still received."""
	po = doc.get(PO_FIELD) if doc.meta.has_field(PO_FIELD) else None
	if not po or frappe.db.get_value("Purchase Order", po, "docstatus") != 1:
		return
	open_rows = frappe.get_all("Purchase Order Item", filters={"parent": po},
							   fields=["name", "item_code", "qty", "received_qty", "rate"], order_by="idx")
	for row in pr.items:
		m = next((r for r in open_rows if r.item_code == row.item_code and flt(row.qty) <= flt(r.qty) - flt(r.received_qty)
				  and abs(flt(row.rate) - flt(r.rate)) < 0.005), None)
		if m:
			row.purchase_order = po
			row.purchase_order_item = m.name
			m.received_qty = flt(m.received_qty) + flt(row.qty)


def _po_close(po):
	from erpnext.buying.doctype.purchase_order.purchase_order import update_status

	update_status("Closed", po)


def po_received(doc):
	"""The POS purchase is complete (or closed short): close what ERPNext still shows as open on the order."""
	po = doc.get(PO_FIELD) if doc.meta.has_field(PO_FIELD) else None
	if not po or doc.status != "Received":
		return None
	d = frappe.db.get_value("Purchase Order", po, ["docstatus", "status", "per_received"], as_dict=True)
	if not d or d.docstatus != 1 or flt(d.per_received) >= 100 or d.status in ("Closed", "Completed"):
		return None
	_ok, note = _guard("Purchase Order", doc, _po_close, po)
	return note


def _po_cancel(po):
	d = frappe.get_doc("Purchase Order", po)
	if d.docstatus == 1:
		d.cancel()


def po_cancelled(doc):
	"""The POS purchase is cancelled (its receipts and invoices already are): cancel the order too."""
	po = doc.get(PO_FIELD) if doc.meta.has_field(PO_FIELD) else None
	if not po:
		return None
	_ok, note = _guard("Purchase Order", doc, _po_cancel, po)
	return note
