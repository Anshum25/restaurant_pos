"""Procurement controls on top of purchasing.py: approval matrix, monthly purchase budgets, price alerts, quotation
requests and comparison, repeat-order templates, supplier invoice entry with 3-way match and duplicate check.

Rules live in procurement_core.py (no Frappe, unit tested). Tables: RPOS Approval Rule, RPOS Purchase Budget,
RPOS Quotation Request (+ items, quote lines), RPOS Order Template, RPOS Supplier Invoice (+ items).
Workflows are written out in docs/MODULE_WORKFLOWS.md (M4).

Approval    Admin: everything. Manager: approves material requests and places purchase orders within the RPOS Approval
            Rules ("a Manager may approve up to X", for all purchases or one material category), never their own
            request. An order made from an approved request needs no second approval.
Budgets     RPOS Purchase Budget per outlet and month (all purchases or a category). An order that goes over is refused
            for a Manager; an Admin can place it with a reason (audit "Budget Override").
Prices      a rate more than Settings.price_alert_percent above the last received rates is flagged on the order.
Invoices    with Settings.invoice_match the Purchase Invoice is no longer copied from the receipt: the supplier's own
            invoice is entered per delivery, matched against the order rate and the received quantity, and posted when
            it matches; a mismatch waits for an Admin. The same invoice number of a supplier is never accepted twice.
            No Purchase Invoice is posted without the supplier's invoice number and date.
Quotations  each request and each supplier's prices are also ERPNext documents (erp_sync: Request for Quotation, Supplier
            Quotation), and the orders made from them are tied to the chosen Supplier Quotation.
"""

import frappe
from frappe import _
from frappe.utils import add_months, cint, flt, get_first_day, get_last_day, getdate, nowdate

from restaurant_pos import erp_sync
from restaurant_pos import procurement_core as core
from restaurant_pos.api import ADMIN, MANAGER, _as_system, _json, _log, _log_type_ready, _outlet, _settings, _staff

SPENDING = ("Ordered", "Partly Received", "Received")


def schema_ready():
	return frappe.db.table_exists("RPOS Approval Rule") and frappe.get_meta("RPOS Purchase").has_field("price_alerts")


def _need_schema():
	if not schema_ready():
		frappe.throw(_("Run bench migrate to finish installing the procurement features"))


def invoice_match_on():
	return schema_ready() and cint(_settings().get("invoice_match"))


def _categories(items):
	items = [i for i in items if i]
	if not items:
		return {}
	return dict(frappe.get_all("RPOS Raw Material", filters={"name": ["in", list(set(items))]}, fields=["name", "category"], as_list=True))


def _lines(rows, qty_field="qty"):
	cats = _categories([r.get("item") for r in rows])
	return [{"item": r.get("item"), "category": cats.get(r.get("item")) or "", "qty": flt(r.get(qty_field)), "rate": flt(r.get("rate"))}
			for r in rows]


def _rules(outlet):
	return [r for r in frappe.get_all("RPOS Approval Rule", filters={"enabled": 1},
									  fields=["document", "category", "up_to", "outlet", "enabled"]) if not r.outlet or r.outlet == outlet]


# =========================================================================== approval matrix
def request_problem(doc, staff, qty_field="approved_qty"):
	"""Why this staff member may not approve this material request (None = may)."""
	if staff.role_type == "Admin":
		return None
	if not schema_ready():
		return _("Only an Admin can approve material requests")
	rows = [{"item": it.item, "qty": it.get(qty_field) if it.get(qty_field) is not None else it.qty, "rate": it.rate} for it in doc.items]
	p = core.approval_problem(staff.role_type, "Material Request", _lines(rows), _rules(doc.outlet), doc.requested_by, staff.name)
	return _(p) if p else None


def order_problem(staff, outlet, rows, material_request=None):
	"""Why this staff member may not place this order (None = may). An approved request was already approved."""
	if staff.role_type == "Admin":
		return None
	if not schema_ready():
		return _("Only an Admin can place purchase orders")
	if material_request or frappe.flags.get("rpos_award_request"):
		return None if staff.role_type == "Manager" else _("Only a Manager or Admin can do this")
	p = core.approval_problem(staff.role_type, "Purchase Order", _lines(rows), _rules(outlet))
	return _(p) if p else None


def log_manager_approval(staff, outlet, what, amount):
	"""A Manager approved under the approval rules (an Admin needs no trail here: Admin may approve anything)."""
	if staff.role_type == "Manager" and _log_type_ready("Purchase Approval"):
		_log("Purchase Approval", outlet, staff.name, amount=flt(amount, 2), details=what[:500])


# =========================================================================== budgets
def _budget_status(outlet, rows, on_date=None):
	if not schema_ready():
		return []
	d = getdate(on_date or nowdate())
	first, last = get_first_day(d), get_last_day(d)
	budgets = {}
	for b in frappe.get_all("RPOS Purchase Budget", filters={"outlet": outlet, "month": ["between", [first, last]]},
							fields=["category", "amount"]):
		budgets[b.category or ""] = budgets.get(b.category or "", 0) + flt(b.amount)
	if not budgets:
		return []
	spent = {}
	for cat, value in frappe.db.sql("""select coalesce(rm.category, ''), sum(pi.qty * pi.rate) from `tabRPOS Purchase` p
		join `tabRPOS Purchase Item` pi on pi.parent=p.name and pi.parenttype='RPOS Purchase'
		left join `tabRPOS Raw Material` rm on rm.name=pi.item
		where p.outlet=%s and p.status in %s and p.order_date between %s and %s group by coalesce(rm.category, '')""",
									(outlet, SPENDING, first, last)):
		spent[cat or ""] = flt(value)
	new, _total = core.by_category(_lines(rows))
	return core.budget_status(budgets, spent, new)


def _price_alerts(rows):
	if not schema_ready():
		return []
	pct = flt(_settings().get("price_alert_percent"))
	out = []
	for r in rows:
		hist = frappe.db.sql("""select pi.rate from `tabRPOS Purchase Item` pi join `tabRPOS Purchase` p on p.name=pi.parent
			where pi.parenttype='RPOS Purchase' and pi.item=%s and pi.received_qty > 0 and p.status != 'Cancelled'
			order by p.order_date desc, p.creation desc limit 5""", r.get("item"))
		a = core.price_anomaly(r.get("rate"), [h[0] for h in hist], pct)
		if a:
			out.append({"item": r.get("item"), "item_name": r.get("item_name") or r.get("item"), "rate": flt(r.get("rate")), **a})
	return out


@frappe.whitelist()
def check_order(items, material_request=None):
	"""Before placing an order: may this person place it, which budgets it goes over, which prices look high."""
	staff = _staff(None, MANAGER)
	o = _outlet()
	rows = _json(items, [])
	budget = _budget_status(o.name, rows)
	return {"problem": order_problem(staff, o.name, rows, material_request), "budget": budget,
			"over": any(b["over"] > 0 for b in budget), "can_override": staff.role_type == "Admin", "alerts": _price_alerts(rows)}


def authorize_order(staff, o, rows, material_request=None, budget_override=None):
	"""purchasing.create_purchase: throws when the order may not be placed; returns the fields to keep on it."""
	problem = order_problem(staff, o.name, rows, material_request)
	if problem:
		frappe.throw(problem, title=_("Approval"))
	if not schema_ready():
		return {}
	over = [b for b in _budget_status(o.name, rows) if b["over"] > 0]
	note = None
	if over:
		text = "; ".join(_("{0}: {1} over the budget of {2}").format(b["category"] or _("all purchases"), b["over"], b["budget"]) for b in over)
		if staff.role_type != "Admin":
			frappe.throw(_("This order goes over the month's purchase budget ({0}). An Admin can place it.").format(text), title=_("Budget"))
		reason = (budget_override or "").strip()
		if not reason:
			frappe.throw(_("This order goes over the month's purchase budget ({0}). Give a reason to place it anyway.").format(text),
						 title=_("Budget"))
		note = f"{text}. {_('Reason')}: {reason}"[:1000]
		if _log_type_ready("Budget Override"):
			_log("Budget Override", o.name, staff.name, amount=sum(b["over"] for b in over), reason=reason[:140], details=text[:500])
	if not material_request:
		log_manager_approval(staff, o.name, _("Purchase order within the approval rules"), sum(flt(r.get("qty")) * flt(r.get("rate")) for r in rows))
	alerts = _price_alerts(rows)
	return {"approved_by": staff.name, "budget_note": note,
			"price_alerts": "\n".join(f"{a['item_name']}: {a['rate']} is {a['change']}% above the recent average {a['average']}"
									  for a in alerts)[:1000] or None}


@frappe.whitelist()
def controls():
	"""Approval rules and budgets of this outlet (Masters > Purchase controls)."""
	_staff(None, MANAGER)
	if not schema_ready():
		return {"ready": 0}
	o = _outlet()
	month = get_first_day(getdate(nowdate()))
	budgets = frappe.get_all("RPOS Purchase Budget", filters={"outlet": o.name, "month": [">=", add_months(month, -2)]},
							 fields=["name", "month", "category", "amount"], order_by="month desc, category asc")
	for b in budgets:
		first, last = get_first_day(b.month), get_last_day(b.month)
		b.spent = flt(frappe.db.sql(f"""select coalesce(sum(pi.qty * pi.rate), 0) from `tabRPOS Purchase` p
			join `tabRPOS Purchase Item` pi on pi.parent=p.name and pi.parenttype='RPOS Purchase'
			left join `tabRPOS Raw Material` rm on rm.name=pi.item
			where p.outlet=%s and p.status in %s and p.order_date between %s and %s {'and rm.category=%s' if b.category else ''}""",
			(o.name, SPENDING, first, last, *([b.category] if b.category else [])))[0][0])
	cats = sorted({c for c in frappe.get_all("RPOS Raw Material", filters={"disabled": 0}, pluck="category") if c})
	rules = [r for r in frappe.get_all("RPOS Approval Rule", fields=["name", "document", "category", "up_to", "outlet", "enabled"],
									   order_by="document asc, category asc") if not r.outlet or r.outlet == o.name]
	return {"ready": 1, "rules": rules,
			"budgets": budgets, "categories": cats, "month": month,
			"settings": {k: _settings().get(k) for k in ("invoice_match", "match_qty_tolerance", "match_rate_tolerance", "price_alert_percent")}}


@frappe.whitelist(methods=["POST"])
def save_rule(document, up_to, category=None, enabled=1, name=None, this_outlet=0):
	_staff(None, ADMIN)
	_need_schema()
	if document not in ("Material Request", "Purchase Order"):
		frappe.throw(_("Choose material requests or purchase orders"))
	if flt(up_to) < 0:
		frappe.throw(_("The limit cannot be negative"))
	doc = frappe.get_doc("RPOS Approval Rule", name) if name else frappe.new_doc("RPOS Approval Rule")
	doc.update({"document": document, "up_to": flt(up_to), "category": (category or "").strip() or None, "enabled": cint(enabled),
				"outlet": _outlet().name if cint(this_outlet) else None})
	doc.flags.ignore_permissions = True
	doc.save()
	return doc.name


@frappe.whitelist(methods=["POST"])
def delete_rule(name):
	_staff(None, ADMIN)
	frappe.delete_doc("RPOS Approval Rule", name, ignore_permissions=True)
	return True


@frappe.whitelist(methods=["POST"])
def save_budget(month, amount, category=None, name=None):
	_staff(None, ADMIN)
	_need_schema()
	if flt(amount) < 0:
		frappe.throw(_("The budget cannot be negative"))
	o = _outlet()
	first = get_first_day(getdate(month))
	dup = frappe.db.get_value("RPOS Purchase Budget", {"outlet": o.name, "month": first, "category": (category or "").strip() or ["is", "not set"],
													   "name": ["!=", name or ""]}, "name")
	if dup:
		frappe.throw(_("There is already a budget for this month and category: {0}").format(dup))
	doc = frappe.get_doc("RPOS Purchase Budget", name) if name else frappe.new_doc("RPOS Purchase Budget")
	doc.update({"outlet": o.name, "month": first, "category": (category or "").strip() or None, "amount": flt(amount)})
	doc.flags.ignore_permissions = True
	doc.save()
	return doc.name


@frappe.whitelist(methods=["POST"])
def delete_budget(name):
	_staff(None, ADMIN)
	frappe.delete_doc("RPOS Purchase Budget", name, ignore_permissions=True)
	return True


# =========================================================================== quotation requests
def _rfq(name):
	doc = frappe.get_doc("RPOS Quotation Request", name)
	if doc.outlet != _outlet().name:
		frappe.throw(_("This quotation request belongs to another outlet"))
	return doc


def _rfq_dict(doc):
	d = doc.as_dict()
	cmp = core.compare_quotes([{"item": i.item, "qty": i.qty} for i in doc.items],
							  [q.as_dict() for q in doc.quotes], getdate(nowdate()))
	sups = {q.supplier for q in doc.quotes}
	names = dict(frappe.get_all("Supplier", filters={"name": ["in", list(sups) or [""]]}, fields=["name", "supplier_name"], as_list=True))
	d["compare"] = cmp
	d["supplier_names"] = names
	return d


@frappe.whitelist()
def list_rfqs(status=None):
	_staff(None, MANAGER)
	if not schema_ready():
		return {"ready": 0, "rows": []}
	f = {"outlet": _outlet().name}
	if status:
		f["status"] = status
	return {"ready": 1, "rows": frappe.get_all("RPOS Quotation Request", filters=f,
											   fields=["name", "title", "status", "due_date", "creation", "purchases"],
											   order_by="creation desc", limit=200)}


@frappe.whitelist(methods=["POST"])
def create_rfq(items, title=None, due_date=None, notes=None, material_request=None, suppliers=None):
	"""`suppliers`: who is asked for prices (optional; entering a quote from another supplier adds it)."""
	staff = _staff(None, MANAGER)
	_need_schema()
	from restaurant_pos.purchasing import _material_rows

	rows = _material_rows(_json(items, []))
	ask = list(dict.fromkeys(s for s in _json(suppliers, []) or [] if s))
	for s in ask:
		if not frappe.db.exists("Supplier", s):
			frappe.throw(_("Choose a supplier"))
	o = _outlet()
	doc = frappe.get_doc({
		"doctype": "RPOS Quotation Request", "outlet": o.name, "status": "Open", "created_by": staff.name,
		"title": (title or "").strip()[:140] or _("Quotes for {0} items").format(len(rows)), "due_date": due_date or None,
		"notes": (notes or "").strip() or None, "material_request": material_request or None,
		"items": [{"item": r["item"], "item_name": r["item_name"], "uom": r["uom"], "qty": r["qty"]} for r in rows],
	}).insert(ignore_permissions=True)
	note = erp_sync.rfq_asked(doc, o, ask)
	return dict(_rfq_dict(doc), erp_note=note)


@frappe.whitelist()
def get_rfq(name):
	_staff(None, MANAGER)
	return _rfq_dict(_rfq(name))


@frappe.whitelist(methods=["POST"])
def save_quote(name, supplier, lines):
	"""One supplier's prices for the request (replaces what was entered for that supplier before)."""
	_staff(None, MANAGER)
	doc = _rfq(name)
	if doc.status != "Open":
		frappe.throw(_("This request is {0}").format(_(doc.status)))
	if not frappe.db.exists("Supplier", supplier):
		frappe.throw(_("Choose a supplier"))
	wanted = {i.item for i in doc.items}
	old = sorted({q.supplier_quotation for q in doc.quotes if q.supplier == supplier and q.get("supplier_quotation")})
	doc.set("quotes", [q for q in doc.quotes if q.supplier != supplier])
	for ln in _json(lines, []):
		if ln.get("item") not in wanted:
			continue
		if flt(ln.get("rate")) < 0:
			frappe.throw(_("A rate cannot be negative"))
		doc.append("quotes", {"supplier": supplier, "item": ln["item"], "rate": flt(ln.get("rate")),
							  "available": 0 if str(ln.get("available")) in ("0", "false", "False") or not flt(ln.get("rate")) else 1,
							  "delivery_days": cint(ln.get("delivery_days")), "valid_until": ln.get("valid_until") or None,
							  "note": (ln.get("note") or "")[:140] or None})
	doc.flags.ignore_permissions = True
	doc.save()
	note = erp_sync.quote_saved(doc, _outlet(doc.outlet), supplier, old)
	return dict(_rfq_dict(doc), erp_note=note)


@frappe.whitelist(methods=["POST"])
def award_rfq(name, awards=None, expected_date=None, tax_rate=None, budget_override=None):
	"""Order from the chosen supplier per item (default: the cheapest valid quote): one purchase order per supplier."""
	from restaurant_pos.purchasing import create_purchase

	_staff(None, MANAGER)
	doc = _rfq(name)
	if doc.status != "Open":
		frappe.throw(_("This request is {0}").format(_(doc.status)))
	cmp = core.compare_quotes([{"item": i.item, "qty": i.qty} for i in doc.items], [q.as_dict() for q in doc.quotes], getdate(nowdate()))
	chosen = {k: v for k, v in (_json(awards, {}) or {}).items() if v}
	by_sup, links = {}, {}
	for it in doc.items:
		sup = chosen.get(it.item) or cmp["items"][it.item]["best"]
		if not sup:
			continue
		valid = [s for s, _rate in cmp["items"][it.item]["offers"]]
		q = next((q for q in doc.quotes if q.supplier == sup and q.item == it.item), None)
		if not q or sup not in valid:
			frappe.throw(_("{0} has no valid quote from {1} (cannot supply, or the quote expired)").format(it.item_name, sup))
		q.awarded = 1
		by_sup.setdefault(sup, []).append({"item": it.item, "qty": it.qty, "rate": q.rate})
		link = erp_sync.quote_link(q, it.qty)
		if link:
			links.setdefault(sup, {})[it.item] = link
	if not by_sup:
		frappe.throw(_("No quotes to order from"))
	made, notes = [], []
	mr = doc.material_request if doc.material_request and frappe.db.get_value("RPOS Material Request", doc.material_request, "status") == "Approved" else None
	frappe.flags.rpos_award_request = bool(mr)
	try:
		for i, (sup, rows) in enumerate(sorted(by_sup.items())):
			frappe.flags.rpos_award_quotes = links.get(sup)
			po = create_purchase(sup, frappe.as_json(rows), expected_date=expected_date, notes=_("From quotation request {0}").format(doc.name),
								 material_request=mr if i == 0 else None, tax_rate=tax_rate, budget_override=budget_override)
			frappe.db.set_value("RPOS Purchase", po["name"], "quotation", doc.name, update_modified=False)
			made.append(po["name"])
			if po.get("erp_note"):
				notes.append(po["erp_note"])
	finally:
		frappe.flags.rpos_award_request = False
		frappe.flags.rpos_award_quotes = None
	doc.status = "Awarded"
	doc.purchases = ", ".join(made)
	doc.flags.ignore_permissions = True
	doc.save()
	return {"purchases": made, "rfq": _rfq_dict(doc), "erp_note": "\n".join(notes) or None}


@frappe.whitelist(methods=["POST"])
def cancel_rfq(name):
	_staff(None, MANAGER)
	doc = _rfq(name)
	if doc.status != "Open":
		frappe.throw(_("This request is {0}").format(_(doc.status)))
	doc.status = "Cancelled"
	doc.flags.ignore_permissions = True
	doc.save()
	return {"erp_note": erp_sync.rfq_cancelled(doc)}


# =========================================================================== repeat-order templates
@frappe.whitelist()
def list_templates():
	_staff(None, MANAGER)
	if not schema_ready():
		return {"ready": 0, "rows": []}
	rows = frappe.get_all("RPOS Order Template", filters={"outlet": _outlet().name},
						  fields=["name", "template_name", "supplier", "last_used", "notes"], order_by="template_name asc")
	counts = dict(frappe.db.sql("""select parent, count(*) from `tabRPOS Purchase Item` where parenttype='RPOS Order Template'
		group by parent"""))
	for r in rows:
		r.items = cint(counts.get(r.name))
	return {"ready": 1, "rows": rows}


@frappe.whitelist(methods=["POST"])
def save_template(template_name, items, supplier=None, notes=None, name=None, from_purchase=None):
	_staff(None, MANAGER)
	_need_schema()
	from restaurant_pos.purchasing import _material_rows

	if from_purchase:
		p = frappe.get_doc("RPOS Purchase", from_purchase)
		items = [{"item": i.item, "qty": i.qty, "rate": i.rate} for i in p.items]
		supplier = supplier or p.supplier
	rows = _material_rows(_json(items, []) if isinstance(items, str) else items)
	if not (template_name or "").strip():
		frappe.throw(_("Name the template"))
	doc = frappe.get_doc("RPOS Order Template", name) if name else frappe.new_doc("RPOS Order Template")
	doc.update({"template_name": template_name.strip()[:140], "outlet": _outlet().name, "supplier": supplier or None,
				"notes": (notes or "").strip() or None})
	doc.set("items", [{"item": r["item"], "item_name": r["item_name"], "uom": r["uom"], "qty": r["qty"], "rate": r["rate"]} for r in rows])
	doc.flags.ignore_permissions = True
	doc.save()
	return doc.name


@frappe.whitelist()
def use_template(name):
	"""Rows for the new-order form, at today's last purchase rates."""
	_staff(None, MANAGER)
	doc = frappe.get_doc("RPOS Order Template", name)
	rates = dict(frappe.get_all("RPOS Raw Material", filters={"name": ["in", [i.item for i in doc.items] or [""]]},
								fields=["name", "last_rate"], as_list=True))
	frappe.db.set_value("RPOS Order Template", name, "last_used", nowdate(), update_modified=False)
	return {"supplier": doc.supplier, "rows": [{"item": i.item, "item_name": i.item_name, "uom": i.uom, "qty": i.qty,
												"rate": flt(rates.get(i.item)) or i.rate, "default_supplier": doc.supplier} for i in doc.items]}


@frappe.whitelist(methods=["POST"])
def delete_template(name):
	_staff(None, MANAGER)
	frappe.delete_doc("RPOS Order Template", name, ignore_permissions=True)
	return True


# =========================================================================== supplier invoices (3-way match)
def check_invoice_date(value):
	"""The date printed on the supplier's invoice: required, and never in the future."""
	if not value:
		frappe.throw(_("Enter the date on the supplier's invoice"))
	day = getdate(value)
	if day > getdate(nowdate()):
		frappe.throw(_("The supplier's invoice date cannot be in the future"))
	return day


def _existing_invoices(supplier):
	rows = [dict(r, amount=r.grand_amount) for r in frappe.get_all(
		"RPOS Supplier Invoice", filters={"supplier": supplier, "status": ["!=", "Rejected"]},
		fields=["name", "supplier", "invoice_no", "grand_amount", "invoice_date"])] if schema_ready() else []
	rows += [{"name": r.name, "supplier": r.supplier, "invoice_no": r.bill_no, "amount": r.grand_total, "invoice_date": r.bill_date}
			 for r in frappe.get_all("Purchase Invoice", filters={"supplier": supplier, "docstatus": 1, "bill_no": ["is", "set"]},
									 fields=["name", "supplier", "bill_no", "grand_total", "bill_date"], limit=5000)]
	return rows


def assert_not_duplicate(supplier, invoice_no, amount=None, invoice_date=None, allow_similar=True):
	"""Throws on a supplier invoice number already recorded; returns the names of similar invoices (same amount, close
	date) so the caller can ask for confirmation."""
	if not (invoice_no or "").strip():
		return []
	exact, similar = core.duplicates(supplier, invoice_no, amount, invoice_date, _existing_invoices(supplier))
	if exact:
		frappe.throw(_("Invoice {0} of this supplier is already recorded ({1})").format(invoice_no, ", ".join(exact)), title=_("Duplicate invoice"))
	if similar and not allow_similar:
		frappe.throw(_("An invoice of the same amount from this supplier was recorded a few days apart ({0}). Tick that it is not a "
					   "duplicate to continue.").format(", ".join(similar)), title=_("Possible duplicate"))
	return similar


@frappe.whitelist()
def awaiting_invoices():
	"""Deliveries posted to stock that have no purchase invoice yet."""
	_staff(None, MANAGER)
	if not schema_ready():
		return {"ready": 0, "rows": []}
	o = _outlet()
	rows = frappe.db.sql("""select d.purchase_receipt, d.received_on, d.`lines`, d.net_amount, d.grand_amount, d.supplier_invoice_no,
		p.name purchase, p.supplier, s.supplier_name from `tabRPOS Purchase Delivery` d join `tabRPOS Purchase` p on p.name=d.parent
		left join `tabSupplier` s on s.name=p.supplier
		where d.parenttype='RPOS Purchase' and p.outlet=%s and p.status != 'Cancelled' and ifnull(d.purchase_receipt, '') != '' and ifnull(d.purchase_invoice, '') = ''
		and not exists (select 1 from `tabRPOS Supplier Invoice` si where si.purchase_receipt=d.purchase_receipt and si.status in ('Posted', 'Mismatch', 'Matched'))
		order by d.received_on asc limit 300""", o.name, as_dict=True)
	invoices = frappe.get_all("RPOS Supplier Invoice", filters={"outlet": o.name}, order_by="creation desc", limit=100,
							  fields=["name", "supplier", "invoice_no", "invoice_date", "grand_amount", "difference", "status", "purchase",
									  "purchase_receipt", "problems", "purchase_invoice"])
	return {"ready": 1, "rows": rows, "invoices": invoices, "match_on": cint(_settings().get("invoice_match"))}


def _invoice_lines(purchase_receipt):
	"""Received qty per item of one delivery (its Purchase Receipt) with the order rate."""
	pr = frappe.get_doc("Purchase Receipt", purchase_receipt)
	po_name = frappe.db.get_value("RPOS Purchase Delivery", {"purchase_receipt": purchase_receipt, "parenttype": "RPOS Purchase"}, "parent")
	if not po_name:
		frappe.throw(_("{0} is not a delivery of a POS purchase").format(purchase_receipt))
	po = frappe.get_doc("RPOS Purchase", po_name)
	rate = {i.item: flt(i.rate) for i in po.items}
	got = {}
	for i in pr.items:
		x = got.setdefault(i.item_code, {"item": i.item_code, "item_name": i.item_name, "received_qty": 0.0,
										 "ordered_rate": rate.get(i.item_code, flt(i.rate))})
		x["received_qty"] += flt(i.qty)
	return po, pr, list(got.values())


@frappe.whitelist()
def invoice_form(purchase_receipt):
	_staff(None, MANAGER)
	po, _pr, lines = _invoice_lines(purchase_receipt)
	got = next((d for d in po.deliveries if d.purchase_receipt == purchase_receipt), None) or {}
	return {"purchase": po.name, "supplier": po.supplier, "supplier_name": frappe.db.get_value("Supplier", po.supplier, "supplier_name"),
			"tax_rate": flt(po.tax_rate), "lines": lines, "invoice_no": got.get("supplier_invoice_no"),
			"invoice_date": got.get("supplier_invoice_date")}


def _post_invoice(sinv):
	"""The ERPNext Purchase Invoice from the delivery's Purchase Receipt, with the supplier's quantities and rates."""
	from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice

	want = {i.item: [flt(i.invoiced_qty), flt(i.invoiced_rate)] for i in sinv.items}
	pi = make_purchase_invoice(sinv.purchase_receipt)
	keep = []
	for row in pi.items:
		w = want.get(row.item_code)
		if not w or w[0] <= 0:
			continue
		q = min(flt(row.qty), w[0])
		w[0] -= q
		row.qty = q
		row.price_list_rate = w[1]
		row.discount_percentage = 0
		row.discount_amount = 0
		row.margin_rate_or_amount = 0
		row.rate = w[1]
		keep.append(row)
	pi.set("items", keep)
	pi.bill_no = sinv.invoice_no
	pi.bill_date = sinv.invoice_date or nowdate()  # entries saved before the date was required
	pi.posting_date = nowdate()
	pi.set_posting_time = 1
	pi.remarks = _("Supplier invoice {0}, restaurant POS purchase {1}").format(sinv.invoice_no, sinv.purchase)
	pi.disable_rounded_total = 1  # owe the supplier what their invoice says, to the halala (as sales invoices do)
	pi.insert(ignore_permissions=True)
	pi.submit()
	return pi.name


def _finish(sinv):
	name = _as_system(_post_invoice, sinv)
	sinv.purchase_invoice = name
	sinv.status = "Posted"
	po = frappe.get_doc("RPOS Purchase", sinv.purchase)
	for d in po.deliveries:
		if d.purchase_receipt == sinv.purchase_receipt:
			d.purchase_invoice = name
			d.supplier_invoice_no = sinv.invoice_no
			d.supplier_invoice_date = sinv.invoice_date
	po.purchase_invoice = name
	po.supplier_invoice_no = sinv.invoice_no
	po.supplier_invoice_date = sinv.invoice_date
	po.save(ignore_permissions=True)
	return name


@frappe.whitelist(methods=["POST"])
def enter_invoice(purchase_receipt, invoice_no, lines, invoice_date=None, net_amount=None, tax_amount=0, grand_amount=None,
				  not_duplicate=0):
	"""The supplier's invoice for one delivery. Matched: the Purchase Invoice is posted now. Mismatch: an Admin decides."""
	staff = _staff(None, MANAGER)
	_need_schema()
	po, _pr, base = _invoice_lines(purchase_receipt)
	if po.outlet != _outlet().name:
		frappe.throw(_("This purchase belongs to another outlet"))
	if frappe.db.exists("RPOS Supplier Invoice", {"purchase_receipt": purchase_receipt, "status": ["in", ["Posted", "Matched", "Mismatch"]]}):
		frappe.throw(_("This delivery already has a supplier invoice"))
	if frappe.db.get_value("RPOS Purchase Delivery", {"purchase_receipt": purchase_receipt}, "purchase_invoice"):
		frappe.throw(_("This delivery already has a purchase invoice"))
	invoice_no = (invoice_no or "").strip()[:140]
	if not invoice_no:
		frappe.throw(_("Enter the supplier's invoice number"))
	day = check_invoice_date(invoice_date)
	assert_not_duplicate(po.supplier, invoice_no, grand_amount, day, allow_similar=cint(not_duplicate))
	given = {ln.get("item"): ln for ln in _json(lines, [])}
	rows = []
	for b in base:
		g = given.get(b["item"]) or {}
		rows.append(dict(b, invoiced_qty=flt(g.get("invoiced_qty", b["received_qty"])), invoiced_rate=flt(g.get("invoiced_rate", b["ordered_rate"]))))
	s = _settings()
	res = core.match_invoice(rows, flt(s.get("match_qty_tolerance")), flt(s.get("match_rate_tolerance")),
							 None if net_amount in (None, "") else flt(net_amount))
	sinv = frappe.get_doc({
		"doctype": "RPOS Supplier Invoice", "outlet": po.outlet, "supplier": po.supplier, "invoice_no": invoice_no,
		"invoice_date": day, "purchase": po.name, "purchase_receipt": purchase_receipt,
		"status": res["result"], "net_amount": res["net"] if net_amount in (None, "") else flt(net_amount), "tax_amount": flt(tax_amount),
		"grand_amount": flt(grand_amount) if grand_amount not in (None, "") else flt(res["net"] + flt(tax_amount), 2),
		"difference": res["difference"], "problems": "\n".join(res["problems"])[:2000] or None, "entered_by": staff.name,
		"items": [{"item": x["item"], "item_name": x["item_name"], "ordered_rate": x["ordered_rate"], "received_qty": x["received_qty"],
				   "invoiced_qty": x["invoiced_qty"], "invoiced_rate": x["invoiced_rate"], "amount": x["amount"],
				   "difference": x["difference"], "problems": "; ".join(x["problems"]) or None} for x in res["lines"]],
	}).insert(ignore_permissions=True)
	if res["result"] == "Matched":
		_finish(sinv)
		sinv.save(ignore_permissions=True)
	return sinv.as_dict()


@frappe.whitelist(methods=["POST"])
def decide_invoice(name, action, note=None):
	"""Admin: post a mismatched invoice at the supplier's rates (approve) or send it back (reject). Quantities above what
	was received cannot be invoiced from the Purchase Receipt: they are posted at the received quantity."""
	staff = _staff(None, ADMIN)
	sinv = frappe.get_doc("RPOS Supplier Invoice", name, for_update=True)
	if sinv.status != "Mismatch":
		frappe.throw(_("Invoice {0} is {1}").format(sinv.name, _(sinv.status)))
	note = (note or "").strip()
	if not note:
		frappe.throw(_("Write why"))
	sinv.approved_by = staff.name
	sinv.decision_note = note[:1000]
	if action == "approve":
		_finish(sinv)
		if _log_type_ready("Invoice Approved"):
			_log("Invoice Approved", sinv.outlet, staff.name, amount=sinv.difference, reason=note[:140],
				 details=f"{sinv.name} {sinv.supplier} {sinv.invoice_no}: {sinv.problems or ''}"[:500])
	elif action == "reject":
		sinv.status = "Rejected"
	else:
		frappe.throw(_("Invalid action"))
	sinv.save(ignore_permissions=True)
	return sinv.as_dict()

