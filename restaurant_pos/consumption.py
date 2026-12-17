"""Recipe ingredients leave the store on every sale.

When a bill is paid (api._settle, which also covers card / payment-link payments), one Stock Entry of type
"Recipe Consumption" (purpose Material Issue) takes the raw materials of every dish on the bill out of the outlet's
warehouse: each dish's default BOM (its recipe, see recipes.py) x the quantity billed. The value goes to the Cost of
Goods Sold account, so the stock-based food cost, the P&L and "Recipe vs actual usage" read real outflows.

Rules
* The payment never waits for, or fails because of, stock. The entry is posted inside a savepoint; if ERPNext refuses
  it (most often: not enough stock recorded and negative stock is not allowed) the bill stays paid, its
  `stock_status` becomes "Failed", the audit log gets a "Stock Not Deducted" line and an hourly job tries again for
  7 days (or a manager presses Retry). A retry posts on the day it runs.
* Dishes with no default BOM, and the service / packaging charge lines, use up nothing, except an item that is
  itself a stock item (bought ready-made, see purchasing.make_stock_item): that item leaves the store. A bill with nothing to post
  is marked "No recipe".
* When the outlet's Sales Invoice already moves stock (outlet "Update stock" on, and the dish Item is a stock item),
  that dish is skipped: ERPNext takes the dish itself out of stock, exploding its recipe as well would count twice.
* Refunds do NOT bring ingredients back: the food was cooked and served, so the ingredients really were used.
  A refunded dish that is thrown away is not wastage either; it was consumed by the sale it belonged to.
* Cancelling the Sales Invoice from the desk (the sale never happened) cancels the consumption entry too
  (api.on_sales_invoice_cancel -> on_invoice_cancel), and the bill shows "Cancelled".
* A dish voided after the kitchen got it is handled separately as Wastage (ksa.posting.void_wastage); a voided dish is
  never on a bill, so the two never count the same plate.
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, nowdate

CONSUMPTION_ENTRY_TYPE = "Recipe Consumption"
RETRY_DAYS = 7


def ensure_entry_type():
	"""Stock Entry Type for sales consumption (a normal record, no core change). Safe to run repeatedly."""
	if frappe.db.exists("Stock Entry Type", CONSUMPTION_ENTRY_TYPE):
		return CONSUMPTION_ENTRY_TYPE
	try:
		frappe.get_doc({"doctype": "Stock Entry Type", "purpose": "Material Issue"}).insert(
			ignore_permissions=True, set_name=CONSUMPTION_ENTRY_TYPE
		)
		return CONSUMPTION_ENTRY_TYPE
	except Exception:
		frappe.log_error(title="Restaurant POS: could not create the Recipe Consumption stock entry type")
		return None


def _enabled():
	from restaurant_pos.api import _settings

	return cint(_settings().get("consume_stock_on_sale"))


def ingredients(b, o):
	"""{raw material item code: stock qty} the dishes on bill `b` use, by their default recipe (BOM)."""
	from restaurant_pos.ksa import coa
	from restaurant_pos.ksa.posting import _recipe

	charge_codes = {c[0] for c in coa.CHARGE_ITEMS.values()}
	update_stock = cint(o.get("update_stock"))
	need = defaultdict(float)
	for it in b.items:
		code = it.item_code
		if not code or code in charge_codes or flt(it.qty) <= 0:
			continue
		if update_stock and frappe.get_cached_value("Item", code, "is_stock_item"):
			continue  # the Sales Invoice already takes this dish out of stock
		recipe = _recipe(code, flt(it.qty))
		if not recipe and frappe.get_cached_value("Item", code, "is_stock_item"):
			# bought ready-made and sold as it is (bottled water, laban, ...): the item itself leaves the store
			need[code] += flt(it.qty)
		for mat, qty in recipe:
			need[mat] += flt(qty)
	return {k: flt(v, 6) for k, v in need.items() if flt(v, 6) > 0}


def _entry(b, o, need):
	"""Insert and submit the Material Issue for `need`; runs as the system user (see api._as_system)."""
	from restaurant_pos.ksa import coa

	se = frappe.new_doc("Stock Entry")
	se.stock_entry_type = ensure_entry_type() or "Material Issue"
	se.purpose = "Material Issue"
	se.company = o.company
	se.from_warehouse = o.warehouse
	se.posting_date = nowdate()
	se.remarks = _("Recipe consumption for Restaurant Bill {0} / Order {1}").format(b.name, b.order)[:1000]
	expense = coa.account(o.company, "cogs", False)
	cost_center = o.cost_center or frappe.get_cached_value("Company", o.company, "cost_center")
	for code, qty in sorted(need.items()):
		row = {"item_code": code, "qty": qty, "s_warehouse": o.warehouse, "cost_center": cost_center,
			   "uom": frappe.get_cached_value("Item", code, "stock_uom"), "conversion_factor": 1}
		if expense:
			row["expense_account"] = expense
		se.append("items", row)
	se.insert(ignore_permissions=True)
	se.submit()
	return se.name


def _set(bill, **values):
	frappe.db.set_value("RPOS Bill", bill, values, update_modified=False)


def consume_bill(bill):
	"""Post the ingredients of a paid bill. Returns the bill's new stock_status (None = nothing to do).

	Never raises: a failure is recorded on the bill and in the audit log, and the caller's transaction is untouched."""
	from restaurant_pos.api import _as_system, _log, _outlet

	b = frappe.get_doc("RPOS Bill", bill) if isinstance(bill, str) else bill
	if b.status not in ("Paid", "Refunded") or b.get("consumption_entry") or not _enabled():
		return None
	o = _outlet(b.outlet)
	if not o.warehouse:
		return None
	need = ingredients(b, o)
	if not need:
		_set(b.name, stock_status="No recipe")
		return "No recipe"
	messages = list(getattr(frappe.local, "message_log", None) or [])
	frappe.db.savepoint("rpos_consumption")
	try:
		name = _as_system(_entry, b, o, need)
	except Exception as e:
		frappe.db.rollback(save_point="rpos_consumption")
		frappe.local.message_log = messages  # the cashier must not see a stock error on a paid bill
		reason = frappe.utils.strip_html(str(e))[:140] or _("Stock Entry not posted")
		_set(b.name, stock_status="Failed")
		try:
			_log("Stock Not Deducted", b.outlet, b.get("settled_by"), order=b.order, bill=b.name, reason=reason,
				 details=", ".join(f"{q:g} x {c}" for c, q in sorted(need.items()))[:500])
		except Exception:
			pass
		frappe.log_error(title=f"Restaurant POS: ingredients of {b.name} not taken out of stock")
		return "Failed"
	_set(b.name, stock_status="Posted", consumption_entry=name)
	return "Posted"


def _schema_ready():
	"""False on a site whose RPOS Bill has not been migrated yet (the code can be deployed before bench migrate)."""
	return frappe.get_meta("RPOS Bill").has_field("consumption_entry")


def on_bill_paid(b):
	"""Hook from api._settle once the bill is saved as Paid."""
	if not _schema_ready():
		return None
	try:
		return consume_bill(b)
	except Exception:
		# consume_bill already guards the posting; this only protects the payment from a bug in the guard itself
		frappe.log_error(title=f"Restaurant POS: stock consumption hook failed for {b.name}")
		return None


def on_invoice_cancel(si_name):
	"""The Sales Invoice was cancelled from the desk: the sale did not happen, so neither did the consumption."""
	from restaurant_pos.api import _as_system

	if not _schema_ready():
		return
	for r in frappe.get_all("RPOS Bill", filters={"sales_invoice": si_name, "consumption_entry": ["is", "set"]},
							fields=["name", "consumption_entry"]):
		if frappe.db.get_value("Stock Entry", r.consumption_entry, "docstatus") == 1:
			_as_system(lambda n: frappe.get_doc("Stock Entry", n).cancel(), r.consumption_entry)
		_set(r.name, stock_status="Cancelled")


def _failed(outlet=None, days=RETRY_DAYS):
	filters = {"stock_status": "Failed", "status": ["in", ["Paid", "Refunded"]], "posting_date": [">=", add_days(nowdate(), -days)]}
	if outlet:
		filters["outlet"] = outlet
	return frappe.get_all("RPOS Bill", filters=filters, pluck="name", order_by="posting_date asc, creation asc")


@frappe.whitelist(methods=["POST"])
def retry(bill=None):
	"""Manager: post the ingredients of one bill, or of every bill of this outlet whose stock failed (last 7 days)."""
	from restaurant_pos.api import MANAGER, _outlet, _staff

	_staff(None, MANAGER)
	o = _outlet()
	names = [bill] if bill else _failed(o.name)
	done = {"Posted": 0, "Failed": 0, "No recipe": 0}
	for name in names:
		if frappe.db.get_value("RPOS Bill", name, "outlet") != o.name:
			frappe.throw(_("Bill {0} is not from this outlet").format(name))
		res = consume_bill(name)
		if res in done:
			done[res] += 1
	return done


@frappe.whitelist()
def status():
	"""Manager: bills whose ingredients are not out of stock yet, with the reason from the audit log."""
	from restaurant_pos.api import MANAGER, _outlet, _staff

	_staff(None, MANAGER)
	o = _outlet()
	rows = frappe.db.sql("""select b.name, b.posting_date, b.table_name, b.payable_amount,
		(select l.reason from `tabRPOS Audit Log` l where l.bill=b.name and l.log_type='Stock Not Deducted'
		 order by l.creation desc limit 1) reason
		from `tabRPOS Bill` b where b.outlet=%s and b.stock_status='Failed' and b.status in ('Paid', 'Refunded')
		order by b.posting_date desc, b.creation desc limit 200""", o.name, as_dict=True)
	today = frappe.db.sql("""select count(*) n, coalesce(sum(se.total_outgoing_value), 0) value from `tabRPOS Bill` b
		join `tabStock Entry` se on se.name=b.consumption_entry and se.docstatus=1
		where b.outlet=%s and b.posting_date=%s""", (o.name, nowdate()), as_dict=True)[0]
	return {"enabled": _enabled(), "warehouse": o.warehouse, "failed": rows, "today_bills": today.n, "today_value": flt(today.value)}


def retry_failed_all():
	"""Hourly: try again for every outlet's bills whose ingredients could not be taken out of stock."""
	if not _enabled():
		return
	for name in _failed():
		try:
			consume_bill(name)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Restaurant POS: stock retry failed for {name}")
