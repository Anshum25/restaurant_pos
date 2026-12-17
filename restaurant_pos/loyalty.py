"""Loyalty points on ERPNext's own Loyalty Program: no ledger of our own.

Earning   build_invoice() puts the outlet's Loyalty Program on the Sales Invoice of every named customer (not the
          walk-in customer). ERPNext writes the Loyalty Point Entry when the invoice is submitted, and takes the points
          back if the invoice is cancelled or returned.
Redeeming the cashier picks how many points to use (make_bill loyalty_points). The invoice gets
          redeem_loyalty_points / loyalty_points / loyalty_amount and the program's expense account: ERPNext validates
          the balance, books the redemption (Dr loyalty expense, Cr the customer) and lowers what is still owed, so the
          POS takes only the rest as payment.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, nowdate


def schema_ready():
	"""False until bench migrate has added the loyalty fields (code can be live before the database is migrated)."""
	return frappe.get_meta("RPOS Outlet").has_field("loyalty_program") and frappe.get_meta("RPOS Bill").has_field("loyalty_points")


def program_of(o):
	"""The outlet's Loyalty Program if it belongs to the outlet's company."""
	if not schema_ready():
		return None
	name = o.get("loyalty_program")
	if name and frappe.db.get_value("Loyalty Program", name, "company") in (o.company, None, ""):
		return name
	return None


def eligible(customer, o):
	return bool(customer and customer != o.customer and program_of(o))


def enroll(customer, o):
	"""Put a named customer in the outlet's program (Settings: auto_enroll_loyalty). Never replaces another program."""
	prog = program_of(o)
	if not (prog and customer and customer != o.customer):
		return None
	current = frappe.db.get_value("Customer", customer, "loyalty_program")
	if current:
		return current
	if not cint(frappe.db.get_single_value("RPOS Settings", "auto_enroll_loyalty")):
		return None
	frappe.db.set_value("Customer", customer, "loyalty_program", prog, update_modified=False)
	return prog


def balance(customer, o):
	"""-> {program, points, conversion_factor, value, tier, total_spent} or None."""
	if not eligible(customer, o):
		return None
	from erpnext.accounts.doctype.loyalty_program.loyalty_program import get_loyalty_program_details_with_points

	prog = program_of(o)
	d = get_loyalty_program_details_with_points(customer, loyalty_program=prog, company=o.company, expiry_date=nowdate(), silent=True)
	points = cint(d.get("loyalty_points"))
	factor = flt(d.get("conversion_factor"))
	return {"program": prog, "points": points, "conversion_factor": factor, "value": flt(points * factor, 2),
			"tier": d.get("tier_name"), "total_spent": flt(d.get("total_spent"))}


def apply(si, bill, o):
	"""Called by api.build_invoice before the final calculate_taxes_and_totals."""
	if not eligible(bill.customer, o):
		bill.loyalty_points, bill.loyalty_amount = 0, 0
		return
	prog = program_of(o)
	enroll(bill.customer, o)
	si.loyalty_program = prog
	points = cint(bill.get("loyalty_points"))
	if points <= 0:
		si.redeem_loyalty_points, si.loyalty_points, si.loyalty_amount = 0, 0, 0
		bill.loyalty_points, bill.loyalty_amount = 0, 0
		return
	info = balance(bill.customer, o) or {}
	if points > cint(info.get("points")):
		frappe.throw(_("{0} has only {1} loyalty points").format(bill.customer, cint(info.get("points"))))
	lp = frappe.get_cached_doc("Loyalty Program", prog)
	if not lp.expense_account:
		frappe.throw(_("Loyalty Program {0} has no expense account").format(prog))
	si.redeem_loyalty_points = 1
	si.loyalty_points = points
	si.loyalty_amount = flt(points * flt(lp.conversion_factor), 2)
	si.loyalty_redemption_account = lp.expense_account
	si.loyalty_redemption_cost_center = o.cost_center or lp.cost_center or frappe.get_cached_value("Company", o.company, "cost_center")


def cap(si, bill):
	"""After totals: points worth more than the bill are cut down to the bill (ERPNext refuses more)."""
	if not cint(si.get("redeem_loyalty_points")):
		return False
	total = flt(si.rounded_total or si.grand_total)
	factor = flt(si.loyalty_amount) / cint(si.loyalty_points) if cint(si.loyalty_points) else 0
	if factor and flt(si.loyalty_amount) > total:
		si.loyalty_points = int(total / factor)
		si.loyalty_amount = flt(si.loyalty_points * factor, 2)
		if not si.loyalty_points:
			si.redeem_loyalty_points, si.loyalty_amount = 0, 0
		return True
	return False


def to_bill(si, bill):
	bill.loyalty_points = cint(si.get("loyalty_points")) if cint(si.get("redeem_loyalty_points")) else 0
	bill.loyalty_amount = flt(si.get("loyalty_amount"), 2) if bill.loyalty_points else 0


def receipt(b):
	"""Points used, earned and left, for the receipt and the payment screen. Never raises: a receipt detail must not
	break get_bill (which runs inside the payment)."""
	try:
		return _receipt(b)
	except Exception:
		frappe.log_error(title=f"Restaurant POS: loyalty info for bill {b.name}")
		return None


def _receipt(b):
	if not b.customer:
		return None
	o = frappe.get_cached_doc("RPOS Outlet", b.outlet)
	if not eligible(b.customer, o):
		return None
	earned = 0
	if b.sales_invoice:
		earned = cint(frappe.db.sql("""select coalesce(sum(loyalty_points), 0) from `tabLoyalty Point Entry`
			where invoice_type='Sales Invoice' and invoice=%s and loyalty_points > 0""", b.sales_invoice)[0][0])
	info = balance(b.customer, o) or {}
	return {"redeemed": cint(b.get("loyalty_points")), "redeemed_amount": flt(b.get("loyalty_amount")), "earned": earned,
			"balance": cint(info.get("points")), "value": flt(info.get("value")), "tier": info.get("tier")}


# --------------------------------------------------------------------------- API
@frappe.whitelist()
def customer_points(customer):
	from restaurant_pos.api import _outlet, _require_pos_role

	_require_pos_role()
	o = _outlet()
	return balance(customer, o) or {"program": program_of(o), "points": 0, "value": 0, "enrolled": 0}


@frappe.whitelist(methods=["POST"])
def setup_default_program(riyals_per_point=1, point_value=0.05, expiry_days=365):
	"""Admin: a single-tier program for the outlet's company (1 point per riyal, each point worth 0.05), set on the
	outlet. Keeps an existing program."""
	from restaurant_pos.api import ADMIN, _outlet, _staff

	_staff(None, ADMIN)
	o = _outlet()
	if program_of(o):
		return program_of(o)
	name = f"Sufra Rewards - {o.outlet_name}"[:140]
	if not frappe.db.exists("Loyalty Program", name):
		from restaurant_pos.ksa import coa

		expense = coa.account(o.company, "discounts", False) or frappe.get_cached_value("Company", o.company, "default_discount_account") \
			or frappe.db.get_value("Account", {"company": o.company, "root_type": "Expense", "is_group": 0, "account_type": ""}, "name")
		frappe.get_doc({
			"doctype": "Loyalty Program", "loyalty_program_name": name, "loyalty_program_type": "Single Tier Program",
			"from_date": nowdate(), "company": o.company, "auto_opt_in": 0, "conversion_factor": flt(point_value) or 0.05,
			"expiry_duration": cint(expiry_days) or 365, "expense_account": expense,
			"cost_center": o.cost_center or frappe.get_cached_value("Company", o.company, "cost_center"),
			"collection_rules": [{"tier_name": "Member", "min_spent": 0, "collection_factor": flt(riyals_per_point) or 1}],
		}).insert(ignore_permissions=True)
	frappe.db.set_value("RPOS Outlet", o.name, "loyalty_program", name)
	frappe.clear_document_cache("RPOS Outlet", o.name)
	return name
