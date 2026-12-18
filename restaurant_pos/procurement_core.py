"""Procurement rules without Frappe: approval matrix, budgets, quotation comparison, supplier invoice matching,
duplicate invoices, price anomalies, supplier scores. Unit tested in tests/test_procurement_core.py; procurement.py is
the glue."""

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

ALL = ""  # a rule / budget with no category covers everything
EPS = 1e-9


def money(x):
	return float(Decimal(f"{float(x or 0):.12g}").quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _d(x):
	if x in (None, ""):
		return None
	return x if isinstance(x, date) else date.fromisoformat(str(x)[:10])


# --------------------------------------------------------------------------- approval matrix
def by_category(lines):
	"""[{category, qty, rate}] -> ({category or "": value}, total)."""
	out = {}
	for ln in lines:
		v = float(ln.get("qty") or 0) * float(ln.get("rate") or 0)
		k = ln.get("category") or ALL
		out[k] = out.get(k, 0) + v
	return {k: money(v) for k, v in out.items()}, money(sum(out.values()))


def manager_limits(rules, document):
	"""Rules [{document, category, up_to, enabled}] -> {category or "": highest limit} for one document type."""
	out = {}
	for r in rules:
		if r.get("document") != document or not int(r.get("enabled", 1) or 0):
			continue
		k = r.get("category") or ALL
		out[k] = max(out.get(k, 0), float(r.get("up_to") or 0))
	return out


def approval_problem(role, document, lines, rules, requester=None, approver=None):
	"""Can this person approve (Material Request) or place (Purchase Order) this? Returns an English reason or None.

	Admin: always. Manager: never their own request; every category in it must be within that category's Manager limit
	(a category without its own rule uses the "all purchases" rule), and the whole total within the "all purchases"
	rule when there is one. No rule at all = Admin only. Other roles: never."""
	if role == "Admin":
		return None
	if role != "Manager":
		return "Only a Manager or Admin can do this"
	if requester and requester == approver:
		return "Someone else must approve your own request"
	limits = manager_limits(rules, document)
	if not limits:
		return "Only an Admin can approve this: there is no approval rule for Managers"
	cats, total = by_category(lines)
	for cat, value in cats.items():
		limit = limits.get(cat, limits.get(ALL))
		if limit is None:
			return f"Only an Admin can approve {cat or 'these'} purchases"
		if value > limit + EPS:
			return f"{cat or 'The order'} comes to {value:.2f}, above the Manager limit of {limit:.2f}: an Admin must approve it"
	if ALL in limits and total > limits[ALL] + EPS:
		return f"The total of {total:.2f} is above the Manager limit of {limits[ALL]:.2f}: an Admin must approve it"
	return None


# --------------------------------------------------------------------------- budgets
def budget_status(budgets, spent, new):
	"""budgets {category or "": amount}, spent {category or "": already ordered this month}, new {category or "": this
	order}. -> [{category, budget, spent, new, over}] for every budget the order touches ("" = all purchases)."""
	out = []
	new_total = sum(new.values())
	for cat, amount in budgets.items():
		add = new_total if cat == ALL else new.get(cat, 0)
		if add <= 0:
			continue
		used = sum(spent.values()) if cat == ALL else spent.get(cat, 0)
		over = money(used + add - float(amount))
		out.append({"category": cat, "budget": money(amount), "spent": money(used), "new": money(add), "over": max(over, 0)})
	return out


# --------------------------------------------------------------------------- quotations
def compare_quotes(items, lines, today=None):
	"""items [{item, qty}], lines [{supplier, item, rate, available, valid_until, delivery_days}].
	-> {"items": {item: {"best": supplier or None, "rate": best rate, "offers": [(supplier, rate)] cheapest first}},
	    "suppliers": {supplier: {"covered": n, "total": value of what it covers, "full": covers every item}},
	    "split_total": cheapest per item, "best_full": (supplier, total) of the cheapest supplier quoting everything}
	Offers not available or past valid_until are left out; equal rates prefer the shorter delivery, then the name."""
	today = _d(today)
	want = {i["item"]: float(i.get("qty") or 0) for i in items}
	offers = {k: [] for k in want}
	for ln in lines:
		if ln.get("item") not in want or not int(ln.get("available", 1) or 0) or float(ln.get("rate") or 0) <= 0:
			continue
		if today and ln.get("valid_until") and _d(ln["valid_until"]) < today:
			continue
		offers[ln["item"]].append((float(ln["rate"]), int(ln.get("delivery_days") or 0), ln["supplier"]))
	res_items, sup = {}, {}
	split = 0.0
	for item, lst in offers.items():
		lst.sort()
		res_items[item] = {"best": lst[0][2] if lst else None, "rate": lst[0][0] if lst else None,
						   "offers": [(s, r) for r, _d2, s in lst]}
		if lst:
			split += lst[0][0] * want[item]
		for r, _d2, s in lst:
			x = sup.setdefault(s, {"covered": 0, "total": 0.0})
			x["covered"] += 1
			x["total"] += r * want[item]
	for x in sup.values():
		x["total"] = money(x["total"])
		x["full"] = x["covered"] == len(want)
	full = sorted((x["total"], s) for s, x in sup.items() if x["full"])
	return {"items": res_items, "suppliers": sup, "split_total": money(split),
			"best_full": (full[0][1], full[0][0]) if full else None}


# --------------------------------------------------------------------------- supplier invoices
def clean_invoice_no(s):
	"""'inv-00 12 ' -> 'INV0012': suppliers and typists differ in dashes, spaces and case, not in digits."""
	return re.sub(r"[^0-9A-Za-z]", "", str(s or "")).upper()


def duplicates(supplier, invoice_no, amount, invoice_date, existing, days=3):
	"""-> (exact, similar): existing invoices [{name, supplier, invoice_no, amount, invoice_date}] of the same supplier
	with the same number (exact), or a different number but the same amount within `days` days (similar)."""
	no = clean_invoice_no(invoice_no)
	d = _d(invoice_date)
	exact, similar = [], []
	for e in existing:
		if e.get("supplier") != supplier:
			continue
		if no and clean_invoice_no(e.get("invoice_no")) == no:
			exact.append(e["name"])
		elif (amount and abs(float(e.get("amount") or 0) - float(amount)) < 0.005 and d and e.get("invoice_date")
			  and abs((_d(e["invoice_date"]) - d).days) <= days):
			similar.append(e["name"])
	return exact, similar


def match_invoice(lines, qty_tol=0, rate_tol=0, header_net=None):
	"""Three-way match of one supplier invoice against the order (rate) and the delivery (received qty).
	lines [{item, item_name, ordered_rate, received_qty, invoiced_qty, invoiced_rate}].
	-> {"lines": [... + problems, amount, difference], "result": "Matched" | "Mismatch", "difference": value billed above
	what was received at the order rate, "net": sum of lines, "problems": [...]}.
	A line is wrong when it bills more than was received (beyond qty_tol %) or at a rate above the order (beyond
	rate_tol %). A lower price or a smaller quantity is fine. With header_net, the lines must add up to it (±0.05)."""
	out, problems = [], []
	net = diff = 0.0
	for ln in lines:
		q, r = float(ln.get("invoiced_qty") or 0), float(ln.get("invoiced_rate") or 0)
		rq, orate = float(ln.get("received_qty") or 0), float(ln.get("ordered_rate") or 0)
		p = []
		if q < 0 or r < 0:
			p.append("negative quantity or rate")
		if q > rq * (1 + float(qty_tol or 0) / 100) + EPS:
			p.append(f"billed {q:g}, received {rq:g}")
		if orate and r > orate * (1 + float(rate_tol or 0) / 100) + EPS:
			p.append(f"rate {r:.2f} above the order's {orate:.2f}")
		amount = money(q * r)
		expected = money(min(q, rq) * (min(r, orate) if orate else r))
		d = money(amount - expected)
		net += amount
		diff += max(d, 0)
		x = dict(ln, amount=amount, difference=max(d, 0), problems=p)
		out.append(x)
		problems += [f"{ln.get('item_name') or ln.get('item')}: {t}" for t in p]
	net = money(net)
	if header_net is not None and header_net != "" and abs(net - float(header_net)) > 0.05:
		problems.append(f"the lines add up to {net:.2f}, the invoice says {float(header_net):.2f}")
	return {"lines": out, "result": "Mismatch" if problems else "Matched", "difference": money(diff), "net": net, "problems": problems}


# --------------------------------------------------------------------------- prices and suppliers
def price_anomaly(rate, history, pct=10):
	"""A rate more than `pct` % above the average of recent rates -> {"average", "change"} else None."""
	h = [float(x) for x in history if float(x or 0) > 0]
	if not h or float(rate or 0) <= 0 or float(pct or 0) <= 0:
		return None
	avg = sum(h) / len(h)
	change = (float(rate) - avg) / avg * 100
	return {"average": money(avg), "change": round(change, 1)} if change > float(pct) + EPS else None


def supplier_score(on_time=None, fill=None, qc_pass=None, matched=None):
	"""0-100 from the shares (0-100) that are known: on-time 30%, fill rate 30%, quality 25%, invoices matched 15%."""
	parts = [(on_time, 30), (fill, 30), (qc_pass, 25), (matched, 15)]
	known = [(float(v), w) for v, w in parts if v is not None]
	if not known:
		return None
	return round(sum(v * w for v, w in known) / sum(w for _v, w in known), 1)
