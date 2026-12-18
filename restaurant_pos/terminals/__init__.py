"""Card terminals (Geidea, Network International / N-Genius, Mada terminals of other banks).

What is here
------------
* A payment method can be tied to a card terminal (RPOS Outlet Payment Mode: terminal_provider, terminal_id).
  A payment on such a method needs the terminal's approval code (checked on the server in api._settle by
  `payment_fields`), and the approval code goes on the bill and on the Payment Entry (reference_no).
* `reconcile()`: the terminal's end-of-day batch (CSV export or rows typed in) is matched to the POS card
  payments by approval code and amount, so a payment missing on either side shows up.
* A driver seam, so the POS can push the amount to a terminal later instead of the cashier keying it in.

What is NOT here
----------------
No vendor driver is included. Geidea and Network International connect their terminals through their own
ECR / SDK integrations, which need a merchant agreement, credentials and the vendor's documentation and test
devices. None of that is available here, so nothing below talks to a terminal: the only driver is "manual"
(the cashier keys the amount into the terminal and types the approval code shown on its slip).

Adding a vendor driver
----------------------
Write a class with the `TerminalDriver` interface and register it:

	class GeideaECR(TerminalDriver):
		provider = "Geidea"
		def start_sale(self, amount, reference, terminal_id=None):
			... send the sale to the terminal, wait for its answer ...
			return SaleResult(approved=True, approval_code="123456", card_last4="1234", raw={...})

	register(GeideaECR())

`start_sale` must return a SaleResult and must never raise on a declined card (approved=False + message).
"""

import csv
import io
import re
from dataclasses import dataclass, field

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

PROVIDERS = ("Geidea", "Network International", "Mada (other bank)", "Other")
APPROVAL_RE = re.compile(r"^[A-Za-z0-9]{2,12}$")
LAST4_RE = re.compile(r"^\d{4}$")


@dataclass
class SaleResult:
	approved: bool
	approval_code: str = ""
	card_last4: str = ""
	message: str = ""
	raw: dict = field(default_factory=dict)


class TerminalDriver:
	"""Interface of a terminal driver. `provider` is one of PROVIDERS."""

	provider = None
	pushes_amount = False  # True when the driver sends the amount to the terminal itself

	def start_sale(self, amount, reference, terminal_id=None) -> SaleResult:
		raise NotImplementedError


class ManualDriver(TerminalDriver):
	"""The cashier keys the amount into the terminal and types the approval code from the slip."""

	provider = "Manual"

	def start_sale(self, amount, reference, terminal_id=None) -> SaleResult:
		return SaleResult(approved=False, message=_("Key {0} into the terminal, then type the approval code.").format(amount))


_DRIVERS = {}


def register(driver):
	_DRIVERS[driver.provider] = driver


def driver_for(provider):
	"""The registered driver of a provider, else the manual one (no vendor driver ships with the app)."""
	return _DRIVERS.get(provider) or _DRIVERS["Manual"]


register(ManualDriver())


# --------------------------------------------------------------------------- settle-time checks (api._settle)
def clean_code(value):
	return re.sub(r"\s+", "", str(value or "")).upper()


def payment_fields(cfg, p):
	"""Approval code, card last 4 and terminal of one payment on a terminal method (empty dict otherwise).
	Raises when a terminal method has no valid approval code."""
	provider = cfg.get("terminal_provider")  # None on a site not migrated yet: no terminal methods, nothing to check
	if not provider:
		return {}
	code = clean_code(p.get("approval_code"))
	if not code:
		frappe.throw(_("Enter the approval code from the {0} terminal slip for {1}.").format(_(provider), cfg.mode_of_payment),
					 title=_("Approval code needed"))
	if not APPROVAL_RE.match(code):
		frappe.throw(_("The approval code must be 2 to 12 letters or digits (got {0}).").format(code))
	last4 = re.sub(r"\D", "", str(p.get("card_last4") or ""))
	if last4 and not LAST4_RE.match(last4):
		frappe.throw(_("Card last 4 must be 4 digits."))
	return {"approval_code": code, "card_last4": last4 or None, "terminal": cfg.get("terminal_id") or provider,
			"reference": f"{provider}/{code}" + (f" {p.get('reference')}" if p.get("reference") else "")}


# --------------------------------------------------------------------------- terminal batch reconciliation
HEADERS = {
	"date": ("date", "txn date", "transaction date", "trx date", "التاريخ"),
	"amount": ("amount", "txn amount", "transaction amount", "total", "المبلغ"),
	"approval_code": ("approval code", "approval", "auth code", "auth", "authorization code", "رمز الموافقة"),
	"card_last4": ("card last4", "last4", "last 4", "card", "card number", "pan"),
}


def parse_batch(text):
	"""Rows of a terminal batch from CSV text (header row optional). Columns are found by their heading; with no
	heading the order is date, amount, approval code, card last 4."""
	text = (text or "").strip()
	if not text:
		return []
	lines = list(csv.reader(io.StringIO(text.replace("\t", ","))))
	head = [c.strip().lower() for c in lines[0]]
	cols = {}
	for key, names in HEADERS.items():
		for i, h in enumerate(head):
			if h in names:
				cols[key] = i
				break
	if "amount" in cols and "approval_code" in cols:
		lines = lines[1:]
	else:
		cols = {"date": 0, "amount": 1, "approval_code": 2, "card_last4": 3}
	rows = []
	for n, line in enumerate(lines, 1):
		if not any(c.strip() for c in line):
			continue

		def cell(key, line=line):
			i = cols.get(key)
			return line[i].strip() if i is not None and i < len(line) else ""

		amount = flt(re.sub(r"[^\d.\-]", "", cell("amount")))  # flt gives 0 for anything that is not a number
		rows.append({"line": n, "date": cell("date"), "amount": amount, "approval_code": clean_code(cell("approval_code")),
					 "card_last4": re.sub(r"\D", "", cell("card_last4"))[-4:]})
	return rows


def match(pos_rows, terminal_rows):
	"""Pair POS card payments with terminal batch rows: same approval code and the same amount (to the halala).
	Pure function, no database. Returns matched pairs and what is missing on each side."""
	left = list(terminal_rows)
	matched, missing_on_terminal = [], []
	for p in pos_rows:
		hit = next((t for t in left if t["approval_code"] == p["approval_code"] and abs(flt(t["amount"]) - flt(p["amount"])) < 0.005), None)
		if hit:
			left.remove(hit)
			matched.append({"pos": p, "terminal": hit})
		else:
			# same code, other amount: show it next to the payment so the cashier sees the typo
			near = next((t for t in left if t["approval_code"] == p["approval_code"]), None)
			missing_on_terminal.append(dict(p, terminal_amount=near["amount"] if near else None))
	return {"matched": matched, "missing_on_terminal": missing_on_terminal, "missing_in_pos": left}


def _require_schema():
	from restaurant_pos.api import _has_field

	if not (_has_field("RPOS Outlet Payment Mode", "terminal_provider") and _has_field("RPOS Bill Payment", "approval_code")):
		frappe.throw(_("Card terminals need the latest update: run bench migrate on this site first."))


def _pos_card_rows(outlet, day, provider=None):
	cond = "and pm.terminal_provider=%(provider)s" if provider else "and ifnull(pm.terminal_provider,'')!=''"
	return frappe.db.sql(f"""select b.name bill, b.posting_date date, bp.mode_of_payment, bp.amount, bp.approval_code,
			bp.card_last4, bp.terminal, pm.terminal_provider provider
		from `tabRPOS Bill Payment` bp join `tabRPOS Bill` b on b.name=bp.parent and bp.parenttype='RPOS Bill'
		join `tabRPOS Outlet Payment Mode` pm on pm.parent=b.outlet and pm.parenttype='RPOS Outlet'
			and pm.mode_of_payment=bp.mode_of_payment
		where b.outlet=%(outlet)s and b.posting_date=%(day)s and b.status in ('Paid','Refunded') {cond}
		order by b.posting_time""", {"outlet": outlet, "day": day, "provider": provider}, as_dict=True)


@frappe.whitelist(methods=["POST"])
def reconcile(date, batch, provider=None):
	"""Match a terminal's end-of-day batch (CSV text) to the POS card payments of one day. Manager only."""
	from restaurant_pos.api import MANAGER, _outlet, _staff

	staff = _staff(None, MANAGER)
	_require_schema()
	o = _outlet()
	day = getdate(date)
	terminal = parse_batch(batch)
	if not terminal:
		frappe.throw(_("Paste the terminal batch (date, amount, approval code, card last 4) or upload its CSV."))
	pos = [dict(r, amount=flt(r.amount), approval_code=clean_code(r.approval_code)) for r in _pos_card_rows(o.name, day, provider)]
	res = match(pos, terminal)
	totals = {}
	for p in pos:
		t = totals.setdefault(p["provider"], {"provider": p["provider"], "pos": 0.0, "count": 0})
		t["pos"] = flt(t["pos"] + p["amount"], 2)
		t["count"] += 1
	res.update({
		"date": str(day),
		"totals": list(totals.values()),
		"pos_total": flt(sum(p["amount"] for p in pos), 2),
		"terminal_total": flt(sum(flt(t["amount"]) for t in terminal), 2),
		"no_code": [p for p in pos if not p["approval_code"]],
	})
	res["difference"] = flt(res["terminal_total"] - res["pos_total"], 2)
	# the day-end close (finance.day_checks) reads this line to know the day's terminal batch was matched
	from restaurant_pos.api import _log, _log_type_ready

	if _log_type_ready("Card Terminal"):
		_log("Card Terminal", o.name, staff.name, amount=res["difference"],
			 details=f"batch {day}: POS {res['pos_total']}, terminal {res['terminal_total']}, difference {res['difference']}"[:500])
	return res


@frappe.whitelist()
def save_payment_mode(mode_of_payment, terminal_provider=None, terminal_id=None):
	"""Tie a payment method of the current outlet to a card terminal (Admin)."""
	from restaurant_pos.api import ADMIN, _outlet, _staff

	_staff(None, ADMIN)
	_require_schema()
	if terminal_provider and terminal_provider not in PROVIDERS:
		frappe.throw(_("Unknown card terminal {0}").format(terminal_provider))
	o = frappe.get_doc("RPOS Outlet", _outlet().name)
	row = next((p for p in o.payment_modes if p.mode_of_payment == mode_of_payment), None)
	if not row:
		frappe.throw(_("{0} is not a payment method of this outlet").format(mode_of_payment))
	if terminal_provider and (cint(row.is_cash) or cint(row.is_credit)):
		frappe.throw(_("Only a card / bank method can be tied to a card terminal."))
	row.terminal_provider = terminal_provider or None
	row.terminal_id = (terminal_id or "").strip()[:140] or None
	o.save(ignore_permissions=True)
	return {"mode": mode_of_payment, "terminal_provider": row.terminal_provider or "", "terminal_id": row.terminal_id or ""}
