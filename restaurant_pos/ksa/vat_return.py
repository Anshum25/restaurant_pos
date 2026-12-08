"""VAT return in the layout of ZATCA's VAT return form (boxes 1-16), from the posted documents of the company.

	Sales      1 standard rated, 2 sales to citizens (private healthcare / education, first home), 3 zero rated,
	           4 exports, 5 exempt, 6 total
	Purchases  7 standard rated domestic, 8 imports (VAT paid at customs), 9 imports under reverse charge,
	           10 zero rated, 11 exempt, 12 total
	           13 total VAT due, 14 corrections from previous periods, 15 VAT credit carried forward, 16 net VAT due

Every box has amount (SAR), adjustment (credit notes / returns of the period) and VAT amount, as on the form.
The category of a line is its ZATCA tax category (item tax template, else the invoice's tax category, else standard
rate). The figures are tied to the Output / Input VAT ledger accounts so a difference shows before filing.
"""


import frappe
from frappe import _
from frappe.utils import flt

from restaurant_pos.ksa import coa

SALES_BOXES = [
	("1", "Standard rated sales"),
	("2", "Private healthcare / private education / first house sales to citizens"),
	("3", "Zero rated domestic sales"),
	("4", "Exports"),
	("5", "Exempt sales"),
]
PURCHASE_BOXES = [
	("7", "Standard rated domestic purchases"),
	("8", "Imports subject to VAT paid at customs"),
	("9", "Imports subject to VAT accounted for through reverse charge mechanism"),
	("10", "Zero rated purchases"),
	("11", "Exempt purchases"),
]


def _category(zatca_category, rate, is_purchase=False, foreign=False):
	c = (zatca_category or "").lower()
	if is_purchase:
		if foreign:
			return "8" if flt(rate) else "9"
		if c.startswith("exempt") or c.startswith("services outside"):
			return "11"
		return "7" if flt(rate) else "10"
	if c.startswith("exempt"):
		return "5"
	if "export" in c:
		return "4"
	if "to citizen" in c:
		return "2"
	if c.startswith("zero"):
		return "3"
	if c.startswith("services outside"):
		return None  # not part of the return
	return "1" if flt(rate) or not c else "3"


def _cat_of(template_doctype, template, item_tax_template, doc_tax_category):
	if item_tax_template:
		field = "custom_zatca_item_tax_category"
		if frappe.get_meta("Item Tax Template").has_field(field):
			return frappe.get_cached_value("Item Tax Template", item_tax_template, field)
	cat = doc_tax_category or (frappe.db.get_value(template_doctype, template, "tax_category") if template else None)
	if cat and frappe.get_meta("Tax Category").has_field("custom_zatca_category"):
		return frappe.get_cached_value("Tax Category", cat, "custom_zatca_category")
	return None


def _lines(doctype, company, f, t):
	"""Per invoice line: box, net amount, VAT (the invoice's VAT shared over its taxable lines), return or not."""
	is_purchase = doctype == "Purchase Invoice"
	party = "supplier" if is_purchase else "customer"
	template_doctype = "Purchase Taxes and Charges Template" if is_purchase else "Sales Taxes and Charges Template"
	tax_accounts = set(frappe.get_all("Account", filters={"company": company, "account_type": "Tax"}, pluck="name"))
	invs = frappe.get_all(doctype, filters={"company": company, "docstatus": 1, "posting_date": ["between", [f, t]]},
						  fields=["name", "is_return", "taxes_and_charges", "tax_category", party, "base_net_total"])
	out = []
	for inv in invs:
		foreign = False
		if is_purchase:
			country = frappe.get_cached_value("Supplier", inv.supplier, "country")
			foreign = bool(country) and country != "Saudi Arabia"
		vat_rows = frappe.get_all(
			"Purchase Taxes and Charges" if is_purchase else "Sales Taxes and Charges",
			filters={"parent": inv.name, "parenttype": doctype}, fields=["account_head", "rate", "base_tax_amount_after_discount_amount",
																		 "base_tax_amount", "add_deduct_tax" if is_purchase else "idx"])
		vat = 0.0
		rate = 0.0
		for r in vat_rows:
			if r.account_head in tax_accounts:
				amount = flt(r.base_tax_amount_after_discount_amount or r.base_tax_amount)
				if is_purchase and r.get("add_deduct_tax") == "Deduct":
					amount = -amount
				vat += amount
				rate = max(rate, flt(r.rate))
		items = frappe.get_all(f"{doctype} Item", filters={"parent": inv.name, "parenttype": doctype},
							   fields=["base_net_amount", "item_tax_template", "item_tax_rate"])
		cats = [_category(_cat_of(template_doctype, inv.taxes_and_charges, it.item_tax_template, inv.tax_category), rate, is_purchase, foreign)
				for it in items]
		taxable = sum(flt(it.base_net_amount) for it, c in zip(items, cats) if c in ("1", "7", "8"))
		for it, box in zip(items, cats):
			if not box:
				continue
			share = vat * flt(it.base_net_amount) / taxable if taxable and box in ("1", "7", "8") else 0.0
			if box == "9":  # reverse charge: the buyer self-assesses the VAT
				share = flt(it.base_net_amount) * coa.VAT_RATE / 100
			out.append(frappe._dict(box=box, amount=flt(it.base_net_amount), vat=share, is_return=int(inv.is_return or 0), doc=inv.name))
	return out


def _je_input_vat(company, f, t):
	"""Input VAT booked by Journal Entries (platform commission VAT, expenses entered as journals): box 7."""
	acc = coa.account(company, "input_vat", False)
	if not acc:
		return 0.0
	return flt(frappe.db.sql("""select coalesce(sum(g.debit - g.credit), 0) from `tabGL Entry` g
		join `tabJournal Entry` je on je.name=g.voucher_no
		where g.account=%s and g.is_cancelled=0 and g.voucher_type='Journal Entry' and g.posting_date between %s and %s
		and je.voucher_type!='Opening Entry' and coalesce(je.user_remark,'') not like 'RPOS VAT settlement%%'""", (acc, f, t))[0][0])


def compute(company, f, t, corrections=0.0):
	boxes = {k: {"box": k, "label": lab, "amount": 0.0, "adjustment": 0.0, "vat": 0.0} for k, lab in SALES_BOXES + PURCHASE_BOXES}
	for line in _lines("Sales Invoice", company, f, t) + _lines("Purchase Invoice", company, f, t):
		b = boxes[line.box]
		b["adjustment" if line.is_return else "amount"] += line.amount
		b["vat"] += line.vat
	je_vat = _je_input_vat(company, f, t)
	if je_vat:
		boxes["7"]["amount"] += je_vat * 100 / coa.VAT_RATE
		boxes["7"]["vat"] += je_vat
	for b in boxes.values():
		for k in ("amount", "adjustment", "vat"):
			b[k] = flt(b[k], 2)
	sales_total = {k: flt(sum(boxes[b][k] for b, _l in SALES_BOXES), 2) for k in ("amount", "adjustment", "vat")}
	purchase_total = {k: flt(sum(boxes[b][k] for b, _l in PURCHASE_BOXES), 2) for k in ("amount", "adjustment", "vat")}
	# reverse charge VAT (box 9) is both due and deductible: it is added to the VAT due as well
	reverse_charge = boxes["9"]["vat"]
	due = flt(sales_total["vat"] + reverse_charge - purchase_total["vat"], 2)
	# credit carried forward: a refundable balance on "VAT Payable to ZATCA" before the period starts
	settle = coa.account(company, "vat_settlement", False)
	carried = 0.0
	if settle:
		bal = flt(frappe.db.sql("""select coalesce(sum(credit-debit),0) from `tabGL Entry` where account=%s and is_cancelled=0
			and posting_date < %s""", (settle, f))[0][0])
		carried = flt(-bal, 2) if bal < 0 else 0.0
	net = flt(due + flt(corrections) - carried, 2)

	ledger = []
	for key, label, sign in (("output_vat", _("Output VAT account"), 1), ("input_vat", _("Input VAT account"), -1)):
		acc = coa.account(company, key, False)
		if not acc:
			continue
		move = flt(frappe.db.sql("""select coalesce(sum(g.credit - g.debit), 0) from `tabGL Entry` g
			where g.account=%s and g.is_cancelled=0 and g.posting_date between %s and %s and g.is_opening='No'
			and not (g.voucher_type='Journal Entry' and g.voucher_no in (select name from `tabJournal Entry` where user_remark like 'RPOS VAT settlement%%'))""",
								  (acc, f, t))[0][0]) * sign
		in_return = sales_total["vat"] if key == "output_vat" else purchase_total["vat"] - reverse_charge
		ledger.append({"label": label, "account": acc, "ledger": flt(move, 2), "return": flt(in_return, 2), "difference": flt(move - in_return, 2)})
	return {"boxes": boxes, "sales_total": sales_total, "purchase_total": purchase_total, "reverse_charge": reverse_charge,
			"due": due, "corrections": flt(corrections, 2), "carried": carried, "net": net, "ledger": ledger}


def _r_vat_return(o, f, t, fv=None):
	r = compute(o.company, f, t)
	b = r["boxes"]

	def row(k):
		x = b[k]
		return [x["box"], _(x["label"]), x["amount"], x["adjustment"], x["vat"]]

	rows = [row(k) for k, _l in SALES_BOXES]
	rows.append(["6", _("Total sales"), r["sales_total"]["amount"], r["sales_total"]["adjustment"], r["sales_total"]["vat"]])
	rows += [row(k) for k, _l in PURCHASE_BOXES]
	rows.append(["12", _("Total purchases"), r["purchase_total"]["amount"], r["purchase_total"]["adjustment"], r["purchase_total"]["vat"]])
	rows += [
		["13", _("Total VAT due for current period"), None, None, r["due"]],
		["14", _("Corrections from previous period (between SAR ±5,000)"), None, None, r["corrections"]],
		["15", _("VAT credit carried forward from previous period(s)"), None, None, r["carried"]],
		["16", _("Net VAT due (or claimed)"), None, None, r["net"]],
	]
	diff = any(abs(x["difference"]) > 0.05 for x in r["ledger"])
	return {
		"kpis": [
			{"label": _("Output VAT (box 6)"), "value": r["sales_total"]["vat"], "type": "currency"},
			{"label": _("Input VAT (box 12)"), "value": r["purchase_total"]["vat"], "type": "currency"},
			{"label": _("Net VAT due (box 16)") if r["net"] >= 0 else _("VAT refundable (box 16)"), "value": abs(r["net"]), "type": "currency"},
		],
		"charts": [],
		"tables": [
			{"title": _("VAT return (ZATCA form)"), "columns": [_("Box"), _("Description"), _("Amount (SAR)"), _("Adjustment (SAR)"), _("VAT amount (SAR)")],
			 "types": ["text", "text", "currency", "currency", "currency"], "rows": rows},
			{"title": _("Tie to the ledger"), "columns": [_("Account"), _("Ledger movement"), _("In the return"), _("Difference")],
			 "types": ["text", "currency", "currency", "currency"],
			 "rows": [[x["account"], x["ledger"], x["return"], x["difference"]] for x in r["ledger"]]},
		],
		"note": " ".join(x for x in [
			_("From the posted Sales and Purchase Invoices (credit notes and returns in the adjustment column) and input VAT booked by journal entries."),
			_("Box 14 is entered on the ZATCA portal if there are corrections. After filing, close the period from Masters > Month-end so the VAT moves to VAT Payable to ZATCA."),
			_("The VAT accounts and the return differ: check for VAT posted by hand to the VAT accounts.") if diff else "",
		] if x),
	}
