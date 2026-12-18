"""Reservation rules without Frappe (unit tested in tests/test_reservations_core.py); reservations.py is the glue.
Blueprint 5.2: deposits and cancellation rules, walk-in queue with estimated wait, no-show and conversion figures."""

from datetime import datetime

BOOKED = ("Booked", "Confirmed", "Arrived", "Waitlist", "Seated", "Completed", "Cancelled", "No-show")
CAME = ("Seated", "Completed")


def _dt(x):
	if not x:
		return None
	return x if isinstance(x, datetime) else datetime.fromisoformat(str(x)[:19])


def deposit_outcome(status, start_time, changed_at, refund_hours=24, forfeit_no_show=True):
	"""What happens to a held deposit when the booking ends without a bill: 'Refund', 'Forfeit' or None (keep it).
	Cancelled at least `refund_hours` before the start: refund; later: forfeit. No-show: forfeit when the setting says so."""
	if status == "No-show":
		return "Forfeit" if forfeit_no_show else "Refund"
	if status != "Cancelled":
		return None
	start, at = _dt(start_time), _dt(changed_at)
	if not (start and at):
		return "Refund"
	hours = (start - at).total_seconds() / 3600
	return "Refund" if hours + 1e-9 >= float(refund_hours or 0) else "Forfeit"


def deposit_problem(amount, status, deposit_status):
	if float(amount or 0) <= 0:
		return "The deposit must be more than 0"
	if status in ("Completed", "Cancelled", "No-show"):
		return f"The booking is {status}"
	if deposit_status in ("Applied", "Refunded", "Forfeited"):
		return f"The deposit was already {deposit_status.lower()}"
	return None


def estimate_waits(waiting, tables, avg_turn=75, step=5, floor=5):
	"""Minutes each waiting party will likely wait.
	waiting [{name, party_size}] in queue order; tables [{name, capacity, free (bool), busy_minutes}] (busy = seated for).
	A free table that fits = 0. Otherwise each occupied table frees up at max(avg_turn - busy, floor) minutes, then after
	every further avg_turn; parties take the first table that fits, in queue order. Rounded up to `step` minutes."""
	slots = []  # (minutes until free, capacity)
	for t in tables:
		cap = int(t.get("capacity") or 0)
		if cap <= 0:
			continue
		if t.get("free"):
			slots.append([0, cap])
		else:
			slots.append([max(float(avg_turn) - float(t.get("busy_minutes") or 0), floor), cap])
	out = {}
	for w in waiting:
		size = int(w.get("party_size") or 1)
		fit = [s for s in slots if s[1] >= size]
		if not fit:
			out[w["name"]] = None  # no table big enough: tables have to be joined
			continue
		s = min(fit, key=lambda x: (x[0], x[1]))
		m = s[0]
		out[w["name"]] = int(-(-m // step) * step) if m else 0
		s[0] = m + float(avg_turn)  # that table is taken by this party
	return out


def rates(rows):
	"""rows [{status}] of bookings -> counts and rates. Cancelled bookings are left out of the no-show base."""
	n = len(rows)
	by = {}
	for r in rows:
		by[r.get("status")] = by.get(r.get("status"), 0) + 1
	came = sum(by.get(s, 0) for s in CAME)
	noshow = by.get("No-show", 0)
	cancelled = by.get("Cancelled", 0)
	base = n - cancelled
	return {"bookings": n, "came": came, "no_show": noshow, "cancelled": cancelled, "by_status": by,
			"conversion": round(came / n * 100, 1) if n else 0, "no_show_rate": round(noshow / base * 100, 1) if base else 0,
			"cancel_rate": round(cancelled / n * 100, 1) if n else 0}
