"""Pure helpers for the Eat App integration (no Frappe import, so they are unit-tested without a bench).

Facts used here come from Eat App's own guides (restaurant.eatapp.co/knowledge):
  * Concierge API v2: Bearer token, X-Group-ID / X-Restaurant-ID headers, reservations with `covers`,
    `start_time`, `idempotency_token`; PATCH `status` (e.g. "canceled").
  * Webhooks use the API's JSON structure; route by data.type + data.id; de-duplicate on type + id + updated_at.
  * POS 2-way sync: a "seated" reservation webhook carries data.id (stored as eat_reservation_id); table moves come
    as meta.event = "update_reservation" with meta.changes.table_ids / service_table_ids = [old, new];
    ticket.status is one of open, closed, cheque_dropped, voided.
Anything else is marked TODO(EATAPP-CONFIRM) and read tolerantly (several candidate keys) instead of guessed.
"""

import hashlib
import hmac
import json
import re
import time
from datetime import datetime, timezone

TICKET_STATUSES = ("open", "closed", "cheque_dropped", "voided")
POS_STATUSES = ("Booked", "Confirmed", "Arrived", "Seated", "Completed", "Cancelled", "No-show", "Waitlist")

# Seed values only: the Settings screen loads the real list from GET /concierge/v2/resources and the Admin edits the
# mapping. TODO(EATAPP-CONFIRM): only "confirmed", "seated" and "canceled" are shown in Eat App's public docs.
DEFAULT_STATUS_MAP = [
	# eat_status, pos_status, use_for_outbound
	("not_confirmed", "Booked", 0),
	("confirmed", "Confirmed", 1),
	("waitlist", "Waitlist", 0),
	("arrived", "Arrived", 1),
	("partially_arrived", "Arrived", 0),
	("seated", "Seated", 1),
	("partially_seated", "Seated", 0),
	("finished", "Completed", 1),
	("no_show", "No-show", 1),
	("canceled", "Cancelled", 1),
	("denied", "Cancelled", 0),
]

SECRET_KEYS = re.compile(r"(token|secret|password|authorization|api[_-]?key)", re.I)
PII_KEYS = re.compile(r"(^|_)(first_name|last_name|name|full_name|phone|mobile|email|guest_name|notes|address)$", re.I)


# --------------------------------------------------------------------------- rate limiter
class TokenBucket:
	"""Token bucket: `rate` tokens per minute, burst up to `capacity`.

	State lives in a pluggable `store` (get(key) -> dict | None, set(key, dict)) so the server shares one bucket
	across workers (Redis) and tests use a dict. `clock` is injectable for tests."""

	def __init__(self, rate_per_minute, store, key="eatapp_bucket", capacity=None, clock=time.time):
		self.rate = max(1, int(rate_per_minute or 60)) / 60.0  # tokens per second
		self.capacity = float(capacity or max(1, int(rate_per_minute or 60)))
		self.store, self.key, self.clock = store, key, clock

	def _state(self):
		now = self.clock()
		s = self.store.get(self.key) or {"tokens": self.capacity, "ts": now}
		tokens = min(self.capacity, float(s["tokens"]) + (now - float(s["ts"])) * self.rate)
		return tokens, now

	def try_acquire(self, n=1):
		"""Take `n` tokens if available. Returns 0 on success, else the seconds to wait."""
		tokens, now = self._state()
		if tokens >= n:
			self.store.set(self.key, {"tokens": tokens - n, "ts": now})
			return 0
		self.store.set(self.key, {"tokens": tokens, "ts": now})
		return (n - tokens) / self.rate


class DictStore(dict):
	def set(self, k, v):
		self[k] = v


# --------------------------------------------------------------------------- webhook authenticity
def verify_signature(mode, secret, raw, sent_signature=None, sent_secret=None):
	"""TODO(EATAPP-CONFIRM): Eat App's signing scheme is not public; all supported modes are constant-time.
	HMAC-SHA256: hex or base64 digest of the raw body, optionally prefixed "sha256=".
	Shared Secret Header / Query: the secret itself is sent and compared."""
	if mode == "None (development only)":
		return True
	if not secret:
		return False
	if mode == "HMAC-SHA256":
		if not sent_signature:
			return False
		sig = sent_signature.strip()
		if sig.lower().startswith("sha256="):
			sig = sig[7:]
		mac = hmac.new(secret.encode(), raw or b"", hashlib.sha256)
		import base64

		candidates = (mac.hexdigest(), base64.b64encode(mac.digest()).decode())
		return any(hmac.compare_digest(c.encode(), sig.encode("utf-8", "ignore")) for c in candidates)
	# Shared Secret Header / Query
	return bool(sent_secret) and hmac.compare_digest(secret.encode(), str(sent_secret).encode("utf-8", "ignore"))


# --------------------------------------------------------------------------- redaction
def redact(obj, pii=True):
	"""Copy of `obj` with secrets removed and (optionally) guest PII masked. Used for every stored log."""
	if isinstance(obj, dict):
		out = {}
		for k, v in obj.items():
			if SECRET_KEYS.search(str(k)) and not str(k).endswith("idempotency_token"):
				out[k] = "***"
			elif pii and PII_KEYS.search(str(k)) and isinstance(v, str) and v:
				out[k] = mask(v)
			else:
				out[k] = redact(v, pii)
		return out
	if isinstance(obj, list):
		return [redact(v, pii) for v in obj]
	return obj


def mask(v):
	v = str(v)
	if "@" in v:
		user, _, dom = v.partition("@")
		return (user[:1] + "***@" + dom) if user else "***"
	if len(v) <= 4:
		return "***"
	return v[:2] + "*" * (len(v) - 4) + v[-2:]


def dumps(obj, pii=True):
	return json.dumps(redact(obj, pii), ensure_ascii=False, default=str, indent=1)[:60000]


# --------------------------------------------------------------------------- retries
def backoff_seconds(attempt, base=30, cap=3600):
	"""1 -> 30 s, 2 -> 60 s, 3 -> 2 min ... capped at 1 hour."""
	return int(min(cap, base * (2 ** max(0, attempt - 1))))


def is_retryable(http_status):
	return http_status is None or http_status == 0 or http_status == 429 or http_status >= 500


# --------------------------------------------------------------------------- time
def parse_time(v):
	"""ISO-8601 (with or without zone) or epoch seconds -> naive UTC datetime (None if empty / invalid)."""
	if v in (None, ""):
		return None
	try:
		if isinstance(v, (int, float)) or re.fullmatch(r"\d+(\.\d+)?", str(v)):
			return datetime.fromtimestamp(float(v), tz=timezone.utc).replace(tzinfo=None)
		s = str(v).strip().replace("Z", "+00:00")
		d = datetime.fromisoformat(s)
	except (ValueError, OverflowError, OSError):
		return None
	if d.tzinfo:
		d = d.astimezone(timezone.utc).replace(tzinfo=None)
	return d


def parse_local_time(v, utc_offset_hours=3):
	"""Reservation times are shown in restaurant local time (Saudi: UTC+3). A time without a zone is already local."""
	if v in (None, ""):
		return None
	s = str(v).strip()
	has_zone = s.endswith("Z") or re.search(r"[+-]\d\d:?\d\d$", s)
	d = parse_time(s)
	if d and has_zone:
		from datetime import timedelta

		d = d + timedelta(hours=utc_offset_hours)
	return d


# --------------------------------------------------------------------------- payload reading
def _first(d, *keys, default=None):
	for k in keys:
		if isinstance(d, dict) and d.get(k) not in (None, ""):
			return d.get(k)
	return default


def unwrap(payload):
	"""Webhook / API body -> (data, meta). Accepts {"data": {...}, "meta": {...}} (JSON:API) or a bare object."""
	if not isinstance(payload, dict):
		return {}, {}
	data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
	return data or {}, payload.get("meta") or {}


def entity_type(data):
	return str(data.get("type") or "").lower().rstrip("s")


def parse_reservation(data):
	"""Normalise a reservation object. TODO(EATAPP-CONFIRM): beyond covers / start_time / status / notes / id,
	attribute names are not public, so several candidates are read."""
	a = data.get("attributes") if isinstance(data.get("attributes"), dict) else data
	guest = a.get("guest") if isinstance(a.get("guest"), dict) else {}
	ga = guest.get("attributes") if isinstance(guest.get("attributes"), dict) else guest
	first = _first(a, "first_name", "guest_first_name", default=None) or _first(ga, "first_name", default="")
	last = _first(a, "last_name", "guest_last_name", default=None) or _first(ga, "last_name", default="")
	name = (f"{first} {last}".strip() or _first(a, "guest_name", "name") or _first(ga, "name", "full_name") or "")
	tables = _first(a, "table_ids", "tables", default=[]) or []
	if tables and isinstance(tables[0], dict):
		tables = [t.get("id") for t in tables if t.get("id")]
	service_tables = _first(a, "service_table_ids", "pos_table_ids", default=[]) or []
	duration = _first(a, "duration", "duration_minutes")
	return {
		"id": str(data.get("id") or a.get("id") or ""),
		"key": _first(a, "key", "reservation_key", "code"),
		"restaurant_id": _first(a, "restaurant_id") or ((data.get("relationships") or {}).get("restaurant") or {}).get("data", {}).get("id"),
		"status": str(_first(a, "status", default="") or "").lower(),
		"covers": int(_first(a, "covers", "party_size", "guests", default=0) or 0),
		"start_time": _first(a, "start_time", "starts_at"),
		"end_time": _first(a, "end_time", "ends_at"),
		"duration": int(duration) if str(duration or "").isdigit() else None,
		"notes": _first(a, "notes", "guest_notes", default="") or "",
		"source": _first(a, "source", "channel", "source_name", "booking_source", "origin"),  # TODO(EATAPP-CONFIRM) Wddk
		"guest_name": name,
		"phone": _first(a, "phone", "guest_phone") or _first(ga, "phone", "phone_number"),
		"email": _first(a, "email", "guest_email") or _first(ga, "email"),
		"guest_id": _first(a, "guest_id") or guest.get("id"),
		"table_ids": [str(t) for t in tables if t],
		"service_table_ids": [str(t) for t in service_tables if t],
		"updated_at": _first(a, "updated_at", "modified_at"),
		"prepaid": _first(a, "prepaid_amount", "deposit_amount", "payment_amount"),  # TODO(EATAPP-CONFIRM)
	}


def parse_changes(meta):
	"""meta.changes from an update_reservation webhook -> {"status": (old, new), "table_ids": (old, new), ...}."""
	out = {}
	for k, v in ((meta or {}).get("changes") or {}).items():
		if isinstance(v, (list, tuple)) and len(v) == 2:
			out[k] = (v[0], v[1])
	return out


def dedupe_key(data, meta, event_id=None):
	if event_id:
		return f"evt:{event_id}"[:140]
	if meta.get("number") is not None:  # webhook delivery number seen in Eat App's example
		return f"num:{meta.get('number')}:{data.get('id')}"[:140]
	upd = (data.get("attributes") or {}).get("updated_at") or data.get("updated_at") or meta.get("created_at") or ""
	return f"{entity_type(data)}:{data.get('id')}:{upd}"[:140]


def is_newer(remote_updated, stored_updated):
	"""Out-of-order protection: True when the incoming version is not older than what we hold."""
	r, s = parse_time(remote_updated) if not isinstance(remote_updated, datetime) else remote_updated, stored_updated
	if isinstance(s, str):
		s = parse_time(s)
	if not r or not s:
		return True
	return r >= s


# --------------------------------------------------------------------------- status mapping
def map_inbound(eat_status, rows):
	"""Eat App status -> POS status using the Settings mapping rows [{eat_status, pos_status}]."""
	eat_status = (eat_status or "").lower()
	for r in rows:
		if (r.get("eat_status") or "").lower() == eat_status:
			return r.get("pos_status")
	return None


def map_outbound(pos_status, rows):
	"""POS status -> Eat App status: the row ticked "use_for_outbound" wins, else the first row for that status."""
	hits = [r for r in rows if r.get("pos_status") == pos_status]
	for r in hits:
		if int(r.get("use_for_outbound") or 0):
			return r.get("eat_status")
	return hits[0].get("eat_status") if hits else None


# --------------------------------------------------------------------------- outbound payloads
def ticket_payload(t):
	"""POS Open API v3 ticket body. Field names follow Eat App's 2-way sync guide (order_id, reservation_id,
	table_name, start_time, end_time, subtotal, tax, discount, total_spend, ticket.status).
	TODO(EATAPP-CONFIRM): exact nesting; this is configurable server-side only by changing this function."""
	status = t["status"]
	if status not in TICKET_STATUSES:
		raise ValueError(f"bad ticket status {status}")
	return {
		"order_id": t["order_id"],
		"ticket_id": t["order_id"],
		"reservation_id": t.get("reservation_id"),
		"pos_service_id": t.get("pos_service_id"),
		"table_name": t.get("table_name"),
		"table_ids": t.get("table_ids") or [],
		"service_table_ids": t.get("service_table_ids") or [],
		"covers": t.get("covers"),
		"start_time": t.get("start_time"),
		"end_time": t.get("end_time"),
		"subtotal": round(float(t.get("subtotal") or 0), 2),
		"tax": round(float(t.get("tax") or 0), 2),
		"discount": round(float(t.get("discount") or 0), 2),
		"total_spend": round(float(t.get("total_spend") or 0), 2),
		"paid": round(float(t.get("paid") or 0), 2),
		"currency": t.get("currency") or "SAR",
		"updated_at": t.get("updated_at"),
		"ticket": {"status": status},
		"items": t.get("items") or [],
		"metadata": {"eat_reservation_id": t.get("reservation_id")},
	}


def move_payload(order_id, reservation_id, old_eat, new_eat, old_pos, new_pos):
	"""Same shape as Eat App's update_reservation changes: [old, new] for both id spaces."""
	return {
		"order_id": order_id, "ticket_id": order_id, "reservation_id": reservation_id,
		"changes": {"table_ids": [list(old_eat), list(new_eat)], "service_table_ids": [list(old_pos), list(new_pos)]},
	}
