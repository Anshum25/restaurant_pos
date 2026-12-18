"""Purchasing documents of the POS, mirrored as standard ERPNext documents.

    POS                                   ERPNext
    RPOS Material Request  raised    ->  Material Request (Purchase), draft
                           approved  ->  the same, with the approved quantities, submitted
                           rejected / cancelled  ->  the draft is deleted
    RPOS Purchase          placed    ->  Purchase Order, submitted, its rows tied to the Material Request
                           received  ->  Purchase Receipt (and Purchase Invoice) against that Purchase Order
                           closed short / cancelled  ->  Purchase Order closed / cancelled
    RPOS Quotation Request asked     ->  Request for Quotation, submitted (no email is sent from here)
                           quote     ->  Supplier Quotation, submitted, against that request
                           ordered   ->  the Purchase Order rows are tied to the chosen Supplier Quotation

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
RFQ_FIELD = "erp_rfqs"  # on RPOS Quotation Request: names, comma separated


def _guard(label, doc, fn, *args):
	"""Run one ERPNext step; on failure roll it back alone, log it and return (None, note)."""
	frappe.db.savepoint("rpos_erp")
	try:
		return _as_system(fn, *args), None
	except Exception:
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
	if doc.meta.has_field("notes") and doc.notes:
		mr.terms = doc.notes  # Material Request has no remarks field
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
def _po_new(doc, o, erp_mr, quotes=None):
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
		q = (quotes or {}).get(it.item)
		if q:  # the supplier quotation this price comes from
			row["supplier_quotation"], row["supplier_quotation_item"] = q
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
	# set by procurement.award_rfq: {item: (Supplier Quotation, its row)}
	name, note = _guard("Purchase Order", doc, _po_new, doc, o, erp_mr, frappe.flags.rpos_award_quotes)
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


# --------------------------------------------------------------------------- Request for Quotation / Supplier Quotation
def _rfq_names(doc):
	return [x.strip() for x in (doc.get(RFQ_FIELD) or "").split(",") if x.strip()]


def _rfq_new(doc, o, suppliers):
	rfq = frappe.new_doc("Request for Quotation")
	rfq.company = o.company
	rfq.transaction_date = nowdate()
	rfq.schedule_date = _schedule(doc.due_date)
	if doc.notes:
		rfq.terms = doc.notes
	for s in suppliers:
		# ERPNext would email the supplier and open a portal login on submit: the restaurant sends its requests itself
		rfq.append("suppliers", {"supplier": s, "send_email": 0})
	mr_rows, erp_mr = [], None
	if doc.material_request:
		erp_mr = frappe.db.get_value("RPOS Material Request", doc.material_request, MR_FIELD)
		if erp_mr and frappe.db.get_value("Material Request", erp_mr, "docstatus") == 1:
			mr_rows = frappe.get_all("Material Request Item", filters={"parent": erp_mr}, fields=["name", "item_code", "uom"], order_by="idx")
	for it in doc.items:
		uom = _uom(it.item)
		row = {"item_code": it.item, "qty": flt(it.qty), "uom": uom, "stock_uom": uom, "conversion_factor": 1,
			   "schedule_date": rfq.schedule_date, "warehouse": o.warehouse}
		if o.get("cost_center"):
			row["cost_center"] = o.cost_center
		m = next((r for r in mr_rows if r.item_code == it.item and r.uom == uom), None)
		if m:
			row["material_request"], row["material_request_item"] = erp_mr, m.name
			mr_rows.remove(m)
		rfq.append("items", row)
	rfq.insert(ignore_permissions=True)
	rfq.submit()
	return rfq.name


def rfq_asked(doc, o, suppliers):
	"""Suppliers asked for prices: one submitted Request for Quotation. A supplier added later gets its own, because
	a submitted request cannot take more suppliers."""
	if not _ready(doc, RFQ_FIELD) or not suppliers:
		return None
	if not o.warehouse:
		return _("Saved in the POS, but its Request for Quotation for the accounts needs a warehouse on the outlet (Settings).")
	name, note = _guard("Request for Quotation", doc, _rfq_new, doc, o, suppliers)
	if name:
		doc.set(RFQ_FIELD, ", ".join([*_rfq_names(doc), name]))
		frappe.db.set_value(doc.doctype, doc.name, RFQ_FIELD, doc.get(RFQ_FIELD), update_modified=False)
	return note


def _rfq_of(doc, supplier):
	names = _rfq_names(doc)
	return frappe.db.get_value("Request for Quotation Supplier", {"parent": ["in", names], "supplier": supplier, "docstatus": 1},
							   "parent") if names else None


def _cancel(doctype, name):
	if name and frappe.db.get_value(doctype, name, "docstatus") == 1:
		frappe.get_doc(doctype, name).cancel()


def _sq_new(doc, o, supplier, rows, rfq, old):
	for name in old:
		_cancel("Supplier Quotation", name)  # the supplier's earlier prices
	if not rows:
		return None
	sq = frappe.new_doc("Supplier Quotation")
	sq.company = o.company
	sq.supplier = supplier
	sq.transaction_date = nowdate()
	dates = [q.valid_until for q in rows]
	if all(dates):
		sq.valid_till = max(getdate(x) for x in dates)
	if o.get("cost_center"):
		sq.cost_center = o.cost_center
	currency = _currency_setup(sq, o.company)
	asked = {r.item_code: r for r in frappe.get_all("Request for Quotation Item", filters={"parent": rfq},
			 fields=["name", "item_code", "material_request", "material_request_item"])} if rfq else {}
	items = {i.item: i for i in doc.items}
	for q in rows:
		row = {"item_code": q.item, "qty": flt(items[q.item].qty), "rate": flt(q.rate), "uom": _uom(q.item), "conversion_factor": 1,
			   "warehouse": o.warehouse, "lead_time_days": q.delivery_days or 0}
		if o.get("cost_center"):
			row["cost_center"] = o.cost_center
		a = asked.get(q.item)
		if a:
			row.update({"request_for_quotation": rfq, "request_for_quotation_item": a.name,
						"material_request": a.material_request, "material_request_item": a.material_request_item})
		sq.append("items", row)
	from restaurant_pos.ksa.posting import purchase_taxes

	purchase_taxes(sq, o, o.get("purchase_tax_rate"))
	sq.set_missing_values()
	_fix_currency(sq, currency)
	notes = [f"{items[q.item].item_name or q.item}: {q.note}" for q in rows if q.note]
	if notes:
		sq.terms = "<br>".join(frappe.utils.escape_html(n) for n in notes)
	sq.insert(ignore_permissions=True)
	sq.submit()
	return sq.name


def quote_saved(doc, o, supplier, old=()):
	"""One supplier's prices: a submitted Supplier Quotation. Prices entered again replace the one made before (`old`)."""
	if not _ready(doc, RFQ_FIELD):
		return None
	today = getdate(nowdate())
	rows = [q for q in doc.quotes if q.supplier == supplier and q.available and flt(q.rate) > 0
			and not (q.valid_until and getdate(q.valid_until) < today)]
	if not rows and not old:
		return None
	rfq = _rfq_of(doc, supplier)
	if rows and not rfq:
		note = rfq_asked(doc, o, [supplier])
		if note:
			return note
		rfq = _rfq_of(doc, supplier)
	name, note = _guard("Supplier Quotation", doc, _sq_new, doc, o, supplier, rows, rfq, old)
	quoted = {q.name for q in rows}
	if note:
		# nothing changed in ERPNext: the earlier quotation, if any, is still the one on record there
		name = next(iter(old), None)
	for q in doc.quotes:
		if q.supplier == supplier:
			q.supplier_quotation = name if (note or q.name in quoted) else None
			frappe.db.set_value(q.doctype, q.name, "supplier_quotation", q.supplier_quotation, update_modified=False)
	return note


def quote_link(quote, qty):
	"""(Supplier Quotation, row) an order row can be tied to, or None when it no longer matches what was quoted."""
	sq = quote.get("supplier_quotation")
	if not sq or frappe.db.get_value("Supplier Quotation", sq, "docstatus") != 1:
		return None
	r = frappe.db.get_value("Supplier Quotation Item", {"parent": sq, "item_code": quote.item}, ["name", "rate", "qty"], as_dict=True)
	if not r or abs(flt(r.rate) - flt(quote.rate)) >= 0.005 or flt(qty) > flt(r.qty):
		return None
	return sq, r.name


def _rfq_drop(quotations, requests):
	for name in quotations:
		_cancel("Supplier Quotation", name)
	for name in requests:
		_cancel("Request for Quotation", name)


def rfq_cancelled(doc):
	"""The request is dropped: its quotations, then the requests to the suppliers, are cancelled."""
	if not _ready(doc, RFQ_FIELD) or not _rfq_names(doc):
		return None
	_ok, note = _guard("Request for Quotation", doc, _rfq_drop, sorted({q.supplier_quotation for q in doc.quotes if q.supplier_quotation}),
					   _rfq_names(doc))
	return note


# --------------------------------------------------------------------------- supplier / customer contact
def set_contact(doc, field, mobile, email):
	"""ERPNext keeps a party's mobile and email on its primary Contact and copies them back on every save, so a change
	has to be made on the Contact. `field`: supplier_primary_contact or customer_primary_contact. Call before saving.
	A value that was not changed here is left alone: the Contact may have been corrected in ERPNext since."""
	name = doc.get(field)
	if not name or not frappe.db.exists("Contact", name):
		return
	saved = frappe.db.get_value(doc.doctype, doc.name, ["mobile_no", "email_id"], as_dict=True)
	c = frappe.get_doc("Contact", name)
	changed = False
	for value, before, table, key, flag in ((mobile, saved.mobile_no, "phone_nos", "phone", "is_primary_mobile_no"),
											(email, saved.email_id, "email_ids", "email_id", "is_primary")):
		if (value or "") == (before or ""):
			continue
		changed = True
		rows = c.get(table)
		old = next((r for r in rows if r.get(flag)), None)
		same = next((r for r in rows if r.get(key) == value), None) if value else None
		if same:
			for r in rows:
				r.set(flag, 1 if r is same else 0)
		elif value and old:
			old.set(key, value)
		elif value:
			c.append(table, {key: value, flag: 1})
		elif old:
			c.remove(old)
	if changed:
		c.save(ignore_permissions=True)
