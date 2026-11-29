"""Demo data for client demos: 30 days of Sufra sales plus a live service state, all removable in one click.

Everything created here carries is_demo = 1 (orders, bills, kitchen tickets, staff, waitlist, purchases,
material requests, audit log), so `clear()` removes exactly the demo records and nothing else.

History bills are POS records only (no Sales Invoice / Payment Entry), so accounting is untouched.
They feed the dashboard, the floor panel and every report (sales, items, floors, staff, menu engineering,
prime cost, ticket times, prayer rhythm, delivery profit...).

Admin > Settings > Demo data runs `load` in the background; from a terminal:
    bench --site <site> execute restaurant_pos.demo_data.load --kwargs "{'outlet': '<outlet>'}"
"""

import random
from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, now_datetime, nowdate

from restaurant_pos import saudi_time as st

# units sold in 28 days in the Sufra reference: used as popularity weights
POPULARITY = {
	"LMD": 1420, "CMD": 2310, "KBS": 1260, "SLQ": 410, "JRS": 380, "MRG": 290, "MXG": 640, "TWK": 870, "KFT": 520,
	"HMS": 1680, "MTB": 610, "FTS": 940, "SMB": 720, "FRS": 1150, "SHK": 460, "FUL": 520, "MTQ": 390, "KNF": 830,
	"LQM": 1040, "UMA": 310, "QHW": 1890, "KRK": 2240, "SPL": 1330, "LMN": 1210, "LBN": 980, "WTR": 2860,
}
# share of the day's bills by hour (lunch and dinner peaks, quiet after Asr)
HOURS = {11: 3, 12: 8, 13: 11, 14: 9, 15: 4, 16: 3, 17: 4, 18: 6, 19: 9, 20: 12, 21: 12, 22: 9, 23: 5}
BASE_BILLS = 56
STAFF = [  # name, role, saudi, monthly wage, job title
	("Rafael Cruz", "Waiter", 0, 3200, "Waiter"), ("Imran Khan", "Waiter", 0, 3200, "Waiter"),
	("Ahmed Saleh", "Waiter", 0, 3300, "Waiter"), ("Joy Santos", "Waiter", 0, 3100, "Waiter"),
	("Karim Haddad", "Waiter", 0, 3200, "Waiter"), ("Sanjay Patel", "Waiter", 0, 3000, "Waiter"),
	("Omar Al-Harbi", "Waiter", 1, 5200, "Senior waiter"),
	("Abdullah Al-Otaibi", "Cashier", 1, 5670, "Cashier"), ("Reem Al-Shehri", "Cashier", 1, 5670, "Cashier"),
	("Hassan Mahmoud", "Kitchen", 0, 6500, "Head chef"), ("Bilal Ahmed", "Kitchen", 0, 4500, "Grill chef"),
]
PLATFORMS = [("HungerStation", 22, 0), ("Jahez", 20, 0), ("Keeta", 18, 30)]
PAY_WEIGHTS = {"Mada": 45, "Visa / Mastercard": 20, "Apple Pay": 15, "Cash": 15, "STC Pay": 5}
DEMO_CHILDREN = {
	"RPOS Order": ["RPOS Order Item"],
	"RPOS KOT": ["RPOS KOT Item"],
	"RPOS Bill": ["RPOS Bill Item", "RPOS Bill Tax", "RPOS Bill Payment"],
	"RPOS Purchase": ["RPOS Purchase Item"],
	"RPOS Material Request": ["RPOS Material Request Item"],
}


# --------------------------------------------------------------------------- portal buttons
@frappe.whitelist()
def demo_status():
	from restaurant_pos.api import ADMIN, _outlet, _staff

	_staff(None, ADMIN)
	o = _outlet()
	return {"bills": frappe.db.count("RPOS Bill", {"outlet": o.name, "is_demo": 1}),
			"orders": frappe.db.count("RPOS Order", {"outlet": o.name, "is_demo": 1, "status": ["in", ["Open", "Billed", "On Hold"]]})}


@frappe.whitelist()
def start_load(days=30):
	from restaurant_pos.api import ADMIN, _outlet, _staff

	_staff(None, ADMIN)
	o = _outlet()
	if frappe.db.exists("RPOS Bill", {"outlet": o.name, "is_demo": 1}):
		frappe.throw(_("Demo data is already loaded. Remove it first to load it again."))
	# demo sales need dishes: create the Sufra menu first, right here, so any problem is shown immediately
	if not _menu_for(o.name):
		from restaurant_pos.saudi_setup import _menu

		result = _menu(False, frappe._dict(outlet=o.name))
		frappe.db.commit()
		if not _menu_for(o.name):
			frappe.throw(_("Demo data needs dishes, but they could not be created: {0}").format(result),
						 title=_("No menu for this outlet"))
	frappe.enqueue("restaurant_pos.demo_data.load", queue="long", timeout=3000, outlet=o.name, days=min(90, max(1, cint(days))),
				   notify=1, enqueue_after_commit=True, job_id=f"rpos-demo-{o.name}", deduplicate=True)
	return True


@frappe.whitelist()
def start_clear():
	from restaurant_pos.api import ADMIN, _outlet, _publish, _staff

	_staff(None, ADMIN)
	o = _outlet()
	n = clear(o.name)
	_publish(o.name, "demo", status="cleared")
	return n


# --------------------------------------------------------------------------- load
def load(outlet=None, days=30, notify=0, seed=None):
	from restaurant_pos.api import _publish

	o = frappe.get_doc("RPOS Outlet", outlet or frappe.db.get_single_value("RPOS Settings", "default_outlet"))
	try:
		return _load(o, days, notify, seed)
	except Exception as e:
		frappe.db.rollback()
		frappe.log_error(title="Restaurant POS: demo data load failed")
		if cint(notify):
			# send the reason to the screen, not just "failed"
			_publish(o.name, "demo", status="failed", error=frappe.utils.strip_html(str(e))[:300])
			frappe.db.commit()
		raise


def _load(o, days, notify, seed):
	from restaurant_pos.api import _publish

	rnd = random.Random(seed if seed is not None else 2026)
	ctx = _context(o, rnd)
	today = getdate(nowdate())
	now = now_datetime()
	made = 0
	for back in range(cint(days), -1, -1):
		day = add_days(today, -back)
		made += _day(ctx, day, now if day == today else None)
		frappe.db.commit()
	_live(ctx, now)
	_purchasing(ctx, today)
	frappe.db.commit()
	if cint(notify):
		_publish(o.name, "demo", status="loaded", bills=made)
	return made


def _menu_for(outlet):
	return [m for m in frappe.get_all("RPOS Menu Item", filters={"disabled": 0}, fields=["name", "outlet"], limit=5000)
			if not m.outlet or m.outlet == outlet]


def _context(o, rnd):
	from restaurant_pos.saudi_setup import apply_decor

	menu = frappe.get_all("RPOS Menu Item", filters={"disabled": 0, "outlet": o.name},
						  fields=["name", "item", "item_name", "rate", "category", "station", "course"])
	if not menu:
		menu = [m for m in frappe.get_all("RPOS Menu Item", filters={"disabled": 0},
										  fields=["name", "item", "item_name", "rate", "category", "station", "course", "outlet"])
				if not m.outlet]
	if not menu:
		frappe.throw(_("This outlet has no menu yet. Run the Saudi setup (Settings) first."))
	for m in menu:
		m.weight = POPULARITY.get((m.item or "").replace("SUF-", ""), 400)
		# unit cost 26-40 % of the net price so food cost and menu engineering have numbers
		cost = flt(m.rate) / 1.15 * (0.26 + (sum(map(ord, m.item or "")) % 15) / 100)
		if not flt(frappe.db.get_value("Item", m.item, "valuation_rate")):  # never overwrite a real cost
			frappe.db.set_value("Item", m.item, "valuation_rate", round(cost, 2), update_modified=False)
	apply_decor(o.name)
	tables = frappe.get_all("RPOS Table", filters={"outlet": o.name, "disabled": 0},
							fields=["name", "table_name", "floor", "capacity", "status", "current_order"])
	staff = _demo_staff(o)
	customers = _platforms(o)
	modes = [p.mode_of_payment for p in o.payment_modes] or ["Cash"]
	reasons = frappe.get_all("RPOS Discount Reason", pluck="name") or [None]
	return frappe._dict(o=o, rnd=rnd, menu=menu, tables=tables, staff=staff, customers=customers, modes=modes,
						reasons=reasons, walkin=o.customer, delay=cint(frappe.db.get_single_value("RPOS Settings", "kot_delay_minutes")) or 15)


def _demo_staff(o):
	out = {"Waiter": [], "Cashier": [], "Kitchen": []}
	for name, role, saudi, wage, title in STAFF:
		sid = frappe.db.get_value("RPOS Staff", {"staff_name": name, "outlet": o.name}, "name")
		if not sid:
			doc = frappe.get_doc({"doctype": "RPOS Staff", "staff_name": name, "role_type": role, "outlet": o.name, "enabled": 1,
								  "is_saudi": saudi, "qiwa_documented": saudi, "monthly_wage": wage, "job_title": title, "is_demo": 1})
			doc.flags.ignore_mandatory = True
			doc.insert(ignore_permissions=True)
			sid = doc.name
		out[role].append((sid, name))
	return out


def _platforms(o):
	from restaurant_pos.api import _leaf

	names = []
	for label, commission, promo in PLATFORMS:
		c = frappe.db.get_value("Customer", {"customer_name": label}, "name")
		if not c:
			c = frappe.get_doc({"doctype": "Customer", "customer_name": label, "customer_type": "Company",
								"customer_group": _leaf("Customer Group", frappe.db.get_single_value("Selling Settings", "customer_group")),
								"territory": _leaf("Territory", frappe.db.get_single_value("Selling Settings", "territory"))}
							   ).insert(ignore_permissions=True).name
		names.append(c)
		if o.meta.has_field("delivery_platforms") and not any(p.customer == c for p in o.get("delivery_platforms") or []):
			o.append("delivery_platforms", {"customer": c, "commission_percent": commission, "promo_percent": promo, "cost_per_order": 2})
	if o.meta.has_field("delivery_platforms"):
		o.flags.ignore_mandatory = True
		o.save(ignore_permissions=True)
	return names


def _insert(doc):
	doc = frappe.get_doc(doc)
	doc.flags.ignore_validate = True
	doc.flags.ignore_links = True
	doc.flags.ignore_mandatory = True
	doc.insert(ignore_permissions=True)
	return doc


def _backdate(doctype, name, when):
	frappe.db.sql(f"update `tab{doctype}` set creation=%s, modified=%s where name=%s", (when, when, name))


def _pick_lines(ctx, dine):
	rnd = ctx.rnd
	n = rnd.choices([1, 2, 3, 4, 5, 6], weights=[8, 18, 26, 24, 15, 9] if dine else [30, 35, 20, 10, 4, 1])[0]
	chosen = {}
	for m in rnd.choices(ctx.menu, weights=[m.weight for m in ctx.menu], k=n):
		chosen[m.name] = chosen.get(m.name, 0) + (rnd.choice([1, 1, 2, 2, 3, 4]) if m.course == "Beverage" else rnd.choice([1, 1, 1, 2]))
	return [(next(m for m in ctx.menu if m.name == k), q) for k, q in chosen.items()]


def _order_doc(ctx, order_type, table, guests, waiter, customer, lines, status, day, kot_status="Served"):
	items = [{"menu_item": m.name, "item_code": m.item, "item_name": m.item_name, "qty": q, "rate": flt(m.rate),
			  "amount": flt(m.rate) * q, "course": m.course, "station": m.station, "category": m.category,
			  "kot_status": kot_status} for m, q in lines]
	return _insert({"doctype": "RPOS Order", "outlet": ctx.o.name, "company": ctx.o.company, "order_type": order_type,
					"table": table, "guests": guests, "waiter": waiter, "customer": customer, "status": status,
					"posting_date": day, "version": 1, "kot_round": 1, "items": items,
					"net_total": sum(i["amount"] for i in items), "is_demo": 1})


def _kot(ctx, order, status, when, ready=None):
	k = _insert({"doctype": "RPOS KOT", "order": order.name, "outlet": ctx.o.name, "order_type": order.order_type,
				 "table_name": frappe.db.get_value("RPOS Table", order.table, "table_name") if order.table else order.order_type,
				 "station": order.items[0].station, "round_no": 1, "status": status, "ready_time": ready,
				 "waiter_name": frappe.db.get_value("RPOS Staff", order.waiter, "staff_name") if order.waiter else None,
				 "items": [{"order_item": i.name, "item_name": i.item_name, "qty": i.qty, "course": i.course} for i in order.items],
				 "is_demo": 1})
	_backdate("RPOS KOT", k.name, when)
	for i in order.items:
		frappe.db.set_value("RPOS Order Item", i.name, "kot", k.name, update_modified=False)
	return k


def _day(ctx, day, now=None):
	rnd = ctx.rnd
	factor = st.FALLBACK_WEEKDAY_INDEX[st.weekday_sun0(day)] * st.calendar_factor(day)
	n = int(BASE_BILLS * factor * rnd.uniform(0.9, 1.1))
	hours = {h: w for h, w in HOURS.items() if not now or h < now.hour}
	if not hours:
		return 0
	dine_tables = [t for t in ctx.tables if t.floor]
	made = 0
	for _i in range(n):
		hour = rnd.choices(list(hours), weights=list(hours.values()))[0]
		paid_at = datetime.combine(day, datetime.min.time()) + timedelta(hours=hour, minutes=rnd.randint(0, 59), seconds=rnd.randint(0, 59))
		if now and paid_at >= now:
			continue
		channel = rnd.choices(["Dine-in", "Takeaway", "Delivery"], weights=[62, 14, 24])[0]
		table = rnd.choice(dine_tables) if channel == "Dine-in" and dine_tables else None
		if channel == "Dine-in" and not table:
			channel = "Takeaway"
		guests = rnd.randint(1, max(1, cint(table.capacity))) if table else 1
		waiter = rnd.choice(ctx.staff["Waiter"])
		cashier = rnd.choice(ctx.staff["Cashier"])
		customer = rnd.choice(ctx.customers) if channel == "Delivery" else ctx.walkin
		lines = _pick_lines(ctx, channel == "Dine-in")
		dwell = rnd.randint(35, 110) if table else rnd.randint(8, 25)
		start = paid_at - timedelta(minutes=dwell)
		order = _order_doc(ctx, channel, table.name if table else None, guests, waiter[0], customer, lines, "Paid", day)
		_backdate("RPOS Order", order.name, start)
		prep = rnd.randint(8, 26) if rnd.random() > 0.08 else rnd.randint(27, 40)
		_kot(ctx, order, "Served", start + timedelta(minutes=2), start + timedelta(minutes=2 + prep))
		_bill(ctx, order, table, waiter, cashier, customer, paid_at)
		if rnd.random() < 0.03:
			it = rnd.choice(order.items)
			_audit(ctx, "Item Void", waiter[0], order.name, flt(it.rate), rnd.choice([_("Customer changed mind"), _("Wrong item entered"), _("Quality issue")]),
				   f"1 x {it.item_name}", start + timedelta(minutes=10))
		made += 1
	return made


def _bill(ctx, order, table, waiter, cashier, customer, paid_at):
	rnd = ctx.rnd
	gross = sum(flt(i.amount) for i in order.items)
	disc_pct = 10 if rnd.random() < 0.06 else 0
	reason = rnd.choice(ctx.reasons) if disc_pct else None
	discount = round(gross * disc_pct / 100, 2)
	grand = round(gross - discount, 2)
	tax = round(grand * 15 / 115, 2)
	mode = rnd.choices(list(PAY_WEIGHTS), weights=list(PAY_WEIGHTS.values()))[0]
	if mode not in ctx.modes:
		mode = ctx.modes[0]
	b = _insert({
		"doctype": "RPOS Bill", "order": order.name, "outlet": ctx.o.name, "company": ctx.o.company, "customer": customer,
		"order_type": order.order_type, "table_name": table.table_name if table else order.order_type, "waiter": waiter[0],
		"status": "Paid", "posting_date": paid_at.date(), "posting_time": paid_at.strftime("%H:%M:%S"), "settled_by": cashier[0],
		"idempotency_key": "DEMO", "discount_type": "Percent" if disc_pct else None, "discount_value": disc_pct,
		"discount_reason": reason, "net_total": gross, "discount_amount": discount, "tax_amount": tax, "grand_total": grand,
		"payable_amount": grand, "paid_amount": grand, "is_demo": 1,
		"items": [{"order_item": i.name, "menu_item": i.menu_item, "item_code": i.item_code, "item_name": i.item_name,
				   "category": i.category, "qty": i.qty, "rate": i.rate, "amount": i.amount} for i in order.items],
		"taxes": [{"description": "VAT 15% (included)", "rate": 15, "tax_amount": tax}],
		"payments": [{"mode_of_payment": mode, "amount": grand}],
	})
	_backdate("RPOS Bill", b.name, paid_at)
	if disc_pct:
		_audit(ctx, "Discount", cashier[0], order.name, discount, reason, f"Percent {disc_pct}", paid_at, bill=b.name)
	return b


def _audit(ctx, log_type, staff, order, amount, reason, details, when, bill=None):
	a = _insert({"doctype": "RPOS Audit Log", "log_type": log_type, "outlet": ctx.o.name, "order": order, "bill": bill,
				 "staff": staff, "amount": amount, "reason": reason, "details": details, "is_demo": 1})
	_backdate("RPOS Audit Log", a.name, when)


# --------------------------------------------------------------------------- live service state
def _live(ctx, now):
	rnd = ctx.rnd
	free = [t for t in ctx.tables if t.floor and t.status == "Available" and not t.current_order]
	rnd.shuffle(free)
	busy = free[: int(len(free) * 0.45)]
	for i, t in enumerate(busy):
		mins = rnd.choice([6, 12, 18, 25, 33, 41, 55, 68, 84, 97, 112, 128, 146])
		since = now - timedelta(minutes=mins)
		guests = rnd.randint(1, max(1, cint(t.capacity)))
		waiter = rnd.choice(ctx.staff["Waiter"])
		seated_only = mins < 8 or (i % 7 == 0)
		order = _order_doc(ctx, "Dine-in", t.name, guests, waiter[0], ctx.walkin, _pick_lines(ctx, True), "Open",
						   now.date(), kot_status="Pending" if seated_only else "Served")
		_backdate("RPOS Order", order.name, since)
		if not seated_only:
			kstatus = "New" if mins < 12 else "Preparing" if mins < 30 else "Ready" if mins < 40 else "Served"
			_kot(ctx, order, kstatus, since + timedelta(minutes=2), since + timedelta(minutes=20) if kstatus in ("Ready", "Served") else None)
			for it in order.items:
				frappe.db.set_value("RPOS Order Item", it.name, "kot_status", "Sent" if kstatus == "New" else kstatus, update_modified=False)
			if mins > 80 and i % 3 == 0:
				frappe.db.set_value("RPOS Order", order.name, "prebill_printed", 1, update_modified=False)
		frappe.db.set_value("RPOS Table", t.name, {"status": "Occupied", "current_order": order.name}, update_modified=False)
	rest = free[len(busy):]
	for t in rest[:2]:
		frappe.db.set_value("RPOS Table", t.name, "status", "Cleaning", update_modified=False)
	for t in rest[2:5]:
		frappe.db.set_value("RPOS Table", t.name, "status", "Reserved", update_modified=False)
	# remembered so clear() can put exactly these tables back to Available
	frappe.db.set_default(f"rpos_demo_tables:{ctx.o.name}", ",".join(t.name for t in rest[:5]))
	for name, size, pref, ago in (("Sara", 2, "Rooftop", 15), ("Mohammed A.", 4, "Ground floor", 10), ("Al-Qahtani family", 7, "Family floor", 4)):
		w = _insert({"doctype": "RPOS Waitlist", "outlet": ctx.o.name, "guest_name": name, "party_size": size, "preference": pref,
					 "status": "Waiting", "phone": "05" + "".join(str(rnd.randint(0, 9)) for _ in range(8)), "is_demo": 1})
		_backdate("RPOS Waitlist", w.name, now - timedelta(minutes=ago))
	for channel, cust, ago in (("Takeaway", ctx.walkin, 9), ("Delivery", ctx.customers[0], 14)):
		order = _order_doc(ctx, channel, None, 1, ctx.staff["Cashier"][0][0], cust, _pick_lines(ctx, False), "Open", now.date())
		_backdate("RPOS Order", order.name, now - timedelta(minutes=ago))
		_kot(ctx, order, "Preparing", now - timedelta(minutes=ago - 1))


def _purchasing(ctx, today):
	rnd = ctx.rnd
	mats = frappe.get_all("RPOS Raw Material", filters={"disabled": 0}, fields=["item", "item_name", "uom", "last_rate", "par_level", "default_supplier"])
	if not mats:
		return
	by_sup = {}
	for m in mats:
		if m.default_supplier:
			by_sup.setdefault(m.default_supplier, []).append(m)
	admin = frappe.db.get_value("RPOS Staff", {"role_type": "Admin", "enabled": 1}, "name")
	for back in range(28, 0, -3):
		day = add_days(today, -back)
		for sup, items in list(by_sup.items())[:4]:
			pick = rnd.sample(items, min(len(items), rnd.randint(2, 5)))
			rows = [{"item": m.item, "item_name": m.item_name, "uom": m.uom, "qty": round(max(1, flt(m.par_level) * rnd.uniform(0.3, 0.7)), 1),
					 "rate": round(flt(m.last_rate) * rnd.uniform(0.95, 1.08), 2)} for m in pick]
			for r in rows:
				r["received_qty"] = r["qty"]
				r["amount"] = round(r["qty"] * r["rate"], 2)
			net = sum(r["amount"] for r in rows)
			p = _insert({"doctype": "RPOS Purchase", "outlet": ctx.o.name, "company": ctx.o.company, "supplier": sup, "status": "Received",
						 "order_date": day, "expected_date": day, "received_on": datetime.combine(day, datetime.min.time()) + timedelta(hours=9),
						 "created_by": admin, "received_by": admin, "items": rows, "net_total": net, "tax_rate": 15,
						 "tax_amount": round(net * 0.15, 2), "grand_total": round(net * 1.15, 2), "is_demo": 1,
						 "stock_note": "Demo purchase (no stock posted)"})
			_backdate("RPOS Purchase", p.name, datetime.combine(day, datetime.min.time()) + timedelta(hours=8))
	manager = (frappe.db.get_value("RPOS Staff", {"role_type": "Manager", "enabled": 1}, "name"))
	low = sorted(mats, key=lambda m: flt(m.par_level), reverse=True)[:5]
	_insert({"doctype": "RPOS Material Request", "outlet": ctx.o.name, "status": "Pending", "priority": "Urgent",
			 "required_by": add_days(today, 1), "requested_by": manager, "is_demo": 1,
			 "notes": "Weekend payday rush: lamb and chicken running low",
			 "items": [{"item": m.item, "item_name": m.item_name, "uom": m.uom, "qty": round(flt(m.par_level) * 0.6, 1),
						"approved_qty": round(flt(m.par_level) * 0.6, 1), "rate": m.last_rate,
						"amount": round(flt(m.par_level) * 0.6 * flt(m.last_rate), 2)} for m in low]})


# --------------------------------------------------------------------------- clear
def clear(outlet=None):
	"""Delete every demo record (is_demo = 1) of the outlet and free the tables they used."""
	cond, params = ("and outlet=%(outlet)s", {"outlet": outlet}) if outlet else ("", {})
	orders = frappe.db.sql_list(f"select name from `tabRPOS Order` where is_demo=1 {cond}", params)
	if orders:
		frappe.db.sql("""update `tabRPOS Table` set status='Available', current_order=null where current_order in %(o)s""", {"o": tuple(orders)})
	for key in [f"rpos_demo_tables:{outlet}"] if outlet else [k for k in frappe.db.sql_list(
			"select defkey from `tabDefaultValue` where defkey like 'rpos_demo_tables:%%'")]:
		names = [x for x in (frappe.db.get_default(key) or "").split(",") if x]
		if names:
			frappe.db.sql("""update `tabRPOS Table` set status='Available' where name in %(n)s and status in ('Cleaning','Reserved')
				and ifnull(current_order,'')=''""", {"n": tuple(names)})
		frappe.db.set_default(key, "")
	n = 0
	for parent, children in DEMO_CHILDREN.items():
		for child in children:
			frappe.db.sql(f"""delete c from `tab{child}` c join `tab{parent}` p on c.parent=p.name and c.parenttype=%(pt)s
				where p.is_demo=1 {cond.replace('outlet', 'p.outlet')}""", dict(params, pt=parent))
		n += cint(frappe.db.sql(f"select count(*) from `tab{parent}` where is_demo=1 {cond}", params)[0][0])
		frappe.db.sql(f"delete from `tab{parent}` where is_demo=1 {cond}", params)
	for dt in ("RPOS Audit Log", "RPOS Waitlist", "RPOS Staff"):
		frappe.db.sql(f"delete from `tab{dt}` where is_demo=1 {cond}", params)
	frappe.db.commit()
	return n
