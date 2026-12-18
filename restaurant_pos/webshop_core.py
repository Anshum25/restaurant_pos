"""Website and kiosk ordering rules (blueprint 3.3 / 4.3), free of Frappe so they can be unit tested. Glue: webshop.py.

Open        whether the outlet takes website orders now (hours may run past midnight).
Time        the earliest time an order can be wanted for, and a wanted time is checked against it and the hours.
Guest       a name and a mobile number are needed; delivery needs an address.
Throttle    at most N website orders per 15 minutes so the kitchen is not flooded.
Tracking    what the guest sees: received, accepted, preparing, ready, out for delivery, completed, cancelled.
"""

import re
from datetime import datetime, time, timedelta

TYPES = {"Takeaway and delivery": ("Takeaway", "Delivery"), "Takeaway only": ("Takeaway",), "Delivery only": ("Delivery",)}


def _t(v):
	if v in (None, ""):
		return None
	if isinstance(v, time):
		return v
	if isinstance(v, timedelta):
		s = int(v.total_seconds()) % 86400
		return time(s // 3600, s % 3600 // 60)
	h, m, *_rest = (str(v).split(":") + ["0"])[:3]
	return time(int(h), int(m))


def is_open(now, open_from, open_to):
	"""now: datetime. Empty hours = always open; from > to runs past midnight (e.g. 12:00 to 02:00)."""
	a, b = _t(open_from), _t(open_to)
	if not a or not b or a == b:
		return True
	n = now.time()
	return a <= n < b if a < b else (n >= a or n < b)


def earliest(now, lead_minutes):
	t = now + timedelta(minutes=int(lead_minutes or 0))
	return t.replace(second=0, microsecond=0)


def wanted_problem(wanted, now, lead_minutes, open_from, open_to, max_days=2):
	"""None when `wanted` (datetime or None = as soon as possible) is fine."""
	if wanted is None:
		return None if is_open(now, open_from, open_to) else "we are closed now: choose a time when we are open"
	if wanted < earliest(now, lead_minutes) - timedelta(minutes=1):
		return f"the earliest time is in {int(lead_minutes or 0)} minutes"
	if wanted > now + timedelta(days=max_days):
		return f"orders can be placed up to {max_days} days ahead"
	if not is_open(wanted, open_from, open_to):
		return "we are closed at that time"
	return None


def mobile_ok(phone):
	d = re.sub(r"\D", "", str(phone or ""))
	return 9 <= len(d) <= 15


def guest_problem(order_type, allowed, name, phone, address=None):
	if order_type not in allowed:
		return f"{order_type.lower()} orders are not taken online"
	if not (name or "").strip():
		return "enter your name"
	if not mobile_ok(phone):
		return "enter a valid mobile number"
	if order_type == "Delivery" and not ((address or {}).get("line") or "").strip():
		return "enter the delivery address"
	return None


def throttle_problem(recent, limit):
	if int(limit or 0) > 0 and int(recent or 0) >= int(limit):
		return "we are very busy right now: please try again in a few minutes"
	return None


def pay_choice(setting, asked):
	"""-> "later" (at pickup / on delivery) or "link" (a payment link once accepted)."""
	if setting == "Payment link after accepting":
		return "link"
	if setting == "Either (guest chooses)":
		return "link" if asked == "link" else "later"
	return "later"


def track_state(order_status, needs_accept_pending, kot_statuses, delivery_status, order_type, collected=False):
	"""The guest's view of an order."""
	if order_status == "Cancelled":
		return "Cancelled"
	if needs_accept_pending:
		return "Received"
	if order_type == "Delivery" and delivery_status:
		if delivery_status == "Delivered":
			return "Completed"
		if delivery_status in ("Picked Up", "Out for Delivery"):
			return "Out for delivery"
		if delivery_status in ("Failed", "Returned"):
			return "Delivery problem"
	live = [s for s in kot_statuses if s != "Cancelled"]
	if collected or (live and all(s == "Served" for s in live)):
		return "Completed" if order_type != "Delivery" else "Ready"
	if live and all(s in ("Ready", "Served") for s in live):
		return "Ready"
	if any(s in ("Preparing", "Ready") for s in live):
		return "Preparing"
	return "Accepted" if live else "Received"


def parse_wanted(v):
	if not v:
		return None
	s = str(v).replace("T", " ")[:16]
	return datetime.strptime(s, "%Y-%m-%d %H:%M")
