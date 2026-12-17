"""Restaurant POS server API.

All POS screens call these whitelisted methods. Standard ERPNext documents (Sales Invoice,
Payment Entry, Customer) are only *created* through their public document API; no standard
logic is changed. Each request runs in one DB transaction, so a failure rolls everything back.
"""

import json
from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime, nowdate, nowtime

POS_ROLES = {"System Manager", "RPOS Admin", "RPOS Manager", "RPOS User", "RPOS Cashier", "RPOS Waiter", "RPOS Kitchen"}
ADMIN_ROLES = {"System Manager", "RPOS Admin"}
MANAGER_ROLES = ADMIN_ROLES | {"RPOS Manager"}

# Three user types: Admin (owner / back office), Manager (runs the floor), Staff (Cashier / Waiter / Kitchen).
# What each POS role may do (checked on the server for every call).
WAITER = ("Waiter", "Cashier", "Manager", "Admin")  # tables, orders, send to kitchen, print pre-bill
CASHIER = ("Cashier", "Manager", "Admin")  # + take payment, bills, shift
KITCHEN = ("Kitchen", "Manager", "Admin")  # kitchen screen, sold-out items
MANAGER = ("Manager", "Admin")  # + staff users, tables & floor plan, approvals, reports, material requests
ADMIN = ("Admin",)  # + all users, purchasing, approve material requests, menu, settings
STAFF_TYPES = ("Cashier", "Waiter", "Kitchen")
PIN_LENGTH = 4
ACTIVE_ORDER = ("Open", "On Hold", "Billed")
SESSION_HOURS = 16


class RPOSRelogin(frappe.ValidationError):
	"""Client shows the PIN login screen."""


class RPOSStale(frappe.ValidationError):
	"""Client reloads the order (edited on another device)."""


# --------------------------------------------------------------------------- helpers
def _json(val, default=None):
	if val is None or val == "":
		return default
	if isinstance(val, str):
		return json.loads(val)
	return val


def has_app_permission():
	return bool(POS_ROLES.intersection(frappe.get_roles()))


def _require_pos_role():
	if not has_app_permission():
		frappe.throw(_("You need a Restaurant POS role to use this screen."), frappe.PermissionError)


def _require_desk_manager():
	if not MANAGER_ROLES.intersection(frappe.get_roles()):
		frappe.throw(_("Only a Restaurant Admin or Manager can do this."), frappe.PermissionError)


def _require_admin():
	if not ADMIN_ROLES.intersection(frappe.get_roles()) and frappe.session.user != "Administrator":
		frappe.throw(_("Only a Restaurant Admin can do this."), frappe.PermissionError)


def _settings():
	return frappe.get_cached_doc("RPOS Settings")


def _user_outlet():
	"""Outlet of the logged-in user: their staff record's outlet, else the default outlet."""
	cache = getattr(frappe.local, "rpos_user_outlet", None)
	if cache is None:
		cache = frappe.local.rpos_user_outlet = {}
	user = frappe.session.user
	if user not in cache:
		name = frappe.db.get_value("RPOS Staff", {"user": user}, "outlet") if user not in ("Guest",) else None
		if name and frappe.db.get_value("RPOS Outlet", name, "disabled"):
			name = None
		cache[user] = name or _settings().default_outlet or frappe.db.get_value("RPOS Outlet", {"disabled": 0}, "name")
	return cache[user]


def _outlet(name=None):
	name = name or _user_outlet()
	if not name:
		frappe.throw(_("No Restaurant Outlet is set up yet. Open Restaurant POS to run Setup."))
	return frappe.get_cached_doc("RPOS Outlet", name)


def _publish(outlet, event, **data):
	frappe.publish_realtime("rpos_update", {"outlet": outlet, "event": event, **data}, after_commit=True)


def _eatapp(fn, *args):
	"""Queue a change for Eat App (restaurant_pos.eatapp.outbound). Never fails or slows a POS action."""
	try:
		frappe.db.savepoint("rpos_eatapp")
		from restaurant_pos.eatapp import outbound

		getattr(outbound, fn)(*args)
	except Exception:
		frappe.db.rollback(save_point="rpos_eatapp")
		frappe.log_error(title=f"Eat App: could not queue {fn}")


# ERPNext role -> POS Role. Every POS user also gets the base "RPOS User" role (page + read access).
ROLE_TYPE_ROLES = {
	"Admin": "RPOS Admin",
	"Manager": "RPOS Manager",
	"Cashier": "RPOS Cashier",
	"Waiter": "RPOS Waiter",
	"Kitchen": "RPOS Kitchen",
}


def _role_type_for(user, roles=None):
	roles = set(roles if roles is not None else frappe.get_roles(user))
	if user == "Administrator" or roles & ADMIN_ROLES:
		return "Admin"
	if "RPOS Manager" in roles:
		return "Manager"
	for rt in ("Cashier", "Waiter", "Kitchen"):
		if ROLE_TYPE_ROLES[rt] in roles:
			return rt
	return None


def _me():
	"""RPOS Staff record of the logged-in ERPNext user (created / synced from the user's roles)."""
	_require_pos_role()
	user = frappe.session.user
	role_type = _role_type_for(user)
	if not role_type:
		frappe.throw(
			_("Your user has no Restaurant POS role (Admin / Manager / Cashier / Waiter / Kitchen). Ask an admin."),
			frappe.PermissionError,
		)
	name = frappe.db.get_value("RPOS Staff", {"user": user}, "name")
	if not name:
		doc = frappe.get_doc(
			{"doctype": "RPOS Staff", "staff_name": frappe.utils.get_fullname(user), "role_type": role_type, "user": user, "enabled": 1}
		)
		doc.flags.ignore_mandatory = True
		doc.insert(ignore_permissions=True)
		name = doc.name
	elif frappe.db.get_value("RPOS Staff", name, "role_type") != role_type:
		frappe.db.set_value("RPOS Staff", name, "role_type", role_type)
		frappe.clear_document_cache("RPOS Staff", name)
	if not frappe.db.get_value("RPOS Staff", name, "enabled"):
		frappe.throw(_("Your POS access is disabled. Ask a manager."), frappe.PermissionError)
	return frappe.get_cached_doc("RPOS Staff", name)


def _staff(token=None, allowed=WAITER):
	"""Logged-in staff (from the ERPNext login), checked against the POS Roles allowed for the action.
	`token` is accepted for backwards compatibility and ignored."""
	staff = _me()
	if allowed and staff.role_type not in allowed:
		frappe.throw(
			_("{0} access cannot do this. Ask a {1}.").format(_(staff.role_type), " / ".join(_(r) for r in allowed)),
			frappe.PermissionError,
		)
	return staff


def _as_system(fn, *args, **kwargs):
	"""Run one ERPNext posting step as the system user, after the caller has checked the POS role.

	POS users have no ERPNext roles, and some ERPNext helpers check permissions with no way to skip it.
	frappe.set_user() also replaces the session id, session data and form_dict, which would sign the real
	user out at the end of the request, so everything is saved and restored in place."""
	local = frappe.local
	if local.session.user == "Administrator":
		return fn(*args, **kwargs)
	session, saved, form = local.session, dict(local.session), local.form_dict
	frappe.set_user("Administrator")
	try:
		return fn(*args, **kwargs)
	finally:
		frappe.set_user(saved["user"])  # clears the per-user permission caches
		session.clear()
		session.update(saved)
		local.form_dict = form


def on_session_creation(login_manager=None):
	"""POS-only users (no System Manager) land on the POS screen right after logging in at /login."""
	user = frappe.session.user
	if user in ("Administrator", "Guest"):
		return
	roles = set(frappe.get_roles(user))
	if roles & POS_ROLES and "System Manager" not in roles:
		if frappe.db.get_value("User", user, "default_app") != "restaurant_pos":
			frappe.db.set_value("User", user, "default_app", "restaurant_pos", update_modified=False)


def get_home_page(user):
	"""Hook get_website_user_home_page: POS-only users go straight to the POS after login. None = Frappe's default."""
	if user in ("Administrator", "Guest"):
		return None
	roles = set(frappe.get_roles(user))
	return "desk/rpos" if roles & POS_ROLES and "System Manager" not in roles else None


def _check_pin(staff_name, pin):
	from frappe.utils.password import get_decrypted_password

	real = get_decrypted_password("RPOS Staff", staff_name, "pin", raise_exception=False)
	return bool(real) and bool(pin) and str(real) == str(pin)


def _verify_manager(pin, staff=None):
	"""Return the approving manager. A logged-in manager approves without re-entering a PIN."""
	pin = (str(pin).strip() if pin is not None else "") or None
	if not pin and staff and staff.role_type in MANAGER:
		return staff.name
	from frappe.utils.password import check_password

	if pin:
		for m in frappe.get_all(
			"RPOS Staff", filters={"enabled": 1, "role_type": ["in", list(MANAGER)]}, fields=["name", "user", "pin"]
		):
			if m.user:
				try:
					check_password(m.user, pin, delete_tracker_cache=False)
					return m.name
				except Exception:
					pass
			if m.pin and _check_pin(m.name, pin):  # legacy 4-digit PIN
				return m.name
	frappe.throw(_("Manager password is not valid."), title=_("Approval needed"))


def _log(log_type, outlet, staff=None, approved_by=None, order=None, bill=None, amount=0, reason=None, details=None):
	frappe.get_doc(
		{
			"doctype": "RPOS Audit Log",
			"log_type": log_type,
			"outlet": outlet,
			"order": order,
			"bill": bill,
			"staff": staff,
			"approved_by": approved_by,
			"amount": amount,
			"reason": reason,
			"details": details,
		}
	).insert(ignore_permissions=True)


def _open_shift(outlet):
	return frappe.db.get_value("RPOS Shift", {"outlet": outlet, "status": "Open"}, "name")


# --------------------------------------------------------------------------- boot & login
@frappe.whitelist()
def get_boot():
	_require_pos_role()
	roles = set(frappe.get_roles())
	is_manager = bool(MANAGER_ROLES & roles)
	settings = _settings()
	outlet_name = _user_outlet()
	if not outlet_name:
		return {
			"needs_setup": True,
			"is_manager": is_manager,
			"companies": frappe.get_all("Company", pluck="name"),
			"item_groups": frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=500),
		}
	o = _outlet(outlet_name)
	currency = frappe.get_cached_value("Company", o.company, "default_currency")

	items = frappe.get_all(
		"RPOS Menu Item",
		filters={"disabled": 0},
		fields=["name", "item", "item_name", "item_name_ar", "category", "food_type", "available", "rate", "image",
				"station", "course", "calories", "is_signature", "description", "outlet"],
		order_by="is_signature desc, item_name asc",
		limit=5000,
	)
	items = [i for i in items if not i.outlet or i.outlet == o.name]
	used_categories = {i.category for i in items}
	categories = [
		c for c in frappe.get_all(
			"RPOS Menu Category",
			fields=["name", "category_name", "category_name_ar", "color", "sort_order"],
			order_by="sort_order asc, category_name asc",
		)
		if c.name in used_categories
	]
	codes = [i.item for i in items]
	prices = {}
	if codes:
		for p in frappe.get_all(
			"Item Price",
			filters={"price_list": o.price_list, "item_code": ["in", codes]},
			fields=["item_code", "price_list_rate"],
		):
			prices[p.item_code] = p.price_list_rate
	variants = defaultdict(list)
	for v in frappe.get_all(
		"RPOS Menu Item Variant", fields=["parent", "variant_name", "rate"], order_by="idx asc", limit=20000
	):
		variants[v.parent].append({"name": v.variant_name, "rate": v.rate})
	item_groups = defaultdict(list)
	for m in frappe.get_all(
		"RPOS Menu Item Modifier", fields=["parent", "modifier_group"], order_by="idx asc", limit=20000
	):
		item_groups[m.parent].append(m.modifier_group)
	groups = {}
	for g in frappe.get_all("RPOS Modifier Group", fields=["name", "min_select", "max_select"]):
		groups[g.name] = {"name": g.name, "min": g.min_select, "max": g.max_select, "options": []}
	for m in frappe.get_all("RPOS Modifier", fields=["name", "parent", "modifier_name", "price"], order_by="idx asc", limit=20000):
		if m.parent in groups:
			groups[m.parent]["options"].append({"id": m.name, "name": m.modifier_name, "price": m.price})
	for i in items:
		i.price = flt(i.rate) or flt(prices.get(i.item))
		i.variants = variants.get(i.name, [])
		i.modifier_groups = item_groups.get(i.name, [])

	me = _me()
	is_admin = me.role_type == "Admin"
	return {
		"needs_setup": False,
		"is_manager": is_manager,
		"outlet": {
			"name": o.name,
			"outlet_name": o.outlet_name,
			"outlet_name_ar": o.get("outlet_name_ar"),
			"company": o.company,
			"currency": currency,
			"address": o.address,
			"phone": o.phone,
			"gstin": o.gstin,
			"vat_number": o.get("vat_number"),
			"cr_number": o.get("cr_number"),
			"print_width": o.print_width or "80mm",
			"bill_footer": o.bill_footer,
			"auto_print_kot": o.auto_print_kot,
			"service_charge_percent": o.service_charge_percent,
			"packaging_charge": o.packaging_charge,
			"has_tip_account": bool(o.tip_account),
			"online_payment_mode": o.get("deliverect_payment_mode"),  # used for Deliverect and Grubtech orders
			"customer": o.customer,
			"payment_modes": [
				{"mode": p.mode_of_payment, "is_cash": p.is_cash, "is_credit": p.is_credit} for p in o.payment_modes
			],
		},
		"outlets": frappe.get_all("RPOS Outlet", filters={"disabled": 0}, fields=["name", "outlet_name"]) if is_admin else [],
		"settings": {
			"require_shift": settings.require_shift,
			"void_needs_manager_pin": settings.void_needs_manager_pin,
			"max_discount_without_pin": settings.max_discount_without_pin,
			"reprint_needs_manager_pin": settings.reprint_needs_manager_pin,
			"kot_delay_minutes": settings.kot_delay_minutes or 15,
		},
		"categories": categories,
		"items": items,
		"modifier_groups": groups,
		"floors": _floors(o.name, me),
		"me": {
			"staff": me.name,
			"staff_name": me.staff_name,
			"role_type": me.role_type,
			"user_type": me.role_type if me.role_type in ("Admin", "Manager") else "Staff",
			"user": frappe.session.user,
		},
		"pin_length": PIN_LENGTH,
		"discount_reasons": frappe.get_all("RPOS Discount Reason", pluck="name"),
		"stations": frappe.get_all("RPOS Kitchen Station", fields=["name", "station_type", "color"]),
		"shift": _open_shift(o.name),
		"pending_requests": frappe.db.count("RPOS Material Request", {"outlet": o.name, "status": "Pending"})
		if me.role_type in MANAGER else 0,
		"today": _today_info(o),
		"clock": _clock_boot(o),
		"prayer": _prayer_boot(o),
		"moyasar": _moyasar_boot(o, me),
	}


def _clock_boot(o):
	"""The clocks the screens need, so nothing on screen depends on the till's own clock.

	A till can sit in another country or simply have a wrong clock, and either way the user must
	still read the restaurant's time and see the right prayer phase. `server_time` lets the browser
	measure its own error once at boot and correct for it; the two offsets let it render an instant
	on the restaurant's clock (what staff read) or the site's (what bills are recorded in).
	"""
	from datetime import datetime

	from frappe.utils import get_system_timezone

	from restaurant_pos.prayer import _tz, outlet_now, outlet_tz

	try:
		on = outlet_now(o.name)
		# the site's time zone, which is what Frappe stores Datetime fields in -- not the OS clock
		srv = datetime.now(_tz(get_system_timezone()))
		return {
			"server_time": now_datetime().isoformat(timespec="seconds"),
			"server_offset": int(srv.utcoffset().total_seconds() // 60),
			"outlet_offset": int(on.utcoffset().total_seconds() // 60),
			"outlet_tz": outlet_tz(o.name),
			"site_tz": get_system_timezone(),
		}
	except Exception:
		frappe.log_error(title="Restaurant POS: clock boot")
		return {}


def _moyasar_boot(o, me):
	"""Card gateway flags for the pay screen. Never breaks the POS: any error means 'not available'."""
	if me.role_type not in CASHIER:
		return {"enabled": False}
	try:
		from restaurant_pos.moyasar.api import boot_info

		return boot_info(o)
	except Exception:
		frappe.log_error(title="Moyasar boot info")
		return {"enabled": False}


def _prayer_boot(o):
	try:
		from restaurant_pos.prayer import boot_info

		return boot_info(o.name)
	except Exception:
		frappe.log_error(title="Restaurant POS: prayer boot")
		return {"enabled": 0}


def _today_info(o):
	"""Hijri date and the next prayer for the header (prayer times matter for service in Saudi Arabia)."""
	try:
		from restaurant_pos import saudi_time as st

		from datetime import datetime

		from restaurant_pos.prayer import _tz, windows

		wins, _cfg = windows(o.name)
		now = datetime.now(_tz(wins[0].tz)) if wins else now_datetime()
		nxt = next((w for w in wins if w.adhan > now), None)
		return {"hijri": st.hijri_label(now.date()), "prayer": nxt.prayer.title() if nxt else "",
				"prayer_at": nxt.adhan.strftime("%H:%M") if nxt else "",
				"prayer_in": round((nxt.adhan - now).total_seconds() / 60) if nxt else 0}
	except Exception:
		return {}


def _floors(outlet, staff=None):
	rows = frappe.get_all(
		"RPOS Floor",
		filters={"outlet": outlet},
		fields=["name", "floor_name", "floor_name_ar", "section", "sort_order", "decor"],
		order_by="sort_order asc, floor_name asc",
	)
	allowed = _allowed_floors(staff)
	return [r for r in rows if allowed is None or r.name in allowed]


def _allowed_floors(staff=None):
	"""Floors a Staff user may work on (None = all). Admins and Managers always see every floor."""
	if staff is None:
		try:
			staff = _me()
		except Exception:
			return None
	if staff.role_type not in STAFF_TYPES:
		return None
	floors = {x.strip() for x in (staff.get("floors") or "").splitlines() if x.strip()}
	return floors or None


def _check_floor(table_doc):
	allowed = _allowed_floors()
	if allowed is not None and table_doc.floor not in allowed:
		frappe.throw(_("Table {0} is not on your floor").format(table_doc.table_name), frappe.PermissionError)


@frappe.whitelist()
def switch_outlet(outlet):
	"""Admins work in one outlet at a time (stored on their staff record)."""
	me = _staff(None, ADMIN)
	if not frappe.db.exists("RPOS Outlet", {"name": outlet, "disabled": 0}):
		frappe.throw(_("Outlet not found"))
	frappe.db.set_value("RPOS Staff", me.name, "outlet", outlet)
	frappe.clear_document_cache("RPOS Staff", me.name)
	return True


# --------------------------------------------------------------------------- staff = ERPNext users (managers, from the POS screen)
def _set_pos_role(user_doc, role_type):
	pos_roles = set(ROLE_TYPE_ROLES.values()) | {"RPOS User"}
	keep = [r for r in user_doc.roles if r.role not in pos_roles]
	user_doc.set("roles", [])
	for r in keep:
		user_doc.append("roles", {"role": r.role})
	for role in ("RPOS User", ROLE_TYPE_ROLES[role_type]):
		user_doc.append("roles", {"role": role})


# Payroll & Saudization fields on RPOS Staff (workforce report). Only Admins see or change them.
PAYROLL_FIELDS = ("job_title", "is_saudi", "qiwa_documented", "monthly_wage", "gosi_wage")


@frappe.whitelist()
def list_staff(token=None):
	me = _staff(token, MANAGER)
	rows = frappe.get_all(
		"RPOS Staff",
		fields=["name", "staff_name", "role_type", "enabled", "user", "outlet", "floors", "modified", *PAYROLL_FIELDS],
		order_by="enabled desc, staff_name asc",
		limit=2000,
	)
	if me.role_type != "Admin":  # wages are Admin-only
		for r in rows:
			for f in PAYROLL_FIELDS:
				r.pop(f, None)
	last = dict(frappe.get_all("User", filters={"name": ["in", [r.user for r in rows if r.user] or [""]]},
							   fields=["name", "last_login"], as_list=True))
	for r in rows:
		r.user_type = r.role_type if r.role_type in ("Admin", "Manager") else "Staff"
		r.last_login = last.get(r.user)
		r.can_edit = me.role_type == "Admin" or (r.role_type in STAFF_TYPES and r.outlet in (None, "", _outlet().name))
	return rows


@frappe.whitelist()
def save_staff(token=None, staff_name=None, role_type=None, email=None, password=None, name=None, enabled=1, **kwargs):
	"""Create / update an ERPNext User with the chosen POS role, linked to an RPOS Staff record."""
	me = _staff(token, MANAGER)
	if role_type not in ROLE_TYPE_ROLES:
		frappe.throw(_("Invalid role"))
	if me.role_type != "Admin":
		# managers create and edit Staff users only; Admin and Manager users are created by an Admin
		existing = frappe.db.get_value("RPOS Staff", name, ["role_type", "outlet"], as_dict=True) if name else None
		if role_type not in STAFF_TYPES or (existing and existing.role_type not in STAFF_TYPES):
			frappe.throw(_("Only an Admin can create or change Admin and Manager users."), frappe.PermissionError)
		if existing and existing.outlet and existing.outlet != _outlet().name:
			frappe.throw(_("This user belongs to another outlet."), frappe.PermissionError)
	staff_name = (staff_name or "").strip()
	if not staff_name:
		frappe.throw(_("Enter a name"))
	enabled = cint(enabled)
	password = (password or "").strip() or None
	doc = frappe.get_doc("RPOS Staff", name) if name else frappe.new_doc("RPOS Staff")
	if doc.name == me.name and (role_type != me.role_type or not enabled):
		frappe.throw(_("You cannot change or remove your own access"))
	user = doc.user or (email or "").strip().lower()
	if not user:
		frappe.throw(_("Enter the login email for this user"))
	if not doc.user and not frappe.utils.validate_email_address(user):
		frappe.throw(_("Enter a valid email address as login ID"))
	if password and len(password) < 6:
		frappe.throw(_("Password must be at least 6 characters"))
	if not doc.user:
		if frappe.db.exists("RPOS Staff", {"user": user, "name": ["!=", doc.name or ""]}):
			frappe.throw(_("User {0} is already linked to another staff member").format(user))
		if frappe.db.exists("User", user) and me.role_type != "Admin":
			frappe.throw(_("A login with this email already exists. Ask an Admin to add it."), frappe.PermissionError)
	user = create_pos_user(user, staff_name, role_type, password, enabled,
						   by_system_manager="System Manager" in frappe.get_roles(), by_admin=me.role_type == "Admin")
	doc.staff_name = staff_name
	doc.role_type = role_type
	doc.user = user
	doc.enabled = enabled
	if me.role_type == "Admin":
		if "job_title" in kwargs:
			doc.job_title = (kwargs.get("job_title") or "").strip()
		for f in ("is_saudi", "qiwa_documented"):
			if f in kwargs:
				doc.set(f, 1 if cint(kwargs.get(f)) else 0)
		for f in ("monthly_wage", "gosi_wage"):
			if f in kwargs:
				doc.set(f, max(0.0, flt(kwargs.get(f))))
		if not doc.is_saudi:
			doc.qiwa_documented = 0
	if "floors" in kwargs:
		# Staff can be limited to some floors (e.g. a waiter on the ground floor only)
		valid = set(frappe.get_all("RPOS Floor", filters={"outlet": doc.outlet or _outlet().name}, pluck="name"))
		chosen = [f for f in (_json(kwargs.get("floors"), []) or []) if f in valid]
		doc.floors = "\n".join(chosen) if role_type in STAFF_TYPES else None
	if kwargs.get("outlet") and me.role_type == "Admin":
		doc.outlet = kwargs.get("outlet")
	elif not doc.outlet:
		doc.outlet = _outlet().name
	doc.flags.ignore_mandatory = True
	doc.save(ignore_permissions=True)
	frappe.clear_document_cache("RPOS Staff", doc.name)
	_log("Staff Change", _outlet().name, me.name,
		 details=f"{doc.staff_name} ({user}): {role_type}, enabled={enabled}, password_changed={bool(password)}")
	return doc.name


POS_SAFE_ROLES = {"All", "Guest", "Desk User"} | set(ROLE_TYPE_ROLES.values()) | {"RPOS User"}


def create_pos_user(email, full_name, role_type, password=None, enabled=1, by_system_manager=True, by_admin=True):
	"""Create or update an ERPNext User that can log in at /login and lands on the POS."""
	from frappe.utils.password import update_password

	is_new = not frappe.db.exists("User", email)
	if is_new:
		if not password:
			frappe.throw(_("Set a password for the new user"))
		u = frappe.new_doc("User")
		u.email = email
		u.send_welcome_email = 0
	else:
		u = frappe.get_doc("User", email)
		if email == "Administrator" or ("System Manager" in frappe.get_roles(email) and not by_system_manager):
			frappe.throw(_("Only a System Manager can change this user"), frappe.PermissionError)
		if not by_admin:
			target = set(frappe.get_roles(email))
			if target & MANAGER_ROLES or target - POS_SAFE_ROLES:
				frappe.throw(_("Only an Admin can change this user"), frappe.PermissionError)
	parts = full_name.strip().split(" ", 1)
	u.first_name = parts[0]
	u.last_name = parts[1] if len(parts) > 1 else ""
	u.user_type = "System User"
	u.enabled = cint(enabled)
	if u.meta.has_field("default_app"):
		u.default_app = "restaurant_pos"
	_set_pos_role(u, role_type)
	u.flags.ignore_permissions = True
	u.flags.no_welcome_mail = True
	u.flags.ignore_password_policy = True
	if is_new:
		u.insert(ignore_permissions=True)
	else:
		u.save(ignore_permissions=True)
	if password:
		update_password(u.name, password)
	return u.name


# --------------------------------------------------------------------------- tables
@frappe.whitelist()
def get_tables(outlet=None):
	_require_pos_role()
	o = _outlet(outlet)
	tables = frappe.get_all(
		"RPOS Table",
		filters={"outlet": o.name, "disabled": 0},
		fields=["name", "table_name", "floor", "capacity", "status", "current_order", "shape", "zone",
				"pos_x", "pos_y", "width", "height"],
		order_by="sort_order asc, table_name asc",
	)
	allowed = _allowed_floors()
	if allowed is not None:
		tables = [t for t in tables if t.floor in allowed]
	orders = [t.current_order for t in tables if t.current_order]
	info = {}
	if orders:
		for r in frappe.get_all(
			"RPOS Order",
			filters={"name": ["in", orders]},
			fields=["name", "net_total", "creation", "guests", "status", "waiter", "prebill_printed"],
		):
			info[r.name] = r
	sent = set()
	if orders:
		sent = set(frappe.db.sql_list(
			"""select distinct parent from `tabRPOS Order Item` where parenttype='RPOS Order' and parent in %(o)s
			and kot_status != 'Pending' and voided=0""", {"o": tuple(orders)}))
	staff_names = dict(frappe.get_all("RPOS Staff", fields=["name", "staff_name"], as_list=True))
	for t in tables:
		r = info.get(t.current_order)
		if r:
			t.order_total = r.net_total
			t.order_since = r.creation
			t.guests = r.guests
			t.order_status = r.status
			t.waiter_name = staff_names.get(r.waiter)
			t.sent = r.name in sent  # food already with the kitchen = "dining", else just "seated"
			t.prebill = cint(r.prebill_printed)
	return tables


@frappe.whitelist()
def get_active_orders(outlet=None):
	_require_pos_role()
	o = _outlet(outlet)
	rows = frappe.get_all(
		"RPOS Order",
		filters={"outlet": o.name, "status": ["in", ACTIVE_ORDER]},
		fields=["name", "order_type", "table", "status", "net_total", "creation", "customer", "waiter", "channel_name",
				"channel_display_id", "external_paid"],
		order_by="creation desc",
		limit=200,
	)
	tnames = dict(frappe.get_all("RPOS Table", filters={"outlet": o.name}, fields=["name", "table_name"], as_list=True))
	for r in rows:
		r.table_name = tnames.get(r.table)
	return rows


@frappe.whitelist()
def set_table_status(token, table, status):
	staff = _staff(token)
	if status not in ("Available", "Reserved", "Cleaning"):
		frappe.throw(_("Invalid status"))
	t = frappe.get_doc("RPOS Table", table, for_update=True)
	if t.current_order and frappe.db.get_value("RPOS Order", t.current_order, "status") in ACTIVE_ORDER:
		frappe.throw(_("Table has a running order. Settle or transfer it first."))
	t.status = status
	t.current_order = None
	t.save(ignore_permissions=True)
	_publish(t.outlet, "tables", by=staff.name)
	return True


TABLE_SHAPES = ("Square", "Round", "Rectangle", "Booth", "Majlis")
PLAN_W, PLAN_H = 1000, 600


def _clamp(v, lo, hi):
	return max(lo, min(hi, cint(v)))


@frappe.whitelist()
def add_table(token=None, table_name=None, capacity=4, floor=None, new_floor=None, shape="Square", zone=None,
			  width=None, height=None, pos_x=None, pos_y=None):
	"""Admins / managers add a table from the POS screen."""
	staff = _staff(token, MANAGER)
	o = _outlet()
	table_name = (table_name or "").strip()
	if not table_name:
		frappe.throw(_("Enter a table name"))
	if frappe.db.exists("RPOS Table", {"outlet": o.name, "table_name": table_name, "disabled": 0}):
		frappe.throw(_("Table {0} already exists").format(table_name))
	new_floor = (new_floor or "").strip()
	if new_floor:
		floor = frappe.db.get_value("RPOS Floor", {"outlet": o.name, "floor_name": new_floor}, "name") or frappe.get_doc(
			{"doctype": "RPOS Floor", "floor_name": new_floor, "outlet": o.name}
		).insert(ignore_permissions=True).name
	elif floor and frappe.db.get_value("RPOS Floor", floor, "outlet") != o.name:
		frappe.throw(_("Invalid floor"))
	sort = cint(frappe.db.sql("select max(sort_order) from `tabRPOS Table` where outlet=%s", o.name)[0][0]) + 1
	shape = shape if shape in TABLE_SHAPES else "Square"
	w = _clamp(width or (150 if shape in ("Rectangle", "Booth", "Majlis") else 100), 40, 600)
	h = _clamp(height or 100, 40, 500)
	t = frappe.get_doc(
		{"doctype": "RPOS Table", "table_name": table_name, "outlet": o.name, "floor": floor or None,
		 "capacity": cint(capacity) or 4, "sort_order": sort, "shape": shape, "zone": (zone or "").strip() or None,
		 "width": w, "height": h,
		 "pos_x": _clamp(pos_x if pos_x is not None else (PLAN_W - w) // 2, 0, PLAN_W - w),
		 "pos_y": _clamp(pos_y if pos_y is not None else (PLAN_H - h) // 2, 0, PLAN_H - h)}
	).insert(ignore_permissions=True)
	_log("Staff Change", o.name, staff.name, details=f"Added table {table_name}")
	_publish(o.name, "tables", by=staff.name)
	return {"floors": _floors(o.name), "table": t.name}


@frappe.whitelist()
def save_table(token=None, table=None, table_name=None, capacity=None, shape=None, zone=None, width=None, height=None,
			   floor=None):
	"""Edit one table's name, seats, shape, size or floor."""
	staff = _staff(token, MANAGER)
	o = _outlet()
	t = frappe.get_doc("RPOS Table", table, for_update=True)
	if t.outlet != o.name:
		frappe.throw(_("Table belongs to another outlet"))
	table_name = (table_name or t.table_name).strip()
	if table_name != t.table_name and frappe.db.exists(
		"RPOS Table", {"outlet": o.name, "table_name": table_name, "disabled": 0, "name": ["!=", t.name]}
	):
		frappe.throw(_("Table {0} already exists").format(table_name))
	if floor and frappe.db.get_value("RPOS Floor", floor, "outlet") != o.name:
		frappe.throw(_("Invalid floor"))
	t.table_name = table_name
	if capacity is not None:
		t.capacity = max(1, cint(capacity))
	if shape in TABLE_SHAPES:
		t.shape = shape
	if zone is not None:
		t.zone = zone.strip() or None
	if width is not None:
		t.width = _clamp(width, 40, 600)
	if height is not None:
		t.height = _clamp(height, 40, 500)
	if floor:
		t.floor = floor
	t.pos_x = _clamp(t.pos_x, 0, PLAN_W - cint(t.width or 100))
	t.pos_y = _clamp(t.pos_y, 0, PLAN_H - cint(t.height or 100))
	t.save(ignore_permissions=True)
	_publish(o.name, "tables", by=staff.name)
	return True


@frappe.whitelist()
def remove_table(token=None, table=None):
	staff = _staff(token, MANAGER)
	o = _outlet()
	t = frappe.get_doc("RPOS Table", table, for_update=True)
	if t.outlet != o.name:
		frappe.throw(_("Table belongs to another outlet"))
	if t.current_order and frappe.db.get_value("RPOS Order", t.current_order, "status") in ACTIVE_ORDER:
		frappe.throw(_("Table {0} has a running order").format(t.table_name))
	# keep the record for old bills / reports, just hide it
	t.disabled = 1
	t.save(ignore_permissions=True)
	_log("Staff Change", o.name, staff.name, details=f"Removed table {t.table_name}")
	_publish(o.name, "tables", by=staff.name)
	return True


@frappe.whitelist()
def save_floor_plan(token=None, floor=None, tables=None):
	"""Save dragged positions / sizes for the tables of one floor. `tables` = [{name, x, y, w, h}]."""
	staff = _staff(token, MANAGER)
	o = _outlet()
	if floor and frappe.db.get_value("RPOS Floor", floor, "outlet") != o.name:
		frappe.throw(_("Invalid floor"))
	for r in _json(tables, []):
		if frappe.db.get_value("RPOS Table", r.get("name"), "outlet") != o.name:
			continue
		w = _clamp(r.get("w") or 100, 40, 600)
		h = _clamp(r.get("h") or 100, 40, 500)
		frappe.db.set_value(
			"RPOS Table",
			r["name"],
			{"pos_x": _clamp(r.get("x"), 0, PLAN_W - w), "pos_y": _clamp(r.get("y"), 0, PLAN_H - h), "width": w, "height": h},
			update_modified=False,
		)
	_publish(o.name, "tables", by=staff.name)
	return True


@frappe.whitelist()
def save_floor(token=None, floor=None, floor_name=None, floor_name_ar=None, section=None, sort_order=None):
	staff = _staff(token, MANAGER)
	o = _outlet()
	floor_name = (floor_name or "").strip()
	if not floor_name:
		frappe.throw(_("Enter a floor name"))
	doc = frappe.get_doc("RPOS Floor", floor) if floor else frappe.new_doc("RPOS Floor")
	if floor and doc.outlet != o.name:
		frappe.throw(_("Invalid floor"))
	doc.update({"floor_name": floor_name, "floor_name_ar": (floor_name_ar or "").strip() or None,
				"section": (section or "").strip() or None, "outlet": o.name})
	if sort_order is not None:
		doc.sort_order = cint(sort_order)
	elif not floor:
		doc.sort_order = len(_floors(o.name)) + 1
	doc.save(ignore_permissions=True)
	_publish(o.name, "tables", by=staff.name)
	return _floors(o.name)


@frappe.whitelist()
def delete_floor(token=None, floor=None):
	_staff(token, MANAGER)
	o = _outlet()
	if frappe.db.get_value("RPOS Floor", floor, "outlet") != o.name:
		frappe.throw(_("Invalid floor"))
	if frappe.db.exists("RPOS Table", {"floor": floor, "disabled": 0}):
		frappe.throw(_("Move or remove the tables on this floor first"))
	frappe.db.set_value("RPOS Table", {"floor": floor}, "floor", None)
	frappe.delete_doc("RPOS Floor", floor, ignore_permissions=True)
	return _floors(o.name)


# --------------------------------------------------------------------------- orders
def _order_dict(order):
	d = order.as_dict(no_default_fields=False)
	d["table_name"] = frappe.db.get_value("RPOS Table", order.table, "table_name") if order.table else None
	d["waiter_name"] = frappe.db.get_value("RPOS Staff", order.waiter, "staff_name") if order.waiter else None
	d["billed_qty"] = _billed_qty(order.name)
	d["online_waiting"] = _online_waiting(order)
	d["bills"] = frappe.get_all(
		"RPOS Bill",
		filters={"order": order.name, "status": ["!=", "Cancelled"]},
		fields=["name", "status", "payable_amount", "sales_invoice"],
		order_by="creation asc",
	)
	return d


def _billed_qty(order_name):
	"""Qty of each order row already placed on a (non-cancelled) bill."""
	out = defaultdict(float)
	bills = frappe.get_all("RPOS Bill", filters={"order": order_name, "status": ["!=", "Cancelled"]}, pluck="name")
	if bills:
		for r in frappe.get_all(
			"RPOS Bill Item", filters={"parent": ["in", bills], "parenttype": "RPOS Bill"}, fields=["order_item", "qty"]
		):
			out[r.order_item] += flt(r.qty)
	return out


def _get_order_locked(name, version=None):
	order = frappe.get_doc("RPOS Order", name, for_update=True)
	if version is not None and cint(version) != cint(order.version):
		frappe.throw(
			_("This order was just changed on another device. It has been reloaded, please try again."),
			RPOSStale,
		)
	return order


def _recalc(order):
	total = 0
	for r in order.items:
		eff = flt(r.qty) if not r.voided else 0
		r.amount = flt(eff * flt(r.rate), 2)
		total += r.amount
	order.net_total = total
	order.version = cint(order.version) + 1


def _price_line(line, items_cache):
	"""Server-side pricing; never trust prices sent by the browser."""
	mi = items_cache.get(line["menu_item"])
	if not mi:
		mi = frappe.get_cached_doc("RPOS Menu Item", line["menu_item"])
		items_cache[line["menu_item"]] = mi
	if mi.get("outlet") and mi.outlet != _outlet().name:
		frappe.throw(_("{0} is not on this outlet's menu").format(mi.item_name))
	if mi.disabled or not mi.available:
		frappe.throw(_("{0} is not available right now").format(mi.item_name))
	o = _outlet()
	base = flt(mi.rate) or flt(
		frappe.db.get_value("Item Price", {"item_code": mi.item, "price_list": o.price_list}, "price_list_rate")
	)
	variant = line.get("variant")
	if variant:
		match = [v for v in mi.variants if v.variant_name == variant]
		if not match:
			frappe.throw(_("Portion {0} not found for {1}").format(variant, mi.item_name))
		base = flt(match[0].rate)
	allowed_groups = {g.modifier_group for g in mi.modifier_groups}
	mod_names, mod_amount = [], 0
	for mid in line.get("modifiers") or []:
		m = frappe.db.get_value("RPOS Modifier", mid, ["modifier_name", "price", "parent"], as_dict=True)
		if not m or m.parent not in allowed_groups:
			frappe.throw(_("Invalid modifier for {0}").format(mi.item_name))
		mod_names.append(m.modifier_name)
		mod_amount += flt(m.price)
	station = mi.station or frappe.get_cached_value("RPOS Menu Category", mi.category, "default_station")
	qty = flt(line.get("qty") or 1)
	if qty <= 0:
		frappe.throw(_("Quantity must be more than zero"))
	return {
		"menu_item": mi.name,
		"item_code": mi.item,
		"item_name": mi.item_name,
		"variant": variant,
		"modifiers": ", ".join(mod_names),
		"modifier_ids": json.dumps(line.get("modifiers") or []),
		"modifier_amount": mod_amount,
		"qty": qty,
		"rate": base + mod_amount,
		"notes": (line.get("notes") or "")[:140],
		"course": mi.course,
		"seat_no": cint(line.get("seat_no")),
		"station": station,
		"category": mi.category,
		"kot_status": "Pending",
	}


@frappe.whitelist()
def open_order(token, order_type="Dine-in", table=None, guests=1, customer=None):
	staff = _staff(token)
	o = _outlet()
	if order_type not in ("Dine-in", "Takeaway", "Delivery"):
		frappe.throw(_("Invalid order type"))
	t = None
	if order_type == "Takeaway" and not customer:
		# "Point of sale" button: reuse this person's empty takeaway order instead of piling up blank ones
		for name in frappe.get_all("RPOS Order", filters={"outlet": o.name, "order_type": "Takeaway", "status": "Open",
														   "waiter": staff.name, "net_total": 0}, pluck="name", limit=5):
			if not frappe.db.exists("RPOS Order Item", {"parent": name, "parenttype": "RPOS Order"}):
				return _order_dict(frappe.get_doc("RPOS Order", name))
	if order_type == "Dine-in":
		if not table:
			frappe.throw(_("Please choose a table"))
		t = frappe.get_doc("RPOS Table", table, for_update=True)
		_check_floor(t)
		if t.current_order and frappe.db.get_value("RPOS Order", t.current_order, "status") in ACTIVE_ORDER:
			return _order_dict(frappe.get_doc("RPOS Order", t.current_order))
	order = frappe.get_doc(
		{
			"doctype": "RPOS Order",
			"outlet": o.name,
			"company": o.company,
			"order_type": order_type,
			"table": t.name if t else None,
			"guests": cint(guests) or 1,
			"waiter": staff.name,
			"customer": customer or o.customer,
			"status": "Open",
			"posting_date": nowdate(),
			"version": 1,
		}
	).insert(ignore_permissions=True)
	if t:
		t.status = "Occupied"
		t.current_order = order.name
		t.save(ignore_permissions=True)
		_eatapp("order_event", order.name, "open")
	_publish(o.name, "tables", by=staff.name)
	return _order_dict(order)


@frappe.whitelist()
def get_order(order):
	_require_pos_role()
	return _order_dict(frappe.get_doc("RPOS Order", order))


@frappe.whitelist()
def save_order(token, order, version, lines=None, send_kot=0, guests=None, customer=None, delivery_address=None):
	"""Replace the not-yet-sent (Pending) lines with `lines`, optionally send them to the kitchen."""
	staff = _staff(token)
	doc = _get_order_locked(order, version)
	if doc.status not in ("Open", "On Hold", "Billed"):
		frappe.throw(_("Order {0} is {1} and cannot be changed").format(doc.name, doc.status))
	lines = _json(lines, [])
	cache = {}
	keep = [r for r in doc.items if r.kot_status != "Pending"]
	doc.set("items", [])
	for r in keep:
		doc.append("items", r)
	for line in lines:
		priced = _price_line(line, cache)
		priced.pop("modifier_ids", None)
		doc.append("items", priced)
	if guests is not None:
		doc.guests = cint(guests) or 1
	if customer:
		doc.customer = customer
	if delivery_address is not None:
		doc.delivery_address = delivery_address
	if doc.status == "On Hold":
		doc.status = "Open"
	if lines and doc.status == "Billed":
		doc.status = "Open"  # new items after pre-bill: bill needs to be refreshed
	if lines and cint(doc.prebill_printed):
		# items added after the guest got the pre-bill: kept for the "Changes after pre-bill" report
		added = [r for r in doc.items if r.kot_status == "Pending" and not r.voided]
		_log("Change After Pre-bill", doc.outlet, staff.name, None, order=doc.name,
			 amount=sum(flt(r.qty) * flt(r.rate) for r in added), reason=_("Items added"),
			 details=", ".join(f"{flt(r.qty):g} x {r.item_name}" for r in added)[:500])
	if lines:
		doc.prebill_printed = 0
	_recalc(doc)
	doc.save(ignore_permissions=True)
	kots = []
	if cint(send_kot):
		kots = _make_kots(doc, staff)
		if kots:
			_recalc(doc)
			doc.save(ignore_permissions=True)
	_publish(doc.outlet, "order", order=doc.name, by=staff.name)
	if kots:
		_publish(doc.outlet, "kot", kots=kots)
	_eatapp("order_event", doc.name, "update")
	res = _order_dict(doc)
	# held tickets (prayer) are printed by the kitchen screen when they fire, not now
	res["new_kots"] = [d for d in (get_kot(k) for k in kots) if d.get("status") != "Held"]
	return res


def _make_kots(order, staff):
	pending = [r for r in order.items if r.kot_status == "Pending" and not r.voided]
	if not pending:
		return []
	order.kot_round = cint(order.kot_round) + 1
	table_name = frappe.db.get_value("RPOS Table", order.table, "table_name") if order.table else order.order_type
	if not order.table and order.get("channel_name"):
		table_name = f"{order.channel_name} #{order.get('channel_display_id') or ''}".strip(" #")  # e.g. HungerStation #4821
	by_station = defaultdict(list)
	for r in pending:
		by_station[r.station or ""].append(r)
	names = []
	for station, rows in by_station.items():
		kot = frappe.get_doc(
			{
				"doctype": "RPOS KOT",
				"order": order.name,
				"outlet": order.outlet,
				"order_type": order.order_type,
				"table_name": table_name,
				"station": station or None,
				"round_no": order.kot_round,
				"waiter_name": staff.staff_name,
				"status": "New",
				"items": [
					{
						"order_item": r.name,
						"item_name": r.item_name,
						"variant": r.variant,
						"modifiers": r.modifiers,
						"qty": r.qty,
						"notes": r.notes,
						"course": r.course,
					}
					for r in rows
				],
			}
		).insert(ignore_permissions=True)
		for r in rows:
			r.kot_status = "Sent"
			r.kot = kot.name
		try:
			# delivery tickets created during a prayer window wait and fire in batches after it
			from restaurant_pos.prayer import maybe_hold

			maybe_hold(kot.name, order, order.outlet)
		except Exception:
			frappe.log_error(title="Restaurant POS: prayer hold")
		names.append(kot.name)
	return names


@frappe.whitelist()
def hold_order(token, order, version):
	staff = _staff(token)
	doc = _get_order_locked(order, version)
	if doc.status != "Open":
		frappe.throw(_("Only open orders can be put on hold"))
	doc.status = "On Hold"
	doc.version = cint(doc.version) + 1
	doc.save(ignore_permissions=True)
	_publish(doc.outlet, "order", order=doc.name, by=staff.name)
	return _order_dict(doc)


@frappe.whitelist()
def void_item(token, order, version, row, qty, reason, manager_pin=None):
	staff = _staff(token)
	if not (reason or "").strip():
		frappe.throw(_("A reason is required"))
	doc = _get_order_locked(order, version)
	r = next((x for x in doc.items if x.name == row), None)
	if not r or r.voided:
		frappe.throw(_("Item not found"))
	qty = flt(qty)
	billed = _billed_qty(doc.name).get(r.name, 0)
	if qty <= 0 or qty > flt(r.qty) - billed:
		frappe.throw(_("You can void at most {0} (some may already be billed)").format(flt(r.qty) - billed))
	approver = None
	if r.kot_status != "Pending" and cint(_settings().void_needs_manager_pin):
		approver = _verify_manager(manager_pin, staff)
	r.qty = flt(r.qty) - qty
	r.void_qty = flt(r.void_qty) + qty
	r.void_reason = reason
	if r.qty <= 0:
		r.voided = 1
		r.qty = 0
	if r.kot:
		kot = frappe.get_doc("RPOS KOT", r.kot)
		for ki in kot.items:
			if ki.order_item == r.name:
				ki.qty = r.qty
				ki.voided = 1 if r.voided else 0
		if all(ki.voided for ki in kot.items):
			kot.status = "Cancelled"
		kot.save(ignore_permissions=True)
		_publish(doc.outlet, "kot", kots=[kot.name])
	_recalc(doc)
	doc.save(ignore_permissions=True)
	_log(
		"Item Void", doc.outlet, staff.name, approver, order=doc.name, amount=qty * flt(r.rate), reason=reason,
		details=f"{qty} x {r.item_name} {r.variant or ''}",
	)
	if cint(doc.get("prebill_printed")):
		_log("Change After Pre-bill", doc.outlet, staff.name, approver, order=doc.name, amount=-qty * flt(r.rate),
			 reason=_("Item voided: {0}").format(reason), details=f"{qty:g} x {r.item_name}")
	_publish(doc.outlet, "order", order=doc.name, by=staff.name)
	_eatapp("order_event", doc.name, "update")
	return _order_dict(doc)


ONLINE_ACCEPT = tuple(dict.fromkeys(WAITER + KITCHEN))  # floor staff and the kitchen screen accept / reject


def online_waiting_list(outlet, with_items=False):
	"""Delivery-app orders that arrived with "accept automatically" off and nobody accepted or rejected yet."""
	rows = frappe.db.sql(
		"""select o.name as `order`, o.channel_name as channel, o.channel_source, o.channel_display_id as display,
			o.order_type, o.creation, o.external_note as note, o.external_total, o.external_paid, o.net_total,
			o.customer, o.delivery_address
		from `tabRPOS Order` o
		where o.outlet=%s and o.status in ('Open', 'On Hold', 'Billed') and ifnull(o.external_order_id, '') != ''
			and exists (select 1 from `tabRPOS Order Item` i where i.parent=o.name and i.parenttype='RPOS Order' and i.voided=0)
			and not exists (select 1 from `tabRPOS Order Item` i where i.parent=o.name and i.parenttype='RPOS Order'
				and i.voided=0 and i.kot_status != 'Pending')
		order by o.creation limit 20""",
		outlet, as_dict=True,
	)
	if with_items and rows:
		items = defaultdict(list)
		for r in frappe.get_all("RPOS Order Item", filters={"parent": ["in", [w.order for w in rows]], "parenttype": "RPOS Order",
															"voided": 0},
								fields=["parent", "item_name", "variant", "modifiers", "qty", "notes"], order_by="idx asc"):
			items[r.parent].append(r)
		for w in rows:
			w["items"] = items.get(w.order, [])
	return rows


@frappe.whitelist()
def get_online_waiting(token=None):
	"""Delivery-app orders waiting for someone to accept them, with their lines.

	They are deliberately kept out of the kitchen display: the kitchen only sees a ticket once an
	order has been accepted here, from the delivery pill in the top bar."""
	_staff(token, ONLINE_ACCEPT)
	o = _outlet()
	return {"waiting": online_waiting_list(o.name, with_items=True), "server_time": now_datetime()}


def _online_waiting(doc):
	"""An online order that came in with "accept automatically" off: nothing sent to the kitchen yet."""
	live = [r for r in doc.items if not r.voided]
	return bool(doc.get("external_order_id") and doc.status in ACTIVE_ORDER and live
				and all(r.kot_status == "Pending" for r in live))


@frappe.whitelist()
def accept_online_order(token, order):
	"""Accept a delivery-app order: send it to the kitchen and tell the platform (accept + started)."""
	staff = _staff(token, ONLINE_ACCEPT)
	doc = frappe.get_doc("RPOS Order", order, for_update=True)
	if not _online_waiting(doc):
		frappe.throw(_("This order is not waiting to be accepted"))

	class _By:  # the "waiter" on the kitchen ticket stays the platform, as with automatic accept
		staff_name = doc.channel_name or doc.channel_source
		name = None

	kots = _make_kots(doc, _By)
	_recalc(doc)
	doc.version = cint(doc.version) + 1
	doc.save(ignore_permissions=True)
	from restaurant_pos import channels

	channels.emit(doc.name, channels.ACCEPTED)
	_publish(doc.outlet, "order", order=doc.name, by=staff.name)
	_publish(doc.outlet, "kot", kots=kots)
	return _order_dict(doc)


@frappe.whitelist()
def reject_online_order(token, order, reason):
	"""Reject a delivery-app order before the kitchen has it (the platform is told: reject)."""
	staff = _staff(token, ONLINE_ACCEPT)
	doc = frappe.get_doc("RPOS Order", order)
	if not _online_waiting(doc):
		frappe.throw(_("Only orders not yet accepted can be rejected. Cancel it instead."))
	return _cancel_order(staff, order, doc.version, reason)


@frappe.whitelist()
def cancel_order(token, order, version, reason, manager_pin=None):
	return _cancel_order(_staff(token), order, version, reason, manager_pin)


def _cancel_order(staff, order, version, reason, manager_pin=None):
	if not (reason or "").strip():
		frappe.throw(_("A reason is required"))
	doc = _get_order_locked(order, version)
	if doc.status not in ACTIVE_ORDER:
		frappe.throw(_("Order cannot be cancelled"))
	if frappe.db.exists("RPOS Bill", {"order": doc.name, "status": "Paid"}):
		frappe.throw(_("A bill of this order is already paid. Cancel the Sales Invoice from the desk instead."))
	approver = None
	if any(r.kot_status != "Pending" and not r.voided for r in doc.items):
		approver = _verify_manager(manager_pin, staff)
	for b in frappe.get_all("RPOS Bill", filters={"order": doc.name, "status": "Draft"}, pluck="name"):
		frappe.db.set_value("RPOS Bill", b, "status", "Cancelled")
	for k in frappe.get_all("RPOS KOT", filters={"order": doc.name, "status": ["!=", "Served"]}, pluck="name"):
		frappe.db.set_value("RPOS KOT", k, "status", "Cancelled")
	doc.status = "Cancelled"
	doc.cancel_reason = reason
	doc.version = cint(doc.version) + 1
	doc.save(ignore_permissions=True)
	_free_tables(doc, cleaning=False)
	_log("Order Cancel", doc.outlet, staff.name, approver, order=doc.name, amount=doc.net_total, reason=reason)
	_publish(doc.outlet, "tables", by=staff.name)
	if doc.get("external_order_id"):
		from restaurant_pos import channels

		channels.emit(doc.name, channels.CANCELLED, reason=reason)
	_eatapp("order_event", doc.name, "voided")
	_publish(doc.outlet, "kot")
	return True


def _free_tables(order, cleaning=None):
	o = _outlet(order.outlet)
	if cleaning is None:
		cleaning = cint(o.table_cleaning_after_payment)
	for t in frappe.get_all("RPOS Table", filters={"current_order": order.name}, pluck="name"):
		frappe.db.set_value("RPOS Table", t, {"status": "Cleaning" if cleaning else "Available", "current_order": None})


@frappe.whitelist()
def transfer_table(token, order, version, to_table):
	staff = _staff(token)
	doc = _get_order_locked(order, version)
	t = frappe.get_doc("RPOS Table", to_table, for_update=True)
	if t.outlet != doc.outlet:
		frappe.throw(_("Table belongs to another outlet"))
	_check_floor(t)
	if t.current_order and frappe.db.get_value("RPOS Order", t.current_order, "status") in ACTIVE_ORDER:
		frappe.throw(_("Table {0} is occupied. Use Merge instead.").format(t.table_name))
	old = doc.table
	for name in frappe.get_all("RPOS Table", filters={"current_order": doc.name}, pluck="name"):
		frappe.db.set_value("RPOS Table", name, {"status": "Available", "current_order": None})
	t.status = "Occupied"
	t.current_order = doc.name
	t.save(ignore_permissions=True)
	doc.table = t.name
	doc.order_type = "Dine-in"
	doc.version = cint(doc.version) + 1
	doc.save(ignore_permissions=True)
	_log("Table Transfer", doc.outlet, staff.name, order=doc.name, details=f"{old} -> {t.name}")
	_eatapp("table_moved", doc.name, [old] if old else [], [t.name])
	_publish(doc.outlet, "tables", by=staff.name)
	return _order_dict(doc)


@frappe.whitelist()
def merge_orders(token, target_order, source_order):
	"""Move every item of `source_order` into `target_order`; the source table joins the target order."""
	staff = _staff(token)
	if target_order == source_order:
		frappe.throw(_("Choose a different order"))
	target = _get_order_locked(target_order)
	source = _get_order_locked(source_order)
	for d in (target, source):
		if d.status not in ACTIVE_ORDER:
			frappe.throw(_("Order {0} is not active").format(d.name))
		if frappe.db.exists("RPOS Bill", {"order": d.name, "status": ["!=", "Cancelled"]}):
			frappe.throw(_("Order {0} already has a bill. Cancel the draft bill first.").format(d.name))
	for r in source.items:
		new = frappe.copy_doc(r)
		target.append("items", new)
	target.guests = cint(target.guests) + cint(source.guests)
	tables = [x for x in (target.merged_tables or "").split(",") if x]
	if source.table:
		tables.append(source.table)
	target.merged_tables = ",".join(tables)
	_recalc(target)
	target.save(ignore_permissions=True)
	# re-point KOT rows to the new order rows
	mapping = {}
	for old, new in zip(source.items, target.items[-len(source.items):] if source.items else []):
		mapping[old.name] = new.name
	for k in frappe.get_all("RPOS KOT", filters={"order": source.name}, pluck="name"):
		kot = frappe.get_doc("RPOS KOT", k)
		kot.order = target.name
		for ki in kot.items:
			ki.order_item = mapping.get(ki.order_item, ki.order_item)
		kot.save(ignore_permissions=True)
	for t in frappe.get_all("RPOS Table", filters={"current_order": source.name}, pluck="name"):
		frappe.db.set_value("RPOS Table", t, {"current_order": target.name, "status": "Occupied"})
	source.set("items", [])
	source.status = "Cancelled"
	source.cancel_reason = _("Merged into {0}").format(target.name)
	source.net_total = 0
	source.version = cint(source.version) + 1
	source.save(ignore_permissions=True)
	_log("Table Merge", target.outlet, staff.name, order=target.name, details=f"{source.name} -> {target.name}")
	# TODO(EATAPP-CONFIRM): merged tables are sent as extra service_table_ids on the target ticket; the source is voided
	_eatapp("order_event", source.name, "voided")
	_eatapp("order_event", target.name, "update")
	_publish(target.outlet, "tables", by=staff.name)
	return _order_dict(target)


# --------------------------------------------------------------------------- KOT / KDS
@frappe.whitelist()
def get_kot(kot):
	_require_pos_role()
	return frappe.get_doc("RPOS KOT", kot).as_dict()


@frappe.whitelist()
def get_kds(token, outlet=None, station=None):
	_staff(token, KITCHEN)
	o = _outlet(outlet)
	try:
		from restaurant_pos.prayer import fire_due

		fire_due(o.name)  # works even when the site scheduler is off
	except Exception:
		frappe.log_error(title="Restaurant POS: fire held tickets")
	filters = {"outlet": o.name, "status": ["in", ["New", "Preparing", "Ready", "Held"]]}
	if station:
		filters["station"] = station
	kots = frappe.get_all(
		"RPOS KOT",
		filters=filters,
		fields=["name", "order", "order_type", "table_name", "station", "round_no", "waiter_name", "status", "creation",
				"fire_at", "held_for"],
		order_by="creation asc",
		limit=200,
	)
	if kots:
		rows = defaultdict(list)
		for r in frappe.get_all(
			"RPOS KOT Item",
			filters={"parent": ["in", [k.name for k in kots]], "parenttype": "RPOS KOT"},
			fields=["parent", "item_name", "variant", "modifiers", "qty", "notes", "voided"],
			order_by="idx asc",
		):
			rows[r.parent].append(r)
		from restaurant_pos.prayer import to_ms

		# which delivery app the ticket belongs to, so the kitchen sees the brand on the card
		channels = {
			r.name: (r.channel_name or r.channel_source)
			for r in frappe.get_all("RPOS Order", filters={"name": ["in", list({k.order for k in kots})]},
									fields=["name", "channel_name", "channel_source"])
		}
		for k in kots:
			k["items"] = rows.get(k.name, [])
			k["fire_at_ms"] = to_ms(k.fire_at) if k.status == "Held" else None
			k["channel"] = channels.get(k.order)
	# orders waiting to be accepted are deliberately not here: see get_online_waiting
	return {"kots": kots, "server_time": now_datetime(), "delay": _settings().kot_delay_minutes or 15}


@frappe.whitelist()
def set_kot_status(token, kot, status):
	if status not in ("New", "Preparing", "Ready", "Served"):
		frappe.throw(_("Invalid status"))
	# kitchen moves tickets along; floor staff may only mark food as served
	_staff(token, KITCHEN if status != "Served" else KITCHEN + WAITER)
	k = frappe.get_doc("RPOS KOT", kot, for_update=True)
	if k.status == "Cancelled":
		frappe.throw(_("This KOT was cancelled"))
	k.status = status
	if status == "Ready":
		k.ready_time = now_datetime()
	k.save(ignore_permissions=True)
	order = frappe.get_doc("RPOS Order", k.order, for_update=True)
	ids = {i.order_item for i in k.items}
	for r in order.items:
		if r.name in ids and r.kot_status != "Pending":
			r.kot_status = "Sent" if status == "New" else status
	order.version = cint(order.version) + 1
	order.save(ignore_permissions=True)
	_publish(k.outlet, "kot", kots=[k.name], status=status, table=k.table_name, order=k.order)
	if order.get("external_order_id"):
		# tell the delivery platform: ready for pickup, then picked up (finalized)
		live = frappe.get_all("RPOS KOT", filters={"order": order.name, "status": ["!=", "Cancelled"]}, pluck="status")
		from restaurant_pos import channels

		if live and all(s == "Served" for s in live):
			channels.emit(order.name, channels.FINALIZED)
		elif live and all(s in ("Ready", "Served") for s in live):
			channels.emit(order.name, channels.READY)
	return True


@frappe.whitelist()
def kot_printed(token, kot, reprint=0):
	staff = _staff(token)
	k = frappe.get_doc("RPOS KOT", kot)
	frappe.db.set_value("RPOS KOT", kot, "printed_count", cint(k.printed_count) + 1)
	if cint(reprint):
		_log("KOT Reprint", k.outlet, staff.name, order=k.order, details=kot)
	return True


# --------------------------------------------------------------------------- billing
def _selling_price_list(preferred, currency):
	"""A selling price list in `currency` (the outlet's own when it matches; created once if none exists)."""
	if preferred and frappe.db.get_value("Price List", preferred, "currency") == currency:
		return preferred
	name = frappe.db.get_value("Price List", {"selling": 1, "enabled": 1, "currency": currency}, "name")
	if not name and frappe.db.exists("Price List", f"POS Selling {currency}"):
		name = f"POS Selling {currency}"
		frappe.db.set_value("Price List", name, {"selling": 1, "enabled": 1})
	if not name:
		name = frappe.get_doc({"doctype": "Price List", "price_list_name": f"POS Selling {currency}", "currency": currency,
							   "selling": 1, "enabled": 1}).insert(ignore_permissions=True).name
	return name


def build_invoice(bill, o):
	"""Build an (unsaved) standard Sales Invoice for a bill. ERPNext computes all taxes/totals."""
	si = frappe.new_doc("Sales Invoice")
	# POS users have no ERPNext roles; the POS role was already checked by the calling endpoint
	si.flags.ignore_permissions = True
	si.company = o.company
	si.customer = bill.customer
	si.posting_date = nowdate()
	# Everything in the company currency, set BEFORE ERPNext fills defaults: otherwise a price list or customer
	# in another currency (e.g. INR on a SAR company) asks for an exchange rate and the bill cannot be paid.
	currency = frappe.get_cached_value("Company", o.company, "default_currency")
	si.currency = currency
	si.conversion_rate = 1
	si.selling_price_list = _selling_price_list(o.price_list, currency)
	si.price_list_currency = currency
	si.plc_conversion_rate = 1
	si.ignore_pricing_rule = 1
	if cint(o.get("disable_rounding")):
		si.disable_rounded_total = 1
	si.update_stock = cint(o.update_stock)
	if si.update_stock:
		si.set_warehouse = o.warehouse
	if o.cost_center:
		si.cost_center = o.cost_center
	si.remarks = _("Restaurant Bill {0} / Order {1}").format(bill.name or _("(draft)"), bill.order)
	if bill.order and frappe.get_meta("Sales Invoice").has_field("rpos_eat_reservation_id"):
		# traceability only (read-only custom field); does not affect totals, taxes or ZATCA
		si.rpos_eat_reservation_id = frappe.db.get_value("RPOS Order", bill.order, "eat_reservation_id")
	for it in bill.items:
		row = {
			"item_code": it.item_code,
			"qty": it.qty,
			"rate": it.rate,
			"price_list_rate": it.rate,
			"discount_percentage": 0,
			"warehouse": o.warehouse,
			"description": it.description or it.item_name,
		}
		if o.cost_center:
			row["cost_center"] = o.cost_center
		if o.income_account:
			row["income_account"] = o.income_account
		si.append("items", row)
	if o.taxes_and_charges:
		from erpnext.controllers.accounts_controller import get_taxes_and_charges

		si.taxes_and_charges = o.taxes_and_charges
		for t in get_taxes_and_charges("Sales Taxes and Charges Template", o.taxes_and_charges) or []:
			si.append("taxes", t)
	if flt(o.service_charge_percent) and bill.order_type == "Dine-in" and cint(bill.apply_service_charge):
		si.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": o.service_charge_account,
				"rate": o.service_charge_percent,
				"description": _("Service Charge"),
				"cost_center": o.cost_center,
			},
		)
	if flt(o.packaging_charge) and bill.order_type in ("Takeaway", "Delivery"):
		si.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": o.packaging_account,
				"tax_amount": o.packaging_charge,
				"description": _("Packaging Charge"),
				"cost_center": o.cost_center,
			},
		)
	if flt(bill.tip_amount):
		if not o.tip_account:
			frappe.throw(_("Set a Tips Account on the outlet to accept tips."))
		si.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": o.tip_account,
				"tax_amount": bill.tip_amount,
				"description": _("Tip"),
				"cost_center": o.cost_center,
			},
		)
	if bill.discount_type and flt(bill.discount_value):
		si.apply_discount_on = "Net Total"
		if bill.discount_type == "Percent":
			si.additional_discount_percentage = flt(bill.discount_value)
		else:
			si.discount_amount = flt(bill.discount_value)
	si.set_missing_values()
	si.currency = currency
	si.conversion_rate = 1
	if si.get("price_list_currency") != currency:
		si.price_list_currency = currency
	si.plc_conversion_rate = 1
	si.calculate_taxes_and_totals()
	return si


def _apply_totals(bill, si):
	bill.net_total = si.total
	bill.discount_amount = si.discount_amount
	bill.tax_amount = si.total_taxes_and_charges
	bill.grand_total = si.grand_total
	bill.rounding_adjustment = si.rounding_adjustment
	bill.payable_amount = si.rounded_total or si.grand_total
	bill.set("taxes", [])
	for t in si.taxes:
		if flt(t.tax_amount_after_discount_amount or t.tax_amount):
			# prices that already include VAT: show the VAT line as "included" so the bill adds up
			desc = t.description + (" " + _("(included)") if cint(t.get("included_in_print_rate")) else "")
			bill.append(
				"taxes",
				{"description": desc, "rate": t.rate, "tax_amount": t.tax_amount_after_discount_amount or t.tax_amount},
			)


@frappe.whitelist()
def make_bill(token, order, rows=None, bill=None, discount_type=None, discount_value=0, discount_reason=None,
			  manager_pin=None, tip_amount=0, customer=None, apply_service_charge=1):
	"""Create or refresh the draft bill that is being paid. Only called from the Pay screen.
	`rows` = [{row, qty}] for split-by-item; default = everything unbilled."""
	staff = _staff(token, CASHIER)
	o = _outlet()
	doc = _get_order_locked(order)
	if doc.status not in ACTIVE_ORDER:
		frappe.throw(_("Order {0} is {1}").format(doc.name, doc.status))
	if any(r.kot_status == "Pending" and not r.voided for r in doc.items):
		frappe.throw(_("Some items are not sent to the kitchen yet. Send KOT or remove them first."))

	if bill:
		from restaurant_pos.moyasar.guards import assert_no_card_payment_in_flight

		assert_no_card_payment_in_flight("RPOS Bill", bill)
	b = frappe.get_doc("RPOS Bill", bill, for_update=True) if bill else frappe.new_doc("RPOS Bill")
	if bill and (b.order != doc.name or b.status != "Draft"):
		frappe.throw(_("Bill cannot be changed"))

	billed = _billed_qty(doc.name)
	if bill:
		for it in b.items:
			billed[it.order_item] -= flt(it.qty)
	wanted = {x["row"]: flt(x["qty"]) for x in _json(rows, [])} if rows else None
	b.set("items", [])
	for r in doc.items:
		if r.voided:
			continue
		free = flt(r.qty) - billed.get(r.name, 0)
		qty = free if wanted is None else min(free, wanted.get(r.name, 0))
		if qty <= 0:
			continue
		desc = " ".join(x for x in (r.item_name, f"({r.variant})" if r.variant else "", f"[{r.modifiers}]" if r.modifiers else "") if x)
		b.append(
			"items",
			{
				"order_item": r.name,
				"menu_item": r.menu_item,
				"item_code": r.item_code,
				"item_name": r.item_name + (f" ({r.variant})" if r.variant else ""),
				"category": r.category,
				"description": desc,
				"qty": qty,
				"rate": r.rate,
				"amount": flt(qty * flt(r.rate), 2),
			},
		)
	if not b.items:
		frappe.throw(_("Nothing left to bill on this order"))

	# discount permission
	discount_value = flt(discount_value)
	approver = None
	if discount_type and discount_value:
		if not discount_reason:
			frappe.throw(_("Please choose a discount reason"))
		gross = sum(flt(i.amount) for i in b.items)
		pct = discount_value if discount_type == "Percent" else (discount_value / gross * 100 if gross else 100)
		if pct > 100:
			frappe.throw(_("Discount cannot be more than the bill"))
		same_as_before = bool(bill) and b.discount_type == discount_type and flt(b.discount_value) == discount_value
		if same_as_before:
			approver = b.discount_approved_by
		elif pct > flt(_settings().max_discount_without_pin):
			approver = _verify_manager(manager_pin, staff)
	else:
		discount_type, discount_value, discount_reason = None, 0, None
	discount_changed = not (bool(bill) and b.discount_type == discount_type and flt(b.discount_value) == discount_value)

	b.update(
		{
			"order": doc.name,
			"outlet": o.name,
			"company": o.company,
			"customer": customer or doc.customer or o.customer,
			"order_type": doc.order_type,
			"table_name": frappe.db.get_value("RPOS Table", doc.table, "table_name") if doc.table else doc.order_type,
			"waiter": doc.waiter,
			"status": "Draft",
			"posting_date": nowdate(),
			"posting_time": nowtime(),
			"discount_type": discount_type,
			"discount_value": discount_value,
			"discount_reason": discount_reason,
			"discount_approved_by": approver,
			"tip_amount": flt(tip_amount),
			"apply_service_charge": cint(apply_service_charge),
		}
	)
	si = build_invoice(b, o)
	_apply_totals(b, si)
	b.save(ignore_permissions=True)
	if discount_value and discount_changed:
		_log("Discount", o.name, staff.name, approver, order=doc.name, bill=b.name, amount=b.discount_amount,
			 reason=discount_reason, details=f"{discount_type} {discount_value}")
	# The order stays "Open": it only becomes Paid when payment is completed (settle_bill).
	_eatapp("order_event", b.order, "cheque_dropped")
	return get_bill(b.name)


@frappe.whitelist()
def preview_bill(token, order):
	"""Totals for printing a PRE-BILL. Nothing is saved: no bill record, no invoice, order status unchanged."""
	_staff(token, WAITER)
	o = _outlet()
	doc = frappe.get_doc("RPOS Order", order)
	if not cint(doc.get("prebill_printed")):
		# the table shows "bill requested" on the floor plan
		frappe.db.set_value("RPOS Order", doc.name, "prebill_printed", 1, update_modified=False)
		_publish(o.name, "tables")
	billed = _billed_qty(doc.name)
	b = frappe.new_doc("RPOS Bill")
	b.update({"order": doc.name, "outlet": o.name, "company": o.company, "customer": doc.customer or o.customer,
			  "order_type": doc.order_type, "waiter": doc.waiter, "apply_service_charge": 1,
			  "posting_date": nowdate(), "posting_time": nowtime(),
			  "table_name": frappe.db.get_value("RPOS Table", doc.table, "table_name") if doc.table else doc.order_type})
	for r in doc.items:
		qty = flt(r.qty) - billed.get(r.name, 0)
		if r.voided or qty <= 0:
			continue
		b.append("items", {"order_item": r.name, "item_code": r.item_code, "qty": qty, "rate": r.rate,
						   "amount": flt(qty * flt(r.rate), 2),
						   "item_name": r.item_name + (f" ({r.variant})" if r.variant else ""), "description": r.item_name})
	if not b.items:
		frappe.throw(_("Nothing to bill on this order"))
	_apply_totals(b, build_invoice(b, o))
	d = b.as_dict()
	d["name"] = doc.name
	d["status"] = "Preview"
	d["waiter_name"] = frappe.db.get_value("RPOS Staff", doc.waiter, "staff_name") if doc.waiter else None
	d["customer_name"] = frappe.db.get_value("Customer", b.customer, "customer_name")
	return d


@frappe.whitelist()
def get_bill(bill):
	_require_pos_role()
	b = frappe.get_doc("RPOS Bill", bill)
	d = b.as_dict()
	d["waiter_name"] = frappe.db.get_value("RPOS Staff", b.waiter, "staff_name") if b.waiter else None
	d["cashier_name"] = frappe.db.get_value("RPOS Staff", b.settled_by, "staff_name") if b.settled_by else None
	d["customer_name"] = frappe.db.get_value("Customer", b.customer, "customer_name")
	return d


@frappe.whitelist()
def cancel_draft_bill(token, bill):
	staff = _staff(token, CASHIER)
	from restaurant_pos.moyasar.guards import assert_no_card_payment_in_flight

	assert_no_card_payment_in_flight("RPOS Bill", bill)
	b = frappe.get_doc("RPOS Bill", bill, for_update=True)
	if b.status != "Draft":
		frappe.throw(_("Only draft bills can be removed"))
	b.status = "Cancelled"
	b.save(ignore_permissions=True)
	order = frappe.get_doc("RPOS Order", b.order)
	if order.status == "Billed" and not frappe.db.exists("RPOS Bill", {"order": order.name, "status": "Draft"}):
		order.status = "Open"
		order.version = cint(order.version) + 1
		order.save(ignore_permissions=True)
	_publish(b.outlet, "order", order=b.order, by=staff.name)
	return _order_dict(order)


@frappe.whitelist()
def settle_bill(token, bill, payments, idempotency_key=None):
	"""Take payment and post the standard Sales Invoice (+ Payment Entries). Safe to retry."""
	staff = _staff(token, CASHIER)
	from restaurant_pos.moyasar.guards import assert_no_card_payment_in_flight

	assert_no_card_payment_in_flight("RPOS Bill", bill)
	return _settle(staff, bill, payments, idempotency_key)


def _settle(staff, bill, payments, idempotency_key=None, extra_modes=None, require_shift=True):
	"""Settle a draft bill. `extra_modes` = {mode: {"mode_of_payment", "is_cash", "is_credit"}} allows a gateway
	mode that is not in the outlet's list; `require_shift=False` is used when the money was already taken."""
	b = frappe.get_doc("RPOS Bill", bill, for_update=True)
	if b.status == "Paid":
		return {"bill": get_bill(b.name), "order": _order_dict(frappe.get_doc("RPOS Order", b.order)), "repeat": True}
	if b.status != "Draft":
		frappe.throw(_("Bill {0} is {1}").format(b.name, b.status))
	o = _outlet(b.outlet)
	shift = _open_shift(o.name)
	if require_shift and cint(_settings().require_shift) and not shift:
		frappe.throw(_("Please open a shift before taking payments."))

	modes = {p.mode_of_payment: p for p in o.payment_modes}
	modes.update({k: frappe._dict(v) for k, v in (extra_modes or {}).items()})
	pays = []
	for p in _json(payments, []):
		amt = flt(p.get("amount"))
		if amt <= 0:
			continue
		cfg = modes.get(p.get("mode_of_payment"))
		if not cfg:
			frappe.throw(_("Mode of Payment {0} is not enabled for this outlet").format(p.get("mode_of_payment")))
		pays.append({"mode_of_payment": cfg.mode_of_payment, "amount": amt, "reference": p.get("reference"),
					 "is_cash": cfg.is_cash, "is_credit": cfg.is_credit})
	if not pays:
		frappe.throw(_("Enter a payment"))

	si = build_invoice(b, o)
	_apply_totals(b, si)
	payable = flt(b.payable_amount, 2)
	total = sum(p["amount"] for p in pays)
	if flt(total, 2) < payable:
		frappe.throw(_("Payment is short by {0}").format(frappe.format_value(payable - total, {"fieldtype": "Currency"})))
	change = flt(total - payable, 2)
	if change > 0:
		cash = [p for p in pays if p["is_cash"]]
		if not cash or sum(p["amount"] for p in cash) < change:
			frappe.throw(_("Only cash payments can be more than the bill amount."))
		left = change
		for p in reversed(cash):
			cut = min(left, p["amount"])
			p["amount"] -= cut
			left -= cut
	if any(p["is_credit"] for p in pays) and b.customer == o.customer:
		frappe.throw(_("Choose a named customer for credit / house-account bills."))

	si.remarks = _("Restaurant Bill {0} / Order {1}").format(b.name, b.order)
	si.insert(ignore_permissions=True)
	si.submit()

	b.set("payments", [])
	for p in pays:
		if p["amount"] <= 0:
			continue
		pe_name = None if p["is_credit"] else _post_payment(si, p, b)
		b.append("payments", {"mode_of_payment": p["mode_of_payment"], "amount": p["amount"],
							  "reference": p["reference"], "is_credit": p["is_credit"], "payment_entry": pe_name})
	b.sales_invoice = si.name
	b.status = "Paid"
	b.paid_amount = sum(flt(p.amount) for p in b.payments)
	b.change_amount = change
	b.shift = shift
	b.settled_by = staff.name
	b.idempotency_key = idempotency_key
	b.posting_date = si.posting_date
	b.posting_time = nowtime()
	b.save(ignore_permissions=True)

	order = frappe.get_doc("RPOS Order", b.order, for_update=True)
	billed = _billed_qty(order.name)
	fully_billed = all(flt(r.qty) <= billed.get(r.name, 0) for r in order.items if not r.voided)
	all_paid = not frappe.db.exists("RPOS Bill", {"order": order.name, "status": "Draft"})
	if fully_billed and all_paid:
		order.status = "Paid"
		_free_tables(order)
	order.version = cint(order.version) + 1
	order.save(ignore_permissions=True)
	if order.status == "Paid" and order.get("external_order_id"):
		from restaurant_pos import channels

		channels.emit(order.name, channels.FINALIZED)
	if order.status == "Paid":
		_eatapp("order_closed", order.name)
	else:
		_eatapp("order_event", order.name, "update")
	_publish(o.name, "tables", by=staff.name)
	return {"bill": get_bill(b.name), "order": _order_dict(order), "change": change}


def _post_payment(si, p, bill):
	name = _as_system(_make_payment_entry, si, p, bill)
	# keep the cashier, not the system user, as the creator
	frappe.db.set_value("Payment Entry", name, "owner", frappe.session.user, update_modified=False)
	return name


def _make_payment_entry(si, p, bill):
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account

	account = get_bank_cash_account(p["mode_of_payment"], si.company).get("account")
	try:
		pe = get_payment_entry("Sales Invoice", si.name, party_amount=p["amount"], ignore_permissions=True)
	except TypeError:
		pe = get_payment_entry("Sales Invoice", si.name, party_amount=p["amount"])
	pe.mode_of_payment = p["mode_of_payment"]
	pe.paid_to = account
	pe.paid_to_account_currency = frappe.get_cached_value("Account", account, "account_currency")
	pe.paid_amount = p["amount"]
	pe.received_amount = p["amount"]
	pe.base_paid_amount = p["amount"] * flt(pe.source_exchange_rate or 1)
	pe.base_received_amount = p["amount"] * flt(pe.target_exchange_rate or 1)
	pe.reference_no = (p.get("reference") or bill.name)[:140]
	pe.reference_date = si.posting_date
	pe.remarks = _("Restaurant Bill {0} - {1}").format(bill.name, p["mode_of_payment"])
	for ref in pe.references:
		ref.allocated_amount = p["amount"]
	pe.insert(ignore_permissions=True)
	pe.submit()
	return pe.name


@frappe.whitelist()
def bill_printed(token, bill, reprint=0, manager_pin=None):
	staff = _staff(token, CASHIER)
	b = frappe.get_doc("RPOS Bill", bill)
	approver = None
	if cint(reprint) and b.status == "Paid":
		if cint(_settings().reprint_needs_manager_pin):
			approver = _verify_manager(manager_pin, staff)
		_log("Bill Reprint", b.outlet, staff.name, approver, order=b.order, bill=b.name, amount=b.payable_amount)
	frappe.db.set_value("RPOS Bill", bill, "print_count", cint(b.print_count) + 1)
	return True


def on_sales_invoice_cancel(doc, method=None):
	for name in frappe.get_all("RPOS Bill", filters={"sales_invoice": doc.name, "status": "Paid"}, pluck="name"):
		frappe.db.set_value("RPOS Bill", name, "status", "Cancelled")
		outlet = frappe.db.get_value("RPOS Bill", name, "outlet")
		_log("Bill Cancel", outlet, details=_("Sales Invoice {0} cancelled from desk by {1}").format(doc.name, frappe.session.user), bill=name)


@frappe.whitelist()
def recent_bills(outlet=None, limit=30):
	_require_pos_role()
	o = _outlet(outlet)
	return frappe.get_all(
		"RPOS Bill",
		filters={"outlet": o.name, "status": "Paid"},
		fields=["name", "table_name", "order_type", "payable_amount", "posting_date", "posting_time", "sales_invoice", "customer"],
		order_by="creation desc",
		limit=cint(limit),
	)


# --------------------------------------------------------------------------- customers
@frappe.whitelist()
def search_customers(txt=""):
	_require_pos_role()
	txt = f"%{txt}%"
	return frappe.get_all(
		"Customer",
		or_filters={"customer_name": ["like", txt], "mobile_no": ["like", txt], "name": ["like", txt]},
		filters={"disabled": 0},
		fields=["name", "customer_name", "mobile_no"],
		limit=20,
	)


@frappe.whitelist()
def create_customer(customer_name, mobile_no=None):
	_require_pos_role()
	if mobile_no:
		existing = frappe.db.get_value("Customer", {"mobile_no": mobile_no}, "name")
		if existing:
			return existing
	c = frappe.get_doc(
		{
			"doctype": "Customer",
			"customer_name": customer_name,
			"customer_type": "Individual",
			"customer_group": _leaf("Customer Group", frappe.db.get_single_value("Selling Settings", "customer_group")),
			"territory": _leaf("Territory", frappe.db.get_single_value("Selling Settings", "territory")),
			"mobile_no": mobile_no,
		}
	).insert(ignore_permissions=True)
	return c.name


def _leaf(doctype, preferred=None):
	if preferred and not frappe.db.get_value(doctype, preferred, "is_group"):
		return preferred
	return frappe.db.get_value(doctype, {"is_group": 0}, "name") or preferred


# --------------------------------------------------------------------------- shifts
@frappe.whitelist()
def open_shift(token, opening_cash=0):
	staff = _staff(token, CASHIER)
	o = _outlet()
	if _open_shift(o.name):
		frappe.throw(_("A shift is already open"))
	s = frappe.get_doc(
		{
			"doctype": "RPOS Shift",
			"outlet": o.name,
			"company": o.company,
			"opened_by": staff.name,
			"status": "Open",
			"opening_time": now_datetime(),
			"opening_cash": flt(opening_cash),
		}
	).insert(ignore_permissions=True)
	return s.name


@frappe.whitelist()
def shift_summary(shift=None):
	_require_pos_role()
	o = _outlet()
	shift = shift or _open_shift(o.name)
	if not shift:
		return None
	s = frappe.get_doc("RPOS Shift", shift)
	bills = frappe.get_all("RPOS Bill", filters={"shift": shift, "status": "Paid"}, fields=["name", "payable_amount"])
	expected = defaultdict(float)
	cash_modes = {p.mode_of_payment for p in o.payment_modes if p.is_cash}
	for m in cash_modes:
		expected[m] += 0
	if bills:
		for p in frappe.get_all(
			"RPOS Bill Payment",
			filters={"parent": ["in", [b.name for b in bills]], "parenttype": "RPOS Bill"},
			fields=["mode_of_payment", "amount"],
		):
			expected[p.mode_of_payment] += flt(p.amount)
	first_cash = sorted(cash_modes)[0] if cash_modes else None
	if first_cash:
		expected[first_cash] += flt(s.opening_cash)
	return {
		"name": s.name,
		"opening_time": s.opening_time,
		"opening_cash": s.opening_cash,
		"bill_count": len(bills),
		"total_sales": sum(flt(b.payable_amount) for b in bills),
		"expected": [{"mode_of_payment": k, "expected_amount": v} for k, v in expected.items()],
	}


@frappe.whitelist()
def close_shift(token, counts, notes=None):
	staff = _staff(token, CASHIER)
	o = _outlet()
	shift = _open_shift(o.name)
	if not shift:
		frappe.throw(_("No open shift"))
	summary = shift_summary(shift)
	counts = _json(counts, {})
	s = frappe.get_doc("RPOS Shift", shift, for_update=True)
	s.set("payments", [])
	total_diff = 0
	for e in summary["expected"]:
		counted = flt(counts.get(e["mode_of_payment"], e["expected_amount"]))
		diff = counted - flt(e["expected_amount"])
		total_diff += diff
		s.append("payments", {"mode_of_payment": e["mode_of_payment"], "expected_amount": e["expected_amount"],
							  "counted_amount": counted, "difference": diff})
	s.update({"status": "Closed", "closing_time": now_datetime(), "closed_by": staff.name,
			  "total_sales": summary["total_sales"], "bill_count": summary["bill_count"],
			  "total_difference": total_diff, "closing_notes": notes})
	s.save(ignore_permissions=True)
	return s.as_dict()


# --------------------------------------------------------------------------- setup
@frappe.whitelist()
def quick_setup(company, outlet_name, tables=10, import_items=1, item_group=None, manager_name=None, manager_pin=None):
	_require_desk_manager()
	return do_quick_setup(company, outlet_name, cint(tables), cint(import_items), item_group, manager_name, manager_pin)


def do_quick_setup(company, outlet_name, tables=10, import_items=1, item_group=None, manager_name=None, manager_pin=None):
	from restaurant_pos.install import ensure_roles

	ensure_roles()
	warehouse = frappe.db.get_value("Warehouse", {"company": company, "is_group": 0, "warehouse_name": ["like", "%Store%"]}, "name") \
		or frappe.db.get_value("Warehouse", {"company": company, "is_group": 0}, "name")
	price_list = frappe.db.get_single_value("Selling Settings", "selling_price_list") or frappe.db.get_value(
		"Price List", {"selling": 1, "enabled": 1}, "name"
	)
	if not warehouse or not price_list:
		frappe.throw(_("Company {0} needs at least one Warehouse and a selling Price List.").format(company))
	customer = frappe.db.get_value("Customer", {"customer_name": _("Walk-in Customer")}, "name") or create_customer(
		_("Walk-in Customer")
	)
	tax = frappe.db.get_value("Sales Taxes and Charges Template", {"company": company, "is_default": 1, "disabled": 0}, "name")
	cost_center = frappe.get_cached_value("Company", company, "cost_center")

	outlet = frappe.get_doc(
		{
			"doctype": "RPOS Outlet",
			"outlet_name": outlet_name,
			"company": company,
			"warehouse": warehouse,
			"price_list": price_list,
			"customer": customer,
			"cost_center": cost_center,
			"taxes_and_charges": tax,
			"payment_modes": _default_modes(company),
		}
	).insert(ignore_permissions=True)
	floor = frappe.get_doc({"doctype": "RPOS Floor", "floor_name": _("Main Hall"), "outlet": outlet.name}).insert(
		ignore_permissions=True
	)
	for i in range(1, (tables or 0) + 1):
		frappe.get_doc(
			{"doctype": "RPOS Table", "table_name": f"T{i}", "outlet": outlet.name, "floor": floor.name, "capacity": 4, "sort_order": i}
		).insert(ignore_permissions=True)
	settings = frappe.get_single("RPOS Settings")
	if not settings.default_outlet:
		settings.default_outlet = outlet.name
		settings.save(ignore_permissions=True)
	imported = import_menu(item_group) if import_items else 0
	return {"outlet": outlet.name, "imported": imported}


def _default_modes(company):
	modes = []
	for mop in frappe.get_all("Mode of Payment", filters={"enabled": 1}, fields=["name", "type"]):
		if frappe.db.get_value("Mode of Payment Account", {"parent": mop.name, "company": company}, "default_account"):
			modes.append({"mode_of_payment": mop.name, "is_cash": 1 if mop.type == "Cash" else 0})
	if not modes and frappe.db.exists("Mode of Payment", "Cash"):
		modes.append({"mode_of_payment": "Cash", "is_cash": 1})
	return modes


def import_menu(item_group=None):
	"""Create Menu Categories (from Item Groups) and Menu Items for every sellable Item."""
	filters = {"disabled": 0, "is_sales_item": 1, "has_variants": 0}
	if item_group:
		filters["item_group"] = item_group
	count = 0
	for it in frappe.get_all("Item", filters=filters, fields=["name", "item_name", "item_group", "image"], limit=2000):
		if frappe.db.exists("RPOS Menu Item", it.name):
			continue
		if not frappe.db.exists("RPOS Menu Category", it.item_group):
			frappe.get_doc({"doctype": "RPOS Menu Category", "category_name": it.item_group, "default_station": "Kitchen"}).insert(
				ignore_permissions=True
			)
		frappe.get_doc(
			{"doctype": "RPOS Menu Item", "item": it.name, "item_name": it.item_name, "category": it.item_group,
			 "image": it.image, "available": 1, "food_type": "None"}
		).insert(ignore_permissions=True)
		count += 1
	return count


@frappe.whitelist()
def import_menu_items(item_group=None):
	_require_desk_manager()
	return import_menu(item_group)


@frappe.whitelist()
def toggle_item_availability(token, menu_item, available):
	_staff(token, KITCHEN)
	frappe.db.set_value("RPOS Menu Item", menu_item, "available", cint(available))
	frappe.clear_document_cache("RPOS Menu Item", menu_item)
	_publish(_outlet().name, "menu")
	try:
		from restaurant_pos import channels

		channels.availability(menu_item, available)  # sold out here = unavailable on the delivery apps
	except Exception:
		frappe.log_error(title="Restaurant POS: online availability")
	return True


# --------------------------------------------------------------------------- waiting list
@frappe.whitelist()
def get_waitlist():
	_staff(None, WAITER)
	o = _outlet()
	rows = frappe.get_all(
		"RPOS Waitlist", filters={"outlet": o.name, "status": "Waiting"},
		fields=["name", "guest_name", "phone", "party_size", "preference", "creation"],
		order_by="creation asc", limit=200,
	)
	return {"rows": rows, "server_time": now_datetime()}


@frappe.whitelist()
def add_waitlist(guest_name, party_size=2, phone=None, preference=None):
	staff = _staff(None, WAITER)
	o = _outlet()
	guest_name = (guest_name or "").strip()
	if not guest_name:
		frappe.throw(_("Enter the guest name"))
	doc = frappe.get_doc({
		"doctype": "RPOS Waitlist", "outlet": o.name, "guest_name": guest_name[:140], "party_size": max(1, cint(party_size)),
		"phone": (phone or "").strip()[:40] or None, "preference": (preference or "").strip()[:140] or None,
		"status": "Waiting", "added_by": staff.name,
	}).insert(ignore_permissions=True)
	_publish(o.name, "waitlist", by=staff.name)
	return doc.name


@frappe.whitelist()
def seat_waitlist(name, table):
	"""Seat a waiting party at a free table: opens the dine-in order with the party size."""
	staff = _staff(None, WAITER)
	w = frappe.get_doc("RPOS Waitlist", name, for_update=True)
	if w.outlet != _outlet().name or w.status != "Waiting":
		frappe.throw(_("This guest is no longer waiting"))
	t = frappe.get_doc("RPOS Table", table)
	if t.outlet != w.outlet:
		frappe.throw(_("Table belongs to another outlet"))
	if t.current_order and frappe.db.get_value("RPOS Order", t.current_order, "status") in ACTIVE_ORDER:
		frappe.throw(_("Table {0} is occupied").format(t.table_name))
	order = open_order(None, "Dine-in", table, w.party_size)
	w.status = "Seated"
	w.table = table
	w.seated_on = now_datetime()
	w.save(ignore_permissions=True)
	_publish(w.outlet, "waitlist", by=staff.name)
	return order


@frappe.whitelist()
def remove_waitlist(name):
	staff = _staff(None, WAITER)
	w = frappe.get_doc("RPOS Waitlist", name, for_update=True)
	if w.outlet != _outlet().name:
		frappe.throw(_("Not found"))
	w.status = "Left"
	w.save(ignore_permissions=True)
	_publish(w.outlet, "waitlist", by=staff.name)
	return True
