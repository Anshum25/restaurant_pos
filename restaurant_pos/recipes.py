"""Recipes: how much of each raw material goes into one plate of a dish, what it costs and what the dish earns.

A recipe is a standard ERPNext BOM on the dish's Item: quantity 1 (one plate), one row per raw material in that
material's stock unit (kg, litre, piece). Admins edit it in the POS dish form (save_recipe); the "Recipe cost &
profit per dish" report (_r_recipe_cost) and the other food-cost reports read the dish's default BOM. BOMs are
submitted documents, so a changed recipe is saved as a new BOM that becomes the default and the old one is
switched off; the old versions stay as history. No custom field is added to any standard DocType.

Cost of a material, per stock unit (current_rates):
  1. stock value / qty on hand in the outlet warehouse(s) (Bin: follows every Purchase Receipt and stock count)
  2. RPOS Raw Material.last_rate (set whenever the POS receives a purchase)
  3. Item.valuation_rate, else Item.last_purchase_rate
The report can use the average purchase price of the period, or the rate saved in the BOM, instead.

Selling price per plate is net of VAT and bill discounts (insights.ITEM_NET) for dishes sold in the period, else
the menu price without the VAT included in it.
"""

import frappe
from frappe import _
from frappe.model.meta import get_field_precision
from frappe.utils import cint, flt, fmt_money

from restaurant_pos import insights as ins
from restaurant_pos import reports_ops as ops

# food cost above this share of the net price is shown in red in the report
FOOD_COST_ALERT = 35

BASIS_FILTER = {
	"key": "basis", "label": "Material cost", "default": "current",
	"options": [
		["current", "Current cost (stock value, else last purchase price)"],
		["period", "Average purchase price in the period"],
		["recipe", "Cost saved in the recipe"],
	],
}


def _sql(q, p=None):
	return frappe.db.sql(q, p or {}, as_dict=True)


def _qty_precision():
	return get_field_precision(frappe.get_meta("BOM Item").get_field("qty")) or 3


# --------------------------------------------------------------------------- read
def recipes(dish_codes, exploded=False, with_combos=False):
	"""{dish Item: {"bom": name, "quantity": BOM quantity, "rows": [{item, item_name, uom, qty, stock_qty, bom_rate}]}}
	from each dish's default BOM.

	qty is per plate in the material's stock unit (stock_qty = the BOM row as saved, for the whole BOM quantity);
	bom_rate is the rate per stock unit saved in the BOM (company currency). exploded=True reads BOM Explosion Item,
	where recipes inside recipes (prepared items, see menu_rules) are broken down to their raw materials; the dish
	form edits the BOM's own rows (exploded=False). with_combos=True also gives each combo without a BOM of its own
	the recipes of its dishes added up ("bom": None), for the cost reports."""
	codes = tuple({c for c in dish_codes if c})
	if not codes:
		return {}
	if exploded:
		child, rate = "BOM Explosion Item", "r.rate"
	else:
		child, rate = "BOM Item", "r.base_amount / nullif(r.stock_qty, 0)"
	rows = _sql(f"""select bom.item dish, bom.name bom, bom.quantity, r.item_code, r.item_name, r.stock_uom, r.stock_qty, {rate} rate
		from `tabBOM` bom join `tab{child}` r on r.parent=bom.name and r.parenttype='BOM'
		where bom.item in %(c)s and bom.is_default=1 and bom.is_active=1 and bom.docstatus=1
		order by bom.item, bom.creation desc, r.idx""", {"c": codes})
	out = {}
	for r in rows:
		rec = out.setdefault(r.dish, {"bom": r.bom, "quantity": flt(r.quantity) or 1, "rows": []})
		if rec["bom"] != r.bom:  # only one default BOM is expected; keep the newest
			continue
		rec["rows"].append(frappe._dict(item=r.item_code, item_name=r.item_name or r.item_code, uom=r.stock_uom or "",
										qty=flt(r.stock_qty) / (flt(r.quantity) or 1), stock_qty=flt(r.stock_qty),
										bom_rate=flt(r.rate)))
	if with_combos:
		_add_combo_recipes(out, [c for c in codes if c not in out], exploded)
	return out


def _add_combo_recipes(out, codes, exploded):
	"""Recipes of the combos among `codes` (Items without a BOM): their dishes' recipes x the quantity in the combo."""
	from restaurant_pos import menu_rules

	if not codes or not menu_rules.schema_ready():
		return
	combos = frappe.get_all("RPOS Menu Item", filters={"item": ["in", list(codes)], "is_combo": 1}, fields=["name", "item"])
	parts = menu_rules.combo_parts([c.name for c in combos])
	dish_code = dict(frappe.get_all("RPOS Menu Item", filters={"name": ["in", [d for ps in parts.values() for d, _q in ps] or [""]]},
									fields=["name", "item"], as_list=True))
	dish_recs = recipes(set(dish_code.values()), exploded)
	for c in combos:
		merged = {}
		for dish, q in parts.get(c.name, []):
			for r in (dish_recs.get(dish_code.get(dish)) or {}).get("rows", []):
				m = merged.setdefault(r.item, frappe._dict(r, qty=0.0, stock_qty=0.0))
				m.qty += r.qty * q
				m.stock_qty += r.qty * q
		if merged:
			out[c.item] = {"bom": None, "quantity": 1, "rows": list(merged.values())}


def current_rates(codes, warehouses=()):
	"""{material Item: (rate per stock unit, source)}, source = "stock" | "purchase" | "item". Missing = no cost known."""
	codes = tuple({c for c in codes if c})
	out = {}
	if not codes:
		return out
	whs = tuple({w for w in warehouses or () if w})
	if whs:
		for r in _sql("""select item_code, sum(stock_value) / sum(actual_qty) rate from `tabBin`
			where item_code in %(c)s and warehouse in %(w)s and actual_qty > 0 group by item_code""", {"c": codes, "w": whs}):
			if flt(r.rate) > 0:
				out[r.item_code] = (flt(r.rate), "stock")
	rest = [c for c in codes if c not in out]
	if rest:
		for r in frappe.get_all("RPOS Raw Material", filters={"name": ["in", rest], "last_rate": [">", 0]}, fields=["name", "last_rate"]):
			out[r.name] = (flt(r.last_rate), "purchase")
	rest = [c for c in codes if c not in out]
	if rest:
		for r in frappe.get_all("Item", filters={"name": ["in", rest]}, fields=["name", "valuation_rate", "last_purchase_rate"]):
			rate = flt(r.valuation_rate) or flt(r.last_purchase_rate)
			if rate > 0:
				out[r.name] = (rate, "item")
	return out


def period_rates(codes, outlets, f, t):
	"""{material Item: average purchase rate per stock unit} of the POS purchases ordered or received in the period
	(the same purchases as the Supplier price index report)."""
	codes = tuple({c for c in codes if c})
	if not codes or not outlets:
		return {}
	rows = _sql("""select pi.item, sum(pi.amount) / sum(pi.qty) rate
		from `tabRPOS Purchase` pu join `tabRPOS Purchase Item` pi on pi.parent=pu.name and pi.parenttype='RPOS Purchase'
		where pu.outlet in %(o)s and pu.status in ('Ordered', 'Partly Received', 'Received') and pu.order_date between %(from)s and %(to)s
		  and pi.item in %(c)s and pi.qty > 0
		group by pi.item""", {"o": tuple(outlets), "from": f, "to": t, "c": codes})
	return {r.item: flt(r.rate) for r in rows if flt(r.rate) > 0}


def warehouses(outlets):
	return [w for w in frappe.get_all("RPOS Outlet", filters={"name": ["in", list(outlets) or [""]]}, pluck="warehouse") if w]


def included_tax(o):
	"""VAT % already included in the menu prices of the outlet (from its sales tax template), e.g. 15."""
	if not o.get("taxes_and_charges"):
		return 0.0
	return sum(flt(r.rate) for r in frappe.get_all(
		"Sales Taxes and Charges",
		filters={"parent": o.taxes_and_charges, "parenttype": "Sales Taxes and Charges Template",
				 "included_in_print_rate": 1, "charge_type": "On Net Total"},
		fields=["rate"]))


def yields(codes):
	"""{material Item: usable yield % (1-100)} for the materials with a yield below 100 (RPOS Raw Material.yield_percent).
	Whole-number units (an egg, a bun) have no yield: they are used whole."""
	codes = [c for c in codes if c]
	if not codes or not frappe.get_meta("RPOS Raw Material").has_field("yield_percent"):
		return {}
	whole = set(frappe.get_all("UOM", filters={"must_be_whole_number": 1}, pluck="name"))
	out = {}
	for r in frappe.get_all("RPOS Raw Material", filters={"name": ["in", codes]}, fields=["name", "uom", "yield_percent"]):
		y = flt(r.yield_percent)
		if 0 < y < 100 and r.uom not in whole:
			out[r.name] = y
	return out


def editor_recipes(dish_codes, warehouse, per_bom=False):
	"""Recipe rows for the dish form: {dish Item: [{item, item_name, uom, qty, gross, yield_percent, cost}]}.

	qty = net amount per plate (what reaches the plate), gross = amount taken from stock (as saved in the BOM),
	cost = current cost per stock unit. per_bom=True gives the amounts for the whole BOM quantity (one batch of a
	prepared item) instead of per unit."""
	from restaurant_pos import menu_core as mc

	recs = recipes(dish_codes)
	mats = {r.item for rec in recs.values() for r in rec["rows"]}
	rates = current_rates(mats, [warehouse])
	ys = yields(mats)
	out = {}
	for dish, rec in recs.items():
		rows = []
		for r in rec["rows"]:
			gross = r.stock_qty if per_bom else r.qty
			y = ys.get(r.item, 100)
			rows.append({"item": r.item, "item_name": r.item_name, "uom": r.uom, "qty": flt(mc.net_qty(gross, y), 6),
						 "gross": gross, "yield_percent": y, "cost": rates[r.item][0] if r.item in rates else r.bom_rate})
		out[dish] = rows
	return out


# --------------------------------------------------------------------------- save
def save_recipe(item, lines, company, quantity=1):
	"""Make `lines` [{item, qty}] the recipe of Item `item` (a dish, or a prepared material for one batch).

	qty is the net amount that goes into `quantity` units of `item` (one plate; for a prepared item, one batch of
	`quantity` stock units), in the material's stock unit. A material with a usable yield below 100% is saved in the
	BOM as the larger gross amount taken from stock (see yields()).
	Unchanged: nothing happens. Changed: a new BOM becomes the default and the previous one is switched off.
	Empty: every active BOM of the item is switched off, so it has no recipe. Returns the default BOM or None."""
	from restaurant_pos import menu_core as mc

	quantity = flt(quantity) or 1
	if quantity <= 0:
		frappe.throw(_("The batch must make more than zero"))
	current = recipes([item]).get(item)
	current_rows = current["rows"] if current else []
	prec = _qty_precision()
	wanted = {}
	for ln in lines or []:
		code = (ln or {}).get("item")
		qty = flt((ln or {}).get("qty"))
		if code and qty > 0:
			wanted[code] = wanted.get(code, 0) + qty
	if item in wanted:
		frappe.throw(_("A dish cannot be an ingredient of itself"))
	codes = list(wanted) or [""]
	info = {r.name: r for r in frappe.get_all("Item", filters={"name": ["in", codes]},
											   fields=["name", "item_name", "stock_uom", "disabled", "is_fixed_asset"])}
	raw = set(frappe.get_all("RPOS Raw Material", filters={"name": ["in", codes]}, pluck="name"))
	kept = {r.item for r in current_rows}  # rows of a recipe made in the ERPNext desk (e.g. a sub-recipe) may stay
	whole = set(frappe.get_all("UOM", filters={"must_be_whole_number": 1}, pluck="name"))
	ys = yields(list(wanted))
	rows = []
	for code, qty in wanted.items():
		it = info.get(code)
		if not it or (code not in raw and code not in kept):
			frappe.throw(_("{0} is not a raw material").format(code))
		name = it.item_name or code
		if cint(it.disabled) or cint(it.is_fixed_asset):
			frappe.throw(_("{0} cannot be used in a recipe: its Item is disabled").format(name))
		q = flt(mc.gross_qty(qty, ys.get(code, 100)), prec)
		if q <= 0:
			frappe.throw(_("{0}: {1} {2} per plate is too small to record. The smallest amount is {3} {2}.")
						 .format(name, qty, it.stock_uom, 1 / 10**prec))
		if it.stock_uom in whole and q != int(q):
			frappe.throw(_("{0} is counted in whole {1}: enter a whole number per plate").format(name, it.stock_uom))
		rows.append({"item_code": code, "qty": q, "uom": it.stock_uom, "stock_uom": it.stock_uom, "conversion_factor": 1})

	same_qty = flt(current["quantity"], prec) == flt(quantity, prec) if current else True
	if same_qty and sorted((r["item_code"], r["qty"]) for r in rows) == sorted((r.item, flt(r.stock_qty, prec)) for r in current_rows):
		return current["bom"] if current else None
	if rows:
		bom = frappe.get_doc({
			"doctype": "BOM", "item": item, "company": company,
			"currency": frappe.get_cached_value("Company", company, "default_currency"),
			"quantity": quantity, "is_active": 1, "is_default": 1, "with_operations": 0,
			"rm_cost_as_per": "Valuation Rate", "items": rows,
		})
		bom.flags.ignore_permissions = True
		bom.insert()
		bom.submit()  # becomes the dish's default BOM (ERPNext unsets the others)
		retire = [current["bom"]] if current else []
		new = bom.name
	else:
		retire = frappe.get_all("BOM", filters={"item": item, "is_active": 1, "docstatus": 1}, pluck="name")
		new = None
	for name in retire:
		# a BOM used inside another active recipe must stay active; it is no longer the default either way
		if frappe.db.exists("BOM Item", {"bom_no": name, "docstatus": 1}):
			continue
		old = frappe.get_doc("BOM", name)
		old.flags.ignore_permissions = True
		old.is_active = 0
		old.is_default = 0
		old.save()
	return new


# --------------------------------------------------------------------------- report
def filters(o):
	"""Outlet (Admins with several outlets), material cost basis and dish."""
	spec = ops.with_filters(BASIS_FILTER)(o)
	outlets = {x.name for x in ops._same_currency_outlets(o)} | {o.name}
	dishes = [d for d in frappe.get_all("RPOS Menu Item", filters={"disabled": 0}, fields=["name", "item_name", "outlet"],
										order_by="item_name asc", limit=5000)
			  if not d.outlet or d.outlet in outlets]
	return [*spec, {"key": "dish", "label": _("Dish"), "default": "",
					"options": [["", _("All dishes")], *[[d.name, d.item_name] for d in dishes]]}]


def _fmt_qty(v):
	return f"{flt(v):.4f}".rstrip("0").rstrip(".")


def _dishes(o, outlets, only=None):
	"""{dish Item: {name, category, menu_price}} for the dishes on the menu of the outlets (menu price incl. VAT)."""
	flt_ = {"name": only} if only else {"disabled": 0}
	rows = [r for r in frappe.get_all("RPOS Menu Item", filters=flt_, fields=["name", "item", "item_name", "category", "rate", "outlet"],
									  limit=5000) if only or not r.outlet or r.outlet in outlets]
	missing = [r.item for r in rows if not flt(r.rate)]
	prices = dict(frappe.get_all("Item Price", filters={"item_code": ["in", missing], "price_list": o.price_list, "selling": 1},
								 fields=["item_code", "price_list_rate"], as_list=True)) if missing and o.get("price_list") else {}
	return {r.item: frappe._dict(name=r.item_name, category=r.category or "", menu_price=flt(r.rate) or flt(prices.get(r.item)))
			for r in rows}


def _r_recipe_cost(o, f, t, fv=None):
	"""Per dish: every raw material in its recipe with quantity and cost per plate and for all plates sold,
	the net selling price, and the profit and margin per plate and in the period."""
	fv = fv or {}
	outlets = ops._outlets(o, fv)
	basis = fv.get("basis") or "current"
	only = fv.get("dish") or None
	p = {"outlets": outlets, "from": f, "to": t}

	sold = {r.code: r for r in _sql(f"""select i.item_code code, max(i.item_name) name, max(i.category) category,
		sum(i.qty) qty, coalesce(sum({ins.ITEM_NET}), 0) net
		{ins.BILL_ITEMS}
		where b.outlet in %(outlets)s and b.status='Paid' and b.posting_date between %(from)s and %(to)s
		{"and i.item_code=%(only)s" if only else ""}
		group by i.item_code having sum(i.qty) > 0""", dict(p, only=only))}
	menu = _dishes(o, outlets, only)
	codes = [only] if only else sorted(set(menu) | set(sold))
	recs = recipes(codes, exploded=True, with_combos=True)
	materials = {r.item for rec in recs.values() for r in rec["rows"]}
	whs = warehouses(outlets)
	current = current_rates(materials, whs)
	period = period_rates(materials, outlets, f, t) if basis == "period" else {}
	vat = included_tax(o)

	fallback, no_cost = set(), set()

	def rate_of(r):
		if basis == "period" and r.item in period:
			return period[r.item]
		if basis == "recipe" and r.bom_rate > 0:
			return r.bom_rate
		if basis != "current":
			fallback.add(r.item)
		if r.item in current:
			return current[r.item][0]
		no_cost.add(r.item)
		return 0.0

	dishes = []
	for code in codes:
		m, s = menu.get(code), sold.get(code)
		name = m.name if m else (s.name if s else frappe.db.get_value("Item", code, "item_name") or code)
		qty = flt(s.qty) if s else 0.0
		net = flt(s.net) if s else 0.0
		menu_price = m.menu_price if m else 0.0
		price = net / qty if qty else menu_price / (1 + vat / 100)
		rec = recs.get(code)
		lines = []
		if rec:
			for r in rec["rows"]:
				rate = rate_of(r)
				lines.append(frappe._dict(name=r.item_name, item=r.item, uom=r.uom, qty=r.qty, rate=rate, cost=r.qty * rate))
		cost = sum(x.cost for x in lines)
		dishes.append(frappe._dict(code=code, name=name, category=(m.category if m else "") or (s.category if s else "") or "",
								   menu_price=menu_price, price=price, sold=qty, net=net, has_recipe=bool(rec), lines=lines,
								   cost=cost, profit=price - cost, period_cost=cost * qty, period_profit=net - cost * qty))
	with_rec = [d for d in dishes if d.has_recipe]
	with_rec.sort(key=lambda d: (-d.period_profit, -d.profit))

	notes = [
		_("Selling price per plate = what the dish actually sold for in the period, without VAT and after bill discounts "
		  "(portions and add-ons included); a dish not sold in the period uses its menu price without VAT."),
		{
			"current": _("Material cost = stock value per unit in the outlet warehouse, else the last purchase price."),
			"period": _("Material cost = average purchase price of the period."),
			"recipe": _("Material cost = the rate saved in the recipe when it was last saved."),
		}[basis],
	]
	if fallback:
		notes.append((_("{0} materials were not bought in the period, so their current cost is used.") if basis == "period" else
					  _("{0} materials have no cost saved in the recipe, so their current cost is used.")).format(len(fallback)))
	if no_cost:
		notes.append(_("{0} materials have no cost yet (no stock value or purchase price), so they count as zero: {1}.").format(
			len(no_cost), ", ".join(sorted({x.name for d in with_rec for x in d.lines if x.item in no_cost}))[:300]))

	if only:
		return _one_dish(o, dishes[0] if dishes else None, notes)
	return _all_dishes(dishes, with_rec, notes)


RECIPE_COLUMNS = ["Material", "Unit", "Qty per plate", "Cost per unit", "Cost per plate", "Share %", "Used in period", "Cost in period"]
RECIPE_TYPES = ["text", "text", "measure", "currency", "currency", "pct", "measure", "currency"]


def _material_rows(d, rows, row_cls):
	for x in sorted(d.lines, key=lambda x: -x.cost):
		rows.append([x.name, x.uom, x.qty, x.rate, x.cost, ins._pct(x.cost, d.cost), x.qty * d.sold, x.cost * d.sold])
		row_cls.append("pl-l")


def _money(o, v):
	return fmt_money(flt(v), precision=2, currency=ins._currency(o))


def _one_dish(o, d, notes):
	if not d:
		return {"kpis": [], "tables": [], "note": _("This dish was not found.")}
	if not d.has_recipe:
		return {
			"kpis": [{"label": _("Plates sold"), "value": d.sold, "type": "qty"},
					 {"label": _("Selling price per plate"), "value": d.price, "type": "currency", "sub": _("without VAT")}],
			"tables": [],
			"note": " ".join([_("{0} has no recipe yet. Open Menu, edit the dish and add the raw materials of one plate "
								 "under Recipe.").format(d.name), notes[0]]),
		}
	margin = ins._pct(d.profit, d.price)
	rows, row_cls = [], []
	_material_rows(d, rows, row_cls)
	rows += [
		[_("Ingredient cost"), "", None, None, d.cost, 100 if d.cost else None, None, d.period_cost],
		[_("Selling price (without VAT)"), "", None, None, d.price, None, None, d.net],
		[_("Profit (margin %)"), "", None, None, d.profit, margin, None, d.period_profit],
	]
	row_cls += ["pl-t inv", "pl-s", "pl-t pl-net"]
	top = max(d.lines, key=lambda x: x.cost) if d.lines else None
	finding = _("One plate of {0} uses {1} in raw materials and sells for {2} without VAT, so it earns {3} ({4}% margin).").format(
		d.name, _money(o, d.cost), _money(o, d.price), _money(o, d.profit), round(margin or 0, 1))
	if top and d.cost:
		finding += " " + _("{0} is {1}% of the cost.").format(top.name, round(ins._pct(top.cost, d.cost) or 0))
	return {
		"finding": finding,
		"kpis": [
			{"label": _("Selling price per plate"), "value": d.price, "type": "currency",
			 "sub": _("Menu price {0} incl. VAT").format(_money(o, d.menu_price)) if d.menu_price else None},
			{"label": _("Ingredient cost per plate"), "value": d.cost, "type": "currency"},
			{"label": _("Profit per plate"), "value": d.profit, "type": "currency"},
			{"label": _("Profit margin"), "value": margin, "type": "pct",
			 "sub": _("Food cost {0}%").format(round(ins._pct(d.cost, d.price) or 0, 1)) if d.price else None},
			{"label": _("Plates sold"), "value": d.sold, "type": "qty"},
			{"label": _("Profit in the period"), "value": d.period_profit, "type": "currency"},
		],
		"charts": [{"title": _("Cost per plate by material"), "horizontal": 1,
					"rows": [{"label": x.name, "value": x.cost} for x in sorted(d.lines, key=lambda x: -x.cost)]}],
		"tables": [{
			"title": _("Recipe of {0}").format(d.name),
			"sub": _("{0} materials · quantities for one plate and for the {1} plates sold").format(len(d.lines), _fmt_qty(d.sold)),
			"columns": [_(c) for c in RECIPE_COLUMNS], "types": RECIPE_TYPES,
			"rows": rows, "row_cls": row_cls, "cls": "rp-pl", "neg_red": 1,
		}],
		"note": " ".join(notes),
	}


def _all_dishes(dishes, with_rec, notes):
	no_rec = [d for d in dishes if not d.has_recipe]
	net = sum(d.net for d in with_rec)
	cost = sum(d.period_cost for d in with_rec)
	plates = sum(d.sold for d in with_rec)
	if no_rec:
		notes.append(_("{0} dishes have no recipe yet, so they are left out of the totals: open Menu, edit the dish and "
					   "add the raw materials of one plate under Recipe.").format(len(no_rec)))

	summary = []
	for d in [*with_rec, *sorted(no_rec, key=lambda d: (-d.net, d.name))]:
		if d.has_recipe:
			note = _("Not sold in the period: menu price") if not d.sold else ""
			summary.append([d.name, d.category, d.price, d.cost, d.profit, ins._pct(d.profit, d.price), ins._pct(d.cost, d.price),
							d.sold, d.net, d.period_cost, d.period_profit, note])
		else:
			summary.append([d.name, d.category, d.price, None, None, None, None, d.sold, d.net, None, None, _("No recipe yet")])

	recipe_rows, recipe_cls = [], []
	used = {}
	for d in with_rec:
		recipe_rows.append([d.name, _("plate"), 1, None, d.cost, 100 if d.cost else None, d.sold, d.period_cost])
		recipe_cls.append("pl-s")
		_material_rows(d, recipe_rows, recipe_cls)
		for x in d.lines:
			u = used.setdefault(x.item, frappe._dict(name=x.name, uom=x.uom, qty=0.0, cost=0.0, rate=x.rate, dishes=set()))
			u.qty += x.qty * d.sold
			u.cost += x.cost * d.sold
			u.dishes.add(d.name)
	mats = sorted(used.values(), key=lambda u: (-u.cost, u.name))

	return {
		"kpis": [
			{"label": _("Dishes with a recipe"), "value": len(with_rec), "type": "int",
			 "sub": _("of {0} dishes").format(len(dishes)), "tone": "down" if no_rec else None},
			{"label": _("Plates sold"), "value": plates, "type": "qty"},
			{"label": _("Net sales"), "value": net, "type": "currency"},
			{"label": _("Ingredient cost"), "value": cost, "type": "currency"},
			{"label": _("Gross profit"), "value": net - cost, "type": "currency"},
			{"label": _("Food cost %"), "value": ins._pct(cost, net), "type": "pct"},
		],
		"charts": [{"title": _("Profit per plate by dish"), "horizontal": 1,
					"rows": [{"label": d.name, "value": d.profit, "tone": "bad" if d.profit < 0 else None}
							 for d in sorted(with_rec, key=lambda d: -d.profit)[:15]]}] if with_rec else [],
		"tables": [
			{
				"title": _("Profit per dish"),
				"sub": _("{0} dishes · food cost above {1}% in red").format(len(dishes), FOOD_COST_ALERT),
				"columns": [_("Dish"), _("Category"), _("Selling price / plate"), _("Cost / plate"), _("Profit / plate"), _("Margin %"),
							_("Food cost %"), _("Plates sold"), _("Net sales"), _("Ingredient cost"), _("Profit"), _("Note")],
				"types": ["text", "text", "currency", "currency", "currency", "pct", "pct", "qty", "currency", "currency", "currency", "text"],
				"rows": summary, "bad_above": {"6": FOOD_COST_ALERT}, "neg_red": 1,
			},
			{
				"title": _("What goes into each dish"),
				"sub": _("{0} recipes · per plate and for all plates sold").format(len(with_rec)),
				"columns": [_(c) for c in RECIPE_COLUMNS], "types": RECIPE_TYPES,
				"rows": recipe_rows, "row_cls": recipe_cls, "cls": "rp-pl", "neg_red": 1,
			},
			{
				"title": _("Raw materials used by the dishes sold"),
				"sub": _("{0} materials").format(len(mats)),
				"columns": [_("Material"), _("Unit"), _("Used in period"), _("Cost per unit"), _("Cost in period"), _("Share %"), _("Used in")],
				"types": ["text", "text", "measure", "currency", "currency", "pct", "text"],
				"rows": [[u.name, u.uom, u.qty, u.cost / u.qty if u.qty else u.rate, u.cost, ins._pct(u.cost, cost), ", ".join(sorted(u.dishes))] for u in mats],
			},
		] if dishes else [],
		"note": " ".join(notes) if dishes else _("No dishes on the menu yet."),
	}
