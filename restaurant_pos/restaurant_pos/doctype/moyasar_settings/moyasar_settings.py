# Copyright (c) 2026, Restaurant POS and contributors
"""Moyasar Settings: paste the keys, save, and the gateway checks them, sets up accounting and registers
its webhook. System Manager only."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from restaurant_pos.moyasar import setup
from restaurant_pos.moyasar.client import MoyasarClient, MoyasarError
from restaurant_pos.moyasar.utils import key_mode


class MoyasarSettings(Document):
	def validate(self):
		self.publishable_key = (self.publishable_key or "").strip() or None
		if self.secret_key and not self.is_dummy_password(self.secret_key):
			self.secret_key = self.secret_key.strip()
		pk = self.publishable_key
		sk = self.get_password("secret_key", raise_exception=False)

		self._validate_key_prefixes(pk, sk)
		self.mode = key_mode(sk) or key_mode(pk)
		if self.enabled and not (pk and sk):
			frappe.throw(_("Enter both the Publishable Key and the Secret Key to enable Moyasar."))

		if not self.webhook_secret:
			self.webhook_secret = frappe.generate_hash(length=32)
		self.flags.webhook_secret_changed = bool(self.webhook_secret) and not self.is_dummy_password(self.webhook_secret)
		self.currency = self.currency or "SAR"
		self.capture_mode = self.capture_mode or "Automatic"
		self.webhook_url = setup.webhook_url()

		is_https, is_public = setup.is_public_https(self.webhook_url)
		if self.enabled and self.mode == "Live" and not is_https:
			frappe.throw(_("Live mode needs an HTTPS site URL for the Moyasar callback and webhook ({0}).").format(self.webhook_url))
		if self.enabled and self.mode == "Test" and not is_public:
			frappe.msgprint(
				_("This site ({0}) does not look publicly reachable, so Moyasar cannot deliver webhooks to it. "
				  "Payments still work through the browser callback and the 15-minute reconciliation job.").format(
					setup.site_url()),
				indicator="orange", alert=True,
			)

		if not self.enabled:
			self.connection_status = _("Disabled")
			return
		self._validate_accounting()
		if not self.flags.skip_remote:
			self._check_connection(pk, sk)

	@staticmethod
	def _validate_key_prefixes(pk: str | None, sk: str | None) -> None:
		if pk and not pk.startswith(("pk_test_", "pk_live_")):
			frappe.throw(_("The Publishable Key must start with pk_test_ or pk_live_."), title=_("Invalid key"))
		if sk and not sk.startswith(("sk_test_", "sk_live_")):
			frappe.throw(_("The Secret Key must start with sk_test_ or sk_live_."), title=_("Invalid key"))
		if pk and sk and key_mode(pk) != key_mode(sk):
			frappe.throw(
				_("The keys are from different modes: the Publishable Key is {0} and the Secret Key is {1}. "
				  "Use two test keys or two live keys.").format(_(key_mode(pk)), _(key_mode(sk))),
				title=_("Keys do not match"),
			)

	def _validate_accounting(self) -> None:
		pos_company = setup.default_company()
		if not self.company or (
			frappe.get_cached_value("Company", self.company, "default_currency") != self.currency
			and pos_company and frappe.get_cached_value("Company", pos_company, "default_currency") == self.currency
		):
			# a new form pre-fills the user's default company; prefer the POS outlet's company in the gateway currency
			self.company = pos_company
			self.payment_account = None
		if not self.company:
			frappe.throw(_("Set the Company that receives Moyasar payments."))
		company_currency = frappe.get_cached_value("Company", self.company, "default_currency")
		if company_currency != self.currency:
			frappe.throw(
				_("Moyasar charges in {0}, but company {1} keeps its books in {2}. Choose a {0} company.").format(
					self.currency, self.company, company_currency)
			)
		if self.payment_account:
			acc = frappe.get_cached_value("Account", self.payment_account,
										  ["company", "account_currency", "is_group", "account_type"], as_dict=True)
			if not acc or acc.company != self.company or acc.is_group or acc.account_currency != self.currency:
				frappe.throw(
					_("Account {0} must be a ledger (not group) account of {1} in {2}.").format(
						self.payment_account, self.company, self.currency)
				)
			return
		self.payment_account = setup.pick_payment_account(self.company, self.currency)
		if not self.payment_account:
			options = setup.candidate_accounts(self.company, self.currency)
			frappe.throw(
				_("Choose the Moyasar Clearing / Bank Account. Bank accounts in {0} for {1}: {2}").format(
					self.currency, self.company, ", ".join(options) if options else _("none, create one first"))
			)

	def _check_connection(self, pk: str, sk: str) -> None:
		client = MoyasarClient(sk)
		try:
			client.ping()
		except MoyasarError as e:
			self.connection_status = _("Error")
			if e.is_auth_error:
				frappe.throw(_("Invalid Moyasar API keys: Moyasar rejected the Secret Key."), title=_("Not connected"))
			if e.is_retryable:
				frappe.throw(_("Could not reach Moyasar right now ({0}). Check the server's internet access and save again.").format(
					e.message), title=_("Not connected"))
			frappe.throw(_("Moyasar answered with an error: {0}").format(e.message), title=_("Not connected"))
		if client.check_publishable_key(pk) is False:
			frappe.throw(_("Invalid Moyasar API keys: Moyasar rejected the Publishable Key."), title=_("Not connected"))
		self.connection_status = _("Connected ({0})").format(_(self.mode))
		self.last_verified_on = now_datetime()

	def on_update(self):
		frappe.clear_document_cache(self.doctype, self.name)
		if not self.enabled:
			return
		mop = setup.ensure_mode_of_payment(self.company, self.payment_account)
		pga = setup.ensure_payment_gateway(self.company, self.payment_account)
		updates = {}
		if self.mode_of_payment != mop:
			updates["mode_of_payment"] = mop
		if pga and self.default_payment_gateway_account != pga:
			updates["default_payment_gateway_account"] = pga
		if updates:
			self.db_set(updates, update_modified=False)

		needs_webhook = (not self.webhook_id or self.flags.webhook_secret_changed
						 or self.has_value_changed("webhook_url") or self.has_value_changed("mode"))
		if needs_webhook and not self.flags.skip_remote:
			res = setup.register_webhook(self, force=bool(self.webhook_id))
			apply_webhook_result(self, res)
			if res.get("ok"):
				frappe.msgprint(res["message"], indicator="green", alert=True)
			else:
				frappe.msgprint(res["message"] + "<br><br>" + setup.manual_webhook_instructions(self),
								title=_("Webhook not registered"), indicator="orange")


def apply_webhook_result(settings, res: dict) -> None:
	if res.get("ok") and res.get("id"):
		settings.db_set({
			"webhook_id": res["id"],
			"webhook_verified": 1 if res.get("verified") else 0,
			"webhook_status": _("Registered and verified") if res.get("verified") else _("Registered, waiting for verification"),
		}, update_modified=False)
	elif not res.get("ok"):
		settings.db_set("webhook_status", (res.get("message") or "")[:140], update_modified=False)
	frappe.clear_document_cache(settings.doctype, settings.name)
