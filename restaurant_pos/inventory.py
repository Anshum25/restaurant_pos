"""Inventory control in the POS: physical stock counts with variance approval, lots with expiry dates, quality checks
when goods arrive, and stock issued for staff meals or given away (complimentary).

Rules live in inventory_core.py (no Frappe, unit tested). Tables: RPOS Stock Count (+ RPOS Stock Count Item),
RPOS Stock Lot, RPOS Receiving Check. Workflows are written out in docs/MODULE_WORKFLOWS.md (M3).

Two kinds share RPOS Stock Count: "Full" counts (this file) and "Daily" counts (stock_ops.py); each file only touches its own.

Stock count   start (snapshot of the raw materials) -> count (any staff of the kitchen or a manager, blind if set)
              -> submit (system quantities taken again at that moment, variances at cost) -> approve or reject
              (Admin; a Manager up to RPOS Settings.count_approval_limit, never their own count). Approval posts one
              ERPNext Stock Reconciliation at the moment of the count, so stock and its value follow the shelf.
Lots          each delivery line (and each prepared batch) with a lot number or an expiry date is a lot. How much of a
              lot is left is worked out from the stock on hand, oldest used first; ERPNext batch numbers are not used,
              so recipe consumption and wastage never need a batch picked.
Receiving QC  the receiver can reject part of a line with a reason; with Settings.qc_on_receipt the temperature
              (materials marked for it) and the days of life left are checked too. Rejected goods do not enter stock
              and stay open on the purchase.
Issues        staff meals and complimentary food: by raw material or by dish (its recipe), one Material Issue Stock
              Entry to the Staff Meals / Complimentary Food expense.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, getdate, now_datetime, nowdate

from restaurant_pos import inventory_core as core
from restaurant_pos.api import KITCHEN, MANAGER, _as_system, _json, _log, _log_type_ready, _outlet, _settings, _staff

OPEN_COUNT = ("Draft", "Pending Approval")


def schema_ready():
	return frappe.db.table_exists("RPOS Stock Count") and frappe.get_meta("RPOS Raw Material").has_field("shelf_life_days")


def _need_schema():
	if not schema_ready():
		frappe.throw(_("Run bench migrate to finish installing the inventory features"))


def _warehouse(o):
	if not o.warehouse:
		frappe.throw(_("Set a warehouse on the outlet first"))
	return o.warehouse


def _materials(category=None):
	f = {"disabled": 0}
	if category:
		f["category"] = category
	rows = frappe.get_all("RPOS Raw Material", filters=f, fields=["item", "item_name", "uom", "category"], order_by="category, item_name",
						  limit=5000)
	stock = set(frappe.get_all("Item", filters={"name": ["in", [r.item for r in rows] or [""]], "is_stock_item": 1, "disabled": 0},
							   pluck="name"))
	return [r for r in rows if r.item in stock]


def _bins(warehouse, items):
	if not items:
		return {}
	return {r.item_code: (flt(r.actual_qty), flt(r.valuation_rate)) for r in frappe.get_all(
		"Bin", filters={"warehouse": warehouse, "item_code": ["in", list(items)]},
		fields=["item_code", "actual_qty", "valuation_rate"])}


def _fallback_rate(item):
	return flt(frappe.db.get_value("RPOS Raw Material", item, "last_rate")) or flt(frappe.db.get_value("Item", item, "valuation_rate"))


# =========================================================================== stock count
def _count_dict(doc, staff):
	d = doc.as_dict()
	hide = cint(doc.blind) and doc.status == "Draft" and staff.role_type != "Admin"
	if hide:
		for r in d["items"]:
			r["system_qty"] = None
			r["variance_qty"] = None
			r["variance_value"] = None
	d["hidden"] = 1 if hide else 0
	d["can_decide"] = doc.status == "Pending Approval" and core.approval_problem(
		staff.role_type, doc.abs_value, flt(_settings().get("count_approval_limit")), doc.submitted_by, staff.name) is None
	return d


@frappe.whitelist()
def list_counts(status=None, limit=50):
	_staff(None, KITCHEN)
	if not schema_ready():
		return {"ready": 0, "rows": []}
	f = {"outlet": _outlet().name, "count_type": "Full"}
	if status:
		f["status"] = status
	rows = frappe.get_all("RPOS Stock Count", filters=f, fields=["name", "status", "category", "blind", "creation", "counted_on",
																	  "started_by", "submitted_by", "approved_by", "net_value", "abs_value",
																	  "stock_reconciliation"],
						  order_by="creation desc", limit=min(cint(limit) or 50, 500))
	return {"ready": 1, "rows": rows, "categories": sorted({m.category for m in _materials() if m.category}),
			"limit": flt(_settings().get("count_approval_limit")), "blind_default": cint(_settings().get("blind_stock_count"))}


@frappe.whitelist(methods=["POST"])
def start_count(category=None, blind=None, note=None):
	"""Manager: a new count of the outlet's raw materials (one open count per outlet at a time)."""
	staff = _staff(None, MANAGER)
	_need_schema()
	o = _outlet()
	wh = _warehouse(o)
	busy = frappe.db.get_value("RPOS Stock Count", {"outlet": o.name, "status": ["in", list(OPEN_COUNT)]}, "name")
	if busy:
		frappe.throw(_("Stock count {0} is still open: finish or cancel it first").format(busy))
	mats = _materials(category or None)
	if not mats:
		frappe.throw(_("No stock raw materials to count"))
	b = _bins(wh, [m.item for m in mats])
	doc = frappe.get_doc({
		"doctype": "RPOS Stock Count", "count_type": "Full", "count_date": nowdate(), "outlet": o.name, "warehouse": wh, "status": "Draft", "category": category or None,
		"blind": cint(_settings().get("blind_stock_count")) if blind is None else cint(blind), "started_by": staff.name,
		"note": (note or "").strip()[:1000] or None,
		"items": [{"item": m.item, "item_name": m.item_name, "uom": m.uom, "system_qty": b.get(m.item, (0, 0))[0],
				   "valuation_rate": b.get(m.item, (0, 0))[1] or _fallback_rate(m.item), "counted": 0} for m in mats],
	}).insert(ignore_permissions=True)
	return _count_dict(doc, staff)


@frappe.whitelist()
def get_count(name):
	staff = _staff(None, KITCHEN)
	doc = frappe.get_doc("RPOS Stock Count", name)
	if doc.outlet != _outlet().name:
		frappe.throw(_("This count belongs to another outlet"))
	if doc.count_type != "Full":
		frappe.throw(_("{0} is a daily count: open it on the Stock count screen").format(doc.name))
	return _count_dict(doc, staff)


def _open_count(name, statuses=("Draft",)):
	doc = frappe.get_doc("RPOS Stock Count", name, for_update=True)
	if doc.outlet != _outlet().name:
		frappe.throw(_("This count belongs to another outlet"))
	if doc.count_type != "Full":
		frappe.throw(_("{0} is a daily count: open it on the Stock count screen").format(doc.name))
	if doc.status not in statuses:
		frappe.throw(_("Stock count {0} is {1}").format(doc.name, _(doc.status)))
	return doc


@frappe.whitelist(methods=["POST"])
def save_counts(name, lines):
	"""Counters enter what is on the shelf. `lines` = [{item, counted_qty ("" = not counted yet), reason}]."""
	staff = _staff(None, KITCHEN)
	doc = _open_count(name)
	by_item = {r.item: r for r in doc.items}
	for ln in _json(lines, []):
		r = by_item.get(ln.get("item"))
		if not r:
			continue
		v = ln.get("counted_qty")
		if v in (None, ""):
			r.counted, r.counted_qty = 0, 0
		else:
			if flt(v) < 0:
				frappe.throw(_("Counted quantity of {0} cannot be negative").format(r.item_name))
			r.counted, r.counted_qty = 1, flt(v)
		if "reason" in ln:
			r.reason = (ln.get("reason") or "").strip()[:140] or None
	doc.flags.ignore_permissions = True
	doc.save()
	return _count_dict(doc, staff)


def _compute(doc):
	"""Fill variances from counted rows; returns the totals."""
	rows, t = core.count_rows([{"item": r.item, "system_qty": r.system_qty, "valuation_rate": r.valuation_rate,
								"counted_qty": r.counted_qty if cint(r.counted) else None} for r in doc.items])
	for r, x in zip(doc.items, rows):
		r.variance_qty = x["variance_qty"]
		r.variance_value = x["variance_value"]
	doc.shortage_value, doc.excess_value = t["shortage_value"], t["excess_value"]
	doc.net_value, doc.abs_value = t["net_value"], t["abs_value"]
	return t


@frappe.whitelist(methods=["POST"])
def submit_count(name, lines=None):
	"""Counting finished: system quantities are taken again now (sales kept moving stock while counting), variances
	are worked out at cost and the count waits for approval."""
	staff = _staff(None, KITCHEN)
	if lines:
		save_counts(name, lines)
	doc = _open_count(name)
	if not any(cint(r.counted) for r in doc.items):
		frappe.throw(_("Count at least one item"))
	# a daily count (stock_ops.py) still waiting would take the same shortage out of stock a second time
	frappe.db.get_value("RPOS Outlet", doc.outlet, "name", for_update=True)
	daily = frappe.db.sql("""select name from `tabRPOS Stock Count` where outlet=%s and count_type='Daily' and status='Pending Approval'
		limit 1 lock in share mode""", doc.outlet)
	if daily:
		frappe.throw(_("Daily count {0} is still waiting for approval. Approve or reject it first.").format(daily[0][0]))
	b = _bins(doc.warehouse, [r.item for r in doc.items])
	for r in doc.items:
		q, rate = b.get(r.item, (0, 0))
		r.system_qty = q
		r.valuation_rate = rate or r.valuation_rate or _fallback_rate(r.item)
	_compute(doc)
	doc.counted_on = now_datetime()
	doc.count_date = nowdate()
	doc.submitted_by = staff.name
	doc.status = "Pending Approval"
	doc.flags.ignore_permissions = True
	doc.save()
	return _count_dict(doc, staff)


def _post_reconciliation(doc, o):
	"""One Stock Reconciliation at the moment of the count, for the counted rows whose quantity changed."""
	at = get_datetime(doc.counted_on)
	sr = frappe.new_doc("Stock Reconciliation")
	sr.company = o.company
	sr.purpose = "Stock Reconciliation"
	sr.set_posting_time = 1
	sr.posting_date = at.date()
	# keep the microseconds: cut to the whole second, the reconciliation would land before stock moved earlier in that
	# same second, which the counted quantity already includes, and ERPNext would take those movements out again
	sr.posting_time = at.strftime("%H:%M:%S.%f")
	skipped = []
	for r in doc.items:
		if not cint(r.counted) or abs(flt(r.variance_qty)) <= core.QTY_EPS:
			continue
		if frappe.db.get_value("Item", r.item, "has_batch_no") or frappe.db.get_value("Item", r.item, "has_serial_no"):
			skipped.append(r.item_name or r.item)
			continue
		row = {"item_code": r.item, "warehouse": doc.warehouse, "qty": flt(r.counted_qty)}
		if flt(r.valuation_rate):
			row["valuation_rate"] = flt(r.valuation_rate)
		sr.append("items", row)
	if not sr.items:
		return None, skipped
	# count differences go to the company's Stock Adjustment account (ERPNext's standard account for them)
	sr.expense_account = frappe.get_cached_value("Company", o.company, "stock_adjustment_account")
	if not sr.expense_account:
		frappe.throw(_("Set the Stock Adjustment Account on company {0} first").format(o.company))
	sr.cost_center = o.cost_center or frappe.get_cached_value("Company", o.company, "cost_center")
	ref = sr.meta.has_field("rpos_stock_count")  # Stock Reconciliation has no remarks: install.ensure_erp_fields adds this
	if ref:
		sr.rpos_stock_count = doc.name
	sr.insert(ignore_permissions=True)
	sr.submit()
	if not ref:
		sr.add_comment("Comment", _("Stock count {0}").format(doc.name))
	return sr.name, skipped


@frappe.whitelist(methods=["POST"])
def decide_count(name, action, note=None):
	"""Approve (posts the Stock Reconciliation) or reject (nothing changes; count again) a submitted count."""
	staff = _staff(None, MANAGER)
	doc = _open_count(name, ("Pending Approval",))
	if action not in ("approve", "reject"):
		frappe.throw(_("Invalid action"))
	problem = core.approval_problem(staff.role_type, doc.abs_value, flt(_settings().get("count_approval_limit")),
									doc.submitted_by, staff.name)
	if problem:
		frappe.throw(_(problem))
	if action == "reject" and not (note or "").strip():
		frappe.throw(_("Say why the count is rejected"))
	o = _outlet(doc.outlet)
	doc.approved_by = staff.name
	doc.approved_on = now_datetime()
	doc.decision_note = (note or "").strip()[:1000] or None
	if action == "approve":
		sr, skipped = _as_system(_post_reconciliation, doc, o)
		doc.stock_reconciliation = sr
		msg = [_("Stock set to the counted quantities: Stock Reconciliation {0}").format(sr) if sr else _("No differences: nothing to post")]
		if skipped:
			msg.append(_("Not adjusted (batch or serial numbered, adjust them separately): {0}").format(", ".join(skipped)))
		doc.posting_note = ". ".join(msg)
		doc.status = "Approved"
	else:
		doc.status = "Rejected"
	doc.flags.ignore_permissions = True
	doc.save()
	if _log_type_ready("Stock Count"):
		_log("Stock Count", o.name, doc.submitted_by, staff.name, amount=doc.net_value, reason=doc.decision_note,
			 details=f"{doc.name} {doc.status}: shortage {doc.shortage_value}, excess {doc.excess_value}"
					 f"{', ' + doc.stock_reconciliation if doc.stock_reconciliation else ''}"[:500])
	return _count_dict(doc, staff)


@frappe.whitelist(methods=["POST"])
def cancel_count(name):
	staff = _staff(None, MANAGER)
	doc = _open_count(name, OPEN_COUNT)
	doc.status = "Cancelled"
	doc.flags.ignore_permissions = True
	doc.save()
	return _count_dict(doc, staff)


# =========================================================================== lots and expiry
def add_lot(o, item, qty, received_on, expiry_date=None, lot_no=None, source="Purchase", purchase=None, stock_entry=None):
	"""A lot for stock that came in. Without an expiry date the material's shelf life sets it (none = no expiry)."""
	if flt(qty) <= 0:
		return None
	m = frappe.db.get_value("RPOS Raw Material", item, ["item_name", "uom", "shelf_life_days"], as_dict=True) or frappe._dict()
	expiry = getdate(expiry_date) if expiry_date else core.default_expiry(getdate(received_on), m.shelf_life_days)
	if not expiry and not lot_no:
		return None
	return frappe.get_doc({
		"doctype": "RPOS Stock Lot", "outlet": o.name, "item": item,
		"item_name": m.item_name or frappe.db.get_value("Item", item, "item_name"), "uom": m.uom, "qty": flt(qty),
		"lot_no": (lot_no or "").strip()[:140] or None, "received_on": getdate(received_on), "expiry_date": expiry,
		"source": source, "purchase": purchase, "stock_entry": stock_entry,
	}).insert(ignore_permissions=True).name


def _lot_rows(o, include_ok=False):
	lots = frappe.get_all("RPOS Stock Lot", filters={"outlet": o.name, "closed": 0},
						  fields=["name", "item", "item_name", "lot_no", "qty", "uom", "received_on", "expiry_date", "source", "purchase"],
						  order_by="received_on asc", limit=20000)
	by_item = {}
	for lot in lots:
		by_item.setdefault(lot.item, []).append(lot)
	on_hand = {k: v[0] for k, v in _bins(o.warehouse, list(by_item)).items()} if o.warehouse else {}
	today = getdate(nowdate())
	warn = cint(_settings().get("expiry_warn_days") or 3)
	out, used_up = [], []
	for item, its in by_item.items():
		left = core.lots_remaining(its, on_hand.get(item, 0))
		for lot in its:
			lot.remaining = left.get(lot.name, 0)
			lot.on_hand = on_hand.get(item, 0)
			lot.state, lot.days_left = core.expiry_state(lot.expiry_date, today, warn)
			if lot.remaining <= core.QTY_EPS:
				used_up.append(lot.name)
			elif include_ok or lot.state in ("Expired", "Expiring"):
				out.append(lot)
	return out, used_up


@frappe.whitelist()
def lots(include_ok=0):
	"""Lots still in the store with their expiry state, soonest first. Lots that are used up are closed here."""
	_staff(None, KITCHEN)
	if not schema_ready():
		return {"ready": 0, "rows": []}
	o = _outlet()
	rows, used_up = _lot_rows(o, cint(include_ok))
	for name in used_up:
		frappe.db.set_value("RPOS Stock Lot", name, "closed", 1, update_modified=False)
	rows.sort(key=lambda r: (r.expiry_date is None, r.expiry_date or getdate("2999-12-31"), r.item_name or ""))
	return {"ready": 1, "rows": rows, "warn_days": cint(_settings().get("expiry_warn_days") or 3),
			"materials": [{"item": m.item, "item_name": m.item_name, "uom": m.uom} for m in _materials()]}


@frappe.whitelist(methods=["POST"])
def save_lot(item, qty, received_on=None, expiry_date=None, lot_no=None):
	"""Manager: a lot for stock already on the shelf (opening stock, a delivery received before lots were used)."""
	_staff(None, MANAGER)
	_need_schema()
	o = _outlet()
	if not frappe.db.exists("RPOS Raw Material", item):
		frappe.throw(_("{0} is not a raw material").format(item))
	name = add_lot(o, item, qty, received_on or nowdate(), expiry_date, lot_no, source="Manual")
	if not name:
		frappe.throw(_("Enter a quantity and an expiry date or lot number"))
	return name


@frappe.whitelist(methods=["POST"])
def write_off_lot(lot, qty=None, note=None):
	"""What is left of an expired (or spoiled) lot goes to wastage, and the lot is closed."""
	from restaurant_pos.ksa.posting import log_wastage

	_staff(None, MANAGER)
	o = _outlet()
	doc = frappe.get_doc("RPOS Stock Lot", lot)
	if doc.outlet != o.name or cint(doc.closed):
		frappe.throw(_("This lot is not open at this outlet"))
	rows, _used = _lot_rows(o, include_ok=True)
	left = next((r.remaining for r in rows if r.name == lot), 0)
	q = flt(qty) if qty not in (None, "") else left
	if q <= 0 or q > left + core.QTY_EPS:
		frappe.throw(_("Write off between 0 and {0}").format(left))
	state, _days = core.expiry_state(doc.expiry_date, getdate(nowdate()))
	reason = _("Expired") if state == "Expired" else _("Spoiled")
	res = log_wastage([{"item_code": doc.item, "qty": q}], reason,
					  f"Lot {doc.lot_no or doc.name}{' (expiry ' + str(doc.expiry_date) + ')' if doc.expiry_date else ''}{': ' + note if note else ''}")
	if q >= left - core.QTY_EPS:
		frappe.db.set_value("RPOS Stock Lot", lot, "closed", 1)
	return res


# =========================================================================== receiving quality check
def receiving_config(doc):
	"""For the receive screen: QC on or off and each line's material rules."""
	if not schema_ready():
		return None
	items = [it.item for it in doc.items]
	rules = {r.name: r for r in frappe.get_all("RPOS Raw Material", filters={"name": ["in", items or [""]]},
											   fields=["name", "shelf_life_days", "min_days_on_receipt", "qc_temp_check", "qc_max_temp"])}
	return {"on": cint(_settings().get("qc_on_receipt")),
			"items": {it.name: rules.get(it.item) or {} for it in doc.items}}


def check_line(doc, it, r, delivered, today=None):
	"""One purchase line of a delivery: -> (accepted qty, check dict or None). Throws when the line breaks a rule."""
	if not schema_ready():
		return delivered, None
	r = r or {}
	qc_on = cint(_settings().get("qc_on_receipt"))
	m = frappe.db.get_value("RPOS Raw Material", it.item, ["min_days_on_receipt", "qc_temp_check", "qc_max_temp"], as_dict=True) or frappe._dict()
	temp = r.get("temperature")
	res = core.qc_line(delivered, r.get("rejected_qty") or 0, r.get("reject_reason"),
					   temperature=None if temp in (None, "") else flt(temp), max_temp=m.qc_max_temp,
					   temp_check=bool(qc_on and cint(m.qc_temp_check)), expiry=r.get("expiry_date") or None,
					   today=today or getdate(nowdate()), min_days=cint(m.min_days_on_receipt) if qc_on else 0)
	if res["problems"]:
		frappe.throw(_("{0}: {1}").format(it.item_name or it.item, "; ".join(_(p) for p in res["problems"])), title=_("Quality check"))
	notable = qc_on or res["rejected"] or r.get("lot_no") or r.get("expiry_date") or temp not in (None, "")
	if not notable or delivered <= 0:
		return res["accepted"], None
	return res["accepted"], {
		"item": it.item, "item_name": it.item_name, "uom": it.uom, "delivered_qty": delivered, "accepted_qty": res["accepted"],
		"rejected_qty": res["rejected"], "rejected_value": flt(res["rejected"] * flt(it.rate), 2), "result": res["result"],
		"reject_reason": (r.get("reject_reason") or "").strip()[:140] or None,
		"temperature": None if temp in (None, "") else flt(temp), "packaging_ok": 0 if str(r.get("packaging_ok")) in ("0", "false", "False") else 1,
		"lot_no": (r.get("lot_no") or "").strip()[:140] or None, "expiry_date": r.get("expiry_date") or None,
		"note": (r.get("qc_note") or "").strip()[:500] or None,
	}


def record_receipt(doc, o, checks, accepted, staff):
	"""After a delivery: the checks, a lot for each accepted line with a lot number / expiry (or a shelf life), and an
	audit line for rejected goods. `checks` = {purchase row: check}; `accepted` = {purchase row: qty into stock}."""
	if not schema_ready():
		return
	today = getdate(nowdate())
	rejected = []
	for c in checks.values():
		frappe.get_doc(dict(c, doctype="RPOS Receiving Check", outlet=o.name, purchase=doc.name, supplier=doc.supplier,
							checked_by=staff.name)).insert(ignore_permissions=True)
		if flt(c["rejected_qty"]) > 0:
			rejected.append(f"{flt(c['rejected_qty']):g} x {c['item_name'] or c['item']} ({c['reject_reason']})")
	for it in doc.items:
		if flt(accepted.get(it.name)) > 0:
			c = checks.get(it.name) or {}
			add_lot(o, it.item, accepted[it.name], today, c.get("expiry_date"), c.get("lot_no"), "Purchase", purchase=doc.name)
	if rejected and _log_type_ready("Goods Rejected"):
		_log("Goods Rejected", o.name, staff.name, amount=sum(flt(c["rejected_value"]) for c in checks.values()),
			 details=f"{doc.name} ({doc.supplier}): " + ", ".join(rejected)[:450])


# =========================================================================== staff meals and complimentary
def _ensure_entry_type(name):
	if frappe.db.exists("Stock Entry Type", name):
		return name
	try:
		frappe.get_doc({"doctype": "Stock Entry Type", "purpose": "Material Issue"}).insert(ignore_permissions=True, set_name=name)
		return name
	except Exception:
		frappe.log_error(title=f"Restaurant POS: could not create the {name} stock entry type")
		return None


def _ensure_account(company, key):
	from restaurant_pos.ksa import coa

	name = coa.account(company, key, False)
	if not name:
		name = coa._create(company, coa.SPEC[key], [])
	if not name:
		frappe.throw(_("{0} has no expense account for {1}: an Admin adds it in Masters > Saudi setup").format(company, key))
	return name


@frappe.whitelist(methods=["POST"])
def issue_stock(purpose, items=None, dishes=None, note=None, for_whom=None):
	"""Stock out of the store that is not a sale: `purpose` Staff meal or Complimentary (Wastage has its own screen).
	`items` = [{item_code, qty}] raw materials; `dishes` = [{menu_item, qty}] taken out by their recipe."""
	from restaurant_pos.ksa.posting import _recipe, _wastage_entry

	staff = _staff(None, MANAGER)
	if purpose not in ("Staff meal", "Complimentary"):
		frappe.throw(_("Choose staff meal or complimentary"))
	o = _outlet()
	_warehouse(o)
	lines = [(r.get("item_code"), flt(r.get("qty"))) for r in _json(items, [])]
	dish_text = []
	for d in _json(dishes, []):
		code = frappe.db.get_value("RPOS Menu Item", d.get("menu_item"), "item")
		q = flt(d.get("qty"))
		if not code or q <= 0:
			continue
		rec = _recipe(code, q)
		if not rec:
			frappe.throw(_("{0} has no recipe: issue its raw materials instead").format(d.get("menu_item")))
		lines += rec
		dish_text.append(f"{q:g} x {d.get('menu_item')}")
	rows = core.merge_lines(lines)
	if not rows:
		frappe.throw(_("Enter at least one dish or material and quantity"))
	for code, _q in rows:
		if not frappe.db.get_value("Item", code, "is_stock_item"):
			frappe.throw(_("{0} is not a stock item").format(code))
	key, entry_type = core.ISSUE_PURPOSES[purpose]
	who = (for_whom or "").strip()[:140]
	remark = f"{purpose}{' for ' + who if who else ''}{': ' + ', '.join(dish_text) if dish_text else ''}{' - ' + note if note else ''}"

	def post():
		_ensure_account(o.company, key)
		return _wastage_entry(o, rows, remark, account_key=key, entry_type=_ensure_entry_type(entry_type))

	name = _as_system(post)
	value = flt(frappe.db.get_value("Stock Entry", name, "total_outgoing_value"))
	if _log_type_ready("Stock Issue"):
		_log("Stock Issue", o.name, staff.name, amount=value, reason=purpose, details=f"Stock Entry {name}: {remark}"[:500])
	return {"stock_entry": name, "value": value}


@frappe.whitelist()
def issue_list(limit=50):
	_staff(None, MANAGER)
	o = _outlet()
	types = [t for _k, t in core.ISSUE_PURPOSES.values() if t != "Wastage"]
	if not o.warehouse:
		return []
	return frappe.db.sql("""select se.name, se.posting_date, se.stock_entry_type purpose, se.remarks, se.total_outgoing_value value
		from `tabStock Entry` se where se.docstatus=1 and se.stock_entry_type in %(t)s and se.company=%(c)s and se.from_warehouse=%(w)s
		order by se.posting_date desc, se.creation desc limit %(n)s""", {"t": tuple(types), "c": o.company, "w": o.warehouse,
																		  "n": min(cint(limit) or 50, 500)}, as_dict=True)


def production_lot(o, item, qty, stock_entry):
	"""menu_rules.produce: a batch of a prepared item is a lot (expiry from its shelf life)."""
	if schema_ready():
		add_lot(o, item, qty, nowdate(), source="Production", stock_entry=stock_entry)

