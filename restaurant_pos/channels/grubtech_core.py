"""Pure Grubtech helpers (no Frappe import, unit-tested without a bench).

Source: docs.grubtech.io POS Suite reference (read 2026-12-03):
  * POS webhook  POST {pos}/orders                       new order, answer 200 {id, externalReferenceId}
                 POST {pos}/orders/{id}/cancelled        body {cancellationReason|reason, note, timestamp}
  * POS -> GT    POST /commonpos/v1/{service-id}/orders/{id}/accept   {acceptedAt, externalReferenceId}
                      .../reject {reason: OUT_OF_ITEMS|INVALID_ITEMS|OTHER, note}
                      .../cancel {reason: OUT_OF_ITEMS|RESTAURANT_TOO_BUSY|OTHER, note}
                      .../started  .../prepared  .../dispatched  .../completed   (no body)
  * Menu         POST /menu/v2/items, POST /menu/v2/items/availabilities
  * Auth         X-API-KEY header both ways. Money = integer minor units {amount, currencyCode}.
  * Accept within 90 seconds or Grubtech auto-accepts. Payloads gain fields over time: read tolerantly.
Not documented, so read defensively and marked TODO(GRUBTECH-CONFIRM):
  * whether item price.unitPrice already includes the modifiers' prices
  * the modifier "name" (only "id" is documented; our ids are MOD::<row>, resolved in the POS)
"""

import uuid
from datetime import datetime, timezone

ACCEPTED, READY, FINALIZED, CANCELLED, FAILED = 20, 70, 90, 110, 120

DIGITS = {"KWD": 3, "BHD": 3, "OMR": 3, "JOD": 3, "TND": 3, "IQD": 3}

ORDER_TYPES = {
	"DELIVERY_BY_FOOD_AGGREGATOR": "Delivery",
	"DELIVERY_BY_RESTAURANT": "Delivery",
	"PICK_UP": "Takeaway",
	"DINE_IN": "Takeaway",  # no table from the aggregator: treated as a counter order
}

CHANNEL_NAMES = {
	"hungerstation": "HungerStation", "jahez": "Jahez", "keeta": "Keeta", "thechefz": "The Chefz",
	"the chefz": "The Chefz", "mrsool": "Mrsool", "toyou": "ToYou", "noon": "noon", "noonfood": "noon",
	"careem": "Careem", "talabat": "talabat", "ninja": "Ninja", "deliveroo": "Deliveroo",
}


def money(m):
	"""{amount: 5200, currencyCode: "SAR"} -> 52.0"""
	if not isinstance(m, dict):
		return 0.0
	try:
		amount = float(m.get("amount") or 0)
	except (TypeError, ValueError):
		return 0.0
	return amount / (10 ** DIGITS.get(str(m.get("currencyCode") or "").upper(), 2))


def minor(value, currency="SAR"):
	return int(round(float(value or 0) * 10 ** DIGITS.get(str(currency).upper(), 2)))


def channel_name(source):
	raw = str((source or {}).get("name") or "").strip()
	if not raw:
		return "Grubtech"
	return CHANNEL_NAMES.get(raw.lower().replace("_", " ").replace("-", " "), CHANNEL_NAMES.get(raw.lower().replace(" ", ""), raw.title()))


def _modifiers(mods, depth=0):
	"""-> ([(id, name or None, qty)], price of the modifiers for ONE unit of the item)"""
	out, price = [], 0.0
	for m in mods or []:
		if not isinstance(m, dict):
			continue
		q = int(m.get("quantity") or 1)
		out.append((m.get("id"), m.get("name"), q))
		p = m.get("price") or {}
		price += money(p.get("unitPrice")) * q if p.get("unitPrice") else money(p.get("totalPrice"))
		if depth < 1:  # Grubtech: at most two levels
			sub, sp = _modifiers(m.get("modifiers"), depth + 1)
			out += sub
			price += sp
	return out, price


def mod_label(mod_id, name, qty, names=None):
	label = name or (names or {}).get(mod_id) or str(mod_id or "").split("::")[-1]
	return (f"{qty}x " if qty > 1 else "") + label


def normalize(payload, names=None):
	"""Grubtech order -> the canonical order of channels/orders.py. `names` maps modifier ids to names."""
	items = []
	for it in payload.get("items") or []:
		qty = float(it.get("quantity") or 1)
		price = it.get("price") or {}
		unit = money(price.get("unitPrice"))
		if not unit and price.get("totalPrice"):
			unit = money(price.get("totalPrice")) / qty
		mods, mod_price = _modifiers(it.get("modifiers"))
		# TODO(GRUBTECH-CONFIRM): we assume unitPrice excludes modifiers. A wrong guess only shows up as the
		# "platform total differs" note on the order, never as a lost order.
		items.append({
			"plu": it.get("id"), "name": it.get("name"), "qty": qty, "rate": round(unit + mod_price, 4),
			"modifiers": [mod_label(i, n, q, names) for i, n, q in mods], "note": it.get("instructions") or "",
		})
	cust = payload.get("customer") or {}
	dlv = payload.get("delivery") or {}
	loc = dlv.get("location") or {}
	pay = payload.get("payment") or {}
	charges = pay.get("charges") or {}
	note = [payload.get("instructions"), dlv.get("notes")]
	sched = (payload.get("scheduledOrder") or {}).get("scheduleTimestamp")
	if sched:
		note.insert(0, f"Scheduled for {sched}")
	name = cust.get("name") if cust.get("name") and cust.get("name") != "Unknown" else dlv.get("receiverName")
	return {
		"ext_id": payload.get("id"),
		"display": payload.get("displayId") or (payload.get("source") or {}).get("uniqueOrderId"),
		"channel": channel_name(payload.get("source")),
		"order_type": ORDER_TYPES.get(str(payload.get("type") or "").upper(), "Delivery"),
		"guests": 1,
		"customer_name": name,
		"phone": cust.get("contactNumber") or dlv.get("receiverMobileNumber"),
		"address": loc.get("address"),
		"note": "\n".join(x for x in note if x),
		"paid": str(pay.get("status") or "").upper() in ("PREPAID", "FOC"),
		"total": money(charges.get("total")) if charges.get("total") else None,
		"store_id": payload.get("storeId"),
		"items": items,
	}


def modifier_ids(payload):
	ids = []
	for it in payload.get("items") or []:
		mods, _ = _modifiers(it.get("modifiers"))
		ids += [i for i, _n, _q in mods if i]
	return ids


def status_calls(prev, code, order_type, receipt=None, reason=None, now=None):
	"""Which Grubtech calls to make to move an order from `prev` to `code` (canonical codes).
	Grubtech rejects skipped states, so the missing steps in between are sent too."""
	now = now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
	if code == FAILED:
		return [("reject", {"reason": "INVALID_ITEMS", "note": (reason or "")[:250]})]
	if code == CANCELLED:
		if prev < ACCEPTED:
			return [("reject", {"reason": "OTHER", "note": (reason or "Rejected in the POS")[:250]})]
		return [("cancel", {"reason": "OTHER", "note": (reason or "Cancelled in the POS")[:250]})]
	calls = []
	if prev < ACCEPTED <= code:
		calls += [("accept", {"acceptedAt": now, "externalReferenceId": receipt or ""}), ("started", None)]
	if prev < READY <= code:
		calls.append(("prepared", None))
	if prev < FINALIZED <= code:
		if order_type == "Delivery":
			calls.append(("dispatched", None))
		calls.append(("completed", None))
	return calls


def _ml(en, ar=None):
	"""Every text carries the same locales: Grubtech refuses a dish in en-us + ar-ae whose modifier group is en-us only
	("modifier group template has missing local"). No Arabic text -> the English one."""
	return {"translations": {"en-us": en or "", "ar-ae": ar or en or ""}}


def drop_negative(items, groups):
	"""Grubtech refuses prices below 0 (e.g. a "No rice -2" modifier). Leave those dishes / modifiers out, drop groups
	left empty and their links on dishes. -> (items, groups, skipped names). Inputs are not changed."""
	g = lambda o, k, d=None: o.get(k, d) if isinstance(o, dict) else getattr(o, k, d)  # noqa: E731
	skipped = [g(i, "item_name") or g(i, "item") for i in items if float(g(i, "rate") or 0) < 0]
	out_groups, kept = [], set()
	for grp in groups:
		opts = [m for m in (g(grp, "options") or []) if float(g(m, "price") or 0) >= 0]
		skipped += [g(m, "name") for m in (g(grp, "options") or []) if float(g(m, "price") or 0) < 0]
		if opts:
			out_groups.append({"name": g(grp, "name"), "min": g(grp, "min"), "max": g(grp, "max"), "options": opts})
			kept.add(g(grp, "name"))
	out_items = []
	for i in items:
		if float(g(i, "rate") or 0) < 0:
			continue
		row = dict(i)
		row["groups"] = [x for x in (g(i, "groups") or []) if x in kept]
		out_items.append(row)
	return out_items, out_groups, skipped


def menu_payload(store_id, integration_id, currency, items, groups, request_id=None):
	"""POS menu -> POST /menu/v2/items. `items`/`groups` come from channels.orders.menu_rows (plain dicts work too).
	Menus (categories, hours) are then built in Grub Center from these items."""
	g = lambda o, k, d=None: o.get(k, d) if isinstance(o, dict) else getattr(o, k, d)  # noqa: E731
	out_items, out_groups = [], []
	for i in items:
		row = {
			"id": g(i, "item"), "name": _ml(g(i, "item_name"), g(i, "item_name_ar")),
			"description": _ml(g(i, "description") or g(i, "item_name"), g(i, "item_name_ar")),
			"priceInfo": {"price": minor(g(i, "rate"), currency)},
			"maxPermitted": 99,  # TODO(GRUBTECH-CONFIRM): meaning of item-level maxPermitted is not documented
			"type": "ITEM",
			"classifications": ["NON_VEG" if g(i, "food_type") == "Non-Veg" else "VEG"],
			"modifierGroups": [{"id": f"MG::{x}"} for x in (g(i, "groups") or [])],
			"availability": "AVAILABLE" if int(g(i, "available", 1) or 0) else "UNAVAILABLE",
		}
		if g(i, "image_url"):
			row["imageUrl"] = g(i, "image_url")
		# Calories are not sent: the docs say energyInfo.unit "kcal", but the staging API rejects "kcal" with
		# "must be a valid energyUnit". nutritionalInfo is optional. TODO(GRUBTECH-CONFIRM): the accepted unit value.
		out_items.append(row)
	for grp in groups:
		ids = []
		for m in g(grp, "options") or []:
			mid = f"MOD::{g(m, 'id')}"
			ids.append(mid)
			out_items.append({
				"id": mid, "name": _ml(g(m, "name")), "description": _ml(g(m, "name")),
				"priceInfo": {"price": minor(g(m, "price"), currency)}, "maxPermitted": 1, "type": "MODIFIER",
				"classifications": ["VEG"], "availability": "AVAILABLE",
			})
		out_groups.append({"id": f"MG::{g(grp, 'name')}", "name": _ml(g(grp, "name")),
						   "quantityInfo": {"minPermitted": int(g(grp, "min") or 0), "maxPermitted": int(g(grp, "max") or len(ids))},
						   "modifiers": ids})
	return {"externalRequestId": request_id or str(uuid.uuid4()), "integrationId": integration_id or "",
			"storeId": store_id, "currencyCode": currency, "items": out_items, "modifierGroups": out_groups}


def availability_payload(integration_id, item_code, store_id, available, request_id=None):
	return {"externalRequestId": request_id or str(uuid.uuid4()), "integrationId": integration_id or "",
			"itemAvailability": [{"itemId": item_code, "storeIds": [store_id],
								  "availability": "AVAILABLE" if available else "UNAVAILABLE"}]}
