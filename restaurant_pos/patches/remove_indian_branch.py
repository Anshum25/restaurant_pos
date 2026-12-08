"""Remove what is left of the Indian set-up: the Gandhinagar branch and its menu.

The first install was an Indian restaurant (outlet "Main Restaurant", Gandhinagar, Gujarat) with an
Indian menu (Thali, South Indian, Chaat & Snacks, Indo-Chinese ...). The restaurant is now Sufra in
Riyadh and those records only clutter the floor, the menu and the back office.

The branch is found by its address, not by its name ("Main Restaurant" is also the name a fresh
install gives its first outlet). It is deleted with its floors, tables, dishes (and their ERPNext
Items) only while nothing was ever sold there; with any history it is disabled instead, so no
report loses its rows. Categories, kitchen stations and modifier groups are removed only when the
branch's dishes were their last users. Deleted records stay in Deleted Documents. Safe to re-run.
"""

import frappe

INDIAN_ADDRESS = ("%Gandhinagar%", "%Gujarat%")
INDIAN_CATEGORIES = ("Thali", "South Indian", "Chaat & Snacks", "Indo-Chinese")
INDIAN_STATIONS = ("Tandoor",)
# outlet links that are set-up, not history: these go with the branch
SETUP_LINKS = {"RPOS Floor", "RPOS Table", "RPOS Menu Item", "RPOS Prayer Time", "RPOS Staff", "RPOS Eat App Outlet Map",
			   "RPOS Settings"}


def execute():
	indian = frappe.db.sql_list(
		"select name from `tabRPOS Outlet` where address like %s or address like %s", INDIAN_ADDRESS
	)
	others = frappe.get_all("RPOS Outlet", filters={"name": ["not in", indian or [""]], "disabled": 0}, pluck="name")
	if indian and not others:
		print("remove_indian_branch: no other outlet to keep, nothing removed")
		return

	settings_outlet = frappe.db.get_single_value("RPOS Settings", "default_outlet")
	if others and (not settings_outlet or settings_outlet in indian):
		frappe.db.set_single_value("RPOS Settings", "default_outlet", others[0])

	used_groups, used_stations, used_categories = set(), set(), set()
	for outlet in indian:
		dishes = frappe.get_all("RPOS Menu Item", filters={"outlet": outlet}, fields=["name", "item", "category", "station"])
		used_categories.update(d.category for d in dishes if d.category)
		used_stations.update(d.station for d in dishes if d.station)
		if dishes:
			used_groups.update(frappe.get_all("RPOS Menu Item Modifier", filters={"parent": ["in", [d.name for d in dishes]]},
											  pluck="modifier_group"))
		if _has_history(outlet):
			frappe.db.set_value("RPOS Outlet", outlet, "disabled", 1)
			frappe.db.set_value("RPOS Menu Item", {"outlet": outlet}, "disabled", 1)
			frappe.db.set_value("RPOS Table", {"outlet": outlet}, "disabled", 1)
			print(f"remove_indian_branch: {outlet} has sales history, disabled instead of deleted")
			continue
		frappe.db.delete("RPOS Prayer Time", {"outlet": outlet})
		frappe.db.delete("RPOS Eat App Outlet Map", {"outlet": outlet})
		frappe.db.set_value("RPOS Staff", {"outlet": outlet}, "outlet", None)
		for d in dishes:
			_delete("RPOS Menu Item", d.name)
			if d.item and not frappe.db.exists("RPOS Menu Item", {"item": d.item}):
				if not _delete("Item", d.item):
					frappe.db.set_value("Item", d.item, "disabled", 1)
		for name in frappe.get_all("RPOS Table", filters={"outlet": outlet}, pluck="name"):
			_delete("RPOS Table", name)
		for name in frappe.get_all("RPOS Floor", filters={"outlet": outlet}, pluck="name"):
			_delete("RPOS Floor", name)
		if not _delete("RPOS Outlet", outlet):
			frappe.db.set_value("RPOS Outlet", outlet, "disabled", 1)

	# categories: the named Indian ones, and any other the branch's dishes were the last to use
	for cat in set(INDIAN_CATEGORIES) | used_categories:
		if frappe.db.exists("RPOS Menu Category", cat) and not frappe.db.exists("RPOS Menu Item", {"category": cat}):
			_delete("RPOS Menu Category", cat)

	# stations: Tandoor, and any the branch's dishes were the last to use (never the generic Kitchen / Bar,
	# which install.ensure_roles keeps for a fresh site). Categories still pointing at one move first.
	for st in (set(INDIAN_STATIONS) | used_stations) - {"Kitchen", "Bar"}:
		if not frappe.db.exists("RPOS Kitchen Station", st) or frappe.db.exists("RPOS Menu Item", {"station": st}):
			continue
		for cat in frappe.get_all("RPOS Menu Category", filters={"default_station": st}, pluck="name"):
			frappe.db.set_value("RPOS Menu Category", cat, "default_station", _station_of(cat))
		_delete("RPOS Kitchen Station", st)

	for grp in used_groups:
		if grp and frappe.db.exists("RPOS Modifier Group", grp) and not frappe.db.exists("RPOS Menu Item Modifier", {"modifier_group": grp}):
			_delete("RPOS Modifier Group", grp)
	frappe.clear_cache()


def _has_history(outlet):
	"""Anything ever recorded at this outlet outside its own set-up (orders, bills, shifts, logs ...)."""
	links = frappe.db.sql(
		"""select parent, fieldname from `tabDocField` where fieldtype='Link' and options='RPOS Outlet'
		union select dt, fieldname from `tabCustom Field` where fieldtype='Link' and options='RPOS Outlet'"""
	)
	for dt, field in links:
		if dt in SETUP_LINKS or frappe.get_meta(dt).issingle or frappe.get_meta(dt).istable:
			continue
		if not frappe.db.table_exists(dt) or not frappe.db.has_column(dt, field):
			continue
		if frappe.db.exists(dt, {field: outlet}):
			return True
	return False


def _station_of(category):
	"""The station most of a category's remaining dishes go to (None if it has none)."""
	row = frappe.db.sql(
		"""select station from `tabRPOS Menu Item` where category=%s and ifnull(station, '') != ''
		group by station order by count(*) desc limit 1""", category)
	return row[0][0] if row else None


def _delete(doctype, name):
	frappe.db.savepoint("rpos_rm")
	try:
		frappe.delete_doc(doctype, name, ignore_permissions=True, force=False, delete_permanently=False)
		return True
	except Exception as e:
		frappe.db.rollback(save_point="rpos_rm")
		print(f"remove_indian_branch: kept {doctype} {name}: {e}")
		return False
