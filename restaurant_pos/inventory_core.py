"""Inventory rules without Frappe: stock count variances and approval, lots and expiry, receiving quality checks,
stock issues (staff meals, complimentary, wastage). Unit tested in tests/test_inventory_core.py; inventory.py is the glue.
"""

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

QTY_EPS = 1e-9


def money(x):
	return float(Decimal(f"{float(x or 0):.12g}").quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def qty(x, places=6):
	return float(Decimal(f"{float(x or 0):.12g}").quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def _d(x):
	if x is None or x == "":
		return None
	if isinstance(x, date):
		return x
	return date.fromisoformat(str(x)[:10])


# --------------------------------------------------------------------------- stock count
def count_rows(rows):
	"""`rows` = [{item, system_qty, counted_qty (None = not counted), valuation_rate}]. Returns (rows with variance_qty and
	variance_value filled, totals). A row not counted keeps the system quantity (no variance): a count can cover part of
	the store. Totals: counted, shortage_value (negative), excess_value, net_value, abs_value, lines_with_variance."""
	out, t = [], {"counted": 0, "shortage_value": 0.0, "excess_value": 0.0, "net_value": 0.0, "abs_value": 0.0, "lines_with_variance": 0}
	for r in rows:
		r = dict(r)
		c = r.get("counted_qty")
		if c is None or c == "":
			r["variance_qty"], r["variance_value"] = 0.0, 0.0
		else:
			c = float(c)
			if c < 0:
				raise ValueError(f"Counted quantity of {r.get('item')} cannot be negative")
			t["counted"] += 1
			v = qty(c - float(r.get("system_qty") or 0))
			r["variance_qty"] = v
			r["variance_value"] = money(v * float(r.get("valuation_rate") or 0))
			if abs(v) > QTY_EPS:
				t["lines_with_variance"] += 1
			if r["variance_value"] < 0:
				t["shortage_value"] += r["variance_value"]
			else:
				t["excess_value"] += r["variance_value"]
		out.append(r)
	t["shortage_value"] = money(t["shortage_value"])
	t["excess_value"] = money(t["excess_value"])
	t["net_value"] = money(t["shortage_value"] + t["excess_value"])
	t["abs_value"] = money(t["excess_value"] - t["shortage_value"])
	return out, t


def approval_problem(role, abs_value, limit, submitted_by, approver):
	"""Who may approve a count. Admin: always. Manager: someone else's count, with total variance (shortages plus
	excesses, at cost) within `limit` (0 = Managers cannot approve). Others: never. Returns an English reason or None."""
	if role == "Admin":
		return None
	if role != "Manager":
		return "Only a Manager or Admin can approve a stock count"
	if submitted_by and submitted_by == approver:
		return "Another Manager or an Admin must approve your own count"
	if float(limit or 0) <= 0 or float(abs_value or 0) > float(limit):
		return "The variance is above what a Manager can approve: an Admin must approve it"
	return None


def variance_pct(variance_qty, system_qty):
	s = float(system_qty or 0)
	if abs(s) < QTY_EPS:
		return None
	return round(float(variance_qty or 0) / s * 100, 1)


# --------------------------------------------------------------------------- lots and expiry
def default_expiry(received, shelf_days):
	d = _d(received)
	n = int(shelf_days or 0)
	return d + timedelta(days=n) if d and n > 0 else None


def lots_remaining(lots, on_hand):
	"""How much of each lot is still in the store, assuming the oldest is used first (FIFO): the stock on hand is the
	newest lots. `lots` = [{name, received_on, qty}] of one item; returns {name: remaining qty}. Stock on hand above
	what the lots explain (opening stock, transfers) belongs to no lot."""
	left = max(float(on_hand or 0), 0)
	out = {}
	for lot in sorted(lots, key=lambda x: (_d(x.get("received_on")) or date.min, str(x.get("name") or "")), reverse=True):
		take = min(max(float(lot.get("qty") or 0), 0), left)
		out[lot["name"]] = qty(take)
		left -= take
	return out


def expiry_state(expiry, today, warn_days=3):
	"""-> (state, days_left): "Expired" (days_left < 0), "Expiring" (within warn_days, today included), "OK", or
	(None, None) without an expiry date."""
	e = _d(expiry)
	if not e:
		return None, None
	days = (e - _d(today)).days
	if days < 0:
		return "Expired", days
	if days <= int(warn_days or 0):
		return "Expiring", days
	return "OK", days


# --------------------------------------------------------------------------- receiving quality check
def qc_line(delivered, rejected=0, reject_reason=None, temperature=None, max_temp=None, temp_check=False, expiry=None,
			today=None, min_days=0):
	"""Check one received line. Returns {accepted, rejected, result, problems}; `problems` are English texts that
	stop the receipt (the caller translates them). Warnings are not used: a line either passes the rules or the
	receiver rejects the quantity.

	- rejected cannot be negative or more than delivered; a rejection needs a reason
	- temp_check: a temperature reading is required and must not be above max_temp (e.g. chilled 5, frozen -18)
	- min_days: the expiry date must be at least this many days away (when given)"""
	delivered = float(delivered or 0)
	rejected = float(rejected or 0)
	problems = []
	if delivered < 0:
		problems.append("Delivered quantity cannot be negative")
	if rejected < 0 or rejected > delivered + QTY_EPS:
		problems.append("Rejected quantity must be between 0 and the delivered quantity")
	if rejected > QTY_EPS and not (reject_reason or "").strip():
		problems.append("Give a reason for the rejected quantity")
	accepted = qty(max(delivered - max(rejected, 0), 0))
	if temp_check and accepted > QTY_EPS:
		if temperature is None or temperature == "":
			problems.append("Record the temperature on arrival")
		elif max_temp is not None and max_temp != "" and float(temperature) > float(max_temp):
			problems.append(f"Arrived at {float(temperature):g}°C, above the limit of {float(max_temp):g}°C: reject it")
	if expiry and accepted > QTY_EPS and int(min_days or 0) > 0 and today:
		left = (_d(expiry) - _d(today)).days
		if left < int(min_days):
			problems.append(f"Expires in {left} days; at least {int(min_days)} are required: reject it")
	if accepted <= QTY_EPS and delivered > 0:
		result = "Fail"
	elif rejected > QTY_EPS:
		result = "Partial"
	else:
		result = "Pass"
	return {"accepted": accepted, "rejected": qty(max(rejected, 0)), "result": result, "problems": problems}


# --------------------------------------------------------------------------- stock issues
ISSUE_PURPOSES = {
	# purpose: (account key in ksa.coa, Stock Entry Type)
	"Staff meal": ("staff_meals", "Staff Meal"),
	"Complimentary": ("complimentary", "Complimentary"),
	"Wastage": ("wastage", "Wastage"),
}


def merge_lines(lines):
	"""[(item, qty)] -> [(item, total qty)] in first-seen order, zero and negative lines dropped."""
	total, order = {}, []
	for item, q in lines:
		if not item or float(q or 0) <= 0:
			continue
		if item not in total:
			order.append(item)
			total[item] = 0.0
		total[item] += float(q)
	return [(i, qty(total[i])) for i in order]
