"""HTTP client for Eat App: Concierge API v2 and POS Open API v3. Every call goes through the shared token bucket,
never logs secrets, and raises EatAppError with the HTTP status so callers can decide to retry."""

import frappe
from frappe import _
from frappe.utils.password import get_decrypted_password

from restaurant_pos.eatapp import core

HOSTS = {"Sandbox": "https://api.eat-sandbox.co", "Production": "https://api.eatapp.co"}
SETTINGS = "RPOS Eat App Settings"
TIMEOUT = 20


class EatAppError(Exception):
	def __init__(self, message, http_status=None, body=None):
		super().__init__(message)
		self.http_status = http_status
		self.body = body

	@property
	def retryable(self):
		return core.is_retryable(self.http_status)


class RateLimited(EatAppError):
	def __init__(self, wait):
		super().__init__(f"rate limited, retry in {wait:.0f}s", 429)
		self.wait = wait


class _RedisStore:
	def get(self, k):
		return frappe.cache().get_value(k)

	def set(self, k, v):
		frappe.cache().set_value(k, v, expires_in_sec=3600)


def settings():
	return frappe.get_cached_doc(SETTINGS)


def bucket(s=None):
	s = s or settings()
	return core.TokenBucket(s.rate_limit_per_minute or 60, _RedisStore(), key=f"rpos_eatapp_bucket::{frappe.local.site}")


class EatAppClient:
	def __init__(self, s=None, tokens=None):
		self.s = s or settings()
		self.tokens = tokens or {}  # typed on the settings screen but not saved yet (Test connection)

	def secret(self, field):
		return self.tokens.get(field) or get_decrypted_password(SETTINGS, SETTINGS, field, raise_exception=False) or ""

	@property
	def host(self):
		return (self.s.api_host or HOSTS.get(self.s.environment or "Sandbox", HOSTS["Sandbox"])).rstrip("/")

	def concierge(self, method, path, restaurant_id=None, group_id=None, params=None, body=None):
		headers = {}
		if restaurant_id:
			headers["X-Restaurant-ID"] = str(restaurant_id)
		if group_id:
			headers["X-Group-ID"] = str(group_id)
		return self._send(method, f"{self.host}/concierge/v2{path}", self.secret("api_token"), headers, params, body)

	def pos(self, method, path, body=None):
		base = (self.s.pos_api_base or "").rstrip("/")
		if not base:
			raise EatAppError(_("POS API base URL is not set (TODO(EATAPP-CONFIRM))"), 0)
		token = self.secret("pos_api_token") or self.secret("api_token")
		return self._send(method, base + path, token, {}, None, body)

	def _send(self, method, url, token, headers, params, body):
		import requests

		if not token:
			raise EatAppError(_("Eat App API token is not set"), 401)
		wait = bucket(self.s).try_acquire()
		if wait:
			raise RateLimited(wait)
		h = {"Authorization": f"Bearer {token}", "Accept": "application/json", "Accept-Encoding": "gzip", **headers}
		if body is not None:
			h["Content-Type"] = "application/json"
		try:
			r = requests.request(method, url, params=params, json=body, headers=h, timeout=TIMEOUT)
		except requests.RequestException as e:
			raise EatAppError(_("Eat App is unreachable: {0}").format(type(e).__name__), 0) from e
		try:
			data = r.json() if r.content else {}
		except ValueError:
			data = {"raw": r.text[:2000]}
		if r.status_code >= 300:
			msg = data.get("error") or data.get("message") or data.get("errors") if isinstance(data, dict) else None
			raise EatAppError(_("Eat App answered {0}: {1}").format(r.status_code, str(msg or r.text)[:300]), r.status_code, data)
		return data
