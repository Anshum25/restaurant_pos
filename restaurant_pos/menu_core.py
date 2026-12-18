"""Menu rules with no Frappe dependency, so they can be unit tested anywhere
(python -m unittest restaurant_pos.tests.test_menu_core).

menu_rules.py applies them to the database; the POS screen mirrors in_schedule() and channel_price() in JS so the
menu it shows matches what the server will accept.

* Schedules: a dish or a category can be limited to some weekdays and a time window (breakfast 06:00-11:30,
  late night 22:00-02:00). A window that ends before it starts runs past midnight and belongs to the day it starts.
* Channel prices: per dish and order channel, a fixed price, a markup % or "not sold on this channel".
* Yield: a material with a yield below 100% (onion 85% after peeling) is taken from stock in a larger, gross amount
  than the net amount that goes on the plate.
* Plates possible: how many plates the store can still make from a recipe (stock-based sold out).
* Combo recipes: a meal deal uses the recipes of the dishes in it.
* Category tree: subcategories, without loops.
"""

from datetime import time, timedelta
from decimal import ROUND_HALF_UP, Decimal

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
FULL_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
# order channels a dish can have its own price or availability on. "Online" = menus pushed to delivery platforms.
CHANNELS = ("Dine-in", "Takeaway", "Delivery", "QR", "Online")


# --------------------------------------------------------------------------- schedules
def parse_days(value):
	"""'Mon, tue,FRI' or ['Mon', 'Fri'] -> ('Mon', 'Fri') in week order. Empty -> () (every day).
	Raises ValueError for anything that is not a weekday."""
	if not value:
		return ()
	parts = value.split(",") if isinstance(value, str) else list(value)
	lookup = {d.lower(): d for d in DAYS}
	lookup.update({f.lower(): d for d, f in zip(DAYS, FULL_DAYS, strict=True)})
	out = set()
	for p in parts:
		p = str(p).strip()
		if not p:
			continue
		if p.lower() not in lookup:
			raise ValueError(p)
		out.add(lookup[p.lower()])
	return tuple(d for d in DAYS if d in out)


def days_text(days):
	"""('Mon', 'Tue') -> 'Mon,Tue' (stored form); () -> ''."""
	return ",".join(parse_days(days))


def minutes(t):
	"""Minutes after midnight of a Time value as Frappe hands it over (timedelta from the database, a time, or
	'HH:MM[:SS]'). None / '' -> None."""
	if t is None or t == "":
		return None
	if isinstance(t, timedelta):
		return int(t.total_seconds() // 60) % (24 * 60)
	if isinstance(t, time):
		return t.hour * 60 + t.minute
	parts = str(t).strip().split(":")
	if len(parts) < 2:
		raise ValueError(t)
	h, m = int(parts[0]), int(parts[1])
	if not (0 <= h <= 24 and 0 <= m < 60) or (h == 24 and m):
		raise ValueError(t)
	return (h * 60 + m) % (24 * 60) if h < 24 else 24 * 60


def in_schedule(days, t_from, t_to, weekday, now_min):
	"""Is something limited to `days` between `t_from` and `t_to` on sale at weekday `weekday` (0 = Monday),
	`now_min` minutes after midnight?

	No days = every day. No times = all day. Only a start = until midnight; only an end = from midnight.
	Start after end (22:00-02:00) = runs past midnight: 01:00 on Friday belongs to Thursday's window."""
	days = parse_days(days)
	f, t = minutes(t_from), minutes(t_to)

	def day_ok(wd):
		return not days or DAYS[wd % 7] in days

	if f is None and t is None:
		return day_ok(weekday)
	f = 0 if f is None else f
	t = 24 * 60 if t is None else t
	if f == t:
		return day_ok(weekday)
	if f < t:
		return day_ok(weekday) and f <= now_min < t
	# overnight window
	if now_min >= f:
		return day_ok(weekday)
	if now_min < t:
		return day_ok(weekday - 1)
	return False


def schedule_text(days, t_from, t_to):
	"""'Mon,Tue 06:00-11:30' for messages; '' when there is no limit."""
	d = ",".join(parse_days(days))
	f, t = minutes(t_from), minutes(t_to)
	span = f"{hhmm(f if f is not None else 0)}-{hhmm(t if t is not None else 24 * 60)}" if (f is not None or t is not None) else ""
	return " ".join(x for x in (d, span) if x)


def hhmm(m):
	"""Minutes after midnight -> 'HH:MM' (1440 -> '24:00')."""
	return f"{m // 60:02d}:{m % 60:02d}"


# --------------------------------------------------------------------------- channel prices
def channel_row(rows, channel):
	"""The row of `rows` ([{channel, rate, markup_percent, unavailable}]) for `channel`, or None."""
	for r in rows or ():
		if (r.get("channel") if isinstance(r, dict) else getattr(r, "channel", None)) == channel:
			return r
	return None


def round_money(x):
	"""Half-up to 2 decimals on the decimal value, not the binary float: 40.5 x 1.15 = 46.575 -> 46.58 (Python's
	round() gives 46.57). rpos_menu_rules.js rounds the same way, so the till shows the price the server charges."""
	return float(Decimal(f"{float(x):.12g}").quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _get(r, k):
	return (r.get(k) if isinstance(r, dict) else getattr(r, k, None)) or 0


def channel_price(base, rows, channel, is_portion=False):
	"""-> (price, sold_on_channel). `base` = the normal price of the line (the dish's price, or the portion's).

	A row with a fixed price replaces the dish's normal price (not a portion's: portions have their own prices,
	so only the markup applies to them). A markup % applies to the normal or portion price. Modifiers are never
	changed. No row for the channel = normal price."""
	base = float(base or 0)
	r = channel_row(rows, channel)
	if not r:
		return base, True
	if _get(r, "unavailable"):
		return base, False
	fixed = float(_get(r, "rate"))
	if fixed > 0 and not is_portion:
		return round_money(fixed), True
	markup = float(_get(r, "markup_percent"))
	if markup:
		return round_money(base * (1 + markup / 100.0)), True
	return base, True


def check_channel_rows(rows):
	"""Validate channel rows before saving; returns a list of error strings (empty = fine)."""
	errors, seen = [], set()
	for r in rows or ():
		ch = r.get("channel")
		if ch not in CHANNELS:
			errors.append(f"unknown channel {ch!r}")
			continue
		if ch in seen:
			errors.append(f"{ch} twice")
		seen.add(ch)
		if float(r.get("rate") or 0) < 0:
			errors.append(f"{ch}: negative price")
		if float(r.get("markup_percent") or 0) <= -100:
			errors.append(f"{ch}: markup must be above -100%")
	return errors


# --------------------------------------------------------------------------- yield
def check_yield(yield_pct):
	"""None/0 = 100 (no loss). Must be above 0 and at most 100."""
	y = float(yield_pct or 100)
	if not 0 < y <= 100:
		raise ValueError(yield_pct)
	return y


def gross_qty(net, yield_pct):
	"""Amount taken from stock to put `net` on the plate: 0.25 kg onion at 80% yield -> 0.3125 kg."""
	return float(net or 0) * 100.0 / check_yield(yield_pct)


def net_qty(gross, yield_pct):
	"""Amount that reaches the plate from `gross` taken from stock."""
	return float(gross or 0) * check_yield(yield_pct) / 100.0


# --------------------------------------------------------------------------- stock
def plates_possible(rows, stock):
	"""How many plates the store can make. `rows` [(material, qty per plate)], `stock` {material: qty on hand}.
	None when the recipe uses nothing (no limit known). Negative stock counts as none."""
	limits = []
	for item, qty in rows or ():
		qty = float(qty or 0)
		if qty <= 0:
			continue
		limits.append(max(float(stock.get(item) or 0), 0.0) / qty)
	return min(limits) if limits else None


def combo_recipe(components, recipes, stock_items=frozenset()):
	"""Raw materials of one combo: `components` [(item code, qty in the combo)], `recipes` {item code: [(material,
	qty per unit)]}. A component without a recipe that is a stock item itself (bottled water) is used as it is.
	-> sorted [(material, qty)]."""
	need = {}
	for code, qty in components or ():
		qty = float(qty or 0)
		if qty <= 0:
			continue
		rows = recipes.get(code)
		if rows:
			for mat, q in rows:
				need[mat] = need.get(mat, 0.0) + float(q or 0) * qty
		elif code in stock_items:
			need[code] = need.get(code, 0.0) + qty
	return sorted((m, round(q, 6)) for m, q in need.items() if round(q, 6) > 0)


# --------------------------------------------------------------------------- category tree
def ancestors(parents, name):
	"""[parent, grandparent, ...] of `name` in {category: parent}. Stops at a loop."""
	out, seen = [], {name}
	p = parents.get(name)
	while p and p not in seen:
		out.append(p)
		seen.add(p)
		p = parents.get(p)
	return out


def would_cycle(parents, name, new_parent):
	"""Would making `new_parent` the parent of `name` create a loop (or make it its own parent)?"""
	if not new_parent:
		return False
	return new_parent == name or name in ancestors(parents, new_parent)


def descendants(parents, root):
	"""`root` and every category below it, in {category: parent}."""
	children = {}
	for c, p in parents.items():
		if p:
			children.setdefault(p, []).append(c)
	out, stack = set(), [root]
	while stack:
		c = stack.pop()
		if c in out:
			continue
		out.add(c)
		stack.extend(children.get(c, ()))
	return out
