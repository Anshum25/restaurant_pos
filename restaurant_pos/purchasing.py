"""Purchasing inside the POS portal.

Flow:  Manager raises a Material Request  ->  Admin approves (can change quantities) or rejects
       ->  Admin turns approved items into a Purchase (order to a supplier)
       ->  goods arrive: Admin or Manager receives them  ->  ERPNext Purchase Receipt updates stock.

Raw materials are standard ERPNext stock Items (with an RPOS Raw Material record for par levels and
the default supplier). Suppliers are standard ERPNext Suppliers.
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, now_datetime, nowdate

from restaurant_pos.api import ADMIN, MANAGER, _as_system, _json, _log, _outlet, _publish, _staff
from restaurant_pos.backoffice import create_item, unique_item_code

LIST_LIMIT = 50


def _stock_map(items, warehouse):
	if not items or not warehouse:
		return {}
	return dict(
		frappe.get_all(
			"Bin", filters={"item_code": ["in", list(items)], "warehouse": warehouse}, fields=["item_code", "actual_qty"],
			as_list=True,
		)
	)


def _status_counts(doctype, outlet):
	return dict(frappe.db.sql(f"select status, count(*) from `tab{doctype}` where outlet=%s group by status", outlet))


def _leaf(doctype, preferred=None):
	if preferred and frappe.db.exists(doctype, preferred) and not frappe.db.get_value(doctype, preferred, "is_group"):
		return preferred
	return frappe.db.get_value(doctype, {"is_group": 0}, "name")


# --------------------------------------------------------------------------- suppliers
@frappe.whitelist()
def list_suppliers(txt=None):
	_staff(None, MANAGER)
	filters = {"disabled": 0}
	or_filters = {"supplier_name": ["like", f"%{txt}%"], "name": ["like", f"%{txt}%"]} if txt else None
	return frappe.get_all(
		"Supplier", filters=filters, or_filters=or_filters,
		fields=["name", "supplier_name", "supplier_group", "mobile_no", "tax_id", "email_id"],
		order_by="supplier_name asc", limit=500,
	)


@frappe.whitelist()
def save_supplier(data):
	_staff(None, ADMIN)
	d = frappe._dict(_json(data, {}))
	name = (d.supplier_name or "").strip()
	if not name:
		frappe.throw(_("Enter the supplier name"))
	if d.name:
		doc = frappe.get_doc("Supplier", d.name)
	else:
		if frappe.db.exists("Supplier", {"supplier_name": name}):
			frappe.throw(_("Supplier {0} already exists").format(name))
		doc = frappe.new_doc("Supplier")
		doc.supplier_type = "Company"
	doc.supplier_name = name
	doc.supplier_group = _leaf("Supplier Group", (d.supplier_group or "").strip() or "Raw Material") or doc.supplier_group
	if doc.meta.has_field("mobile_no"):
		doc.mobile_no = (d.mobile_no or "").strip() or None
	if doc.meta.has_field("email_id"):
		doc.email_id = (d.email_id or "").strip() or None
	doc.tax_id = (d.tax_id or "").strip() or None
	doc.save(ignore_permissions=True)
	return doc.name


# --------------------------------------------------------------------------- raw materials
@frappe.whitelist()
def list_materials(txt=None, low_only=0):
	_staff(None, MANAGER)
	o = _outlet()
	filters = {"disabled": 0}
	or_filters = {"item_name": ["like", f"%{txt}%"], "item": ["like", f"%{txt}%"], "item_name_ar": ["like", f"%{txt}%"]} if txt else None
	rows = frappe.get_all(
		"RPOS Raw Material", filters=filters, or_filters=or_filters,
		fields=["name", "item", "item_name", "item_name_ar", "category", "uom", "default_supplier", "last_rate", "par_level"],
		order_by="category asc, item_name asc", limit=2000,
	)
	stock = _stock_map([r.item for r in rows], o.warehouse)
	from restaurant_pos.recipes import current_rates

	costs = current_rates([r.item for r in rows], [o.warehouse])
	suppliers = dict(frappe.get_all("Supplier", filters={"name": ["in", [r.default_supplier for r in rows if r.default_supplier] or [""]]},
									fields=["name", "supplier_name"], as_list=True))
	out = []
	for r in rows:
		r.on_hand = flt(stock.get(r.item))
		r.cost = costs[r.item][0] if r.item in costs else 0.0  # current cost per unit (stock value, else last rate)
		r.supplier_name = suppliers.get(r.default_supplier)
		r.suggest = max(0, flt(r.par_level) - r.on_hand) if flt(r.par_level) else 0
		r.low = bool(flt(r.par_level)) and r.on_hand < flt(r.par_level) * 0.5
		if cint(low_only) and not r.suggest:
			continue
		out.append(r)
	return out


@frappe.whitelist()
def save_material(data):
	_staff(None, ADMIN)
	d = frappe._dict(_json(data, {}))
	name = (d.item_name or "").strip()
	if not name:
		frappe.throw(_("Enter the material name"))
	if d.name:
		doc = frappe.get_doc("RPOS Raw Material", d.name)
	else:
		code = create_item(unique_item_code("RM", name), name, "Raw Material", stock_uom=(d.uom or "Nos").strip(), is_stock=1)
		doc = frappe.new_doc("RPOS Raw Material")
		doc.item = code
	doc.update(
		{
			"item_name": name,
			"item_name_ar": (d.item_name_ar or "").strip() or None,
			"category": (d.category or "").strip() or None,
			"uom": frappe.db.get_value("Item", doc.item, "stock_uom"),
			"default_supplier": d.default_supplier or None,
			"last_rate": flt(d.last_rate),
			"par_level": flt(d.par_level),
			"disabled": cint(d.disabled),
		}
	)
	doc.save(ignore_permissions=True)
	return doc.name


def _material_rows(lines, rate_field="rate"):
	"""Validate [{item, qty, rate?}] against raw materials; returns clean child rows."""
	out = []
	for ln in lines or []:
		item = ln.get("item")
		qty = flt(ln.get("qty"))
		if not item or qty <= 0:
			continue
		m = frappe.db.get_value("RPOS Raw Material", item, ["item_name", "uom", "last_rate"], as_dict=True)
		if not m:
			frappe.throw(_("{0} is not a raw material").format(item))
		out.append({"item": item, "item_name": m.item_name, "uom": m.uom, "qty": qty,
					rate_field: flt(ln.get("rate")) if ln.get("rate") not in (None, "") else flt(m.last_rate),
					"notes": (ln.get("notes") or "")[:140]})
	if not out:
		frappe.throw(_("Add at least one item with a quantity"))
	return out


# --------------------------------------------------------------------------- material requests (Manager -> Admin)
def _mr_dict(doc):
	d = doc.as_dict()
	names = dict(frappe.get_all("RPOS Staff", filters={"name": ["in", [x for x in (doc.requested_by, doc.approved_by) if x] or [""]]},
								fields=["name", "staff_name"], as_list=True))
	d["requested_by_name"] = names.get(doc.requested_by)
	d["approved_by_name"] = names.get(doc.approved_by)
	return d


@frappe.whitelist()
def create_material_request(items, priority="Normal", required_by=None, notes=None):
	staff = _staff(None, MANAGER)
	o = _outlet()
	doc = frappe.get_doc(
		{
			"doctype": "RPOS Material Request",
			"outlet": o.name,
			"status": "Pending",
			"priority": priority if priority in ("Normal", "Urgent") else "Normal",
			"required_by": getdate(required_by) if required_by else None,
			"requested_by": staff.name,
			"notes": (notes or "").strip() or None,
			"items": [dict(r, approved_qty=r["qty"]) for r in _material_rows(_json(items, []))],
		}
	).insert(ignore_permissions=True)
	_publish(o.name, "purchasing", request=doc.name, status="Pending", by=staff.name, who=staff.staff_name)
	return _mr_dict(doc)


@frappe.whitelist()
def list_material_requests(status=None, start=0, mine=0):
	staff = _staff(None, MANAGER)
	o = _outlet()
	filters = {"outlet": o.name}
	if status:
		filters["status"] = status
	if cint(mine):
		filters["requested_by"] = staff.name
	rows = frappe.get_all(
		"RPOS Material Request", filters=filters,
		fields=["name", "status", "priority", "required_by", "requested_by", "approved_by", "total_estimate", "creation", "purchase"],
		order_by="creation desc", start=cint(start), limit=LIST_LIMIT,
	)
	names = dict(frappe.get_all("RPOS Staff", fields=["name", "staff_name"], as_list=True))
	counts = defaultdict(int)
	for r in rows:
		r.requested_by_name = names.get(r.requested_by)
	if rows:
		for parent, n in frappe.db.sql(
			"""select parent, count(*) from `tabRPOS Material Request Item`
			where parenttype='RPOS Material Request' and parent in %(names)s group by parent""",
			{"names": tuple(r.name for r in rows)},
		):
			counts[parent] = n
	for r in rows:
		r.item_count = counts.get(r.name, 0)
	summary = _status_counts("RPOS Material Request", o.name)
	return {"rows": rows, "summary": summary, "more": len(rows) == LIST_LIMIT}


@frappe.whitelist()
def get_material_request(name):
	_staff(None, MANAGER)
	doc = frappe.get_doc("RPOS Material Request", name)
	if doc.outlet != _outlet().name:
		frappe.throw(_("This request belongs to another outlet"))
	d = _mr_dict(doc)
	stock = _stock_map([i.item for i in doc.items], _outlet().warehouse)
	for i in d["items"]:
		i["on_hand"] = flt(stock.get(i["item"]))
	return d


@frappe.whitelist()
def decide_material_request(name, action, items=None, note=None):
	"""Admin approves (optionally changing quantities) or rejects a pending request."""
	staff = _staff(None, ADMIN)
	doc = frappe.get_doc("RPOS Material Request", name, for_update=True)
	if doc.outlet != _outlet().name:
		frappe.throw(_("This request belongs to another outlet"))
	if doc.status != "Pending":
		frappe.throw(_("Request {0} is already {1}").format(doc.name, doc.status))
	note = (note or "").strip()
	if action == "reject":
		if not note:
			frappe.throw(_("Give a reason for rejecting"))
		doc.status = "Rejected"
	elif action == "approve":
		qty = {r.get("name"): flt(r.get("approved_qty")) for r in _json(items, [])}
		for it in doc.items:
			if it.name in qty:
				it.approved_qty = max(0, qty[it.name])
			if it.approved_qty is None:
				it.approved_qty = it.qty
		if not any(flt(it.approved_qty) > 0 for it in doc.items):
			frappe.throw(_("Approve at least one item, or reject the request"))
		doc.status = "Approved"
	else:
		frappe.throw(_("Invalid action"))
	doc.approved_by = staff.name
	doc.approved_on = now_datetime()
	doc.decision_note = note or None
	doc.save(ignore_permissions=True)
	_publish(doc.outlet, "purchasing", request=doc.name, status=doc.status, by=staff.name, who=staff.staff_name)
	return _mr_dict(doc)


@frappe.whitelist()
def cancel_material_request(name):
	staff = _staff(None, MANAGER)
	doc = frappe.get_doc("RPOS Material Request", name, for_update=True)
	if doc.status != "Pending":
		frappe.throw(_("Only pending requests can be cancelled"))
	if staff.role_type != "Admin" and doc.requested_by != staff.name:
		frappe.throw(_("Only the requester or an Admin can cancel this request"))
	doc.status = "Cancelled"
	doc.save(ignore_permissions=True)
	_publish(doc.outlet, "purchasing", request=doc.name, status="Cancelled", by=staff.name)
	return True


# --------------------------------------------------------------------------- purchases
def _purchase_dict(doc):
	d = doc.as_dict()
	d["supplier_name"] = frappe.db.get_value("Supplier", doc.supplier, "supplier_name")
	return d


@frappe.whitelist()
def create_purchase(supplier, items, expected_date=None, notes=None, material_request=None, tax_rate=None):
	"""Admin places an order with a supplier (optionally from an approved material request)."""
	staff = _staff(None, ADMIN)
	o = _outlet(frappe.db.get_value("RPOS Material Request", material_request, "outlet") if material_request else None)
	if not supplier or not frappe.db.exists("Supplier", supplier):
		frappe.throw(_("Choose a supplier"))
	mr = None
	if material_request:
		mr = frappe.get_doc("RPOS Material Request", material_request, for_update=True)
		if mr.status != "Approved":
			frappe.throw(_("Request {0} is {1}; only approved requests can be ordered").format(mr.name, mr.status))
	rows = _material_rows(_json(items, []))
	for r in rows:
		r.pop("notes", None)
	doc = frappe.get_doc(
		{
			"doctype": "RPOS Purchase",
			"outlet": o.name,
			"company": o.company,
			"supplier": supplier,
			"status": "Ordered",
			"material_request": mr.name if mr else None,
			"order_date": nowdate(),
			"expected_date": getdate(expected_date) if expected_date else None,
			"created_by": staff.name,
			"tax_rate": flt(tax_rate) if tax_rate not in (None, "") else flt(o.get("purchase_tax_rate")),
			"notes": (notes or "").strip() or None,
			"items": rows,
		}
	).insert(ignore_permissions=True)
	if mr:
		mr.status = "Ordered"
		mr.purchase = doc.name
		mr.save(ignore_permissions=True)
	_publish(o.name, "purchasing", purchase=doc.name, status="Ordered", by=staff.name)
	return _purchase_dict(doc)


@frappe.whitelist()
def list_purchases(status=None, start=0, supplier=None):
	_staff(None, MANAGER)
	o = _outlet()
	filters = {"outlet": o.name}
	if status:
		filters["status"] = status
	if supplier:
		filters["supplier"] = supplier
	rows = frappe.get_all(
		"RPOS Purchase", filters=filters,
		fields=["name", "supplier", "status", "order_date", "expected_date", "grand_total", "material_request", "received_on"],
		order_by="creation desc", start=cint(start), limit=LIST_LIMIT,
	)
	names = dict(frappe.get_all("Supplier", filters={"name": ["in", [r.supplier for r in rows] or [""]]},
								fields=["name", "supplier_name"], as_list=True))
	for r in rows:
		r.supplier_name = names.get(r.supplier)
	summary = _status_counts("RPOS Purchase", o.name)
	return {"rows": rows, "summary": summary, "more": len(rows) == LIST_LIMIT}


@frappe.whitelist()
def get_purchase(name):
	_staff(None, MANAGER)
	doc = frappe.get_doc("RPOS Purchase", name)
	if doc.outlet != _outlet().name:
		frappe.throw(_("This purchase belongs to another outlet"))
	return _purchase_dict(doc)


@frappe.whitelist()
def receive_purchase(name, items=None):
	"""Goods arrived. Records received quantities and posts an ERPNext Purchase Receipt (stock in)."""
	staff = _staff(None, MANAGER)
	doc = frappe.get_doc("RPOS Purchase", name, for_update=True)
	if doc.outlet != _outlet().name:
		frappe.throw(_("This purchase belongs to another outlet"))
	o = _outlet(doc.outlet)
	if doc.status != "Ordered":
		frappe.throw(_("Purchase {0} is {1}").format(doc.name, doc.status))
	got = {r.get("name"): r for r in _json(items, [])}
	for it in doc.items:
		r = got.get(it.name)
		it.received_qty = max(0, flt(r.get("received_qty"))) if r else flt(it.qty)
		if r and r.get("rate") not in (None, ""):
			it.rate = flt(r.get("rate"))
	if not any(flt(it.received_qty) > 0 for it in doc.items):
		frappe.throw(_("Enter the received quantities"))
	doc.status = "Received"
	doc.received_by = staff.name
	doc.received_on = now_datetime()
	for it in doc.items:
		if flt(it.rate):
			frappe.db.set_value("RPOS Raw Material", it.item, "last_rate", flt(it.rate), update_modified=False)

	note = None
	if cint(o.get("post_purchase_receipt")) and o.warehouse:
		frappe.db.savepoint("rpos_pr")
		try:
			doc.purchase_receipt = _as_system(_make_purchase_receipt, doc, o)
			frappe.db.set_value("Purchase Receipt", doc.purchase_receipt, "owner", frappe.session.user, update_modified=False)
			note = _("Stock updated: Purchase Receipt {0}").format(doc.purchase_receipt)
		except Exception as e:
			frappe.db.rollback(save_point="rpos_pr")
			frappe.clear_messages()
			frappe.log_error(title=f"Restaurant POS: Purchase Receipt for {doc.name} failed")
			note = _("Received in POS, but ERPNext stock was not updated: {0}").format(frappe.utils.strip_html(str(e))[:300])
	doc.stock_note = note
	doc.save(ignore_permissions=True)
	if doc.material_request:
		frappe.db.set_value("RPOS Material Request", doc.material_request, "status", "Received")
	_log("Staff Change", o.name, staff.name, amount=doc.grand_total, details=f"Received purchase {doc.name}")
	_publish(o.name, "purchasing", purchase=doc.name, status="Received", by=staff.name)
	return _purchase_dict(doc)


def _make_purchase_receipt(doc, o):
	pr = frappe.new_doc("Purchase Receipt")
	pr.company = o.company
	pr.supplier = doc.supplier
	pr.posting_date = nowdate()
	pr.set_warehouse = o.warehouse
	if o.cost_center:
		pr.cost_center = o.cost_center
	pr.remarks = _("Restaurant POS purchase {0}").format(doc.name)
	# a buying price list in the company currency avoids exchange-rate lookups
	currency = frappe.get_cached_value("Company", o.company, "default_currency")
	pr.currency = currency
	pr.buying_price_list = frappe.db.get_value("Price List", {"buying": 1, "enabled": 1, "currency": currency}, "name")
	for it in doc.items:
		if flt(it.received_qty) <= 0:
			continue
		row = {"item_code": it.item, "qty": it.received_qty, "rate": it.rate, "warehouse": o.warehouse,
			   "uom": frappe.db.get_value("Item", it.item, "stock_uom"), "conversion_factor": 1}
		if o.cost_center:
			row["cost_center"] = o.cost_center
		pr.append("items", row)
	pr.set_missing_values()
	if pr.get("price_list_currency") and pr.price_list_currency != currency:
		pr.buying_price_list = None
		pr.price_list_currency = currency
		pr.plc_conversion_rate = 1
	pr.conversion_rate = 1
	pr.insert(ignore_permissions=True)
	pr.submit()
	return pr.name


@frappe.whitelist()
def cancel_purchase(name, reason=None):
	staff = _staff(None, ADMIN)
	doc = frappe.get_doc("RPOS Purchase", name, for_update=True)
	if doc.status not in ("Draft", "Ordered"):
		frappe.throw(_("Only open purchases can be cancelled"))
	doc.status = "Cancelled"
	doc.notes = "\n".join(x for x in (doc.notes, _("Cancelled: {0}").format(reason or "")) if x)
	doc.save(ignore_permissions=True)
	if doc.material_request:
		frappe.db.set_value("RPOS Material Request", doc.material_request, {"status": "Approved", "purchase": None})
	_publish(doc.outlet, "purchasing", purchase=doc.name, status="Cancelled", by=staff.name)
	return True
