"""The rider's delivery page: /rider?d=<assignment>&k=<signature>, a link sent from the Deliveries screen (delivery.py)."""

import frappe

from restaurant_pos import delivery

no_cache = 1
sitemap = 0


def get_context(context):
	context.no_cache = 1
	lang = (frappe.form_dict.get("lang") or "").lower()
	if lang not in ("en", "ar"):
		accept = ((frappe.get_request_header("Accept-Language") if getattr(frappe.local, "request", None) else "") or "").lower()
		lang = "ar" if accept.startswith("ar") else "en"
	context.lang = lang
	doc = delivery.rider_assignment(frappe.form_dict.get("d"), frappe.form_dict.get("k"))
	context.unavailable = 0 if doc else 1
	context.d = doc.name if doc else ""
	context.k = frappe.form_dict.get("k") if doc else ""
	context.csrf_token = frappe.sessions.get_csrf_token() if frappe.session.user != "Guest" else ""
	return context
