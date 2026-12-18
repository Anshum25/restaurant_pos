"""Delivery management (blueprint 4.4). Rules: delivery_core.py (no Frappe, unit tested).

Zones       RPOS Delivery Zone per outlet: areas (district / city / postcode named in the address) or a radius in km,
            delivery charge, free from an order value, minimum order, promised minutes. The first zone that serves the
            address prices the delivery: the charge is a bill line (Delivery Charge, VAT applies) via api._charge_lines.
            With Settings.delivery_needs_zone an address outside every zone is refused.
Riders      RPOS Rider: in-house or a delivery partner's, on shift or not.
Assignment  RPOS Delivery Assignment per delivery order: Waiting -> Assigned -> Picked Up -> Out for Delivery ->
            Delivered (or Failed -> again / Returned; Cancelled). Every step is stamped and logged. Proof of delivery per
            Settings.delivery_proof: the customer's 4-digit code (printed on the bill / told on the phone), a photo at
            the door, or the recipient's name; a manager may confirm. Cash on delivery: what to collect, what was
            collected and handed in.
Rider page  /rider?d=<assignment>&k=<signature>: the rider's own screen on their phone (no login), sent from the board.
"""

import base64

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_to_date, cint, flt, get_url, getdate, now_datetime, nowdate

from restaurant_pos import delivery_core as core
from restaurant_pos.api import CASHIER, MANAGER, _log, _log_type_ready, _outlet, _publish, _settings, _staff


def schema_ready():
	return frappe.db.table_exists("RPOS Delivery Assignment") and frappe.get_meta("RPOS Order").has_field("delivery_charge")


def _need_schema():
	if not schema_ready():
		frappe.throw(_("Run bench migrate to finish installing delivery management"))


def _zones(outlet):
	return frappe.get_all("RPOS Delivery Zone", filters={"outlet": outlet, "enabled": 1},
						  fields=["name", "zone_name", "enabled", "priority", "max_km", "localities", "delivery_charge", "free_above",
								  "min_order", "est_minutes"])


# =========================================================================== zones and charges
def quote(o, address_text, order_value=0, lat=None, lng=None):
	km = core.km_between(o.get("latitude"), o.get("longitude"), lat, lng)
	zone = core.pick_zone(_zones(o.name), address_text, km)
	res = core.charge_for(zone, order_value)
	return dict(res, zone=zone.get("name") if zone else None, zone_name=zone.get("zone_name") if zone else None, km=km,
				est_minutes=cint(zone.get("est_minutes")) if zone else cint(_settings().get("delivery_late_minutes") or 45),
				serviceable=bool(zone) or not frappe.db.exists("RPOS Delivery Zone", {"outlet": o.name, "enabled": 1}))


def apply_to_order(doc):
	"""api.save_order: price the delivery of an own delivery order from its address (platform orders are priced by the
	platform). Refuses an address outside every zone when the setting asks for it."""
	if not schema_ready() or doc.order_type != "Delivery" or doc.get("external_order_id"):
		return
	o = _outlet(doc.outlet)
	if not (doc.delivery_address or "").strip():
		doc.delivery_zone, doc.delivery_charge = None, 0
		return
	q = quote(o, doc.delivery_address, doc.net_total)
	if not q["zone"] and cint(_settings().get("delivery_needs_zone")) and frappe.db.exists("RPOS Delivery Zone", {"outlet": o.name, "enabled": 1}):
		frappe.throw(_("We do not deliver to this address: it is outside every delivery zone of {0}").format(o.outlet_name),
					 title=_("Delivery"))
	doc.delivery_zone = q["zone"]
	doc.delivery_charge = q["charge"]


def charge_line(bill, o):
	"""api._charge_lines: ("delivery", amount, income account, label) of a delivery bill, or None. Refuses a bill
	below the zone's minimum order."""
	if not schema_ready() or bill.order_type != "Delivery" or not bill.get("order"):
		return None
	od = frappe.db.get_value("RPOS Order", bill.order, ["delivery_zone", "delivery_charge", "net_total", "external_order_id"], as_dict=True)
	if not od or od.external_order_id or not od.delivery_zone:
		return None
	z = frappe.db.get_value("RPOS Delivery Zone", od.delivery_zone, ["zone_name", "delivery_charge", "free_above", "min_order"], as_dict=True)
	if not z:
		return None
	res = core.charge_for(z, od.net_total)
	if res["problem"]:
		frappe.throw(_(res["problem"]), title=_("Delivery"))
	if res["charge"] <= 0:
		return None
	from restaurant_pos.ksa import coa

	acc = coa.account(o.company, "delivery_income", False) or coa._create(o.company, coa.SPEC["delivery_income"], [])
	if not acc:
		frappe.throw(_("{0} has no Delivery Charges Income account: add it in Masters > Saudi setup").format(o.company))
	return ("delivery", flt(res["charge"], 2), acc, _("Delivery Charge"))


@frappe.whitelist()
def check_address(address, order_value=0, lat=None, lng=None):
	"""The POS asks before taking a delivery order: is the address served, which zone, what does it cost."""
	_staff(None, CASHIER)
	if not schema_ready():
		return {"ready": 0}
	return dict(quote(_outlet(), address, flt(order_value), lat, lng), ready=1)


@frappe.whitelist()
def list_zones():
	_staff(None, MANAGER)
	if not schema_ready():
		return {"ready": 0}
	o = _outlet()
	return {"ready": 1, "rows": frappe.get_all("RPOS Delivery Zone", filters={"outlet": o.name}, order_by="priority asc, zone_name asc",
											   fields=["name", "zone_name", "enabled", "priority", "max_km", "localities", "delivery_charge",
													   "free_above", "min_order", "est_minutes"]),
			"has_location": bool(flt(o.get("latitude")) and flt(o.get("longitude")))}


@frappe.whitelist(methods=["POST"])
def save_zone(zone_name, delivery_charge=0, localities=None, max_km=0, free_above=0, min_order=0, est_minutes=45, priority=0,
			  enabled=1, name=None):
	_staff(None, MANAGER)
	_need_schema()
	if not (zone_name or "").strip():
		frappe.throw(_("Name the zone"))
	if not (localities or "").strip() and flt(max_km) <= 0:
		frappe.throw(_("Give the zone its areas or a distance in km"))
	if min(flt(delivery_charge), flt(max_km), flt(free_above), flt(min_order)) < 0:
		frappe.throw(_("Amounts and distances cannot be negative"))
	doc = frappe.get_doc("RPOS Delivery Zone", name) if name else frappe.new_doc("RPOS Delivery Zone")
	doc.update({"outlet": _outlet().name, "zone_name": zone_name.strip()[:140], "delivery_charge": flt(delivery_charge),
				"localities": (localities or "").strip() or None, "max_km": flt(max_km), "free_above": flt(free_above),
				"min_order": flt(min_order), "est_minutes": cint(est_minutes) or 45, "priority": cint(priority), "enabled": cint(enabled)})
	doc.flags.ignore_permissions = True
	doc.save()
	return doc.name


@frappe.whitelist(methods=["POST"])
def delete_zone(name):
	_staff(None, MANAGER)
	frappe.delete_doc("RPOS Delivery Zone", name, ignore_permissions=True)
	return True


# =========================================================================== riders
@frappe.whitelist()
def list_riders(include_disabled=0):
	_staff(None, CASHIER)
	if not schema_ready():
		return []
	o = _outlet()
	f = {"outlet": o.name}
	if not cint(include_disabled):
		f["disabled"] = 0
	riders = frappe.get_all("RPOS Rider", filters=f, fields=["name", "rider_name", "phone", "disabled", "rider_type", "partner", "vehicle_no as vehicle",
															 "on_shift", "staff"], order_by="rider_name asc")
	load = dict(frappe.db.sql("""select rider, count(*) from `tabRPOS Delivery Assignment` where outlet=%s and status in %s
		and ifnull(rider, '')!='' group by rider""", (o.name, ("Assigned", "Picked Up", "Out for Delivery", "Failed"))))
	today = dict(frappe.db.sql("""select rider, count(*) from `tabRPOS Delivery Assignment` where outlet=%s and status='Delivered'
		and date(delivered_at)=%s group by rider""", (o.name, nowdate())))
	cash = dict(frappe.db.sql("""select rider, sum(cash_collected) from `tabRPOS Delivery Assignment` where outlet=%s and status='Delivered'
		and cash_handed_in=0 and cash_collected > 0 group by rider""", o.name))
	for r in riders:
		r.enabled = cint(not r.disabled)
		r.open, r.delivered_today, r.cash_to_hand_in = cint(load.get(r.name)), cint(today.get(r.name)), flt(cash.get(r.name))
	return riders


@frappe.whitelist(methods=["POST"])
def save_rider(rider_name, phone=None, rider_type="In-house", partner=None, vehicle=None, enabled=1, on_shift=1, staff=None, name=None):
	_staff(None, MANAGER)
	_need_schema()
	if not (rider_name or "").strip():
		frappe.throw(_("Name the rider"))
	doc = frappe.get_doc("RPOS Rider", name) if name else frappe.new_doc("RPOS Rider")
	doc.update({"rider_name": rider_name.strip()[:140], "outlet": _outlet().name, "phone": (phone or "").strip() or None,
				"rider_type": rider_type if rider_type in ("In-house", "Delivery partner") else "In-house",
				"partner": (partner or "").strip() or None, "vehicle_no": (vehicle or "").strip() or None, "disabled": cint(not cint(enabled)),
				"on_shift": cint(on_shift), "staff": staff or None})
	doc.flags.ignore_permissions = True
	doc.save()
	return doc.name


@frappe.whitelist(methods=["POST"])
def set_on_shift(name, on_shift):
	_staff(None, CASHIER)
	frappe.db.set_value("RPOS Rider", name, "on_shift", cint(on_shift))
	_publish(_outlet().name, "delivery", rider=name)
	return True


# =========================================================================== assignments
def _assignment_for(order, create=True):
	name = frappe.db.get_value("RPOS Delivery Assignment", {"order": order, "status": ["!=", "Cancelled"]}, "name")
	if name:
		return frappe.get_doc("RPOS Delivery Assignment", name, for_update=True)
	if not create:
		return None
	od = frappe.get_doc("RPOS Order", order)
	if od.order_type != "Delivery":
		frappe.throw(_("{0} is not a delivery order").format(order))
	zone = frappe.db.get_value("RPOS Delivery Zone", od.delivery_zone, ["est_minutes"], as_dict=True) if od.get("delivery_zone") else None
	promise = cint(zone.est_minutes if zone else 0) or cint(_settings().get("delivery_late_minutes") or 45)
	phone = frappe.db.get_value("Customer", od.customer, "mobile_no") if od.customer else None
	doc = frappe.get_doc({
		"doctype": "RPOS Delivery Assignment", "outlet": od.outlet, "order": od.name, "status": "Waiting",
		"customer": od.customer, "contact_phone": phone, "address_text": od.delivery_address, "zone": od.get("delivery_zone"),
		"ordered_at": od.creation, "promised_at": add_to_date(od.creation, minutes=promise), "proof_code": core.proof_code(),
		"partner": od.get("channel_name") if od.get("external_order_id") else None,
	}).insert(ignore_permissions=True)
	frappe.db.set_value("RPOS Order", od.name, {"delivery_assignment": doc.name, "delivery_status": "Waiting"}, update_modified=False)
	return doc


def _collect(doc):
	"""Cash to collect at the door: what is still unpaid on the order's bills (or the order, not billed yet)."""
	bills = frappe.get_all("RPOS Bill", filters={"order": doc.order, "status": ["!=", "Cancelled"]}, fields=["name", "status", "payable_amount", "paid_amount"])
	if bills:
		doc.bill = bills[-1].name
		return flt(sum(flt(b.payable_amount) - flt(b.paid_amount) for b in bills if b.status == "Draft"), 2)
	od = frappe.db.get_value("RPOS Order", doc.order, ["net_total", "external_paid", "status"], as_dict=True)
	return 0.0 if (od.external_paid or od.status == "Paid") else flt(od.net_total, 2)


def _move(doc, new, staff_name=None, note=None):
	p = core.move_problem(doc.status, new)
	if p:
		frappe.throw(_(p))
	now = now_datetime()
	doc.status = new
	if core.STAMP.get(new):
		doc.set(core.STAMP[new], now)
	if new == "Delivered":
		doc.minutes = core.minutes(doc.ordered_at, now)
		promise = core.minutes(doc.ordered_at, doc.promised_at)
		doc.late = 1 if core.is_late(doc.ordered_at, now, promise) else 0
	if new == "Waiting":
		doc.rider = None
	doc.log = (f"{doc.log or ''}\n{now.strftime('%Y-%m-%d %H:%M')} {new}{' · ' + staff_name if staff_name else ''}"
			   f"{' · ' + note if note else ''}").strip()[-2000:]
	doc.save(ignore_permissions=True)
	frappe.db.set_value("RPOS Order", doc.order, "delivery_status", new, update_modified=False)
	_publish(doc.outlet, "delivery", assignment=doc.name, order=doc.order, status=new)


@frappe.whitelist()
def board():
	"""The delivery board: every delivery order of today that is not done, and today's done ones."""
	_staff(None, CASHIER)
	if not schema_ready():
		return {"ready": 0}
	o = _outlet()
	orders = frappe.db.sql("""select o.name, o.status, o.customer, o.delivery_address, o.net_total, o.creation, o.channel_name,
		o.external_order_id, o.delivery_zone, o.delivery_charge, c.customer_name, c.mobile_no,
		a.name assignment, a.status d_status, a.rider, a.partner, a.promised_at, a.assigned_at, a.picked_at, a.dispatched_at,
		a.delivered_at, a.minutes, a.late, a.collect_amount, a.cash_collected, a.cash_handed_in, a.fail_reason, a.proof_code
		from `tabRPOS Order` o left join `tabCustomer` c on c.name=o.customer
		left join `tabRPOS Delivery Assignment` a on a.order=o.name and a.status != 'Cancelled'
		where o.outlet=%(o)s and o.order_type='Delivery' and o.status != 'Cancelled'
		and (date(o.creation)=%(d)s or ifnull(a.status, 'Waiting') in ('Waiting', 'Assigned', 'Picked Up', 'Out for Delivery', 'Failed'))
		order by o.creation desc limit 300""", {"o": o.name, "d": nowdate()}, as_dict=True)
	kot = dict(frappe.db.sql("""select k.order, min(case when k.status in ('Ready', 'Served') then 1 else 0 end) from `tabRPOS KOT` k
		where k.order in %s and k.status != 'Cancelled' group by k.order""", (tuple(x.name for x in orders) or ("",),)))
	for r in orders:
		r.d_status = r.d_status or "Waiting"
		r.food_ready = cint(kot.get(r.name))
	riders = list_riders()
	return {"ready": 1, "orders": orders, "riders": riders, "suggested": core.suggest_rider([dict(r) for r in riders if r.on_shift]),
			"proof": _settings().get("delivery_proof") or "None"}


@frappe.whitelist(methods=["POST"])
def assign(order, rider=None, partner=None):
	"""Give the delivery to an in-house rider, or to a partner fleet by name."""
	staff = _staff(None, CASHIER)
	_need_schema()
	if not rider and not (partner or "").strip():
		frappe.throw(_("Choose a rider or name the delivery partner"))
	doc = _assignment_for(order)
	if doc.outlet != _outlet().name:
		frappe.throw(_("This delivery belongs to another outlet"))
	if rider and not frappe.db.get_value("RPOS Rider", {"name": rider, "disabled": 0, "outlet": doc.outlet}):
		frappe.throw(_("Choose an active rider of this outlet"))
	if doc.status not in ("Waiting", "Assigned"):
		frappe.throw(_("This delivery is {0}: it can no longer be given to someone else").format(_(doc.status)))
	doc.rider = rider or None
	doc.partner = (partner or "").strip()[:140] or (frappe.db.get_value("RPOS Rider", rider, "partner") if rider else None)
	doc.collect_amount = _collect(doc)
	if doc.status == "Waiting":
		_move(doc, "Assigned", staff.name, doc.partner or frappe.db.get_value("RPOS Rider", rider, "rider_name"))
	else:
		doc.log = f"{doc.log or ''}\n{now_datetime().strftime('%Y-%m-%d %H:%M')} reassigned · {staff.name}".strip()
		doc.save(ignore_permissions=True)
		_publish(doc.outlet, "delivery", assignment=doc.name)
	if _log_type_ready("Delivery"):
		_log("Delivery", doc.outlet, staff.name, order=order, reason=_("Assigned"), details=f"{doc.name} → {doc.rider or doc.partner}")
	return {"assignment": doc.name, "rider_link": rider_link(doc.name)}


def _proof_photo(doc, photo):
	"""A photo from the rider page (data URL) saved privately on the assignment."""
	if not photo:
		return None
	if str(photo).startswith("/") or str(photo).startswith("http"):
		return photo
	head, _sep, data = str(photo).partition(",")
	if "image/" not in head or len(data) > 4_500_000:
		frappe.throw(_("The photo must be an image under 3 MB"))
	f = frappe.get_doc({"doctype": "File", "file_name": f"{doc.name}-door.jpg", "attached_to_doctype": "RPOS Delivery Assignment",
						"attached_to_name": doc.name, "is_private": 1, "content": base64.b64decode(data)})
	f.flags.ignore_permissions = True
	f.insert()
	return f.file_url


def _update(doc, status, by=None, note=None, code=None, photo=None, received_by=None, cash_collected=None, manager=False):
	if status == "Delivered":
		method = "Customer code" if code else "Photo" if photo else "Recipient name" if received_by else ("Manager confirmed" if manager else "")
		mode = _settings().get("delivery_proof") or "None"
		p = core.proof_problem(mode, method, code, doc.proof_code, photo, received_by, manager)
		if p:
			frappe.throw(_(p), title=_("Proof of delivery"))
		doc.proof_method = method or None
		doc.proof_photo = _proof_photo(doc, photo) if photo else doc.proof_photo
		doc.received_by = (received_by or "").strip()[:140] or None
		if cash_collected not in (None, ""):
			doc.cash_collected = flt(cash_collected, 2)
		elif flt(doc.collect_amount):
			doc.cash_collected = flt(doc.collect_amount, 2)
	if status in ("Failed", "Returned"):
		if not (note or "").strip():
			frappe.throw(_("Write what happened"))
		doc.fail_reason = f"{doc.fail_reason or ''}\n{note}".strip()[:1000]
	_move(doc, status, by, note)
	if status in ("Failed", "Returned") and _log_type_ready("Delivery Failed"):
		_log("Delivery Failed", doc.outlet, None, order=doc.order, reason=status, details=f"{doc.name}: {note}"[:500])


@frappe.whitelist(methods=["POST"])
def set_status(assignment, status, note=None, code=None, photo=None, received_by=None, cash_collected=None):
	staff = _staff(None, CASHIER)
	doc = frappe.get_doc("RPOS Delivery Assignment", assignment, for_update=True)
	if doc.outlet != _outlet().name:
		frappe.throw(_("This delivery belongs to another outlet"))
	_update(doc, status, staff.name, note, code, photo, received_by, cash_collected, manager=staff.role_type in MANAGER)
	return doc.as_dict()


@frappe.whitelist(methods=["POST"])
def hand_in_cash(rider):
	"""The rider hands in the cash collected: every delivered assignment with cash not yet handed in."""
	staff = _staff(None, CASHIER)
	rows = frappe.get_all("RPOS Delivery Assignment", filters={"rider": rider, "status": "Delivered", "cash_handed_in": 0,
																"cash_collected": [">", 0], "outlet": _outlet().name}, fields=["name", "cash_collected"])
	for r in rows:
		frappe.db.set_value("RPOS Delivery Assignment", r.name, {"cash_handed_in": 1, "handed_in_to": staff.name})
	total = flt(sum(flt(r.cash_collected) for r in rows), 2)
	if rows and _log_type_ready("Delivery"):
		_log("Delivery", _outlet().name, staff.name, amount=total, reason=_("Rider cash handed in"),
			 details=f"{rider}: {', '.join(r.name for r in rows)}"[:500])
	return {"count": len(rows), "total": total}


@frappe.whitelist()
def assign_link(order):
	"""The rider link of an order's delivery (to send again), with the rider's phone."""
	_staff(None, CASHIER)
	doc = _assignment_for(order, create=False)
	if not doc or doc.outlet != _outlet().name:
		frappe.throw(_("This order has no delivery yet"))
	return {"rider_link": rider_link(doc.name), "phone": frappe.db.get_value("RPOS Rider", doc.rider, "phone") if doc.rider else None}


# =========================================================================== rider page (no login)
def _secret():
	from frappe.utils.password import get_encryption_key

	return get_encryption_key()


def _key(name):
	import hashlib
	import hmac

	return hmac.new(str(_secret()).encode(), f"rpos-rider:{name}".encode(), hashlib.sha256).hexdigest()[:20]


def rider_link(name):
	return get_url(f"/rider?d={name}&k={_key(name)}")


def rider_assignment(name, key):
	import hmac

	if not (name and key) or not schema_ready() or not hmac.compare_digest(_key(name), str(key)):
		return None
	doc = frappe.get_doc("RPOS Delivery Assignment", name)
	if doc.status in core.DONE and getdate(doc.modified) < getdate(nowdate()):
		return None  # links stop working the day after the delivery is done
	return doc


@frappe.whitelist(allow_guest=True)
def rider_view(d, k):
	doc = rider_assignment(d, k)
	if not doc:
		frappe.throw(_("This link is not valid"), frappe.PermissionError)
	o = frappe.get_cached_doc("RPOS Outlet", doc.outlet)
	items = frappe.get_all("RPOS Order Item", filters={"parent": doc.order, "voided": 0}, fields=["item_name", "qty"], order_by="idx")
	return {"name": doc.name, "status": doc.status, "order": doc.order, "outlet": o.outlet_name, "outlet_phone": o.phone,
			"customer": frappe.db.get_value("Customer", doc.customer, "customer_name") if doc.customer else "", "phone": doc.contact_phone,
			"address": doc.address_text, "collect": flt(doc.collect_amount), "items": items, "promised_at": doc.promised_at,
			"proof": _settings().get("delivery_proof") or "None", "moves": list(core.MOVES.get(doc.status, ()))}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=30, seconds=10 * 60)
def rider_update(d, k, status, note=None, code=None, photo=None, received_by=None, cash_collected=None):
	doc = rider_assignment(d, k)
	if not doc:
		frappe.throw(_("This link is not valid"), frappe.PermissionError)
	if status not in ("Picked Up", "Out for Delivery", "Delivered", "Failed", "Returned"):
		frappe.throw(_("Invalid status"))
	doc = frappe.get_doc("RPOS Delivery Assignment", doc.name, for_update=True)
	rider = frappe.db.get_value("RPOS Rider", doc.rider, "rider_name") if doc.rider else doc.partner
	_update(doc, status, f"{rider or 'rider'} (link)", note, code, photo, received_by, cash_collected)
	return {"status": doc.status}
