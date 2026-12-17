"""Customer records in the POS: profile and history, and saved delivery addresses (standard ERPNext Address)."""

import frappe
from frappe import _
from frappe.utils import cint, flt

from restaurant_pos.api import _outlet, _require_pos_role


@frappe.whitelist()
def profile(customer):
	"""Visits, spend, favourite dishes, credit still owed, loyalty points and the latest bills of one customer.
	Platform orders count too when the platform sent the guest's number (RPOS Order.end_customer)."""
	_require_pos_role()
	o = _outlet()
	c = frappe.db.get_value("Customer", customer, ["name", "customer_name", "mobile_no", "email_id", "loyalty_program", "creation"],
							as_dict=True)
	if not c:
		frappe.throw(_("Customer {0} not found").format(customer))
	stats = frappe.db.sql("""select count(*) bills, count(distinct b.order) visits, coalesce(sum(b.payable_amount), 0) spent,
		coalesce(sum(b.refunded_amount), 0) refunded, max(b.posting_date) last_visit, min(b.posting_date) first_visit
		from `tabRPOS Bill` b where b.customer=%s and b.status in ('Paid', 'Refunded')""", customer, as_dict=True)[0]
	platform = frappe.db.sql("""select count(*) n, max(o.posting_date) last from `tabRPOS Order` o
		where o.end_customer=%s and o.status='Paid'""", customer, as_dict=True)[0] if frappe.db.has_column("RPOS Order", "end_customer") else {}
	favourites = frappe.db.sql("""select bi.item_name, sum(bi.qty) qty from `tabRPOS Bill Item` bi
		join `tabRPOS Bill` b on b.name=bi.parent where b.customer=%s and b.status in ('Paid', 'Refunded')
		group by bi.item_name order by qty desc limit 5""", customer, as_dict=True)
	credit = frappe.db.sql("""select coalesce(sum(outstanding_amount), 0) from `tabSales Invoice`
		where customer=%s and company=%s and docstatus=1 and outstanding_amount > 0""", (customer, o.company))[0][0]
	from restaurant_pos import crm, loyalty

	bills = frappe.get_all("RPOS Bill", filters={"customer": customer, "status": ["in", ["Paid", "Refunded"]]},
						   fields=["name", "posting_date", "order_type", "table_name", "payable_amount", "status", "loyalty_points"],
						   order_by="creation desc", limit=10)
	return {
		"customer": c.name, "customer_name": c.customer_name, "mobile_no": c.mobile_no, "email_id": c.email_id,
		"since": c.creation, "visits": cint(stats.visits), "bills": cint(stats.bills), "spent": flt(stats.spent),
		"refunded": flt(stats.refunded), "avg_bill": flt(stats.spent) / cint(stats.bills) if cint(stats.bills) else 0,
		"last_visit": stats.last_visit, "first_visit": stats.first_visit,
		"platform_orders": cint((platform or {}).get("n")), "favourites": favourites, "credit_due": flt(credit),
		"loyalty": loyalty.balance(customer, o), "recent": bills, "addresses": addresses(customer),
		"is_walk_in": customer == o.customer,
		"crm": crm.profile_extras(customer, o) if customer != o.customer else None,
	}


def _address_text(a):
	return ", ".join(x for x in (a.address_line1, a.address_line2, a.city, a.pincode) if x)


@frappe.whitelist()
def addresses(customer):
	_require_pos_role()
	rows = frappe.db.sql("""select a.name, a.address_title, a.address_line1, a.address_line2, a.city, a.pincode, a.phone,
		a.is_shipping_address from `tabAddress` a join `tabDynamic Link` dl on dl.parent=a.name and dl.parenttype='Address'
		where dl.link_doctype='Customer' and dl.link_name=%s and a.disabled=0
		order by a.is_shipping_address desc, a.modified desc limit 20""", customer, as_dict=True)
	for r in rows:
		r.text = _address_text(r)
	return rows


@frappe.whitelist(methods=["POST"])
def save_address(customer, address_line1, city=None, address_line2=None, pincode=None, label=None, phone=None):
	"""A delivery address kept on the customer (ERPNext Address linked to the Customer)."""
	_require_pos_role()
	if not frappe.db.exists("Customer", customer):
		frappe.throw(_("Customer {0} not found").format(customer))
	address_line1 = (address_line1 or "").strip()
	if not address_line1:
		frappe.throw(_("Enter the street / building"))
	country = frappe.db.get_value("Company", _outlet().company, "country") or "Saudi Arabia"
	a = frappe.get_doc({
		"doctype": "Address", "address_title": (label or frappe.db.get_value("Customer", customer, "customer_name") or customer)[:140],
		"address_type": "Shipping", "address_line1": address_line1[:140], "address_line2": (address_line2 or "")[:140] or None,
		"city": (city or "").strip() or _("Riyadh"), "pincode": pincode, "phone": phone, "country": country,
		"is_shipping_address": 1, "links": [{"link_doctype": "Customer", "link_name": customer}],
	})
	a.flags.ignore_permissions = True
	a.insert()
	a.text = _address_text(a)
	return {"name": a.name, "text": a.text}
