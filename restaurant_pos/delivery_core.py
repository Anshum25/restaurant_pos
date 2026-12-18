"""Delivery rules without Frappe (unit tested in tests/test_delivery_core.py); delivery.py is the glue. Blueprint 4.4."""

import math
import re
import secrets
from datetime import datetime

OPEN = ("Waiting", "Assigned", "Picked Up", "Out for Delivery", "Failed")
DONE = ("Delivered", "Returned", "Cancelled")
MOVES = {
	"Waiting": ("Assigned", "Cancelled"),
	"Assigned": ("Picked Up", "Waiting", "Cancelled"),
	"Picked Up": ("Out for Delivery", "Returned"),
	"Out for Delivery": ("Delivered", "Failed"),
	"Failed": ("Out for Delivery", "Returned"),
}
STAMP = {"Assigned": "assigned_at", "Picked Up": "picked_at", "Out for Delivery": "dispatched_at", "Delivered": "delivered_at",
		 "Failed": "closed_at", "Returned": "closed_at", "Cancelled": "closed_at"}


def km_between(lat1, lng1, lat2, lng2):
	"""Great-circle distance in km (haversine); None when a point is missing."""
	if None in (lat1, lng1, lat2, lng2) or not any(float(x or 0) for x in (lat1, lng1)) or not any(float(x or 0) for x in (lat2, lng2)):
		return None
	r = 6371.0
	p1, p2 = math.radians(float(lat1)), math.radians(float(lat2))
	dp, dl = p2 - p1, math.radians(float(lng2) - float(lng1))
	a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
	return round(2 * r * math.asin(math.sqrt(a)), 2)


def _norm(s):
	return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", str(s or "").lower())).strip()


def _areas(text):
	return [_norm(x) for x in re.split(r"[\n,;]+", text or "") if _norm(x)]


def in_area(address_text, localities):
	"""Is one of the zone's areas (district, city, postcode) a whole word or phrase of the address?"""
	addr = f" {_norm(address_text)} "
	return any(f" {a} " in addr for a in _areas(localities))


def pick_zone(zones, address_text="", km=None):
	"""zones [{name, enabled, priority, max_km, localities}] -> the first zone (by priority, then nearest radius) that
	serves the address: within max_km when the distance is known, or one of its areas named in the address."""
	ok = []
	for z in zones:
		if not int(z.get("enabled", 1) or 0):
			continue
		by_km = float(z.get("max_km") or 0) > 0 and km is not None and float(km) <= float(z["max_km"])
		if by_km or in_area(address_text, z.get("localities")):
			ok.append(z)
	ok.sort(key=lambda z: (int(z.get("priority") or 0), float(z.get("max_km") or 0) or 1e9))
	return ok[0] if ok else None


def charge_for(zone, order_value):
	"""-> {charge, free, problem}: the zone's charge, nothing from its free-delivery value, a problem under its minimum."""
	if not zone:
		return {"charge": 0.0, "free": False, "problem": None}
	v = float(order_value or 0)
	if float(zone.get("min_order") or 0) and v + 1e-9 < float(zone["min_order"]):
		return {"charge": float(zone.get("delivery_charge") or 0), "free": False,
				"problem": f"The minimum order for {zone.get('zone_name') or 'this area'} is {float(zone['min_order']):.2f}"}
	free = bool(float(zone.get("free_above") or 0) and v + 1e-9 >= float(zone["free_above"]))
	return {"charge": 0.0 if free else round(float(zone.get("delivery_charge") or 0), 2), "free": free, "problem": None}


def move_problem(current, new):
	if current == new:
		return f"Already {new}"
	if new not in MOVES.get(current, ()):
		return f"A delivery that is {current} cannot become {new}"
	return None


def proof_code():
	return f"{secrets.randbelow(10000):04d}"


def proof_problem(mode, method, code=None, expected=None, photo=None, received_by=None, manager=False):
	"""mode: Settings.delivery_proof (None / Customer code / Code or photo). A manager may confirm without proof."""
	if manager and method == "Manager confirmed":
		return None
	if method == "Customer code":
		if not code or str(code).strip() != str(expected or ""):
			return "The customer's code is not right"
		return None
	if mode == "Customer code":
		return "Ask the customer for their 4-digit code"
	if method == "Photo":
		return None if photo else "Take a photo at the door"
	if mode == "Code or photo":
		return "Enter the customer's code or take a photo at the door"
	if method == "Recipient name" and not (received_by or "").strip():
		return "Write who received it"
	return None


def _dt(x):
	if not x:
		return None
	return x if isinstance(x, datetime) else datetime.fromisoformat(str(x)[:19])


def minutes(start, end):
	s, e = _dt(start), _dt(end)
	return None if not (s and e) else max(int((e - s).total_seconds() // 60), 0)


def is_late(ordered_at, delivered_at, promised_minutes):
	m = minutes(ordered_at, delivered_at)
	return bool(m is not None and promised_minutes and m > int(promised_minutes))


def suggest_rider(riders):
	"""riders [{name, open, delivered_today}] (active, on shift) -> the one with the fewest open deliveries, then the
	fewest deliveries today: a fair spread of work."""
	if not riders:
		return None
	return sorted(riders, key=lambda r: (int(r.get("open") or 0), int(r.get("delivered_today") or 0), r["name"]))[0]["name"]
