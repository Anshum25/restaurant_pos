"""Menu rules on the database: schedules, channel prices, stock-based sold out, combos and prepared (batch) items.

The rules themselves are plain functions in menu_core.py (unit tested without Frappe); this module feeds them
from the database and is called by:

* api._price_line       every order line of the POS and the table QR menu (never trust the browser)
* api.get_boot          the POS menu (schedules, channel prices, combo flag, subcategories)
* channels.orders       menu_rows for the QR guest menu and the menus pushed to delivery platforms
* api._make_kots        a combo's dishes go to their own kitchen stations
* ksa.posting._recipe   stock consumption and void wastage of a combo use the recipes of its dishes
* recipes / insights    food cost of a combo = the cost of its dishes

Prepared items (sauces, dough, marinades) are raw materials made in the kitchen. Their recipe is a BOM for one
batch; produce() posts a standard ERPNext Manufacture Stock Entry in the outlet warehouse (ingredients out, the
prepared item in, at cost). Dish recipes then use the prepared item like any other raw material.

Schedules are read on the site clock (the restaurant's time zone, see saudi_time.py).
"""

import math

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime, nowdate, nowtime

from restaurant_pos import menu_core as mc


def schema_ready():
	"""False until bench migrate has added the M1 menu fields (code can be live before the database is migrated)."""
	return frappe.get_meta("RPOS Menu Item").has_field("channel_prices")


def now_point():
	"""(weekday 0 = Monday, minutes after midnight) on the site clock."""
	n = now_datetime()
	return n.weekday(), n.hour * 60 + n.minute


# --------------------------------------------------------------------------- categories and schedules
def categories():
	"""{name: row with parent_category and schedule fields}, read once per request."""
	cache = getattr(frappe.local, "rpos_menu_cats", None)
	if cache is None:
		fields = ["name", "category_name"]
		if schema_ready():
			fields += ["parent_category", "available_days", "available_from", "available_to"]
		cache = {c.name: c for c in frappe.get_all("RPOS Menu Category", fields=fields, limit=5000)}
		frappe.local.rpos_menu_cats = cache
	return cache


def parents():
	return {n: c.get("parent_category") for n, c in categories().items()}


def _on_sale(x, weekday, now_min):
	days, f, t = x.get("available_days"), x.get("available_from"), x.get("available_to")
	if not (days or f or t):
		return True
	try:
		return mc.in_schedule(days, f, t, weekday, now_min)
	except ValueError:
		return True  # a schedule typed wrongly in the desk never takes a dish off the menu


def _text(x):
	try:
		return mc.schedule_text(x.get("available_days"), x.get("available_from"), x.get("available_to"))
	except ValueError:
		return ""


def block_reason(mi, weekday=None, now_min=None):
	"""Why dish `mi` is off the menu right now because of its own schedule, its category's or a parent category's:
	the schedule as text ("Mon,Fri 06:00-11:30"). None = on sale."""
	if not schema_ready():
		return None
	if weekday is None:
		weekday, now_min = now_point()
	cats = categories()
	chain = [mi] + [cats[c] for c in [mi.get("category"), *mc.ancestors(parents(), mi.get("category"))] if c in cats]
	for x in chain:
		if not _on_sale(x, weekday, now_min):
			return _text(x) or _("not now")
	return None


def check_category_parent(name, new_parent):
	"""Throw if `new_parent` is not a category or would put `name` inside itself."""
	if not new_parent:
		return
	if not frappe.db.exists("RPOS Menu Category", new_parent):
		frappe.throw(_("Category {0} not found").format(new_parent))
	if mc.would_cycle(parents(), name, new_parent):
		frappe.throw(_("{0} cannot be inside {1}: {1} is already inside {0}").format(name, new_parent))


def clean_schedule(d):
	"""{available_days, available_from, available_to} from form data, validated. Missing keys -> None (unchanged)."""
	out = {}
	if d.get("available_days") is not None:
		try:
			out["available_days"] = mc.days_text(d.get("available_days")) or None
		except ValueError as e:
			frappe.throw(_("{0} is not a weekday").format(e))
	for k in ("available_from", "available_to"):
		if d.get(k) is not None:
			v = (d.get(k) or "").strip()
			try:
				m = mc.minutes(v)
			except ValueError:
				frappe.throw(_("{0} is not a time (use HH:MM)").format(v))
			out[k] = None if m is None else f"{m // 60:02d}:{m % 60:02d}:00" if m < 24 * 60 else "23:59:59"
	return out


# --------------------------------------------------------------------------- channels
def channel_of(order_type=None, from_qr=False):
	if from_qr:
		return "QR"
	return order_type if order_type in mc.CHANNELS else "Dine-in"


def channel_rows(mi):
	return (mi.get("channel_prices") or []) if schema_ready() else []


def clean_channels(rows):
	rows = [r for r in (rows or []) if r and r.get("channel")]
	errors = mc.check_channel_rows(rows)
	if errors:
		frappe.throw(_("Channel prices: {0}").format("; ".join(errors)))
	return [{"channel": r["channel"], "rate": flt(r.get("rate")), "markup_percent": flt(r.get("markup_percent")),
			 "unavailable": cint(r.get("unavailable"))} for r in rows
			if flt(r.get("rate")) or flt(r.get("markup_percent")) or cint(r.get("unavailable"))]


# --------------------------------------------------------------------------- combos
def combo_parts(names):
	"""{combo menu item: [(dish menu item, qty)]}. A combo inside a combo (only possible from the desk: clean_combo
	refuses it) is left out, so nothing that follows the parts can loop."""
	names = [n for n in names or [] if n]
	if not names or not schema_ready():
		return {}
	rows = frappe.get_all("RPOS Combo Item", filters={"parenttype": "RPOS Menu Item", "parent": ["in", names]},
						  fields=["parent", "menu_item", "qty"], order_by="idx asc", limit=20000)
	nested = set(frappe.get_all("RPOS Menu Item", filters={"name": ["in", [r.menu_item for r in rows] or [""]], "is_combo": 1},
								pluck="name"))
	out = {}
	for r in rows:
		if flt(r.qty) > 0 and r.menu_item not in nested:
			out.setdefault(r.parent, []).append((r.menu_item, flt(r.qty)))
	return out


def clean_combo(name, rows):
	"""Validate combo rows [{menu_item, qty}] for combo `name`. A combo holds dishes, never itself or another combo."""
	out = []
	for r in rows or []:
		mi, qty = (r or {}).get("menu_item"), flt((r or {}).get("qty") or 1)
		if not mi:
			continue
		if mi == name:
			frappe.throw(_("A combo cannot contain itself"))
		info = frappe.db.get_value("RPOS Menu Item", mi, ["item_name", "is_combo"], as_dict=True)
		if not info:
			frappe.throw(_("Dish {0} not found").format(mi))
		if cint(info.is_combo):
			frappe.throw(_("{0} is a combo itself: a combo holds dishes, not other combos").format(info.item_name))
		if qty <= 0:
			frappe.throw(_("{0}: quantity must be more than zero").format(info.item_name))
		out.append({"menu_item": mi, "qty": qty})
	if not out:
		frappe.throw(_("Add the dishes that come in the combo"))
	return out


def combo_kot_lines(r):
	"""Kitchen lines for order line `r` of a combo: [(station, kot item dict)], one per dish in it.
	[] when `r` is not a combo (the caller sends the line as it is)."""
	if not schema_ready() or not frappe.db.get_value("RPOS Menu Item", r.menu_item, "is_combo"):
		return []
	parts = combo_parts([r.menu_item]).get(r.menu_item) or []
	out = []
	for dish, qty in parts:
		d = frappe.get_cached_value("RPOS Menu Item", dish, ["item_name", "station", "category", "course"], as_dict=True)
		if not d:
			continue
		station = d.station or (d.category and frappe.get_cached_value("RPOS Menu Category", d.category, "default_station")) or r.station
		out.append((station or "", {
			"order_item": r.name, "item_name": d.item_name, "variant": r.item_name,  # "Burger (Family Meal)"
			"modifiers": r.modifiers, "qty": flt(r.qty) * qty, "notes": r.notes, "course": d.course or r.course,
		}))
	return out


def combo_recipe(item_code, qty, recipe_of):
	"""Raw materials [(material, qty)] of `qty` combos whose ERPNext Item is `item_code`, from the recipes of its
	dishes (`recipe_of(code, qty)` = ksa.posting._recipe). [] when the Item is not a combo."""
	if not schema_ready():
		return []
	combo = frappe.db.get_value("RPOS Menu Item", {"item": item_code, "is_combo": 1}, "name")
	if not combo:
		return []
	parts = combo_parts([combo]).get(combo) or []
	codes = dict(frappe.get_all("RPOS Menu Item", filters={"name": ["in", [p for p, _q in parts] or [""]]},
								fields=["name", "item"], as_list=True))
	recipes = {}
	stock_items = set()
	comps = []
	for dish, q in parts:
		code = codes.get(dish)
		if not code:
			continue
		comps.append((code, q))
		recipes[code] = recipe_of(code, 1)
		if frappe.get_cached_value("Item", code, "is_stock_item"):
			stock_items.add(code)
	return [(m, q * flt(qty)) for m, q in mc.combo_recipe(comps, recipes, stock_items)]


def combo_unit_costs(codes, unit_cost):
	"""{combo Item: cost of one combo} = sum of its dishes' unit costs. `unit_cost(codes)` -> {Item: cost}."""
	if not schema_ready():
		return {}
	combos = frappe.get_all("RPOS Menu Item", filters={"item": ["in", list(codes) or [""]], "is_combo": 1}, fields=["name", "item"])
	if not combos:
		return {}
	parts = combo_parts([c.name for c in combos])
	dish_codes = dict(frappe.get_all("RPOS Menu Item", filters={"name": ["in", [d for ps in parts.values() for d, _q in ps] or [""]]},
									 fields=["name", "item"], as_list=True))
	costs = unit_cost(set(dish_codes.values()))
	out = {}
	for c in combos:
		total = sum(flt(costs.get(dish_codes.get(d))) * q for d, q in parts.get(c.name, []))
		if total > 0:
			out[c.item] = total
	return out


# --------------------------------------------------------------------------- stock-based sold out
def auto86_on():
	return schema_ready() and cint(frappe.get_cached_doc("RPOS Settings").get("auto_86_by_stock"))


def plates_left(o, items):
	"""{menu item: plates the outlet store can still make, None = no limit known} for `items` [{name, item, is_combo}].

	Same rule as the stock taken out on a sale (consumption.ingredients): the dish's recipe, else the dish itself when
	it is a stock item; the Sales Invoice moves the dish itself when the outlet updates stock on it."""
	if not o.warehouse or not items:
		return {}
	from restaurant_pos import recipes

	parts = combo_parts([i.name for i in items if cint(i.get("is_combo"))])
	comp_codes = dict(frappe.get_all("RPOS Menu Item", filters={"name": ["in", [d for ps in parts.values() for d, _q in ps] or [""]]},
									 fields=["name", "item"], as_list=True))
	codes = {i.item for i in items if i.item} | set(comp_codes.values())
	recs = recipes.recipes(codes)
	mats = {r.item for rec in recs.values() for r in rec["rows"]}
	every = list(codes | mats) or [""]
	is_stock = set(frappe.get_all("Item", filters={"name": ["in", every], "is_stock_item": 1}, pluck="name"))
	stock = {r[0]: flt(r[1]) for r in frappe.db.sql(
		"select item_code, actual_qty from `tabBin` where warehouse=%s and item_code in %s", (o.warehouse, tuple(every)))}
	update_stock = cint(o.get("update_stock"))

	def need(code):
		if update_stock and code in is_stock:
			return [(code, 1.0)]
		rows = [(r.item, r.qty) for r in (recs.get(code) or {}).get("rows", []) if r.item in is_stock]
		return rows or ([(code, 1.0)] if code in is_stock else [])

	out = {}
	for i in items:
		if cint(i.get("is_combo")) and parts.get(i.name):
			comps = [(comp_codes[d], q) for d, q in parts[i.name] if comp_codes.get(d)]
			rows = mc.combo_recipe(comps, {c: need(c) for c, _q in comps})
		else:
			rows = need(i.item)
		out[i.name] = mc.plates_possible(rows, stock)
	return out


def apply(mi, o, base, channel, is_portion=False):
	"""Server rules for one order line of dish `mi`: throws when it is off the menu now (schedule), not sold on
	`channel`, or sold out by stock (Settings). Returns the price of the line before modifiers."""
	if not schema_ready():
		return base
	why = block_reason(mi)
	if why:
		frappe.throw(_("{0} is served only {1}").format(mi.item_name, why))
	rate, ok = mc.channel_price(base, channel_rows(mi), channel, is_portion)
	if not ok:
		frappe.throw(_("{0} is not sold on {1} orders").format(mi.item_name, _(channel)))
	if auto86_on():
		cache = getattr(frappe.local, "rpos_plates", None)
		if cache is None:
			cache = frappe.local.rpos_plates = {}
		if mi.name not in cache:
			cache[mi.name] = plates_left(o, [mi]).get(mi.name)
		if cache[mi.name] is not None and cache[mi.name] < 1:
			frappe.throw(_("{0} is sold out: the store cannot make one more plate").format(mi.item_name))
	return rate


@frappe.whitelist()
def stock_outs():
	"""POS: dishes the store cannot make one more plate of, and those running low (Settings > auto_86_by_stock)."""
	from restaurant_pos.api import _outlet, _require_pos_role, _settings

	_require_pos_role()
	if not auto86_on():
		return {"enabled": 0, "out": [], "low": {}}
	o = _outlet()
	items = [i for i in frappe.get_all("RPOS Menu Item", filters={"disabled": 0}, fields=["name", "item", "is_combo", "outlet"], limit=5000)
			 if not i.outlet or i.outlet == o.name]
	plates = plates_left(o, items)
	warn = cint(_settings().get("low_stock_plates"))
	return {
		"enabled": 1,
		"out": sorted(n for n, p in plates.items() if p is not None and p < 1),
		"low": {n: math.floor(p) for n, p in plates.items() if p is not None and 1 <= p < warn},
	}


# --------------------------------------------------------------------------- prepared (batch) items
@frappe.whitelist()
def prepared_recipe(material):
	"""Admin: the batch recipe of a prepared material (net qty per batch, current cost per unit)."""
	from restaurant_pos import recipes
	from restaurant_pos.api import ADMIN, _outlet, _staff

	_staff(None, ADMIN)
	o = _outlet()
	m = frappe.db.get_value("RPOS Raw Material", material, ["item", "item_name", "uom", "is_prepared", "batch_qty"], as_dict=True)
	if not m:
		frappe.throw(_("Material {0} not found").format(material))
	rows = recipes.editor_recipes([m.item], o.warehouse, per_bom=True).get(m.item, [])
	return {"material": material, "item_name": m.item_name, "uom": m.uom, "is_prepared": cint(m.is_prepared),
			"batch_qty": flt(m.batch_qty), "rows": rows}


@frappe.whitelist(methods=["POST"])
def produce(material, batches=1):
	"""Manager: cook `batches` batches of a prepared material. Posts one ERPNext Manufacture Stock Entry in the outlet
	warehouse from the material's default BOM: the ingredients leave the store and the prepared item comes in at
	their cost."""
	from restaurant_pos.api import MANAGER, _as_system, _log, _log_type_ready, _outlet, _staff

	staff = _staff(None, MANAGER)
	o = _outlet()
	if not o.warehouse:
		frappe.throw(_("Set a warehouse on the outlet first"))
	m = frappe.db.get_value("RPOS Raw Material", material, ["item", "item_name", "is_prepared", "batch_qty"], as_dict=True)
	if not m or not cint(m.is_prepared):
		frappe.throw(_("{0} is not a prepared item").format(material))
	batches = flt(batches)
	if batches <= 0:
		frappe.throw(_("Enter how many batches were made"))
	bom = frappe.db.get_value("BOM", {"item": m.item, "is_default": 1, "is_active": 1, "docstatus": 1}, ["name", "quantity"], as_dict=True)
	if not bom:
		frappe.throw(_("{0} has no recipe yet: add its batch recipe first").format(m.item_name))
	qty = flt(bom.quantity) * batches

	def post():
		se = frappe.new_doc("Stock Entry")
		se.stock_entry_type = "Manufacture"
		se.purpose = "Manufacture"
		se.company = o.company
		se.posting_date = nowdate()
		se.posting_time = nowtime()
		se.from_bom = 1
		se.use_multi_level_bom = 0
		se.bom_no = bom.name
		se.fg_completed_qty = qty
		se.from_warehouse = o.warehouse
		se.to_warehouse = o.warehouse
		se.remarks = _("Batch of {0} made at {1} by {2}").format(m.item_name, o.outlet_name, staff.staff_name)[:1000]
		se.get_items()  # ingredients from the BOM, and the prepared item as the finished good
		se.insert(ignore_permissions=True)
		se.submit()
		return se.name

	name = _as_system(post)
	from restaurant_pos import inventory

	inventory.production_lot(o, m.item, qty, name)  # the batch is a lot, expiring after the material's shelf life
	if _log_type_ready("Batch Produced"):
		_log("Batch Produced", o.name, staff.name, details=f"{qty:g} x {m.item_name} ({batches:g} batch): {name}")
	return {"stock_entry": name, "qty": qty}
