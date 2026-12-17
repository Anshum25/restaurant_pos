"""CRM in the POS: guest profile (tags, preferences, allergies, dates, marketing consent), coupons and vouchers,
birthday / anniversary / win-back / one-off campaigns, feedback and complaints, guest value and churn, credit limits.

Rules live in crm_core.py (no Frappe, unit tested). Tables: RPOS Guest Profile, RPOS Coupon, RPOS Campaign,
RPOS Campaign Send, RPOS Feedback; RPOS Bill.coupon_code links a bill to the coupon it used.

Coupons      make_bill(coupon=...) checks the coupon and turns it into the bill's discount (no manager approval:
             the coupon is the approval). A coupon is "used" by a paid (or later refunded) bill, so a bill thrown
             away never uses it up; settle locks the coupon row and checks it again, so a one-use code cannot be
             spent twice at two tills.
Campaigns    the daily job sends to guests who gave consent for the channel (email or SMS), at most once per
             occasion (e.g. "Birthday-2027"), each with a personal voucher when the campaign has an offer.
             SMS goes through ERPNext SMS Settings; WhatsApp consent is recorded, sending needs a provider.
Feedback     staff log it in the POS; guests rate a paid bill from the link / QR on the receipt (Settings).
             A guest rating of 2 stars or less is filed as a complaint.
Credit       a bill on credit (house account) is refused when it takes the guest over the ERPNext credit limit.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, escape_html, flt, get_url, getdate, now_datetime, nowdate
from frappe.rate_limiter import rate_limit

from restaurant_pos import crm_core as core
from restaurant_pos.api import MANAGER, WAITER, _log, _log_type_ready, _outlet, _require_pos_role, _settings, _staff

COUPON_REASON = "Coupon"
PAID = ("Paid", "Refunded")
SEND_CAP = 2000  # messages per campaign per run


def schema_ready():
	"""False until bench migrate has created the CRM tables (code can be live before the database is migrated)."""
	return frappe.db.table_exists("RPOS Coupon") and frappe.get_meta("RPOS Bill").has_field("coupon_code")


def _need_schema():
	if not schema_ready():
		frappe.throw(_("Run bench migrate to finish installing the CRM features"))


def _skip_customers():
	"""Walk-in customers of the outlets and the delivery platforms' customers: not real guests."""
	skip = set(frappe.db.sql_list("select customer from `tabRPOS Outlet` where ifnull(customer, '') != ''"))
	skip |= set(frappe.db.sql_list("select customer from `tabRPOS Delivery Platform` where ifnull(customer, '') != ''"))
	return skip


# --------------------------------------------------------------------------- guest profile
PROFILE_FIELDS = ("tags", "preferences", "allergies", "birthday", "anniversary", "notes",
				  "consent_sms", "consent_whatsapp", "consent_email", "consent_updated_on", "consent_source")
CONSENT = ("consent_sms", "consent_whatsapp", "consent_email")


def _profile(customer):
	if not frappe.db.exists("RPOS Guest Profile", customer):
		return {}
	return frappe.db.get_value("RPOS Guest Profile", customer, list(PROFILE_FIELDS), as_dict=True) or {}


def _visits(customer, outlets=None, upto=None):
	"""[(date, spend)] one per paid order of the guest (refunds taken off)."""
	cond, p = "", {"c": customer}
	if outlets:
		cond += " and b.outlet in %(o)s"
		p["o"] = tuple(outlets)
	if upto:
		cond += " and b.posting_date <= %(t)s"
		p["t"] = upto
	return [(r[0], flt(r[1])) for r in frappe.db.sql(f"""select min(b.posting_date), sum(b.payable_amount - coalesce(b.refunded_amount, 0))
		from `tabRPOS Bill` b where b.customer=%(c)s and b.status in ('Paid', 'Refunded') {cond}
		group by b.`order`""", p)]


def _spend_by_customer(outlets=None, upto=None):
	cond, p = "", {}
	if outlets:
		cond += " and b.outlet in %(o)s"
		p["o"] = tuple(outlets)
	if upto:
		cond += " and b.posting_date <= %(t)s"
		p["t"] = upto
	skip = _skip_customers()
	return {c: flt(s) for c, s in frappe.db.sql(f"""select b.customer, sum(b.payable_amount - coalesce(b.refunded_amount, 0))
		from `tabRPOS Bill` b where b.status in ('Paid', 'Refunded') and ifnull(b.customer, '') != '' {cond}
		group by b.customer""", p) if c not in skip}


def _top_spend():
	"""Spend that puts a guest in the top 10% (VIP), cached for 6 hours."""
	key = "rpos_crm_top_spend"
	v = frappe.cache.get_value(key)
	if v is None:
		v = core.percentile(list(_spend_by_customer().values()), 90) or 0
		frappe.cache.set_value(key, v, expires_in_sec=6 * 3600)
	return flt(v) or None


def credit_info(customer, company):
	"""-> (limit, outstanding). Limit from ERPNext (customer, else customer group, else company); 0 = none."""
	limit = 0
	try:
		from erpnext.selling.doctype.customer.customer import get_credit_limit

		limit = flt(get_credit_limit(customer, company))
	except ImportError:
		limit = flt(frappe.db.get_value("Customer Credit Limit", {"parent": customer, "parenttype": "Customer", "company": company},
										"credit_limit"))
	outstanding = flt(frappe.db.sql("""select coalesce(sum(outstanding_amount), 0) from `tabSales Invoice`
		where customer=%s and company=%s and docstatus=1 and outstanding_amount > 0""", (customer, company))[0][0])
	return limit, outstanding


def check_credit(customer, company, new_credit):
	"""Called by api._settle for the part of a bill put on the house account."""
	if flt(new_credit) <= 0:
		return
	limit, outstanding = credit_info(customer, company)
	over = core.credit_over(limit, outstanding, new_credit)
	if over:
		def fmt(v):
			return frappe.format_value(v, {"fieldtype": "Currency"})

		frappe.throw(_("{0} would go {1} over the credit limit of {2} (owes {3} already). Take another payment, "
					   "or raise the limit on the customer in ERPNext (Customer > Credit Limit).").format(
			customer, fmt(over), fmt(limit), fmt(outstanding)), title=_("Credit limit"))


def profile_extras(customer, o):
	"""Added to customers.profile: what the CRM knows about the guest."""
	if not schema_ready():
		return None
	p = _profile(customer)
	m = core.guest_metrics(_visits(customer), getdate(nowdate()))
	limit, _out = credit_info(customer, o.company)
	vouchers = frappe.get_all("RPOS Coupon", filters={"customer": customer, "disabled": 0},
							  fields=["name", "title", "discount_type", "discount_value", "max_discount", "min_bill", "valid_to",
									  "max_uses", "max_uses_per_customer"], order_by="creation desc", limit=20)
	today = getdate(nowdate())
	usable = []
	for v in vouchers:
		used = _uses(v.name)
		if core.coupon_problem(v, today, 10**9, used, used, customer, o.name, o.customer) is None:
			usable.append({"code": v.name, "title": v.title, "discount_type": v.discount_type, "discount_value": v.discount_value,
						   "max_discount": v.max_discount, "valid_to": v.valid_to})
	return {
		"tags": core.parse_tags(p.get("tags")), "preferences": p.get("preferences"), "allergies": p.get("allergies"),
		"birthday": p.get("birthday"), "anniversary": p.get("anniversary"), "notes": p.get("notes"),
		"consent": {k: cint(p.get(k)) for k in CONSENT}, "consent_updated_on": p.get("consent_updated_on"),
		"consent_source": p.get("consent_source"),
		"metrics": m, "segment": core.segment(m, _top_spend()) if m else None,
		"credit_limit": limit, "vouchers": usable,
		"open_complaints": frappe.db.count("RPOS Feedback", {"customer": customer, "kind": "Complaint", "status": ["!=", "Resolved"]}),
	}


@frappe.whitelist(methods=["POST"])
def save_profile(customer, tags=None, preferences=None, allergies=None, birthday=None, anniversary=None, notes=None,
				 consent_sms=None, consent_whatsapp=None, consent_email=None):
	"""Floor staff record what the guest tells them. Consent changes keep when and who."""
	staff = _staff(None, WAITER)
	_need_schema()
	if not frappe.db.exists("Customer", customer):
		frappe.throw(_("Customer {0} not found").format(customer))
	if customer == _outlet().customer or customer in _skip_customers():
		frappe.throw(_("Choose a named guest, not the walk-in or a delivery platform"))
	doc = frappe.get_doc("RPOS Guest Profile", customer) if frappe.db.exists("RPOS Guest Profile", customer) \
		else frappe.new_doc("RPOS Guest Profile")
	doc.customer = customer
	doc.tags = core.tags_text(tags)
	doc.preferences = (preferences or "").strip()[:1000] or None
	doc.allergies = (allergies or "").strip()[:1000] or None
	doc.notes = (notes or "").strip()[:2000] or None
	for f, v in (("birthday", birthday), ("anniversary", anniversary)):
		v = getdate(v) if v else None
		if v and v > getdate(nowdate()):
			frappe.throw(_("{0} cannot be in the future").format(_(f.title())))
		doc.set(f, v)
	changed = False
	for f, v in (("consent_sms", consent_sms), ("consent_whatsapp", consent_whatsapp), ("consent_email", consent_email)):
		if v is None:
			continue
		if cint(v) != cint(doc.get(f)):
			changed = True
		doc.set(f, cint(v))
	if changed:
		doc.consent_updated_on = now_datetime()
		doc.consent_source = _("POS · {0}").format(staff.staff_name)[:140]
	doc.flags.ignore_permissions = True
	doc.save()
	return profile_extras(customer, _outlet())


@frappe.whitelist()
def tags():
	"""Every tag in use, for the tag picker and campaign filter."""
	_require_pos_role()
	if not schema_ready():
		return []
	seen = {}
	for t in frappe.get_all("RPOS Guest Profile", filters={"tags": ["is", "set"]}, pluck="tags", limit=20000):
		for x in core.parse_tags(t):
			seen.setdefault(x.lower(), x)
	return sorted(seen.values(), key=str.lower)


# --------------------------------------------------------------------------- coupons and vouchers
COUPON_FIELDS = ["name", "title", "coupon_type", "discount_type", "discount_value", "max_discount", "min_bill", "valid_from",
				 "valid_to", "max_uses", "max_uses_per_customer", "customer", "outlet", "disabled", "campaign", "feedback", "note"]


def _uses(code, customer=None):
	f = {"coupon_code": code, "status": ["in", list(PAID)]}
	if customer:
		f["customer"] = customer
	return frappe.db.count("RPOS Bill", f)


def _coupon_reason():
	if not frappe.db.exists("RPOS Discount Reason", COUPON_REASON):
		frappe.get_doc({"doctype": "RPOS Discount Reason", "reason": COUPON_REASON}).insert(ignore_permissions=True)
	return COUPON_REASON


def _problem(code, customer, o, gross):
	c = frappe.db.get_value("RPOS Coupon", core.clean_code(code), COUPON_FIELDS, as_dict=True) if code else None
	if not c:
		return None, "Coupon not found"
	return c, core.coupon_problem(c, getdate(nowdate()), gross, _uses(c.name), _uses(c.name, customer) if customer else 0,
								  customer, o.name, o.customer)


def coupon_for_bill(code, customer, o, gross):
	"""-> (discount_type, discount_value, coupon name, reason) for make_bill; throws when the coupon cannot be used."""
	_need_schema()
	c, problem = _problem(code, customer, o, gross)
	if problem:
		frappe.throw(_(problem), title=_("Coupon {0}").format(core.clean_code(code)))
	t, v = core.coupon_discount(c, gross)
	return t, v, c.name, _coupon_reason()


def recheck_at_settle(b, o):
	"""api._settle: lock the coupon and check it once more (another till may have used the last use meanwhile)."""
	code = b.get("coupon_code")
	if not code:
		return
	frappe.db.sql("select name from `tabRPOS Coupon` where name=%s for update", code)
	gross = sum(flt(i.amount) for i in b.items)
	_c, problem = _problem(code, b.customer, o, gross)
	if problem:
		frappe.throw(_(problem) + ". " + _("Remove the coupon from the bill and try again."), title=_("Coupon {0}").format(code))


@frappe.whitelist()
def check_coupon(code, customer=None, gross=0):
	"""Pay screen: is this code any good (before it is applied)?"""
	_staff(None, WAITER)
	_need_schema()
	o = _outlet()
	c, problem = _problem(code, customer or o.customer, o, flt(gross))
	return {"ok": not problem, "problem": _(problem) if problem else None, "code": c.name if c else None,
			"title": c.title if c else None}


@frappe.whitelist()
def list_coupons(include_disabled=0):
	_staff(None, MANAGER)
	if not schema_ready():
		return {"ready": 0, "rows": []}
	f = {} if cint(include_disabled) else {"disabled": 0}
	rows = frappe.get_all("RPOS Coupon", filters=f, fields=COUPON_FIELDS + ["creation"], order_by="creation desc", limit=500)
	used = dict(frappe.db.sql("""select coupon_code, count(*) from `tabRPOS Bill` where status in ('Paid', 'Refunded')
		and ifnull(coupon_code, '') != '' group by coupon_code"""))
	today = getdate(nowdate())
	for r in rows:
		r.code = r.name
		r.uses = cint(used.get(r.name))
		r.expired = bool(r.valid_to and getdate(r.valid_to) < today)
	return {"ready": 1, "rows": rows}


@frappe.whitelist(methods=["POST"])
def save_coupon(code, discount_type, discount_value, title=None, coupon_type="Coupon", max_discount=0, min_bill=0,
				valid_from=None, valid_to=None, max_uses=0, max_uses_per_customer=0, customer=None, outlet=None, disabled=0,
				note=None):
	staff = _staff(None, MANAGER)
	_need_schema()
	code = core.clean_code(code)
	if not code or len(code) > 40:
		frappe.throw(_("Enter a code of up to 40 letters and digits"))
	problem = core.check_coupon_values(discount_type, discount_value, max_discount, min_bill, max_uses, max_uses_per_customer)
	if problem:
		frappe.throw(_(problem))
	if valid_from and valid_to and getdate(valid_to) < getdate(valid_from):
		frappe.throw(_("Valid to is before valid from"))
	if customer and not frappe.db.exists("Customer", customer):
		frappe.throw(_("Customer {0} not found").format(customer))
	doc = frappe.get_doc("RPOS Coupon", code) if frappe.db.exists("RPOS Coupon", code) else frappe.new_doc("RPOS Coupon")
	is_new = doc.is_new()
	doc.update({
		"code": code, "title": (title or "").strip()[:140] or code,
		"coupon_type": coupon_type if coupon_type in ("Coupon", "Voucher") else "Coupon",
		"discount_type": discount_type, "discount_value": flt(discount_value), "max_discount": flt(max_discount),
		"min_bill": flt(min_bill), "valid_from": valid_from or None, "valid_to": valid_to or None,
		"max_uses": cint(max_uses), "max_uses_per_customer": cint(max_uses_per_customer), "customer": customer or None,
		"outlet": outlet or None, "disabled": cint(disabled), "note": note,
	})
	if is_new:
		doc.issued_by = staff.name
	doc.flags.ignore_permissions = True
	doc.save()
	return doc.name


def issue_voucher(customer, discount_type, value, valid_days=30, title=None, staff=None, campaign=None, feedback=None,
				  max_discount=0, min_bill=0, outlet=None, note=None):
	"""A personal one-use voucher with a random code. Returns the RPOS Coupon."""
	problem = core.check_coupon_values(discount_type, value, max_discount, min_bill)
	if problem:
		frappe.throw(_(problem))
	for _i in range(5):
		code = "V" + frappe.generate_hash(length=9).upper()
		if not frappe.db.exists("RPOS Coupon", code):
			break
	today = getdate(nowdate())
	doc = frappe.get_doc({
		"doctype": "RPOS Coupon", "code": code, "title": (title or _("Voucher"))[:140], "coupon_type": "Voucher",
		"discount_type": discount_type, "discount_value": flt(value), "max_discount": flt(max_discount), "min_bill": flt(min_bill),
		"valid_from": today, "valid_to": add_days(today, max(cint(valid_days), 1)), "max_uses": 1, "max_uses_per_customer": 1,
		"customer": customer, "outlet": outlet, "campaign": campaign, "feedback": feedback, "issued_by": staff, "note": note,
	}).insert(ignore_permissions=True)
	return doc


@frappe.whitelist(methods=["POST"])
def give_voucher(customer, discount_type, value, valid_days=30, note=None, max_discount=0, min_bill=0):
	"""Managers: a goodwill voucher for one guest (e.g. after a complaint)."""
	staff = _staff(None, MANAGER)
	_need_schema()
	o = _outlet()
	if not frappe.db.exists("Customer", customer) or customer == o.customer:
		frappe.throw(_("Choose a named guest"))
	v = issue_voucher(customer, discount_type, value, valid_days, title=_("Goodwill voucher"), staff=staff.name,
					  max_discount=max_discount, min_bill=min_bill, note=note)
	if _log_type_ready("Coupon Issued"):
		_log("Coupon Issued", o.name, staff.name, amount=flt(value) if discount_type == "Amount" else 0, reason=note,
			 details=f"{v.name} for {customer}: {discount_type} {value}")
	return {"code": v.name, "valid_to": v.valid_to}


# --------------------------------------------------------------------------- campaigns
CAMPAIGN_FIELDS = ["name", "enabled", "trigger", "days_before", "lapsed_days", "run_on", "channel", "outlet", "tag", "min_visits",
				   "offer_discount_type", "offer_value", "offer_max_discount", "offer_min_bill", "offer_valid_days", "subject",
				   "message", "last_run"]


def _guests_with_consent(channel):
	"""{customer: profile row} of guests who said yes to this channel and can be reached on it."""
	flag = "consent_email" if channel == "Email" else "consent_sms"
	contact = "c.email_id" if channel == "Email" else "c.mobile_no"
	rows = frappe.db.sql(f"""select p.customer, p.tags, p.birthday, p.anniversary, c.customer_name, {contact} contact
		from `tabRPOS Guest Profile` p join `tabCustomer` c on c.name=p.customer
		where p.{flag}=1 and c.disabled=0 and ifnull({contact}, '') != ''""", as_dict=True)
	skip = _skip_customers()
	return {r.customer: r for r in rows if r.customer not in skip}


def audience(c, today=None, force=False):
	"""[(guest row, occasion)] a campaign goes to today. `force` = a one-off sent now whatever its date."""
	today = getdate(today or nowdate())
	guests = _guests_with_consent(c.channel)
	if not guests:
		return []
	names = tuple(guests)
	cond, p = "", {"c": names}
	if c.outlet:
		cond = " and b.outlet=%(o)s"
		p["o"] = c.outlet
	stats = {r.customer: r for r in frappe.db.sql(f"""select b.customer, count(distinct b.`order`) visits, max(b.posting_date) last
		from `tabRPOS Bill` b where b.status in ('Paid', 'Refunded') and b.customer in %(c)s {cond}
		group by b.customer""", p, as_dict=True)}
	out = []
	for name, g in guests.items():
		s = stats.get(name)
		if c.outlet and not s:
			continue
		if c.tag and not core.has_tag(g.tags, c.tag):
			continue
		if cint(c.min_visits) and (not s or cint(s.visits) < cint(c.min_visits)):
			continue
		occasion = None
		if c.trigger in ("Birthday", "Anniversary"):
			d = core.due_for_event(g.get(c.trigger.lower()), today, c.days_before)
			occasion = d and f"{c.trigger}-{d.year}"
		elif c.trigger == "Win-back":
			if s and (today - getdate(s.last)).days >= max(cint(c.lapsed_days), 1):
				occasion = f"Win-back-{s.last}"  # once per absence: a new visit starts a new one
		elif c.trigger == "One-off" and (force or (c.run_on and getdate(c.run_on) == today)):
			occasion = f"One-off-{c.run_on or today}"
		if occasion:
			out.append((g, occasion))
	if out:
		sent = set(frappe.get_all("RPOS Campaign Send", filters={"campaign": c.name, "status": "Sent",
								  "customer": ["in", [g.customer for g, _o in out]]}, fields=["customer", "occasion"], as_list=True))
		out = [(g, occ) for g, occ in out if (g.customer, occ) not in sent]
	return out


def _offer_text(c):
	if not c.offer_discount_type or not flt(c.offer_value):
		return ""
	if c.offer_discount_type == "Percent":
		return f"{flt(c.offer_value):g}%"
	return frappe.format_value(flt(c.offer_value), {"fieldtype": "Currency"})


def _send(c, g, occasion, outlet_name):
	voucher = None
	try:
		if c.offer_discount_type and flt(c.offer_value):
			voucher = issue_voucher(g.customer, c.offer_discount_type, c.offer_value, cint(c.offer_valid_days) or 30,
									title=c.name, campaign=c.name, max_discount=c.offer_max_discount, min_bill=c.offer_min_bill,
									outlet=c.outlet)
		values = {"name": g.customer_name or g.customer, "outlet": outlet_name, "offer": _offer_text(c),
				  "coupon": voucher.name if voucher else "", "valid_to": frappe.format_value(voucher.valid_to, {"fieldtype": "Date"}) if voucher else ""}
		text = core.fill(c.message, values)
		if c.channel == "Email":
			frappe.sendmail(recipients=[g.contact], subject=core.fill(c.subject, values) or c.name,
							message=escape_html(text).replace("\n", "<br>"), reference_doctype="RPOS Campaign", reference_name=c.name)
		else:
			if not frappe.db.get_single_value("SMS Settings", "sms_gateway_url"):
				raise frappe.ValidationError(_("SMS Settings has no gateway URL"))
			from frappe.core.doctype.sms_settings.sms_settings import send_sms

			send_sms([g.contact], text, success_msg=False)
		status, error = "Sent", None
	except Exception as e:
		status, error = "Failed", str(e)[:1000]
		if voucher:
			frappe.db.set_value("RPOS Coupon", voucher.name, "disabled", 1)
	frappe.get_doc({"doctype": "RPOS Campaign Send", "campaign": c.name, "customer": g.customer, "occasion": occasion,
					"channel": c.channel, "recipient": g.contact, "status": status, "error": error,
					"coupon": voucher.name if voucher else None}).insert(ignore_permissions=True)
	return status


def run(c, force=False):
	"""Send one campaign to today's audience. -> {"sent": n, "failed": n}"""
	outlet_name = frappe.db.get_value("RPOS Outlet", c.outlet, "outlet_name") if c.outlet else \
		frappe.db.get_value("Company", frappe.defaults.get_global_default("company"), "company_name") or ""
	res = {"sent": 0, "failed": 0, "left": 0}
	todo = audience(c, force=force)
	res["left"] = max(len(todo) - SEND_CAP, 0)
	for g, occ in todo[:SEND_CAP]:
		res["sent" if _send(c, g, occ, outlet_name) == "Sent" else "failed"] += 1
	frappe.db.set_value("RPOS Campaign", c.name, "last_run", now_datetime(), update_modified=False)
	return res


def run_due_campaigns():
	"""Daily scheduler job."""
	if not schema_ready():
		return
	for c in frappe.get_all("RPOS Campaign", filters={"enabled": 1}, fields=CAMPAIGN_FIELDS):
		try:
			run(c)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Restaurant POS: campaign {c.name}")


@frappe.whitelist()
def list_campaigns():
	_staff(None, MANAGER)
	if not schema_ready():
		return {"ready": 0, "rows": []}
	rows = frappe.get_all("RPOS Campaign", fields=CAMPAIGN_FIELDS, order_by="creation desc", limit=200)
	counts = {}
	for name, status, n in frappe.db.sql("select campaign, status, count(*) from `tabRPOS Campaign Send` group by campaign, status"):
		counts.setdefault(name, {})[status] = n
	redeemed = dict(frappe.db.sql("""select c.campaign, count(*) from `tabRPOS Bill` b join `tabRPOS Coupon` c on c.name=b.coupon_code
		where b.status in ('Paid', 'Refunded') and ifnull(c.campaign, '') != '' group by c.campaign"""))
	for r in rows:
		r.sent = cint(counts.get(r.name, {}).get("Sent"))
		r.failed = cint(counts.get(r.name, {}).get("Failed"))
		r.redeemed = cint(redeemed.get(r.name))
	return {"ready": 1, "rows": rows, "tags": tags(), "sms_ready": bool(frappe.db.get_single_value("SMS Settings", "sms_gateway_url"))}


@frappe.whitelist(methods=["POST"])
def save_campaign(campaign_name, trigger, channel, message, enabled=0, days_before=0, lapsed_days=60, run_on=None, outlet=None,
				  tag=None, min_visits=0, subject=None, offer_discount_type=None, offer_value=0, offer_max_discount=0,
				  offer_min_bill=0, offer_valid_days=30):
	_staff(None, MANAGER)
	_need_schema()
	name = (campaign_name or "").strip()[:140]
	if not name:
		frappe.throw(_("Give the campaign a name"))
	if trigger not in ("Birthday", "Anniversary", "Win-back", "One-off") or channel not in ("Email", "SMS"):
		frappe.throw(_("Choose who it goes to and how"))
	if not (message or "").strip():
		frappe.throw(_("Write the message"))
	if trigger == "One-off" and cint(enabled) and not run_on:
		frappe.throw(_("Choose the day a one-off campaign is sent"))
	if offer_discount_type:
		problem = core.check_coupon_values(offer_discount_type, offer_value, offer_max_discount, offer_min_bill)
		if problem:
			frappe.throw(_(problem))
	doc = frappe.get_doc("RPOS Campaign", name) if frappe.db.exists("RPOS Campaign", name) else frappe.new_doc("RPOS Campaign")
	doc.update({
		"campaign_name": name, "enabled": cint(enabled), "trigger": trigger, "channel": channel, "message": message.strip(),
		"days_before": max(cint(days_before), 0), "lapsed_days": max(cint(lapsed_days), 1), "run_on": run_on or None,
		"outlet": outlet or None, "tag": (tag or "").strip() or None, "min_visits": max(cint(min_visits), 0),
		"subject": (subject or "").strip()[:140] or None, "offer_discount_type": offer_discount_type or None,
		"offer_value": flt(offer_value), "offer_max_discount": flt(offer_max_discount), "offer_min_bill": flt(offer_min_bill),
		"offer_valid_days": max(cint(offer_valid_days), 1),
	})
	doc.flags.ignore_permissions = True
	doc.save()
	return doc.name


def _campaign(name):
	c = frappe.db.get_value("RPOS Campaign", name, CAMPAIGN_FIELDS, as_dict=True)
	if not c:
		frappe.throw(_("Campaign {0} not found").format(name))
	return c


@frappe.whitelist()
def preview_campaign(name):
	"""Who gets it today (a one-off: who would get it if sent now), and the first message as it reads."""
	_staff(None, MANAGER)
	c = _campaign(name)
	todo = audience(c, force=c.trigger == "One-off")
	sample = todo[0][0] if todo else None
	values = {"name": sample.customer_name if sample else _("Guest"), "outlet": c.outlet or "", "offer": _offer_text(c),
			  "coupon": "V123ABC" if c.offer_discount_type else "", "valid_to": ""}
	return {"count": len(todo), "guests": [g.customer_name or g.customer for g, _o in todo[:20]],
			"message": core.fill(c.message, values), "consented": len(_guests_with_consent(c.channel))}


@frappe.whitelist(methods=["POST"])
def send_campaign_now(name):
	_staff(None, MANAGER)
	return run(_campaign(name), force=True)


# --------------------------------------------------------------------------- feedback and complaints
def _ratings(rating, food=None, service=None, ambience=None):
	try:
		return (core.check_rating(rating), core.check_rating(food, False), core.check_rating(service, False),
				core.check_rating(ambience, False))
	except ValueError as e:
		frappe.throw(_(str(e)))


@frappe.whitelist(methods=["POST"])
def log_feedback(kind, comment=None, rating=None, customer=None, bill=None, order=None, food=None, service=None, ambience=None,
				 contact=None):
	staff = _staff(None, WAITER)
	_need_schema()
	o = _outlet()
	if kind not in ("Feedback", "Complaint"):
		frappe.throw(_("Choose feedback or complaint"))
	if kind == "Complaint" and not (comment or "").strip():
		frappe.throw(_("Write what the complaint is about"))
	r = _ratings(rating, food, service, ambience) if kind == "Feedback" or rating else (None, None, None, None)
	if bill and not customer:
		customer = frappe.db.get_value("RPOS Bill", bill, "customer")
	doc = frappe.get_doc({
		"doctype": "RPOS Feedback", "outlet": o.name, "kind": kind, "source": "POS",
		"customer": customer if customer and customer != o.customer else None, "bill": bill or None, "order": order or None,
		"rating": r[0], "food_rating": r[1], "service_rating": r[2], "ambience_rating": r[3],
		"comment": (comment or "").strip()[:2000] or None, "contact": (contact or "").strip()[:140] or None,
		"status": "Open" if kind == "Complaint" else "Resolved", "logged_by": staff.name,
	}).insert(ignore_permissions=True)
	return doc.name


@frappe.whitelist()
def list_feedback(status=None, kind=None, limit=200):
	_staff(None, MANAGER)
	if not schema_ready():
		return {"ready": 0, "rows": []}
	f = {"outlet": _outlet().name}
	if status:
		f["status"] = status
	if kind:
		f["kind"] = kind
	rows = frappe.get_all("RPOS Feedback", filters=f, fields=["name", "creation", "kind", "source", "customer", "bill", "rating",
															   "food_rating", "service_rating", "ambience_rating", "comment",
															   "contact", "status", "resolution", "compensation_coupon"],
						  order_by="creation desc", limit=min(cint(limit) or 200, 1000))
	names = {r.customer for r in rows if r.customer}
	cn = dict(frappe.get_all("Customer", filters={"name": ["in", list(names)]}, fields=["name", "customer_name"], as_list=True)) if names else {}
	for r in rows:
		r.customer_name = cn.get(r.customer)
	return {"ready": 1, "rows": rows}


@frappe.whitelist(methods=["POST"])
def resolve_feedback(name, resolution, status="Resolved", voucher_type=None, voucher_value=0, voucher_days=30):
	staff = _staff(None, MANAGER)
	_need_schema()
	doc = frappe.get_doc("RPOS Feedback", name)
	if status not in ("In progress", "Resolved"):
		frappe.throw(_("Invalid status"))
	if not (resolution or "").strip():
		frappe.throw(_("Write what was done"))
	doc.status = status
	doc.resolution = resolution.strip()[:2000]
	if status == "Resolved":
		doc.resolved_by = staff.name
		doc.resolved_on = now_datetime()
	if voucher_type and flt(voucher_value):
		if not doc.customer:
			frappe.throw(_("A voucher needs a named guest on the complaint"))
		if doc.compensation_coupon:
			frappe.throw(_("A voucher was already given for this complaint"))
		v = issue_voucher(doc.customer, voucher_type, voucher_value, voucher_days, title=_("Sorry voucher"), staff=staff.name,
						  feedback=doc.name, outlet=None, note=doc.resolution)
		doc.compensation_coupon = v.name
	doc.flags.ignore_permissions = True
	doc.save()
	if status == "Resolved" and _log_type_ready("Complaint Resolved") and doc.kind == "Complaint":
		_log("Complaint Resolved", doc.outlet, staff.name, bill=doc.bill, reason=doc.resolution,
			 details=f"{doc.name}{' · voucher ' + doc.compensation_coupon if doc.compensation_coupon else ''}")
	return {"name": doc.name, "status": doc.status, "voucher": doc.compensation_coupon}


def _secret():
	from frappe.utils.password import get_encryption_key

	return get_encryption_key()


def feedback_link(bill):
	"""The link printed on a paid receipt (Settings: feedback_on_receipt), else None."""
	if not schema_ready() or not cint(_settings().get("feedback_on_receipt")):
		return None
	return get_url(f"/feedback?b={bill}&k={core.feedback_key(_secret(), bill)}")


def guest_bill(bill, key):
	"""The paid bill a guest link points at, or None (wrong key, unpaid, unknown)."""
	if not (bill and key) or not schema_ready() or not core.feedback_key_ok(_secret(), bill, key):
		return None
	b = frappe.db.get_value("RPOS Bill", bill, ["name", "outlet", "customer", "order", "status", "posting_date"], as_dict=True)
	return b if b and b.status in PAID else None


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=10, seconds=10 * 60)
def submit_guest_feedback(b, k, rating, food=None, service=None, ambience=None, comment=None, contact=None):
	bill = guest_bill(b, k)
	if not bill:
		frappe.throw(_("This link is not valid"), frappe.PermissionError)
	if frappe.db.exists("RPOS Feedback", {"bill": bill.name, "source": "Guest link"}):
		frappe.throw(_("Thank you, we already have your feedback for this visit"))
	if getdate(bill.posting_date) < getdate(add_days(nowdate(), -30)):
		frappe.throw(_("This link has expired"))
	r = _ratings(rating, food, service, ambience)
	walk_in = frappe.db.get_value("RPOS Outlet", bill.outlet, "customer")
	complaint = r[0] <= 2
	frappe.get_doc({
		"doctype": "RPOS Feedback", "outlet": bill.outlet, "kind": "Complaint" if complaint else "Feedback", "source": "Guest link",
		"customer": bill.customer if bill.customer and bill.customer != walk_in else None, "bill": bill.name, "order": bill.order,
		"rating": r[0], "food_rating": r[1], "service_rating": r[2], "ambience_rating": r[3],
		"comment": (comment or "").strip()[:2000] or None, "contact": (contact or "").strip()[:140] or None,
		"status": "Open" if complaint else "Resolved",
	}).insert(ignore_permissions=True)
	return {"ok": 1}
