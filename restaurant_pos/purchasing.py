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

from restaurant_pos import erp_sync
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
	mobile, email = (d.mobile_no or "").strip() or None, (d.email_id or "").strip() or None
	if d.name:
		erp_sync.set_contact(doc, "supplier_primary_contact", mobile, email)
	doc.mobile_no, doc.email_id = mobile, email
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
		fields=["name", "item", "item_name", "item_name_ar", "category", "uom", "default_supplier", "last_rate", "par_level",
				*(("yield_percent", "is_prepared", "batch_qty") if frappe.get_meta("RPOS Raw Material").has_field("is_prepared") else ()),
				*(("shelf_life_days", "min_days_on_receipt", "qc_temp_check", "qc_max_temp")
				  if frappe.get_meta("RPOS Raw Material").has_field("shelf_life_days") else ())],
		order_by="category asc, item_name asc", limit=2000,
	)
	stock = _stock_map([r.item for r in rows], o.warehouse)
	from restaurant_pos.recipes import current_rates

	costs = current_rates([r.item for r in rows], [o.warehouse])
	suppliers = dict(frappe.get_all("Supplier", filters={"name": ["in", [r.default_supplier for r in rows if r.default_supplier] or [""]]},
									fields=["name", "supplier_name"], as_list=True))
	items = {i.name: i for i in frappe.get_all("Item", filters={"name": ["in", [r.item for r in rows] or [""]]},
											  fields=["name", "disabled", "is_stock_item"])}
	out = []
	for r in rows:
		it = items.get(r.item)
		# a material ERPNext cannot receive into the store (a menu dish picked by mistake, a disabled item)
		r.blocked = (_("Item missing") if not it else _("Disabled") if it.disabled
					 else _("Not a stock item") if not it.is_stock_item else None)
		r.on_hand = flt(stock.get(r.item))
		r.cost = costs[r.item][0] if r.item in costs else 0.0  # current cost per unit (stock value, else last rate)
		r.supplier_name = suppliers.get(r.default_supplier)
		r.suggest = max(0, flt(r.par_level) - r.on_hand) if flt(r.par_level) else 0
		r.low = bool(flt(r.par_level)) and r.on_hand < flt(r.par_level) * 0.5
		if cint(low_only) and (not r.suggest or r.blocked):
			continue
		out.append(r)
	if txt and not cint(low_only):
		out = [r for r in out if not (r.blocked and r.blocked != _("Not a stock item"))]  # disabled / missing: hide
		out.extend(_erp_items(txt, {r.item for r in rows}, o.warehouse))
	return out


def _erp_items(txt, skip, warehouse, limit=30):
	"""ERPNext Items that can be bought but are not raw materials of the POS yet. Picking one in a request or a
	purchase registers it as a raw material (see _ensure_raw_material)."""
	rows = frappe.get_all(
		"Item",
		# stock items, plus menu items without a recipe (they may be bought ready-made: water, laban...; they come
		# back "blocked" until an Admin marks them so, see make_stock_item). Dishes cooked from a recipe never do.
		filters={"disabled": 0, "has_variants": 0, "is_fixed_asset": 0, "name": ["not in", (list(skip) + _not_buyable()) or [""]]},
		or_filters={"item_name": ["like", f"%{txt}%"], "name": ["like", f"%{txt}%"]},
		fields=["name", "item_name", "item_group", "stock_uom", "last_purchase_rate", "valuation_rate", "is_stock_item",
				"is_purchase_item"],
		order_by="is_stock_item desc, is_purchase_item desc, item_name asc", limit=limit,
	)
	stock = _stock_map([r.name for r in rows], warehouse)
	return [frappe._dict(name=None, item=r.name, item_name=r.item_name, item_name_ar=None, category=r.item_group,
						 blocked=None if r.is_stock_item else _("Not a stock item"),
						 uom=r.stock_uom, default_supplier=None, last_rate=flt(r.last_purchase_rate) or flt(r.valuation_rate),
						 cost=flt(r.valuation_rate) or flt(r.last_purchase_rate), par_level=0, on_hand=flt(stock.get(r.name)),
						 suggest=0, low=False, from_erp=1)
			for r in rows]


def _not_buyable():
	"""Items never offered for buying: dishes with a recipe (buy their ingredients) and the service / packaging
	charge items."""
	from restaurant_pos.ksa import coa

	return frappe.get_all("BOM", filters={"is_active": 1, "docstatus": 1}, pluck="item", distinct=True) + [c[0] for c in coa.CHARGE_ITEMS.values()]


def _check_buyable(item):
	"""ERPNext only receives stock items that are purchase items: refuse dishes and disabled items up front (they
	used to be ordered fine and then fail at receiving), and switch on "purchase item" for a stock item if needed."""
	it = frappe.db.get_value("Item", item, ["item_name", "disabled", "is_stock_item", "is_purchase_item"], as_dict=True)
	if not it:
		frappe.throw(_("Item {0} does not exist").format(item))
	if it.disabled:
		frappe.throw(_("{0} is disabled. Enable the item or choose another material").format(it.item_name))
	if not it.is_stock_item:
		frappe.throw(_("{0} is not a stock item (a menu dish or a service), so it cannot be bought into the store. Choose the raw material instead").format(it.item_name))
	if not it.is_purchase_item:
		frappe.db.set_value("Item", item, "is_purchase_item", 1)
	return it


def _ensure_raw_material(item):
	"""An ERPNext Item used in a request or purchase becomes a raw material of the POS (par levels, last rate)."""
	_check_buyable(item)
	if frappe.db.exists("RPOS Raw Material", item):
		return
	it = frappe.db.get_value("Item", item, ["item_name", "stock_uom", "item_group", "disabled", "last_purchase_rate",
											"valuation_rate"], as_dict=True)
	frappe.get_doc({"doctype": "RPOS Raw Material", "item": item, "item_name": it.item_name, "uom": it.stock_uom,
					"category": it.item_group, "last_rate": flt(it.last_purchase_rate) or flt(it.valuation_rate)}).insert(
		ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def make_stock_item(item):
	"""A menu item bought ready-made (bottled water, laban, soft drinks): turn its ERPNext Item into a stock item that
	is bought and sold, so it can be ordered and received into the store. On a sale it then leaves the store itself
	(consumption.ingredients). ERPNext only allows this while the item has no submitted transactions."""
	_staff(None, ADMIN)
	it = frappe.db.get_value("Item", item, ["item_name", "disabled", "is_stock_item", "is_fixed_asset", "has_variants"], as_dict=True)
	if not it:
		frappe.throw(_("Item {0} does not exist").format(item))
	if it.disabled:
		frappe.throw(_("{0} is disabled").format(it.item_name))
	if it.is_fixed_asset or it.has_variants:
		frappe.throw(_("{0} cannot be a stock item").format(it.item_name))
	if frappe.db.exists("BOM", {"item": item, "docstatus": 1, "is_active": 1}):
		frappe.throw(_("{0} is made from a recipe in the kitchen: order its ingredients instead").format(it.item_name))
	if not it.is_stock_item:
		def convert():
			doc = frappe.get_doc("Item", item)
			doc.is_stock_item = 1
			doc.is_purchase_item = 1
			doc.save(ignore_permissions=True)

		try:
			_as_system(convert)
		except frappe.ValidationError as e:
			frappe.clear_messages()
			frappe.throw(_("{0} cannot be made a stock item: {1}. Create a separate material for it instead (Add material).")
						 .format(it.item_name, frappe.utils.strip_html(str(e))[:250]))
	else:
		frappe.db.set_value("Item", item, "is_purchase_item", 1)
	_ensure_raw_material(item)
	return True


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
	prepared_recipe = None
	if frappe.get_meta("RPOS Raw Material").has_field("is_prepared"):
		# usable yield and in-house preparation (menu_rules: batch recipes)
		from restaurant_pos import menu_core

		if d.get("yield_percent") is not None:
			try:
				doc.yield_percent = menu_core.check_yield(d.yield_percent)
			except ValueError:
				frappe.throw(_("Usable yield must be more than 0% and at most 100%"))
		if d.get("is_prepared") is not None:
			doc.is_prepared = cint(d.is_prepared)
			doc.batch_qty = flt(d.batch_qty) if doc.is_prepared else 0
			if doc.is_prepared and doc.batch_qty <= 0:
				frappe.throw(_("Enter how much one batch makes, in {0}").format(doc.uom or _("its unit")))
			prepared_recipe = d.get("recipe") if doc.is_prepared else None
	if frappe.get_meta("RPOS Raw Material").has_field("shelf_life_days"):
		# expiry and receiving checks (inventory.py)
		for f in ("shelf_life_days", "min_days_on_receipt"):
			if d.get(f) is not None:
				if cint(d.get(f)) < 0:
					frappe.throw(_("Days cannot be negative"))
				doc.set(f, cint(d.get(f)))
		if d.get("qc_temp_check") is not None:
			doc.qc_temp_check = cint(d.qc_temp_check)
			if doc.qc_temp_check and d.get("qc_max_temp") in (None, ""):
				frappe.throw(_("Enter the highest temperature the goods may arrive at"))
			doc.qc_max_temp = flt(d.qc_max_temp) if doc.qc_temp_check else 0
	doc.save(ignore_permissions=True)
	if prepared_recipe is not None:
		from restaurant_pos.recipes import save_recipe

		save_recipe(doc.item, prepared_recipe, _outlet().company, quantity=doc.batch_qty)
	return doc.name


def _material_rows(lines, rate_field="rate"):
	"""Validate [{item, qty, rate?}] against raw materials; returns clean child rows."""
	out = []
	for ln in lines or []:
		item = ln.get("item")
		qty = flt(ln.get("qty"))
		if not item or qty <= 0:
			continue
		_ensure_raw_material(item)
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
	erp_note = erp_sync.mr_raised(doc, o)
	_publish(o.name, "purchasing", request=doc.name, status="Pending", by=staff.name, who=staff.staff_name)
	return dict(_mr_dict(doc), erp_note=erp_note)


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
	from restaurant_pos import procurement

	staff = _staff(None, MANAGER)
	d["approve_problem"] = procurement.request_problem(doc, staff, "qty") if doc.status == "Pending" else None
	d["can_decide"] = doc.status == "Pending" and not d["approve_problem"]
	d["can_order"] = doc.status == "Approved" and staff.role_type in ("Manager", "Admin")
	return d


@frappe.whitelist()
def decide_material_request(name, action, items=None, note=None):
	"""Approve (optionally changing quantities) or reject a pending request: Admin always, a Manager within the
	approval rules and never their own request (procurement.request_problem)."""
	from restaurant_pos import procurement

	staff = _staff(None, MANAGER)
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
	problem = procurement.request_problem(doc, staff, "approved_qty" if action == "approve" else "qty")
	if problem:
		frappe.throw(problem, title=_("Approval"))
	doc.approved_by = staff.name
	doc.approved_on = now_datetime()
	doc.decision_note = note or None
	doc.save(ignore_permissions=True)
	if doc.status == "Approved":
		procurement.log_manager_approval(staff, doc.outlet, f"Material request {doc.name} approved within the approval rules",
										 sum(flt(it.approved_qty) * flt(it.rate) for it in doc.items))
	erp_note = erp_sync.mr_approved(doc, _outlet(doc.outlet)) if doc.status == "Approved" else erp_sync.mr_dropped(doc)
	_publish(doc.outlet, "purchasing", request=doc.name, status=doc.status, by=staff.name, who=staff.staff_name)
	return dict(_mr_dict(doc), erp_note=erp_note)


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
	erp_sync.mr_dropped(doc)
	_publish(doc.outlet, "purchasing", request=doc.name, status="Cancelled", by=staff.name)
	return True


# --------------------------------------------------------------------------- purchases
def _purchase_dict(doc):
	d = doc.as_dict()
	d["supplier_name"] = frappe.db.get_value("Supplier", doc.supplier, "supplier_name")
	return d


@frappe.whitelist()
def create_purchase(supplier, items, expected_date=None, notes=None, material_request=None, tax_rate=None, budget_override=None):
	"""Place an order with a supplier (optionally from an approved material request). Admin always; a Manager for an
	approved request or within the purchase-order approval rules. Month budgets and price alerts:
	procurement.authorize_order."""
	from restaurant_pos import procurement

	staff = _staff(None, MANAGER)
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
	controls = procurement.authorize_order(staff, o, rows, mr.name if mr else None, budget_override)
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
			**controls,
		}
	).insert(ignore_permissions=True)
	if mr:
		mr.status = "Ordered"
		mr.purchase = doc.name
		mr.save(ignore_permissions=True)
	erp_note = erp_sync.po_placed(doc, o, mr)
	if erp_note:
		frappe.db.set_value("RPOS Purchase", doc.name, "stock_note", erp_note, update_modified=False)
	_publish(o.name, "purchasing", purchase=doc.name, status="Ordered", by=staff.name)
	return dict(_purchase_dict(doc), erp_note=erp_note)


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
	d = _purchase_dict(doc)
	from restaurant_pos import inventory

	d["qc"] = inventory.receiving_config(doc)  # quality check rules for the receive screen
	if d["qc"] is not None:
		d["checks"] = frappe.get_all("RPOS Receiving Check", filters={"purchase": doc.name},
									 fields=["creation", "item_name", "delivered_qty", "accepted_qty", "rejected_qty", "reject_reason",
											 "temperature", "lot_no", "expiry_date", "result"], order_by="creation asc")
	return d


OPEN_PURCHASE = ("Ordered", "Partly Received")


@frappe.whitelist()
def receive_purchase(name, items=None, supplier_invoice_no=None, close=0, supplier_invoice_date=None):
	"""Goods arrived: one delivery of a purchase. Records the quantities of THIS delivery and posts an ERPNext
	Purchase Receipt for them (stock in), then its Purchase Invoice (supplier payable + input VAT) when the outlet
	posts invoices. That invoice needs the supplier's invoice number and date: without them the goods still go into
	stock, and the delivery waits under Supplier invoices.

	`items` = [{name: purchase item row, received_qty: qty in this delivery, rate}]; rows left out get what is still
	open. A purchase with quantities still to come stays "Partly Received" and can be received again; `close=1` (or
	everything delivered) marks it "Received", and what never came is simply not received."""
	staff = _staff(None, MANAGER)
	doc = frappe.get_doc("RPOS Purchase", name, for_update=True)
	if doc.outlet != _outlet().name:
		frappe.throw(_("This purchase belongs to another outlet"))
	o = _outlet(doc.outlet)
	if doc.status not in OPEN_PURCHASE:
		frappe.throw(_("Purchase {0} is {1}").format(doc.name, doc.status))
	from restaurant_pos import inventory

	got = {r.get("name"): r for r in _json(items, [])}
	# now = what goes into stock per line; a quality check (inventory.check_line) can reject part of a delivery:
	# rejected goods go back with the driver and stay open on the order
	now, checks = {}, {}
	for it in doc.items:
		left = max(0, flt(it.qty) - flt(it.received_qty))
		r = got.get(it.name)
		qty = max(0, flt(r.get("received_qty"))) if r and r.get("received_qty") not in (None, "") else left
		if r and r.get("rate") not in (None, ""):
			it.rate = flt(r.get("rate"))
		if qty > 0:
			accepted, check = inventory.check_line(doc, it, r, qty)
			if check:
				checks[it.name] = check
			if accepted > 0:
				now[it.name] = accepted
				it.received_qty = flt(flt(it.received_qty) + accepted, 6)
	if not now:
		if checks:
			# the whole delivery was rejected: keep the checks, change nothing else
			inventory.record_receipt(doc, o, checks, {}, staff)
			res = _purchase_dict(frappe.get_doc("RPOS Purchase", doc.name))
			res["stock_note"] = _("Everything delivered was rejected. Nothing went into stock and the order stays open.")
			return res
		frappe.throw(_("Enter the received quantities"))
	complete = cint(close) or all(flt(it.received_qty) >= flt(it.qty) for it in doc.items)
	doc.status = "Received" if complete else "Partly Received"
	from restaurant_pos import procurement

	inv_no = (supplier_invoice_no or "").strip()[:140] or None
	inv_date = procurement.check_invoice_date(supplier_invoice_date) if supplier_invoice_date else None
	if bool(inv_no) != bool(inv_date):
		frappe.throw(_("Enter both the supplier's invoice number and its date, or leave both empty if the invoice has not come yet"))
	match_on = procurement.invoice_match_on()
	if inv_no:
		procurement.assert_not_duplicate(doc.supplier, inv_no)  # the same supplier invoice number twice
	if doc.meta.has_field("supplier_invoice_no"):
		# this delivery's number (the Purchase Invoice takes it): an earlier delivery's number is never reused
		doc.supplier_invoice_no = inv_no
	doc.supplier_invoice_date = inv_date
	doc.received_by = staff.name
	doc.received_on = now_datetime()
	for it in doc.items:
		if flt(it.rate) and it.name in now:
			frappe.db.set_value("RPOS Raw Material", it.item, "last_rate", flt(it.rate), update_modified=False)

	net = flt(sum(now[it.name] * flt(it.rate) for it in doc.items if it.name in now), 2)
	delivery = {"received_on": doc.received_on, "received_by": staff.name, "supplier_invoice_no": inv_no,
				"supplier_invoice_date": inv_date, "net_amount": net, "grand_amount": flt(net * (1 + flt(doc.tax_rate) / 100), 2),
				"lines": ", ".join(f"{now[it.name]:g} x {it.item_name or it.item}" for it in doc.items if it.name in now)[:1000]}
	note = None
	if cint(o.get("post_purchase_receipt")) and o.warehouse:
		frappe.db.savepoint("rpos_pr")
		try:
			doc.purchase_receipt = _as_system(_make_purchase_receipt, doc, o, now)
			delivery["purchase_receipt"] = doc.purchase_receipt
			frappe.db.set_value("Purchase Receipt", doc.purchase_receipt, "owner", frappe.session.user, update_modified=False)
			note = _("Stock updated: Purchase Receipt {0}").format(doc.purchase_receipt)
			if match_on:
				note += ". " + _("Purchase Invoice waits for the supplier's invoice (Supplier invoices)")
			elif cint(o.get("post_purchase_invoice")) and not inv_no:
				note += ". " + _("Purchase Invoice waits for the supplier's invoice number and date (Supplier invoices)")
			elif cint(o.get("post_purchase_invoice")) and doc.meta.has_field("purchase_invoice"):
				from restaurant_pos.ksa.posting import purchase_invoice

				doc.purchase_invoice = _as_system(purchase_invoice, doc, o)
				delivery["purchase_invoice"] = doc.purchase_invoice
				frappe.db.set_value("Purchase Invoice", doc.purchase_invoice, "owner", frappe.session.user, update_modified=False)
				note += ". " + _("Supplier payable and input VAT: Purchase Invoice {0}").format(doc.purchase_invoice)
		except Exception as e:
			frappe.db.rollback(save_point="rpos_pr")
			frappe.clear_messages()
			frappe.log_error(title=f"Restaurant POS: Purchase Receipt for {doc.name} failed")
			note = _("Received in POS, but stock was not updated: {0}").format(frappe.utils.strip_html(str(e))[:300])
	delivery["stock_note"] = note
	if doc.meta.has_field("deliveries"):
		doc.append("deliveries", delivery)
	doc.stock_note = note
	doc.save(ignore_permissions=True)
	inventory.record_receipt(doc, o, checks, now, staff)
	erp_sync.po_received(doc)  # closed short: close the rest of the ERPNext order
	if doc.material_request:
		frappe.db.set_value("RPOS Material Request", doc.material_request, "status", "Received")
	_log("Staff Change", o.name, staff.name, amount=delivery["grand_amount"],
		 details=f"Received purchase {doc.name} ({doc.status}): {delivery['lines']}"[:500])
	_publish(o.name, "purchasing", purchase=doc.name, status=doc.status, by=staff.name)
	return _purchase_dict(doc)


def _make_purchase_receipt(doc, o, qtys=None):
	"""Purchase Receipt for one delivery: `qtys` = {purchase item row: qty} (default: each row's received qty)."""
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
		qty = flt(qtys.get(it.name)) if qtys is not None else flt(it.received_qty)
		if qty <= 0:
			continue
		row = {"item_code": it.item, "qty": qty, "rate": it.rate, "warehouse": o.warehouse,
			   "uom": frappe.db.get_value("Item", it.item, "stock_uom"), "conversion_factor": 1}
		if o.cost_center:
			row["cost_center"] = o.cost_center
		pr.append("items", row)
	erp_sync.link_receipt(pr, doc)  # received against the ERPNext Purchase Order
	from restaurant_pos.ksa.posting import purchase_taxes

	purchase_taxes(pr, o, doc.tax_rate)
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
def cancel_purchase(name, reason=None, cancel_postings=0):
	"""Cancel an open purchase. One that was already (partly) received has posted ERPNext documents: it is only
	cancelled with `cancel_postings=1`, which cancels its Purchase Invoices and Purchase Receipts too (the stock goes
	back out). A paid invoice, or stock already used, makes ERPNext refuse and nothing changes."""
	staff = _staff(None, ADMIN)
	doc = frappe.get_doc("RPOS Purchase", name, for_update=True)
	if doc.outlet != _outlet().name:
		frappe.throw(_("This purchase belongs to another outlet"))
	if doc.status not in ("Draft", *OPEN_PURCHASE):
		frappe.throw(_("Only open purchases can be cancelled"))
	posted = _postings(doc)
	if posted and not cint(cancel_postings):
		frappe.throw(_("Purchase {0} already has posted documents ({1}). Cancel them as well, or receive the rest and close it.")
					 .format(doc.name, ", ".join(n for _dt, n in posted)), title=_("Already received"))
	for dt, n in posted:  # invoices first, then the receipts they came from
		if frappe.db.get_value(dt, n, "docstatus") == 1:
			_as_system(lambda d, x: frappe.get_doc(d, x).cancel(), dt, n)
	erp_note = erp_sync.po_cancelled(doc)
	if erp_note:
		frappe.throw(erp_note)
	doc.status = "Cancelled"
	doc.notes = "\n".join(x for x in (doc.notes, _("Cancelled: {0}").format(reason or "")) if x)
	if posted:
		doc.stock_note = _("Cancelled with {0}").format(", ".join(n for _dt, n in posted))[:1000]
	doc.save(ignore_permissions=True)
	if doc.material_request:
		frappe.db.set_value("RPOS Material Request", doc.material_request, {"status": "Approved", "purchase": None})
	if posted:
		_log("Accounting", doc.outlet, staff.name, amount=doc.grand_total,
			 details=f"Cancelled purchase {doc.name} and {', '.join(n for _dt, n in posted)}"[:500])
	_publish(doc.outlet, "purchasing", purchase=doc.name, status="Cancelled", by=staff.name)
	return True


def _postings(doc):
	"""Submitted Purchase Invoices then Purchase Receipts of a POS purchase, every delivery included."""
	pis, prs = [], []
	for d in [doc, *(doc.get("deliveries") or [])]:
		if d.get("purchase_invoice") and d.purchase_invoice not in pis:
			pis.append(d.purchase_invoice)
		if d.get("purchase_receipt") and d.purchase_receipt not in prs:
			prs.append(d.purchase_receipt)
	out = [("Purchase Invoice", n) for n in pis] + [("Purchase Receipt", n) for n in prs]
	return [(dt, n) for dt, n in out if frappe.db.get_value(dt, n, "docstatus") == 1]


@frappe.whitelist()
def supplier_payment_info(supplier):
	"""For the Pay supplier dialog: what is owed (open purchase invoices) and the payment methods to pay from."""
	_staff(None, ADMIN)
	o = _outlet()
	if not frappe.db.exists("Supplier", supplier):
		frappe.throw(_("Supplier not found"))
	inv = frappe.db.sql("""select name, bill_no, posting_date, due_date, outstanding_amount from `tabPurchase Invoice`
		where docstatus=1 and company=%s and supplier=%s and outstanding_amount > 0 order by due_date, posting_date""",
						(o.company, supplier), as_dict=True)
	cash = [m.mode_of_payment for m in o.payment_modes if not m.is_credit]
	bank = frappe.get_all("Mode of Payment", filters={"enabled": 1, "type": ["in", ["Bank", "Cash"]]}, pluck="name")
	return {"supplier": supplier, "supplier_name": frappe.db.get_value("Supplier", supplier, "supplier_name"),
			"due": flt(sum(flt(r.outstanding_amount) for r in inv), 2), "invoices": inv, "modes": list(dict.fromkeys(bank + cash))}
