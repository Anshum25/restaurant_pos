"""Saving imported records.

Every module has one function `_<module>(ctx, rec)` that validates a record, and then saves it unless `ctx.dry` is set. The check
on the Import screen and the import itself therefore run the same rules. In a dry run nothing is written: records that would be
created are only remembered, so a later sheet can refer to them.

Each record is saved on its own: a failing one is rolled back and reported, the others go in.
"""

from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, getdate, now_datetime, nowdate, strip_html

from restaurant_pos.api import STAFF_TYPES, _leaf, _outlet
from restaurant_pos.backoffice import create_item, ensure_uom, unique_item_code
from restaurant_pos.importer.core import build_records, fold, missing_columns, phone_key, unit_factor, unit_name
from restaurant_pos.importer.schema import ALL_BRANCHES, BY_KEY

NEW, UPDATED, SKIPPED = "new", "updated", "skipped"
OLD_MENU = "Old menu"
STOCK_CHUNK = 90  # ERPNext submits a Stock Reconciliation of more than 100 rows in the background
MAX_WARNINGS = 100


class Problem(Exception):
	"""Why a record cannot be imported, in words for the user."""


class Names:
	"""Existing records by name, without case. Remembers what was added so a failed record can be undone."""

	def __init__(self, ctx, pairs):
		self.ctx = ctx
		self.d = {}
		for k, v in pairs:
			self.d.setdefault(k, v)

	def get(self, key):
		return self.d.get(key)

	def put(self, key, value):
		self.ctx.journal.append((self.d, key, self.d.get(key)))
		self.d[key] = value


class Context:
	def __init__(self, outlet, staff, dry, update):
		self.outlet, self.staff, self.dry, self.update = outlet, staff, dry, update
		self.o = _outlet(outlet)
		self.company = self.o.company
		self.journal = []  # undo list of the lookups, per record
		self.notes = []  # warnings of the current record
		self._maps = {}

	# ----------------------------------------------------------------------- lookups
	def names(self, key):
		if key not in self._maps:
			self._maps[key] = Names(self, list(getattr(self, "_load_" + key)()))
		return self._maps[key]

	def undo(self):
		for d, key, old in reversed(self.journal):
			if old is None:
				d.pop(key, None)
			else:
				d[key] = old
		self.journal.clear()

	def note(self, msg):
		self.notes.append(msg)

	def _simple(self, doctype, **filters):
		return ((fold(n), n) for n in frappe.get_all(doctype, filters=filters, pluck="name"))

	def _load_branches(self):
		return ((fold(r.name), r) for r in frappe.get_all("RPOS Outlet", fields=["name", "company", "warehouse"]))

	def _load_stations(self):
		return self._simple("RPOS Kitchen Station")

	def _load_categories(self):
		return self._simple("RPOS Menu Category")

	def _load_modifier_groups(self):
		return self._simple("RPOS Modifier Group")

	def _load_reasons(self):
		return self._simple("RPOS Discount Reason")

	def _load_uoms(self):
		return self._simple("UOM")

	def _load_supplier_groups(self):
		return self._simple("Supplier Group", is_group=0)

	def _load_payment_modes(self):
		return self._simple("Mode of Payment", enabled=1)

	def _load_suppliers(self):
		rows = frappe.get_all("Supplier", fields=["name", "supplier_name"])
		return [(fold(r.supplier_name), r.name) for r in rows] + [(fold(r.name), r.name) for r in rows]

	def _load_customers(self):
		return ((fold(r.customer_name), r) for r in self._customer_rows())

	def _load_mobiles(self):
		return ((phone_key(r.mobile_no), r) for r in self._customer_rows() if phone_key(r.mobile_no))

	def _customer_rows(self):
		if not hasattr(self, "_customers"):
			self._customers = frappe.get_all("Customer", fields=["name", "customer_name", "mobile_no"], order_by="creation asc")
		return self._customers

	def _load_dish_codes(self):
		return ((fold(r.item), r) for r in self._dish_rows())

	def _load_dish_names(self):
		by = {}
		for r in self._dish_rows():
			by.setdefault(fold(r.item_name), []).append(r)
		return by.items()

	def _dish_rows(self):
		if not hasattr(self, "_dishes"):
			self._dishes = frappe.get_all("RPOS Menu Item", fields=["name", "item", "item_name", "outlet", "category", "disabled"])
		return self._dishes

	def _load_material_codes(self):
		return ((fold(r.item), r) for r in self._material_rows())

	def _load_material_names(self):
		by = {}
		for r in self._material_rows():
			by.setdefault(fold(r.item_name), []).append(r)
		return by.items()

	def _material_rows(self):
		if not hasattr(self, "_materials"):
			self._materials = frappe.get_all("RPOS Raw Material", fields=["name", "item", "item_name", "uom", "last_rate", "disabled"])
		return self._materials

	def _load_floors(self):
		return (((r.outlet, fold(r.floor_name)), r.name) for r in frappe.get_all("RPOS Floor", fields=["name", "outlet", "floor_name"]))

	def _load_tables(self):
		return (((r.outlet, fold(r.table_name)), r) for r in frappe.get_all(
			"RPOS Table", filters={"disabled": 0}, fields=["name", "outlet", "table_name", "floor"]))

	def _staff_rows(self):
		if not hasattr(self, "_staff_list"):
			self._staff_list = frappe.get_all("RPOS Staff", fields=["name", "staff_name", "outlet", "user", "role_type", "enabled"])
		return self._staff_list

	def _load_staff_names(self):
		return (((r.outlet or "", fold(r.staff_name)), r) for r in self._staff_rows())

	def _load_staff_users(self):
		return ((fold(r.user), r) for r in self._staff_rows() if r.user)

	def _load_recipes(self):
		return ((i, i) for i in frappe.get_all("BOM", filters={"is_default": 1, "is_active": 1, "docstatus": 1}, pluck="item"))

	def _load_whole_uoms(self):
		return self._simple("UOM", must_be_whole_number=1)

	def _load_stock_moves(self):
		"""(item, warehouse) pairs that already have stock movements."""
		whs = {b.warehouse for b in self.names("branches").d.values() if b.warehouse} or {""}
		return (((i, w), 1) for i, w in frappe.db.sql(
			"select distinct item_code, warehouse from `tabStock Ledger Entry` where is_cancelled=0 and warehouse in %s", (tuple(whs),)))

	def _load_past_bills(self):
		return (((r.outlet, fold(r.legacy_no)), r.name) for r in frappe.get_all(
			"RPOS Bill", filters={"legacy_no": ["is", "set"]}, fields=["name", "outlet", "legacy_no"]))

	def _load_past_purchases(self):
		return (((r.outlet, r.supplier, fold(r.legacy_no)), r.name) for r in frappe.get_all(
			"RPOS Purchase", filters={"legacy_no": ["is", "set"]}, fields=["name", "outlet", "supplier", "legacy_no"]))

	# ----------------------------------------------------------------------- resolving what a cell refers to
	def branch(self, v):
		if not v:
			return self.names("branches").get(fold(self.outlet))
		b = self.names("branches").get(fold(v))
		if not b:
			raise Problem(_('Branch "{0}" does not exist').format(v))
		return b

	def outlet_doc(self, branch):
		"""RPOS Outlet of a branch. In a dry run a branch from the same file does not exist yet: the current one stands in."""
		return self.o if branch.get("planned") else _outlet(branch.name)

	def ref(self, key, v, label, create):
		"""Name of an existing record, or of a new one made with `create(name)`."""
		if not v:
			return None
		m = self.names(key)
		hit = m.get(fold(v))
		if hit:
			return hit
		self.note(_('{0} "{1}" does not exist yet and will be created').format(label, v))
		name = v if self.dry else create(v)
		m.put(fold(v), name)
		return name

	def station(self, v):
		return self.ref("stations", v, _("Kitchen station"), lambda n: _insert("RPOS Kitchen Station", station_name=n, station_type="Kitchen"))

	def category(self, v):
		return self.ref("categories", v, _("Category"), lambda n: _insert("RPOS Menu Category", category_name=n))

	def supplier(self, v):
		return self.ref("suppliers", v, _("Supplier"), lambda n: _save_supplier({"supplier_name": n}))

	def uom(self, v):
		return self.ref("uoms", unit_name(v), _("Unit"), ensure_uom)

	def floor(self, branch, v):
		if not v:
			return None
		m, key = self.names("floors"), (branch.name, fold(v))
		if not m.get(key):
			self.note(_('Floor "{0}" does not exist yet and will be created').format(v))
			m.put(key, v if self.dry else _insert("RPOS Floor", floor_name=v, outlet=branch.name))
		return m.get(key)

	def customer(self, v, company=False):
		"""Customer by name or mobile; a new name creates one."""
		hit = self.names("customers").get(fold(v)) or (self.names("mobiles").get(phone_key(v)) if len(phone_key(v)) >= 7 else None)
		if hit:
			return hit.name
		self.note(_('Customer "{0}" does not exist yet and will be created').format(v))
		row = frappe._dict(name=v if self.dry else _new_customer(v, "Company" if company else "Individual"), customer_name=v)
		self.names("customers").put(fold(v), row)
		return row.name

	def dish(self, v, branch):
		"""Dish by code, or by name among the dishes the branch sells."""
		hit = self.names("dish_codes").get(fold(v))
		if hit:
			return hit
		rows = [r for r in self.names("dish_names").get(fold(v)) or [] if not r.outlet or r.outlet == branch.name]
		if len(rows) > 1:
			active = [r for r in rows if not cint(r.disabled)]
			rows = active if len(active) == 1 else rows
		if len(rows) > 1:
			raise Problem(_('{0} dishes are named "{1}". Use the item code: {2}').format(len(rows), v, ", ".join(r.item for r in rows[:5])))
		return rows[0] if rows else None

	def add_dish(self, row):
		self.names("dish_codes").put(fold(row.item), row)
		k = fold(row.item_name)
		self.names("dish_names").put(k, [*(self.names("dish_names").get(k) or []), row])

	def material(self, v):
		hit = self.names("material_codes").get(fold(v))
		if not hit:
			rows = self.names("material_names").get(fold(v)) or []
			if len(rows) > 1:
				raise Problem(_('{0} raw materials are named "{1}". Use the code: {2}').format(len(rows), v, ", ".join(r.item for r in rows[:5])))
			hit = rows[0] if rows else None
		if not hit:
			raise Problem(_('Raw material "{0}" does not exist. Import it under Raw materials first').format(v))
		return hit

	def add_material(self, row):
		self.names("material_codes").put(fold(row.item), row)
		k = fold(row.item_name)
		self.names("material_names").put(k, [*(self.names("material_names").get(k) or []), row])


# --------------------------------------------------------------------------- small helpers
def _insert(doctype, **values):
	return frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True).name


def _pick(rec, **fields):
	"""{document field: value} of the filled-in cells only, so an empty cell never wipes what is saved."""
	return {field: rec[key] for field, key in fields.items() if key in rec}


def _upsert(ctx, doctype, name, values, new_values=None):
	"""Create or update one document and return (result, name)."""
	if name and not ctx.update:
		return SKIPPED, name
	if ctx.dry:
		return (UPDATED if name else NEW), name
	if name:
		doc = frappe.get_doc(doctype, name)
		doc.update(values)
	else:
		doc = frappe.get_doc({"doctype": doctype, **(new_values or {}), **values})
	doc.save(ignore_permissions=True)
	return (UPDATED if name else NEW), doc.name


def _save_supplier(data):
	from restaurant_pos.purchasing import save_supplier

	return save_supplier(data)


def _new_customer(name, customer_type="Individual", mobile=None, email=None, tax_id=None):
	return _insert("Customer", customer_name=name, customer_type=customer_type, mobile_no=mobile, email_id=email, tax_id=tax_id,
				   customer_group=_leaf("Customer Group", frappe.db.get_single_value("Selling Settings", "customer_group")),
				   territory=_leaf("Territory", frappe.db.get_single_value("Selling Settings", "territory")))


def _existing_item(code, stock):
	"""An ERPNext Item with this code may already exist (another app, an earlier setup): use it only when it fits."""
	it = frappe.db.get_value("Item", code, ["name", "item_name", "disabled", "is_stock_item", "is_sales_item", "has_variants", "stock_uom"], as_dict=True)
	if not it:
		return None
	if cint(it.disabled) or cint(it.has_variants) or (stock and not cint(it.is_stock_item)) or (not stock and not cint(it.is_sales_item)):
		raise Problem(_('Code "{0}" is already used by another item ({1}). Use a different code').format(code, it.item_name))
	return it


# --------------------------------------------------------------------------- organisation
def _branches(ctx, rec):
	from restaurant_pos.backoffice import save_branch

	h = rec["head"]
	b = ctx.names("branches").get(fold(h["branch_name"]))
	if b and not ctx.update:
		return SKIPPED
	company = h.get("company") or (b.company if b else ctx.company)
	if not frappe.db.exists("Company", company):
		raise Problem(_('Company "{0}" does not exist').format(company))
	if b and h.get("company") and fold(company) != fold(b.company):
		raise Problem(_("This branch belongs to {0}; the company cannot be changed").format(b.company))
	data = _pick(h, outlet_name_ar="name_ar", address="address", phone="phone", vat_number="vat_number", cr_number="cr_number")
	if b:
		if not ctx.dry:
			save_branch({"name": b.name, **data})
		return UPDATED
	wh = None
	if h.get("warehouse"):
		found = frappe.get_all("Warehouse", filters={"company": company, "is_group": 0}, or_filters={"name": h["warehouse"], "warehouse_name": h["warehouse"]}, pluck="name", limit=1)
		wh = found[0] if found else None
		if not wh:
			ctx.note(_('Warehouse "{0}" does not exist yet and will be created').format(h["warehouse"]))
	else:
		ctx.note(_("{0} has no warehouse of its own: it will share the stock of the company's main warehouse").format(h["branch_name"]))
	if ctx.dry:
		ctx.names("branches").put(fold(h["branch_name"]), frappe._dict(name=h["branch_name"], company=company, planned=True,
																			   warehouse=wh or h.get("warehouse") or ctx.o.warehouse))
		return NEW
	name = save_branch({"outlet_name": h["branch_name"], "company": company, **data})
	if h.get("warehouse"):
		if not wh:
			parent = frappe.db.get_value("Warehouse", {"company": company, "is_group": 1}, "name", order_by="lft asc")
			wh = _insert("Warehouse", warehouse_name=h["warehouse"], company=company, parent_warehouse=parent)
		doc = frappe.get_doc("RPOS Outlet", name)
		doc.warehouse = wh
		doc.save(ignore_permissions=True)
	ctx.names("branches").put(fold(name), frappe.db.get_value("RPOS Outlet", name, ["name", "company", "warehouse"], as_dict=True))
	ctx.touched.add(name)
	return NEW


def _staff(ctx, rec):
	from restaurant_pos.api import save_staff

	h = rec["head"]
	branch = ctx.branch(h.get("branch"))
	email = h.get("email")
	cur = ctx.names("staff_users").get(fold(email)) if email else None
	if not cur:
		same = ctx.names("staff_names").get((branch.name, fold(h["staff_name"])))
		if same and not (email and same.user):  # same name with another login = another person
			cur = same
	if cur and not ctx.update:
		return SKIPPED
	role = h["role_type"]
	enabled = h.get("active", cint(cur.enabled) if cur else 1)
	if cur and cur.name == ctx.staff and (role != cur.role_type or not enabled):
		raise Problem(_("You cannot change or remove your own access"))
	password = h.get("password")
	if password and len(password) < 6:
		raise Problem(_("First Password must be at least 6 characters"))
	home = branch if h.get("branch") or not cur or not cur.outlet else frappe._dict(name=cur.outlet)
	floors = []
	for f in h.get("floors") or []:
		fl = ctx.names("floors").get((home.name, fold(f)))
		if not fl:
			raise Problem(_('Floor "{0}" does not exist in {1}').format(f, home.name))
		floors.append(fl)
	has_user = bool(email and frappe.db.exists("User", email))
	if email and not has_user and not password:
		ctx.note(_("Logins without a first password: the person uses \"Forgot password\", or an Admin sets one in Users"))
	row = frappe._dict(name=cur.name if cur else h["staff_name"], staff_name=h["staff_name"], outlet=home.name,
					   user=(cur.user if cur else None) or email, role_type=role, enabled=enabled)
	if not ctx.dry:
		pay = {k: h[k] for k in ("job_title", "monthly_wage", "gosi_wage", "is_saudi", "qiwa_documented") if k in h}
		if row.user:
			frappe.flags.in_import = True  # Frappe stops after 60 new users per hour otherwise
			try:
				# a new login always needs a password: an unguessable one until the person or an Admin sets it
				new_password = None if has_user or (cur and cur.user) else password or frappe.generate_hash(length=32)
				row.name = save_staff(None, staff_name=h["staff_name"], role_type=role, email=email, password=new_password,
									  name=cur.name if cur else None, enabled=enabled, outlet=home.name, **pay)
			finally:
				frappe.flags.in_import = False
		else:
			doc = frappe.get_doc("RPOS Staff", cur.name) if cur else frappe.new_doc("RPOS Staff")
			doc.update({"staff_name": h["staff_name"], "role_type": role, "enabled": enabled, "outlet": home.name, **pay})
			if not doc.is_saudi:
				doc.qiwa_documented = 0
			doc.save(ignore_permissions=True)
			row.name = doc.name
		if "floors" in h:
			frappe.db.set_value("RPOS Staff", row.name, "floors", "\n".join(floors) if role in STAFF_TYPES else None)
			frappe.clear_document_cache("RPOS Staff", row.name)
	ctx.names("staff_names").put((home.name, fold(h["staff_name"])), row)
	if row.user:
		ctx.names("staff_users").put(fold(row.user), row)
	return UPDATED if cur else NEW


# --------------------------------------------------------------------------- menu
def _stations(ctx, rec):
	h = rec["head"]
	m, key = ctx.names("stations"), fold(h["station_name"])
	res, name = _upsert(ctx, "RPOS Kitchen Station", m.get(key), _pick(h, station_type="station_type", color="color"),
						{"station_name": h["station_name"], "station_type": "Kitchen"})
	m.put(key, name or h["station_name"])
	return res


def _categories(ctx, rec):
	h = rec["head"]
	m, key = ctx.names("categories"), fold(h["category_name"])
	if m.get(key) and not ctx.update:
		return SKIPPED
	vals = _pick(h, category_name_ar="name_ar", sort_order="sort_order", color="color")
	if h.get("station"):
		vals["default_station"] = ctx.station(h["station"])
	res, name = _upsert(ctx, "RPOS Menu Category", m.get(key), vals, {"category_name": h["category_name"]})
	m.put(key, name or h["category_name"])
	return res


def _modifiers(ctx, rec):
	h = rec["head"]
	m, key = ctx.names("modifier_groups"), fold(h["group_name"])
	cur = m.get(key)
	options, seen = [], set()
	for ln in rec["lines"]:
		if fold(ln["option_name"]) in seen:
			raise Problem(_('Option "{0}" is listed twice').format(ln["option_name"]))
		seen.add(fold(ln["option_name"]))
		options.append({"modifier_name": ln["option_name"], "price": flt(ln.get("price"))})
	vals = _pick(h, min_select="min_select", max_select="max_select")
	old = frappe.db.get_value("RPOS Modifier Group", cur, ["min_select", "max_select"], as_dict=True) if cur else None
	lo, hi = (cint(vals.get(k, old.get(k) if old else 0)) for k in ("min_select", "max_select"))
	if hi and lo > hi:
		raise Problem(_("Minimum choices cannot be more than maximum choices"))
	if lo > len(options):
		raise Problem(_("The guest must choose {0}, but there are only {1} options").format(lo, len(options)))
	res, name = _upsert(ctx, "RPOS Modifier Group", cur, {**vals, "modifiers": options}, {"group_name": h["group_name"]})
	m.put(key, name or h["group_name"])
	return res


def _find_dish(ctx, h, outlet):
	"""Existing dish a line of the Dishes sheet stands for."""
	code, name = h.get("item_code"), h["dish_name"]
	if code:
		hit = ctx.names("dish_codes").get(fold(code))
		if hit and hit.outlet and outlet and hit.outlet != outlet:
			raise Problem(_('Item code "{0}" belongs to the branch {1}. Use another code, or write All in the column Branch to sell that dish everywhere')
						  .format(code, hit.outlet))
		if not hit and ctx.dish(name, frappe._dict(name=outlet or ctx.outlet)):
			ctx.note(_('"{0}" is already on the menu with another code and will be there twice').format(name))
		return hit
	return ctx.dish(name, frappe._dict(name=outlet or ctx.outlet))


def _dishes(ctx, rec):
	h = rec["head"]
	everywhere = fold(h.get("branch")) == fold(ALL_BRANCHES)
	outlet = None if everywhere else ctx.branch(h.get("branch")).name
	cur = _find_dish(ctx, h, outlet)
	if cur and not ctx.update:
		return SKIPPED
	code = h.get("item_code")
	if not cur and code:
		if ctx.names("material_codes").get(fold(code)):
			raise Problem(_('Code "{0}" is already used by a raw material').format(code))
		it = _existing_item(code, stock=False)
		code = it.name if it else code
	image = h.get("image")
	if image and not image.startswith(("https://", "http://", "/files/", "/assets/")):
		raise Problem(_("Photo Link must start with https://"))
	groups = []
	for g in h.get("modifier_groups") or []:
		hit = ctx.names("modifier_groups").get(fold(g))
		if not hit:
			raise Problem(_('Modifier group "{0}" does not exist. Import it under Modifiers first').format(g))
		if hit not in groups:
			groups.append(hit)
	vals = _pick(h, item_name="dish_name", item_name_ar="name_ar", rate="price", course="course", food_type="food_type", calories="calories",
				 prep_time="prep_time", description="description", is_signature="is_signature", available="available", disabled="hidden", image="image")
	vals["category"] = ctx.category(h["category"])
	if h.get("station"):
		vals["station"] = ctx.station(h["station"])
	if "modifier_groups" in h:
		vals["modifier_groups"] = [{"modifier_group": g} for g in groups]
	if not cur or h.get("branch"):
		vals["outlet"] = outlet
	name = cur.name if cur else None
	new = {}
	if not cur and not ctx.dry:
		code = code or unique_item_code("MENU", h["dish_name"])
		new = {"item": create_item(code, h["dish_name"], "Menu"), "food_type": "None", "available": 1}
	res, name = _upsert(ctx, "RPOS Menu Item", name, vals, new)
	if image and not ctx.dry:
		frappe.db.set_value("Item", cur.item if cur else new["item"], "image", image)
	if cur:
		cur.update(item_name=h["dish_name"], outlet=vals.get("outlet", cur.outlet), category=vals["category"])
		k = fold(h["dish_name"])
		rows = ctx.names("dish_names").get(k) or []
		if cur not in rows:
			ctx.names("dish_names").put(k, [*rows, cur])
	else:
		item = new.get("item") or code or f"~{h['dish_name']}"
		ctx.add_dish(frappe._dict(name=name or item, item=item, item_name=h["dish_name"], outlet=outlet, category=vals["category"],
								  disabled=h.get("hidden", 0), planned=ctx.dry))
	return res


def _need_dish(ctx, h):
	d = ctx.dish(h["dish"], ctx.branch(h.get("branch")))
	if not d:
		raise Problem(_('Dish "{0}" is not on the menu of this branch. Import it under Dishes first').format(h["dish"]))
	return d


def _portions(ctx, rec):
	d = _need_dish(ctx, rec["head"])
	rows, seen = [], set()
	for ln in rec["lines"]:
		if fold(ln["portion_name"]) in seen:
			raise Problem(_('Portion "{0}" is listed twice').format(ln["portion_name"]))
		seen.add(fold(ln["portion_name"]))
		rows.append({"variant_name": ln["portion_name"], "rate": ln["price"]})
	had = not d.get("planned") and frappe.db.exists("RPOS Menu Item Variant", {"parent": d.name, "parenttype": "RPOS Menu Item"})
	if had and not ctx.update:
		return SKIPPED
	if not ctx.dry:
		doc = frappe.get_doc("RPOS Menu Item", d.name)
		doc.set("variants", rows)
		doc.save(ignore_permissions=True)
	return UPDATED if had else NEW


def _recipes(ctx, rec):
	from restaurant_pos.recipes import _qty_precision, save_recipe

	d = _need_dish(ctx, rec["head"])
	had = ctx.names("recipes").get(d.item)
	if had and not ctx.update:
		return SKIPPED
	prec = _qty_precision()
	total = {}
	for ln in rec["lines"]:
		m = ctx.material(ln["material"])
		if cint(m.disabled):
			raise Problem(_('Raw material "{0}" is disabled').format(m.item_name))
		unit = ln.get("uom")
		factor = unit_factor(unit, m.uom) if unit else 1
		if factor is None:
			raise Problem(_("{0} is counted in {1}; {2} cannot be converted to it").format(m.item_name, m.uom, unit))
		if ln["qty"] <= 0:
			raise Problem(_("{0}: the quantity must be more than 0").format(m.item_name))
		total.setdefault(m.item, [m, 0])[1] += ln["qty"] * factor
	for m, qty in total.values():
		if flt(qty, prec) <= 0:
			raise Problem(_("{0}: {1} {2} per plate is too small to record").format(m.item_name, qty, m.uom))
		if ctx.names("whole_uoms").get(fold(m.uom)) and flt(qty, prec) != int(flt(qty, prec)):
			raise Problem(_("{0} is counted in whole {1}: enter a whole number per plate").format(m.item_name, m.uom))
	if not ctx.dry:
		save_recipe(d.item, [{"item": code, "qty": qty} for code, (_m, qty) in total.items()], _outlet(d.outlet or ctx.outlet).company)
	ctx.names("recipes").put(d.item, d.item)
	return UPDATED if had else NEW


# --------------------------------------------------------------------------- purchasing
def _suppliers(ctx, rec):
	h = rec["head"]
	m, key = ctx.names("suppliers"), fold(h["supplier_name"])
	cur = m.get(key)
	if cur and not ctx.update:
		return SKIPPED
	group = ctx.ref("supplier_groups", h.get("supplier_group"), _("Supplier group"), lambda n: _insert(
		"Supplier Group", supplier_group_name=n, parent_supplier_group=frappe.db.get_value("Supplier Group", {"is_group": 1}, "name", order_by="lft asc")))
	name = cur
	if not ctx.dry:
		# save_supplier writes every field, so start from what is saved
		old = frappe.db.get_value("Supplier", cur, ["supplier_group", "mobile_no", "email_id", "tax_id"], as_dict=True) if cur else {}
		data = {**old, **_pick(h, mobile_no="mobile", email_id="email", tax_id="vat_number"), "supplier_name": h["supplier_name"]}
		if group:
			data["supplier_group"] = group
		name = _save_supplier({**data, "name": cur})
	m.put(key, name or h["supplier_name"])
	return UPDATED if cur else NEW


def _materials(ctx, rec):
	h = rec["head"]
	code, label = h.get("item_code"), h["material_name"]
	if code:
		cur = ctx.names("material_codes").get(fold(code))
		if not cur and ctx.names("material_names").get(fold(label)):
			ctx.note(_('"{0}" already exists with another code and will be there twice').format(label))
	else:
		rows = ctx.names("material_names").get(fold(label)) or []
		if len(rows) > 1:
			raise Problem(_('{0} raw materials are named "{1}". Use the code: {2}').format(len(rows), label, ", ".join(r.item for r in rows[:5])))
		cur = rows[0] if rows else None
	if cur and not ctx.update:
		return SKIPPED
	uom = ctx.uom(h["uom"])
	item = None
	if cur:
		if fold(cur.uom) != fold(uom):
			raise Problem(_("{0} is counted in {1}; the unit cannot be changed").format(cur.item_name, cur.uom))
	elif code:
		if ctx.names("dish_codes").get(fold(code)):
			raise Problem(_('Code "{0}" is already used by a dish').format(code))
		item = _existing_item(code, stock=True)
		if item and fold(item.stock_uom) != fold(uom):
			raise Problem(_("{0} is counted in {1}; the unit cannot be changed").format(item.item_name, item.stock_uom))
		code = item.name if item else code
	vals = _pick(h, item_name="material_name", item_name_ar="name_ar", category="category", last_rate="last_rate", par_level="par_level")
	if h.get("supplier"):
		vals["default_supplier"] = ctx.supplier(h["supplier"])
	new = {}
	if not cur and not ctx.dry:
		new = {"item": create_item(code or unique_item_code("RM", label), label, "Raw Material", stock_uom=uom, is_stock=1), "uom": uom}
	res, name = _upsert(ctx, "RPOS Raw Material", cur.name if cur else None, vals, new)
	if cur:
		cur.update(item_name=label, last_rate=h.get("last_rate", cur.last_rate))
		rows = ctx.names("material_names").get(fold(label)) or []
		if cur not in rows:
			ctx.names("material_names").put(fold(label), [*rows, cur])
	else:
		c = new.get("item") or code or f"~{label}"
		ctx.add_material(frappe._dict(name=name or c, item=c, item_name=label, uom=uom, last_rate=h.get("last_rate"), disabled=0))
	return res


def _opening_stock(ctx, rec):
	"""Checks one count. Saving happens in _post_opening_stock, many materials per document."""
	h = rec["head"]
	branch = ctx.branch(h.get("branch"))
	if not branch.warehouse:
		raise Problem(_("{0} has no warehouse").format(branch.name))
	m = ctx.material(h["material"])
	if cint(m.disabled):
		raise Problem(_('Raw material "{0}" is disabled').format(m.item_name))
	if h["qty"] == 0:
		return SKIPPED
	if ctx.names("stock_moves").get((m.item, branch.warehouse)):
		ctx.note(_("Materials that already have stock movements in their warehouse are skipped"))
		return SKIPPED
	if ctx.names("whole_uoms").get(fold(m.uom)) and h["qty"] != int(h["qty"]):
		raise Problem(_("{0} is counted in whole {1}").format(m.item_name, m.uom))
	rate = flt(h.get("rate")) or flt(m.last_rate)
	if rate <= 0:
		raise Problem(_("{0} has no purchase price: enter the cost per unit").format(m.item_name))
	day = h.get("date") or getdate(nowdate())
	if day > getdate(nowdate()):
		raise Problem(_("Count Date is in the future"))
	if not _opening_account(branch.company):
		raise Problem(_("{0} has no account of type Temporary (Temporary Opening). Ask your accountant to add it").format(branch.company))
	ctx.names("stock_moves").put((m.item, branch.warehouse), 1)
	if not ctx.dry:
		ctx.stock.setdefault((branch.company, branch.warehouse, day), []).append((rec, m.item, h["qty"], rate))
	return NEW


def _opening_account(company):
	return frappe.db.get_value("Account", {"company": company, "account_type": "Temporary", "is_group": 0}, "name")


def _post_opening_stock(ctx):
	"""Posts the collected counts; yields (records, error or None) per document."""
	for (company, warehouse, day), rows in ctx.stock.items():
		for i in range(0, len(rows), STOCK_CHUNK):
			part = rows[i:i + STOCK_CHUNK]

			def post(part=part, company=company, warehouse=warehouse, day=day):
				sr = frappe.new_doc("Stock Reconciliation")
				sr.company = company
				sr.purpose = "Opening Stock"
				sr.expense_account = _opening_account(company)
				sr.set_posting_time = 1
				sr.posting_date = day
				sr.posting_time = "00:00:01" if day < getdate(nowdate()) else now_datetime().strftime("%H:%M:%S")
				for _rec, item, qty, rate in part:
					sr.append("items", {"item_code": item, "warehouse": warehouse, "qty": qty, "valuation_rate": rate})
				sr.insert(ignore_permissions=True)
				sr.submit()

			yield [r[0] for r in part], _guarded(ctx, post)[1]
	ctx.stock.clear()


# --------------------------------------------------------------------------- floor & service
def _floors(ctx, rec):
	h = rec["head"]
	branch = ctx.branch(h.get("branch"))
	m, key = ctx.names("floors"), (branch.name, fold(h["floor_name"]))
	res, name = _upsert(ctx, "RPOS Floor", m.get(key), _pick(h, floor_name_ar="name_ar", section="section", sort_order="sort_order"),
						{"floor_name": h["floor_name"], "outlet": branch.name})
	m.put(key, name or h["floor_name"])
	ctx.touched.add(branch.name)
	return res


def _tables(ctx, rec):
	h = rec["head"]
	branch = ctx.branch(h.get("branch"))
	m, key = ctx.names("tables"), (branch.name, fold(h["table_name"]))
	cur = m.get(key)
	if cur and not ctx.update:
		return SKIPPED
	vals = {"floor": ctx.floor(branch, h["floor"]), **_pick(h, capacity="capacity", shape="shape", zone="zone")}
	new = {}
	if not cur:
		# no position: the floor plan places such tables in a tidy grid
		wide = h.get("shape") in ("Rectangle", "Booth", "Majlis")
		new = {"table_name": h["table_name"], "outlet": branch.name, "capacity": 4, "shape": "Square", "width": 150 if wide else 100, "height": 100,
			   "sort_order": rec["rows"][0]}
	res, name = _upsert(ctx, "RPOS Table", cur.name if cur else None, vals, new)
	m.put(key, frappe._dict(name=name or h["table_name"], outlet=branch.name, table_name=h["table_name"], floor=vals["floor"]))
	ctx.touched.add(branch.name)
	return res


def _reasons(ctx, rec):
	m, key = ctx.names("reasons"), fold(rec["head"]["reason"])
	if m.get(key):
		return SKIPPED
	if not ctx.dry:
		_insert("RPOS Discount Reason", reason=rec["head"]["reason"])
	m.put(key, rec["head"]["reason"])
	return NEW


def _platforms(ctx, rec):
	h = rec["head"]
	branch = ctx.branch(h.get("branch"))
	known = ctx.names("customers").get(fold(h["platform"]))
	doc = None if branch.get("planned") else frappe.get_doc("RPOS Outlet", branch.name)
	row = next((p for p in doc.delivery_platforms if known and p.customer == known.name), None) if doc else None
	if row and not ctx.update:
		return SKIPPED
	customer = ctx.customer(h["platform"], company=True)
	vals = _pick(h, commission_percent="commission", promo_percent="promo", cost_per_order="cost_per_order")
	if not ctx.dry:
		if row:
			row.update(vals)
		else:
			doc.append("delivery_platforms", {"customer": customer, **vals})
		doc.save(ignore_permissions=True)
	return UPDATED if row else NEW


# --------------------------------------------------------------------------- guests
def _customers(ctx, rec):
	h = rec["head"]
	mobile, label = h.get("mobile"), h["customer_name"]
	if mobile:
		cur = ctx.names("mobiles").get(phone_key(mobile))
		same = None if cur else ctx.names("customers").get(fold(label))
		if same and not same.mobile_no:
			cur = same  # known by name only: this line adds the number
	else:
		cur = ctx.names("customers").get(fold(label))
	if cur and not ctx.update:
		return SKIPPED
	extra = _pick(h, customer_type="customer_type", tax_id="vat_number", email_id="email")
	name = cur.name if cur else label
	if not ctx.dry:
		if cur:
			doc = frappe.get_doc("Customer", cur.name)
			doc.update(extra)
			if mobile and not cur.mobile_no:
				doc.mobile_no = mobile
			from restaurant_pos.erp_sync import set_contact

			set_contact(doc, "customer_primary_contact", doc.mobile_no, doc.email_id)
			doc.save(ignore_permissions=True)
		else:
			name = _new_customer(label, h.get("customer_type", "Individual"), mobile, h.get("email"), h.get("vat_number"))
	row = frappe._dict(name=name, customer_name=cur.customer_name if cur else label, mobile_no=(cur.mobile_no if cur else None) or mobile)
	if not ctx.names("customers").get(fold(label)) or (cur and cur is ctx.names("customers").get(fold(label))):
		ctx.names("customers").put(fold(label), row)
	if mobile:
		ctx.names("mobiles").put(phone_key(mobile), row)
	return UPDATED if cur else NEW


def _reservations(ctx, rec):
	from restaurant_pos.eatapp.log import enabled, restaurant_for_outlet

	h = rec["head"]
	branch = ctx.branch(h.get("branch"))
	if enabled() and restaurant_for_outlet(branch.name):
		raise Problem(_("{0} is connected to Eat App. Import bookings there; they then appear here").format(branch.name))
	start = get_datetime(f"{h['date']} {h['time']}")
	tables = []
	for t in h.get("tables") or []:
		hit = ctx.names("tables").get((branch.name, fold(t)))
		if not hit:
			raise Problem(_('Table "{0}" does not exist in {1}').format(t, branch.name))
		tables.append(hit.name)
	cur = next((r.name for r in frappe.get_all("RPOS Reservation", filters={"outlet": branch.name, "start_time": start}, fields=["name", "guest_name"])
				if fold(r.guest_name) == fold(h["guest_name"])), None)
	vals = _pick(h, phone="phone", email="email", party_size="party_size", notes="notes", status="status")
	if tables:
		vals["tables"] = ",".join(tables)
	res, _name = _upsert(ctx, "RPOS Reservation", cur, vals, {
		"outlet": branch.name, "guest_name": h["guest_name"], "start_time": start, "channel": "POS", "sync_state": "Synced",
		"status": "Confirmed" if start >= now_datetime() else "Completed"})
	ctx.touched.add(branch.name)
	return res


# --------------------------------------------------------------------------- history (reports only, nothing is posted)
def _vat_rate(o):
	"""VAT % of the branch: from its sales tax template, whether or not menu prices include it."""
	if not o.get("taxes_and_charges"):
		return 0.0
	return sum(flt(r.rate) for r in frappe.get_all("Sales Taxes and Charges", fields=["rate"], filters={
		"parent": o.taxes_and_charges, "parenttype": "Sales Taxes and Charges Template", "charge_type": "On Net Total"}))


def _payments(ctx, text, total):
	"""'Mada' or 'Cash=50; Mada=52' -> [(mode, amount)], adding up to the bill."""
	out = []
	for part in [p.strip() for p in text.split(";") if p.strip()]:
		label, sep, amount = part.rpartition("=")
		mode = ctx.names("payment_modes").get(fold(label if sep else part))
		if not mode:
			raise Problem(_('Payment method "{0}" does not exist. Use one of: {1}').format(
				label if sep else part, ", ".join(sorted(ctx.names("payment_modes").d.values())[:12])))
		try:
			out.append((mode, round(float(amount.replace(",", "")), 2) if sep else None))
		except ValueError:
			raise Problem(_('"{0}" is not a payment amount').format(amount)) from None
	if len(out) == 1 and out[0][1] is None:
		return [(out[0][0], total)]
	if not out or any(a is None or a <= 0 for _m, a in out):
		raise Problem(_("For a split payment write every amount, for example Cash=50; Mada=52"))
	if abs(sum(a for _m, a in out) - total) > 0.05:
		raise Problem(_("The payments add up to {0}, the bill to {1}").format(round(sum(a for _m, a in out), 2), total))
	return out


def _old_dish(ctx, v, branch, price):
	"""A dish of the old menu that is no longer sold: kept as a hidden dish so reports can name it."""
	ctx.note(_('Dishes that are not on the menu are added as hidden dishes in the category "{0}": {1}').format(OLD_MENU, v))
	if ctx.dry:
		row = frappe._dict(name=f"~{v}", item=f"~{v}", item_name=v, category=OLD_MENU)
	else:
		if not ctx.names("categories").get(fold(OLD_MENU)):
			ctx.names("categories").put(fold(OLD_MENU), _insert("RPOS Menu Category", category_name=OLD_MENU, sort_order=999))
		item = create_item(unique_item_code("OLD", v), v, "Menu")
		name = _insert("RPOS Menu Item", item=item, item_name=v, category=ctx.names("categories").get(fold(OLD_MENU)), rate=price, disabled=1,
					   available=0, food_type="None", outlet=branch.name)
		row = frappe._dict(name=name, item=item, item_name=v, category=ctx.names("categories").get(fold(OLD_MENU)))
	row.update(outlet=branch.name, disabled=1)
	ctx.add_dish(row)
	return row


def _past_staff(ctx, v, branch):
	if not v:
		return None
	hit = ctx.names("staff_names").get((branch.name, fold(v))) or ctx.names("staff_names").get(("", fold(v)))
	if not hit:
		ctx.note(_('"{0}" is not in Users: left out of the bills').format(v))
	return hit.name if hit else None


def _past_bills(ctx, rec):
	h = rec["head"]
	branch = ctx.branch(h.get("branch"))
	key = (branch.name, fold(h["bill_no"]))
	if ctx.names("past_bills").get(key):
		return SKIPPED
	if h["date"] > getdate(nowdate()):
		raise Problem(_("The date is in the future"))
	o = ctx.outlet_doc(branch)
	lines = []
	for ln in rec["lines"]:
		if ln["qty"] <= 0:
			raise Problem(_("{0}: the quantity must be more than 0. Leave returns and cancelled bills out").format(ln["dish"]))
		d = ctx.dish(ln["dish"], branch) or _old_dish(ctx, ln["dish"], branch, ln["price"])
		lines.append({"menu_item": d.name, "item_code": d.item, "item_name": d.item_name, "category": d.category, "qty": ln["qty"], "rate": ln["price"],
					  "amount": flt(ln["qty"] * ln["price"], 2)})
	gross = flt(sum(x["amount"] for x in lines), 2)
	discount, service, tip = (flt(h.get(k), 2) for k in ("discount", "service_charge", "tip"))
	if discount > gross:
		raise Problem(_("The discount is more than the bill"))
	sales = flt(gross - discount, 2)
	total = flt(sales + service + tip, 2)
	if "total" in h and abs(h["total"] - total) > 0.05:
		raise Problem(_("The lines add up to {0}, but Bill Total says {1}").format(total, h["total"]))
	rate = _vat_rate(o)
	vat = flt(h["vat"], 2) if "vat" in h else flt(sales * rate / (100 + rate), 2)
	if vat and vat >= sales:
		raise Problem(_("The VAT is more than the bill"))
	if vat and not rate:
		rate = flt(vat * 100 / (sales - vat), 0)
	discount_net = flt(discount * 100 / (100 + rate), 2)  # bills store it without VAT, like ERPNext's discount on the net total
	pays = _payments(ctx, h["payment"], total) if total else []
	order_type = h.get("order_type") or ("Dine-in" if h.get("table") else "Takeaway")
	table = ctx.names("tables").get((branch.name, fold(h["table"]))) if h.get("table") else None
	customer = ctx.customer(h["customer"], company=order_type == "Delivery") if h.get("customer") else o.customer
	waiter, cashier = (_past_staff(ctx, h.get(k), branch) for k in ("waiter", "cashier"))
	if not ctx.dry:
		paid_at = get_datetime(f"{h['date']} {h.get('time') or '12:00:00'}")
		order = _history_doc({
			"doctype": "RPOS Order", "outlet": o.name, "company": o.company, "order_type": order_type, "table": table.name if table else None,
			"status": "Paid", "waiter": waiter, "guests": h.get("guests") or 1, "customer": customer, "posting_date": h["date"], "net_total": gross,
			"version": 1, "items": [{**x, "kot_status": "Served"} for x in lines]}, paid_at)
		taxes = [{"description": f"VAT {rate:g}% (included)", "rate": rate, "tax_amount": vat}] if vat else []
		taxes += [{"description": label, "rate": 0, "tax_amount": amt} for label, amt in ((_("Service Charge"), service), (_("Tip"), tip)) if amt]
		bill = _history_doc({
			"doctype": "RPOS Bill", "order": order.name, "outlet": o.name, "company": o.company, "customer": customer, "order_type": order_type,
			"table_name": h.get("table") or order_type, "waiter": waiter, "settled_by": cashier, "status": "Paid", "legacy_no": h["bill_no"],
			"posting_date": h["date"], "posting_time": h.get("time") or "12:00:00", "discount_type": "Amount" if discount else None,
			"discount_value": discount_net, "discount_amount": discount_net,
			"net_total": gross, "tip_amount": tip, "tax_amount": flt(vat + service + tip, 2), "grand_total": total, "payable_amount": total,
			"paid_amount": total, "items": [{**x, "order_item": r.name} for x, r in zip(lines, order.items, strict=True)], "taxes": taxes,
			"payments": [{"mode_of_payment": m, "amount": a} for m, a in pays]}, paid_at)
	ctx.names("past_bills").put(key, "~" if ctx.dry else bill.name)
	return NEW


def _past_purchases(ctx, rec):
	h = rec["head"]
	branch = ctx.branch(h.get("branch"))
	known = ctx.names("suppliers").get(fold(h["supplier"]))
	if known and ctx.names("past_purchases").get((branch.name, known, fold(h["invoice_no"]))):
		return SKIPPED
	if h["date"] > getdate(nowdate()):
		raise Problem(_("The date is in the future"))
	o = ctx.outlet_doc(branch)
	items = []
	for ln in rec["lines"]:
		m = ctx.material(ln["material"])
		if ln["qty"] <= 0:
			raise Problem(_("{0}: the quantity must be more than 0").format(m.item_name))
		items.append({"item": m.item, "item_name": m.item_name, "uom": m.uom, "qty": ln["qty"], "received_qty": ln["qty"], "rate": ln["rate"]})
	supplier = ctx.supplier(h["supplier"])
	if not ctx.dry:
		when = datetime.combine(h["date"], datetime.min.time()) + timedelta(hours=12)
		doc = frappe.get_doc({
			"doctype": "RPOS Purchase", "outlet": o.name, "company": o.company, "supplier": supplier, "status": "Received", "legacy_no": h["invoice_no"],
			"order_date": h["date"], "received_on": when, "created_by": ctx.staff, "received_by": ctx.staff,
			"tax_rate": h.get("vat_percent", flt(o.get("purchase_tax_rate"))), "items": items,
			"stock_note": _("Imported from the previous system (no stock posted)")}).insert(ignore_permissions=True)
		_backdate(doc, when)
	ctx.names("past_purchases").put((branch.name, supplier, fold(h["invoice_no"])), h["invoice_no"])
	return NEW


def _history_doc(values, when):
	doc = frappe.get_doc(values)
	doc.flags.ignore_links = True  # every link was looked up above; checking again doubles the time of a long history
	doc.insert(ignore_permissions=True)
	_backdate(doc, when)
	return doc


def _backdate(doc, when):
	"""Reports by hour and by day also read the creation time."""
	frappe.db.sql(f"update `tab{doc.doctype}` set creation=%s, modified=%s where name=%s", (when, when, doc.name))


# --------------------------------------------------------------------------- running
HANDLERS = {
	"branches": _branches, "stations": _stations, "categories": _categories, "modifiers": _modifiers, "dishes": _dishes, "portions": _portions,
	"suppliers": _suppliers, "materials": _materials, "recipes": _recipes, "opening_stock": _opening_stock, "floors": _floors, "tables": _tables,
	"staff": _staff, "customers": _customers, "platforms": _platforms, "reasons": _reasons, "reservations": _reservations,
	"past_bills": _past_bills, "past_purchases": _past_purchases,
}


def _guarded(ctx, fn):
	"""(result, error). Whatever a failing record had already written or remembered is undone; a good one is kept for good."""
	ctx.journal.clear()
	if not ctx.dry:
		frappe.db.savepoint("rpos_import")
	try:
		res = fn()
		if not ctx.dry and not frappe.flags.in_test:
			frappe.db.commit()
		return res, None
	except Problem as e:
		error = str(e)
	except Exception as e:
		error = strip_html(str(e))[:300] or type(e).__name__
		if not isinstance(e, frappe.ValidationError):
			frappe.log_error(title="Restaurant POS: import") if ctx.dry else ctx.traces.append(frappe.get_traceback())
	if not ctx.dry:
		try:
			frappe.db.rollback(save_point="rpos_import")
		except Exception:  # the database already gave up the whole transaction (deadlock); earlier records are committed
			frappe.db.rollback()
	ctx.undo()
	frappe.clear_messages()
	return None, error


def run(sheets, outlet, staff, dry=True, update=True, progress=None):
	"""Check (dry) or import sheets [{entity, headers, rows, mapping}] in order.
	Returns one result per sheet: {entity, rows, new, updated, skipped, failed, problems: [(line numbers, message)], warnings}."""
	ctx = Context(outlet, staff, dry, update)
	ctx.stock, ctx.traces, ctx.touched = {}, [], {outlet}
	results, done = [], 0
	for s in sheets:
		e = BY_KEY[s["entity"]]
		res = {"entity": e["key"], "rows": len(s["rows"]), NEW: 0, UPDATED: 0, SKIPPED: 0, "problems": [], "warnings": []}
		results.append(res)
		missing = missing_columns(e, s["mapping"])
		if missing:
			res["missing"] = missing
			res["failed"] = len(s["rows"])
			done += len(s["rows"])
			continue
		records, res["problems"] = build_records(e, s["rows"], s["mapping"])
		done += sum(len(p[0]) for p in res["problems"])
		warnings = {}
		for rec in records:
			ctx.notes = []
			out, error = _guarded(ctx, lambda rec=rec, e=e: HANDLERS[e["key"]](ctx, rec))
			if error:
				res["problems"].append((rec["rows"], error))
			else:
				res[out] += 1
				for n in ctx.notes:
					warnings.setdefault(n, rec["rows"][0])
			done += len(rec["rows"])
			if progress:
				progress(done, results)
		for recs, error in _post_opening_stock(ctx) if e["key"] == "opening_stock" and not dry else ():
			if error:
				res[NEW] -= len(recs)
				res["problems"] += [(r["rows"], error) for r in recs]
		res["problems"].sort(key=lambda p: p[0][0])
		res["failed"] = sum(len(p[0]) for p in res["problems"])
		res["warnings"] = list(warnings)[:MAX_WARNINGS]
		res["more_warnings"] = max(0, len(warnings) - MAX_WARNINGS)
	if ctx.traces:
		frappe.log_error(title="Restaurant POS: import", message="\n\n".join(ctx.traces[:5]))
	if not dry:
		for b in ctx.touched:
			frappe.clear_document_cache("RPOS Outlet", b)
	return results, ctx.touched


def reference_lists():
	"""Existing records for the drop-downs in the Excel templates."""
	names = lambda dt, field="name", **f: sorted({x for x in frappe.get_all(dt, filters=f, pluck=field) if x})  # noqa: E731
	return {
		"branches": names("RPOS Outlet", disabled=0), "companies": names("Company"), "warehouses": names("Warehouse", "warehouse_name", is_group=0, disabled=0),
		"stations": names("RPOS Kitchen Station"), "categories": names("RPOS Menu Category"), "modifier_groups": names("RPOS Modifier Group"),
		"supplier_groups": names("Supplier Group", is_group=0), "suppliers": names("Supplier", "supplier_name", disabled=0),
		"materials": names("RPOS Raw Material", "item_name", disabled=0), "uoms": names("UOM", enabled=1), "floors": names("RPOS Floor", "floor_name"),
		"payment_modes": names("Mode of Payment", enabled=1),
	}
