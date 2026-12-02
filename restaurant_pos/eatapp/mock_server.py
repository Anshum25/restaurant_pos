"""Local mock of Eat App for development (stdlib only, no Frappe).

	python -m restaurant_pos.eatapp.mock_server --port 8765 --secret dev-secret \\
		--webhook http://localhost:8000/api/method/restaurant_pos.eatapp.inbound.webhook

Then in POS Settings > Reservations (Eat App): API host override = http://localhost:8765, any token,
POS API base URL = http://localhost:8765/pos/v3, webhook secret = dev-secret, restaurant = rest-olaya.

Concierge v2:  GET /concierge/v2/groups | /restaurants | /resources | /reservations[?start_time_on=]
			   GET|PATCH /concierge/v2/reservations/<id>   POST /concierge/v2/reservations | /availability/range
POS v3:        POST /pos/v3/tickets   POST /pos/v3/tickets/<id>/move   (recorded, shown at GET /_calls)
Driving it:    POST /_fire/<id>?status=seated[&table=<eat table id>]  -> changes the booking and sends a signed webhook
			   POST /_down?on=1 makes every API call answer 503 (outage test), /_down?on=0 recovers
"""

import argparse
import hashlib
import hmac
import json
import threading
import time
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

RESTAURANT = "rest-olaya"
STATE = {"reservations": {}, "calls": [], "down": False, "number": 1000}
LOCK = threading.Lock()
ARGS = None


def now_iso():
	return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def seed():
	today = datetime.now().replace(hour=19, minute=0, second=0, microsecond=0)
	for i, (first, last, covers, src, mins) in enumerate([("Noura", "Alharbi", 4, "wddk", 0), ("Faisal", "Alqahtani", 2, "eat_app", 60),
														   ("Reem", "Alotaibi", 6, "phone", 150)]):
		rid = f"res-mock-{i + 1}"
		STATE["reservations"][rid] = {"id": rid, "type": "reservation", "attributes": {
			"key": uuid.uuid4().hex[:6].upper(), "restaurant_id": RESTAURANT, "status": "confirmed", "covers": covers,
			"start_time": (today + timedelta(minutes=mins)).strftime("%Y-%m-%dT%H:%M:%S"), "duration": 90,
			"first_name": first, "last_name": last, "phone": f"+96650000000{i + 1}", "source": src, "notes": "",
			"table_ids": [], "updated_at": now_iso()}}


def webhook(res, changes=None):
	if not ARGS.webhook:
		return "no webhook url"
	STATE["number"] += 1
	body = json.dumps({"data": res, "meta": {"created_at": time.time(), "number": STATE["number"], "event": "update_reservation",
											 "changes": changes or {}}}).encode()
	sig = hmac.new(ARGS.secret.encode(), body, hashlib.sha256).hexdigest()
	req = urllib.request.Request(ARGS.webhook, data=body, method="POST",
								 headers={"Content-Type": "application/json", "X-Eat-Signature": sig})
	try:
		with urllib.request.urlopen(req, timeout=10) as r:
			return f"{r.status} {r.read()[:200].decode()}"
	except Exception as e:  # noqa: BLE001
		return f"webhook failed: {e}"


class Handler(BaseHTTPRequestHandler):
	def _send(self, code, data):
		body = json.dumps(data).encode()
		self.send_response(code)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(body)))
		self.end_headers()
		self.wfile.write(body)

	def _body(self):
		n = int(self.headers.get("Content-Length") or 0)
		return json.loads(self.rfile.read(n) or b"{}") if n else {}

	def log_message(self, fmt, *args):
		print("[mock-eatapp]", self.command, self.path)

	def do_GET(self):
		self.route("GET")

	def do_POST(self):
		self.route("POST")

	def do_PATCH(self):
		self.route("PATCH")

	def route(self, method):
		u = urlparse(self.path)
		q = {k: v[0] for k, v in parse_qs(u.query).items()}
		p = u.path.rstrip("/")
		body = self._body() if method in ("POST", "PATCH") else {}
		with LOCK:
			if p == "/_calls":
				return self._send(200, STATE["calls"][-100:])
			if p == "/_down":
				STATE["down"] = q.get("on") == "1"
				return self._send(200, {"down": STATE["down"]})
			if p.startswith("/_fire/"):
				res = STATE["reservations"].get(p.split("/")[-1])
				if not res:
					return self._send(404, {"error": "not found"})
				a = res["attributes"]
				changes = {"status": [a["status"], q.get("status", a["status"])]}
				if q.get("table"):
					changes["table_ids"] = [a["table_ids"], [q["table"]]]
					a["table_ids"] = [q["table"]]
				a["status"] = q.get("status", a["status"])
				a["updated_at"] = now_iso()
				return self._send(200, {"webhook": webhook(res, changes)})
			STATE["calls"].append({"at": now_iso(), "method": method, "path": p, "query": q, "body": body,
								   "restaurant": self.headers.get("X-Restaurant-ID"), "group": self.headers.get("X-Group-ID")})
			if STATE["down"]:
				return self._send(503, {"error": "mock outage"})
			if not (self.headers.get("Authorization") or "").startswith("Bearer "):
				return self._send(401, {"error": "missing bearer token"})
			if p == "/concierge/v2/groups":
				return self._send(200, {"data": [{"id": "grp-1", "type": "group", "attributes": {"name": "Mock Group"}}]})
			if p == "/concierge/v2/restaurants":
				return self._send(200, {"data": [{"id": RESTAURANT, "type": "restaurant", "attributes": {"name": "Sufra - Riyadh Olaya (mock)"}}]})
			if p == "/concierge/v2/resources":
				return self._send(200, {"data": {"reservation_statuses": [{"key": k, "name": k.replace("_", " ").title()} for k in (
					"not_confirmed", "confirmed", "arrived", "seated", "finished", "no_show", "canceled")]}})
			if p == "/concierge/v2/availability/range":
				start = datetime.fromisoformat(body.get("first_seating", datetime.now().strftime("%Y-%m-%dT18:00")))
				return self._send(200, {"data": [{"start_time": (start + timedelta(minutes=30 * i)).strftime("%Y-%m-%dT%H:%M:%S")} for i in range(8)]})
			if p == "/concierge/v2/reservations" and method == "GET":
				day = q.get("start_time_on")
				return self._send(200, {"data": [r for r in STATE["reservations"].values() if not day or r["attributes"]["start_time"].startswith(day)]})
			if p == "/concierge/v2/reservations" and method == "POST":
				rid = f"res-mock-{uuid.uuid4().hex[:8]}"
				for r in STATE["reservations"].values():  # idempotency_token: same token -> same booking
					if body.get("idempotency_token") and r.get("_tok") == body["idempotency_token"]:
						return self._send(200, {"data": r})
				res = {"id": rid, "type": "reservation", "_tok": body.get("idempotency_token"), "attributes": {
					**{k: body.get(k) for k in ("first_name", "last_name", "phone", "email", "covers", "start_time", "notes")},
					"restaurant_id": self.headers.get("X-Restaurant-ID") or RESTAURANT, "status": "confirmed", "source": "pos",
					"key": uuid.uuid4().hex[:6].upper(), "table_ids": [], "updated_at": now_iso()}}
				STATE["reservations"][rid] = res
				return self._send(201, {"data": res})
			if p.startswith("/concierge/v2/reservations/"):
				res = STATE["reservations"].get(p.split("/")[-1])
				if not res:
					return self._send(404, {"error": "not found"})
				if method == "PATCH":
					res["attributes"].update({k: v for k, v in body.items() if k in ("status", "notes", "covers", "start_time")})
					res["attributes"]["updated_at"] = now_iso()
				return self._send(200, {"data": res})
			if p.startswith("/pos/v3/tickets"):
				return self._send(200, {"data": {"ok": True, "received": body.get("ticket") or body.get("changes")}})
			return self._send(404, {"error": f"no mock for {method} {p}"})


def main():
	global ARGS
	ap = argparse.ArgumentParser(description="Mock Eat App server")
	ap.add_argument("--port", type=int, default=8765)
	ap.add_argument("--secret", default="dev-secret")
	ap.add_argument("--webhook", default="", help="POS webhook URL to send signed webhooks to")
	ARGS = ap.parse_args()
	seed()
	print(f"Mock Eat App on http://localhost:{ARGS.port}  (restaurant id: {RESTAURANT})")
	ThreadingHTTPServer(("0.0.0.0", ARGS.port), Handler).serve_forever()


if __name__ == "__main__":
	main()
