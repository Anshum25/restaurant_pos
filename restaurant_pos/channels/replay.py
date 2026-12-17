"""Admin tools to check a delivery-app link without waiting for a real order.

  test_grubtech()          the Grubtech settings are complete and the API host answers
  sample(platform)         a HungerStation / Jahez / Keeta order in the Grubtech format, with this outlet's dishes
  replay(payload)          run a pasted Grubtech or Deliverect order (from the channel log, the Grubtech portal or a
                           sample) through the same parser and order code as a live one, as a local TEST- order

A replayed order never calls the platform back: channels.emit() skips every external id that starts with TEST-.
"""

import json
import os
import re

import frappe
from frappe import _
from frappe.utils import cint

from restaurant_pos.channels import grubtech
from restaurant_pos.channels import grubtech_core as core

SAMPLES = ("hungerstation", "jahez", "keeta")
SAMPLE_DIR = os.path.join(os.path.dirname(__file__), "samples")


def _admin_outlet():
	from restaurant_pos.api import ADMIN, _outlet, _staff

	_staff(None, ADMIN)
	return _outlet()


# --------------------------------------------------------------------------- test connection
def check_grubtech(outlet, http_get=None):
	"""-> {"ok": bool, "checks": [(label, ok, detail)], "message"}. `http_get(url)` -> status code (tests mock it).

	Grubtech documents no read-only endpoint for the POS Suite: every documented call changes an order or the menu.
	So the keys are checked for presence, and the API host for reachability with an unauthenticated GET (any HTTP
	answer means the host is reachable; the keys themselves are proved by the first menu push)."""
	o = frappe.get_doc("RPOS Outlet", outlet)
	base = (o.get("grubtech_base_url") or grubtech.DEFAULT_BASE).rstrip("/")
	checks = [
		(_("Grubtech turned on for this outlet"), bool(cint(o.get("grubtech_enabled"))), ""),
		(_("API URL uses https"), base.startswith("https://"), base),
		(_("Store ID"), bool(o.get("grubtech_store_id")), o.get("grubtech_store_id") or _("missing")),
		(_("Service ID"), bool(o.get("grubtech_service_id")), o.get("grubtech_service_id") or _("missing")),
		(_("Integration ID (needed for the menu)"), bool(o.get("grubtech_integration_id")), o.get("grubtech_integration_id") or _("missing")),
		(_("Order Status API key"), bool(grubtech._secret(outlet, "grubtech_api_key")), ""),
		(_("Webhook key (X-API-KEY Grubtech sends us)"), bool(grubtech._secret(outlet, "grubtech_webhook_key")), ""),
	]
	if cint(o.get("deliverect_enabled")):
		checks.append((_("Deliverect is off (one aggregator per outlet)"), False, _("Deliverect is on")))
	if http_get is None:
		def http_get(url):
			import requests

			return requests.get(url, timeout=10).status_code
	try:
		code = http_get(base)
		checks.append((_("Grubtech API host reachable"), True, f"HTTP {code}"))
	except Exception as e:
		checks.append((_("Grubtech API host reachable"), False, str(e)[:200]))
	ok = all(c[1] for c in checks)
	msg = (_("Ready. The keys are confirmed by Grubtech on the first menu push or order status update.") if ok
		   else _("Not ready: fix the items marked as failed."))
	return {"ok": ok, "checks": [{"label": a, "ok": b, "detail": c} for a, b, c in checks], "message": msg,
			"staging": "staging" in base}


@frappe.whitelist()
def test_grubtech():
	return check_grubtech(_admin_outlet().name)


# --------------------------------------------------------------------------- samples
def load_sample(platform):
	platform = (platform or "").lower()
	if platform not in SAMPLES:
		frappe.throw(_("Unknown sample {0}").format(platform))
	with open(os.path.join(SAMPLE_DIR, f"{platform}.json")) as fh:
		return json.load(fh)


@frappe.whitelist()
def sample(platform):
	"""A sample order for the replay box. SAMPLE-DISH-n become this outlet's first dishes (by name), so the replay
	actually creates an order; the store id becomes the outlet's."""
	o = _admin_outlet()
	payload = load_sample(platform)
	dishes = [d for d in frappe.get_all("RPOS Menu Item", filters={"disabled": 0, "available": 1},
										fields=["item", "item_name", "rate", "outlet"], order_by="item_name", limit=500)
			  if not d.outlet or d.outlet == o.name]
	if not dishes:
		frappe.throw(_("This outlet has no dishes yet"))
	for it in payload.get("items") or []:
		m = re.match(r"SAMPLE-DISH-(\d+)$", str(it.get("id") or ""))
		if m:
			d = dishes[(int(m.group(1)) - 1) % len(dishes)]
			it["id"], it["name"] = d.item, d.item_name
	payload["storeId"] = o.get("grubtech_store_id") or payload.get("storeId")
	return json.dumps(payload, indent=1, ensure_ascii=False)


# --------------------------------------------------------------------------- replay
def detect(payload):
	if not isinstance(payload, dict):
		return None
	if "channelOrderDisplayId" in payload or ("_id" in payload and "location" in payload):
		return "Deliverect"
	if "items" in payload and ("source" in payload or "displayId" in payload or "storeId" in payload):
		return "Grubtech"
	return None


def _missing_items(outlet, canon):
	from restaurant_pos.channels.orders import menu_item

	return [it.get("plu") or it.get("name") for it in canon.get("items") or [] if not menu_item(it.get("plu"), it.get("name"), outlet)]


def replay_payload(outlet, raw):
	"""-> dict. Never raises for a bad payload: the parse error is returned so the admin sees it."""
	try:
		payload = json.loads(raw) if isinstance(raw, str) else raw
	except ValueError as e:
		return {"ok": False, "stage": "json", "error": _("Not valid JSON: {0}").format(e)}
	provider = detect(payload)
	if not provider:
		return {"ok": False, "stage": "detect", "error": _("This is not a Grubtech or Deliverect order (no items / source / _id).")}
	original = payload.get("id") if provider == "Grubtech" else payload.get("_id")
	payload = dict(payload)
	test_id = "TEST-" + frappe.generate_hash(length=8) + "-" + str(original or "")[:40]
	try:
		if provider == "Grubtech":
			payload["id"] = test_id
			from restaurant_pos.channels.orders import modifier_names

			canon = core.normalize(payload, modifier_names(core.modifier_ids(payload)))
			missing = _missing_items(outlet, canon)
			result, order = grubtech.receive(payload, outlet, test=True)
		else:
			from restaurant_pos import integrations

			payload["_id"] = test_id
			canon = integrations.to_canonical(payload, outlet)
			missing = _missing_items(outlet, canon)
			result = integrations.receive_order(payload, outlet)
			order = frappe.db.get_value("RPOS Order", {"external_order_id": test_id}, "name")
	except Exception as e:
		frappe.db.rollback()
		return {"ok": False, "stage": "parse", "provider": provider, "error": f"{type(e).__name__}: {e}"}
	out = {"ok": bool(order), "provider": provider, "result": result, "order": order, "test_id": test_id,
		   "parsed": {k: canon.get(k) for k in ("channel", "display", "order_type", "customer_name", "phone", "address", "paid", "total")},
		   "items": [{"plu": i.get("plu"), "name": i.get("name"), "qty": i.get("qty"), "rate": i.get("rate"),
					  "modifiers": i.get("modifiers")} for i in canon.get("items") or []]}
	if missing:
		out["error"] = _("These items are not on this outlet's menu (match by Item code, then dish name): {0}").format(", ".join(map(str, missing)))
	if order:
		o = frappe.db.get_value("RPOS Order", order, ["net_total", "external_total", "external_note", "status", "end_customer"], as_dict=True)
		out["pos"] = o
	return out


@frappe.whitelist(methods=["POST"])
def replay(payload):
	o = _admin_outlet()
	res = replay_payload(o.name, payload)
	if res.get("order"):
		frappe.db.commit()
	return res
