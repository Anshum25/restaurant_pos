"""Website ordering and order tracking: /order?o=<outlet>, /order?track=<order>&k=<key> (webshop.py)."""

import frappe

no_cache = 1
sitemap = 0


def get_context(context):
	context.no_cache = 1
	f = frappe.form_dict
	lang = (f.get("lang") or "").lower()
	if lang not in ("en", "ar"):
		accept = ((frappe.get_request_header("Accept-Language") if getattr(frappe.local, "request", None) else "") or "").lower()
		lang = "ar" if accept.startswith("ar") else "en"
	context.lang = lang
	context.kiosk = 0
	context.outlet = f.get("o") or ""
	context.kkey = ""
	context.track = f.get("track") or ""
	context.tkey = f.get("k") if context.track else ""
	if not context.outlet and not context.track:
		first = frappe.get_all("RPOS Outlet", filters={"disabled": 0}, pluck="name", limit=2)
		context.outlet = first[0] if len(first) == 1 else ""
	context.csrf_token = frappe.sessions.get_csrf_token() if frappe.session.user != "Guest" else ""
	return context
