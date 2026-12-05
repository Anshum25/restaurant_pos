"""Saudi restaurant setup (from the client's reference: Sufra RMS).

Creates, only where missing (safe to run again):
  * a SAR company with 15% VAT (prices include VAT), card payment methods (Mada, Visa / Mastercard, Apple Pay, STC Pay)
  * the outlet "Sufra - Riyadh Olaya" and makes it the default outlet
  * 6 kitchen stations, 6 menu categories, 26 dishes with photos, Arabic names, calories and modifiers
  * 3 floors (Ground, Family, Rooftop) with tables at their real position and size on the floor plan
  * 9 suppliers and 47 raw materials (par levels, last rates) with opening stock
  * an Admin demo user (admin@rpos.local)

Runs once from the `saudi_demo_setup` patch and again from the Admin > Settings screen.
Every step is independent: a failing step is logged and the others still run.
"""

import frappe
from frappe.utils import cint, flt, nowdate, strip_html

COMPANY = "Sufra Restaurant"
ABBR = "SUF"
OUTLET = "Sufra - Riyadh Olaya"
IMG = "/assets/restaurant_pos/images/menu/{}.jpg"

STATIONS = [  # name, type, color
	("Mandi Ovens", "Kitchen", "#0e5a4a"), ("Grill", "Kitchen", "#a3241c"), ("Cold Starters", "Kitchen", "#2f4a86"),
	("Fryer", "Kitchen", "#d9961a"), ("Desserts", "Dessert", "#7d4f27"), ("Qahwa & Drinks", "Bar", "#5c6b3a"),
]
CATEGORIES = [  # name, arabic, color, station
	("Rice & Mains", "أطباق الرز", "#0e5a4a", "Mandi Ovens"), ("Grills", "المشويات", "#a3241c", "Grill"),
	("Starters", "المقبلات", "#2f4a86", "Cold Starters"), ("Breakfast", "الفطور", "#d9961a", "Grill"),
	("Desserts", "الحلويات", "#7d4f27", "Desserts"), ("Drinks", "المشروبات", "#5c6b3a", "Qahwa & Drinks"),
]
# code, name, arabic, category, station, price (SAR, VAT incl.), image, kcal, course, signature, modifier groups
MENU = [
	("LMD", "Lamb Mandi, quarter", "مندي لحم ربع", "Rice & Mains", "Mandi Ovens", 89, "lamb-mandi", 1150, "Main", 1, ["Rice choice", "Mandi extras"]),
	("CMD", "Chicken Mandi, half", "مندي دجاج نص", "Rice & Mains", "Mandi Ovens", 32, "chicken-mandi", 980, "Main", 1, ["Rice choice", "Mandi extras"]),
	("KBS", "Chicken Kabsa", "كبسة دجاج", "Rice & Mains", "Mandi Ovens", 34, "chicken-kabsa", 890, "Main", 0, ["Rice choice", "Mandi extras"]),
	("SLQ", "Saleeg", "سليق", "Rice & Mains", "Mandi Ovens", 36, "saleeg", 760, "Main", 0, []),
	("JRS", "Jareesh", "جريش", "Rice & Mains", "Mandi Ovens", 24, "jareesh", 540, "Main", 0, []),
	("MRG", "Margoog", "مرقوق", "Rice & Mains", "Mandi Ovens", 48, "margoog", 690, "Main", 0, []),
	("MXG", "Mixed Grill Platter", "مشاوي مشكلة", "Grills", "Grill", 92, "mixed-grill", 1240, "Main", 0, ["Spice level", "Grill side"]),
	("TWK", "Shish Tawook", "شيش طاووق", "Grills", "Grill", 42, "shish-tawook", 820, "Main", 0, ["Spice level", "Grill side"]),
	("KFT", "Kofta Kebab", "كفتة", "Grills", "Grill", 39, "kofta-kebab", 710, "Main", 0, ["Spice level", "Grill side"]),
	("HMS", "Hummus", "حمص", "Starters", "Cold Starters", 16, "hummus", 420, "Starter", 0, []),
	("MTB", "Mutabbal", "متبل", "Starters", "Cold Starters", 17, "mutabbal", 280, "Starter", 0, []),
	("FTS", "Fattoush", "فتوش", "Starters", "Cold Starters", 19, "fattoush", 240, "Starter", 0, []),
	("SMB", "Cheese Sambousek, 5 pcs", "سمبوسة جبن ٥ حبات", "Starters", "Fryer", 18, "sambousek", 520, "Starter", 0, []),
	("FRS", "French Fries", "بطاطس مقلية", "Starters", "Fryer", 12, "french-fries", 410, "Starter", 0, []),
	("SHK", "Shakshuka", "شكشوكة", "Breakfast", "Grill", 22, "shakshuka", 360, "Main", 0, []),
	("FUL", "Foul Medames", "فول مدمس", "Breakfast", "Cold Starters", 15, "foul-medames", 390, "Main", 0, []),
	("MTQ", "Meat Mutabbaq", "مطبق لحم", "Breakfast", "Fryer", 18, "mutabbaq", 610, "Main", 0, []),
	("KNF", "Kunafa", "كنافة", "Desserts", "Desserts", 28, "kunafa", 690, "Dessert", 0, []),
	("LQM", "Luqaimat with Dibs", "لقيمات بالدبس", "Desserts", "Desserts", 18, "luqaimat", 480, "Dessert", 0, []),
	("UMA", "Umm Ali", "أم علي", "Desserts", "Desserts", 24, "umm-ali", 560, "Dessert", 0, []),
	("QHW", "Saudi Coffee Dallah with Dates", "دلة قهوة سعودية مع تمر", "Drinks", "Qahwa & Drinks", 25, "saudi-coffee", 160, "Beverage", 1, []),
	("KRK", "Karak Tea", "شاي كرك", "Drinks", "Qahwa & Drinks", 9, "karak-tea", 140, "Beverage", 0, ["Sugar level"]),
	("SPL", "Spanish Latte", "سبانش لاتيه", "Drinks", "Qahwa & Drinks", 19, "spanish-latte", 260, "Beverage", 0, ["Sugar level"]),
	("LMN", "Lemon Mint", "ليمون بالنعناع", "Drinks", "Qahwa & Drinks", 14, "lemon-mint", 150, "Beverage", 0, ["Sugar level"]),
	("LBN", "Laban", "لبن", "Drinks", "Qahwa & Drinks", 6, "laban", 150, "Beverage", 0, []),
	("WTR", "Water 330 ml", "مياه ٣٣٠ مل", "Drinks", "Qahwa & Drinks", 3, "water", 0, "Beverage", 0, []),
]
MODIFIERS = {  # group: (min, max, [(option, price)])
	"Rice choice": (1, 1, [("Mandi rice", 0), ("White rice", 0), ("No rice", -4)]),
	"Mandi extras": (0, 3, [("Extra daqoos", 2), ("Extra rice", 8), ("Add laban", 5)]),
	"Spice level": (1, 1, [("Mild", 0), ("Medium", 0), ("Hot", 0)]),
	"Grill side": (0, 1, [("Fries", 0), ("Rice", 4), ("Salad", 3)]),
	"Sugar level": (0, 1, [("No sugar", 0), ("Light", 0), ("Normal", 0)]),
}
FLOORS = [  # name, arabic, section
	("Ground Floor", "الدور الأرضي", "Main hall"), ("Family Floor", "دور العائلات", "Private booths"),
	("Rooftop", "السطح", "Majlis & terrace"),
]
SHAPES = {"round": "Round", "square": "Square", "rect": "Rectangle", "stool": "Round", "booth": "Booth", "room": "Rectangle", "majlis": "Majlis"}
TABLES = [  # name, floor, shape, x, y, w, h, seats, zone
	("G1", 0, "round", 70, 70, 84, 84, 2, "Window"), ("G2", 0, "round", 200, 70, 84, 84, 2, "Window"),
	("G3", 0, "square", 330, 62, 104, 104, 4, "Window"), ("G4", 0, "square", 480, 62, 104, 104, 4, "Window"),
	("G5", 0, "rect", 630, 62, 150, 104, 6, "Window"), ("G6", 0, "rect", 820, 62, 150, 104, 6, "Window"),
	("G7", 0, "square", 70, 250, 104, 104, 4, "Centre"), ("G8", 0, "square", 220, 250, 104, 104, 4, "Centre"),
	("G9", 0, "round", 375, 255, 96, 96, 4, "Centre"), ("G10", 0, "rect", 520, 245, 230, 114, 8, "Centre"),
	("G11", 0, "square", 820, 250, 104, 104, 4, "Centre"), ("G12", 0, "round", 70, 440, 84, 84, 2, "Entrance"),
	("G13", 0, "round", 200, 440, 84, 84, 2, "Entrance"), ("G14", 0, "square", 330, 432, 104, 104, 4, "Entrance"),
	("C1", 0, "stool", 560, 470, 56, 56, 1, "Coffee bar"), ("C2", 0, "stool", 630, 470, 56, 56, 1, "Coffee bar"),
	("C3", 0, "stool", 700, 470, 56, 56, 1, "Coffee bar"), ("C4", 0, "stool", 770, 470, 56, 56, 1, "Coffee bar"),
	("B1", 1, "booth", 60, 60, 170, 120, 4, "North booths"), ("B2", 1, "booth", 250, 60, 170, 120, 4, "North booths"),
	("B3", 1, "booth", 440, 60, 170, 120, 6, "North booths"), ("B4", 1, "booth", 630, 60, 170, 120, 6, "North booths"),
	("B5", 1, "booth", 60, 420, 170, 120, 4, "South booths"), ("B6", 1, "booth", 250, 420, 170, 120, 4, "South booths"),
	("B7", 1, "booth", 440, 420, 170, 120, 6, "South booths"), ("B8", 1, "booth", 630, 420, 170, 120, 8, "South booths"),
	("F1", 1, "rect", 200, 240, 240, 110, 10, "Family hall"), ("F2", 1, "rect", 520, 240, 240, 110, 10, "Family hall"),
	("P1", 1, "room", 840, 60, 130, 480, 14, "Private room"),
	("R1", 2, "majlis", 60, 60, 200, 150, 8, "Majlis"), ("R2", 2, "majlis", 290, 60, 200, 150, 8, "Majlis"),
	("R3", 2, "majlis", 520, 60, 200, 150, 8, "Majlis"), ("R4", 2, "majlis", 60, 380, 200, 150, 6, "Majlis"),
	("R5", 2, "majlis", 290, 380, 200, 150, 6, "Majlis"), ("H1", 2, "round", 560, 410, 80, 80, 2, "Terrace"),
	("H2", 2, "round", 670, 410, 80, 80, 2, "Terrace"), ("H3", 2, "round", 780, 410, 80, 80, 2, "Terrace"),
	("H4", 2, "round", 860, 250, 80, 80, 2, "Terrace"),
]
# Non-table elements drawn on each floor plan (1000 x 600 plan units), from the Sufra reference.
FLOOR_DECOR = {
	"Ground Floor": [
		{"kind": "wall", "x": 0, "y": 0, "w": 1000, "h": 14, "label": "Street-facing windows"},
		{"kind": "zone", "x": 520, "y": 430, "w": 330, "h": 140, "label": "Coffee bar"},
		{"kind": "zone", "x": 880, "y": 430, "w": 110, "h": 160, "label": "Kitchen pass"},
		{"kind": "door", "x": 450, "y": 586, "w": 90, "h": 14, "label": "Entrance"},
	],
	"Family Floor": [
		{"kind": "screen", "x": 40, "y": 198, "w": 780, "h": 8},
		{"kind": "screen", "x": 40, "y": 394, "w": 780, "h": 8},
		{"kind": "zone", "x": 180, "y": 222, "w": 600, "h": 148, "label": "Family hall"},
		{"kind": "door", "x": 0, "y": 270, "w": 14, "h": 80, "label": "Lift"},
	],
	"Rooftop": [
		{"kind": "zone", "x": 530, "y": 230, "w": 290, "h": 130, "label": "Live grill station"},
		{"kind": "wall", "x": 0, "y": 586, "w": 1000, "h": 14, "label": "Skyline view"},
	],
}


def apply_decor(outlet):
	"""Draw the reference zones (coffee bar, kitchen pass, windows...) on the Sufra floors that have none yet."""
	import json

	for name, decor in FLOOR_DECOR.items():
		fl = frappe.db.get_value("RPOS Floor", {"outlet": outlet, "floor_name": name}, ["name", "decor"], as_dict=True)
		if fl and not (fl.decor or "").strip():
			frappe.db.set_value("RPOS Floor", fl.name, "decor", json.dumps(decor), update_modified=False)


SUPPLIERS = [  # key, name, group, mobile
	("NAJD", "Najd Livestock Trading", "Meat"), ("QSM", "Al Qassim Poultry Farms", "Poultry"),
	("JZN", "Jazan Fresh Produce", "Produce"), ("GRN", "Gulf Rice & Grains", "Dry goods"),
	("HJZ", "Hejaz Dairy Co.", "Dairy"), ("SPC", "Riyadh Spice House", "Spices & coffee"),
	("DTS", "Qassim Dates Co.", "Dates"), ("PKG", "Packaging Pro KSA", "Packaging"),
	("QSM2", "Buraidah Poultry Co.", "Poultry"),
]
UOM = {"kg": "Kg", "L": "Litre", "pcs": "Nos"}
# code, name, arabic, uom, rate, supplier, on hand, par, category
MATERIALS = [
	("LAMB", "Naimi lamb, bone-in", "لحم نعيمي بالعظم", "kg", 62, "NAJD", 38, 55, "Meat"),
	("BEEF", "Minced beef", "لحم بقري مفروم", "kg", 48, "NAJD", 14, 18, "Meat"),
	("CHKW", "Whole chicken (1,100 g)", "دجاج كامل", "kg", 17.5, "QSM", 96, 140, "Poultry"),
	("CHKB", "Chicken breast fillet", "صدور دجاج", "kg", 28, "QSM", 22, 30, "Poultry"),
	("RICE", "Sella basmati rice", "أرز بسمتي سيلا", "kg", 9.8, "GRN", 420, 300, "Dry goods"),
	("WHT", "Crushed wheat (jareesh)", "جريش", "kg", 8, "GRN", 26, 20, "Dry goods"),
	("FLR", "Wheat flour", "دقيق قمح", "kg", 3.5, "GRN", 64, 50, "Dry goods"),
	("KNF", "Kunafa dough (kataifi)", "عجينة كنافة", "kg", 14, "GRN", 9, 12, "Dry goods"),
	("SUG", "White sugar", "سكر أبيض", "kg", 4.2, "GRN", 70, 40, "Dry goods"),
	("CPEA", "Chickpeas, cooked", "حمص مسلوق", "kg", 7, "GRN", 18, 22, "Dry goods"),
	("FAVA", "Fava beans, cooked", "فول مدمس", "kg", 7, "GRN", 12, 15, "Dry goods"),
	("OIL", "Extra virgin olive oil", "زيت زيتون بكر", "L", 32, "GRN", 16, 12, "Dry goods"),
	("FRY", "Frying oil", "زيت قلي", "L", 7.5, "GRN", 60, 80, "Dry goods"),
	("ONI", "Red onion", "بصل أحمر", "kg", 3.2, "JZN", 48, 40, "Produce"),
	("TOM", "Tomato", "طماطم", "kg", 4.5, "JZN", 34, 45, "Produce"),
	("GAR", "Garlic", "ثوم", "kg", 12, "JZN", 8, 6, "Produce"),
	("LEM", "Lemon", "ليمون", "kg", 7, "JZN", 21, 18, "Produce"),
	("PAR", "Parsley", "بقدونس", "kg", 9, "JZN", 4, 6, "Produce"),
	("MNT", "Fresh mint", "نعناع", "kg", 14, "JZN", 3, 5, "Produce"),
	("CUC", "Cucumber", "خيار", "kg", 4, "JZN", 16, 14, "Produce"),
	("LET", "Romaine lettuce", "خس روماني", "kg", 6, "JZN", 7, 9, "Produce"),
	("EGP", "Eggplant", "باذنجان", "kg", 6, "JZN", 12, 12, "Produce"),
	("POT", "Potato", "بطاطس", "kg", 3, "JZN", 80, 60, "Produce"),
	("VEG", "Mixed vegetables (zucchini, carrot)", "خضار مشكلة", "kg", 5, "JZN", 18, 20, "Produce"),
	("GHE", "Ghee (samn)", "سمن بلدي", "kg", 38, "HJZ", 11, 14, "Dairy"),
	("BUT", "Butter", "زبدة", "kg", 34, "HJZ", 9, 8, "Dairy"),
	("YOG", "Yogurt", "زبادي", "L", 8.5, "HJZ", 30, 25, "Dairy"),
	("MLK", "Fresh milk", "حليب طازج", "L", 6.5, "HJZ", 40, 50, "Dairy"),
	("EVP", "Evaporated milk", "حليب مبخر", "L", 14, "HJZ", 22, 20, "Dairy"),
	("CRM", "Cooking cream", "كريمة طبخ", "kg", 22, "HJZ", 6, 8, "Dairy"),
	("AKW", "Akkawi cheese", "جبنة عكاوي", "kg", 36, "HJZ", 7, 8, "Dairy"),
	("SWC", "Sweet kunafa cheese", "جبنة كنافة", "kg", 30, "HJZ", 8, 10, "Dairy"),
	("EGG", "Eggs", "بيض", "pcs", 0.85, "HJZ", 240, 270, "Dairy"),
	("SPC", "Mandi & kabsa spice blend", "بهارات المندي والكبسة", "kg", 85, "SPC", 6, 5, "Spices & coffee"),
	("SLT", "Salt", "ملح", "kg", 1.5, "SPC", 25, 10, "Spices & coffee"),
	("THN", "Tahini", "طحينة", "kg", 22, "SPC", 10, 8, "Spices & coffee"),
	("SES", "Sesame seeds", "سمسم", "kg", 18, "SPC", 3, 2, "Spices & coffee"),
	("CAR", "Green cardamom", "هيل", "kg", 180, "SPC", 2.2, 3, "Spices & coffee"),
	("SAF", "Saffron", "زعفران", "kg", 9000, "SPC", 0.12, 0.1, "Spices & coffee"),
	("COF", "Khawlani coffee, light roast", "بن خولاني شقراء", "kg", 140, "SPC", 7, 9, "Spices & coffee"),
	("TEA", "Black tea leaves", "شاي أسود", "kg", 60, "SPC", 5, 4, "Spices & coffee"),
	("PIS", "Pistachio, ground", "فستق حلبي مطحون", "kg", 95, "SPC", 3, 3, "Spices & coffee"),
	("DAT", "Sukkari dates", "تمر سكري", "kg", 24, "DTS", 36, 30, "Dates"),
	("DBS", "Date syrup (dibs)", "دبس تمر", "kg", 22, "DTS", 12, 10, "Dates"),
	("KHB", "Arabic bread (khubz)", "خبز عربي", "pcs", 0.5, "GRN", 320, 400, "Bakery"),
	("WTR", "Water 330 ml", "مياه ٣٣٠ مل", "pcs", 0.45, "GRN", 600, 480, "Beverage"),
	("BOX", "Takeaway box, kraft", "علبة سفري", "pcs", 0.9, "PKG", 900, 1200, "Packaging"),
]
CARD_MODES = ["Mada", "Visa / Mastercard", "Apple Pay", "STC Pay"]


def run():
	"""Returns a list of log lines. Runs as Administrator so ERPNext setup code has full rights."""
	log = []
	user = frappe.session.user
	in_request = bool(getattr(frappe.local, "request", None))
	if not in_request:
		frappe.set_user("Administrator")
	try:
		ctx = frappe._dict()
		first_run = not cint(frappe.db.get_single_value("RPOS Settings", "demo_setup_done"))
		steps = [
			("Company (SAR)", lambda: _company(ctx)),
			("VAT 15% and accounts", lambda: _vat(ctx)),
			("Payment methods", lambda: _modes(ctx)),
			("Price list", lambda: _price_list(ctx)),
			("Outlet", lambda: _outlet(ctx)),
			("Kitchen stations and categories", _stations_categories),
			("Modifiers", _modifiers),
			("Menu (26 dishes with photos)", lambda: _menu(first_run, ctx)),
			("Floors and tables", lambda: _floors(ctx)),
			("Suppliers", lambda: _suppliers(ctx)),
			("Raw materials", lambda: _materials(ctx)),
			("Opening stock", lambda: _opening_stock(ctx)),
			("Recipes (raw materials per plate)", lambda: _recipes(ctx)),
			("Admin demo user", _users),
		]
		for label, fn in steps:
			if label != "Company (SAR)" and not ctx.company:
				log.append(f"SKIP {label}: no SAR company")
				continue
			_step(log, label, fn)
		frappe.db.set_single_value("RPOS Settings", "demo_setup_done", 1)
		frappe.clear_cache()
	finally:
		if not in_request:
			frappe.set_user(user)
	return log


def _step(log, label, fn):
	frappe.db.savepoint("rpos_saudi")
	try:
		res = fn()
		log.append(f"OK   {label}" + (f": {res}" if res else ""))
	except Exception as e:
		frappe.db.rollback(save_point="rpos_saudi")
		frappe.log_error(title=f"Restaurant POS Saudi setup: {label}")
		log.append(f"ERR  {label}: {strip_html(str(e))[:300]}")


def _get_or_insert(doctype, filters, values):
	name = frappe.db.get_value(doctype, filters, "name")
	if name:
		return name, False
	doc = frappe.get_doc({"doctype": doctype, **values})
	doc.insert(ignore_permissions=True)
	return doc.name, True


def _account(ctx, account_name, parent_name, account_type=None, rate=None):
	name = frappe.db.get_value("Account", {"company": ctx.company, "account_name": account_name}, "name")
	if name:
		return name
	parent = frappe.db.get_value("Account", {"company": ctx.company, "account_name": parent_name, "is_group": 1}, "name")
	if not parent:
		raise frappe.ValidationError(f"Account group '{parent_name}' not found in {ctx.company}")
	doc = frappe.get_doc({"doctype": "Account", "account_name": account_name, "parent_account": parent,
						  "company": ctx.company, "account_type": account_type, "tax_rate": rate, "is_group": 0})
	doc.insert(ignore_permissions=True)
	return doc.name


# --------------------------------------------------------------------------- accounting basics
def _company(ctx):
	name = frappe.db.get_value("Company", {"default_currency": "SAR"}, "name")
	if name:
		ctx.company = name
		return f"using {name}"
	if frappe.db.exists("Currency", "SAR"):
		frappe.db.set_value("Currency", "SAR", "enabled", 1)
	abbr = ABBR if not frappe.db.exists("Company", {"abbr": ABBR}) else "SUFR"
	doc = frappe.get_doc({
		"doctype": "Company", "company_name": COMPANY, "abbr": abbr, "default_currency": "SAR",
		"country": "Saudi Arabia", "create_chart_of_accounts_based_on": "Standard Template", "chart_of_accounts": "Standard",
	})
	doc.insert(ignore_permissions=True)
	ctx.company = doc.name
	# make every current fiscal year usable for the new company
	for fy in frappe.get_all("Fiscal Year", filters={"disabled": 0, "year_end_date": [">=", nowdate()]}, pluck="name"):
		fyd = frappe.get_doc("Fiscal Year", fy)
		if fyd.get("companies") and not any(c.company == doc.name for c in fyd.companies):
			fyd.append("companies", {"company": doc.name})
			fyd.save(ignore_permissions=True)
	return f"created {doc.name}"


def _abbr(ctx):
	return frappe.get_cached_value("Company", ctx.company, "abbr")


def _vat(ctx):
	vat = _account(ctx, "VAT 15%", "Duties and Taxes", "Tax", 15)
	ctx.card_account = _account(ctx, "Card Settlements", "Bank Accounts", "Bank")
	title = "KSA VAT 15%"
	name = frappe.db.get_value("Sales Taxes and Charges Template", {"company": ctx.company, "title": title}, "name")
	if not name:
		doc = frappe.get_doc({
			"doctype": "Sales Taxes and Charges Template", "title": title, "company": ctx.company, "is_default": 1,
			"taxes": [{"charge_type": "On Net Total", "account_head": vat, "rate": 15, "description": "VAT 15%",
					   "included_in_print_rate": 1,
					   "cost_center": frappe.get_cached_value("Company", ctx.company, "cost_center")}],
		})
		doc.insert(ignore_permissions=True)
		name = doc.name
	ctx.tax_template = name
	return name


def _modes(ctx):
	cash_acc = frappe.db.get_value("Account", {"company": ctx.company, "account_type": "Cash", "is_group": 0}, "name")
	card_acc = ctx.card_account or frappe.db.get_value("Account", {"company": ctx.company, "account_name": "Card Settlements"}, "name")
	out = []
	for mode, mtype, acc in [("Cash", "Cash", cash_acc)] + [(m, "Bank", card_acc) for m in CARD_MODES]:
		if not frappe.db.exists("Mode of Payment", mode):
			frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": mode, "type": mtype, "enabled": 1}).insert(ignore_permissions=True)
		mop = frappe.get_doc("Mode of Payment", mode)
		if acc and not any(a.company == ctx.company for a in mop.accounts):
			mop.append("accounts", {"company": ctx.company, "default_account": acc})
			mop.save(ignore_permissions=True)
		out.append({"mode_of_payment": mode, "is_cash": 1 if mtype == "Cash" else 0})
	ctx.modes = out
	return ", ".join(m["mode_of_payment"] for m in out)


def _price_list(ctx):
	name, _ = _get_or_insert("Price List", {"price_list_name": "Sufra Selling"},
							 {"price_list_name": "Sufra Selling", "currency": "SAR", "selling": 1, "enabled": 1})
	ctx.price_list = name
	_get_or_insert("Price List", {"price_list_name": "Sufra Buying"},
				   {"price_list_name": "Sufra Buying", "currency": "SAR", "buying": 1, "enabled": 1})
	return f"{name}, Sufra Buying"


def _outlet(ctx):
	from restaurant_pos.api import create_customer

	company = ctx.company
	existing = frappe.db.get_value("RPOS Outlet", {"company": company, "disabled": 0}, "name")
	if existing:
		ctx.outlet = existing
	else:
		warehouse = frappe.db.get_value("Warehouse", {"company": company, "is_group": 0, "warehouse_name": ["like", "%Store%"]}, "name") \
			or frappe.db.get_value("Warehouse", {"company": company, "is_group": 0}, "name")
		customer = frappe.db.get_value("Customer", {"customer_name": "Walk-in Customer"}, "name") or create_customer("Walk-in Customer")
		doc = frappe.get_doc({
			"doctype": "RPOS Outlet", "outlet_name": OUTLET, "outlet_name_ar": "سفرة – الرياض العليا", "company": company,
			"warehouse": warehouse, "price_list": ctx.price_list, "customer": customer,
			"cost_center": frappe.get_cached_value("Company", company, "cost_center"),
			"taxes_and_charges": ctx.tax_template, "payment_modes": ctx.modes or [],
			"address": "Olaya Street, Riyadh, Saudi Arabia", "phone": "", "print_width": "80mm",
			"latitude": 24.6941, "longitude": 46.6853,
			"bill_footer": "Thank you for dining with us\nشكراً لزيارتكم", "table_cleaning_after_payment": 1,
			"purchase_tax_rate": 15, "post_purchase_receipt": 1, "disable_rounding": 1,
		})
		doc.insert(ignore_permissions=True)
		ctx.outlet = doc.name
	settings = frappe.get_single("RPOS Settings")
	settings.default_outlet = ctx.outlet
	settings.save(ignore_permissions=True)
	ctx.warehouse = frappe.db.get_value("RPOS Outlet", ctx.outlet, "warehouse")
	return f"{ctx.outlet} (default outlet)"


# --------------------------------------------------------------------------- menu
def _stations_categories():
	for name, stype, color in STATIONS:
		_get_or_insert("RPOS Kitchen Station", {"name": name}, {"station_name": name, "station_type": stype, "color": color})
	for i, (name, ar, color, station) in enumerate(CATEGORIES, 1):
		if frappe.db.exists("RPOS Menu Category", name):
			frappe.db.set_value("RPOS Menu Category", name, {"category_name_ar": ar, "sort_order": i, "color": color})
		else:
			frappe.get_doc({"doctype": "RPOS Menu Category", "category_name": name, "category_name_ar": ar, "color": color,
							"sort_order": i, "default_station": station}).insert(ignore_permissions=True)
	return f"{len(STATIONS)} stations, {len(CATEGORIES)} categories"


def _modifiers():
	for group, (mn, mx, opts) in MODIFIERS.items():
		if frappe.db.exists("RPOS Modifier Group", group):
			continue
		frappe.get_doc({"doctype": "RPOS Modifier Group", "group_name": group, "min_select": mn, "max_select": mx,
						"modifiers": [{"modifier_name": o, "price": p} for o, p in opts]}).insert(ignore_permissions=True)
	return f"{len(MODIFIERS)} groups"


def _menu(first_run, ctx=None):
	"""Sufra dishes, sold only in the Sufra outlet. One failing dish is reported, the others are still created."""
	from restaurant_pos.backoffice import create_item

	outlet = (ctx or {}).get("outlet") or frappe.db.get_value("RPOS Outlet", {"outlet_name": OUTLET}, "name")
	done, failed = 0, []
	for code, name, ar, cat, station, price, img, kcal, course, sig, groups in MENU:
		frappe.db.savepoint("rpos_dish")
		try:
			item_code = create_item(f"SUF-{code}", name, "Menu")
			# image paths are set directly: they point at app assets, not uploaded File records
			frappe.db.set_value("Item", item_code, "image", IMG.format(img), update_modified=False)
			if not frappe.db.exists("RPOS Menu Item", item_code):
				frappe.get_doc({
					"doctype": "RPOS Menu Item", "item": item_code, "item_name": name, "item_name_ar": ar, "category": cat,
					"station": station, "rate": price, "calories": kcal, "course": course, "outlet": outlet,
					"is_signature": sig, "available": 1, "food_type": "None",
					"modifier_groups": [{"modifier_group": g} for g in groups if frappe.db.exists("RPOS Modifier Group", g)],
				}).insert(ignore_permissions=True)
			frappe.db.set_value("RPOS Menu Item", item_code, {"image": IMG.format(img), "outlet": outlet, "disabled": 0},
								update_modified=False)
			done += 1
		except Exception as e:
			frappe.db.rollback(save_point="rpos_dish")
			frappe.clear_messages()
			frappe.log_error(title=f"Restaurant POS Saudi setup: dish {code}")
			failed.append(f"{code} ({strip_html(str(e))[:120]})")
	if frappe.db.get_value("RPOS Outlet", outlet, "outlet_name") == OUTLET:
		scope_menus(outlet)
	return f"{done} dishes" + (f"; failed: {', '.join(failed)}" if failed else "")


def scope_menus(sufra_outlet):
	"""Dishes without an outlet that are not Sufra dishes belong to the older outlet: keep them there, so each
	outlet shows only its own menu (no mixed Indian / Saudi menus)."""
	if not sufra_outlet:
		return
	other = frappe.db.get_value("RPOS Outlet", {"name": ["!=", sufra_outlet]}, "name", order_by="creation asc")
	if other:
		frappe.db.sql(
			"""update `tabRPOS Menu Item` set outlet=%s where ifnull(outlet, '')='' and item not like 'SUF-%%'""", other
		)


# --------------------------------------------------------------------------- floors
def _floors(ctx):
	if frappe.db.exists("RPOS Table", {"outlet": ctx.outlet, "disabled": 0}):
		apply_decor(ctx.outlet)
		return "outlet already has tables, left as they are"
	floor_names = []
	for i, (name, ar, section) in enumerate(FLOORS, 1):
		fname, _ = _get_or_insert("RPOS Floor", {"outlet": ctx.outlet, "floor_name": name},
								  {"floor_name": name, "floor_name_ar": ar, "section": section, "outlet": ctx.outlet, "sort_order": i})
		floor_names.append(fname)
	for i, (name, fl, shape, x, y, w, h, seats, zone) in enumerate(TABLES, 1):
		frappe.get_doc({"doctype": "RPOS Table", "table_name": name, "outlet": ctx.outlet, "floor": floor_names[fl],
						"capacity": seats, "shape": SHAPES[shape], "zone": zone, "pos_x": x, "pos_y": y, "width": w,
						"height": h, "sort_order": i, "status": "Available"}).insert(ignore_permissions=True)
	apply_decor(ctx.outlet)
	return f"{len(FLOORS)} floors, {len(TABLES)} tables"


# --------------------------------------------------------------------------- purchasing data
def _suppliers(ctx):
	from restaurant_pos.purchasing import _leaf

	group = _leaf("Supplier Group", "Raw Material")
	ctx.suppliers = {}
	for key, name, _grp in SUPPLIERS:
		sname, _ = _get_or_insert("Supplier", {"supplier_name": name},
								  {"supplier_name": name, "supplier_group": group, "supplier_type": "Company"})
		ctx.suppliers[key] = sname
	return f"{len(SUPPLIERS)} suppliers"


def _materials(ctx):
	from restaurant_pos.backoffice import create_item

	sup = ctx.suppliers or {k: frappe.db.get_value("Supplier", {"supplier_name": n}, "name") for k, n, _g in SUPPLIERS}
	for code, name, ar, uom, rate, s, _on, par, cat in MATERIALS:
		item = create_item(f"RM-{code}", name, "Raw Material", stock_uom=UOM[uom], is_stock=1)
		if frappe.db.exists("RPOS Raw Material", item):
			continue
		frappe.get_doc({"doctype": "RPOS Raw Material", "item": item, "item_name": name, "item_name_ar": ar,
						"category": cat, "uom": UOM[uom], "default_supplier": sup.get(s), "last_rate": rate,
						"par_level": par}).insert(ignore_permissions=True)
	return f"{len(MATERIALS)} materials"


# Recipe of one plate of each MENU dish: (MATERIALS code, quantity in the material's unit: kg, L or pcs).
# Pieces are whole numbers (the Nos unit allows no fractions); amounts are at most 3 decimals (1 g).
RECIPES = {
	"LMD": [("LAMB", 0.45), ("RICE", 0.25), ("SPC", 0.01), ("GHE", 0.02), ("ONI", 0.06), ("TOM", 0.05), ("CAR", 0.001), ("SLT", 0.005)],
	"CMD": [("CHKW", 0.55), ("RICE", 0.2), ("SPC", 0.007), ("GHE", 0.015), ("ONI", 0.05), ("TOM", 0.04), ("SLT", 0.004)],
	"KBS": [("CHKW", 0.5), ("RICE", 0.2), ("SPC", 0.007), ("GHE", 0.012), ("ONI", 0.06), ("TOM", 0.08), ("GAR", 0.005),
			("CAR", 0.001), ("SLT", 0.004)],
	"SLQ": [("CHKW", 0.4), ("RICE", 0.18), ("MLK", 0.3), ("BUT", 0.02), ("CRM", 0.03), ("CAR", 0.001), ("SLT", 0.004)],
	"JRS": [("WHT", 0.12), ("CHKB", 0.08), ("YOG", 0.1), ("ONI", 0.04), ("GHE", 0.015), ("SPC", 0.004), ("SLT", 0.003)],
	"MRG": [("LAMB", 0.25), ("FLR", 0.12), ("VEG", 0.15), ("TOM", 0.1), ("ONI", 0.06), ("SPC", 0.006), ("SLT", 0.004)],
	"MXG": [("LAMB", 0.18), ("BEEF", 0.15), ("CHKB", 0.15), ("ONI", 0.06), ("TOM", 0.08), ("GAR", 0.01), ("OIL", 0.02),
			("SPC", 0.005), ("SLT", 0.005), ("KHB", 2)],
	"TWK": [("CHKB", 0.25), ("YOG", 0.05), ("GAR", 0.01), ("LEM", 0.03), ("OIL", 0.02), ("POT", 0.15), ("FRY", 0.03),
			("SLT", 0.004), ("KHB", 1)],
	"KFT": [("BEEF", 0.22), ("ONI", 0.05), ("PAR", 0.01), ("TOM", 0.08), ("SPC", 0.004), ("SLT", 0.004), ("KHB", 1)],
	"HMS": [("CPEA", 0.15), ("THN", 0.04), ("LEM", 0.02), ("GAR", 0.005), ("OIL", 0.015), ("SLT", 0.002), ("KHB", 1)],
	"MTB": [("EGP", 0.25), ("THN", 0.03), ("YOG", 0.04), ("LEM", 0.015), ("GAR", 0.005), ("OIL", 0.01), ("KHB", 1)],
	"FTS": [("LET", 0.08), ("TOM", 0.08), ("CUC", 0.08), ("ONI", 0.03), ("PAR", 0.02), ("MNT", 0.005), ("LEM", 0.02),
			("OIL", 0.02), ("FRY", 0.02), ("KHB", 1)],
	"SMB": [("FLR", 0.1), ("AKW", 0.08), ("PAR", 0.005), ("FRY", 0.05), ("EGG", 1)],
	"FRS": [("POT", 0.3), ("FRY", 0.05), ("SLT", 0.003)],
	"SHK": [("EGG", 3), ("TOM", 0.2), ("ONI", 0.05), ("OIL", 0.015), ("GAR", 0.005), ("SLT", 0.003), ("KHB", 2)],
	"FUL": [("FAVA", 0.2), ("OIL", 0.02), ("LEM", 0.02), ("GAR", 0.005), ("TOM", 0.05), ("SLT", 0.003), ("KHB", 2)],
	"MTQ": [("FLR", 0.1), ("BEEF", 0.08), ("ONI", 0.04), ("FRY", 0.04), ("SPC", 0.002), ("EGG", 1)],
	"KNF": [("KNF", 0.12), ("SWC", 0.12), ("BUT", 0.04), ("SUG", 0.06), ("PIS", 0.01)],
	"LQM": [("FLR", 0.12), ("SUG", 0.02), ("FRY", 0.06), ("DBS", 0.05), ("SES", 0.005)],
	"UMA": [("FLR", 0.08), ("BUT", 0.03), ("MLK", 0.25), ("CRM", 0.05), ("SUG", 0.04), ("PIS", 0.015)],
	"QHW": [("COF", 0.025), ("CAR", 0.006), ("DAT", 0.1)],
	"KRK": [("TEA", 0.005), ("EVP", 0.06), ("SUG", 0.015), ("CAR", 0.001)],
	"SPL": [("COF", 0.018), ("MLK", 0.2), ("EVP", 0.03)],
	"LMN": [("LEM", 0.08), ("MNT", 0.01), ("SUG", 0.03)],
	"LBN": [("YOG", 0.2), ("SLT", 0.001)],
	"WTR": [("WTR", 1)],
}


def _recipes(ctx):
	"""Default recipe (BOM) for every Sufra dish that has none yet. A recipe made by the restaurant is never replaced;
	one failing dish is reported, the others are still created."""
	from restaurant_pos.recipes import save_recipe

	done, kept, failed = 0, 0, []
	for code, lines in RECIPES.items():
		item = f"SUF-{code}"
		if not frappe.db.exists("Item", item):
			continue
		if frappe.db.exists("BOM", {"item": item, "docstatus": 1}):
			kept += 1
			continue
		frappe.db.savepoint("rpos_recipe")
		try:
			save_recipe(item, [{"item": f"RM-{m}", "qty": q} for m, q in lines], ctx.company)
			done += 1
		except Exception as e:
			frappe.db.rollback(save_point="rpos_recipe")
			frappe.clear_messages()
			frappe.log_error(title=f"Restaurant POS Saudi setup: recipe {code}")
			failed.append(f"{code} ({strip_html(str(e))[:120]})")
	return f"{done} recipes" + (f", {kept} kept" if kept else "") + (f"; failed: {', '.join(failed)}" if failed else "")


def _opening_stock(ctx):
	wh = ctx.warehouse
	if not wh:
		return "no warehouse"
	items = [f"RM-{m[0]}" for m in MATERIALS]
	if frappe.db.exists("Bin", {"warehouse": wh, "item_code": ["in", items], "actual_qty": [">", 0]}):
		return "stock already present"
	sr = frappe.new_doc("Stock Reconciliation")
	sr.company = ctx.company
	sr.purpose = "Opening Stock"
	sr.expense_account = frappe.db.get_value("Account", {"company": ctx.company, "account_type": "Temporary", "is_group": 0}, "name")
	sr.posting_date = nowdate()
	for code, _n, _a, _u, rate, _s, on_hand, _p, _c in MATERIALS:
		sr.append("items", {"item_code": f"RM-{code}", "warehouse": wh, "qty": flt(on_hand), "valuation_rate": flt(rate)})
	sr.insert(ignore_permissions=True)
	sr.submit()
	return sr.name


def _users():
	from restaurant_pos.install import create_demo_users

	create_demo_users()
	return "admin@rpos.local and staff demo users (new passwords are printed in the bench migrate output)"
