"""What can be imported: every module, its columns and the headings other systems use for them.

This is the single source for the templates, the column matching, the checks and the help on the Import screen.
No frappe in here (or in core.py), so both are covered by plain unit tests.

A column:
  type     text | long | int | number | money | percent | bool | select | date | time | email | phone | color | list | secret
  req      must be filled in
  head     belongs to the whole record, not the line (bills, recipes...): enough on one of its lines
  ref      list of existing records offered as a drop-down in the Excel template (see load.reference_lists)
  alias    other headings matched automatically (compared without case, spaces and punctuation)

A module:
  group    columns that tie several lines into one record (a recipe, a bill)
  unique   for one-line records: the columns that identify it, first filled-in set wins

The order of ENTITIES is the order in which a workbook is imported: a module may refer to the ones before it.
"""

STATION_TYPES = ("Kitchen", "Bar", "Tandoor", "Dessert", "Other")
FOOD_TYPES = ("Veg", "Non-Veg", "Egg", "None")
COURSES = ("Starter", "Main", "Dessert", "Beverage", "Other")
SHAPES = ("Square", "Round", "Rectangle", "Booth", "Majlis")
ACCESS = ("Admin", "Manager", "Cashier", "Waiter", "Kitchen")
ORDER_TYPES = ("Dine-in", "Takeaway", "Delivery")
RESERVATION_STATUS = ("Booked", "Confirmed", "Completed", "Cancelled", "No-show")
ALL_BRANCHES = "All"


def C(key, label, type="text", req=False, help="", ex=(), options=None, ref=None, alias=(), head=False, min=None, max=None):
	return {"key": key, "label": label, "type": type, "req": req, "help": help, "ex": ex, "options": options, "ref": ref,
			"alias": alias, "head": head, "min": min, "max": max}


def _branch(help="Empty = the branch you are working in.", ex=()):
	return C("branch", "Branch", help=help, ex=ex, ref="branches",
			 alias=("Outlet", "Restaurant", "Store", "Location", "Outlet Name", "Branch Name", "الفرع"))


def _ar(ex=()):
	return C("name_ar", "Arabic Name", help="Shown next to the English name.", ex=ex,
			 alias=("Name (Arabic)", "Name AR", "Item Name Arabic", "Arabic", "الاسم العربي", "الاسم بالعربي"))


ENTITIES = [
	{
		"key": "branches", "label": "Branches", "icon": "home", "section": "Organisation", "unique": [("branch_name",)],
		"help": "Restaurants / outlets. A new branch gets the company's price list, VAT template and payment methods.",
		"columns": [
			C("branch_name", "Branch Name", req=True, help="Must be different for every branch.", ex=("Riyadh Olaya", "Jeddah Corniche"),
			  alias=("Branch", "Outlet", "Outlet Name", "Restaurant Name", "Store Name", "Location", "اسم الفرع")),
			_ar(("الرياض العليا", "جدة الكورنيش")),
			C("company", "Company", help="Company the branch belongs to. It must exist. Empty = company of the branch you are working in.",
			  ref="companies", alias=("Company Name", "Legal Entity")),
			C("warehouse", "Warehouse", ref="warehouses", ex=("Olaya Store", "Corniche Store"), alias=("Store Room", "Stock Location"),
			  help="Stock location of a new branch; created when it does not exist. Give each branch its own, otherwise they share one "
				   "stock. Not changed on branches that already exist."),
			C("phone", "Phone", "phone", ex=("0112345678", "0122345678"), alias=("Telephone", "Tel", "Contact Number", "Phone Number")),
			C("address", "Address", "long", ex=("Olaya St, Riyadh", "Corniche Rd, Jeddah"), alias=("Full Address", "العنوان")),
			C("vat_number", "VAT Number", ex=("300000000000003", "300000000000003"),
			  alias=("VAT No", "Tax ID", "TRN", "VAT Registration Number", "الرقم الضريبي")),
			C("cr_number", "CR Number", ex=("1010000000", "4030000000"), alias=("CR No", "Commercial Registration", "السجل التجاري")),
		],
	},
	{
		"key": "stations", "label": "Kitchen stations", "icon": "monitor", "section": "Menu", "unique": [("station_name",)],
		"help": "Where dishes are prepared. Kitchen tickets are split by station.",
		"columns": [
			C("station_name", "Station Name", req=True, ex=("Grill", "Juice Bar"),
			  alias=("Station", "Kitchen", "Kitchen Station", "Printer", "Kitchen Printer", "KDS", "Name")),
			C("station_type", "Type", "select", options=STATION_TYPES, help="Empty = Kitchen.", ex=("Kitchen", "Bar"), alias=("Station Type",)),
			C("color", "Colour", "color", help="Hex code.", ex=("#a3241c", "#1f7a8c"), alias=("Color", "Hex")),
		],
	},
	{
		"key": "categories", "label": "Menu categories", "icon": "layers", "section": "Menu", "unique": [("category_name",)],
		"help": "Groups of dishes on the order screen.",
		"columns": [
			C("category_name", "Category Name", req=True, ex=("Mains", "Beverages"),
			  alias=("Category", "Group", "Item Group", "Menu Category", "Name", "الفئة", "التصنيف")),
			_ar(("الأطباق الرئيسية", "المشروبات")),
			C("sort_order", "Order", "int", min=0, help="Position on the order screen: 1, 2, 3...", ex=(1, 2),
			  alias=("Sort Order", "Sequence", "Position", "Display Order", "Sort")),
			C("station", "Kitchen Station", ref="stations", help="Where this category is cooked. A new name creates the station.",
			  ex=("Grill", "Juice Bar"), alias=("Station", "Default Station", "Printer", "Kitchen Printer")),
			C("color", "Colour", "color", help="Hex code.", ex=("#0e5a4a", "#2f4a86"), alias=("Color", "Hex")),
		],
	},
	{
		"key": "modifiers", "label": "Modifiers", "icon": "sliders", "section": "Menu", "group": ("group_name",),
		"help": "Choices and add-ons. One line per option; repeat the group name. The lines of a group replace its options.",
		"columns": [
			C("group_name", "Group Name", req=True, help="Repeat it on every option of the group.", ex=("Spice level", "Spice level", "Extras"),
			  alias=("Modifier Group", "Group", "Option Group", "Modifier Category", "Add-on Group")),
			C("min_select", "Minimum Choices", "int", head=True, min=0, help="0 = optional, 1 = the guest must choose.", ex=(1, 1, 0),
			  alias=("Min", "Minimum", "Min Selection", "Min Choices")),
			C("max_select", "Maximum Choices", "int", head=True, min=0, help="0 = no limit.", ex=(1, 1, 3),
			  alias=("Max", "Maximum", "Max Selection", "Max Choices")),
			C("option_name", "Option Name", req=True, ex=("Mild", "Hot", "Extra cheese"),
			  alias=("Option", "Modifier", "Modifier Name", "Add-on", "Choice")),
			C("price", "Extra Price", "money", help="Added to the dish price, VAT included. Empty = 0.", ex=(0, 0, 4),
			  alias=("Option Price", "Modifier Price", "Amount", "Extra Charge")),
		],
	},
	{
		"key": "dishes", "label": "Dishes", "icon": "book", "section": "Menu", "unique": [("item_code",), ("dish_name", "branch")],
		"help": "The menu. Matched to existing dishes by item code, or by name when there is no code.",
		"columns": [
			C("item_code", "Item Code", ex=("D-101", "D-205", ""),
			  help="Code in your old system (SKU, PLU). Keep it: recipes and past sales can then refer to the code. Empty = a code is made from the name.",
			  alias=("Code", "SKU", "PLU", "Item ID", "Item No", "Product Code", "Dish Code", "Barcode", "رمز الصنف")),
			C("dish_name", "Dish Name", req=True, ex=("Chicken Kabsa", "Karak Tea", "Hummus"),
			  alias=("Name", "Item Name", "Item", "Dish", "Product", "Product Name", "Menu Item", "Name (English)", "English Name", "اسم الصنف")),
			_ar(("كبسة دجاج", "شاي كرك", "حمص")),
			C("category", "Category", req=True, ref="categories", help="A new name creates the category.", ex=("Mains", "Beverages", "Starters"),
			  alias=("Category Name", "Menu Category", "Item Group", "Group", "Item Category", "الفئة", "التصنيف")),
			C("price", "Price", "money", req=True, min=0, help="Selling price as printed on your menu (with VAT when your menu includes it).",
			  ex=(48, 8, 19.5), alias=("Selling Price", "Sale Price", "Rate", "Unit Price", "Price Incl VAT", "Menu Price", "السعر")),
			C("station", "Kitchen Station", ref="stations", help="Empty = the category's station. A new name creates the station.",
			  alias=("Station", "Printer", "Kitchen Printer", "Kitchen")),
			C("course", "Course", "select", options=COURSES, ex=("Main", "Beverage", "Starter")),
			C("food_type", "Food Type", "select", options=FOOD_TYPES, help="Empty = None.", ex=("Non-Veg", "Veg", "Veg"),
			  alias=("Veg / Non-Veg", "Diet")),
			C("calories", "Calories", "int", min=0, ex=(890, 140, 320), alias=("kcal", "Calories (kcal)", "السعرات الحرارية")),
			C("prep_time", "Prep Time (min)", "int", min=0, ex=(20, 5, 8), alias=("Prep Time", "Preparation Time", "Cooking Time")),
			C("description", "Description", "long", ex=("Spiced rice with roasted chicken", "", ""), alias=("Details", "Item Description", "الوصف")),
			C("modifier_groups", "Modifier Groups", "list", ref="modifier_groups", help="Groups the guest chooses from. They must exist or be in the sheet Modifiers.",
			  ex=("Spice level; Extras", "", ""), alias=("Modifiers", "Options", "Add-ons")),
			C("is_signature", "Signature Dish", "bool", ex=("Yes", "No", "No"), alias=("Signature", "Featured")),
			C("available", "Available", "bool", help="No = shown as sold out. Empty = Yes.", ex=("Yes", "Yes", "Yes"), alias=("Is Available",)),
			C("hidden", "Hidden", "bool", help="Yes = not on the order screen at all.", ex=("No", "No", "No"), alias=("Disabled", "Inactive")),
			C("image", "Photo Link", "long", help="Web address of the photo (https://...). You can also add photos later in Menu.",
			  alias=("Image", "Photo", "Image URL", "Picture", "Photo URL")),
			_branch("Empty = the branch you are working in. All = sold in every branch.", ("", ALL_BRANCHES, "")),
		],
	},
	{
		"key": "portions", "label": "Dish portions", "icon": "scissors", "section": "Menu", "group": ("dish", "branch"),
		"help": "Sizes with their own price (half / full, small / large). One line per size. The lines of a dish replace its portions.",
		"columns": [
			C("dish", "Dish", req=True, help="Item code or exact name of the dish.", ex=("D-101", "D-101"),
			  alias=("Item Code", "Dish Code", "Dish Name", "Item", "Item Name", "Product")),
			C("portion_name", "Portion Name", req=True, ex=("Half", "Full"), alias=("Portion", "Size", "Variant", "Variant Name", "Size Name")),
			C("price", "Price", "money", req=True, min=0, help="Full price of this size.", ex=(29, 48),
			  alias=("Rate", "Selling Price", "Unit Price", "Portion Price")),
			_branch("Only needed when two branches have a dish with the same name."),
		],
	},
	{
		"key": "suppliers", "label": "Suppliers", "icon": "truck", "section": "Purchasing & recipes", "unique": [("supplier_name",)],
		"help": "Companies you buy from.",
		"columns": [
			C("supplier_name", "Supplier Name", req=True, ex=("Najd Meat Co.", "Fresh Farms"),
			  alias=("Supplier", "Vendor", "Vendor Name", "Name", "Company Name", "المورد", "اسم المورد")),
			C("supplier_group", "Supplier Group", ref="supplier_groups", help="Empty = Raw Material. A new name creates the group.",
			  alias=("Group", "Vendor Group")),
			C("mobile", "Mobile", "phone", ex=("0501234567", "0557654321"),
			  alias=("Phone", "Mobile No", "Mobile Number", "Phone Number", "Contact Number", "Tel", "الجوال")),
			C("email", "Email", "email", ex=("sales@najdmeat.example", ""), alias=("Email Address", "Email ID")),
			C("vat_number", "VAT Number", ex=("300000000000003", ""), alias=("VAT No", "Tax ID", "TRN", "الرقم الضريبي")),
		],
	},
	{
		"key": "materials", "label": "Raw materials", "icon": "package", "section": "Purchasing & recipes", "unique": [("item_code",), ("material_name",)],
		"help": "Ingredients and packaging you buy and count. Matched by code, or by name when there is no code.",
		"columns": [
			C("item_code", "Material Code", help="Code in your old system. Empty = a code is made from the name.", ex=("RM-001", "RM-002", "RM-003"),
			  alias=("Code", "Item Code", "SKU", "Ingredient Code", "Item ID", "Item No", "Barcode")),
			C("material_name", "Material Name", req=True, ex=("Basmati rice", "Whole chicken", "Loose tea"),
			  alias=("Material", "Name", "Item Name", "Ingredient", "Ingredient Name", "Raw Material", "Item", "Product Name")),
			_ar(("أرز بسمتي", "دجاج كامل", "شاي")),
			C("category", "Category", ex=("Dry goods", "Meat", "Dry goods"), alias=("Material Category", "Group", "Item Group")),
			C("uom", "Unit", req=True, ref="uoms", help="Unit you count stock in: Kg, Litre, Nos... It cannot be changed later.", ex=("Kg", "Kg", "Kg"),
			  alias=("UOM", "Unit of Measure", "Stock Unit", "Stock UOM", "Storage Unit", "الوحدة")),
			C("supplier", "Default Supplier", ref="suppliers", help="A new name creates the supplier.", ex=("Fresh Farms", "Najd Meat Co.", ""),
			  alias=("Supplier", "Supplier Name", "Vendor")),
			C("last_rate", "Last Purchase Price", "money", min=0, help="Price for one unit, without VAT.", ex=(7.5, 16, 42),
			  alias=("Cost", "Unit Cost", "Last Rate", "Purchase Price", "Cost Price", "Rate", "Price", "Buying Price")),
			C("par_level", "Par Level", "number", min=0, help="Quantity you want to have in stock.", ex=(50, 40, 5),
			  alias=("Par", "Reorder Level", "Minimum Stock", "Min Stock", "Min Level")),
		],
	},
	{
		"key": "recipes", "label": "Recipes", "icon": "flame", "section": "Purchasing & recipes", "group": ("dish", "branch"),
		"help": "Raw materials in ONE plate. One line per material. The lines of a dish replace its recipe.",
		"columns": [
			C("dish", "Dish", req=True, help="Item code or exact name of the dish.", ex=("D-101", "D-101", "D-205"),
			  alias=("Item Code", "Dish Code", "Dish Name", "Item", "Item Name", "Product", "Recipe", "Recipe Name")),
			C("material", "Material", req=True, ref="materials", help="Code or exact name of the raw material.", ex=("RM-001", "RM-002", "RM-003"),
			  alias=("Material Code", "Ingredient Code", "Material Name", "Ingredient", "Ingredient Name", "Raw Material")),
			C("qty", "Quantity per Plate", "number", req=True, ex=(200, 0.5, 5), alias=("Quantity", "Qty", "Qty per Plate", "Usage")),
			C("uom", "Unit", ref="uoms", help="Empty = the material's own unit. Gram / Kg and Millilitre / Litre are converted for you.", ex=("Gram", "Kg", "Gram"),
			  alias=("UOM", "Unit of Measure", "Recipe Unit", "Ingredient Unit")),
			_branch("Only needed when two branches have a dish with the same name."),
		],
	},
	{
		"key": "opening_stock", "label": "Opening stock", "icon": "clipboard", "section": "Purchasing & recipes", "unique": [("material", "branch")],
		"help": "Counted stock on the day you start. Posted to ERPNext stock and accounts as opening stock. Materials that already have "
				"stock movements in the branch's warehouse are skipped.",
		"columns": [
			C("material", "Material", req=True, ref="materials", help="Code or exact name of the raw material.", ex=("RM-001", "RM-002"),
			  alias=("Material Code", "Item Code", "SKU", "Material Name", "Item", "Item Name", "Ingredient", "Raw Material")),
			C("qty", "Quantity", "number", req=True, min=0, help="In the material's own unit.", ex=(120, 35.5),
			  alias=("Qty", "Counted Qty", "On Hand", "Stock", "Opening Qty", "Closing Stock", "Current Stock", "Balance")),
			C("rate", "Cost per Unit", "money", min=0, help="Without VAT. Empty = the material's last purchase price.", ex=(7.5, 16),
			  alias=("Cost", "Unit Cost", "Rate", "Valuation Rate", "Average Cost", "Avg Cost")),
			C("date", "Count Date", "date", help="Empty = today.", alias=("Date", "Posting Date", "As of Date")),
			_branch(),
		],
	},
	{
		"key": "floors", "label": "Floors", "icon": "layout", "section": "Floor, staff & service", "unique": [("floor_name", "branch")],
		"help": "Dining areas.",
		"columns": [
			C("floor_name", "Floor Name", req=True, ex=("Ground Floor", "Family Section"), alias=("Floor", "Area", "Hall", "Name")),
			_ar(("الدور الأرضي", "قسم العائلات")),
			C("section", "Section", help="Short description.", ex=("Main hall", "Booths"), alias=("Description",)),
			C("sort_order", "Order", "int", min=0, ex=(1, 2), alias=("Sort Order", "Sequence", "Position")),
			_branch(),
		],
	},
	{
		"key": "tables", "label": "Tables", "icon": "grid", "section": "Floor, staff & service", "unique": [("table_name", "branch")],
		"help": "Tables are laid out in a grid; drag them into place afterwards in the floor editor.",
		"columns": [
			C("table_name", "Table Name", req=True, help="Name or number, different for every table of the branch.", ex=("T1", "T2", "F1"),
			  alias=("Table", "Table No", "Table Number", "Number", "رقم الطاولة")),
			C("floor", "Floor", req=True, ref="floors", help="A new name creates the floor.", ex=("Ground Floor", "Ground Floor", "Family Section"),
			  alias=("Floor Name", "Area", "Section", "Hall")),
			C("capacity", "Seats", "int", min=1, help="Empty = 4.", ex=(4, 4, 8), alias=("Capacity", "Covers", "Pax", "No of Seats", "Chairs")),
			C("shape", "Shape", "select", options=SHAPES, help="Empty = Square.", ex=("Square", "Round", "Booth"), alias=("Table Shape",)),
			C("zone", "Zone", ex=("Window", "", ""), alias=("Table Zone",)),
			_branch(),
		],
	},
	{
		"key": "staff", "label": "Users", "icon": "users", "section": "Floor, staff & service", "unique": [("email",), ("staff_name", "branch")],
		"help": "Staff and their logins. Without an email the person is saved (wages, past sales) but cannot log in.",
		"columns": [
			C("staff_name", "Full Name", req=True, ex=("Omar Al-Harbi", "Joy Santos"),
			  alias=("Name", "Staff Name", "Employee", "Employee Name", "User", "User Name", "الاسم")),
			C("role_type", "Access", "select", req=True, options=ACCESS, help="What the person may do in the POS.", ex=("Cashier", "Waiter"),
			  alias=("Role", "User Type", "Access Level", "Duty", "User Role")),
			C("email", "Login Email", "email", ex=("omar@restaurant.example", ""), alias=("Email", "Email Address", "Login", "User ID")),
			C("password", "First Password", "secret", alias=("Password",),
			  help="For new logins, at least 6 characters. Empty = the person uses \"Forgot password\", or an Admin sets one in Users. "
				   "Never changes an existing login. Delete the file after the import."),
			C("active", "Active", "bool", help="Empty = Yes.", ex=("Yes", "Yes"), alias=("Enabled", "Is Active")),
			C("floors", "Floors", "list", ref="floors", help="Floors a cashier, waiter or cook is limited to. Empty = all.", ex=("", "Ground Floor"),
			  alias=("Assigned Floors", "Floor")),
			C("job_title", "Job Title", ex=("Cashier", "Senior waiter"), alias=("Designation", "Position", "Title")),
			C("monthly_wage", "Monthly Wage", "money", min=0, ex=(5670, 3100), alias=("Salary", "Wage", "Gross Salary", "Monthly Salary", "Monthly Gross Wage")),
			C("gosi_wage", "GOSI Wage", "money", min=0, help="Empty = the monthly wage.", alias=("GOSI Registered Wage", "GOSI Salary")),
			C("is_saudi", "Saudi National", "bool", ex=("Yes", "No"), alias=("Saudi",)),
			C("qiwa_documented", "Qiwa Contract", "bool", help="Contract documented in Qiwa (Saudi nationals).", ex=("Yes", "No"), alias=("Qiwa",)),
			_branch(),
		],
	},
	{
		"key": "customers", "label": "Customers", "icon": "user", "section": "Guests", "unique": [("mobile",), ("customer_name",)],
		"help": "Guests and house-account customers. Matched by mobile number, or by name when there is no number.",
		"columns": [
			C("customer_name", "Customer Name", req=True, ex=("Sara Al-Qahtani", "Riyadh Events Co."),
			  alias=("Name", "Customer", "Guest", "Guest Name", "Full Name", "Client", "Client Name", "اسم العميل")),
			C("mobile", "Mobile", "phone", ex=("0501234567", "0112345678"),
			  alias=("Phone", "Mobile No", "Mobile Number", "Phone Number", "Contact Number", "Tel", "الجوال")),
			C("email", "Email", "email", ex=("", "accounts@events.example"), alias=("Email Address", "Email ID")),
			C("customer_type", "Type", "select", options=("Individual", "Company"), help="Empty = Individual.", ex=("Individual", "Company"),
			  alias=("Customer Type",)),
			C("vat_number", "VAT Number", help="For companies that need a tax invoice.", ex=("", "300000000000003"),
			  alias=("VAT No", "Tax ID", "TRN", "الرقم الضريبي")),
		],
	},
	{
		"key": "platforms", "label": "Delivery platforms", "icon": "bag", "section": "Floor, staff & service", "unique": [("platform", "branch")],
		"help": "Commission and cost terms per delivery app, used by the delivery profit report.",
		"columns": [
			C("platform", "Platform", req=True, help="A new name creates the customer record the app's bills are booked on.", ex=("HungerStation", "Jahez"),
			  alias=("Platform Name", "App", "Delivery App", "Aggregator", "Customer")),
			C("commission", "Commission %", "percent", min=0, max=100, ex=(22, 20), alias=("Commission",)),
			C("promo", "Promo %", "percent", min=0, max=100, help="Your share of the app's promotions.", ex=(0, 5), alias=("Promo", "Promotion %")),
			C("cost_per_order", "Cost per Order", "money", min=0, help="Packaging and fixed fees.", ex=(2, 2), alias=("Fee per Order", "Packaging Cost")),
			_branch(),
		],
	},
	{
		"key": "reasons", "label": "Discount reasons", "icon": "percent", "section": "Floor, staff & service", "unique": [("reason",)],
		"help": "Reasons staff pick from when they give a discount.",
		"columns": [C("reason", "Reason", req=True, ex=("Staff meal", "Complaint"), alias=("Discount Reason", "Discount", "Discount Name", "Name"))],
	},
	{
		"key": "reservations", "label": "Reservations", "icon": "clock", "section": "Guests", "unique": [("guest_name", "date", "time", "branch")],
		"help": "Bookings. Not for branches connected to Eat App: there, bookings come from Eat App.",
		"columns": [
			C("guest_name", "Guest Name", req=True, ex=("Mohammed Ali", "Sara"), alias=("Name", "Guest", "Customer", "Customer Name")),
			C("phone", "Phone", "phone", ex=("0501234567", "0557654321"), alias=("Mobile", "Mobile No", "Mobile Number", "Phone Number", "Contact Number")),
			C("email", "Email", "email", alias=("Email Address",)),
			C("party_size", "Guests", "int", req=True, min=1, ex=(4, 2), alias=("Party Size", "Covers", "Pax", "Number of Guests", "No of Guests", "Persons")),
			C("date", "Date", "date", req=True, ex=("2027-01-15", "2027-01-15"), alias=("Booking Date", "Reservation Date", "Visit Date")),
			C("time", "Time", "time", req=True, ex=("20:30", "21:00"), alias=("Booking Time", "Reservation Time", "Start Time")),
			C("tables", "Tables", "list", ex=("T1; T2", ""), help="Names of existing tables.", alias=("Table", "Table No", "Table Name", "Table Number")),
			C("status", "Status", "select", options=RESERVATION_STATUS, help="Empty = Confirmed, or Completed when the date has passed.",
			  ex=("Confirmed", ""), alias=("Booking Status", "Reservation Status")),
			C("notes", "Notes", "long", ex=("Birthday", ""), alias=("Note", "Comments", "Special Request", "Remarks")),
			_branch(),
		],
	},
	{
		"key": "past_bills", "label": "Past sales", "icon": "receipt", "section": "History", "group": ("bill_no", "branch"),
		"help": "Bills from your old POS, for reports only: no invoice, payment or stock entry is posted. One line per dish; repeat the bill "
				"number. A bill number that was already imported is skipped.",
		"columns": [
			C("bill_no", "Bill Number", req=True, help="Repeat it on every line of the bill.", ex=("10234", "10234", "10235"),
			  alias=("Bill No", "Bill", "Invoice", "Invoice No", "Invoice Number", "Receipt No", "Receipt Number", "Check No", "Check Number", "Order No",
					 "رقم الفاتورة")),
			C("date", "Date", "date", req=True, head=True, ex=("2026-10-01", "2026-10-01", "2026-10-01"),
			  alias=("Bill Date", "Invoice Date", "Business Date", "Order Date", "Sales Date", "التاريخ")),
			C("time", "Time", "time", head=True, help="Time it was paid, used by the hourly reports. Empty = 12:00.", ex=("13:45", "13:45", "20:10"),
			  alias=("Bill Time", "Invoice Time", "Order Time", "Closed At", "الوقت")),
			C("order_type", "Order Type", "select", options=ORDER_TYPES, head=True, help="Empty = Dine-in when a table is given, otherwise Takeaway.",
			  ex=("Dine-in", "Dine-in", "Delivery"), alias=("Service Type", "Channel", "Order Mode", "Sale Type")),
			C("table", "Table", head=True, ex=("T1", "T1", ""), alias=("Table No", "Table Name", "Table Number")),
			C("guests", "Guests", "int", head=True, min=1, ex=(2, 2, ""), alias=("Covers", "Pax", "Party Size", "No of Guests")),
			C("customer", "Customer", head=True, help="Name or mobile; for delivery, the app. Empty = walk-in. A new name creates the customer.",
			  ex=("", "", "Jahez"), alias=("Customer Name", "Guest Name", "Platform", "Aggregator", "Delivery App")),
			C("waiter", "Waiter", head=True, help="Full name as in Users. Unknown names are left out.", ex=("Joy Santos", "Joy Santos", ""),
			  alias=("Server", "Waiter Name", "Captain", "Server Name")),
			C("cashier", "Cashier", head=True, help="Full name as in Users. Unknown names are left out.", ex=("Omar Al-Harbi", "Omar Al-Harbi", "Omar Al-Harbi"),
			  alias=("Cashier Name", "Closed By", "Settled By")),
			C("dish", "Dish", req=True, help="Item code or name. A dish that is no longer on the menu is added as a hidden dish in the category \"Old menu\".",
			  ex=("D-101", "D-205", "D-101"), alias=("Item Code", "SKU", "Item", "Item Name", "Dish Name", "Product", "Product Name", "Menu Item")),
			C("qty", "Quantity", "number", req=True, ex=(2, 2, 1), alias=("Qty", "Quantity Sold", "Sold Qty", "الكمية")),
			C("price", "Unit Price", "money", req=True, min=0, help="Price of one, VAT included, before discount.", ex=(48, 8, 48),
			  alias=("Price", "Rate", "Selling Price", "Item Price", "السعر")),
			C("discount", "Bill Discount", "money", head=True, min=0, help="Discount on the whole bill, VAT included.", ex=(10, 10, ""),
			  alias=("Total Discount", "Discount Amount", "Discount", "الخصم")),
			C("service_charge", "Service Charge", "money", head=True, min=0, help="Amount added on top of the dishes, for the whole bill.",
			  alias=("Service Fee",)),
			C("tip", "Tip", "money", head=True, min=0, alias=("Tips", "Gratuity", "Tip Amount")),
			C("vat", "VAT Amount", "money", head=True, min=0, help="VAT inside the whole bill. Empty = worked out from the branch's VAT rate.",
			  alias=("Total VAT", "Total Tax", "VAT", "Tax", "Tax Amount", "الضريبة")),
			C("payment", "Payment Method", req=True, head=True, ref="payment_modes", help="For a split payment write Cash=50; Mada=52",
			  ex=("Cash=50; Mada=52", "Cash=50; Mada=52", "Mada"),
			  alias=("Payment", "Payment Mode", "Payment Type", "Mode of Payment", "Tender", "Paid By", "طريقة الدفع")),
			C("total", "Bill Total", "money", head=True, min=0, help="Optional control: the bill is refused when its lines do not add up to this.",
			  ex=(102, 102, 48), alias=("Grand Total", "Invoice Total", "Amount Paid", "الإجمالي")),
			_branch(),
		],
	},
	{
		"key": "past_purchases", "label": "Past purchases", "icon": "truck", "section": "History", "group": ("invoice_no", "supplier", "branch"),
		"help": "Supplier invoices from before you started, for price history and reports only: no stock or accounting entry is posted. One line "
				"per material; repeat the invoice number. An invoice that was already imported is skipped.",
		"columns": [
			C("invoice_no", "Invoice Number", req=True, help="Repeat it on every line of the invoice.", ex=("INV-881", "INV-881", "INV-902"),
			  alias=("Invoice", "Invoice No", "Bill No", "Bill Number", "Purchase No", "PO Number", "GRN No", "Supplier Invoice No")),
			C("supplier", "Supplier", req=True, ref="suppliers", help="Repeat it on every line. A new name creates the supplier.",
			  ex=("Najd Meat Co.", "Najd Meat Co.", "Fresh Farms"), alias=("Supplier Name", "Vendor", "Vendor Name")),
			C("date", "Date", "date", req=True, head=True, help="Day the goods were received.", ex=("2026-10-01", "2026-10-01", "2026-10-03"),
			  alias=("Received Date", "Receipt Date", "GRN Date", "Invoice Date", "Purchase Date", "Bill Date")),
			C("material", "Material", req=True, ref="materials", help="Code or exact name of the raw material.", ex=("RM-002", "RM-001", "RM-001"),
			  alias=("Material Code", "Item Code", "SKU", "Material Name", "Item", "Item Name", "Ingredient", "Raw Material")),
			C("qty", "Quantity", "number", req=True, help="In the material's own unit.", ex=(30, 50, 25), alias=("Received Qty", "Quantity Received", "Qty")),
			C("rate", "Price per Unit", "money", req=True, min=0, help="Without VAT.", ex=(16, 7.5, 7.2),
			  alias=("Rate", "Unit Price", "Price", "Unit Cost", "Cost", "Purchase Price")),
			C("vat_percent", "VAT %", "percent", head=True, min=0, max=100, help="Empty = the branch's purchase VAT rate.", ex=(15, 15, 15),
			  alias=("Tax %", "VAT Rate", "Tax Rate")),
			_branch(),
		],
	},
]
BY_KEY = {e["key"]: e for e in ENTITIES}
