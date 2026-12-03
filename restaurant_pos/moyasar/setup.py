"""Records Moyasar needs in ERPNext, and webhook registration. Called from Moyasar Settings."""

from __future__ import annotations

import ipaddress
from urllib.parse import urlparse

import frappe
from frappe import _

from restaurant_pos.moyasar.client import MoyasarClient, MoyasarError

GATEWAY = "Moyasar"
MODE_OF_PAYMENT = "Moyasar"
WEBHOOK_PATH = "/api/method/restaurant_pos.moyasar.api.webhook"
CALLBACK_PATH = "/api/method/restaurant_pos.moyasar.api.callback"
INVOICE_CALLBACK_PATH = "/api/method/restaurant_pos.moyasar.api.invoice_callback"
RETURN_PAGE = "/moyasar-return"


def site_url() -> str:
	return frappe.utils.get_url().rstrip("/")


def webhook_url() -> str:
	return site_url() + WEBHOOK_PATH


def callback_url() -> str:
	return site_url() + CALLBACK_PATH


def is_public_https(url: str) -> tuple[bool, bool]:
	"""(is_https, looks_public) for a URL. 'Public' = not localhost / private / link-local IP / .local."""
	p = urlparse(url)
	host = (p.hostname or "").lower()
	public = bool(host) and host != "localhost" and not host.endswith((".local", ".localhost", ".internal"))
	try:
		ip = ipaddress.ip_address(host)
		public = not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved)
	except ValueError:
		pass
	return p.scheme == "https", public


# --------------------------------------------------------------------------- accounting
def default_company() -> str | None:
	outlet = frappe.db.get_single_value("RPOS Settings", "default_outlet")
	company = frappe.db.get_value("RPOS Outlet", outlet, "company") if outlet else None
	return company or frappe.defaults.get_global_default("company") or frappe.db.get_value("Company", {}, "name")


def candidate_accounts(company: str, currency: str) -> list[str]:
	"""Bank-type leaf accounts of the company in the gateway currency."""
	return frappe.get_all(
		"Account",
		filters={"company": company, "account_type": "Bank", "is_group": 0, "disabled": 0, "account_currency": currency},
		pluck="name",
		order_by="lft asc",
	)


def pick_payment_account(company: str, currency: str) -> str | None:
	"""The company's default bank account if it fits, else the only fitting Bank account, else None."""
	default = frappe.get_cached_value("Company", company, "default_bank_account")
	options = candidate_accounts(company, currency)
	if default and default in options:
		return default
	return options[0] if len(options) == 1 else None


def ensure_mode_of_payment(company: str | None = None, account: str | None = None) -> str:
	"""Mode of Payment "Moyasar" (type Bank), with the company's default account set to `account`."""
	if not frappe.db.exists("Mode of Payment", MODE_OF_PAYMENT):
		frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": MODE_OF_PAYMENT, "type": "Bank", "enabled": 1}).insert(
			ignore_permissions=True
		)
	if company and account:
		mop = frappe.get_doc("Mode of Payment", MODE_OF_PAYMENT)
		row = next((r for r in mop.accounts if r.company == company), None)
		if not row:
			mop.append("accounts", {"company": company, "default_account": account})
			mop.save(ignore_permissions=True)
		elif row.default_account != account:
			row.default_account = account
			mop.save(ignore_permissions=True)
	return MODE_OF_PAYMENT


def payments_app_available() -> bool:
	return bool(frappe.db.exists("DocType", "Payment Gateway")) and frappe.db.table_exists("Payment Gateway")


def ensure_payment_gateway(company: str | None = None, account: str | None = None) -> str | None:
	"""Payment Gateway "Moyasar" + its Payment Gateway Account, only when the `payments` app provides
	the Payment Gateway DocType. Returns the Payment Gateway Account name (or None)."""
	if not payments_app_available():
		return None
	if not frappe.db.exists("Payment Gateway", GATEWAY):
		frappe.get_doc({"doctype": "Payment Gateway", "gateway": GATEWAY}).insert(ignore_permissions=True)
	if not (company and account):
		return None
	existing = frappe.db.get_value("Payment Gateway Account", {"payment_gateway": GATEWAY, "company": company,
																	"payment_account": account}, "name")
	if existing:
		return existing
	return frappe.get_doc(
		{"doctype": "Payment Gateway Account", "payment_gateway": GATEWAY, "company": company, "payment_account": account}
	).insert(ignore_permissions=True).name


# --------------------------------------------------------------------------- webhook registration
def register_webhook(settings, force: bool = False) -> dict:
	"""Best effort: make sure exactly one Moyasar webhook points at our URL with our secret.
	Returns {"ok": bool, "message": str, "verified": bool|None}. Never raises for API failures."""
	url = settings.webhook_url or webhook_url()
	secret = settings.get_password("webhook_secret", raise_exception=False)
	if not secret:
		return {"ok": False, "message": _("Save the settings first to generate a webhook secret.")}
	try:
		client = MoyasarClient()
		hooks = client.list_webhooks()
		ours = [h for h in hooks if (h.get("url") or "").rstrip("/") == url.rstrip("/")]
		known = next((h for h in ours if h.get("id") == settings.webhook_id), None)
		if known and not force:
			return {"ok": True, "message": _("Webhook already registered."), "verified": settings.webhook_verified,
					"id": known.get("id")}
		if ours and not force:
			return {"ok": False, "message": _(
				"A webhook for this URL already exists in Moyasar but was not created from these settings, so its "
				"secret is unknown. Use Register Webhook to replace it, or delete it in the Moyasar dashboard."
			)}
		for h in ours:  # force: replace, so Moyasar holds our current secret
			client.delete_webhook(h["id"])
		created = client.register_webhook(url, secret)
	except MoyasarError as e:
		return {"ok": False, "message": _("Could not register the webhook automatically ({0}).").format(e.message)}
	verified = created.get("verified")
	return {"ok": True, "id": created.get("id"), "verified": True if verified is None else bool(verified),
			"message": _("Webhook registered.") if verified is not False else _(
				"Webhook registered. Moyasar is sending a verification code to it; it is confirmed automatically.")}


def manual_webhook_instructions(settings, show_secret: bool = False) -> str:
	"""How to add the webhook by hand. The secret is shown only when a System Manager clicks
	Register Webhook (never on a plain save, never in logs)."""
	secret = settings.get_password("webhook_secret", raise_exception=False) if show_secret else None
	secret_html = (f"<code>{frappe.utils.escape_html(secret)}</code>" if secret
				   else _("click <b>Register Webhook</b> to display it"))
	return _(
		"If automatic registration is not possible, add the webhook yourself in the Moyasar dashboard "
		"(Settings → Webhooks):<br><b>URL:</b> <code>{0}</code><br><b>Secret token:</b> {1}<br><b>Events:</b> "
		"payment_paid, payment_failed, payment_authorized, payment_captured, payment_refunded, payment_voided, "
		"payment_abandoned"
	).format(frappe.utils.escape_html(settings.webhook_url or webhook_url()), secret_html)
