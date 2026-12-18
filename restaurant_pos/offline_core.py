"""Offline billing (blueprint 3.3 / 10): rules shared by the till and the server, with no Frappe import so they
can be tested on their own.

When the internet drops, the till keeps selling from the menu it last loaded. Each sale is one "ticket" kept
on the till: the dishes, the table or order type, and the money taken. When the connection is back the till
sends its tickets and the server replays each one through the normal order -> kitchen -> bill -> payment
steps, so the invoice, VAT, stock and accounting are made exactly as for an online sale. The server's prices
win; any gap between what the till charged and what the server would charge is closed on the bill (a
discount, or the extra cash noted) and shown to a manager when it is more than the allowed tolerance."""

from datetime import datetime, timedelta

ORDER_TYPES = ("Dine-in", "Takeaway", "Delivery")
DIFF_REASON = "Offline price difference"
FUTURE_SLACK = timedelta(minutes=15)  # a till clock a little ahead of the server is not a reason to refuse


def _f(v):
	try:
		return float(v or 0)
	except (TypeError, ValueError):
		return 0.0


def r2(v):
	return round(_f(v) + 1e-9, 2)


def line_total(line):
	"""What the till charged for one line: (dish price + its add-ons) x quantity."""
	return r2(_f(line.get("qty")) * (_f(line.get("price")) + _f(line.get("modifier_amount"))))


def ticket_total(lines):
	return r2(sum(line_total(x) for x in lines or []))


def paid(payments):
	return r2(sum(_f(p.get("amount")) for p in payments or []))


def offline_no(device, seq):
	"""The number printed on the provisional receipt: which till, and its running count."""
	return f"OFF-{(device or 'TILL')[:8].upper()}-{int(seq):04d}"


def allowed_modes(modes, setting_text=""):
	"""Payment modes a till may take while offline. A card terminal that works on its own is allowed only when
	the manager lists it; with nothing listed, only cash, because nothing else can be checked offline."""
	listed = [x.strip() for x in (setting_text or "").splitlines() if x.strip()]
	if listed:
		return [m for m in modes if m.get("mode") in listed and not m.get("is_credit")]
	return [m for m in modes if m.get("is_cash")]


def may_bill(offline_since, now, max_hours):
	"""(ok, why): offline billing stops after `max_hours` without a connection (0 = no limit), so a till cannot
	run for days on old prices with nothing reaching the books."""
	if not max_hours or not offline_since:
		return True, ""
	if now - offline_since > timedelta(hours=max_hours):
		return False, f"offline for more than {max_hours} hours"
	return True, ""


def ticket_problem(t, now=None):
	"""Why a ticket sent by a till cannot be replayed at all, or "" when it can."""
	now = now or datetime.now()
	if not t.get("client_id"):
		return "the ticket has no id"
	if t.get("order_type") not in ORDER_TYPES:
		return "unknown order type"
	if t.get("order_type") == "Dine-in" and not t.get("table"):
		return "a dine-in ticket needs a table"
	lines = t.get("lines") or []
	if not lines:
		return "the ticket has no dishes"
	for x in lines:
		if not x.get("menu_item"):
			return "a dish on the ticket is missing"
		if _f(x.get("qty")) <= 0:
			return "a dish has no quantity"
	sold = parse_dt(t.get("sold_at"))
	if not sold:
		return "the ticket has no sale time"
	if sold - now > FUTURE_SLACK:
		return "the sale time is in the future: check the till's clock"
	pays = t.get("payments") or []
	if any(_f(p.get("amount")) < 0 for p in pays):
		return "a payment is negative"
	if pays and paid(pays) + 0.005 < ticket_total(lines):
		return "less money was taken than the till's total"
	return ""


def parse_dt(v):
	if isinstance(v, datetime):
		return v
	if not v:
		return None
	s = str(v).replace("T", " ").replace("Z", "")[:19]
	for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
		try:
			return datetime.strptime(s, fmt)
		except ValueError:
			continue
	return None


def replay_order(tickets):
	"""Oldest sale first, so tables and stock move in the order things really happened."""
	return sorted(tickets or [], key=lambda t: (str(t.get("sold_at") or ""), str(t.get("client_id") or "")))


def reconcile(server_total, taken, tolerance=0):
	"""How to close the gap between the server's bill and the money the till took.

	Returns {"discount": amount to take off the bill, "extra": money taken beyond the bill,
	"pay": amount to record as paid, "review": a manager should look, "why": text}."""
	server_total, taken = r2(server_total), r2(taken)
	diff = r2(server_total - taken)
	out = {"discount": 0.0, "extra": 0.0, "pay": server_total, "review": False, "why": ""}
	if abs(diff) < 0.005:
		return out
	if diff > 0:  # the server's prices are higher: the guest already paid the till's price
		out.update(discount=diff, pay=taken, why=f"server prices are {diff:.2f} higher than the till charged")
	else:
		out.update(extra=-diff, why=f"the till took {-diff:.2f} more than the server's bill")
	out["review"] = abs(diff) > r2(tolerance) + 0.005
	return out


def fit_payments(payments, amount, cash_modes=()):
	"""Payments that add up to `amount`: money above it comes off the cash lines first (change the till
	should have given), then off the last lines. Lines that end at 0 are dropped."""
	amount = r2(amount)
	rows = [dict(p, amount=r2(p.get("amount"))) for p in payments or []]
	excess = r2(sum(p["amount"] for p in rows) - amount)
	order = [i for i, p in enumerate(rows) if p.get("mode") in cash_modes] + [i for i, p in enumerate(rows) if p.get("mode") not in cash_modes][::-1]
	for i in order:
		if excess <= 0:
			break
		cut = min(rows[i]["amount"], excess)
		rows[i]["amount"] = r2(rows[i]["amount"] - cut)
		excess = r2(excess - cut)
	return [p for p in rows if p["amount"] > 0]


def discount_for(target_cut, gross, payable):
	"""A flat discount (on the dishes' total) that takes about `target_cut` off the payable amount. The bill's
	taxes and charges scale with the dishes, so the cut is spread by the bill's own payable / gross ratio."""
	if target_cut <= 0 or gross <= 0 or payable <= 0:
		return 0.0
	return min(r2(target_cut * gross / payable), r2(gross))
