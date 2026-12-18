"""Saudi restaurant chart of accounts, built on top of ERPNext's standard chart.

`ensure(company)` is safe to run any number of times: an account that already exists (found by its number or by one
of its known names) is reused, never renamed or moved, and only the missing ones are added. It then wires the accounts
into the places that post to them: payment methods, delivery-platform customers, the outlet, tax templates and the
company defaults.

Every account the POS posts to is looked up with `account(company, key)`, so a company that already had, say, an
"Output VAT 15%" account keeps using it.
"""

import frappe
from frappe import _
from frappe.utils import flt

VAT_RATE = 15.0
PLATFORMS = ("Jahez", "HungerStation", "Keeta")
TAX_CATEGORY = "KSA Standard Rate 15%"
SALES_TEMPLATE = "KSA VAT 15%"
PURCHASE_TEMPLATE = "KSA Input VAT 15%"

# Payment method -> clearing account key. Card money sits in a clearing account until the bank settles it, so the
# bank reconciliation shows exactly what Mada / the card schemes still owe.
MODE_ACCOUNT = {
	"Cash": "cash",
	"Mada": "mada",
	"Visa / Mastercard": "visa",
	"Credit Card": "visa",
	"Apple Pay": "wallets",
	"STC Pay": "wallets",
	"Wire Transfer": "bank",
	"Bank Draft": "bank",
	"Cheque": "bank",
}
CARD_MODES = ("Mada", "Visa / Mastercard", "Apple Pay", "STC Pay")

# key: (account name, number, parent group names (first that exists wins), account type, is group, other known names)
# Parents are the group accounts of ERPNext's standard chart, so this works on any company made from it.
ACCOUNTS = [
	# ---- assets
	("cash", "Cash", "1101", ["Cash In Hand"], "Cash", 0, ["Cash in Hand"]),
	("bank", "Main Bank Account", "1111", ["Bank Accounts"], "Bank", 0, []),
	("mada", "Mada Clearing", "1121", ["Bank Accounts"], "Bank", 0, []),
	("visa", "Visa / Mastercard Clearing", "1122", ["Bank Accounts"], "Bank", 0, ["Card Settlements"]),
	("wallets", "Apple Pay / STC Pay Clearing", "1123", ["Bank Accounts"], "Bank", 0, []),
	("platforms", "Delivery Platform Receivables", "1130", ["Accounts Receivable"], None, 1, []),
	("platform:Jahez", "Jahez Receivable", "1131", ["Delivery Platform Receivables"], "Receivable", 0, []),
	("platform:HungerStation", "HungerStation Receivable", "1132", ["Delivery Platform Receivables"], "Receivable", 0, []),
	("platform:Keeta", "Keeta Receivable", "1133", ["Delivery Platform Receivables"], "Receivable", 0, []),
	("debtors", "Debtors", "1140", ["Accounts Receivable"], "Receivable", 0, []),
	("input_vat", "Input VAT 15%", "1410", ["Tax Assets", "Current Assets"], "Tax", 0, []),
	("prepaid", "Prepaid Expenses", "1420", ["Current Assets"], None, 0, []),
	("stock", "Stock In Hand", "1310", ["Stock Assets"], "Stock", 0, []),
	("kitchen_equipment", "Kitchen Equipment", "1510", ["Fixed Assets"], "Fixed Asset", 0, []),
	("furniture", "Furniture and Fixtures", "1520", ["Fixed Assets"], "Fixed Asset", 0, []),
	("leasehold", "Leasehold Improvements", "1530", ["Fixed Assets"], "Fixed Asset", 0, []),
	("vehicles", "Vehicles", "1540", ["Fixed Assets"], "Fixed Asset", 0, []),
	("computers", "Electronic Equipment", "1550", ["Fixed Assets"], "Fixed Asset", 0, []),
	("acc_dep", "Accumulated Depreciation", "1590", ["Fixed Assets"], "Accumulated Depreciation", 0, []),
	# ---- liabilities
	("creditors", "Creditors", "2110", ["Accounts Payable"], "Payable", 0, []),
	("output_vat", "Output VAT 15%", "2310", ["Duties and Taxes", "Current Liabilities"], "Tax", 0, []),
	("vat_settlement", "VAT Payable to ZATCA", "2320", ["Duties and Taxes", "Current Liabilities"], "Tax", 0, []),
	("zakat_payable", "Zakat Payable", "2330", ["Duties and Taxes", "Current Liabilities"], None, 0, []),
	("gosi_payable", "GOSI Payable", "2340", ["Current Liabilities"], None, 0, []),
	("tips_payable", "Staff Tips Payable", "2350", ["Current Liabilities"], None, 0, []),
	("payroll_payable", "Payroll Payable", "2360", ["Accounts Payable", "Current Liabilities"], None, 0, []),
	("customer_advances", "Customer Advances", "2370", ["Current Liabilities"], None, 0, []),
	("eosb_provision", "End of Service Benefits Provision", "2510", ["Non-Current Liabilities", "Source of Funds (Liabilities)"], None, 0,
	 ["Employee Benefits Obligation"]),
	# ---- equity
	("capital", "Capital Stock", "3100", ["Equity"], "Equity", 0, ["Capital"]),
	("owner_current", "Owner's Current Account", "3110", ["Equity"], "Equity", 0, []),
	("statutory_reserve", "Statutory Reserve", "3120", ["Equity"], "Equity", 0, []),
	("retained", "Retained Earnings", "3200", ["Equity"], "Equity", 0, []),
	("opening_equity", "Opening Balance Equity", "3900", ["Equity"], "Equity", 0, []),
	# ---- income
	("sales", "Sales", "4100", ["Direct Income"], None, 0, ["Food & Beverage Sales"]),
	("service_income", "Service Charge Income", "4120", ["Direct Income"], None, 0, []),
	("packaging_income", "Packaging Charges Income", "4130", ["Direct Income"], None, 0, []),
	("delivery_income", "Delivery Charges Income", "4140", ["Direct Income"], None, 0, []),
	("forfeited_deposits", "Forfeited Deposits", "4150", ["Indirect Income", "Direct Income"], None, 0, []),
	("discounts", "Sales Discounts", "4190", ["Direct Income"], None, 0, []),
	# ---- expenses
	("cogs", "Cost of Goods Sold", "5100", ["Stock Expenses", "Direct Expenses"], "Cost of Goods Sold", 0, []),
	("wastage", "Food Wastage", "5110", ["Stock Expenses", "Direct Expenses"], None, 0, []),
	("staff_meals", "Staff Meals", "5120", ["Indirect Expenses", "Direct Expenses"], None, 0, ["Staff Welfare"]),
	("complimentary", "Complimentary Food", "5130", ["Indirect Expenses", "Direct Expenses"], None, 0, ["Marketing Food"]),
	("commission", "Delivery Platform Commission", "5210", ["Indirect Expenses"], None, 0, []),
	("bank_charges", "Bank Charges", "5220", ["Indirect Expenses"], None, 0, []),
	("salary", "Salary", "5300", ["Indirect Expenses"], None, 0, ["Salaries and Wages"]),
	("gosi_expense", "GOSI Expense", "5310", ["Indirect Expenses"], None, 0, []),
	("eosb_expense", "End of Service Expense", "5320", ["Indirect Expenses"], None, 0, []),
	("gov_fees", "Government Fees and Expat Levy", "5330", ["Indirect Expenses"], None, 0, []),
	("zakat_expense", "Zakat Expense", "5400", ["Indirect Expenses"], None, 0, []),
	("depreciation", "Depreciation", "5500", ["Indirect Expenses"], "Depreciation", 0, []),
	# ---- petty cash and cash control (finance.py, blueprint 6.2)
	("petty_cash", "Petty Cash Expenses", "5600", ["Indirect Expenses"], None, 0, ["Miscellaneous Expenses"]),
	("repairs", "Repairs and Maintenance", "5610", ["Indirect Expenses"], None, 0, []),
	("cleaning", "Cleaning and Hygiene Supplies", "5620", ["Indirect Expenses"], None, 0, []),
	("transport", "Transport and Fuel", "5630", ["Indirect Expenses"], None, 0, ["Travel Expenses"]),
	("utilities", "Utilities", "5640", ["Indirect Expenses"], None, 0, ["Utility Expenses"]),
	("cash_short", "Cash Over and Short", "5650", ["Indirect Expenses"], None, 0, []),
	("delivery_cost", "Delivery Rider Costs", "5660", ["Indirect Expenses"], None, 0, []),
]
SPEC = {a[0]: a for a in ACCOUNTS}


def _find(company, number, names):
	if number:
		name = frappe.db.get_value("Account", {"company": company, "account_number": number}, "name")
		if name:
			return name
	for n in names:
		name = frappe.db.get_value("Account", {"company": company, "account_name": n}, "name")
		if name:
			return name
	return None


def account(company, key, required=True):
	"""The account of `company` for `key` (see ACCOUNTS), or None / an error when it does not exist."""
	spec = SPEC.get(key)
	if not spec and key.startswith("platform:"):
		name = frappe.db.get_value("Account", {"company": company, "account_name": f"{key[9:]} Receivable", "is_group": 0}, "name")
		if name or not required:
			return name
	if not spec:
		frappe.throw(f"Unknown account key {key}")
	_k, label, number, _p, _t, _g, other = spec
	name = _find(company, number, [label, *other])
	if not name and required:
		frappe.throw(_("{0} has no account \"{1}\". An Admin can add it from Masters > Saudi setup").format(company, label))
	return name


def _parent(company, names):
	for n in names:
		name = frappe.db.get_value("Account", {"company": company, "account_name": n, "is_group": 1}, "name")
		if name:
			return name
	return None


def _create(company, spec, log):
	key, label, number, parents, account_type, is_group, other = spec
	existing = _find(company, number, [label, *other])
	if existing:
		return existing
	parent = _parent(company, parents)
	if not parent:
		log.append(_("skipped {0}: no parent group {1}").format(label, " / ".join(parents)))
		return None
	# a number another account already uses would block the insert
	use_number = number if not frappe.db.exists("Account", {"company": company, "account_number": number}) else None
	doc = frappe.get_doc({
		"doctype": "Account", "company": company, "account_name": label, "account_number": use_number,
		"parent_account": parent, "is_group": is_group, "account_type": account_type,
		"tax_rate": VAT_RATE if account_type == "Tax" and "VAT 15" in label else 0,
	})
	doc.flags.ignore_permissions = True
	doc.insert()
	log.append(_("added {0}").format(doc.name))
	return doc.name


def ensure(company, platforms=None):
	"""Add the missing accounts and wire them in. Returns a list of what was done."""
	log = []
	_fix_currency(company, log)
	for spec in ACCOUNTS:
		_create(company, spec, log)
	for p in platforms or ():
		if p not in PLATFORMS:
			_create(company, (f"platform:{p}", f"{p} Receivable", None, ["Delivery Platform Receivables"], "Receivable", 0, []), log)
	_wire_company(company, log)
	_wire_taxes(company, log)
	_wire_modes(company, log)
	_wire_platforms(company, log, platforms)
	_wire_outlets(company, log)
	_wire_items(company, log)
	return log


def _fix_currency(company, log):
	"""Accounts left in another currency (a company created in INR and switched to SAR) cannot take SAR postings.
	Only accounts nothing was ever posted to are changed."""
	currency = frappe.get_cached_value("Company", company, "default_currency")
	wrong = frappe.db.sql("""select a.name from `tabAccount` a where a.company=%s and coalesce(a.account_currency,'')!=%s
		and not exists (select 1 from `tabGL Entry` g where g.account=a.name)""", (company, currency), pluck=True)
	if wrong:
		frappe.db.sql("update `tabAccount` set account_currency=%s where name in %s", (currency, tuple(wrong)))
		log.append(_("{0} accounts set to {1} (they were in another currency and had no entries)").format(len(wrong), currency))


def _wire_company(company, log):
	meta = frappe.get_meta("Company")
	values = {
		"default_receivable_account": account(company, "debtors", False),
		"default_payable_account": account(company, "creditors", False),
		"default_cash_account": account(company, "cash", False),
		"default_bank_account": account(company, "bank", False),
		"default_discount_account": account(company, "discounts", False),
	}
	if meta.has_field("default_payroll_payable_account"):
		values["default_payroll_payable_account"] = account(company, "payroll_payable", False)
	# only empty defaults are filled; set directly, as saving a Company re-runs every app's company validation
	current = frappe.db.get_value("Company", company, [f for f in values if meta.has_field(f)], as_dict=True) or {}
	todo = {f: v for f, v in values.items() if v and meta.has_field(f) and not current.get(f)}
	if todo:
		fields = list(todo)
		frappe.db.set_value("Company", company, todo)
		frappe.clear_cache(doctype="Company")
		log.append(_("company defaults set: {0}").format(", ".join(fields)))
	# discounts go to their own account instead of silently lowering sales
	if frappe.get_meta("Selling Settings").has_field("enable_discount_accounting"):
		if not frappe.db.get_single_value("Selling Settings", "enable_discount_accounting"):
			frappe.db.set_single_value("Selling Settings", "enable_discount_accounting", 1)
			log.append(_("discount accounting enabled"))


def _tax_category(log):
	if not frappe.db.exists("Tax Category", TAX_CATEGORY):
		doc = frappe.get_doc({"doctype": "Tax Category", "title": TAX_CATEGORY})
		doc.insert(ignore_permissions=True)
		log.append(_("added tax category {0}").format(TAX_CATEGORY))
	if frappe.get_meta("Tax Category").has_field("custom_zatca_category"):
		if frappe.db.get_value("Tax Category", TAX_CATEGORY, "custom_zatca_category") != "Standard rate":
			frappe.db.set_value("Tax Category", TAX_CATEGORY, "custom_zatca_category", "Standard rate")
	return TAX_CATEGORY


def _wire_taxes(company, log):
	"""One sales template (output VAT 15%, prices include VAT) and one purchase template (input VAT 15%)."""
	category = _tax_category(log)
	out_vat, in_vat = account(company, "output_vat"), account(company, "input_vat")
	cc = frappe.get_cached_value("Company", company, "cost_center")
	name = frappe.db.get_value("Sales Taxes and Charges Template", {"company": company, "title": SALES_TEMPLATE}, "name")
	if name:
		doc = frappe.get_doc("Sales Taxes and Charges Template", name)
		row = doc.taxes[0] if doc.taxes else doc.append("taxes", {})
		changed = row.account_head != out_vat or doc.tax_category != category or len(doc.taxes) != 1
		if changed:
			doc.set("taxes", [row])
			row.update({"charge_type": "On Net Total", "account_head": out_vat, "rate": VAT_RATE, "description": "VAT 15%",
						"cost_center": row.cost_center or cc})
			if row.included_in_print_rate is None:
				row.included_in_print_rate = 1
			doc.tax_category = category
			doc.flags.ignore_permissions = True
			doc.save()
			log.append(_("sales template {0} now posts to {1}").format(name, out_vat))
	else:
		doc = frappe.get_doc({
			"doctype": "Sales Taxes and Charges Template", "title": SALES_TEMPLATE, "company": company, "is_default": 1,
			"tax_category": category,
			"taxes": [{"charge_type": "On Net Total", "account_head": out_vat, "rate": VAT_RATE, "description": "VAT 15%",
					   "included_in_print_rate": 1, "cost_center": cc}],
		}).insert(ignore_permissions=True)
		name = doc.name
		log.append(_("added sales template {0}").format(name))
	pname = frappe.db.get_value("Purchase Taxes and Charges Template", {"company": company, "title": PURCHASE_TEMPLATE}, "name")
	if not pname:
		frappe.get_doc({
			"doctype": "Purchase Taxes and Charges Template", "title": PURCHASE_TEMPLATE, "company": company, "is_default": 1,
			"tax_category": category,
			"taxes": [{"charge_type": "On Net Total", "account_head": in_vat, "rate": VAT_RATE, "description": "Input VAT 15%",
					   "category": "Total", "add_deduct_tax": "Add", "cost_center": cc}],
		}).insert(ignore_permissions=True)
		log.append(_("added purchase template {0}").format(PURCHASE_TEMPLATE))


def sales_template(company):
	return frappe.db.get_value("Sales Taxes and Charges Template", {"company": company, "title": SALES_TEMPLATE}, "name")


def purchase_template(company):
	return frappe.db.get_value("Purchase Taxes and Charges Template", {"company": company, "title": PURCHASE_TEMPLATE}, "name")


def _wire_modes(company, log):
	for mode, key in MODE_ACCOUNT.items():
		acc = account(company, key, False)
		if not acc:
			continue
		if not frappe.db.exists("Mode of Payment", mode):
			if mode not in CARD_MODES and mode != "Cash":
				continue
			frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": mode, "enabled": 1,
							"type": "Cash" if key == "cash" else "Bank"}).insert(ignore_permissions=True)
		mop = frappe.get_doc("Mode of Payment", mode)
		row = next((a for a in mop.accounts if a.company == company), None)
		if row and row.default_account == acc:
			continue
		# only move a payment method off an account nothing has been posted to through it yet
		if row and row.default_account and frappe.db.exists("Payment Entry", {"company": company, "mode_of_payment": mode, "docstatus": 1}):
			continue
		if row:
			row.default_account = acc
		else:
			mop.append("accounts", {"company": company, "default_account": acc})
		mop.flags.ignore_permissions = True
		mop.save()
		log.append(_("{0} posts to {1}").format(mode, acc))


def platform_customer(name):
	from restaurant_pos.channels.orders import platform_customer as make

	return make(name)


def _wire_platforms(company, log, extra=None):
	"""Every delivery platform is a customer with its own receivable account."""
	names = list(PLATFORMS) + [p for p in (extra or ()) if p not in PLATFORMS]
	for o in frappe.get_all("RPOS Outlet", filters={"company": company}, pluck="name"):
		for r in frappe.get_all("RPOS Delivery Platform", filters={"parent": o, "parenttype": "RPOS Outlet"}, pluck="customer"):
			label = frappe.db.get_value("Customer", r, "customer_name") if r else None
			if label and label not in names:
				names.append(label)
	for label in names:
		acc = account(company, f"platform:{label}", False)
		if not acc:
			acc = _create(company, (f"platform:{label}", f"{label} Receivable", None, ["Delivery Platform Receivables"], "Receivable", 0, []), log)
		if not acc:
			continue
		cust = platform_customer(label)
		doc = frappe.get_doc("Customer", cust)
		row = next((a for a in doc.accounts if a.company == company), None)
		if row and row.account == acc:
			continue
		if row and row.account and frappe.db.exists("GL Entry", {"company": company, "party_type": "Customer", "party": cust, "is_cancelled": 0}):
			continue
		if row:
			row.account = acc
		else:
			doc.append("accounts", {"company": company, "account": acc})
		doc.flags.ignore_permissions = True
		doc.save()
		log.append(_("{0} posts to {1}").format(label, acc))


def _wire_outlets(company, log):
	"""The outlet's posting accounts, only where they are still empty (an Admin's choice is never overwritten)."""
	values = {
		"taxes_and_charges": sales_template(company),
		"service_charge_account": account(company, "service_income", False),
		"packaging_account": account(company, "packaging_income", False),
		"tip_account": account(company, "tips_payable", False),
		"income_account": account(company, "sales", False),
	}
	for o in frappe.get_all("RPOS Outlet", filters={"company": company}, pluck="name"):
		doc = frappe.get_doc("RPOS Outlet", o)
		changed = [f for f, v in values.items() if v and doc.meta.has_field(f) and not doc.get(f)]
		for f in changed:
			doc.set(f, values[f])
		# an outlet still on another sales template keeps it, but ZATCA needs a tax category on it
		if changed:
			doc.flags.ignore_permissions = True
			doc.save()
			log.append(_("{0}: {1}").format(o, ", ".join(changed)))
		if doc.taxes_and_charges and doc.taxes_and_charges != values["taxes_and_charges"]:
			if not frappe.db.get_value("Sales Taxes and Charges Template", doc.taxes_and_charges, "tax_category"):
				frappe.db.set_value("Sales Taxes and Charges Template", doc.taxes_and_charges, "tax_category", TAX_CATEGORY)
				log.append(_("{0}: tax category set on {1}").format(o, doc.taxes_and_charges))


# Charge lines of a bill are invoice lines (non-stock service items), so VAT applies to them and ZATCA sees them as
# normal lines. key: (item code, item name, arabic name, account key)
CHARGE_ITEMS = {
	"service": ("RPOS-SERVICE-CHARGE", "Service Charge", "رسوم الخدمة", "service_income"),
	"packaging": ("RPOS-PACKAGING", "Packaging Charge", "رسوم التغليف", "packaging_income"),
	"delivery": ("RPOS-DELIVERY-CHARGE", "Delivery Charge", "رسوم التوصيل", "delivery_income"),
}


def charge_item(kind):
	"""Item code of a bill charge line; the item is created on first use."""
	code, label, _ar, _key = CHARGE_ITEMS[kind]
	if not frappe.db.exists("Item", code):
		group = frappe.db.get_value("Item Group", {"name": "Services", "is_group": 0}, "name") or frappe.db.get_value(
			"Item Group", {"is_group": 0}, "name")
		frappe.get_doc({
			"doctype": "Item", "item_code": code, "item_name": label, "item_group": group, "stock_uom": "Nos",
			"is_stock_item": 0, "is_sales_item": 1, "is_purchase_item": 0, "include_item_in_manufacturing": 0,
			"description": label,
		}).insert(ignore_permissions=True)
	return code


def _wire_items(company, log):
	"""The charge items exist (their income account is set on each invoice line from the outlet)."""
	for kind in CHARGE_ITEMS:
		charge_item(kind)


def status(company):
	"""Which of the Saudi accounts exist, for the setup checklist."""
	rows = []
	for key, label, number, _p, account_type, is_group, _o in ACCOUNTS:
		if is_group:
			continue
		name = account(company, key, False)
		rows.append({"key": key, "label": label, "number": number, "account": name, "type": account_type,
					 "balance": flt(frappe.db.sql("select sum(debit-credit) from `tabGL Entry` where account=%s and is_cancelled=0",
												  name)[0][0]) if name else None})
	return rows
