"""Automatic accounting for what happens in the restaurant, beyond the bill itself.

	Bill paid             Sales Invoice (+ Payment Entry per payment, tip Journal Entry)        api._settle
	Refund / void after   Credit note (Sales Invoice, is_return) + Payment Entry paying back     refund_bill
	payment
	Void after kitchen    Stock Entry "Wastage": recipe ingredients to Food Wastage              void_wastage
	Wastage               Stock Entry "Wastage": spoiled stock to Food Wastage                   log_wastage
	Purchase received     Purchase Receipt (stock) + Purchase Invoice (payable, input VAT)       purchase_invoice
	Supplier paid         Payment Entry against the oldest open purchase invoices                pay_supplier
	Platform payout       Journal Entry: bank + commission + VAT on commission / platform        settle_platform
	Month end             Journal Entries: GOSI and end-of-service accruals                      accrue_payroll
	VAT period closed     Journal Entry: output and input VAT into "VAT Payable to ZATCA"        close_vat
	Year end              Journal Entry: Zakat expense / Zakat payable                           provide_zakat

Discounts are part of the Sales Invoice (Sales Discounts account, see ksa.coa); a void before payment changes the
order only, so there is nothing to post.

All postings run as the system user after the POS role was checked (api._as_system), like the bill itself.
"""


import frappe
from frappe import _
from frappe.utils import add_months, cint, date_diff, flt, get_first_day, get_last_day, getdate, nowdate

from restaurant_pos.api import (
	ADMIN,
	CASHIER,
	MANAGER,
	_as_system,
	_json,
	_log,
	_outlet,
	_settings,
	_staff,
	_verify_manager,
)
from restaurant_pos.ksa import coa


def _je(company, rows, remark, posting_date=None, cheque_no=None, voucher_type="Journal Entry"):
	"""Insert and submit a balanced Journal Entry; rows with a zero amount are dropped."""
	rows = [r for r in rows if flt(r.get("debit_in_account_currency")) or flt(r.get("credit_in_account_currency"))]
	if not rows:
		return None
	day = posting_date or nowdate()
	je = frappe.get_doc({
		"doctype": "Journal Entry", "voucher_type": voucher_type, "company": company, "posting_date": day,
		"user_remark": remark, "cheque_no": cheque_no, "cheque_date": day if cheque_no else None, "accounts": rows,
	})
	je.insert(ignore_permissions=True)
	je.submit()
	return je.name


def _marked(company, mark):
	return frappe.db.get_value("Journal Entry", {"company": company, "docstatus": 1, "user_remark": ["like", f"{mark}%"]}, "name")


def _mode_account(mode, company):
	from restaurant_pos.api import mode_account

	return mode_account(mode, company)


# =========================================================================== refunds (credit notes)
def _returned_qty(si_name):
	"""Quantity already returned per original Sales Invoice Item."""
	rows = frappe.db.sql("""select ri.sales_invoice_item, sum(-ri.qty) qty from `tabSales Invoice Item` ri
		join `tabSales Invoice` r on r.name=ri.parent where r.return_against=%s and r.docstatus=1 and r.is_return=1
		group by ri.sales_invoice_item""", si_name, as_dict=True)
	return {r.sales_invoice_item: flt(r.qty) for r in rows}


@frappe.whitelist()
def refund_info(token, bill):
	"""What can still be refunded on a paid bill, for the refund dialog."""
	_staff(token, CASHIER)
	b = frappe.get_doc("RPOS Bill", bill)
	if b.status not in ("Paid", "Refunded") or not b.sales_invoice:
		frappe.throw(_("Only paid bills can be refunded"))
	si = frappe.get_doc("Sales Invoice", b.sales_invoice)
	done = _returned_qty(si.name)
	lines = []
	for r in si.items:
		left = flt(r.qty) - done.get(r.name, 0)
		lines.append({"row": r.name, "item_name": r.item_name, "qty": flt(r.qty), "left": left,
					  "rate": flt(r.rate), "charge": int(r.item_code in {c[0] for c in coa.CHARGE_ITEMS.values()})})
	modes = [p.mode_of_payment for p in b.payments if not p.is_credit]
	gw = _gateway_payment(b)  # paid through Moyasar: that method refunds to the guest's card
	return {"bill": b.name, "invoice": si.name, "lines": lines, "refunded": flt(b.get("refunded_amount")),
			"paid": flt(b.payable_amount), "modes": list(dict.fromkeys(modes)), "on_credit": not modes,
			"outlet_modes": [m.mode_of_payment for m in _outlet(b.outlet).payment_modes if not m.is_credit]
			+ ([gw.mode] if gw else []), "gateway_mode": gw.mode if gw else None}


@frappe.whitelist(methods=["POST"])
def refund_bill(token, bill, reason, rows=None, mode_of_payment=None, manager_pin=None):
	"""Refund a paid bill, fully or some of its lines, with a credit note (ZATCA: invoice type 381).

	`rows` = [{row: Sales Invoice Item name, qty}]; empty = everything not refunded yet. The money goes back by
	`mode_of_payment` (default: how the bill was paid). A bill paid on credit only gets its balance reduced."""
	staff = _staff(token, CASHIER)
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("A reason is required"))
	approver = _verify_manager(manager_pin, staff)
	b = frappe.get_doc("RPOS Bill", bill, for_update=True)
	if b.status != "Paid" or not b.sales_invoice:
		frappe.throw(_("Bill {0} is {1}; only paid bills can be refunded").format(b.name, b.status))
	o = _outlet(b.outlet)
	wanted = {r["row"]: flt(r["qty"]) for r in _json(rows, []) if flt(r.get("qty")) > 0} or None
	paid_modes = [p.mode_of_payment for p in b.payments if not p.is_credit]
	mode = mode_of_payment or (paid_modes[0] if paid_modes else None)
	gateway = _gateway_payment(b)
	if mode and mode not in {m.mode_of_payment for m in o.payment_modes} and not (gateway and mode == gateway.mode):
		frappe.throw(_("Mode of Payment {0} is not enabled for this outlet").format(mode))

	ret = _as_system(_credit_note, b, wanted, reason)
	amount = abs(flt(ret.rounded_total or ret.grand_total))
	# part of the bill was paid with loyalty points: ERPNext gives those points back with the credit note, so
	# that part is not paid out again in money (it reverses the points expense instead)
	points_back = _as_system(_loyalty_back, b, ret)
	pe = None
	if mode and frappe.db.get_value("Sales Invoice", ret.name, "outstanding_amount") < 0:
		pe = _as_system(_refund_payment, ret, mode, b)
	if pe and gateway and mode == gateway.mode:
		# paid by card through Moyasar: the money goes back to the card. Done last, so a refusal by Moyasar
		# rolls back the credit note and Payment Entry above (nothing is posted for a refund that did not happen).
		_gateway_refund(gateway, flt(frappe.db.get_value("Payment Entry", pe, "paid_amount")), ret.name)
	b.append("refunds", {"credit_note": ret.name, "posting_date": ret.posting_date, "amount": amount,
						 "mode_of_payment": mode if pe else None, "payment_entry": pe, "reason": reason[:500],
						 "lines": ", ".join(f"{abs(flt(r.qty)):g} x {r.item_name}" for r in ret.items)[:500],
						 "refunded_by": staff.name, "approved_by": approver})
	b.refunded_amount = flt(flt(b.refunded_amount) + amount, 2)
	si_name = b.sales_invoice
	done = _returned_qty(si_name)
	if all(flt(r.qty) <= done.get(r.name, 0) for r in frappe.get_doc("Sales Invoice", si_name).items):
		b.status = "Refunded"
	b.save(ignore_permissions=True)
	_log("Bill Refund", o.name, staff.name, approver, order=b.order, bill=b.name, amount=amount, reason=reason[:140],
		 details=f"Credit note {ret.name}" + (f", paid back {mode} ({pe})" if pe else "")
		 + (f", {points_back:g} back as loyalty points" if points_back else ""))
	from restaurant_pos.api import get_bill

	return get_bill(b.name)


LOYALTY_BACK_MARK = "Loyalty points returned: Restaurant Bill"


def _loyalty_back(b, ret):
	"""The bill was partly paid with loyalty points (Sales Invoice loyalty_amount). ERPNext restores every
	redeemed point on the first return (it deletes the redemption entry), so the first refunds give that value
	back as points, not money: Dr the customer against the credit note, Cr the loyalty redemption account.
	Returns the amount, 0 when the bill used no points."""
	si = frappe.db.get_value("Sales Invoice", b.sales_invoice, ["loyalty_amount", "loyalty_redemption_account",
							 "loyalty_redemption_cost_center", "cost_center"], as_dict=True)
	if not si or flt(si.loyalty_amount) <= 0 or not si.loyalty_redemption_account:
		return 0
	mark = f"{LOYALTY_BACK_MARK} {b.name}"
	done = flt(frappe.db.sql("""select coalesce(sum(total_debit), 0) from `tabJournal Entry`
		where docstatus=1 and user_remark like %s""", (mark + "%",))[0][0])
	open_amount = -flt(frappe.db.get_value("Sales Invoice", ret.name, "outstanding_amount"))
	back = flt(min(flt(si.loyalty_amount) - done, open_amount), 2)
	if back <= 0:
		return 0
	cost_center = si.loyalty_redemption_cost_center or si.cost_center or frappe.get_cached_value("Company", ret.company, "cost_center")
	_je(ret.company, [
		{"account": ret.debit_to, "party_type": "Customer", "party": ret.customer, "debit_in_account_currency": back,
		 "reference_type": "Sales Invoice", "reference_name": ret.name, "cost_center": cost_center},
		{"account": si.loyalty_redemption_account, "credit_in_account_currency": back, "cost_center": cost_center},
	], f"{mark} / {ret.name}", posting_date=ret.posting_date, cheque_no=b.name)
	return back


def _gateway_payment(b):
	"""The settled Moyasar card payment of a bill (with the bill's payment method it was posted with), or None."""
	if not frappe.db.table_exists("Moyasar Payment"):
		return None
	row = frappe.db.get_value("Moyasar Payment", {"reference_doctype": "RPOS Bill", "reference_name": b.name,
												  "payment_entry": ["is", "set"], "status": ["in", ["Paid", "Captured"]]},
							  ["name", "payment_entry"], as_dict=True)
	if not row:
		return None
	row.mode = next((p.mode_of_payment for p in b.payments if p.payment_entry == row.payment_entry), None)
	return row if row.mode else None


def _gateway_refund(gateway, amount, credit_note):
	"""Refund `amount` to the guest's card at Moyasar (manager approval was checked by refund_bill)."""
	from restaurant_pos.moyasar import api as moyasar

	try:
		moyasar.gateway_refund(gateway.name, amount)
	except frappe.ValidationError as e:
		frappe.clear_messages()
		frappe.throw(_("{0}. Nothing was refunded. Try again, or refund by another payment method (for example cash).").format(
			str(e).strip().rstrip(".")), title=_("Card refund failed"))
	# the credit note and refund Payment Entry are posted here, so nothing is left to reverse by hand
	frappe.db.set_value("Moyasar Payment", gateway.name, {
		"needs_attention": 0,
		"error_message": _("Refunded {0} from the POS with credit note {1}.").format(amount, credit_note)[:500]})


def _credit_note(b, wanted, reason):
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

	src = frappe.get_doc("Sales Invoice", b.sales_invoice)
	done = _returned_qty(src.name)
	ret = make_sales_return(src.name)
	keep = []
	for r in ret.items:
		left = flt(frappe.db.get_value("Sales Invoice Item", r.sales_invoice_item, "qty")) - done.get(r.sales_invoice_item, 0)
		qty = left if wanted is None else min(left, wanted.get(r.sales_invoice_item, 0))
		if qty > 0:
			r.qty = -qty
			r.stock_qty = -qty * flt(r.conversion_factor or 1)
			keep.append(r)
	if not keep:
		frappe.throw(_("Nothing left to refund on this bill"))
	partial = len(keep) != len(src.items) or any(abs(flt(r.qty)) != flt(frappe.db.get_value("Sales Invoice Item", r.sales_invoice_item, "qty"))
													for r in keep)
	ret.set("items", keep)
	if partial and flt(src.discount_amount):
		# the bill's discount, as the percentage ERPNext applied it with (on the net total before discount, or the
		# grand total), so a partial refund gives back the discounted price
		base = (flt(src.net_total) if src.apply_discount_on == "Net Total" else flt(src.grand_total)) + flt(src.discount_amount)
		ret.discount_amount = 0
		ret.additional_discount_percentage = flt(src.additional_discount_percentage) or (
			flt(src.discount_amount) / base * 100 if base else 0)
	completes = all(flt(r.qty) <= done.get(r.name, 0) + sum(-flt(k.qty) for k in keep if k.sales_invoice_item == r.name)
					for r in src.items)
	if partial and completes and flt(src.discount_amount):
		# the last refund of a bill gives back exactly the discount still unreturned, so the refunds add up to the
		# bill to the halala (percentages on each part would round differently)
		prev = frappe.db.sql("""select coalesce(sum(discount_amount),0) from `tabSales Invoice` where return_against=%s
			and docstatus=1 and is_return=1""", src.name)[0][0]
		ret.additional_discount_percentage = 0
		ret.discount_amount = -(flt(src.discount_amount) + flt(prev))
	ret.posting_date = nowdate()
	ret.set_posting_time = 1
	ret.remarks = _("Refund of Restaurant Bill {0}: {1}").format(b.name, reason)[:1000]
	if ret.meta.has_field("custom_return_reason"):
		ret.custom_return_reason = reason[:140]
	# paid bills: the credit note carries its own (negative) balance, paid back below;
	# bills on credit: it lowers what the customer still owes on the original invoice
	if ret.meta.has_field("update_outstanding_for_self"):
		ret.update_outstanding_for_self = 0 if flt(src.outstanding_amount) > 0 else 1
	ret.calculate_taxes_and_totals()
	if partial and completes and flt(src.discount_amount):
		# VAT-inclusive lines round their net amounts one by one; the last halalas go into the discount
		prev_total = frappe.db.sql("""select coalesce(sum(grand_total),0) from `tabSales Invoice` where return_against=%s
			and docstatus=1 and is_return=1""", src.name)[0][0]
		diff = flt(abs(flt(ret.grand_total)) - (flt(src.grand_total) + flt(prev_total)), 2)
		if diff and abs(diff) <= 0.05:
			ret.discount_amount = flt(ret.discount_amount) - diff
			ret.calculate_taxes_and_totals()
	ret.insert(ignore_permissions=True)
	ret.submit()
	return ret


def _refund_payment(ret, mode, b):
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	pe = get_payment_entry("Sales Invoice", ret.name)
	account = _mode_account(mode, ret.company)
	pe.mode_of_payment = mode
	pe.paid_from = account
	pe.paid_from_account_currency = frappe.get_cached_value("Account", account, "account_currency")
	pe.reference_no = b.name
	pe.reference_date = ret.posting_date
	pe.custom_remarks = 1  # keep our text: ERPNext writes its own over it otherwise
	pe.remarks = _("Refund of Restaurant Bill {0} - {1}").format(b.name, mode)
	pe.insert(ignore_permissions=True)
	pe.submit()
	return pe.name


# =========================================================================== wastage
def _wastage_entry(o, rows, remark, account_key="wastage", entry_type=None):
	"""Stock Entry of type Wastage: the items leave the outlet's warehouse into the Food Wastage expense.
	inventory.issue_stock uses it for staff meals and complimentary food with their own expense and entry type."""
	from restaurant_pos.insights import WASTE_ENTRY_TYPE

	if not o.warehouse:
		frappe.throw(_("Set a warehouse on the outlet to record wastage"))
	expense = coa.account(o.company, account_key)
	entry_type = entry_type or WASTE_ENTRY_TYPE
	se = frappe.new_doc("Stock Entry")
	se.stock_entry_type = entry_type if frappe.db.exists("Stock Entry Type", entry_type) else "Material Issue"
	se.purpose = "Material Issue"
	se.company = o.company
	se.from_warehouse = o.warehouse
	se.remarks = remark[:1000]
	for item_code, qty in rows:
		if flt(qty) <= 0:
			continue
		se.append("items", {"item_code": item_code, "qty": flt(qty), "s_warehouse": o.warehouse,
							"expense_account": expense, "cost_center": o.cost_center or frappe.get_cached_value("Company", o.company, "cost_center"),
							"uom": frappe.db.get_value("Item", item_code, "stock_uom"), "conversion_factor": 1})
	if not se.items:
		return None
	se.insert(ignore_permissions=True)
	se.submit()
	return se.name


@frappe.whitelist(methods=["POST"])
def log_wastage(items, reason, note=None):
	"""Spoiled, expired or dropped stock. `items` = [{item_code, qty}] (raw materials of the outlet's warehouse)."""
	staff = _staff(None, MANAGER)
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Choose a reason"))
	o = _outlet()
	rows = [(r.get("item_code"), flt(r.get("qty"))) for r in _json(items, []) if r.get("item_code") and flt(r.get("qty")) > 0]
	if not rows:
		frappe.throw(_("Enter at least one item and quantity"))
	for code, _q in rows:
		if not frappe.db.get_value("Item", code, "is_stock_item"):
			frappe.throw(_("{0} is not a stock item").format(code))
	remark = f"Wastage ({reason}){': ' + note if note else ''}"
	name = _as_system(_wastage_entry, o, rows, remark)
	value = flt(frappe.db.get_value("Stock Entry", name, "total_outgoing_value"))
	_log("Wastage", o.name, staff.name, amount=value, reason=reason[:140], details=f"Stock Entry {name}: " + ", ".join(f"{q:g} x {c}" for c, q in rows)[:400])
	return {"stock_entry": name, "value": value}


@frappe.whitelist()
def wastage_list(limit=50):
	_staff(None, MANAGER)
	from restaurant_pos.insights import WASTE_ENTRY_TYPE

	o = _outlet()
	return frappe.db.sql("""select se.name, se.posting_date, se.remarks, se.total_outgoing_value value,
		group_concat(concat(trim(trailing '.000000000' from cast(sed.qty as char)), ' x ', sed.item_name) separator ', ') items
		from `tabStock Entry` se join `tabStock Entry Detail` sed on sed.parent=se.name
		where se.docstatus=1 and se.stock_entry_type=%s and se.company=%s and sed.s_warehouse=%s
		group by se.name order by se.posting_date desc, se.creation desc limit %s""",
		(WASTE_ENTRY_TYPE, o.company, o.warehouse, cint(limit)), as_dict=True)


def _recipe(item_code, qty):
	"""Raw materials (item, qty) the default recipe (BOM) of a dish uses for `qty` portions."""
	bom = frappe.db.get_value("BOM", {"item": item_code, "is_active": 1, "is_default": 1, "docstatus": 1}, ["name", "quantity"], as_dict=True)
	if not bom:
		# a combo / meal deal without a recipe of its own uses the recipes of its dishes (menu_rules)
		from restaurant_pos import menu_rules

		return menu_rules.combo_recipe(item_code, qty, _recipe)
	rows = frappe.get_all("BOM Item", filters={"parent": bom.name, "parenttype": "BOM"}, fields=["item_code", "stock_qty"])
	per = flt(qty) / (flt(bom.quantity) or 1)
	return [(r.item_code, flt(r.stock_qty) * per) for r in rows if frappe.db.get_value("Item", r.item_code, "is_stock_item")]


def void_wastage(o, item_code, qty, order, reason):
	"""A dish voided after the kitchen got it: its recipe was cooked, so the ingredients are wasted.

	Never blocks the void: with no recipe or not enough stock recorded, nothing is posted (the Waste report still
	counts the dish from the order)."""
	if not cint(_settings().get("void_wastage_entry")) or not o.warehouse:
		return None
	rows = _recipe(item_code, qty)
	if not rows:
		return None
	frappe.db.savepoint("rpos_void_wastage")
	try:
		return _as_system(_wastage_entry, o, rows, f"Wastage (void after kitchen) {qty:g} x {item_code}, order {order}: {reason}")
	except Exception:
		frappe.db.rollback(save_point="rpos_void_wastage")
		frappe.clear_messages()
		frappe.log_error(title=f"Restaurant POS: wastage for voided {item_code} not posted")
		return None


# =========================================================================== purchases
def purchase_invoice(doc, o):
	"""Purchase Invoice from the Purchase Receipt of a received POS purchase: supplier payable + input VAT."""
	from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice

	if not doc.get("supplier_invoice_no") or not doc.get("supplier_invoice_date"):
		frappe.throw(_("Enter the supplier's invoice number and date"))
	pi = make_purchase_invoice(doc.purchase_receipt)
	pi.bill_no = doc.supplier_invoice_no
	pi.bill_date = getdate(doc.supplier_invoice_date)
	pi.posting_date = nowdate()
	pi.set_posting_time = 1
	pi.remarks = _("Restaurant POS purchase {0}").format(doc.name)
	pi.disable_rounded_total = 1  # owe the supplier what their invoice says, to the halala (as sales invoices do)
	pi.insert(ignore_permissions=True)
	pi.submit()
	return pi.name


def purchase_taxes(pr, o, rate):
	"""Input VAT on a purchase receipt (copied to its invoice): category Total, so it is not part of stock value."""
	if not flt(rate):
		return
	template = coa.purchase_template(o.company)
	account = coa.account(o.company, "input_vat", False)
	if not account:
		return
	pr.taxes_and_charges = template
	pr.set("taxes", [])
	pr.append("taxes", {"charge_type": "On Net Total", "account_head": account, "rate": flt(rate), "category": "Total",
						"add_deduct_tax": "Add", "description": f"Input VAT {flt(rate):g}%",
						"cost_center": o.cost_center or frappe.get_cached_value("Company", o.company, "cost_center")})


@frappe.whitelist()
def supplier_dues(supplier=None):
	"""Open purchase invoices per supplier (for Pay supplier)."""
	_staff(None, ADMIN)
	o = _outlet()
	cond = "and supplier=%(supplier)s" if supplier else ""
	return frappe.db.sql(f"""select supplier, supplier_name, count(*) invoices, sum(outstanding_amount) due, min(due_date) oldest
		from `tabPurchase Invoice` where docstatus=1 and company=%(company)s and outstanding_amount > 0 {cond}
		group by supplier, supplier_name order by due desc""", {"company": o.company, "supplier": supplier}, as_dict=True)


@frappe.whitelist(methods=["POST"])
def pay_supplier(supplier, amount, mode_of_payment, reference=None, posting_date=None):
	"""Pay a supplier: one Payment Entry, allocated to the oldest open purchase invoices first."""
	staff = _staff(None, ADMIN)
	o = _outlet()
	amount = flt(amount, 2)
	if amount <= 0:
		frappe.throw(_("Enter the amount paid"))
	name = _as_system(_pay_supplier, o, supplier, amount, mode_of_payment, reference, posting_date or nowdate())
	_log("Accounting", o.name, staff.name, amount=amount, details=f"Paid supplier {supplier}: {name}")
	return name


def _pay_supplier(o, supplier, amount, mode, reference, day):
	from erpnext.accounts.party import get_party_account

	paid_from = _mode_account(mode, o.company)
	paid_to = get_party_account("Supplier", supplier, o.company)
	pe = frappe.get_doc({
		"doctype": "Payment Entry", "payment_type": "Pay", "company": o.company, "posting_date": day,
		"mode_of_payment": mode, "party_type": "Supplier", "party": supplier, "paid_from": paid_from, "paid_to": paid_to,
		"paid_amount": amount, "received_amount": amount, "source_exchange_rate": 1, "target_exchange_rate": 1,
		"reference_no": reference or supplier, "reference_date": day,
	})
	left = amount
	for inv in frappe.get_all("Purchase Invoice", filters={"company": o.company, "supplier": supplier, "docstatus": 1,
														   "outstanding_amount": [">", 0]},
							  fields=["name", "grand_total", "outstanding_amount"], order_by="posting_date asc, creation asc"):
		if left <= 0:
			break
		cut = min(left, flt(inv.outstanding_amount))
		pe.append("references", {"reference_doctype": "Purchase Invoice", "reference_name": inv.name,
								 "total_amount": inv.grand_total, "outstanding_amount": inv.outstanding_amount, "allocated_amount": cut})
		left = flt(left - cut, 2)
	paid = ", ".join(r.reference_name for r in pe.references)
	pe.custom_remarks = 1  # keep our text: ERPNext writes its own over it otherwise
	pe.remarks = (_("Supplier payment from Restaurant POS") + (f": {paid}" if paid else ""))[:500]
	pe.setup_party_account_field()
	pe.set_missing_values()
	pe.insert(ignore_permissions=True)
	pe.submit()
	return pe.name


# =========================================================================== delivery platforms
@frappe.whitelist()
def platform_dues():
	"""What each delivery platform owes (receivable balance), for the platform settlement screen."""
	_staff(None, ADMIN)
	o = _outlet()
	rows = []
	for p in frappe.get_all("RPOS Delivery Platform", filters={"parent": o.name, "parenttype": "RPOS Outlet"},
							fields=["customer", "commission_percent"]):
		if not p.customer:
			continue
		due = frappe.db.sql("""select coalesce(sum(debit-credit),0) from `tabGL Entry` where company=%s and party_type='Customer'
			and party=%s and is_cancelled=0""", (o.company, p.customer))[0][0]
		rows.append({"customer": p.customer, "name": frappe.db.get_value("Customer", p.customer, "customer_name"),
					 "commission_percent": flt(p.commission_percent), "due": flt(due)})
	return rows


@frappe.whitelist(methods=["POST"])
def settle_platform(customer, received, commission, mode_of_payment, vat_on_commission=1, reference=None, posting_date=None):
	"""A platform payout (Jahez, HungerStation, Keeta, ...): the money received, the commission it kept and the 15%
	VAT it charged on that commission (input VAT, claimable) together clear what the platform owed."""
	staff = _staff(None, ADMIN)
	o = _outlet()
	received, commission = flt(received, 2), flt(commission, 2)
	if received < 0 or commission < 0 or not (received or commission):
		frappe.throw(_("Enter the amount received and the commission"))
	vat = flt(commission * coa.VAT_RATE / 100, 2) if cint(vat_on_commission) else 0
	from erpnext.accounts.party import get_party_account

	receivable = get_party_account("Customer", customer, o.company)
	cc = o.cost_center or frappe.get_cached_value("Company", o.company, "cost_center")
	rows = [
		{"account": _mode_account(mode_of_payment, o.company), "debit_in_account_currency": received, "cost_center": cc},
		{"account": coa.account(o.company, "commission"), "debit_in_account_currency": commission, "cost_center": cc},
		{"account": coa.account(o.company, "input_vat"), "debit_in_account_currency": vat, "cost_center": cc},
		{"account": receivable, "party_type": "Customer", "party": customer, "credit_in_account_currency": flt(received + commission + vat, 2),
		 "cost_center": cc},
	]
	name = _as_system(_je, o.company, rows, _("Delivery platform settlement {0}").format(customer), posting_date, reference or customer)
	_log("Accounting", o.name, staff.name, amount=received, details=f"Platform settlement {customer}: {name}")
	return name


# =========================================================================== month end
def _service_years(staff):
	start = None
	if staff.employee:
		start = frappe.db.get_value("Employee", staff.employee, "date_of_joining")
	start = getdate(start or staff.creation)
	return date_diff(nowdate(), start) / 365.25


def payroll_lines(company, month_start):
	"""GOSI (employer share) and end-of-service accrual per staff member for one month (Saudi Labor Law art. 84:
	half a month's wage per year for the first five years, a full month's wage per year after that)."""
	s = _settings()
	outlets = frappe.get_all("RPOS Outlet", filters={"company": company}, pluck="name")
	staff = frappe.get_all("RPOS Staff", filters={"enabled": 1, "outlet": ["in", outlets or [""]]},
						   fields=["name", "staff_name", "is_saudi", "monthly_wage", "gosi_wage", "employee", "creation"])
	out = []
	for st in staff:
		wage = flt(st.monthly_wage)
		if wage <= 0:
			continue
		gosi_base = flt(st.gosi_wage) or wage
		gosi = flt(gosi_base * flt(s.gosi_saudi_percent if st.is_saudi else s.gosi_expat_percent) / 100, 2)
		years = _service_years(st)
		eosb = flt(wage / 24 if years < 5 else wage / 12, 2)
		out.append({"staff": st.name, "name": st.staff_name, "wage": wage, "gosi": gosi, "eosb": eosb, "years": round(years, 1)})
	return out


@frappe.whitelist(methods=["POST"])
def accrue_payroll(month=None):
	"""Month-end Journal Entry: GOSI expense / GOSI payable and end-of-service expense / provision. Once per month."""
	staff = _staff(None, ADMIN)
	o = _outlet()
	start = get_first_day(getdate(month or add_months(nowdate(), -1)))
	end = get_last_day(start)
	mark = f"RPOS payroll accrual {start.strftime('%Y-%m')}"
	if _marked(o.company, mark):
		frappe.throw(_("The accrual for {0} is already posted ({1})").format(start.strftime("%m/%Y"), _marked(o.company, mark)))
	lines = payroll_lines(o.company, start)
	gosi, eosb = flt(sum(r["gosi"] for r in lines), 2), flt(sum(r["eosb"] for r in lines), 2)
	if not (gosi or eosb):
		frappe.throw(_("No staff with a monthly wage. Set the wages on Masters > Users"))
	cc = o.cost_center or frappe.get_cached_value("Company", o.company, "cost_center")
	acc = lambda k: coa.account(o.company, k)  # noqa: E731
	rows = [
		{"account": acc("gosi_expense"), "debit_in_account_currency": gosi, "cost_center": cc},
		{"account": acc("gosi_payable"), "credit_in_account_currency": gosi, "cost_center": cc},
		{"account": acc("eosb_expense"), "debit_in_account_currency": eosb, "cost_center": cc},
		{"account": acc("eosb_provision"), "credit_in_account_currency": eosb, "cost_center": cc},
	]
	name = _as_system(_je, o.company, rows, f"{mark}: GOSI {gosi}, end of service {eosb}", end)
	_log("Accounting", o.name, staff.name, amount=gosi + eosb, details=f"Payroll accrual {start.strftime('%Y-%m')}: {name}")
	return {"journal_entry": name, "gosi": gosi, "eosb": eosb, "lines": lines}


def vat_balances(company, from_date, to_date):
	"""Net movement of output and input VAT in the period (credit positive for output, debit positive for input)."""
	out_acc, in_acc = coa.account(company, "output_vat"), coa.account(company, "input_vat")

	def move(acc, sign):
		v = frappe.db.sql("""select coalesce(sum(credit-debit),0) from `tabGL Entry` where account=%s and is_cancelled=0
			and posting_date between %s and %s and voucher_type!='Period Closing Voucher'
			and not (voucher_type='Journal Entry' and voucher_no in (select name from `tabJournal Entry` where user_remark like 'RPOS VAT settlement%%'))""",
						  (acc, from_date, to_date))[0][0]
		return flt(v) * sign

	return out_acc, in_acc, flt(move(out_acc, 1), 2), flt(move(in_acc, -1), 2)


@frappe.whitelist(methods=["POST"])
def close_vat(from_date, to_date):
	"""After filing the VAT return: move the period's output and input VAT into "VAT Payable to ZATCA", which then
	shows what must be paid (or is refundable). The payment to ZATCA is then an ordinary bank payment of it."""
	staff = _staff(None, ADMIN)
	o = _outlet()
	f, t = getdate(from_date), getdate(to_date)
	mark = f"RPOS VAT settlement {f} {t}"
	if _marked(o.company, mark):
		frappe.throw(_("This VAT period is already closed ({0})").format(_marked(o.company, mark)))
	out_acc, in_acc, output, input_ = vat_balances(o.company, f, t)
	net = flt(output - input_, 2)
	settle = coa.account(o.company, "vat_settlement")
	rows = [
		{"account": out_acc, "debit_in_account_currency": max(output, 0), "credit_in_account_currency": max(-output, 0)},
		{"account": in_acc, "credit_in_account_currency": max(input_, 0), "debit_in_account_currency": max(-input_, 0)},
		{"account": settle, "credit_in_account_currency": max(net, 0), "debit_in_account_currency": max(-net, 0)},
	]
	name = _as_system(_je, o.company, rows, f"{mark}: output {output}, input {input_}, net {net}", t)
	_log("Accounting", o.name, staff.name, amount=net, details=f"VAT period {f} - {t} closed: {name}")
	return {"journal_entry": name, "output": output, "input": input_, "net": net}


@frappe.whitelist(methods=["POST"])
def provide_zakat(from_date, to_date, amount=None):
	"""Year-end Journal Entry: Zakat expense / Zakat payable, for the amount of the Zakat report (or a given one)."""
	staff = _staff(None, ADMIN)
	o = _outlet()
	f, t = getdate(from_date), getdate(to_date)
	mark = f"RPOS Zakat provision {f} {t}"
	if _marked(o.company, mark):
		frappe.throw(_("Zakat for this year is already provided ({0})").format(_marked(o.company, mark)))
	if amount in (None, ""):
		from restaurant_pos.ksa import zakat

		amount = zakat.compute(o.company, f, t)["zakat"]
	amount = flt(amount, 2)
	if amount <= 0:
		frappe.throw(_("No Zakat is due for this period"))
	cc = o.cost_center or frappe.get_cached_value("Company", o.company, "cost_center")
	rows = [
		{"account": coa.account(o.company, "zakat_expense"), "debit_in_account_currency": amount, "cost_center": cc},
		{"account": coa.account(o.company, "zakat_payable"), "credit_in_account_currency": amount, "cost_center": cc},
	]
	name = _as_system(_je, o.company, rows, f"{mark}: {amount}", t)
	_log("Accounting", o.name, staff.name, amount=amount, details=f"Zakat provision {f} - {t}: {name}")
	return {"journal_entry": name, "amount": amount}


@frappe.whitelist()
def month_end_state(month=None):
	"""What the month-end screen shows: last month's accrual preview, open VAT period, platform and supplier dues."""
	_staff(None, ADMIN)
	o = _outlet()
	start = get_first_day(getdate(month or add_months(nowdate(), -1)))
	lines = payroll_lines(o.company, start)
	mark = f"RPOS payroll accrual {start.strftime('%Y-%m')}"
	return {
		"company": o.company,
		"month": str(start),
		"payroll": {"lines": lines, "gosi": flt(sum(r["gosi"] for r in lines), 2), "eosb": flt(sum(r["eosb"] for r in lines), 2),
					"posted": _marked(o.company, mark)},
		"platforms": platform_dues(),
		"suppliers": supplier_dues(),
		"modes": [m.mode_of_payment for m in o.payment_modes if not m.is_credit] or ["Cash"],
		"bank_modes": frappe.get_all("Mode of Payment", filters={"enabled": 1, "type": "Bank"}, pluck="name"),
		"last_vat": frappe.db.get_value("Journal Entry", {"company": o.company, "docstatus": 1, "user_remark": ["like", "RPOS VAT settlement%"]},
										["name", "posting_date", "user_remark"], as_dict=True, order_by="posting_date desc"),
	}
