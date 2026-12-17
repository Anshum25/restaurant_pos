"""Delivery platform payouts checked order by order (HungerStation, Jahez, Keeta, ...).

1. import_statement   the platform's settlement statement (CSV / Excel export) becomes an RPOS Platform Settlement,
                      one line per platform order; column names are matched loosely (English and Arabic)
2. reconcile          each line is matched to the POS order (external order id or the number shown on the app), the
                      commission the platform charged is compared with the terms in Settings > Delivery platforms,
                      and orders the POS delivered in the period but the statement leaves out are added
3. post               one Journal Entry through ksa.posting.settle_platform with the statement's own commission and
                      fees, so nobody types them by hand

Report `platform_reconciliation`: expected vs charged commission per platform and period, and unpaid orders.
"""

import csv
import io
import re

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate

TOLERANCE = 0.5  # SAR: rounding on the platform side

# canonical column -> headings seen in platform exports (lower case, spaces/underscores ignored)
COLUMNS = {
	"external_order_id": ["orderid", "order", "ordernumber", "orderno", "ordercode", "orderref", "reference", "platformorderid",
						  "رقمالطلب", "الطلب", "معرفالطلب"],
	"order_date": ["date", "orderdate", "createdat", "orderedat", "deliverydate", "التاريخ", "تاريخالطلب"],
	"gross": ["gross", "grossamount", "ordervalue", "ordertotal", "total", "subtotal", "sales", "amount", "قيمةالطلب",
			  "الإجمالي", "الاجمالي", "المبلغ", "إجماليالطلب"],
	"commission": ["commission", "commissionamount", "platformcommission", "commissionfee", "العمولة", "عمولة", "عمولةالمنصة"],
	"other_fees": ["fees", "otherfees", "servicefee", "deliveryfee", "marketingfee", "promo", "discountfunded", "adjustments",
				   "الرسوم", "رسوم", "رسومأخرى"],
	"vat_on_fees": ["vat", "vatoncommission", "commissionvat", "tax", "vatamount", "ضريبة", "ضريبةالقيمةالمضافة", "الضريبة"],
	"net_payout": ["net", "netpayout", "payout", "netamount", "settlement", "amountpaid", "صافي", "الصافي", "صافيالمبلغ", "المستحق"],
}


def _key(h):
	return re.sub(r"[\s_\-./()]+", "", str(h or "").strip().lower())


def map_columns(headers):
	"""-> {canonical: index}. Exact alias first, then an alias contained in the heading."""
	keys = [_key(h) for h in headers]
	found = {}
	for canon, aliases in COLUMNS.items():
		for i, k in enumerate(keys):
			if k in aliases and i not in found.values():
				found[canon] = i
				break
	for canon, aliases in COLUMNS.items():
		if canon in found:
			continue
		for i, k in enumerate(keys):
			if i not in found.values() and any(a in k for a in aliases if len(a) > 3):
				found[canon] = i
				break
	return found


def _num(v):
	s = str(v if v is not None else "").strip().replace(",", "").replace("SAR", "").replace("ر.س", "").strip()
	if s.startswith("(") and s.endswith(")"):
		s = "-" + s[1:-1]
	try:
		return float(s or 0)
	except ValueError:
		return 0.0


def parse_rows(content):
	"""CSV text (or bytes) -> [{canonical: value}]. Fees and VAT are stored as positive amounts."""
	if isinstance(content, bytes):
		content = content.decode("utf-8-sig", "replace")
	content = content.lstrip("﻿")
	sample = content[:4096]
	try:
		dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
	except csv.Error:
		dialect = csv.excel
	rows = list(csv.reader(io.StringIO(content), dialect))
	rows = [r for r in rows if any(str(c).strip() for c in r)]
	if not rows:
		frappe.throw(_("The file is empty"))
	cols = map_columns(rows[0])
	if "external_order_id" not in cols:
		frappe.throw(_("No order number column found. Headings seen: {0}").format(", ".join(rows[0])))
	if not ({"gross", "commission", "net_payout"} & set(cols)):
		frappe.throw(_("No amount columns found (gross, commission or net payout). Headings seen: {0}").format(", ".join(rows[0])))
	out = []
	for r in rows[1:]:
		get = lambda k: r[cols[k]] if k in cols and cols[k] < len(r) else None  # noqa: E731
		oid = str(get("external_order_id") or "").strip()
		if not oid or _key(oid) in ("total", "الإجمالي", "المجموع"):
			continue
		line = {"external_order_id": oid, "order_date": _date(get("order_date"))}
		for k in ("gross", "commission", "other_fees", "vat_on_fees", "net_payout"):
			line[k] = abs(_num(get(k))) if k != "net_payout" else _num(get(k))
		out.append(line)
	return out, cols


def _date(v):
	if not v:
		return None
	s = str(v).strip()[:10]
	for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y", "%Y/%m/%d"):
		try:
			from datetime import datetime

			return datetime.strptime(s, fmt).date()
		except ValueError:
			continue
	return None


# --------------------------------------------------------------------------- matching
def _terms(outlet, platform):
	for r in frappe.get_doc("RPOS Outlet", outlet).get("delivery_platforms") or []:
		if r.customer == platform:
			return r
	return frappe._dict(commission_percent=0, promo_percent=0, cost_per_order=0)


def expected_for(gross, terms):
	return flt(flt(gross) * (flt(terms.commission_percent) + flt(terms.promo_percent)) / 100 + flt(terms.cost_per_order), 2)


def _platform_orders(outlet, platform, f, t):
	"""POS orders of the platform in the period, with what the POS billed (incl. VAT)."""
	return frappe.db.sql("""select o.name, o.external_order_id, o.channel_display_id, o.posting_date, o.status,
		o.external_total, coalesce(sum(b.payable_amount), 0) billed
		from `tabRPOS Order` o left join `tabRPOS Bill` b on b.order=o.name and b.status in ('Paid', 'Refunded')
		where o.outlet=%s and o.customer=%s and o.posting_date between %s and %s and o.status!='Cancelled'
		  and ifnull(o.external_order_id, '')!='' and ifnull(o.is_demo, 0)=0
		group by o.name""", (outlet, platform, f, t), as_dict=True)


def _norm_id(v):
	return re.sub(r"[\s#]+", "", str(v or "")).lower()


def reconcile_doc(doc):
	"""Match lines, compute expected commission and differences, add POS orders missing from the statement."""
	terms = _terms(doc.outlet, doc.platform)
	orders = _platform_orders(doc.outlet, doc.platform, doc.from_date, doc.to_date)
	by_id = {}
	for o in orders:
		for k in (o.external_order_id, o.channel_display_id):
			if k:
				by_id.setdefault(_norm_id(k), o)
	# orders from outside the period can still be on this statement (payout cycles cross dates)
	lines = [ln for ln in doc.lines if ln.match_status != "Missing from statement"]
	seen = set()
	for ln in lines:
		o = by_id.get(_norm_id(ln.external_order_id))
		if not o:
			name = frappe.db.get_value("RPOS Order", {"outlet": doc.outlet, "customer": doc.platform,
													  "external_order_id": ln.external_order_id}, "name") or \
				frappe.db.get_value("RPOS Order", {"outlet": doc.outlet, "customer": doc.platform,
												   "channel_display_id": ln.external_order_id}, "name")
			o = _platform_orders_one(name) if name else None
		ln.order = o.name if o else None
		ln.pos_amount = flt(o.billed or o.external_total) if o else 0
		base = flt(ln.gross) or flt(ln.pos_amount)
		ln.expected_commission = expected_for(base, terms) if o or flt(ln.gross) else 0
		charged = flt(ln.commission) + flt(ln.other_fees)
		ln.difference = flt(charged - flt(ln.expected_commission), 2)
		if not o:
			ln.match_status, ln.note = "Not in POS", _("No POS order with this number for {0}").format(doc.platform)
		elif abs(ln.difference) > max(TOLERANCE, flt(ln.expected_commission) * 0.01) or (
				flt(ln.gross) and ln.pos_amount and abs(flt(ln.gross) - flt(ln.pos_amount)) > TOLERANCE):
			ln.match_status = "Amount differs"
			parts = []
			if abs(ln.difference) > TOLERANCE:
				parts.append(_("commission {0} vs expected {1}").format(flt(charged, 2), ln.expected_commission))
			if flt(ln.gross) and ln.pos_amount and abs(flt(ln.gross) - flt(ln.pos_amount)) > TOLERANCE:
				parts.append(_("order value {0} vs POS {1}").format(flt(ln.gross, 2), flt(ln.pos_amount, 2)))
			ln.note = "; ".join(parts)[:140]
		else:
			ln.match_status, ln.note = "Matched", None
		if o:
			seen.add(o.name)
			ln.order_date = ln.order_date or o.posting_date
	doc.set("lines", lines)
	for o in orders:
		if o.name in seen or o.status not in ("Paid", "Refunded"):
			continue
		amt = flt(o.billed or o.external_total)
		doc.append("lines", {"external_order_id": o.external_order_id, "order": o.name, "order_date": o.posting_date,
							 "pos_amount": amt, "expected_commission": expected_for(amt, terms), "difference": 0,
							 "match_status": "Missing from statement", "note": _("Delivered in the POS, not on the statement")})
	_totals(doc)
	if doc.status == "Draft":
		doc.status = "Reconciled"
	return doc


def _platform_orders_one(name):
	rows = frappe.db.sql("""select o.name, o.external_order_id, o.channel_display_id, o.posting_date, o.status, o.external_total,
		coalesce(sum(b.payable_amount), 0) billed from `tabRPOS Order` o
		left join `tabRPOS Bill` b on b.order=o.name and b.status in ('Paid', 'Refunded') where o.name=%s group by o.name""", name, as_dict=True)
	return rows[0] if rows else None


def _totals(doc):
	stmt = [ln for ln in doc.lines if ln.match_status != "Missing from statement"]
	doc.total_gross = flt(sum(flt(x.gross) for x in stmt), 2)
	doc.total_commission = flt(sum(flt(x.commission) for x in stmt), 2)
	doc.total_fees = flt(sum(flt(x.other_fees) for x in stmt), 2)
	doc.total_vat = flt(sum(flt(x.vat_on_fees) for x in stmt), 2)
	doc.total_net = flt(sum(flt(x.net_payout) for x in stmt), 2)
	doc.expected_commission = flt(sum(flt(x.expected_commission) for x in stmt if x.order), 2)
	doc.commission_difference = flt(sum(flt(x.difference) for x in stmt if x.order), 2)
	count = lambda s: sum(1 for x in doc.lines if x.match_status == s)  # noqa: E731
	doc.matched_count, doc.differs_count = count("Matched"), count("Amount differs")
	doc.not_in_pos_count, doc.missing_count = count("Not in POS"), count("Missing from statement")
	doc.missing_amount = flt(sum(flt(x.pos_amount) for x in doc.lines if x.match_status == "Missing from statement"), 2)


# --------------------------------------------------------------------------- API
def _admin():
	from restaurant_pos.api import ADMIN, _outlet, _staff

	return _staff(None, ADMIN), _outlet()


def _platforms(o):
	return [r.customer for r in o.get("delivery_platforms") or [] if r.customer]


@frappe.whitelist(methods=["POST"])
def import_statement(platform, from_date, to_date, content=None, file_url=None, payout_date=None, payout_amount=None,
					 reference=None):
	"""A platform statement (CSV text, or an uploaded .csv/.xlsx file) -> a reconciled RPOS Platform Settlement."""
	_staff, o = _admin()
	if platform not in _platforms(o):
		frappe.throw(_("{0} is not set up as a delivery platform of this outlet (Settings > Delivery)").format(platform))
	if getdate(from_date) > getdate(to_date):
		frappe.throw(_("The period ends before it starts"))
	source = None
	if file_url:
		f = frappe.get_doc("File", {"file_url": file_url})
		source = f.file_name
		data = f.get_content()
		if (f.file_name or "").lower().endswith((".xlsx", ".xls")):
			content = _xlsx_to_csv(data)
		else:
			content = data
	if not content:
		frappe.throw(_("Attach the platform's statement or paste it"))
	rows, cols = parse_rows(content)
	if not rows:
		frappe.throw(_("No order lines found in the statement"))
	doc = frappe.get_doc({"doctype": "RPOS Platform Settlement", "outlet": o.name, "company": o.company, "platform": platform,
						  "from_date": from_date, "to_date": to_date, "payout_date": payout_date or None,
						  "payout_amount": flt(payout_amount) or None, "reference": reference, "status": "Draft",
						  "source_file": source, "lines": rows})
	reconcile_doc(doc)
	if not flt(doc.payout_amount):
		doc.payout_amount = doc.total_net
	doc.insert(ignore_permissions=True)
	return settlement(doc.name) | {"columns": {k: v for k, v in cols.items()}}


def _xlsx_to_csv(data):
	from openpyxl import load_workbook

	wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
	buf = io.StringIO()
	w = csv.writer(buf)
	for row in wb.worksheets[0].iter_rows(values_only=True):
		w.writerow(["" if c is None else c for c in row])
	return buf.getvalue()


@frappe.whitelist()
def settlement(name):
	_admin()
	d = frappe.get_doc("RPOS Platform Settlement", name).as_dict()
	d["platform_name"] = frappe.db.get_value("Customer", d.platform, "customer_name")
	return d


@frappe.whitelist()
def list_settlements(limit=30):
	_staff, o = _admin()
	return {"platforms": [{"customer": c, "name": frappe.db.get_value("Customer", c, "customer_name")} for c in _platforms(o)],
			"rows": frappe.get_all("RPOS Platform Settlement", filters={"outlet": o.name},
								   fields=["name", "platform", "from_date", "to_date", "payout_date", "payout_amount", "status",
										   "commission_difference", "differs_count", "not_in_pos_count", "missing_count", "journal_entry"],
								   order_by="creation desc", limit=cint(limit))}


@frappe.whitelist(methods=["POST"])
def reconcile(name):
	_admin()
	doc = frappe.get_doc("RPOS Platform Settlement", name)
	if doc.status == "Posted":
		frappe.throw(_("Already posted"))
	reconcile_doc(doc)
	doc.save(ignore_permissions=True)
	return settlement(doc.name)


@frappe.whitelist(methods=["POST"])
def post(name, mode_of_payment):
	"""Book the payout with the statement's commission and fees (Journal Entry via ksa.posting.settle_platform)."""
	staff, o = _admin()
	doc = frappe.get_doc("RPOS Platform Settlement", name, for_update=True)
	if doc.status == "Posted":
		return settlement(doc.name)
	if doc.outlet != o.name:
		frappe.throw(_("Switch to outlet {0} to post this settlement").format(doc.outlet))
	from restaurant_pos.ksa import posting

	charged = flt(doc.total_commission + doc.total_fees, 2)
	received = flt(doc.payout_amount or doc.total_net, 2)
	# settle_platform adds 15% input VAT on the commission; use it when the statement shows VAT on the fees
	vat_on = 1 if flt(doc.total_vat) or not doc.total_net else 0
	je = posting.settle_platform(doc.platform, received, charged, mode_of_payment, vat_on_commission=vat_on,
								 reference=(doc.reference or doc.name)[:140], posting_date=doc.payout_date or None)
	doc.journal_entry, doc.status, doc.posted_by = je, "Posted", staff.name
	doc.save(ignore_permissions=True)
	from restaurant_pos.api import _log

	_log("Platform Settlement", o.name, staff.name, amount=received,
		 details=f"{doc.name}: {doc.platform} payout {received}, commission and fees {charged}, JE {je}"[:500])
	return settlement(doc.name)


@frappe.whitelist()
def template_csv():
	return "order_id,order_date,gross,commission,other_fees,vat,net_payout\n"


# --------------------------------------------------------------------------- report
def filters(o):
	return []


def _r_platform_reconciliation(o, f, t, fv=None):
	"""Expected vs charged commission per platform and settlement, and platform orders with no payout yet."""
	if not frappe.db.table_exists("RPOS Platform Settlement"):
		return {"kpis": [], "charts": [], "tables": [], "note": _("Run bench migrate to start checking platform statements.")}
	rows = frappe.get_all("RPOS Platform Settlement", filters={"outlet": o.name, "to_date": [">=", f], "from_date": ["<=", t]},
						  fields=["name", "platform", "from_date", "to_date", "status", "total_gross", "total_commission", "total_fees",
								  "expected_commission", "commission_difference", "payout_amount", "missing_count", "missing_amount",
								  "differs_count", "not_in_pos_count"], order_by="from_date")
	cname = lambda c: frappe.db.get_value("Customer", c, "customer_name") or c  # noqa: E731
	covered = {}
	for r in rows:
		covered.setdefault(r.platform, []).append((getdate(r.from_date), getdate(r.to_date)))
	unpaid = []
	for p in _platforms(o):
		for od in _platform_orders(o.name, p, f, t):
			if od.status not in ("Paid", "Refunded"):
				continue
			on_stmt = frappe.db.exists("RPOS Platform Settlement Line", {"order": od.name, "match_status": ["!=", "Missing from statement"]})
			if not on_stmt:
				in_period = any(a <= getdate(od.posting_date) <= b for a, b in covered.get(p, []))
				unpaid.append([cname(p), od.posting_date, od.external_order_id, flt(od.billed or od.external_total),
							   _("Missing from statement") if in_period else _("No statement yet")])
	charged = sum(flt(r.total_commission) + flt(r.total_fees) for r in rows)
	expected = sum(flt(r.expected_commission) for r in rows)
	return {
		"kpis": [
			{"label": _("Statements"), "value": len(rows), "type": "int"},
			{"label": _("Commission and fees charged"), "value": charged, "type": "currency"},
			{"label": _("Expected by your terms"), "value": expected, "type": "currency"},
			{"label": _("Charged above terms"), "value": charged - expected, "type": "currency"},
			{"label": _("Delivered orders not paid out"), "value": len(unpaid), "type": "int"},
			{"label": _("Their value"), "value": sum(u[3] for u in unpaid), "type": "currency"},
		],
		"charts": [{"title": _("Charged vs expected by platform"), "horizontal": 1, "tone": "warn",
					"rows": _by_platform(rows, cname)}],
		"tables": [
			{"title": _("Statements"), "columns": [_("Platform"), _("From"), _("To"), _("Status"), _("Gross"), _("Charged"),
				_("Expected"), _("Difference"), _("Payout"), _("Differs"), _("Not in POS"), _("Missing")],
			 "types": ["text", "date", "date", "text", "currency", "currency", "currency", "currency", "currency", "int", "int", "int"],
			 "rows": [[cname(r.platform), r.from_date, r.to_date, _(r.status), r.total_gross, flt(r.total_commission) + flt(r.total_fees),
					   r.expected_commission, r.commission_difference, r.payout_amount, r.differs_count, r.not_in_pos_count,
					   r.missing_count] for r in rows]},
			{"title": _("Platform orders with no payout"), "columns": [_("Platform"), _("Date"), _("Order"), _("Amount"), _("Why")],
			 "types": ["text", "date", "text", "currency", "text"], "rows": unpaid},
		],
		"note": _("Expected = order value x (commission % + promo %) + fee per order, from Settings > Delivery platforms. "
				  "Import each platform statement in Masters > Month-end > Platform statements."),
	}


def _by_platform(rows, cname):
	diff = {}
	for r in rows:
		diff[r.platform] = diff.get(r.platform, 0) + flt(r.commission_difference)
	return [{"label": cname(k), "value": flt(v, 2)} for k, v in diff.items() if v]


def booked_commission(company, f, t, cost_centers=None):
	"""Commission and fees actually posted to the Delivery Platform Commission account (by settle_platform), per day."""
	from restaurant_pos.ksa import coa

	acc = coa.account(company, "commission", False)
	if not acc:
		return acc, {}
	cond, args = "", [company, acc, f, t]
	if cost_centers:
		cond = " and cost_center in %s"
		args.append(tuple(cost_centers))
	rows = frappe.db.sql(f"""select posting_date d, sum(debit-credit) amount from `tabGL Entry` where company=%s and account=%s
		and is_cancelled=0 and posting_date between %s and %s{cond} group by posting_date""", args, as_dict=True)
	return acc, {r.d: flt(r.amount) for r in rows}


def period_days(f, t):
	d = getdate(f)
	while d <= getdate(t):
		yield d
		d = add_days(d, 1)
