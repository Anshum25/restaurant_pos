"""CRM rules without Frappe: tags, coupons, campaign dates, guest value / churn, feedback links.

Everything here is plain Python so tests/test_crm_core.py runs without a bench. crm.py is the Frappe glue.
"""

import calendar
import hashlib
import hmac
import math
import re
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

MAX_TAG = 40
MAX_TAGS = 20


# --------------------------------------------------------------------------- tags
def parse_tags(text):
	"""'VIP, vegan ,  vip,Corporate' -> ['VIP', 'vegan', 'Corporate']: trimmed, inner spaces collapsed, duplicates
	dropped without regard to case (the first spelling stays), each cut to MAX_TAG characters, at most MAX_TAGS."""
	if isinstance(text, (list, tuple)):
		parts = text
	else:
		parts = re.split(r"[,\n;]", text or "")
	out, seen = [], set()
	for p in parts:
		t = re.sub(r"\s+", " ", str(p or "")).strip()[:MAX_TAG].strip()
		if t and t.lower() not in seen:
			seen.add(t.lower())
			out.append(t)
		if len(out) >= MAX_TAGS:
			break
	return out


def tags_text(tags):
	return ", ".join(parse_tags(tags))


def has_tag(text, tag):
	return bool(tag) and tag.strip().lower() in {t.lower() for t in parse_tags(text)}


# --------------------------------------------------------------------------- money
def money(x):
	return float(Decimal(f"{float(x or 0):.12g}").quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


# --------------------------------------------------------------------------- coupons
def clean_code(code):
	"""Codes are matched without regard to case or spaces: ' save 10 ' -> 'SAVE10'."""
	return re.sub(r"\s+", "", str(code or "")).upper()


def check_coupon_values(discount_type, value, max_discount=0, min_bill=0, max_uses=0, per_customer=0):
	"""Error text for a coupon definition that cannot work, else None."""
	if discount_type not in ("Percent", "Amount"):
		return "Choose Percent or Amount"
	v = float(value or 0)
	if v <= 0:
		return "The discount must be more than 0"
	if discount_type == "Percent" and v > 100:
		return "A percentage cannot be more than 100"
	for x in (max_discount, min_bill, max_uses, per_customer):
		if float(x or 0) < 0:
			return "Limits cannot be negative"
	return None


def coupon_problem(c, today, gross, uses_total=0, uses_customer=0, customer=None, outlet=None, walk_in=None):
	"""Why this coupon cannot be used on this bill (a short English text, translated by the caller), else None.
	`c` is a dict with the RPOS Coupon fields; usage counts are of paid bills only."""
	if not c:
		return "Coupon not found"
	if int(c.get("disabled") or 0):
		return "This coupon is switched off"
	if c.get("valid_from") and today < _d(c["valid_from"]):
		return "This coupon is not valid yet"
	if c.get("valid_to") and today > _d(c["valid_to"]):
		return "This coupon has expired"
	if c.get("outlet") and outlet and c["outlet"] != outlet:
		return "This coupon is for another outlet"
	if c.get("customer"):
		if not customer or customer == walk_in:
			return "This coupon is personal: choose the guest on the bill first"
		if customer != c["customer"]:
			return "This coupon belongs to another guest"
	max_uses = int(c.get("max_uses") or 0)
	if max_uses and uses_total >= max_uses:
		return "This coupon has been used up"
	per_customer = int(c.get("max_uses_per_customer") or 0)
	if per_customer:
		if not customer or customer == walk_in:
			return "This coupon is limited per guest: choose the guest on the bill first"
		if uses_customer >= per_customer:
			return "This guest has already used this coupon"
	if float(c.get("min_bill") or 0) and float(gross or 0) < float(c["min_bill"]):
		return "The bill is below this coupon's minimum"
	return None


def coupon_discount(c, gross):
	"""-> (discount_type, discount_value) to put on the bill. A percentage over its cap becomes the capped amount;
	an amount is never more than the bill."""
	gross = float(gross or 0)
	v = float(c.get("discount_value") or 0)
	cap = float(c.get("max_discount") or 0)
	if c.get("discount_type") == "Percent":
		if cap and gross * v / 100 > cap:
			return "Amount", money(cap)
		return "Percent", v
	amount = min(v, gross)
	if cap:
		amount = min(amount, cap)
	return "Amount", money(amount)


# --------------------------------------------------------------------------- campaign dates
def _d(x):
	if isinstance(x, date):
		return x
	return date.fromisoformat(str(x)[:10])


def occurrence(event, year):
	"""The date of a yearly event in `year`; 29 February falls on 28 February in other years."""
	e = _d(event)
	day = min(e.day, calendar.monthrange(year, e.month)[1])
	return date(year, e.month, day)


def next_occurrence(event, today):
	today = _d(today)
	d = occurrence(event, today.year)
	return d if d >= today else occurrence(event, today.year + 1)


def due_for_event(event, today, days_before=0):
	"""-> the occurrence date if a message for this birthday / anniversary goes out today, else None.
	Sent `days_before` days ahead (0 = on the day)."""
	if not event:
		return None
	today = _d(today)
	target = today + timedelta(days=max(int(days_before or 0), 0))
	d = next_occurrence(event, target)
	return d if d == target else None


def fill(template, values):
	"""'{name}, enjoy {coupon}' with values; unknown {fields} are left as they are, so a typo never breaks a send."""
	return re.sub(r"\{(\w+)\}", lambda m: str(values[m.group(1)]) if m.group(1) in values and values[m.group(1)] is not None
				  else m.group(0), template or "")


# --------------------------------------------------------------------------- guest value and churn
ACTIVE, NEW, AT_RISK, LAPSED = "Active", "New", "At risk", "Lapsed"
DEFAULT_GAP = 30  # days expected between visits for a guest seen only once
REMAINING_YEARS = {NEW: 1.0, ACTIVE: 2.0, AT_RISK: 0.5, LAPSED: 0.0}


def guest_metrics(visits, today, default_gap=DEFAULT_GAP):
	"""`visits` = [(date, spend)] of one guest (one entry per visit, any order). Returns:
	visits, spend, avg_spend, first, last, days_since, avg_gap (days, None with one visit), status, per_year,
	annual_value and clv.

	status  New      one visit in the last `default_gap` days
	        Active   last visit within 2x the guest's usual gap (min 30 days)
	        At risk  within 4x (min 90 days)
	        Lapsed   longer than that
	per_year      visits a year over the time we have known the guest (at least 90 days counted)
	annual_value  avg_spend x per_year
	clv           spend so far + annual_value x the years we can still expect (New 1, Active 2, At risk 0.5, Lapsed 0)
	"""
	today = _d(today)
	rows = sorted((_d(d), float(s or 0)) for d, s in visits or [] if d)
	if not rows:
		return None
	days = sorted({d for d, _s in rows})
	n = len(rows)
	spend = sum(s for _d2, s in rows)
	first, last = days[0], days[-1]
	since = max((today - last).days, 0)
	gaps = [(b - a).days for a, b in zip(days, days[1:])]
	avg_gap = sum(gaps) / len(gaps) if gaps else None
	usual = avg_gap or default_gap
	if n == 1 and since <= default_gap:
		status = NEW
	elif since <= max(2 * usual, 30):
		status = ACTIVE
	elif since <= max(4 * usual, 90):
		status = AT_RISK
	else:
		status = LAPSED
	known_days = max((today - first).days, 90)
	per_year = n / known_days * 365
	avg = spend / n
	annual = avg * per_year
	return {
		"visits": n, "spend": money(spend), "avg_spend": money(avg), "first": first, "last": last, "days_since": since,
		"avg_gap": round(avg_gap, 1) if avg_gap is not None else None, "status": status, "per_year": round(per_year, 2),
		"annual_value": money(annual), "clv": money(spend + annual * REMAINING_YEARS[status]),
	}


def segment(m, top_spend=None):
	"""A plain-language segment from guest_metrics: VIP (Active and in the top spenders), Loyal (Active, 5+ visits),
	Regular (Active), New, At risk, Lapsed. `top_spend` = the spend that puts a guest in the top 10%."""
	if not m:
		return None
	if m["status"] != ACTIVE:
		return m["status"]
	if top_spend and m["spend"] >= top_spend and m["visits"] >= 2:
		return "VIP"
	if m["visits"] >= 5:
		return "Loyal"
	return "Regular"


def percentile(values, pct):
	"""The value at `pct` (0-100) of a list, nearest rank; None for an empty list."""
	v = sorted(values)
	if not v:
		return None
	k = max(min(math.ceil(pct / 100 * len(v) - 1e-9) - 1, len(v) - 1), 0)
	return v[k]


# --------------------------------------------------------------------------- feedback link
def feedback_key(secret, bill):
	"""A short signature so only the person holding the receipt can rate that bill."""
	return hmac.new(str(secret).encode(), f"rpos-feedback:{bill}".encode(), hashlib.sha256).hexdigest()[:20]


def feedback_key_ok(secret, bill, key):
	return bool(key) and hmac.compare_digest(feedback_key(secret, bill), str(key))


def check_rating(x, required=True):
	"""1..5 or None (when not required and empty). ValueError otherwise."""
	if x in (None, "", 0, "0"):
		if required:
			raise ValueError("Choose 1 to 5 stars")
		return None
	try:
		r = int(x)
	except (TypeError, ValueError):
		raise ValueError("Choose 1 to 5 stars") from None
	if not 1 <= r <= 5:
		raise ValueError("Choose 1 to 5 stars")
	return r


# --------------------------------------------------------------------------- credit
def credit_over(limit, outstanding, new_credit):
	"""How much a new credit sale goes over the customer's limit (0 = within it, or no limit set)."""
	limit = float(limit or 0)
	if limit <= 0:
		return 0
	return max(money(float(outstanding or 0) + float(new_credit or 0) - limit), 0)
