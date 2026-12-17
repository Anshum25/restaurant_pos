"""CRM reports for the POS report screen (registered in reports.py): guest value & churn, feedback & complaints,
coupons & campaigns. Same output shape as reports_ops.py (kpis, charts, tables, note)."""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from restaurant_pos import crm, crm_core as core
from restaurant_pos.reports_ops import _outlets, _pct, _sql

SEGMENTS = ("VIP", "Loyal", "Regular", "New", "At risk", "Lapsed")


def _not_ready():
	return {"kpis": [], "note": _("Run bench migrate to finish installing the CRM features.")}


def _r_guest_value(o, f, t, fv=None):
	"""Every named guest of the outlet(s) as of the end of the period: segment, churn status, yearly value and CLV."""
	outlets = _outlets(o, fv)
	skip = crm._skip_customers()
	rows = _sql("""select b.customer, b.`order`, min(b.posting_date) d, sum(b.payable_amount - coalesce(b.refunded_amount, 0)) s
		from `tabRPOS Bill` b where b.outlet in %(o)s and b.status in ('Paid', 'Refunded') and b.posting_date <= %(t)s
		and ifnull(b.customer, '') != '' group by b.customer, b.`order` limit 300000""", {"o": outlets, "t": t})
	visits = defaultdict(list)
	for r in rows:
		if r.customer not in skip:
			visits[r.customer].append((r.d, r.s))
	today = getdate(t)
	metrics = {c: core.guest_metrics(v, today) for c, v in visits.items()}
	top = core.percentile([m["spend"] for m in metrics.values()], 90)
	seg = {c: core.segment(m, top) for c, m in metrics.items()}
	names = dict(frappe.db.sql("select name, customer_name from `tabCustomer` where name in %(c)s", {"c": tuple(metrics) or ("",)}))
	by_seg = defaultdict(lambda: [0, 0.0, 0.0])
	for c, m in metrics.items():
		x = by_seg[seg[c]]
		x[0] += 1
		x[1] += m["spend"]
		x[2] += m["annual_value"]
	at_risk_value = sum(m["annual_value"] for c, m in metrics.items() if m["status"] == core.AT_RISK)
	n = len(metrics)
	ranked = sorted(metrics.items(), key=lambda kv: -kv[1]["clv"])[:1000]
	return {
		"kpis": [
			{"label": _("Named guests"), "value": n, "type": "int"},
			{"label": _("Active or new"), "value": _pct(sum(1 for m in metrics.values() if m["status"] in (core.ACTIVE, core.NEW)), n), "type": "pct"},
			{"label": _("At risk"), "value": sum(1 for m in metrics.values() if m["status"] == core.AT_RISK), "type": "int"},
			{"label": _("Yearly spend at risk"), "value": at_risk_value, "type": "currency"},
			{"label": _("Average lifetime value"), "value": sum(m["clv"] for m in metrics.values()) / n if n else 0, "type": "currency"},
		],
		"charts": [{"title": _("Guests by segment"), "horizontal": 1,
					"rows": [{"label": _(s), "value": by_seg[s][0]} for s in SEGMENTS if s in by_seg]}],
		"tables": [
			{"title": _("Segments"), "columns": [_("Segment"), _("Guests"), _("Spend so far"), _("Yearly value"), _("Share of guests")],
			 "types": ["text", "int", "currency", "currency", "pct"],
			 "rows": [[_(s), by_seg[s][0], by_seg[s][1], by_seg[s][2], _pct(by_seg[s][0], n)] for s in SEGMENTS if s in by_seg]},
			{"title": _("Guests"), "columns": [_("Guest"), _("Segment"), _("Status"), _("Visits"), _("Spend"), _("Per visit"),
											  _("Usual gap (days)"), _("Last visit"), _("Days since"), _("Yearly value"), _("Lifetime value")],
			 "types": ["text", "text", "text", "int", "currency", "currency", "float", "date", "int", "currency", "currency"],
			 "rows": [[names.get(c) or c, _(seg[c]), _(m["status"]), m["visits"], m["spend"], m["avg_spend"], m["avg_gap"], m["last"],
					   m["days_since"], m["annual_value"], m["clv"]] for c, m in ranked]},
		],
		"note": _("As of the last day of the period, from every paid bill with a named guest (walk-ins and delivery platforms left out). "
				  "Status: New = one visit in the last 30 days; Active = back within twice their usual gap; At risk = within four times; "
				  "Lapsed = longer. Yearly value = spend per visit x visits a year. Lifetime value = spend so far + yearly value x "
				  "2 years (Active), 1 (New), 0.5 (At risk), 0 (Lapsed). VIP = Active and in the top 10% by spend."),
	}


def _r_feedback(o, f, t, fv=None):
	if not crm.schema_ready():
		return _not_ready()
	p = {"o": _outlets(o, fv), "f": f, "t": t}
	rows = _sql("""select fb.name, date(fb.creation) d, fb.kind, fb.source, fb.customer, fb.bill, fb.rating, fb.food_rating,
		fb.service_rating, fb.ambience_rating, fb.comment, fb.status, fb.resolution, fb.compensation_coupon,
		timestampdiff(hour, fb.creation, fb.resolved_on) hrs
		from `tabRPOS Feedback` fb where fb.outlet in %(o)s and date(fb.creation) between %(f)s and %(t)s
		order by fb.creation desc limit 5000""", p)

	def avg(k):
		v = [cint(r[k]) for r in rows if cint(r[k])]
		return sum(v) / len(v) if v else 0

	complaints = [r for r in rows if r.kind == "Complaint"]
	open_c = [r for r in complaints if r.status != "Resolved"]
	resolved = [r for r in complaints if r.status == "Resolved" and r.hrs is not None]
	dist = defaultdict(int)
	for r in rows:
		if cint(r.rating):
			dist[cint(r.rating)] += 1
	return {
		"kpis": [
			{"label": _("Responses"), "value": len(rows), "type": "int"},
			{"label": _("Average rating"), "value": avg("rating"), "type": "float"},
			{"label": _("Food"), "value": avg("food_rating"), "type": "float"},
			{"label": _("Service"), "value": avg("service_rating"), "type": "float"},
			{"label": _("Complaints"), "value": len(complaints), "type": "int"},
			{"label": _("Still open"), "value": len(open_c), "type": "int"},
			{"label": _("Hours to resolve"), "value": sum(r.hrs for r in resolved) / len(resolved) if resolved else 0, "type": "float"},
		],
		"charts": [{"title": _("Ratings"), "rows": [{"label": "★" * s, "value": dist[s]} for s in (5, 4, 3, 2, 1)]}],
		"tables": [{"title": _("Feedback and complaints"),
					"columns": [_("Date"), _("Kind"), _("Source"), _("Guest"), _("Bill"), _("Rating"), _("Comment"), _("Status"),
								_("Resolution"), _("Voucher")],
					"types": ["date", "text", "text", "text", "text", "int", "text", "text", "text", "text"],
					"rows": [[r.d, _(r.kind), _(r.source), r.customer, r.bill, r.rating, r.comment, _(r.status), r.resolution,
							  r.compensation_coupon] for r in rows]}],
		"note": _("Guests rate a visit from the link on their receipt (Settings > Feedback link on receipts); 2 stars or less is filed "
				  "as a complaint. Staff log feedback from the guest profile."),
	}


def _r_coupons(o, f, t, fv=None):
	if not crm.schema_ready():
		return _not_ready()
	p = {"o": _outlets(o, fv), "f": f, "t": t}
	used = _sql("""select b.coupon_code code, count(*) bills, sum(b.discount_amount) disc, sum(b.grand_total - b.tax_amount) net,
		count(distinct b.customer) guests, max(c.title) title, max(c.coupon_type) ctype, max(c.campaign) campaign
		from `tabRPOS Bill` b join `tabRPOS Coupon` c on c.name=b.coupon_code
		where b.outlet in %(o)s and b.status in ('Paid', 'Refunded') and b.posting_date between %(f)s and %(t)s
		group by b.coupon_code order by bills desc""", p)
	all_bills = cint(frappe.db.sql("""select count(*) from `tabRPOS Bill` b where b.outlet in %(o)s and b.status in ('Paid', 'Refunded')
		and b.posting_date between %(f)s and %(t)s""", p)[0][0])
	sends = _sql("""select s.campaign, s.status, count(*) n, count(s.coupon) vouchers from `tabRPOS Campaign Send` s
		where date(s.creation) between %(f)s and %(t)s group by s.campaign, s.status""", p)
	camp = defaultdict(lambda: {"Sent": 0, "Failed": 0, "vouchers": 0})
	for r in sends:
		camp[r.campaign][r.status] = cint(r.n)
		camp[r.campaign]["vouchers"] += cint(r.vouchers)
	redeemed = defaultdict(lambda: [0, 0.0])
	for r in used:
		if r.campaign:
			redeemed[r.campaign][0] += cint(r.bills)
			redeemed[r.campaign][1] += flt(r.net)
	bills = sum(cint(r.bills) for r in used)
	return {
		"kpis": [
			{"label": _("Bills with a coupon"), "value": bills, "type": "int"},
			{"label": _("Share of bills"), "value": _pct(bills, all_bills), "type": "pct"},
			{"label": _("Discount given"), "value": sum(flt(r.disc) for r in used), "type": "currency"},
			{"label": _("Net sales on those bills"), "value": sum(flt(r.net) for r in used), "type": "currency"},
			{"label": _("Campaign messages sent"), "value": sum(v["Sent"] for v in camp.values()), "type": "int"},
		],
		"tables": [
			{"title": _("Coupons used"), "columns": [_("Code"), _("Title"), _("Type"), _("Campaign"), _("Bills"), _("Guests"),
													 _("Discount"), _("Net sales")],
			 "types": ["text", "text", "text", "text", "int", "int", "currency", "currency"],
			 "rows": [[r.code, r.title, _(r.ctype or ""), r.campaign, r.bills, r.guests, r.disc, r.net] for r in used]},
			{"title": _("Campaigns"), "columns": [_("Campaign"), _("Sent"), _("Failed"), _("Vouchers"), _("Redeemed (period)"),
												  _("Redemption rate"), _("Net sales from them")],
			 "types": ["text", "int", "int", "int", "int", "pct", "currency"],
			 "rows": [[c, v["Sent"], v["Failed"], v["vouchers"], redeemed[c][0], _pct(redeemed[c][0], v["vouchers"]), redeemed[c][1]]
					  for c, v in sorted(camp.items())]},
		],
		"note": _("A coupon counts when its bill is paid. Campaign vouchers redeemed in the period may have been sent earlier."),
	}
