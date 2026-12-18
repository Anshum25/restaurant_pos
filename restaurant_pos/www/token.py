"""Customer token display: /token?o=<outlet>&k=<signature>, opened on a TV at the counter (kds.py: token_board)."""

import frappe

from restaurant_pos import kds

no_cache = 1
sitemap = 0


def get_context(context):
	context.no_cache = 1
	o, k = frappe.form_dict.get("o") or "", frappe.form_dict.get("k") or ""
	import hmac

	context.valid = 1 if o and hmac.compare_digest(str(k), kds._sig(o)) else 0
	context.o, context.k = (o, k) if context.valid else ("", "")
	return context
