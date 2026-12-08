"""Whitelisted Moyasar endpoints.

Logged-in (POS / desk):  get_checkout_config, attach_payment, get_payment_status, refresh_payment_status,
						 abandon_checkout, capture_payment, refund_payment, void_payment, create_payment_link,
						 cancel_payment_link, test_connection, register_webhook
Guest (Moyasar):         callback (GET, browser return after 3-D Secure), webhook (POST), invoice_callback (POST)

The payable amount always comes from the document on the server. Payment status and amount always come
from GET /payments/:id; URL parameters and webhook bodies only tell us *which* payment to re-fetch.
"""

from __future__ import annotations

import hmac
import io
import json
import re
import time
import uuid
from datetime import UTC
from urllib.parse import quote

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_days, add_to_date, cint, flt, get_datetime, now_datetime
from werkzeug.utils import redirect

from restaurant_pos.moyasar import guards, processing, setup
from restaurant_pos.moyasar.client import MoyasarClient, MoyasarError
from restaurant_pos.moyasar.utils import from_halalas, is_safe_id, mask, to_halalas

SUPPORTED_REFERENCES = ("RPOS Bill", "Sales Invoice")
MIN_AMOUNT_HALALAS = 100  # Moyasar Form minimum (1.00 SAR)
MAX_WEBHOOK_BYTES = 256 * 1024
MANAGER_ROLES = ("System Manager", "Accounts Manager", "RPOS Admin", "RPOS Manager")
REFUND_ROLES = ("System Manager", "Accounts Manager", "RPOS Admin")

# Official Moyasar Form (docs.moyasar.com/guides/card-payments/basic-integration), pinned with SRI hashes.
FORM_VERSION = "2.3.1"
FORM_ASSETS = {
	"js": f"https://cdn.jsdelivr.net/npm/moyasar-payment-form@{FORM_VERSION}/dist/moyasar.umd.min.js",
	"js_sri": "sha384-SJHUuVj7pmyeVT68nHU0CJPPR67MK8GI+ty3Be8zfyntScpYjbwc3PbC9pmZyvNd",
	"css": f"https://cdn.jsdelivr.net/npm/moyasar-payment-form@{FORM_VERSION}/dist/moyasar.css",
	"css_sri": "sha384-8xmocx41kQKlYH5d4hks2PDITkdEzjB9/md8m+PMgZITQzMzwS6IUo9xlf+RGQW7",
}


# --------------------------------------------------------------------------- helpers
def _settings():
	return frappe.get_cached_doc("Moyasar Settings")


def _require_enabled():
	s = _settings()
	if not s.enabled or not s.publishable_key:
		frappe.throw(_("Moyasar card payments are not enabled."), title=_("Not available"))
	return s


def boot_info(outlet) -> dict:
	"""Flags for the POS pay screen (called from restaurant_pos.api.get_boot)."""
	s = _settings()
	if not s.enabled or not s.publishable_key or not s.company or outlet.company != s.company:
		return {"enabled": False}
	return {
		"enabled": True,
		"mode": s.mode,
		"manual_capture": (s.capture_mode or "").startswith("Manual"),
		"payment_links": bool(s.enable_payment_links),
	}


def _check_access(reference_doctype: str, reference_name: str):
	"""Permission to take a card payment for this document. Returns the POS staff record (RPOS Bill) or None."""
	if reference_doctype not in SUPPORTED_REFERENCES:
		frappe.throw(_("Card payments are not supported for {0}.").format(reference_doctype))
	if not reference_name or not frappe.db.exists(reference_doctype, reference_name):
		frappe.throw(_("{0} {1} not found").format(_(reference_doctype), reference_name), frappe.DoesNotExistError)
	if reference_doctype == "RPOS Bill":
		from restaurant_pos import api as pos

		return pos._staff(None, pos.CASHIER)
	frappe.has_permission("Sales Invoice", "read", reference_name, throw=True)
	frappe.has_permission("Payment Entry", "create", throw=True)
	return None


def _payable(reference_doctype: str, reference_name: str, settings) -> frappe._dict:
	"""Amount to charge, computed on the server from the document (never from the client)."""
	if reference_doctype == "RPOS Bill":
		from restaurant_pos import api as pos

		b = frappe.get_doc("RPOS Bill", reference_name)
		if b.status != "Draft":
			frappe.throw(_("Bill {0} is {1}.").format(b.name, _(b.status)))
		o = pos._outlet(b.outlet)
		if o.company != settings.company:
			frappe.throw(_("Moyasar is set up for company {0}, not {1}.").format(settings.company, o.company))
		if cint(pos._settings().require_shift) and not pos._open_shift(o.name):
			frappe.throw(_("Please open a shift before taking payments."))
		pos._apply_totals(b, pos.build_invoice(b, o))
		return frappe._dict(amount=flt(b.payable_amount, 2), company=o.company, outlet=o.name,
							description=_("Bill {0} · {1}").format(b.name, o.outlet_name))
	si = frappe.get_doc("Sales Invoice", reference_name)
	if si.docstatus != 1 or flt(si.outstanding_amount) <= 0:
		frappe.throw(_("Sales Invoice {0} has nothing to pay.").format(si.name))
	if si.company != settings.company or si.currency != settings.currency:
		frappe.throw(_("Sales Invoice {0} must be in {1} for company {2}.").format(si.name, settings.currency, settings.company))
	return frappe._dict(amount=flt(si.outstanding_amount, 2), company=si.company, outlet=None,
						description=_("Invoice {0}").format(si.name))


def _refresh_open_attempts(reference_doctype: str, reference_name: str) -> None:
	"""Before a new attempt, ask Moyasar about earlier unfinished ones for the same document, so an attempt that
	was actually paid is found (and settles the bill) instead of the guest being charged twice."""
	rows = frappe.get_all(
		"Moyasar Payment",
		filters={"reference_doctype": reference_doctype, "reference_name": reference_name,
				 "status": ["in", ["Pending", "Initiated", "Authorized"]], "creation": [">", add_days(now_datetime(), -2)]},
		fields=["name", "channel"],
	)
	if not rows:
		return
	client = MoyasarClient()
	for r in rows:
		try:
			res = processing.refresh_row(r.name, client)
		except MoyasarError as e:
			frappe.throw(_("Could not check an earlier card attempt ({0}) with Moyasar: {1}. Try again.").format(
				r.name, e.message))
		if res.get("not_found") and r.channel == "Card Form":
			processing.close_unused(r.name, "Cancelled")


def _new_attempt(reference_doctype, reference_name, settings, staff, channel):
	frappe.db.get_value(reference_doctype, reference_name, "name", for_update=True)  # one checkout at a time
	_refresh_open_attempts(reference_doctype, reference_name)
	if reference_doctype == "RPOS Bill" and frappe.db.get_value("RPOS Bill", reference_name, "status") == "Paid":
		return None, None
	guards.assert_no_card_payment_in_flight(reference_doctype, reference_name)
	info = _payable(reference_doctype, reference_name, settings)
	halalas = to_halalas(info.amount, settings.currency)
	if halalas < MIN_AMOUNT_HALALAS:
		frappe.throw(_("Card payments must be at least {0}.").format(
			frappe.format_value(MIN_AMOUNT_HALALAS / 100, {"fieldtype": "Currency", "options": settings.currency})))
	given_id = str(uuid.uuid4()) if channel == "Card Form" else None
	row = frappe.get_doc({
		"doctype": "Moyasar Payment",
		"status": "Pending",
		"channel": channel,
		"mode": settings.mode,
		"reference_doctype": reference_doctype,
		"reference_name": reference_name,
		"outlet": info.outlet,
		"company": info.company,
		"amount": info.amount,
		"amount_halalas": halalas,
		"currency": settings.currency,
		"given_id": given_id,
		"moyasar_id": given_id,  # Moyasar uses given_id as the payment id
		"initiated_by": frappe.session.user,
		"initiated_staff": staff.name if staff else None,
	}).insert(ignore_permissions=True)
	metadata = {"reference_doctype": reference_doctype, "reference_name": reference_name,
				"moyasar_payment_name": row.name, "site": frappe.local.site}
	return row, frappe._dict(info=info, metadata=metadata)


def _status(name: str) -> dict:
	row = frappe.db.get_value(
		"Moyasar Payment", name,
		["name", "status", "api_status", "payment_entry", "error_message", "needs_attention", "reference_doctype",
		 "reference_name", "payment_url", "amount", "currency", "card_scheme", "last4"], as_dict=True)
	out = {
		"name": row.name, "status": row.status, "settled": bool(row.payment_entry), "message": row.error_message,
		"needs_attention": row.needs_attention, "reference_doctype": row.reference_doctype,
		"reference_name": row.reference_name, "payment_url": row.payment_url, "amount": row.amount,
		"currency": row.currency, "card_scheme": row.card_scheme, "last4": row.last4,
		"final": row.status in ("Failed", "Amount Mismatch", "Refunded", "Voided", "Expired", "Cancelled")
		or bool(row.payment_entry) or bool(row.needs_attention and row.status in processing.PAID),
	}
	if row.payment_entry and row.reference_doctype == "RPOS Bill":
		from restaurant_pos import api as pos

		out["bill"] = pos.get_bill(row.reference_name)
		out["order"] = pos._order_dict(frappe.get_doc("RPOS Order", out["bill"]["order"]))
	return out


def _row_for_user(name: str):
	row = frappe.db.get_value("Moyasar Payment", name, ["name", "reference_doctype", "reference_name", "moyasar_id",
														 "status", "amount_halalas", "currency"], as_dict=True)
	if not row:
		frappe.throw(_("Card payment {0} not found").format(name), frappe.DoesNotExistError)
	_check_access(row.reference_doctype, row.reference_name)
	return row


def _require_roles(roles) -> None:
	if frappe.session.user != "Administrator" and not set(roles) & set(frappe.get_roles()):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


# --------------------------------------------------------------------------- POS / desk endpoints
@frappe.whitelist(methods=["POST"])
@rate_limit(limit=60, seconds=60)
def get_checkout_config(reference_doctype: str, reference_name: str) -> dict:
	"""Start a card attempt: creates a Pending Moyasar Payment with a fresh given_id and returns what the
	Moyasar Form needs. Never returns the secret key."""
	s = _require_enabled()
	staff = _check_access(reference_doctype, reference_name)
	row, ctx = _new_attempt(reference_doctype, reference_name, s, staff, "Card Form")
	if row is None:
		return {"already_paid": True}
	return {
		"name": row.name,
		"publishable_key": s.publishable_key,
		"amount_halalas": row.amount_halalas,
		"amount": row.amount,
		"currency": row.currency,
		"description": ctx.info.description,
		"callback_url": setup.callback_url(),
		"given_id": row.given_id,
		"metadata": ctx.metadata,
		"manual_capture": (s.capture_mode or "").startswith("Manual"),
		"mode": s.mode,
		"methods": ["creditcard"],
		"supported_networks": ["mada", "visa", "mastercard"],
		"form": FORM_ASSETS,
	}


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=60, seconds=60)
def attach_payment(moyasar_payment_name: str, payment_id: str) -> dict:
	"""Called by the Moyasar Form's on_completed (before any 3DS redirect). Re-fetches from the API."""
	row = _row_for_user(moyasar_payment_name)
	if payment_id != row.moyasar_id:
		frappe.log_error(title=f"Moyasar payment {row.name}: foreign payment id",
						 message=f"Browser reported payment {str(payment_id)[:64]} for {row.name}.")
		frappe.throw(_("This payment does not belong to this checkout."))
	return _refresh_quietly(row.name)


@frappe.whitelist()
def get_payment_status(moyasar_payment_name: str) -> dict:
	"""Status from our database only (the POS polls this every 2 seconds)."""
	_row_for_user(moyasar_payment_name)
	return _status(moyasar_payment_name)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=60)
def refresh_payment_status(moyasar_payment_name: str) -> dict:
	""""Check again": ask Moyasar now, then return our status."""
	row = _row_for_user(moyasar_payment_name)
	return _refresh_quietly(row.name)


@frappe.whitelist(methods=["POST"])
def abandon_checkout(moyasar_payment_name: str) -> dict:
	"""The card dialog was closed. If Moyasar never saw this attempt, mark it Cancelled."""
	row = _row_for_user(moyasar_payment_name)
	if row.status == "Pending":
		try:
			res = processing.refresh_row(row.name)
			if res.get("not_found"):
				processing.close_unused(row.name, "Cancelled")
		except MoyasarError:
			pass
	return _status(row.name)


def _refresh_quietly(name: str) -> dict:
	try:
		processing.refresh_row(name)
	except MoyasarError as e:
		frappe.logger("moyasar").warning({"refresh": name, "status": e.status, "code": e.code})
	return _status(name)


@frappe.whitelist(methods=["POST"])
def capture_payment(moyasar_payment_name: str, amount: float | str | None = None) -> dict:
	"""Capture an Authorized payment (capture mode Manual). Only the full authorized amount can close a bill."""
	row = _row_for_user(moyasar_payment_name)
	frappe.db.get_value("Moyasar Payment", row.name, "name", for_update=True)
	row = frappe.get_doc("Moyasar Payment", row.name)
	if row.status != "Authorized":
		frappe.throw(_("Only an Authorized payment can be captured (this one is {0}).").format(_(row.status)))
	halalas = int(row.amount_halalas) if amount in (None, "") else to_halalas(amount, row.currency)
	if halalas != int(row.amount_halalas):
		frappe.throw(_("Capture the full authorized amount ({0}); partial capture cannot close the bill.").format(row.amount))
	client = MoyasarClient()
	try:
		payment = client.capture_payment(row.moyasar_id, halalas)
	except MoyasarError as e:
		if not e.is_retryable:
			frappe.throw(_("Moyasar could not capture the payment: {0}").format(e.message))
		payment = client.fetch_payment(row.moyasar_id)  # did the capture happen? never retry blindly
	processing.process_payment_result(payment)
	return _status(row.name)


@frappe.whitelist(methods=["POST"])
def refund_payment(moyasar_payment_name: str, amount: float | str | None = None) -> dict:
	"""POST /payments/:id/refund (documented by Moyasar). Full refund by default. Managers / accounts only.
	The ERPNext side (credit note / cancelling the Payment Entry) stays a manual, flagged step."""
	_require_roles(REFUND_ROLES)
	return gateway_refund(moyasar_payment_name, amount)


def refund_left(row) -> int:
	"""Minor units still refundable on a Moyasar Payment row."""
	return int(row.captured_halalas or row.amount_halalas) - int(row.refunded_halalas or 0)


def gateway_refund(moyasar_payment_name: str, amount: float | str | None = None) -> dict:
	"""Refund at Moyasar. No role check: callers check it (refund_payment above; the POS refund of a bill after a
	manager approved it, ksa.posting.refund_bill). Raises when Moyasar refuses, so the caller's transaction rolls back."""
	row = frappe.get_doc("Moyasar Payment", moyasar_payment_name, for_update=True)
	if row.status not in ("Paid", "Captured", "Amount Mismatch") or (row.api_status or "") not in ("paid", "captured"):
		frappe.throw(_("Only a paid or captured payment can be refunded (this one is {0}).").format(_(row.status)))
	left = refund_left(row)
	halalas = left if amount in (None, "") else to_halalas(amount, row.currency)
	if halalas <= 0 or halalas > left:
		frappe.throw(_("Refund amount must be between 0.01 and {0}.").format(left / 100))
	client = MoyasarClient()
	try:
		payment = client.refund_payment(row.moyasar_id, halalas)
	except MoyasarError as e:
		if not e.is_retryable:
			frappe.throw(_("Moyasar could not refund the payment: {0}").format(e.message))
		payment = client.fetch_payment(row.moyasar_id)
	processing.process_payment_result(payment)
	if int(frappe.db.get_value("Moyasar Payment", row.name, "refunded_halalas") or 0) < int(row.refunded_halalas or 0) + halalas:
		frappe.throw(_("Moyasar did not confirm the refund of {0}. Check the payment in the Moyasar dashboard.").format(
			from_halalas(halalas, row.currency)))
	return _status(row.name)


@frappe.whitelist(methods=["POST"])
def void_payment(moyasar_payment_name: str) -> dict:
	"""POST /payments/:id/void: release an Authorized payment that will not be captured."""
	_require_roles(MANAGER_ROLES)
	row = frappe.get_doc("Moyasar Payment", moyasar_payment_name, for_update=True)
	if row.status != "Authorized":
		frappe.throw(_("Only an Authorized payment can be voided (this one is {0}).").format(_(row.status)))
	client = MoyasarClient()
	try:
		payment = client.void_payment(row.moyasar_id)
	except MoyasarError as e:
		if not e.is_retryable:
			frappe.throw(_("Moyasar could not void the payment: {0}").format(e.message))
		payment = client.fetch_payment(row.moyasar_id)
	processing.process_payment_result(payment)
	return _status(row.name)


# --------------------------------------------------------------------------- Mode B: QR / payment link
@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=60)
def create_payment_link(reference_doctype: str, reference_name: str) -> dict:
	"""A Moyasar invoice (hosted payment page) for table-side / delivery payment, shown as a QR code."""
	s = _require_enabled()
	if not s.enable_payment_links:
		frappe.throw(_("QR / payment links are not enabled in Moyasar Settings."))
	staff = _check_access(reference_doctype, reference_name)
	row, ctx = _new_attempt(reference_doctype, reference_name, s, staff, "Payment Link")
	if row is None:
		return {"already_paid": True}
	minutes = cint(s.payment_link_expiry_minutes) or 60
	expired_at = _utc_iso(add_to_date(now_datetime(), minutes=minutes))
	base = setup.site_url()
	try:
		inv = MoyasarClient().create_invoice(
			amount=int(row.amount_halalas), currency=row.currency, description=ctx.info.description,
			callback_url=base + setup.INVOICE_CALLBACK_PATH, success_url=base + setup.RETURN_PAGE,
			back_url=base + setup.RETURN_PAGE, expired_at=expired_at, metadata=ctx.metadata)
	except MoyasarError as e:
		if e.status in (403, 404, 405):
			frappe.throw(_("Moyasar invoices (payment links) are not available on this Moyasar account."))
		frappe.throw(_("Moyasar could not create the payment link: {0}").format(e.message))
	inv_id, url = inv.get("id"), inv.get("url")
	if not is_safe_id(inv_id) or not isinstance(url, str) or not url.startswith("https://"):
		frappe.throw(_("Unexpected answer from Moyasar when creating the payment link."))
	frappe.db.set_value("Moyasar Payment", row.name, {"moyasar_invoice_id": inv_id, "payment_url": url,
													  "status": "Initiated"})
	return {"name": row.name, "url": url, "qr": _qr_data_uri(url), "expires_in_minutes": minutes,
			"amount": row.amount, "currency": row.currency}


@frappe.whitelist(methods=["POST"])
def cancel_payment_link(moyasar_payment_name: str) -> dict:
	"""Stop waiting for a payment link locally (checks Moyasar first). If the guest still pays it later, the
	payment is recorded and flagged for refund because the bill was settled another way."""
	row = _row_for_user(moyasar_payment_name)
	_refresh_quietly(row.name)
	if frappe.db.get_value("Moyasar Payment", row.name, "status") == "Initiated":
		frappe.db.set_value("Moyasar Payment", row.name, {"status": "Cancelled", "last_checked_on": now_datetime()})
	return _status(row.name)


def _utc_iso(local_dt) -> str:
	"""System-timezone datetime -> ISO 8601 UTC string (format assumed for Moyasar's expired_at)."""
	from zoneinfo import ZoneInfo

	from frappe.utils import get_system_timezone

	aware = get_datetime(local_dt).replace(tzinfo=ZoneInfo(get_system_timezone()))
	return aware.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _qr_data_uri(text: str) -> str:
	import base64

	import pyqrcode

	buf = io.BytesIO()
	pyqrcode.create(text, error="M").svg(buf, scale=5, quiet_zone=2)
	return "data:image/svg+xml;base64," + base64.b64encode(buf.getvalue()).decode()


# --------------------------------------------------------------------------- System Manager buttons
@frappe.whitelist(methods=["POST"])
def test_connection() -> dict:
	frappe.only_for("System Manager")
	s = frappe.get_single("Moyasar Settings")
	sk = s.get_password("secret_key", raise_exception=False)
	if not sk or not s.publishable_key:
		return {"ok": False, "message": _("Enter both keys and save first.")}
	client = MoyasarClient(sk)
	try:
		client.ping()
		pk_ok = client.check_publishable_key(s.publishable_key)
	except MoyasarError as e:
		status = _("Invalid keys") if e.is_auth_error else _("Error")
		s.db_set("connection_status", status, update_modified=False)
		msg = _("Invalid Moyasar API keys.") if e.is_auth_error else _("Could not reach Moyasar: {0}").format(e.message)
		return {"ok": False, "message": msg}
	if pk_ok is False:
		s.db_set("connection_status", _("Invalid publishable key"), update_modified=False)
		return {"ok": False, "message": _("Moyasar rejected the Publishable Key.")}
	status = _("Connected ({0})").format(_(s.mode))
	s.db_set({"connection_status": status, "last_verified_on": now_datetime()}, update_modified=False)
	frappe.clear_document_cache("Moyasar Settings", "Moyasar Settings")
	return {"ok": True, "message": _("{0}. Secret key {1}, publishable key {2}. Webhook URL: {3}").format(
		status, mask(sk), mask(s.publishable_key), frappe.utils.escape_html(s.webhook_url or setup.webhook_url()))}


@frappe.whitelist(methods=["POST"])
def register_webhook() -> dict:
	frappe.only_for("System Manager")
	from restaurant_pos.restaurant_pos.doctype.moyasar_settings.moyasar_settings import apply_webhook_result

	s = frappe.get_single("Moyasar Settings")
	if not s.get_password("secret_key", raise_exception=False):
		return {"ok": False, "message": _("Enter the keys and save first.")}
	res = setup.register_webhook(s, force=True)
	apply_webhook_result(s, res)
	msg = res["message"]
	if not res.get("ok"):
		msg += "<br><br>" + setup.manual_webhook_instructions(s, show_secret=True)
	return {"ok": bool(res.get("ok")), "message": msg}


# --------------------------------------------------------------------------- guest: browser return
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=60, seconds=60)
def callback(id: str | None = None, **kwargs):
	"""Moyasar sends the browser here after the form / 3-D Secure with ?id=&status=&message=.
	Only `id` is used, to re-fetch the payment from the API; status and message are ignored."""
	name = frappe.db.get_value("Moyasar Payment", {"moyasar_id": id}, "name") if is_safe_id(id) else None
	if name and _settings().enabled:
		try:
			processing.process_payment_result(MoyasarClient().fetch_payment(id))
			frappe.local.flags.commit = True  # GET requests are rolled back unless told otherwise
		except MoyasarError as e:
			frappe.logger("moyasar").warning({"callback": name, "status": e.status, "code": e.code})
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Moyasar callback {name}")
	location = setup.RETURN_PAGE
	ref = frappe.db.get_value("Moyasar Payment", name, ["reference_doctype", "reference_name"], as_dict=True) if name else None
	if ref and ref.reference_doctype == "RPOS Bill":
		location = "/app/rpos?moyasar_payment=" + quote(name)
	elif ref and ref.reference_doctype == "Sales Invoice":
		location = "/app/sales-invoice/" + quote(ref.reference_name)
	return redirect(location, code=302)


# --------------------------------------------------------------------------- guest: webhooks
def _reply(status: int, **body) -> dict:
	frappe.local.response["http_status_code"] = status
	return body


class _DuplicateEvent(Exception):
	pass


def _save_log(log, existing) -> None:
	if existing:
		log.save(ignore_permissions=True)
		return
	try:
		log.insert(ignore_permissions=True)
	except frappe.UniqueValidationError:
		raise _DuplicateEvent from None  # the same event is being handled by a concurrent delivery


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=600, seconds=60)
def webhook(**kwargs):
	try:
		return _webhook()
	except _DuplicateEvent:
		frappe.db.rollback()
		return _reply(200, ok=True, duplicate=True)


def _webhook():
	"""Moyasar webhook. Auth = secret_token compared in constant time with our webhook secret.
	Answers fast: the payment is re-fetched and processed in a background job. Replays are dropped by event id."""
	req = frappe.request
	if (req.content_length or 0) > MAX_WEBHOOK_BYTES:
		return _reply(413, ok=False, error="payload too large")
	if (req.mimetype or "").lower() != "application/json":
		return _reply(415, ok=False, error="expected application/json")
	raw = req.get_data(cache=True)
	if len(raw) > MAX_WEBHOOK_BYTES:
		return _reply(413, ok=False, error="payload too large")
	try:
		event = json.loads(raw)
	except ValueError:
		return _reply(400, ok=False, error="invalid json")
	if not isinstance(event, dict):
		return _reply(400, ok=False, error="invalid event")

	event_id = str(event.get("id") or "")[:140]
	event_type = str(event.get("type") or "")[:140]
	settings = _settings()
	expected = settings.get_password("webhook_secret", raise_exception=False) or ""
	token = event.get("secret_token")
	if not expected or not isinstance(token, str) or not hmac.compare_digest(token.encode(), expected.encode()):
		frappe.log_error(title=f"Moyasar webhook {event_id or '?'} rejected",
						 message=f"Invalid secret_token for event type {event_type or '?'} from {frappe.local.request_ip}.")
		return _reply(401, ok=False, error="unauthorized")
	if not event_id or not event_type or not is_safe_id(event_id.replace(".", "")):
		return _reply(400, ok=False, error="missing id or type")
	if not settings.enabled:
		return _reply(200, ok=True, ignored="disabled")
	if "live" in event and bool(event.get("live")) != (settings.mode == "Live"):
		frappe.log_error(title=f"Moyasar webhook {event_id} ignored",
						 message=f"Event live={event.get('live')} but settings are in {settings.mode} mode.")
		return _reply(200, ok=True, ignored="mode mismatch")

	data = event.get("data") if isinstance(event.get("data"), dict) else {}
	existing = frappe.db.get_value("Moyasar Webhook Log", {"event_id": event_id}, ["name", "status"], as_dict=True)
	if existing and existing.status in ("Processed", "Ignored"):
		return _reply(200, ok=True, duplicate=True)
	log = frappe.get_doc("Moyasar Webhook Log", existing.name) if existing else frappe.get_doc({
		"doctype": "Moyasar Webhook Log", "event_id": event_id, "event_type": event_type,
		"live": 1 if event.get("live") else 0,
	})

	if event_type == "webhook_verification":
		webhook_id, code = str(data.get("webhook_id") or ""), str(data.get("verification_code") or "")
		if not is_safe_id(webhook_id) or not re.fullmatch(r"\d{6}", code):
			return _reply(400, ok=False, error="invalid verification event")
		if settings.webhook_id and webhook_id != settings.webhook_id:
			log.status, log.error = "Ignored", f"verification for unknown webhook {webhook_id}"
			_save_log(log, existing)
			return _reply(200, ok=True, ignored="unknown webhook")
		_save_log(log, existing)
		frappe.enqueue("restaurant_pos.moyasar.api.verify_webhook_job", queue="short", log_name=log.name,
					   webhook_id=webhook_id, code=code, enqueue_after_commit=True, now=frappe.flags.in_test)
		return _reply(200, ok=True)

	if not event_type.startswith("payment_"):
		log.status = "Ignored"
		_save_log(log, existing)
		return _reply(200, ok=True, ignored=event_type)

	payment_id = data.get("id")
	if not is_safe_id(payment_id):
		return _reply(400, ok=False, error="missing payment id")
	log.payment_id = payment_id
	_save_log(log, existing)
	frappe.enqueue("restaurant_pos.moyasar.api.process_webhook_event", queue="short", log_name=log.name,
				   enqueue_after_commit=True, now=frappe.flags.in_test,
				   job_id=f"moyasar-webhook-{log.name}", deduplicate=not frappe.flags.in_test)
	return _reply(200, ok=True)


def process_webhook_event(log_name: str) -> None:
	"""Background job: re-fetch the payment named by a webhook and process it (body status is never used)."""
	log = frappe.get_doc("Moyasar Webhook Log", log_name)
	if log.status in ("Processed", "Ignored"):
		return
	try:
		res = processing.process_payment_result(MoyasarClient().fetch_payment(log.payment_id))
		log.status = "Processed" if res.get("ok") else "Ignored"
		log.error = None if res.get("ok") else res.get("reason")
	except MoyasarError as e:
		log.status, log.error = "Error", f"{e.status} {e.code}: {e.message}"[:500]
	except Exception as e:
		frappe.db.rollback()
		log.reload()
		frappe.log_error(title=f"Moyasar webhook {log.event_id}")
		log.status, log.error = "Error", str(e)[:500]
	log.save(ignore_permissions=True)


def verify_webhook_job(log_name: str, webhook_id: str, code: str) -> None:
	"""Answer Moyasar's webhook_verification event (POST /webhooks/:id/verify)."""
	log = frappe.get_doc("Moyasar Webhook Log", log_name)
	client = MoyasarClient()
	error = None
	for attempt in range(3):
		try:
			client.verify_webhook(webhook_id, code)
			error = None
			break
		except MoyasarError as e:
			error = f"{e.status} {e.code}: {e.message}"
			if e.code == "webhook_already_verified":
				error = None
				break
			if e.code in ("webhook_verification_expired", "webhook_verification_locked") or attempt == 2:
				break
			time.sleep(0 if frappe.flags.in_test else 3)
	s = frappe.get_single("Moyasar Settings")
	if error:
		s.db_set("webhook_status", _("Verification failed: {0}").format(error)[:140], update_modified=False)
		log.status, log.error = "Error", error[:500]
	else:
		s.db_set({"webhook_id": webhook_id, "webhook_verified": 1, "webhook_status": _("Registered and verified")},
				 update_modified=False)
		log.status = "Processed"
	frappe.clear_document_cache("Moyasar Settings", "Moyasar Settings")
	log.save(ignore_permissions=True)


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=120, seconds=60)
def invoice_callback(**kwargs):
	"""Moyasar's per-invoice notification when a payment link is paid. It carries no secret, so it is only a
	hint: we look up our row by invoice id and re-fetch everything from the API in a background job."""
	raw = frappe.request.get_data(cache=True)
	if len(raw) > MAX_WEBHOOK_BYTES:
		return _reply(413, ok=False)
	try:
		body = json.loads(raw) if raw else dict(frappe.form_dict)
	except ValueError:
		body = dict(frappe.form_dict)
	inv_id = body.get("id") if isinstance(body, dict) else None
	if not is_safe_id(inv_id):
		return _reply(400, ok=False)
	name = frappe.db.get_value("Moyasar Payment", {"moyasar_invoice_id": inv_id}, "name")
	if name and _settings().enabled:
		frappe.enqueue("restaurant_pos.moyasar.reconcile.refresh_one", queue="short", name=name,
					   enqueue_after_commit=True, now=frappe.flags.in_test)
	return _reply(200, ok=True)
