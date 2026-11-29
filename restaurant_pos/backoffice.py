"""Back office screens inside the POS portal: menu, outlet settings.

Admins never need the ERPNext desk: everything they maintain day to day is edited here.
Standard records (Item, Item Group, UOM) are only created through the document API.
"""

import re

import frappe
from frappe import _
from frappe.utils import cint, flt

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
	doc.insert(ignore_permissions=True)
	return doc.name


# --------------------------------------------------------------------------- menu
@frappe.whitelist()
def get_menu_admin():
	_staff(None, MANAGER)
	items = frappe.get_all(
		"RPOS Menu Item",
		fields=["name", "item", "item_name", "item_name_ar", "category", "food_type", "available", "disabled", "rate",
				"image", "station", "course", "calories", "is_signature", "description", "prep_time"],
		order_by="disabled asc, category asc, item_name asc",
		limit=5000,
	)
	return {
		"items": items,
		"categories": frappe.get_all(
			"RPOS Menu Category",
			fields=["name", "category_name", "category_name_ar", "color", "sort_order", "default_station"],
			order_by="sort_order asc, category_name asc",
		),
		"stations": frappe.get_all("RPOS Kitchen Station", pluck="name"),
		"food_types": FOOD_TYPES,
		"courses": COURSES,
	}


@frappe.whitelist()
def save_menu_item(data):
	"""Create or update a menu item (creates the ERPNext sales Item for new dishes)."""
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
		code = create_item(unique_item_code("MENU", item_name), item_name, "Menu", image=d.image)
		doc = frappe.new_doc("RPOS Menu Item")
		doc.item = code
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
	doc.save(ignore_permissions=True)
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
	doc.save(ignore_permissions=True)
	_publish(_outlet().name, "menu", by=staff.name)
	return doc.name


# --------------------------------------------------------------------------- outlet settings
OUTLET_FIELDS = (
	"outlet_name_ar", "address", "phone", "vat_number", "cr_number", "bill_footer",
	"print_width", "auto_print_kot", "table_cleaning_after_payment", "purchase_tax_rate", "post_purchase_receipt",
	"disable_rounding", "latitude", "longitude",
)
SETTINGS_FIELDS = (
	"require_shift", "void_needs_manager_pin", "max_discount_without_pin", "reprint_needs_manager_pin", "kot_delay_minutes",
	"gosi_saudi_percent", "gosi_expat_percent", "expat_levy",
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
	o.save(ignore_permissions=True)
	frappe.clear_document_cache("RPOS Outlet", o.name)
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
