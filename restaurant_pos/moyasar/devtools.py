"""Sandbox smoke test:

	bench --site <site> execute restaurant_pos.moyasar.devtools.smoke_test

Uses the keys saved in Moyasar Settings (test keys recommended), calls the list endpoint and prints the
connection status, mode and webhook URL. Keys are printed masked only.

Moyasar sandbox test cards: https://docs.moyasar.com/docs/guides/card-payments/test-cards.md
(random card numbers fail in test mode; use the cards from that page).
"""

from __future__ import annotations

import frappe

from restaurant_pos.moyasar.client import MoyasarClient, MoyasarError
from restaurant_pos.moyasar.setup import is_public_https, webhook_url
from restaurant_pos.moyasar.utils import key_mode, mask

TEST_CARDS_URL = "https://docs.moyasar.com/docs/guides/card-payments/test-cards.md"


def smoke_test() -> None:
	s = frappe.get_single("Moyasar Settings")
	sk = s.get_password("secret_key", raise_exception=False)
	url = s.webhook_url or webhook_url()
	is_https, is_public = is_public_https(url)
	print(f"Enabled:          {bool(s.enabled)}")
	print(f"Mode (from key):  {key_mode(sk) or key_mode(s.publishable_key) or 'unknown'}")
	print(f"Publishable key:  {mask(s.publishable_key) or '(not set)'}")
	print(f"Secret key:       {mask(sk) or '(not set)'}")
	print(f"Webhook URL:      {url}  (https={is_https}, public={is_public})")
	print(f"Webhook:          {s.webhook_status or '(not registered)'}  id={s.webhook_id or '-'}")
	print(f"Company/account:  {s.company or '-'} / {s.payment_account or '-'}  MoP={s.mode_of_payment or '-'}")
	if not sk:
		print("Connection:       NOT TESTED (no secret key saved)")
		return
	try:
		res = MoyasarClient(sk).list_payments(page=1)
	except MoyasarError as e:
		print(f"Connection:       FAILED ({e.status} {e.code}: {e.message})")
		return
	meta = res.get("meta") or {}
	print(f"Connection:       OK, GET /payments answered (total_count={meta.get('total_count', '?')})")
	pending = frappe.db.count("Moyasar Payment", {"status": ["in", ["Pending", "Initiated", "Authorized"]]})
	attention = frappe.db.count("Moyasar Payment", {"needs_attention": 1})
	print(f"Local ledger:     {pending} open attempt(s), {attention} needing attention")
	print(f"Test cards:       {TEST_CARDS_URL}")
