"""Money and redaction helpers for the Moyasar integration. Money is always Decimal, never float."""

from __future__ import annotations

import copy
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

# Number of minor units per currency (ISO 4217 exponent). Everything not listed uses 2.
_EXPONENT = {"KWD": 3, "BHD": 3, "OMR": 3, "JOD": 3, "TND": 3, "JPY": 0, "KRW": 0}

# Keys removed from anything we store: card data, cardholder data, tokens, wallet cryptograms.
_SENSITIVE_KEYS = {
	"number", "cvc", "cvv", "month", "year", "name", "token", "dpan", "cryptogram", "device_id",
	"eci", "mobile", "card_auth_data", "secret_token", "secret_key", "shared_secret", "otp_value",
}
_DIGIT_RUN = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_UUID4 = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$", re.I)


def _exponent(currency: str | None) -> int:
	return _EXPONENT.get((currency or "SAR").upper(), 2)


def to_decimal(amount: Any) -> Decimal:
	"""Convert an amount to Decimal without float artefacts (floats go through their shortest repr)."""
	if isinstance(amount, Decimal):
		return amount
	if amount is None or amount == "":
		return Decimal(0)
	try:
		return Decimal(str(amount).strip())
	except (InvalidOperation, ValueError) as e:
		raise ValueError(f"Not a valid amount: {amount!r}") from e


def to_halalas(amount: Any, currency: str = "SAR") -> int:
	"""Major units -> integer minor units, ROUND_HALF_UP. SAR 56.56 -> 5656, SAR 1000.005 -> 100001."""
	exp = _exponent(currency)
	value = to_decimal(amount).quantize(Decimal(1).scaleb(-exp), rounding=ROUND_HALF_UP)
	return int(value.scaleb(exp))


def from_halalas(minor: Any, currency: str = "SAR") -> Decimal:
	"""Integer minor units -> Decimal major units. 5656 -> Decimal('56.56')."""
	if isinstance(minor, bool):
		raise ValueError(f"Minor-unit amount must be an integer: {minor!r}")
	value = to_decimal(minor)
	if value != value.to_integral_value():
		raise ValueError(f"Minor-unit amount must be an integer: {minor!r}")
	exp = _exponent(currency)
	return (value / (Decimal(10) ** exp)).quantize(Decimal(1).scaleb(-exp))


def mask(value: str | None, keep: int = 4) -> str:
	"""Show a key's prefix and last `keep` characters only: sk_test_********abcd."""
	if not value:
		return ""
	value = str(value)
	prefix = ""
	for p in ("pk_test_", "pk_live_", "sk_test_", "sk_live_"):
		if value.startswith(p):
			prefix, value = p, value[len(p):]
			break
	if len(value) <= keep:
		return prefix + "*" * len(value)
	return prefix + "*" * 8 + value[-keep:]


def _luhn_ok(digits: str) -> bool:
	total, alt = 0, False
	for ch in reversed(digits):
		d = int(ch)
		if alt:
			d *= 2
			if d > 9:
				d -= 9
		total += d
		alt = not alt
	return total % 10 == 0


def _scrub_text(text: str) -> str:
	def repl(m: re.Match) -> str:
		digits = re.sub(r"\D", "", m.group(0))
		return "[REDACTED]" if 13 <= len(digits) <= 19 and _luhn_ok(digits) else m.group(0)

	return _DIGIT_RUN.sub(repl, text)


def strip_card_fields(data: Any) -> Any:
	"""Deep copy of `data` without card numbers, CVC, expiry, cardholder name, tokens or secrets.
	Any remaining 13-19 digit Luhn-valid run in a string value is replaced with [REDACTED]."""

	def walk(node: Any) -> Any:
		if isinstance(node, dict):
			return {k: walk(v) for k, v in node.items() if str(k).lower() not in _SENSITIVE_KEYS}
		if isinstance(node, list):
			return [walk(v) for v in node]
		if isinstance(node, str):
			return _scrub_text(node)
		return node

	return walk(copy.deepcopy(data))


def last4(source: dict | None) -> str | None:
	"""Last four digits of the (already masked) card number Moyasar returns, if any."""
	number = (source or {}).get("number") or (source or {}).get("last_four") or ""
	digits = re.sub(r"\D", "", str(number))
	return digits[-4:] if len(digits) >= 4 else None


def is_safe_id(value: Any) -> bool:
	"""True for ids that are safe to put in an API path (no slashes, dots, spaces...)."""
	return isinstance(value, str) and bool(_SAFE_ID.match(value))


def is_uuid4(value: Any) -> bool:
	return isinstance(value, str) and bool(_UUID4.match(value))


def key_mode(key: str | None) -> str | None:
	"""'Test' / 'Live' from a pk_/sk_ key prefix, None if the prefix is not recognised."""
	key = key or ""
	if key.startswith(("pk_test_", "sk_test_")):
		return "Test"
	if key.startswith(("pk_live_", "sk_live_")):
		return "Live"
	return None
