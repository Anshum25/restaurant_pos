"""End-to-end check against the Eat App SANDBOX (never production). Stdlib + requests only, no Frappe.

	EATAPP_TOKEN=... [EATAPP_GROUP_ID=...] [EATAPP_RESTAURANT_ID=...] python scripts/eatapp_sandbox_e2e.py
	    [--pos-url https://your-site/api/method/restaurant_pos.eatapp.inbound.webhook]

Steps: groups -> restaurants -> resources -> availability -> create reservation (idempotent) -> get -> patch to
"seated" (optional webhook check in the POS) -> cancel. Prints a PASS/FAIL line per step and never prints the token.
"""

import argparse
import os
import sys
import uuid
from datetime import datetime, timedelta

import requests

HOST = os.environ.get("EATAPP_HOST", "https://api.eat-sandbox.co").rstrip("/")
TOKEN = os.environ.get("EATAPP_TOKEN", "")
results = []


def call(method, path, restaurant=None, group=None, **kw):
	h = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json"}
	if restaurant:
		h["X-Restaurant-ID"] = restaurant
	if group:
		h["X-Group-ID"] = group
	r = requests.request(method, f"{HOST}/concierge/v2{path}", headers=h, timeout=30, **kw)
	try:
		data = r.json()
	except ValueError:
		data = {"raw": r.text[:300]}
	return r.status_code, data


def step(name, ok, detail=""):
	results.append(ok)
	print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
	return ok


def rows(d):
	d = d.get("data") if isinstance(d, dict) else d
	return d if isinstance(d, list) else []


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--keep", action="store_true", help="do not cancel the test reservation")
	ap.add_argument("--pos-url", default="", help="print how to check that the POS received it")
	args = ap.parse_args()
	if "eatapp.co" in HOST and "sandbox" not in HOST:
		sys.exit("Refusing to run against production. Use the sandbox host.")
	if not TOKEN:
		sys.exit("Set EATAPP_TOKEN (sandbox Concierge API token).")

	code, d = call("GET", "/groups")
	if not step("GET /groups", code == 200, f"HTTP {code}, {len(rows(d))} group(s)"):
		return finish()
	group = os.environ.get("EATAPP_GROUP_ID") or (rows(d)[0]["id"] if rows(d) else None)
	code, d = call("GET", "/restaurants", group=group)
	step("GET /restaurants", code == 200, f"HTTP {code}, {len(rows(d))} restaurant(s)")
	rid = os.environ.get("EATAPP_RESTAURANT_ID") or (rows(d)[0]["id"] if rows(d) else None)
	if not step("restaurant chosen", bool(rid), str(rid)):
		return finish()
	code, d = call("GET", "/resources", restaurant=rid)
	step("GET /resources", code == 200, f"keys: {list((d.get('data') or d).keys())[:8] if isinstance(d, dict) else '?'}")

	day = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d")
	code, d = call("POST", "/availability/range", restaurant=rid, json={"restaurant_id": rid, "first_seating": f"{day}T18:00",
																		  "last_seating": f"{day}T23:00", "only_available": True})
	slots = rows(d)
	step("POST /availability/range", code == 200, f"HTTP {code}, {len(slots)} slot(s)")
	start = None
	if slots:
		s0 = slots[0].get("attributes", slots[0]) if isinstance(slots[0], dict) else {"start_time": slots[0]}
		start = s0.get("start_time") or s0.get("time")
	start = start or f"{day}T19:30:00"

	token = str(uuid.uuid4())
	body = {"first_name": "POS", "last_name": "E2E Test", "phone": "+966500000999", "covers": 2, "start_time": start,
			"notes": "Automated sandbox test from Restaurant POS", "idempotency_token": token}
	code, d = call("POST", "/reservations", restaurant=rid, json=body)
	res = (d.get("data") or {}) if isinstance(d, dict) else {}
	res_id = res.get("id")
	if not step("POST /reservations", code in (200, 201) and bool(res_id), f"HTTP {code}, id {res_id}"):
		print(str(d)[:500])
		return finish()
	code2, d2 = call("POST", "/reservations", restaurant=rid, json=body)
	step("same idempotency_token does not double-book", ((d2.get("data") or {}).get("id") == res_id) if isinstance(d2, dict) else False,
		 f"HTTP {code2}")
	code, d = call("GET", f"/reservations/{res_id}", restaurant=rid)
	step("GET /reservations/:id", code == 200)
	code, d = call("GET", "/reservations", restaurant=rid, params={"start_time_on": day})
	step("GET /reservations?start_time_on", code == 200 and any(r.get("id") == res_id for r in rows(d)))
	code, d = call("PATCH", f"/reservations/{res_id}", restaurant=rid, json={"status": "seated"})
	step("PATCH status=seated", code == 200, f"HTTP {code}")
	if args.pos_url:
		print(f"      -> check the POS Reservations screen: {res_id} should show as Seated with a ticket open.")
	if not args.keep:
		code, d = call("PATCH", f"/reservations/{res_id}", restaurant=rid, json={"status": "canceled", "notes": "E2E cleanup"})
		step("PATCH status=canceled", code == 200, f"HTTP {code}")
	return finish()


def finish():
	print(f"\n{sum(results)}/{len(results)} steps passed")
	sys.exit(0 if results and all(results) else 1)


if __name__ == "__main__":
	main()
