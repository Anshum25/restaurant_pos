"""Guest QR menu: /menu?t=<table token>. See restaurant_pos/qr_order.py."""

import frappe

from restaurant_pos import qr_order

no_cache = 1
sitemap = 0


def get_context(context):
	context.no_cache = 1
	lang = (frappe.form_dict.get("lang") or "").lower()
	if lang not in ("en", "ar"):
		accept = ((frappe.get_request_header("Accept-Language") if getattr(frappe.local, "request", None) else "") or "").lower()
		lang = "ar" if accept.startswith("ar") else "en"
	context.lang = lang
	if not qr_order.schema_ready():
		# deployed before bench migrate: a plain "not available" page, never an error
		context.unavailable = 1
		return context
	token = frappe.form_dict.get("t") or ""
	try:
		t = qr_order._table(token)
	except frappe.DoesNotExistError:
		raise frappe.PageDoesNotExistError from None
	o = frappe.get_cached_doc("RPOS Outlet", t.outlet)
	context.token = token
	context.outlet_name = o.outlet_name
	context.outlet_name_ar = o.get("outlet_name_ar") or o.outlet_name
	context.table_name = t.table_name
	context.ordering = qr_order.ordering_on()
	context.csrf_token = frappe.sessions.get_csrf_token() if frappe.session.user != "Guest" else ""
	return context
