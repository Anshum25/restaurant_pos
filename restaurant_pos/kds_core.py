"""Kitchen display, tokens and printer routing rules (blueprint 3.3 / 3.4), free of Frappe so they can be unit tested.
Glue: kds.py.

Item status  each dish on a ticket moves Queued -> Preparing -> Ready -> Served; the ticket's status follows its
             dishes, and an order line (which may be on several tickets, e.g. a combo) follows its slowest dish.
Order        rush tickets first, then held-and-fired by fire time, then oldest first.
Tokens       a daily number per outlet for takeaway / pickup orders; preparing until every ticket is ready.
Printing     which printers a document goes to (most specific route wins), and the ESC/POS bytes for a network
             thermal printer.
"""

ITEM_FLOW = ("Queued", "Preparing", "Ready", "Served")
RANK = {s: i for i, s in enumerate(ITEM_FLOW)}
TICKET_OF = {"Queued": "New", "Preparing": "Preparing", "Ready": "Ready", "Served": "Served"}
ITEM_OF = {"New": "Queued", "Preparing": "Preparing", "Ready": "Ready", "Served": "Served"}


def item_move_problem(current, new):
	if current == "Cancelled":
		return "this dish was cancelled"
	if new not in RANK:
		return "unknown status"
	if RANK[new] < RANK.get(current, 0) and not (current == "Ready" and new == "Preparing"):
		return f"a {current.lower()} dish cannot go back to {new.lower()}"
	return None


def ticket_status(items):
	"""items [{item_status, voided}] -> the ticket's status (New / Preparing / Ready / Served / Cancelled)."""
	live = [i.get("item_status") or "Queued" for i in items if not i.get("voided") and (i.get("item_status") != "Cancelled")]
	if not live:
		return "Cancelled"
	low, high = min(RANK[s] for s in live), max(RANK[s] for s in live)
	if low == RANK["Served"]:
		return "Served"
	if low >= RANK["Ready"]:
		return "Ready"
	if high >= RANK["Preparing"]:
		return "Preparing"
	return "New"


def line_status(statuses):
	"""An order line's kitchen status from its dishes on every ticket: the slowest one (Sent while queued)."""
	live = [s for s in statuses if s and s != "Cancelled"]
	if not live:
		return None
	s = min(live, key=lambda x: RANK.get(x, 0))
	return "Sent" if s == "Queued" else s


def sort_key(kot, now_ms=0):
	"""Rush first, then oldest. A held ticket sorts by when it fires."""
	t = kot.get("fire_at_ms") or kot.get("created_ms") or 0
	return (-int(kot.get("priority") or 0), t)


# --------------------------------------------------------------------------- tokens
def needs_token(order_type, has_table, scope):
	if scope == "All orders":
		return True
	return order_type in ("Takeaway", "Delivery") or not has_table


def next_token(last, last_date, today, start=1, wrap=999):
	"""Daily counter: restarts each day; wraps after `wrap`."""
	if last_date != today or not last:
		return start
	n = int(last) + 1
	return start if n > wrap else n


def token_state(kot_statuses, collected=False):
	live = [s for s in kot_statuses if s not in ("Cancelled",)]
	if collected or (live and all(s == "Served" for s in live)):
		return "Collected"
	if live and all(s in ("Ready", "Served") for s in live):
		return "Ready"
	return "Preparing" if live else None


# --------------------------------------------------------------------------- printer routing
def routes_for(document, station, order_type, routes):
	"""routes [{document, station, order_type, printer, copies, enabled}] -> [(printer, copies)].
	A route naming the station and/or order type beats a general one; all routes of the best match print."""
	cands = []
	for r in routes:
		if not r.get("enabled", 1) or r.get("document") != document:
			continue
		if r.get("station") and r["station"] != station:
			continue
		if r.get("order_type") and r["order_type"] != order_type:
			continue
		score = (2 if r.get("station") else 0) + (1 if r.get("order_type") else 0)
		cands.append((score, r))
	if not cands:
		return []
	best = max(s for s, _ in cands)
	seen, out = set(), []
	for s, r in cands:
		if s == best and r["printer"] not in seen:
			seen.add(r["printer"])
			out.append((r["printer"], max(1, int(r.get("copies") or 1))))
	return out


# --------------------------------------------------------------------------- ESC/POS
ESC, GS = b"\x1b", b"\x1d"
INIT = ESC + b"@"
BOLD_ON, BOLD_OFF = ESC + b"E\x01", ESC + b"E\x00"
BIG_ON, BIG_OFF = GS + b"!\x11", GS + b"!\x00"
CENTER, LEFT = ESC + b"a\x01", ESC + b"a\x00"
CUT = GS + b"V\x41\x03"
DRAWER = ESC + b"p\x00\x19\xfa"


def _t(s):
	return str(s or "").encode("cp437", "replace")


def _wrap(text, width):
	words, line, out = str(text or "").split(), "", []
	for w in words:
		if len(line) + len(w) + (1 if line else 0) > width:
			if line:
				out.append(line)
			line = w[:width]
		else:
			line = f"{line} {w}" if line else w
	if line:
		out.append(line)
	return out or [""]


def _pair(left, right, width):
	left, right = str(left or ""), str(right or "")
	space = max(1, width - len(left) - len(right))
	return (left + " " * space + right)[: max(width, len(left) + 1 + len(right))]


def kot_escpos(k, width=48, reprint=False, cut=True):
	"""Bytes for a kitchen ticket. k: {name, station, table_name, order_type, round_no, waiter_name, created, token_no,
	priority, priority_reason, items: [{qty, item_name, variant, modifiers, notes, voided}]}."""
	b = bytearray(INIT + CENTER + BOLD_ON)
	b += _t("KITCHEN ORDER" + (" (REPRINT)" if reprint else "")) + b"\n" + BOLD_OFF
	if int(k.get("priority") or 0):
		b += BIG_ON + _t("*** RUSH ***") + BIG_OFF + b"\n"
		if k.get("priority_reason"):
			b += _t(k["priority_reason"][:width]) + b"\n"
	if k.get("station"):
		b += BIG_ON + _t(k["station"][: width // 2]) + BIG_OFF + b"\n"
	if k.get("token_no"):
		b += BIG_ON + _t(f"TOKEN {k['token_no']}") + BIG_OFF + b"\n"
	b += LEFT + _t("-" * width) + b"\n" + BOLD_ON
	b += _t(_pair(k.get("table_name") or k.get("order_type"), f"#{k.get('name')}", width)) + b"\n" + BOLD_OFF
	b += _t(_pair(f"Round {k.get('round_no') or 1} {k.get('waiter_name') or ''}", str(k.get("created") or "")[11:16], width)) + b"\n"
	b += _t("-" * width) + b"\n"
	for i in k.get("items") or []:
		qty = "X" if i.get("voided") else f"{float(i.get('qty') or 0):g}"
		name = (i.get("item_name") or "") + (f" ({i['variant']})" if i.get("variant") else "") + (" CANCEL" if i.get("voided") else "")
		lines = _wrap(name, width - 5)
		b += BOLD_ON + _t(f"{qty:>3}  {lines[0]}") + b"\n"
		for extra in lines[1:]:
			b += _t(f"     {extra}") + b"\n"
		b += BOLD_OFF
		if i.get("modifiers"):
			for ln in _wrap("+ " + i["modifiers"], width - 5):
				b += _t(f"     {ln}") + b"\n"
		if i.get("notes"):
			for ln in _wrap("** " + i["notes"], width - 5):
				b += _t(f"     {ln}") + b"\n"
	b += _t("-" * width) + b"\n\n\n"
	if cut:
		b += CUT
	return bytes(b)


def receipt_escpos(r, width=48, cut=True, drawer=False):
	"""Bytes for a bill / receipt (Latin text; Arabic receipts print from the browser). r: {title, outlet, vat_number, name,
	date, table, token_no, items: [{qty, item_name, amount}], lines: [(label, amount)], total, payments: [(mode, amount)],
	footer}."""
	b = bytearray(INIT)
	if drawer:
		b += DRAWER
	b += CENTER + BOLD_ON + _t(r.get("outlet")) + b"\n" + BOLD_OFF
	if r.get("vat_number"):
		b += _t(f"VAT {r['vat_number']}") + b"\n"
	b += BOLD_ON + _t(r.get("title") or "RECEIPT") + b"\n" + BOLD_OFF
	if r.get("token_no"):
		b += BIG_ON + _t(f"TOKEN {r['token_no']}") + BIG_OFF + b"\n"
	b += LEFT + _t(_pair(r.get("name"), r.get("date"), width)) + b"\n"
	if r.get("table"):
		b += _t(str(r["table"])[:width]) + b"\n"
	b += _t("-" * width) + b"\n"
	for i in r.get("items") or []:
		left = f"{float(i.get('qty') or 0):g} x {i.get('item_name')}"
		amt = f"{float(i.get('amount') or 0):.2f}"
		lines = _wrap(left, width - len(amt) - 1)
		b += _t(_pair(lines[0], amt, width)) + b"\n"
		for extra in lines[1:]:
			b += _t("    " + extra) + b"\n"
	b += _t("-" * width) + b"\n"
	for label, amt in r.get("lines") or []:
		b += _t(_pair(label, f"{float(amt or 0):.2f}", width)) + b"\n"
	b += BOLD_ON + _t(_pair("TOTAL", f"{float(r.get('total') or 0):.2f}", width)) + b"\n" + BOLD_OFF
	for mode, amt in r.get("payments") or []:
		b += _t(_pair(mode, f"{float(amt or 0):.2f}", width)) + b"\n"
	if r.get("footer"):
		b += b"\n" + CENTER
		for ln in _wrap(r["footer"], width):
			b += _t(ln) + b"\n"
	b += b"\n\n\n"
	if cut:
		b += CUT
	return bytes(b)
