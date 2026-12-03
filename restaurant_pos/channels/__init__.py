"""Online ordering aggregators (Deliverect, Grubtech, ...) behind one interface.

The POS never calls an aggregator directly. It calls:
  emit(order, ACCEPTED | READY | FINALIZED | CANCELLED | FAILED)   status changes of an online order
  availability(menu_item, available)                              sold out / back on sale

Each provider module exposes:
  NAME                       the value stored in RPOS Order.channel_source
  ready(outlet) -> bool      credentials are set, so calls can be made
  perform(log, body)         do one queued call (raise queue.ChannelError on failure)
  availability_jobs(mi, available) -> [(outlet, body)]

Calls go through queue.py (RPOS Channel Log): saved first, tried at once, retried with backoff by the cron.
One outlet uses one aggregator at a time, so an order is never received twice.
"""

import importlib

# frappe is imported inside the functions, so grubtech_core can be unit-tested without a bench

# Canonical status codes (the same numbers Deliverect uses, so existing channel_status values stay valid)
ACCEPTED, READY, FINALIZED, CANCELLED, FAILED = 20, 70, 90, 110, 120

PROVIDERS = {
	"Deliverect": "restaurant_pos.integrations",
	"Grubtech": "restaurant_pos.channels.grubtech",
}


def provider(name):
	path = PROVIDERS.get(name or "")
	return importlib.import_module(path) if path else None


def emit(order_name, code, source=None, outlet=None, ext_id=None, reason=None):
	"""Queue a status update for an online order. Never blocks or breaks the POS."""
	import frappe
	from frappe.utils import cint

	try:
		if order_name:
			row = frappe.db.get_value("RPOS Order", order_name,
									  ["external_order_id", "outlet", "channel_source", "channel_status"], as_dict=True)
			if not row or not row.external_order_id:
				return
			if cint(row.channel_status) >= code and code != CANCELLED:
				return  # statuses never go backwards
			source, outlet, ext_id = row.channel_source, row.outlet, row.external_order_id
		mod = provider(source)
		if not (mod and ext_id and outlet) or str(ext_id).startswith("TEST-") or not mod.ready(outlet):
			return  # test orders and outlets without API keys stay local
		from restaurant_pos.channels import queue

		queue.add(mod.NAME, outlet, order_name, ext_id, "status", {"code": code, "reason": reason})
	except Exception:
		frappe.log_error(title="Restaurant POS: online order status not queued")


def availability(menu_item, available):
	"""Sold out on the POS = unavailable on every delivery app (and back)."""
	import frappe
	from frappe.utils import cint

	mi = frappe.db.get_value("RPOS Menu Item", menu_item, ["name", "item", "outlet"], as_dict=True)
	if not mi:
		return
	from restaurant_pos.channels import queue

	for name in PROVIDERS:
		try:
			mod = provider(name)
			for outlet, body in mod.availability_jobs(mi, cint(available)):
				queue.add(mod.NAME, outlet, None, mi.item, "availability", body)
		except Exception:
			frappe.log_error(title=f"Restaurant POS: {name} availability")


def as_admin(fn, *args, **kwargs):
	"""Webhooks arrive as Guest; the order is created as Administrator once the caller is verified."""
	import frappe

	user = frappe.session.user
	frappe.set_user("Administrator")
	try:
		return fn(*args, **kwargs)
	finally:
		frappe.set_user(user)


def check_single_aggregator(outlet_doc):
	import frappe
	from frappe.utils import cint

	if cint(outlet_doc.get("deliverect_enabled")) and cint(outlet_doc.get("grubtech_enabled")):
		frappe.throw(frappe._("Use one aggregator per outlet: turn off Deliverect or Grubtech first. "
							  "With both on, the same delivery-app order could arrive twice."))
