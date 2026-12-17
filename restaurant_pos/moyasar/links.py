"""Payment links: send a Moyasar payment link to the guest, and list the outlet's recent links.

SMS goes through Frappe's own SMS Settings (whatever gateway the site set up there); when SMS Settings has no
gateway URL the POS says so instead of pretending. WhatsApp needs no account: the cashier's device opens a
wa.me link with the message filled in. E-mail goes through the site's outgoing e-mail account (queued).
"""

import re
from urllib.parse import quote

import frappe
from frappe import _
from frappe.utils import cint, flt

CHANNELS = ("sms", "whatsapp", "email")


def normalize_mobile(number, country_code="966"):
	"""Digits only, in international form without '+': 0501234567 / 501234567 / +966 50 123 4567 -> 966501234567."""
	digits = re.sub(r"\D", "", str(number or ""))
	digits = digits.removeprefix("00")
	if digits.startswith(country_code):
		return digits
	digits = digits.removeprefix("0")
	if len(digits) == 9 and digits.startswith("5"):
		return country_code + digits
	return digits if len(digits) >= 10 else ""


def message(row, outlet_name):
	amount = f"{flt(row.amount):.2f} {row.currency or 'SAR'}"
	return (_("{0}: please pay {1} for your bill here: {2}").format(outlet_name, amount, row.payment_url)
			+ "\n" + f"{outlet_name}: يرجى دفع {amount} لفاتورتك عبر الرابط: {row.payment_url}")


def _link_row(name):
	from restaurant_pos.moyasar import api as mapi

	mapi._row_for_user(name)  # access check (POS cashier for a bill)
	row = frappe.db.get_value("Moyasar Payment", name, ["name", "channel", "status", "payment_url", "amount", "currency",
														"reference_doctype", "reference_name", "outlet"], as_dict=True)
	if row.channel != "Payment Link" or not row.payment_url:
		frappe.throw(_("{0} is not a payment link").format(name))
	if row.status != "Initiated":
		frappe.throw(_("This payment link is {0}; create a new one.").format(_(row.status)))
	return row


def _customer_contact(row):
	if row.reference_doctype != "RPOS Bill":
		customer = frappe.db.get_value("Sales Invoice", row.reference_name, "customer")
		walk_in = None
	else:
		customer, outlet = frappe.db.get_value("RPOS Bill", row.reference_name, ["customer", "outlet"])
		walk_in = frappe.db.get_value("RPOS Outlet", outlet, "customer")
	if not customer or customer == walk_in:
		return frappe._dict(customer=None, mobile="", email="")
	c = frappe.db.get_value("Customer", customer, ["name", "customer_name", "mobile_no", "email_id"], as_dict=True) or {}
	return frappe._dict(customer=customer, customer_name=c.get("customer_name"), mobile=c.get("mobile_no") or "",
						email=c.get("email_id") or "")


def sms_ready():
	return bool(frappe.db.get_single_value("SMS Settings", "sms_gateway_url"))


@frappe.whitelist()
def link_contact(moyasar_payment_name):
	"""Mobile / e-mail of the bill's customer, to fill in the send form."""
	row = _link_row(moyasar_payment_name)
	c = _customer_contact(row)
	return {"customer": c.customer, "customer_name": c.get("customer_name"), "mobile": c.mobile, "email": c.email,
			"sms": sms_ready()}


@frappe.whitelist(methods=["POST"])
def send_link(moyasar_payment_name, channel, to=None):
	"""Send a payment link: channel sms / whatsapp / email. `to` defaults to the bill customer's mobile or e-mail.
	WhatsApp returns a wa.me URL for the cashier's device to open; nothing is sent from the server."""
	from restaurant_pos.api import _outlet

	if channel not in CHANNELS:
		frappe.throw(_("Unknown channel {0}").format(channel))
	row = _link_row(moyasar_payment_name)
	c = _customer_contact(row)
	o = _outlet(row.outlet) if row.outlet else _outlet()
	text = message(row, o.outlet_name)
	if channel == "email":
		to = (to or c.email or "").strip()
		if not frappe.utils.validate_email_address(to):
			frappe.throw(_("Enter a valid e-mail address"))
		frappe.sendmail(recipients=[to], subject=_("Payment link from {0}").format(o.outlet_name),
						message=frappe.utils.escape_html(text).replace("\n", "<br>"), delayed=True)
		sent_to = to
		out = {"sent": True}
	else:
		number = normalize_mobile(to or c.mobile)
		if not number:
			frappe.throw(_("Enter the guest's mobile number"))
		if channel == "sms":
			if not sms_ready():
				frappe.throw(_("SMS is not set up on this site (SMS Settings has no gateway). Use WhatsApp, e-mail or the QR code."),
							 title=_("SMS not available"))
			from frappe.core.doctype.sms_settings.sms_settings import send_sms

			send_sms([number], text, success_msg=False)
			out = {"sent": True}
		else:
			out = {"sent": False, "url": f"https://wa.me/{number}?text={quote(text)}"}
		sent_to = number
	frappe.get_doc("Moyasar Payment", row.name).add_comment(
		"Info", _("Payment link sent by {0} to {1}").format(channel, sent_to))
	return dict(out, channel=channel, to=sent_to)


@frappe.whitelist()
def recent_links(limit=30, status=None):
	"""The outlet's recent payment links with their status (newest first)."""
	from restaurant_pos.api import CASHIER, _outlet, _staff

	_staff(None, CASHIER)
	filters = {"channel": "Payment Link", "outlet": _outlet().name}
	if status:
		filters["status"] = status
	rows = frappe.get_all("Moyasar Payment", filters=filters, order_by="creation desc", limit=min(cint(limit) or 30, 200),
						  fields=["name", "creation", "status", "amount", "currency", "reference_doctype", "reference_name",
								  "payment_url", "initiated_staff", "needs_attention", "error_message", "payment_entry"])
	for r in rows:
		r.staff_name = frappe.db.get_value("RPOS Staff", r.initiated_staff, "staff_name") if r.initiated_staff else None
	return rows
