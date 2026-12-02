"""Reservation provider interface. Business logic (inbound.py / outbound.py / api.py) talks only to this, so another
reservation platform (Servme, SevenRooms...) is one new subclass plus an entry in PROVIDERS."""

import uuid

import frappe

from restaurant_pos.eatapp import core
from restaurant_pos.eatapp.client import EatAppClient


class ReservationProvider:
	name = "base"

	def check_availability(self, restaurant_id, first_seating, last_seating, only_available=True):
		raise NotImplementedError

	def list_reservations(self, restaurant_id, day=None, updated_since=None, status=None):
		raise NotImplementedError

	def get_reservation(self, restaurant_id, id_or_key):
		raise NotImplementedError

	def create_reservation(self, restaurant_id, values):
		raise NotImplementedError

	def update_reservation(self, restaurant_id, id_or_key, values):
		raise NotImplementedError

	def cancel_reservation(self, restaurant_id, id_or_key, notes=None):
		raise NotImplementedError

	def search_guests(self, restaurant_id, q):
		raise NotImplementedError

	def handle_webhook(self, raw, headers, query):
		"""-> (True, payload) or (False, "signature" | "json")"""
		raise NotImplementedError

	def push_ticket(self, ticket):
		raise NotImplementedError

	def move_table(self, order_id, reservation_id, old_eat, new_eat, old_pos, new_pos):
		raise NotImplementedError


class EatAppProvider(ReservationProvider):
	name = "eatapp"

	def __init__(self, settings=None):
		self.client = EatAppClient(settings)
		self.s = self.client.s

	# ---------------------------------------------------------------- Concierge API v2
	def groups(self):
		return self.client.concierge("GET", "/groups")

	def restaurants(self, group_id=None):
		return self.client.concierge("GET", "/restaurants", group_id=group_id or self.s.group_id)

	def resources(self, restaurant_id=None):
		return self.client.concierge("GET", "/resources", restaurant_id=restaurant_id)

	def check_availability(self, restaurant_id, first_seating, last_seating, only_available=True):
		return self.client.concierge("POST", "/availability/range", restaurant_id=restaurant_id, body={
			"restaurant_id": restaurant_id, "first_seating": first_seating, "last_seating": last_seating,
			"only_available": bool(only_available)})

	def list_reservations(self, restaurant_id, day=None, updated_since=None, status=None):
		params = {}
		if day:
			params["start_time_on"] = str(day)
		if updated_since:
			params["updated_at_gte"] = updated_since
		if status:
			params["status"] = status
		res = self.client.concierge("GET", "/reservations", restaurant_id=restaurant_id, params=params)
		data = res.get("data") if isinstance(res, dict) else res
		# TODO(EATAPP-CONFIRM): pagination is not documented; we read one page and log if a "next" link is present.
		if isinstance(res, dict) and (res.get("links") or {}).get("next"):
			frappe.log_error(title="Eat App: more reservations than one page", message=str(res.get("links"))[:500])
		return data or []

	def get_reservation(self, restaurant_id, id_or_key):
		return self.client.concierge("GET", f"/reservations/{id_or_key}", restaurant_id=restaurant_id)

	def create_reservation(self, restaurant_id, values):
		body = {k: values.get(k) for k in ("first_name", "last_name", "phone", "email", "covers", "start_time", "notes") if values.get(k)}
		body["idempotency_token"] = values.get("idempotency_token") or str(uuid.uuid4())
		return self.client.concierge("POST", "/reservations", restaurant_id=restaurant_id, body=body)

	def update_reservation(self, restaurant_id, id_or_key, values):
		return self.client.concierge("PATCH", f"/reservations/{id_or_key}", restaurant_id=restaurant_id, body=values)

	def cancel_reservation(self, restaurant_id, id_or_key, notes=None):
		body = {"status": "canceled"}
		if notes:
			body["notes"] = notes
		return self.update_reservation(restaurant_id, id_or_key, body)

	def search_guests(self, restaurant_id, q):
		return self.client.concierge("GET", "/guests", restaurant_id=restaurant_id, params={"q": q})

	# ---------------------------------------------------------------- webhooks
	def handle_webhook(self, raw, headers, query):
		secret = self.client.secret("webhook_secret")
		mode = self.s.signature_mode or "HMAC-SHA256"
		sent_sig = headers.get(self.s.signature_header or "X-Eat-Signature")
		sent_secret = query.get("secret") if mode == "Shared Secret Query" else sent_sig
		if not core.verify_signature(mode, secret, raw, sent_signature=sent_sig, sent_secret=sent_secret):
			return False, "signature"
		try:
			payload = frappe.parse_json(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
		except Exception:
			return False, "json"
		if not isinstance(payload, dict):
			return False, "json"
		return True, payload

	# ---------------------------------------------------------------- POS Open API v3
	def push_ticket(self, ticket):
		return self.client.pos("POST", self.s.pos_ticket_path or "/tickets", body=core.ticket_payload(ticket))

	def move_table(self, order_id, reservation_id, old_eat, new_eat, old_pos, new_pos):
		path = (self.s.pos_table_move_path or "/tickets/{ticket_id}/move").replace("{ticket_id}", order_id)
		return self.client.pos("POST", path, body=core.move_payload(order_id, reservation_id, old_eat, new_eat, old_pos, new_pos))


PROVIDERS = {"eatapp": EatAppProvider}


def get_provider(name="eatapp"):
	return PROVIDERS[name]()
