"""HTTP client for the Moyasar API (https://api.moyasar.com/v1).

Auth is HTTP Basic with the secret key as username and an empty password. The secret key is read
from Moyasar Settings with get_password and never logged. Only idempotent calls are retried:
GET requests, and POST /payments when it carries a given_id (Moyasar returns the same payment
for a repeated given_id). Capture / refund / void / webhook calls are never retried blindly;
after a timeout, callers re-fetch the payment instead.
"""

from __future__ import annotations

import time
from typing import Any

import frappe
import requests

from restaurant_pos.moyasar.utils import is_safe_id, mask

BASE_URL = "https://api.moyasar.com/v1"
TIMEOUT = 15  # seconds, per request
RETRY_ATTEMPTS = 3
RETRY_BACKOFF = (0.5, 1.5)  # seconds before attempt 2 and 3
WEBHOOK_EVENTS = [
	"payment_paid",
	"payment_failed",
	"payment_authorized",
	"payment_captured",
	"payment_refunded",
	"payment_voided",
	"payment_abandoned",
]

_session: requests.Session | None = None


def _get_session() -> requests.Session:
	global _session
	if _session is None:
		_session = requests.Session()
		_session.headers.update({"Accept": "application/json", "User-Agent": "restaurant-pos-moyasar/1.0"})
	return _session


class MoyasarError(Exception):
	"""An API or network error. status=0 means the request never got an HTTP answer."""

	def __init__(self, status: int, code: str | None, message: str, errors: Any = None):
		super().__init__(f"Moyasar {status} {code or ''}: {message}".strip())
		self.status = status
		self.code = code
		self.message = message
		self.errors = errors

	@property
	def is_auth_error(self) -> bool:
		return self.status in (401, 403)

	@property
	def is_not_found(self) -> bool:
		return self.status == 404

	@property
	def is_retryable(self) -> bool:
		return self.status == 0 or self.status >= 500 or self.status == 429


def _check_id(value: Any, what: str = "id") -> str:
	if not is_safe_id(value):
		raise MoyasarError(400, "invalid_id", f"Invalid Moyasar {what}")
	return value


class MoyasarClient:
	"""Thin wrapper over the Moyasar REST API. Build with MoyasarClient() to use Moyasar Settings."""

	def __init__(self, secret_key: str | None = None, base_url: str = BASE_URL, timeout: int = TIMEOUT):
		if secret_key is None:
			secret_key = frappe.get_single("Moyasar Settings").get_password("secret_key", raise_exception=False)
		if not secret_key:
			raise MoyasarError(401, "missing_key", "Moyasar secret key is not set in Moyasar Settings")
		self._secret_key = secret_key
		self.base_url = base_url.rstrip("/")
		self.timeout = timeout

	def __repr__(self) -> str:
		return f"<MoyasarClient {mask(self._secret_key)}>"

	# ------------------------------------------------------------------ transport
	def _request(
		self,
		method: str,
		path: str,
		*,
		params: dict | None = None,
		json: dict | None = None,
		retry: bool = False,
		auth_key: str | None = None,
	) -> dict:
		url = f"{self.base_url}{path}"
		attempts = RETRY_ATTEMPTS if retry else 1
		last: MoyasarError | None = None
		for attempt in range(attempts):
			if attempt:
				time.sleep(RETRY_BACKOFF[min(attempt - 1, len(RETRY_BACKOFF) - 1)])
			try:
				resp = _get_session().request(
					method, url, params=params, json=json, auth=(auth_key or self._secret_key, ""), timeout=self.timeout
				)
			except (requests.Timeout, requests.ConnectionError) as e:
				last = MoyasarError(0, "network_error", f"Could not reach Moyasar ({type(e).__name__})")
				continue
			except requests.RequestException as e:
				raise MoyasarError(0, "network_error", f"Request to Moyasar failed ({type(e).__name__})") from None
			if resp.status_code < 400:
				try:
					return resp.json() if resp.content else {}
				except ValueError:
					raise MoyasarError(resp.status_code, "bad_response", "Moyasar returned a non-JSON response") from None
			last = self._error_from(resp)
			if not last.is_retryable:
				break
		self._log_failure(method, path, last)
		raise last

	@staticmethod
	def _error_from(resp: requests.Response) -> MoyasarError:
		code, message, errors = None, resp.reason or "Error", None
		try:
			body = resp.json()
			if isinstance(body, dict):
				code = body.get("type")
				message = body.get("message") or message
				errors = body.get("errors")
		except ValueError:
			pass
		return MoyasarError(resp.status_code, code, str(message)[:300], errors)

	def _log_failure(self, method: str, path: str, err: MoyasarError | None) -> None:
		if err is None:
			return
		frappe.logger("moyasar").warning(
			{"method": method, "path": path, "status": err.status, "code": err.code, "message": err.message,
			 "key": mask(self._secret_key)}
		)

	# ------------------------------------------------------------------ payments
	def create_payment(
		self,
		*,
		given_id: str,
		amount: int,
		currency: str,
		description: str,
		callback_url: str | None,
		source: dict,
		metadata: dict | None = None,
	) -> dict:
		"""POST /payments. Server-side creation is only for non-card sources (e.g. a saved `token`).
		Raw card sources are refused here: card data must go from the browser straight to Moyasar."""
		if not given_id:
			raise ValueError("given_id is required: it is the idempotency key of the payment")
		if (source or {}).get("type") == "creditcard" or any(k in (source or {}) for k in ("number", "cvc")):
			raise ValueError("Raw card data must never pass through this server; use the Moyasar Form")
		if not isinstance(amount, int) or isinstance(amount, bool):
			raise ValueError("amount must be an integer number of minor units")
		body = {"given_id": given_id, "amount": amount, "currency": currency, "description": description,
				"source": source, "metadata": metadata or {}}
		if callback_url:
			body["callback_url"] = callback_url
		return self._request("POST", "/payments", json=body, retry=True)

	def fetch_payment(self, payment_id: str) -> dict:
		"""GET /payments/:id: the single source of truth for status and amount."""
		return self._request("GET", f"/payments/{_check_id(payment_id, 'payment id')}", retry=True)

	def list_payments(self, page: int = 1, filters: dict | None = None) -> dict:
		"""GET /payments. Returns {"payments": [...], "meta": {current_page, next_page, total_pages, ...}}.
		filters: id, status, created[gt], created[lt], updated[gt], updated[lt], metadata[key], ..."""
		params = {"page": int(page or 1)}
		params.update({k: v for k, v in (filters or {}).items() if v not in (None, "")})
		return self._request("GET", "/payments", params=params, retry=True)

	def capture_payment(self, payment_id: str, amount_halalas: int | None = None) -> dict:
		"""POST /payments/:id/capture for an `authorized` (manual) payment. Not retried."""
		body = {} if amount_halalas is None else {"amount": int(amount_halalas)}
		return self._request("POST", f"/payments/{_check_id(payment_id, 'payment id')}/capture", json=body)

	def refund_payment(self, payment_id: str, amount_halalas: int | None = None) -> dict:
		"""POST /payments/:id/refund (full refund when amount is omitted). Not retried."""
		body = {} if amount_halalas is None else {"amount": int(amount_halalas)}
		return self._request("POST", f"/payments/{_check_id(payment_id, 'payment id')}/refund", json=body)

	def void_payment(self, payment_id: str) -> dict:
		"""POST /payments/:id/void for an authorized payment that will not be captured. Not retried."""
		return self._request("POST", f"/payments/{_check_id(payment_id, 'payment id')}/void", json={})

	# ------------------------------------------------------------------ invoices (payment links)
	def create_invoice(
		self,
		*,
		amount: int,
		currency: str,
		description: str,
		callback_url: str | None = None,
		success_url: str | None = None,
		back_url: str | None = None,
		expired_at: str | None = None,
		metadata: dict | None = None,
	) -> dict:
		"""POST /invoices: a hosted payment page (used for QR / payment links). Not retried."""
		body = {"amount": int(amount), "currency": currency, "description": description, "metadata": metadata or {}}
		for k, v in (("callback_url", callback_url), ("success_url", success_url), ("back_url", back_url),
					 ("expired_at", expired_at)):
			if v:
				body[k] = v
		return self._request("POST", "/invoices", json=body)

	def fetch_invoice(self, invoice_id: str) -> dict:
		"""GET /invoices/:id. NOTE: path assumed from REST conventions; not on the docs pages we checked."""
		return self._request("GET", f"/invoices/{_check_id(invoice_id, 'invoice id')}", retry=True)

	# ------------------------------------------------------------------ webhooks
	def list_webhooks(self) -> list[dict]:
		return (self._request("GET", "/webhooks", retry=True) or {}).get("webhooks") or []

	def register_webhook(self, url: str, shared_secret: str, events: list[str] | None = None) -> dict:
		"""POST /webhooks. Response has `verified`; if false, Moyasar sends a webhook_verification event."""
		body = {"http_method": "post", "url": url, "shared_secret": shared_secret, "events": events or WEBHOOK_EVENTS}
		return self._request("POST", "/webhooks", json=body)

	def delete_webhook(self, webhook_id: str) -> dict:
		return self._request("DELETE", f"/webhooks/{_check_id(webhook_id, 'webhook id')}")

	def verify_webhook(self, webhook_id: str, code: str) -> dict:
		"""POST /webhooks/:id/verify with the 6-digit code from the webhook_verification event."""
		return self._request("POST", f"/webhooks/{_check_id(webhook_id, 'webhook id')}/verify", json={"code": str(code)})

	def resend_webhook_verification(self, webhook_id: str) -> dict:
		return self._request("POST", f"/webhooks/{_check_id(webhook_id, 'webhook id')}/resend_verification", json={})

	# ------------------------------------------------------------------ key checks
	def ping(self) -> None:
		"""Lightest authenticated call: list payments filtered to an id that cannot exist."""
		self.list_payments(1, {"id": "00000000-0000-4000-8000-000000000000"})

	def check_publishable_key(self, publishable_key: str) -> bool | None:
		"""True/False if Moyasar accepts/rejects the publishable key, None if it cannot tell.
		Sends an empty POST /payments with the publishable key: a valid key gets a validation error
		(nothing is created), an invalid key gets 401."""
		try:
			self._request("POST", "/payments", json={}, auth_key=publishable_key)
		except MoyasarError as e:
			if e.is_auth_error:
				return False
			if e.status in (400, 422):
				return True
			return None
		return None
