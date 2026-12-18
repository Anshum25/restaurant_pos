"""Back office screens inside the POS portal: menu, outlet settings.

Admins never need the ERPNext desk: everything they maintain day to day is edited here.
Standard records (Item, Item Group, UOM) are only created through the document API.
"""

import re

import frappe
from frappe import _
from frappe.utils import cint, flt

from restaurant_pos import menu_rules
from restaurant_pos.api import ADMIN, MANAGER, _json, _outlet, _publish, _staff

FOOD_TYPES = ("Veg", "Non-Veg", "Egg", "None")
COURSES = ("", "Starter", "Main", "Dessert", "Beverage", "Other")


# --------------------------------------------------------------------------- shared helpers
def ensure_item_group(name, parent="All Item Groups"):
	if not frappe.db.exists("Item Group", name):
		root = parent if frappe.db.exists("Item Group", parent) else frappe.db.get_value("Item Group", {"is_group": 1}, "name")
		frappe.get_doc({"doctype": "Item Group", "item_group_name": name, "parent_item_group": root, "is_group": 0}).insert(
			ignore_permissions=True
		)
	return name


def ensure_uom(name):
	if not frappe.db.exists("UOM", name):
		frappe.get_doc({"doctype": "UOM", "uom_name": name}).insert(ignore_permissions=True)
	return name


def unique_item_code(prefix, label):
	base = f"{prefix}-" + (re.sub(r"[^A-Z0-9]+", "-", (label or "").upper()).strip("-")[:40] or "ITEM")
	code, n = base, 2
	while frappe.db.exists("Item", code):
		code = f"{base}-{n}"
		n += 1
	return code


def create_item(item_code, item_name, item_group, stock_uom="Nos", is_stock=0, image=None, standard_rate=None):
	if frappe.db.exists("Item", item_code):
		return item_code
	doc = frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": item_code,
			"item_name": item_name[:140],
			"item_group": ensure_item_group(item_group),
			"stock_uom": ensure_uom(stock_uom),
			"is_stock_item": cint(is_stock),
			"is_sales_item": 0 if is_stock else 1,
			"is_purchase_item": 1 if is_stock else 0,
			"include_item_in_manufacturing": 0,
			"image": image,
		}
	)
	if standard_rate is not None and not is_stock:
		doc.standard_rate = flt(standard_rate)
	_fill_required_fields(doc)
	# keep our code even when the site names Items by naming series
	doc.insert(ignore_permissions=True, set_name=item_code)
	return doc.name


def _fill_required_fields(doc):
	"""Fill fields other apps make mandatory on Item (e.g. India Compliance's HSN/SAC code for sales items)
	by copying them from an existing Item of the same kind, so creating dishes / materials never fails on them."""
	missing = [f for f in doc.meta.fields if (f.reqd or f.fieldname == "gst_hsn_code")
			   and f.fieldtype not in ("Table", "Table MultiSelect", "Section Break", "Column Break", "Tab Break")
			   and not doc.get(f.fieldname)]
	if not missing:
		return
	template = frappe.db.get_value("Item", {"is_sales_item": doc.is_sales_item, "is_stock_item": doc.is_stock_item,
											"disabled": 0}, "name", order_by="modified desc") \
		or frappe.db.get_value("Item", {"disabled": 0}, "name", order_by="modified desc")
	for f in missing:
		value = None
		if f.fieldname == "gst_hsn_code" and frappe.db.table_exists("GST HSN Code"):
			# 996331 = restaurant services (SAC): right for dishes, valid length for India Compliance
			if not frappe.db.exists("GST HSN Code", "996331"):
				try:
					frappe.get_doc({"doctype": "GST HSN Code", "hsn_code": "996331",
									"description": "Restaurant and food serving services"}).insert(ignore_permissions=True)
				except Exception:
					frappe.clear_messages()
			value = "996331" if frappe.db.exists("GST HSN Code", "996331") else None
		if not value and template:
			value = frappe.db.get_value("Item", template, f.fieldname)
		if not value and f.default:
			value = f.default
		if value:
			doc.set(f.fieldname, value)


@frappe.whitelist()
def create_sufra_dishes():
	"""Masters > Dishes button: (re)create the Sufra dishes and report exactly which ones fail and why."""
	_staff(None, ADMIN)
	from restaurant_pos.saudi_setup import _menu

	o = _outlet()
	result = _menu(False, frappe._dict(outlet=o.name))
	_publish(o.name, "menu")
	return result


# --------------------------------------------------------------------------- menu
@frappe.whitelist()
def get_menu_admin():
	"""Menu items for the menu screen; for Admins also each dish's recipe (raw materials per plate, current cost)."""
	me = _staff(None, MANAGER)
	items = frappe.get_all(
		"RPOS Menu Item",
		fields=["name", "item", "item_name", "item_name_ar", "category", "food_type", "available", "disabled", "rate",
				"image", "station", "course", "calories", "is_signature", "description", "prep_time", "outlet",
				*(M1_ITEM_FIELDS if menu_rules.schema_ready() else ())],
		order_by="disabled asc, category asc, item_name asc",
		limit=5000,
	)
	o = _outlet()
	items = [i for i in items if not i.outlet or i.outlet == o.name]
	_add_m1_rows(items)
	groups = {}
	for m in frappe.get_all("RPOS Menu Item Modifier", filters={"parenttype": "RPOS Menu Item"},
							fields=["parent", "modifier_group"], order_by="idx asc", limit=50000):
		groups.setdefault(m.parent, []).append(m.modifier_group)
	for i in items:
		i.modifier_groups = groups.get(i.name, [])
	vat = None
	if me.role_type in ADMIN:  # cost data is for Admins only, like the cost reports
		from restaurant_pos import recipes

		recs = recipes.editor_recipes([i.item for i in items], o.warehouse)
		for i in items:
			i.recipe = recs.get(i.item, [])
		vat = recipes.included_tax(o)
	return {
		"items": items,
		"vat_included": vat,
		"modifier_groups": frappe.get_all("RPOS Modifier Group", pluck="name", order_by="name asc"),
		"outlet": o.name,
		"categories": _times(frappe.get_all(
			"RPOS Menu Category",
			fields=["name", "category_name", "category_name_ar", "color", "sort_order", "default_station",
					*(M1_CATEGORY_FIELDS if menu_rules.schema_ready() else ())],
			order_by="sort_order asc, category_name asc",
		)),
		"stations": frappe.get_all("RPOS Kitchen Station", pluck="name"),
		"food_types": FOOD_TYPES,
		"courses": COURSES,
		"channels": list(menu_rules.mc.CHANNELS),
		"menu_rules": menu_rules.schema_ready(),
	}


M1_ITEM_FIELDS = ("is_combo", "available_days", "available_from", "available_to")
M1_CATEGORY_FIELDS = ("parent_category", "available_days", "available_from", "available_to")


def _times(rows):
	"""Time fields as HH:MM for the forms (the database gives a timedelta)."""
	for r in rows:
		for k in ("available_from", "available_to"):
			if r.get(k) is not None:
				try:
					m = menu_rules.mc.minutes(r[k])
				except ValueError:
					m = None
				r[k] = None if m is None else f"{m // 60:02d}:{m % 60:02d}"
	return rows


def _add_m1_rows(items):
	"""Each dish's channel prices and, for a combo, the dishes in it."""
	if not menu_rules.schema_ready():
		return
	_times(items)
	names = [i.name for i in items] or [""]
	chan = {}
	for r in frappe.get_all("RPOS Menu Item Channel", filters={"parenttype": "RPOS Menu Item", "parent": ["in", names]},
							fields=["parent", "channel", "rate", "markup_percent", "unavailable"], order_by="idx asc", limit=20000):
		chan.setdefault(r.parent, []).append({"channel": r.channel, "rate": flt(r.rate), "markup_percent": flt(r.markup_percent),
											  "unavailable": cint(r.unavailable)})
	combos = menu_rules.combo_parts([i.name for i in items if i.get("is_combo")])
	for i in items:
		i.channel_prices = chan.get(i.name, [])
		i.combo_items = [{"menu_item": d, "qty": q} for d, q in combos.get(i.name, [])]


@frappe.whitelist()
def save_menu_item(data):
	"""Create or update a menu item (creates the ERPNext sales Item for new dishes).
	`recipe` [{item, qty}] (raw materials for one plate), when given, becomes the dish's recipe (see recipes.save_recipe)."""
	staff = _staff(None, ADMIN)
	d = frappe._dict(_json(data, {}))
	item_name = (d.item_name or "").strip()
	if not item_name:
		frappe.throw(_("Enter the dish name"))
	if not d.category or not frappe.db.exists("RPOS Menu Category", d.category):
		frappe.throw(_("Choose a category"))
	if flt(d.rate) < 0:
		frappe.throw(_("Price cannot be negative"))
	if d.name:
		doc = frappe.get_doc("RPOS Menu Item", d.name)
	else:
		code = create_item(unique_item_code("MENU", item_name), item_name, "Menu")
		doc = frappe.new_doc("RPOS Menu Item")
		doc.item = code
		doc.outlet = _outlet().name
	doc.update(
		{
			"item_name": item_name,
			"item_name_ar": (d.item_name_ar or "").strip() or None,
			"category": d.category,
			"rate": flt(d.rate),
			"station": d.station or None,
			"image": d.image or None,
			"available": cint(d.get("available", 1)),
			"disabled": cint(d.disabled),
			"description": (d.description or "").strip() or None,
			"calories": cint(d.calories) or None,
			"is_signature": cint(d.is_signature),
			"food_type": d.food_type if d.food_type in FOOD_TYPES else "None",
			"course": d.course if d.course in COURSES else "",
			"prep_time": cint(d.prep_time) or None,
		}
	)
	if d.get("all_outlets") is not None:
		doc.outlet = None if cint(d.all_outlets) else _outlet().name
	if d.get("modifier_groups") is not None:
		valid = set(frappe.get_all("RPOS Modifier Group", pluck="name"))
		doc.set("modifier_groups", [{"modifier_group": g} for g in d.modifier_groups if g in valid])
	if menu_rules.schema_ready():
		doc.update(menu_rules.clean_schedule(d))
		if d.get("channel_prices") is not None:
			doc.set("channel_prices", menu_rules.clean_channels(d.channel_prices))
		if d.get("is_combo") is not None:
			doc.is_combo = cint(d.is_combo)
			doc.set("combo_items", menu_rules.clean_combo(doc.name, d.get("combo_items")) if doc.is_combo else [])
	doc.save(ignore_permissions=True)
	if d.get("recipe") is not None and not cint(doc.get("is_combo")):  # a combo uses its dishes' recipes
		from restaurant_pos import recipes

		recipes.save_recipe(doc.item, d.recipe, _outlet().company)
	if d.image and frappe.db.get_value("Item", doc.item, "image") != d.image:
		frappe.db.set_value("Item", doc.item, "image", d.image)
	frappe.clear_document_cache("RPOS Menu Item", doc.name)
	_publish(_outlet().name, "menu", by=staff.name)
	return doc.name


@frappe.whitelist()
def save_category(data):
	staff = _staff(None, ADMIN)
	d = frappe._dict(_json(data, {}))
	name = (d.category_name or "").strip()
	if not name:
		frappe.throw(_("Enter the category name"))
	if d.name:
		doc = frappe.get_doc("RPOS Menu Category", d.name)
	else:
		if frappe.db.exists("RPOS Menu Category", name):
			frappe.throw(_("Category {0} already exists").format(name))
		doc = frappe.new_doc("RPOS Menu Category")
		doc.category_name = name
	doc.category_name_ar = (d.category_name_ar or "").strip() or None
	doc.color = d.color or None
	doc.sort_order = cint(d.sort_order)
	doc.default_station = d.default_station or None
	if menu_rules.schema_ready():
		if d.get("parent_category") is not None:
			menu_rules.check_category_parent(doc.name or name, d.parent_category or None)
			doc.parent_category = d.parent_category or None
		doc.update(menu_rules.clean_schedule(d))
	doc.save(ignore_permissions=True)
	_publish(_outlet().name, "menu", by=staff.name)
	return doc.name


# --------------------------------------------------------------------------- outlet settings
OUTLET_FIELDS = (
	"outlet_name_ar", "address", "phone", "vat_number", "cr_number", "bill_footer",
	"print_width", "auto_print_kot", "table_cleaning_after_payment", "purchase_tax_rate", "post_purchase_receipt",
	"post_purchase_invoice", "disable_rounding", "latitude", "longitude",
)
SETTINGS_FIELDS = (
	"require_shift", "void_needs_manager_pin", "max_discount_without_pin", "reprint_needs_manager_pin", "kot_delay_minutes",
	"gosi_saudi_percent", "gosi_expat_percent", "expat_levy",
	"prayer_automation", "pre_prayer_minutes", "prayer_window_minutes", "bounce_minutes", "hold_delivery_in_prayer",
	"fire_batch_size", "fire_stagger_minutes",
	"consume_stock_on_sale", "auto_86_by_stock", "low_stock_plates",
	"qr_ordering", "qr_orders_need_accept", "auto_enroll_loyalty", "feedback_on_receipt",
	"blind_stock_count", "count_approval_limit", "expiry_warn_days", "qc_on_receipt",
	"invoice_match", "match_qty_tolerance", "match_rate_tolerance", "price_alert_percent",
	# M5 cash, bank and day end (finance.py)
	"petty_cash_pin_above", "bank_match_days", "bank_fee_tolerance", "day_close_manager_override", "day_close_recipients",
	"day_close_require_previous",
	# M6 delivery (delivery.py)
	"delivery_needs_zone", "delivery_proof", "delivery_late_minutes",
	# M8 reservations (reservations.py)
	"deposit_per_cover", "deposit_refund_hours", "forfeit_no_show", "table_turn_minutes",
	# M9 staff operations (staffops.py)
	"late_grace_minutes", "overtime_after_minutes", "clock_in_needs_roster", "checklist_alert_critical", "maintenance_warn_days",
	"ops_recipients",
	# M10 head office (multioutlet.py)
	"central_menu", "override_max_percent", "audit_master_data", "transfer_needs_approval",
	# M2 kitchen display and tokens (kds.py)
	"kds_item_bump", "token_display", "token_scope", "token_show_minutes",
	# M11 website and kiosk ordering (webshop.py)
	"web_ordering", "web_order_types", "web_needs_accept", "web_payment", "web_lead_minutes", "web_open_from", "web_open_to",
	"web_max_orders_15min", "kiosk_ordering", "kiosk_idle_seconds",
	"offline_billing", "offline_pay_modes", "offline_max_hours", "offline_price_tolerance",
)
PLATFORM_FIELDS = ("customer", "commission_percent", "promo_percent", "cost_per_order")


def _platform_candidates(o):
	"""Customers that look like delivery platforms: on this outlet's delivery bills, or already configured."""
	names = frappe.db.sql_list("""select distinct customer from `tabRPOS Bill` where outlet=%s and order_type='Delivery'
		and ifnull(customer, '') != '' and customer != %s limit 200""", (o.name, o.customer or ""))
	names += [p.customer for p in o.get("delivery_platforms") or []]
	return sorted(set(names))


@frappe.whitelist()
def get_settings_admin():
	_staff(None, ADMIN)
	o = _outlet()
	s = frappe.get_single("RPOS Settings")
	return {
		"outlet": {"name": o.name, "outlet_name": o.outlet_name, "company": o.company,
				   "currency": frappe.get_cached_value("Company", o.company, "default_currency"),
				   **{f: o.get(f) for f in OUTLET_FIELDS},
				   "delivery_platforms": [{f: p.get(f) for f in PLATFORM_FIELDS} for p in o.get("delivery_platforms") or []]},
		"platform_candidates": _platform_candidates(o),
		"settings": {f: s.get(f) for f in SETTINGS_FIELDS},
		"demo_setup_done": cint(s.get("demo_setup_done")),
		"outlets": frappe.get_all("RPOS Outlet", filters={"disabled": 0}, fields=["name", "outlet_name", "company"]),
	}


@frappe.whitelist()
def save_settings_admin(outlet=None, settings=None):
	staff = _staff(None, ADMIN)
	o = frappe.get_doc("RPOS Outlet", _outlet().name)
	for k, v in (_json(outlet, {}) or {}).items():
		if k in OUTLET_FIELDS:
			o.set(k, v)
	if o.print_width not in ("80mm", "58mm"):
		o.print_width = "80mm"
	platforms = (_json(outlet, {}) or {}).get("delivery_platforms")
	if platforms is not None:
		rows, seen = [], set()
		for p in platforms:
			cust = (p.get("customer") or "").strip()
			if not cust or cust in seen:
				continue
			if not frappe.db.exists("Customer", cust):
				frappe.throw(_("Customer {0} does not exist").format(cust))
			pct = [flt(p.get("commission_percent")), flt(p.get("promo_percent"))]
			if any(x < 0 or x > 100 for x in pct) or flt(p.get("cost_per_order")) < 0:
				frappe.throw(_("Check the terms of {0}: percentages must be 0-100 and costs not negative").format(cust))
			seen.add(cust)
			rows.append({"customer": cust, "commission_percent": pct[0], "promo_percent": pct[1], "cost_per_order": flt(p.get("cost_per_order"))})
		o.set("delivery_platforms", rows)
	if abs(flt(o.latitude)) > 90 or abs(flt(o.longitude)) > 180:
		frappe.throw(_("Latitude must be between -90 and 90, and longitude between -180 and 180."))
	old = frappe.db.get_value("RPOS Outlet", o.name, ["latitude", "longitude"]) or (0, 0)
	moved = (flt(old[0]), flt(old[1])) != (flt(o.get("latitude")), flt(o.get("longitude")))
	o.save(ignore_permissions=True)
	frappe.clear_document_cache("RPOS Outlet", o.name)
	if moved:
		frappe.enqueue("restaurant_pos.prayer.refresh_schedule", queue="short", outlet=o.name, enqueue_after_commit=True)
	s = frappe.get_single("RPOS Settings")
	for k, v in (_json(settings, {}) or {}).items():
		if k in SETTINGS_FIELDS:
			s.set(k, v)
	s.save(ignore_permissions=True)
	frappe.clear_document_cache("RPOS Settings", "RPOS Settings")
	_publish(o.name, "menu", by=staff.name)
	return True


@frappe.whitelist()
def run_saudi_setup():
	"""Admin button: (re)run the Saudi restaurant demo setup and return its log."""
	_staff(None, ADMIN)
	from restaurant_pos.saudi_setup import run

	return run()


# --------------------------------------------------------------------------- masters (cards screen)
@frappe.whitelist()
def get_masters_summary():
	me = _staff(None, MANAGER)
	o = _outlet()
	menu = [r for r in frappe.get_all("RPOS Menu Item", filters={"disabled": 0}, fields=["outlet"], limit=50000)
			if not r.outlet or r.outlet == o.name]
	return {
		"is_admin": me.role_type == "Admin",
		"counts": {
			"dishes": len(menu),
			"categories": frappe.db.count("RPOS Menu Category"),
			"modifiers": frappe.db.count("RPOS Modifier Group"),
			"stations": frappe.db.count("RPOS Kitchen Station"),
			"floors": frappe.db.count("RPOS Floor", {"outlet": o.name}),
			"tables": frappe.db.count("RPOS Table", {"outlet": o.name, "disabled": 0}),
			"branches": frappe.db.count("RPOS Outlet", {"disabled": 0}),
			"suppliers": frappe.db.count("Supplier", {"disabled": 0}),
			"materials": frappe.db.count("RPOS Raw Material", {"disabled": 0}),
			"users": frappe.db.count("RPOS Staff", {"enabled": 1}),
			"reasons": frappe.db.count("RPOS Discount Reason"),
			"payments": len(o.payment_modes),
		},
	}


@frappe.whitelist()
def list_stations():
	_staff(None, MANAGER)
	return frappe.get_all("RPOS Kitchen Station", fields=["name", "station_type", "color"], order_by="name asc")


@frappe.whitelist()
def save_station(data):
	staff = _staff(None, ADMIN)
	d = frappe._dict(_json(data, {}))
	name = (d.station_name or d.name or "").strip()
	if not name:
		frappe.throw(_("Enter the station name"))
	doc = frappe.get_doc("RPOS Kitchen Station", d.name) if d.name else frappe.new_doc("RPOS Kitchen Station")
	if not d.name:
		if frappe.db.exists("RPOS Kitchen Station", name):
			frappe.throw(_("Station {0} already exists").format(name))
		doc.station_name = name
	types = ("Kitchen", "Bar", "Tandoor", "Dessert", "Other")
	doc.station_type = d.station_type if d.station_type in types else "Kitchen"
	doc.color = d.color or None
	doc.save(ignore_permissions=True)
	_publish(_outlet().name, "menu", by=staff.name)
	return doc.name


@frappe.whitelist()
def list_reasons():
	_staff(None, MANAGER)
	return frappe.get_all("RPOS Discount Reason", pluck="name", order_by="name asc")


@frappe.whitelist()
def save_reason(reason):
	_staff(None, ADMIN)
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Enter a reason"))
	if not frappe.db.exists("RPOS Discount Reason", reason):
		frappe.get_doc({"doctype": "RPOS Discount Reason", "reason": reason[:140]}).insert(ignore_permissions=True)
	return True


@frappe.whitelist()
def delete_reason(reason):
	_staff(None, ADMIN)
	if frappe.db.exists("RPOS Bill", {"discount_reason": reason}):
		frappe.throw(_("{0} is used on bills and cannot be deleted").format(reason))
	frappe.delete_doc("RPOS Discount Reason", reason, ignore_permissions=True)
	return True


@frappe.whitelist()
def list_modifier_groups():
	_staff(None, MANAGER)
	groups = frappe.get_all("RPOS Modifier Group", fields=["name", "min_select", "max_select"], order_by="name asc")
	opts = {}
	for m in frappe.get_all("RPOS Modifier", filters={"parenttype": "RPOS Modifier Group"},
							fields=["parent", "modifier_name", "price"], order_by="idx asc", limit=20000):
		opts.setdefault(m.parent, []).append({"name": m.modifier_name, "price": m.price})
	for g in groups:
		g.options = opts.get(g.name, [])
	return groups


@frappe.whitelist()
def save_modifier_group(data):
	staff = _staff(None, ADMIN)
	d = frappe._dict(_json(data, {}))
	name = (d.group_name or d.name or "").strip()
	if not name:
		frappe.throw(_("Enter the group name"))
	options = [o for o in (d.options or []) if (o.get("name") or "").strip()]
	if not options:
		frappe.throw(_("Add at least one option"))
	doc = frappe.get_doc("RPOS Modifier Group", d.name) if d.name else frappe.new_doc("RPOS Modifier Group")
	if not d.name:
		if frappe.db.exists("RPOS Modifier Group", name):
			frappe.throw(_("Group {0} already exists").format(name))
		doc.group_name = name
	doc.min_select = max(0, cint(d.min_select))
	doc.max_select = max(0, cint(d.max_select))
	doc.set("modifiers", [{"modifier_name": o["name"].strip()[:140], "price": flt(o.get("price"))} for o in options])
	doc.save(ignore_permissions=True)
	_publish(_outlet().name, "menu", by=staff.name)
	return doc.name


BRANCH_FIELDS = ("outlet_name_ar", "address", "phone", "vat_number", "cr_number", "disabled")


@frappe.whitelist()
def list_branches():
	_staff(None, ADMIN)
	rows = frappe.get_all("RPOS Outlet", fields=["name", "outlet_name", "company", "warehouse", *BRANCH_FIELDS],
						  order_by="disabled asc, outlet_name asc")
	for r in rows:
		r.tables = frappe.db.count("RPOS Table", {"outlet": r.name, "disabled": 0})
	return {"rows": rows, "companies": frappe.get_all("Company", pluck="name"),
			"default": frappe.db.get_single_value("RPOS Settings", "default_outlet")}


@frappe.whitelist()
def save_branch(data):
	"""New branch = new RPOS Outlet with the company's defaults (warehouse, price list, VAT, payments)."""
	_staff(None, ADMIN)
	from restaurant_pos.api import do_quick_setup

	d = frappe._dict(_json(data, {}))
	if d.name:
		doc = frappe.get_doc("RPOS Outlet", d.name)
		if d.name == frappe.db.get_single_value("RPOS Settings", "default_outlet") and cint(d.disabled):
			frappe.throw(_("The default outlet cannot be disabled"))
	else:
		name = (d.outlet_name or "").strip()
		if not name or not d.company:
			frappe.throw(_("Enter the branch name and company"))
		if frappe.db.exists("RPOS Outlet", name):
			frappe.throw(_("Branch {0} already exists").format(name))
		# copy tax template / price list from an outlet of the same company when there is one
		res = do_quick_setup(company=d.company, outlet_name=name, tables=0, import_items=0)
		doc = frappe.get_doc("RPOS Outlet", res["outlet"])
		same = frappe.db.get_value("RPOS Outlet", {"company": d.company, "name": ["!=", doc.name]},
								  ["price_list", "taxes_and_charges", "disable_rounding"], as_dict=True)
		if same:
			doc.price_list = same.price_list or doc.price_list
			doc.taxes_and_charges = same.taxes_and_charges or doc.taxes_and_charges
			doc.disable_rounding = same.disable_rounding
	for f in BRANCH_FIELDS:
		if f in d:
			doc.set(f, cint(d[f]) if f == "disabled" else ((d[f] or "").strip() or None))
	doc.save(ignore_permissions=True)
	frappe.clear_document_cache("RPOS Outlet", doc.name)
	return doc.name
