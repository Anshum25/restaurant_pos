"""Cash, bank, budget and day-end rules without Frappe (unit tested in tests/test_finance_core.py); finance.py is the glue.

Blueprint 6.1 (bank deposits, fees, unmatched queue), 6.2 (cash management: petty cash and expenses; budgeting) and
7 (day-end closing with exception review and authorised override).
"""

import csv
import io
import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

EPS = 0.005
OUT = ("Expense", "Pay Out", "Bank Deposit")  # money leaves the drawer
IN = ("Pay In",)


def money(x):
	return float(Decimal(f"{float(x or 0):.12g}").quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _d(x):
	if x in (None, ""):
		return None
	if isinstance(x, datetime):
		return x.date()
	return x if isinstance(x, date) else date.fromisoformat(str(x)[:10])


# --------------------------------------------------------------------------- petty cash
def drawer_effect(movement_type, amount):
	"""What a cash movement does to the drawer: + in, - out."""
	a = abs(float(amount or 0))
	return money(a if movement_type in IN else -a if movement_type in OUT else 0)


def net_drawer(movements):
	"""[{movement_type, amount, status}] -> net effect of the posted (or awaiting approval) movements on the drawer."""
	return money(sum(drawer_effect(m.get("movement_type"), m.get("amount")) for m in movements
					 if m.get("status") in ("Posted", "Pending Approval", None, "")))


def movement_problem(movement_type, amount, tax_amount=0, role=None, pin_above=0, has_pin=False, drawer_cash=None):
	"""Why this cash movement may not be recorded as it is (None = fine). 'needs_pin' = a Manager must approve."""
	if movement_type not in OUT + IN:
		return "Choose expense, pay in, pay out or bank deposit"
	a = float(amount or 0)
	if a <= 0:
		return "The amount must be more than 0"
	if float(tax_amount or 0) < 0 or float(tax_amount or 0) >= a:
		return "The VAT must be less than the amount"
	if movement_type in OUT and drawer_cash is not None and a > float(drawer_cash) + EPS:
		return f"The drawer should only hold {float(drawer_cash):.2f}"
	if movement_type in ("Expense", "Pay Out") and float(pin_above or 0) > 0 and a > float(pin_above) + EPS:
		if role not in ("Admin", "Manager") and not has_pin:
			return "needs_pin"
	return None


# --------------------------------------------------------------------------- bank statements
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%m/%d/%Y", "%Y/%m/%d", "%d %b %Y", "%d-%b-%Y")


def parse_date(s):
	s = str(s or "").strip()
	if not s:
		return None
	s = s.split(" ")[0] if re.match(r"^\d{4}-\d{2}-\d{2} ", s) else s
	for f in _DATE_FORMATS:
		try:
			return datetime.strptime(s, f).date()
		except ValueError:
			continue
	return None


def parse_amount(s):
	s = str(s or "").strip().replace(",", "").replace("SAR", "").replace("ر.س", "").strip()
	if not s:
		return None
	neg = s.startswith("(") and s.endswith(")")
	s = s.strip("()")
	if s.endswith("-"):
		neg, s = True, s[:-1]
	try:
		v = float(s)
	except ValueError:
		return None
	return -v if neg else v


def _col(header, *names):
	for i, h in enumerate(header):
		h2 = re.sub(r"[^a-z]", "", (h or "").lower())
		if any(n == h2 or (len(n) > 3 and n in h2) for n in names):
			return i
	return None


def parse_statement(text):
	"""Bank statement CSV -> [{line_date, description, reference, amount}] (money in positive).
	Columns are found by name: date; description / narration / details; reference / ref; amount, or debit and credit
	(withdrawal / deposit). Rows without a date or an amount are skipped."""
	text = (text or "").lstrip("\ufeff").strip()
	if not text:
		return []
	sample = text[:2000]
	delim = ";" if sample.count(";") > sample.count(",") else "\t" if sample.count("\t") > sample.count(",") else ","
	rows = list(csv.reader(io.StringIO(text), delimiter=delim))
	if not rows:
		return []
	head = rows[0]
	ci = {
		"date": _col(head, "date", "valuedate", "postingdate", "transactiondate"),
		"desc": _col(head, "description", "narration", "details", "particulars", "memo"),
		"ref": _col(head, "reference", "ref", "refno", "chequeno"),
		"amount": _col(head, "amount"),
		"debit": _col(head, "debit", "withdrawal", "withdrawals", "moneyout", "dr"),
		"credit": _col(head, "credit", "deposit", "deposits", "moneyin", "cr"),
	}
	if ci["date"] is None:
		ci = {"date": 0, "desc": 1, "ref": None, "amount": 2, "debit": None, "credit": None}
		body = rows
	else:
		body = rows[1:]
	out = []
	for r in body:
		def cell(k, r=r):
			i = ci.get(k)
			return r[i] if i is not None and i < len(r) else ""
		d = parse_date(cell("date"))
		if ci["amount"] is not None and cell("amount") != "":
			amt = parse_amount(cell("amount"))
		else:
			cr, dr = parse_amount(cell("credit")) or 0, parse_amount(cell("debit")) or 0
			amt = (abs(cr) - abs(dr)) if (cr or dr) else None
		if not d or amt is None or abs(amt) < EPS:
			continue
		out.append({"line_date": d, "description": cell("desc").strip()[:140], "reference": cell("ref").strip()[:140], "amount": money(amt)})
	return out


def import_key(outlet, line):
	"""Same statement imported twice -> same key (date, amount, reference/description)."""
	ref = re.sub(r"\s+", " ", (line.get("reference") or line.get("description") or "").strip().lower())
	return f"{outlet}|{_d(line['line_date'])}|{money(line['amount']):.2f}|{ref}"[:140]


def match_bank(lines, candidates, days=3, fee_pct=0):
	"""Auto-match bank lines to what the books expect.
	lines [{name, line_date, amount}], candidates [{key, date, amount, kind}] (amount signed like the bank: deposit +).
	Exact amount within `days` days wins (closest date first). A card / gateway settlement ('card' kind) also matches
	when the bank got up to `fee_pct` % less than expected: the gap is the fee. Each candidate is used once.
	-> [{line, key, kind, fee}]"""
	days = int(days or 0)
	used, out = set(), []
	cands = [dict(c, date=_d(c["date"])) for c in candidates]
	for ln in sorted(lines, key=lambda x: (_d(x["line_date"]), -abs(float(x["amount"])))):
		ld, la = _d(ln["line_date"]), money(ln["amount"])
		best = None
		for c in cands:
			if c["key"] in used or c["date"] is None or abs((c["date"] - ld).days) > days:
				continue
			ca = money(c["amount"])
			fee = 0.0
			if abs(ca - la) < EPS:
				rank = 0
			elif c.get("kind") == "card" and ca > 0 and la > 0 and la < ca and (ca - la) <= ca * float(fee_pct or 0) / 100 + EPS:
				rank, fee = 1, money(ca - la)
			else:
				continue
			score = (rank, abs((c["date"] - ld).days), fee)
			if best is None or score < best[0]:
				best = (score, c, fee)
		if best:
			used.add(best[1]["key"])
			out.append({"line": ln["name"], "key": best[1]["key"], "kind": best[1].get("kind"), "fee": best[2]})
	return out


# --------------------------------------------------------------------------- day end
RESULTS = ("OK", "Warning", "Exception")


def check(area, name, result, value=0, detail=""):
	assert result in RESULTS, result
	return {"area": area, "check_name": name, "result": result, "value": float(value or 0), "detail": detail or ""}


def tally(checks):
	"""-> (exceptions, warnings)"""
	return (sum(1 for c in checks if c["result"] == "Exception"), sum(1 for c in checks if c["result"] == "Warning"))


def close_problem(role, checks, reason=None, manager_may_override=False, previous_open=None):
	"""Can this person close the day? Returns (problem or None, needs_override).
	No exceptions: Manager or Admin closes. Exceptions: only with a written reason, by an Admin, or by a Manager when the
	setting allows it. Unresolved exceptions are never closed silently (blueprint 7, control rule)."""
	if role not in ("Admin", "Manager"):
		return "Only a Manager or Admin can close the day", False
	if previous_open:
		return f"Close {previous_open} first", False
	exc, _w = tally(checks)
	if not exc:
		return None, False
	if role == "Manager" and not manager_may_override:
		return f"{exc} exception(s) are open: resolve them, or an Admin closes the day with a reason", True
	if not (reason or "").strip() or len((reason or "").strip()) < 10:
		return f"{exc} exception(s) are open: write why the day is closed anyway (at least 10 characters)", True
	return None, True


# --------------------------------------------------------------------------- budgets
LOWER_IS_BETTER = {"food_cost", "labor_cost", "other_expenses", "petty_cash"}


def budget_line(key, budget, actual, elapsed_share=1.0):
	"""-> {budget, actual, pace, diff, pct, status}. `elapsed_share` = part of the month gone (0-1): the budget is
	pro-rated to compare a running month fairly ('pace'). Sales under budget or costs over it are 'Behind'."""
	b, a = float(budget or 0), float(actual or 0)
	pace = money(b * max(min(float(elapsed_share or 0), 1), 0))
	diff = money(a - pace)
	pct = round(diff / pace * 100, 1) if pace else None
	if not b:
		status = "No budget"
	elif key in LOWER_IS_BETTER:
		status = "Behind" if diff > EPS else "On track"
	else:
		status = "Behind" if diff < -EPS else "On track"
	return {"budget": money(b), "actual": money(a), "pace": pace, "diff": diff, "pct": pct, "status": status}
