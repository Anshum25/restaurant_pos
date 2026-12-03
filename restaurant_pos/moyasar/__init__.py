"""Moyasar payment gateway (mada, Visa, Mastercard) for Restaurant POS.

Card data never touches this server: the browser sends it straight to Moyasar through the
official Moyasar Form, and we only ever see a payment id, which we re-fetch from the API.

Modules:
	utils       money helpers (halalas), masking, card-field stripping
	client      MoyasarClient: HTTP access to https://api.moyasar.com/v1
	processing  process_payment_result(): the one idempotent state machine + settlement
	api         whitelisted endpoints (checkout config, callback, webhook, capture, refund ...)
	setup       accounting records and webhook registration used by Moyasar Settings
	guards      stop a bill from being changed/settled while a card payment is in flight
	reconcile   15-minute scheduler job that heals missed webhooks
	devtools    `bench execute restaurant_pos.moyasar.devtools.smoke_test`
"""
