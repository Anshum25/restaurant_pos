"""Self-order kiosk: /kiosk?o=<outlet>&k=<signature> (webshop.py). Same page as /order in kiosk mode."""

import frappe

from restaurant_pos import webshop

no_cache = 1
sitemap = 0


def get_context(context):
	context.no_cache = 1
	f = frappe.form_dict
	context.lang = "ar" if (f.get("lang") or "").lower() == "ar" else "en"
	context.kiosk = 1
	context.outlet = f.get("o") or ""
	context.kkey = f.get("k") or ""
	context.track = ""
	context.tkey = ""
	context.valid = 1 if webshop.kiosk_ok(context.outlet, context.kkey) else 0
	context.csrf_token = frappe.sessions.get_csrf_token() if frappe.session.user != "Guest" else ""
	return context
