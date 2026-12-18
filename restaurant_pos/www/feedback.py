"""Guest feedback for a paid bill: /feedback?b=<bill>&k=<signature>, the link / QR printed on the receipt (crm.py)."""

import frappe

from restaurant_pos import crm

no_cache = 1
sitemap = 0


def get_context(context):
	context.no_cache = 1
	lang = (frappe.form_dict.get("lang") or "").lower()
	if lang not in ("en", "ar"):
		accept = ((frappe.get_request_header("Accept-Language") if getattr(frappe.local, "request", None) else "") or "").lower()
		lang = "ar" if accept.startswith("ar") else "en"
	context.lang = lang
	bill = crm.guest_bill(frappe.form_dict.get("b"), frappe.form_dict.get("k"))
	if not bill:
		context.unavailable = 1
		return context
	o = frappe.get_cached_doc("RPOS Outlet", bill.outlet)
	context.bill = bill.name
	context.key = frappe.form_dict.get("k")
	context.outlet_name = o.outlet_name
	context.outlet_name_ar = o.get("outlet_name_ar") or o.outlet_name
	context.done = bool(frappe.db.exists("RPOS Feedback", {"bill": bill.name, "source": "Guest link"}))
	context.csrf_token = frappe.sessions.get_csrf_token() if frappe.session.user != "Guest" else ""
	return context
