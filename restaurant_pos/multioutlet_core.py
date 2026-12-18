"""Head office and multi-outlet rules (blueprint 3.1), free of Frappe so they can be unit tested. Glue: multioutlet.py.

Menu        which shared items an outlet sells and at what price (central menu on / off, outlet overrides).
Overrides   an outlet's price change within the allowed percent is live at once, above it head office approves.
Publishing  the overall result of a publication from each outlet's result.
Transfers   the steps of a stock transfer and what was short or damaged on receipt.
Roll-up     outlet figures summed by brand, region or zone.
Audit       which fields of a master record changed.
"""

MOVES = {
	"Requested": ("Approved", "Rejected", "Cancelled", "Dispatched"),
	"Approved": ("Dispatched", "Cancelled"),
	"Dispatched": ("Received", "Received with Variance"),
}

# fields never worth an audit line
NOISE = {"modified", "modified_by", "creation", "owner", "idx", "docstatus", "_user_tags", "_comments", "_assign", "_liked_by", "_seen",
		 "lft", "rgt", "old_parent", "naming_series"}


# --------------------------------------------------------------------------- menu
def sells(item_outlet, outlet, central_mode, row):
	"""Does `outlet` sell a menu item? item_outlet: the item's own outlet (empty = shared). row: the outlet's
	RPOS Outlet Menu row for the item, or None."""
	if item_outlet:
		return item_outlet == outlet
	if row and row.get("unavailable") and row.get("override_status") == "Active":
		return False
	if not central_mode:
		return not row or bool(row.get("listed", 1))
	return bool(row and row.get("listed"))


def price(central_rate, row):
	"""The outlet's price: its approved override when there is one, else the central price."""
	if row and row.get("override_status") == "Active" and float(row.get("rate") or 0) > 0:
		return float(row["rate"])
	return float(central_rate or 0)


def override_decision(central_rate, requested_rate, max_pct, allowed, unavailable=False):
	"""-> "Active" or "Pending Approval"; raises ValueError when the outlet may not override at all."""
	if not allowed:
		raise ValueError("this outlet may not change the central menu: head office allows it on the outlet")
	if unavailable:
		return "Active"  # taking an item off locally is an operational call (out of an ingredient, no equipment)
	c, r = float(central_rate or 0), float(requested_rate or 0)
	if r <= 0:
		return "Active"  # back to the central price
	if c <= 0:
		return "Pending Approval"
	return "Active" if abs(r - c) / c * 100 <= float(max_pct or 0) + 1e-9 else "Pending Approval"


def publication_status(results):
	"""results: each outlet's "Published" / "Failed"."""
	if not results:
		return "Failed"
	ok = sum(1 for r in results if r == "Published")
	return "Published" if ok == len(results) else "Failed" if ok == 0 else "Partly Failed"


# --------------------------------------------------------------------------- transfers
def move_problem(current, new):
	if new not in MOVES.get(current, ()):
		return f"a {current.lower()} transfer cannot become {new.lower()}"
	return None


def transfer_problem(from_outlet, to_outlet, from_company, to_company, lines):
	if from_outlet == to_outlet:
		return "choose two different outlets"
	if from_company != to_company:
		return "both outlets must belong to the same company (between companies use an inter-company invoice)"
	if not [x for x in lines if float(x.get("qty") or x.get("qty_requested") or 0) > 0]:
		return "add at least one item with a quantity"
	return None


def receive(lines):
	"""lines [{qty_sent, qty_received, rate}] -> lines with variance_qty and the totals.
	Receiving more than was sent is refused (count again)."""
	out, var_val, sent_val = [], 0.0, 0.0
	for x in lines:
		sent, got = float(x.get("qty_sent") or 0), float(x.get("qty_received") if x.get("qty_received") not in (None, "") else x.get("qty_sent") or 0)
		if got < 0 or got > sent + 1e-9:
			raise ValueError(f"{x.get('item_name') or x.get('item')}: received {got} but {sent} was sent")
		v = round(sent - got, 3)
		rate = float(x.get("rate") or 0)
		out.append(dict(x, qty_received=got, variance_qty=v))
		var_val += v * rate
		sent_val += sent * rate
	return {"lines": out, "variance_value": round(var_val, 2), "transfer_value": round(sent_val, 2),
			"status": "Received with Variance" if var_val > 0 or any(x["variance_qty"] > 0 for x in out) else "Received"}


# --------------------------------------------------------------------------- central procurement
def demand(lines):
	"""lines [{item, item_name, uom, outlet, qty, supplier, material_request}] -> per item totals with each outlet's part,
	sorted by supplier then item, for buying centrally."""
	by = {}
	for x in lines:
		k = x["item"]
		d = by.setdefault(k, {"item": k, "item_name": x.get("item_name") or k, "uom": x.get("uom"), "supplier": x.get("supplier"), "qty": 0.0,
							  "outlets": {}, "requests": []})
		d["qty"] += float(x.get("qty") or 0)
		d["outlets"][x.get("outlet")] = d["outlets"].get(x.get("outlet"), 0) + float(x.get("qty") or 0)
		if x.get("material_request") and x["material_request"] not in d["requests"]:
			d["requests"].append(x["material_request"])
	return sorted(by.values(), key=lambda d: (d["supplier"] or "~", d["item_name"]))


# --------------------------------------------------------------------------- roll-up
def rollup(rows, meta, level):
	"""rows [{outlet, <numbers>...}], meta {outlet: {brand, region, area_zone}}, level brand|region|area_zone|outlet ->
	[{key, outlets, <summed numbers>}]."""
	out = {}
	for r in rows:
		k = r["outlet"] if level == "outlet" else ((meta.get(r["outlet"]) or {}).get(level) or "")
		g = out.setdefault(k, {"key": k, "outlets": set()})
		g["outlets"].add(r["outlet"])
		for f, v in r.items():
			if f != "outlet" and isinstance(v, (int, float)):
				g[f] = g.get(f, 0) + v
	res = []
	for g in out.values():
		g["outlets"] = len(g["outlets"])
		res.append(g)
	return sorted(res, key=lambda g: -float(g.get("sales") or 0))


# --------------------------------------------------------------------------- audit
def _norm(v):
	if v in (None, ""):
		return ""
	if isinstance(v, float) and v.is_integer():
		return str(int(v))
	return str(v)


def diff(before, after, ignore=()):
	"""before/after: plain dicts of a record (child tables as lists of dicts) -> [(field, old, new)]. A child table
	shows as "n rows" when its rows changed."""
	if before is None:
		return [("created", "", after.get("name") or "")]
	out = []
	skip = NOISE | set(ignore)
	for k in sorted(set(before) | set(after)):
		if k in skip or k.startswith("_"):
			continue
		a, b = before.get(k), after.get(k)
		if isinstance(a, list) or isinstance(b, list):
			strip = lambda rows: [{x: _norm(y) for x, y in (r or {}).items() if x not in NOISE and x not in ("name", "parent", "parenttype", "parentfield")} for r in rows or []]  # noqa: E731
			if strip(a) != strip(b):
				out.append((k, f"{len(a or [])} rows", f"{len(b or [])} rows"))
			continue
		if _norm(a) != _norm(b):
			out.append((k, _norm(a), _norm(b)))
	return out


def diff_text(changes, limit=480):
	s = "; ".join(f"{f}: {o or '-'} -> {n or '-'}" for f, o, n in changes)
	return s if len(s) <= limit else s[: limit - 3] + "..."
