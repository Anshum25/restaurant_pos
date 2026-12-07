"""Reading, matching and cleaning import files, and writing the templates. Plain Python: no frappe, no database."""

import csv
import io
import re
from datetime import date, datetime, time, timedelta

from restaurant_pos.importer.schema import BY_KEY, ENTITIES

MAX_ROWS = 20000  # per sheet
MAX_COLS = 100
HEADER_SCAN = 15  # exports often have a title above the headings
README = "Read me"
LISTS = "Lists"
EXAMPLE = "Example"

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")
_SPACES = re.compile(r"\s+")
_CURRENCY = re.compile(r"(?i)sar|s\.r\.?|sr|ر\s*\.?\s*س\.?|ريال|﷼|⃁|%")
_YES = {"yes", "y", "true", "1", "نعم", "active", "enabled"}
_NO = {"no", "n", "false", "0", "لا", "inactive", "disabled"}
SYNONYMS = {  # what old systems call our fixed choices
	"role_type": {"owner": "Admin", "administrator": "Admin", "supervisor": "Manager", "server": "Waiter", "captain": "Waiter",
				  "waitress": "Waiter", "chef": "Kitchen", "cook": "Kitchen"},
	"order_type": {"dinein": "Dine-in", "dine in": "Dine-in", "eat in": "Dine-in", "take away": "Takeaway", "take-away": "Takeaway",
				   "takeout": "Takeaway", "pickup": "Takeaway", "pick up": "Takeaway", "to go": "Takeaway", "home delivery": "Delivery"},
	"food_type": {"vegetarian": "Veg", "vegan": "Veg", "non veg": "Non-Veg", "nonveg": "Non-Veg", "non vegetarian": "Non-Veg"},
	"course": {"starters": "Starter", "appetizer": "Starter", "mains": "Main", "main course": "Main", "desserts": "Dessert",
			   "beverages": "Beverage", "drink": "Beverage", "drinks": "Beverage"},
	"shape": {"circle": "Round", "rectangular": "Rectangle"},
	"status": {"noshow": "No-show", "no show": "No-show", "canceled": "Cancelled", "done": "Completed"},
	"customer_type": {"person": "Individual", "business": "Company"},
}


class FileError(Exception):
	"""The file cannot be used at all."""


class ValueProblem(Exception):
	"""One cell is not usable."""


# --------------------------------------------------------------------------- small helpers
def clean(v):
	"""Cell as tidy text."""
	if v is None:
		return ""
	if isinstance(v, bool):
		return "Yes" if v else "No"
	if isinstance(v, float):
		return str(int(v)) if v.is_integer() else repr(v)
	if isinstance(v, datetime):
		return v.strftime("%Y-%m-%d") if v.time() == time() else v.strftime("%Y-%m-%d %H:%M:%S")
	if isinstance(v, date):
		return v.isoformat()
	return re.sub("[\u200e\u200f\ufeff]", "", str(v).replace("\u00a0", " ")).strip()


def fold(v):
	"""Form used to compare names: no case, no double spaces."""
	return _SPACES.sub(" ", clean(v)).casefold()


def norm_header(v):
	return re.sub(r"[\W_]+", "", clean(v).replace("%", " percent ").casefold())


def phone_key(v):
	"""Same person whether the number is written 0501234567, +966 50 123 4567 or 00966501234567."""
	d = re.sub(r"\D", "", clean(v).translate(_DIGITS))
	d = d.removeprefix("00")
	d = d[3:] if d.startswith("966") and len(d) > 10 else d
	return d.lstrip("0")


# --------------------------------------------------------------------------- cell -> value
def to_number(v):
	if isinstance(v, (int, float)) and not isinstance(v, bool):
		n = float(v)
	else:
		s = _SPACES.sub("", _CURRENCY.sub("", clean(v).translate(_DIGITS)))
		if "," in s and "." in s:
			# the last separator is the decimal one: 1,234.50 or 1.234,50
			s = s.replace(",", "") if s.rfind(".") > s.rfind(",") else s.replace(".", "").replace(",", ".")
		elif "," in s:
			# 1,234 = thousands; 12,5 and 0,250 = decimals
			s = s.replace(",", "") if re.fullmatch(r"-?[1-9]\d{0,2}(,\d{3})+", s) else s.replace(",", ".")
		if not re.fullmatch(r"-?(\d+\.?\d*|\.\d+)", s):
			raise ValueProblem(f'"{clean(v)}" is not a number')
		n = float(s)
	if not abs(n) <= 1e12:
		raise ValueProblem(f'"{clean(v)}" is not a usable number')
	return n


_DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y", "%d-%b-%Y", "%d %b %Y", "%d-%b-%y", "%d %B %Y")


def to_date(v):
	d = None
	if isinstance(v, datetime):
		d = v.date()
	elif isinstance(v, date):
		d = v
	elif isinstance(v, (int, float)) and not isinstance(v, bool):
		if 30000 < v < 80000:  # Excel day number in a cell that lost its date format
			d = (datetime(1899, 12, 30) + timedelta(days=float(v))).date()
	else:
		s = clean(v).translate(_DIGITS)
		s = re.sub(r"^(\d+[-/.]\d+[-/.]\d+)[T ].*$", r"\1", s)  # date with a time behind it
		for f in _DATE_FORMATS:
			try:
				d = datetime.strptime(s, f).date()
				break
			except ValueError:
				continue
	if d is None:
		raise ValueProblem(f'"{clean(v)}" is not a date. Write it as 2026-12-31 or 31/12/2026 (day first)')
	if not 1990 <= d.year <= 2100:
		raise ValueProblem(f'"{clean(v)}": the year must be a Gregorian year (Hijri dates are not converted)')
	return d


def to_time(v):
	if isinstance(v, (datetime, time)):
		return v.strftime("%H:%M:%S")
	if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1:
		return (datetime(2000, 1, 1) + timedelta(seconds=round(v * 86400))).strftime("%H:%M:%S")
	s = clean(v).translate(_DIGITS).upper()
	s = re.sub(r"^\d+[-/.]\d+[-/.]\d+[T ]+", "", s)  # time with a date in front of it
	s = re.sub(r"\s*ص$", " AM", re.sub(r"\s*م$", " PM", s))
	s = re.sub(r"\s*([AP])\.?M\.?$", r" \1M", s)
	for f in ("%H:%M:%S", "%H:%M", "%I:%M %p", "%I:%M:%S %p", "%I %p"):
		try:
			return datetime.strptime(s, f).strftime("%H:%M:%S")
		except ValueError:
			continue
	raise ValueProblem(f'"{clean(v)}" is not a time. Write it as 20:30')


def _to_select(col, s):
	k = fold(s)
	hit = next((o for o in col["options"] if fold(o) == k), None) or SYNONYMS.get(col["key"], {}).get(k)
	if not hit:
		raise ValueProblem(f'"{s}" is not one of: {", ".join(col["options"])}')
	return hit


def _to_bool(_col, s):
	k = fold(s)
	if k not in _YES and k not in _NO:
		raise ValueProblem(f'"{s}" must be Yes or No')
	return 1 if k in _YES else 0


def _to_list(_col, s):
	return [x for x in (_SPACES.sub(" ", p).strip() for p in re.split(r"[;\n|]", s)) if x]


def _to_email(_col, s):
	s = s.lower()
	if not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>.]+", s):
		raise ValueProblem(f'"{s}" is not an email address')
	return s


def _to_phone(_col, s):
	s = s.translate(_DIGITS)
	if not re.fullmatch(r"[0-9 +\-().]{3,20}", s) or len(re.sub(r"\D", "", s)) < 3:
		raise ValueProblem(f'"{s}" is not a phone number (one number per cell)')
	return s


def _to_color(_col, s):
	c = s if s.startswith("#") else "#" + s
	if not re.fullmatch(r"#[0-9a-fA-F]{6}", c):
		raise ValueProblem(f'"{s}" is not a colour code such as #0e5a4a')
	return c.lower()


def _to_text(_col, s):
	s = _SPACES.sub(" ", s)
	if len(s) > 140:
		raise ValueProblem("longer than 140 characters")
	return s


_TEXT_TYPES = {"select": _to_select, "bool": _to_bool, "list": _to_list, "email": _to_email, "phone": _to_phone, "color": _to_color,
			   "text": _to_text, "long": lambda _col, s: s, "secret": lambda _col, s: s}


def to_value(col, v):
	"""Clean value of a filled-in cell, or ValueProblem."""
	t = col["type"]
	if t == "date":
		return to_date(v)
	if t == "time":
		return to_time(v)
	if t in _TEXT_TYPES:
		return _TEXT_TYPES[t](col, clean(v))
	n = to_number(v)
	if t == "int":
		if n != int(n):
			raise ValueProblem(f"{clean(v)} must be a whole number")
		n = int(n)
	if col["min"] is not None and n < col["min"]:
		raise ValueProblem(f"{clean(v)} is too low (minimum {col['min']})")
	if col["max"] is not None and n > col["max"]:
		raise ValueProblem(f"{clean(v)} is too high (maximum {col['max']})")
	return n


# --------------------------------------------------------------------------- files -> rows
def _decode(content):
	if content[:2] in (b"\xff\xfe", b"\xfe\xff"):
		return content.decode("utf-16", errors="replace")
	for enc in ("utf-8-sig", "cp1256"):  # cp1256: "CSV" saved by Excel on an Arabic Windows
		try:
			return content.decode(enc)
		except UnicodeDecodeError:
			continue
	raise FileError("The file's text encoding is not supported. Save it as CSV UTF-8 or as Excel (.xlsx).")


def _read_csv(content):
	text = _decode(content)
	head = "\n".join(text.splitlines()[:HEADER_SCAN])

	def widest(delimiter):
		try:
			return max((len(r) for r in csv.reader(io.StringIO(head), delimiter=delimiter)), default=0)
		except csv.Error:
			return 0

	delimiter = max((",", ";", "\t", "|"), key=widest)
	rows = []
	try:
		for r in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter):
			rows.append(r[:MAX_COLS])
			if len(rows) > MAX_ROWS + HEADER_SCAN:
				break
	except csv.Error as e:
		raise FileError(f"The CSV file could not be read: {e}") from e
	return [("", rows)]


def _cell(c):
	v = c.value
	# 20% typed in Excel is stored as 0.2
	if isinstance(v, (int, float)) and not isinstance(v, bool) and "%" in str(getattr(c, "number_format", "") or ""):
		return round(v * 100, 6)
	return v


def _read_xlsx(content):
	from openpyxl import load_workbook

	try:
		wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
		out = []
		for ws in wb.worksheets:
			ws.reset_dimensions()  # some systems write a wrong size, which would hide rows
			rows, blank = [], 0
			for r in ws.iter_rows(max_col=MAX_COLS):
				vals = [_cell(c) for c in r]
				while vals and vals[-1] in (None, ""):
					vals.pop()
				blank = 0 if vals else blank + 1
				rows.append(vals)
				if len(rows) > MAX_ROWS + HEADER_SCAN or blank > 1000:  # formatted but empty
					break
			out.append((ws.title, rows))
		return out
	except Exception as e:
		raise FileError("The Excel file could not be read. Open it in Excel and save it again as .xlsx.") from e


def read_file(filename, content):
	"""[(sheet title, rows)] of a .csv or .xlsx file."""
	ext = (filename or "").rsplit(".", 1)[-1].lower()
	if content[:4] == b"PK\x03\x04":
		return _read_xlsx(content)
	if content[:4] == b"\xd0\xcf\x11\xe0" or ext == "xls":
		raise FileError("This is an old or password-protected Excel file. Save it without a password as Excel Workbook (.xlsx).")
	if ext not in ("csv", "txt", "tsv"):
		raise FileError("Choose an Excel (.xlsx) or CSV file.")
	return _read_csv(content)


def match_columns(entity, headers):
	"""{column key: position in the file}. Our own heading first, then the headings other systems use, in order of preference."""
	norm = [norm_header(h) for h in headers]
	out, used = {}, set()
	for names in (lambda c: (c["label"],), lambda c: (c["key"], *c["alias"])):
		for col in entity["columns"]:
			if col["key"] in out:
				continue
			for n in map(norm_header, names(col)):
				i = next((i for i, h in enumerate(norm) if h and h == n and i not in used), None)
				if i is not None:
					out[col["key"]] = i
					used.add(i)
					break
	return out


def to_sheet(entity, rows):
	"""Find the heading line and match its columns. Data rows keep their line number in the file."""
	best, best_n = None, 0
	for i, r in enumerate(rows[:HEADER_SCAN]):
		n = len(match_columns(entity, r))
		if n > best_n:
			best, best_n = i, n
	if best is None:
		best = next((i for i, r in enumerate(rows[:HEADER_SCAN]) if any(clean(v) for v in r)), None)
	if best is None:
		return None
	headers = [clean(h) for h in rows[best]]
	while headers and not headers[-1]:
		headers.pop()
	data = [(i + 1, list(r)) for i, r in enumerate(rows) if i > best and any(clean(v) for v in r)]
	return {"entity": entity["key"], "headers": headers, "rows": data, "mapping": match_columns(entity, headers)}


def find_sheets(sheets, entity_key=None):
	"""Sheets of the file to import, in the order they must be imported.
	One module chosen: its sheet, else the first one with data. None: every sheet named after a module."""
	named = {norm_header(t): rows for t, rows in sheets}
	if entity_key:
		e = BY_KEY[entity_key]
		rows = named.get(norm_header(e["label"]))
		if rows is None:
			rows = next((r for t, r in sheets if t not in (README, LISTS, EXAMPLE) and any(clean(v) for x in r for v in x)), None)
		found = [to_sheet(e, rows)] if rows else []
	else:
		found = [to_sheet(e, named[norm_header(e["label"])]) for e in ENTITIES if norm_header(e["label"]) in named]
	found = [s for s in found if s and s["rows"]]
	for s in found:
		if len(s["rows"]) > MAX_ROWS:
			raise FileError(f"{BY_KEY[s['entity']]['label']}: more than {MAX_ROWS:,} rows. Split the file and import the parts one after the other.")
	return found


# --------------------------------------------------------------------------- rows -> records
def missing_columns(entity, mapping):
	return [c["label"] for c in entity["columns"] if c["req"] and c["key"] not in mapping]


def _parse_rows(cols, rows, mapping):
	for no, raw in rows:
		vals, errs = {}, []
		for c in cols:
			i = mapping[c["key"]]
			v = raw[i] if i < len(raw) else None
			if not clean(v):
				if c["req"] and not c["head"]:
					errs.append(f"{c['label']} is empty")
				continue
			try:
				vals[c["key"]] = to_value(c, v)
			except ValueProblem as e:
				errs.append(f"{c['label']}: {e}")
		yield no, vals, errs


def build_records(entity, rows, mapping):
	"""(records, problems). A record is {"head": values, "lines": [values], "rows": [line numbers]}; empty cells are left out.
	A problem is (line numbers, message): one bad line keeps its whole record out, so no bill or recipe goes in half."""
	cols = [c for c in entity["columns"] if c["key"] in mapping]
	parsed = _parse_rows(cols, rows, mapping)
	found, problems = _grouped(entity, cols, parsed) if entity.get("group") else _single(entity, parsed)
	ok = []
	for r in found:
		errs = r.pop("errors")
		if errs:
			problems.append((r["rows"], "; ".join(errs[:5]) + (f" (+{len(errs) - 5} more)" if len(errs) > 5 else "")))
		else:
			ok.append(r)
	return ok, sorted(problems, key=lambda p: p[0][0])


def _grouped(entity, cols, parsed):
	group, records, problems = entity["group"], {}, []
	for no, vals, errs in parsed:
		key = tuple(fold(vals.get(k)) for k in group)
		if not key[0]:
			problems.append(([no], "; ".join(errs)))
			continue
		r = records.setdefault(key, {"head": {}, "lines": [], "rows": [], "errors": []})
		r["rows"].append(no)
		r["lines"].append(vals)
		r["errors"] += [f"line {no}: {e}" for e in errs]
		for c in cols:
			k = c["key"]
			if k not in vals or not (c["head"] or k in group):
				continue
			if k not in r["head"]:
				r["head"][k] = vals[k]
			elif c["head"] and fold(r["head"][k]) != fold(vals[k]):
				r["errors"].append(f"line {no}: {c['label']} is different from the lines above")
	for r in records.values():
		if not r["errors"]:
			r["errors"] = [f"{c['label']} is empty" for c in cols if c["req"] and c["head"] and c["key"] not in r["head"]]
	return list(records.values()), problems


def _single(entity, parsed):
	seen, records = {}, []
	for no, vals, errs in parsed:
		ident = next((u for u in entity["unique"] if vals.get(u[0])), None)
		if ident and not errs:
			key = (ident, tuple(phone_key(vals.get(k)) if k == "mobile" else fold(vals.get(k)) for k in ident))
			if key in seen:
				errs = [f"same {' + '.join(label_of(entity, k) for k in ident)} as line {seen[key]}"]
			else:
				seen[key] = no
		records.append({"head": vals, "lines": [vals], "rows": [no], "errors": errs})
	return records, []


def label_of(entity, key):
	return next(c["label"] for c in entity["columns"] if c["key"] == key)


# --------------------------------------------------------------------------- units
_UNIT_NAMES = {
	"Kg": ("kilo", "kilos", "kgs", "kilogram", "kilograms", "كيلو", "كجم"), "Gram": ("g", "gm", "gms", "gr", "grams", "جرام", "غرام"),
	"Litre": ("l", "lt", "ltr", "liter", "liters", "litres", "لتر"), "Millilitre": ("ml", "milliliter", "millilitres", "milliliters", "مل"),
	"Nos": ("no", "pc", "pcs", "piece", "pieces", "each", "ea", "number", "حبة"),
}
_UNIT_OF = {a: u for u, names in _UNIT_NAMES.items() for a in (*names, u.casefold())}
_SIZE = {"Kg": ("mass", 1000), "Gram": ("mass", 1), "Litre": ("volume", 1000), "Millilitre": ("volume", 1)}


def unit_name(v):
	"""ERPNext's name of a common unit (kgs -> Kg); other units are returned as written."""
	return _UNIT_OF.get(fold(v).rstrip("."), clean(v))


def unit_factor(source, target):
	"""How many `target` one `source` is, or None when they cannot be converted."""
	a, b = unit_name(source), unit_name(target)
	if fold(a) == fold(b):
		return 1.0
	x, y = _SIZE.get(a), _SIZE.get(b)
	return x[1] / y[1] if x and y and x[0] == y[0] else None


# --------------------------------------------------------------------------- templates
def _put(ws, row, col, v):
	"""Write text as text: a name that starts with = must never become a formula."""
	c = ws.cell(row=row, column=col)
	if isinstance(v, str):
		v = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", v)
	c.value = v
	if isinstance(v, str):
		c.data_type = "s"
	return c


_RULES = {"int": "Whole number", "number": "Number", "money": "Amount", "percent": "Percentage, e.g. 15", "bool": "Yes or No",
		  "date": "Date, e.g. 2026-12-31", "time": "Time, e.g. 20:30", "list": "Names separated by ;", "email": "Email address",
		  "phone": "Phone number", "color": "Colour code, e.g. #0e5a4a"}


def rule(c):
	"""What to type in a column, in a few words."""
	return "One of: " + ", ".join(c["options"]) if c["options"] else _RULES.get(c["type"], "Text")


def _data_sheet(ws, entity, list_ranges, examples=False):
	from openpyxl.comments import Comment
	from openpyxl.styles import Alignment, Font, PatternFill
	from openpyxl.utils import get_column_letter
	from openpyxl.worksheet.datavalidation import DataValidation

	formats = {"date": "yyyy-mm-dd", "time": "hh:mm", "int": "0", "number": "General", "money": "#,##0.00", "percent": "General"}
	for i, c in enumerate(entity["columns"], 1):
		letter = get_column_letter(i)
		h = _put(ws, 1, i, c["label"] + (" *" if c["req"] else ""))
		h.font = Font(bold=True, color="FFFFFF")
		h.fill = PatternFill("solid", fgColor="0E5A4A" if c["req"] else "66716C")
		h.alignment = Alignment(vertical="center", wrap_text=True)
		ws.column_dimensions[letter].width = 34 if c["type"] == "long" else max(14, len(c["label"]) + 6)
		if examples:
			for r, v in enumerate(c["ex"], 2):
				if v != "":
					_put(ws, r, i, v)
			continue
		h.comment = Comment(f"{'Required' if c['req'] else 'Optional'}. {rule(c)}. {c['help']}", "Restaurant POS", width=300, height=130)
		# text cells keep the leading zeros of phone numbers and codes
		ws.column_dimensions[letter].number_format = formats.get(c["type"], "@")
		source = None
		if c["options"]:
			source = '"' + ",".join(c["options"]) + '"'
		elif c["type"] == "bool":
			source = '"Yes,No"'
		elif c["ref"] in list_ranges and c["type"] != "list":
			source = list_ranges[c["ref"]]
		if source:
			# existing records are only suggestions: a new name may be typed
			dv = DataValidation(type="list", formula1=source, allow_blank=True, showErrorMessage=not c["ref"], error="Choose a value from the list")
			ws.add_data_validation(dv)
			dv.add(f"{letter}2:{letter}{MAX_ROWS}")
	ws.row_dimensions[1].height = 32
	ws.freeze_panes = "A2"


def _readme(ws, entities, whole):
	from openpyxl.styles import Alignment, Font, PatternFill

	intro = ["Restaurant POS import" + ("" if whole else f": {entities[0]['label']}"), ""]
	if whole:
		intro += ["Fill in the sheets you need and leave the others empty. Upload the whole file under Masters > Import data.",
				  "The sheets are imported from left to right, so a sheet may use names from the sheets before it."]
	else:
		intro += [f"Fill in the sheet \"{entities[0]['label']}\" and upload the file under Masters > Import data. The sheet \"{EXAMPLE}\" is not imported."]
	intro += ["Headings with * (green) are required. Do not rename the sheets. Columns may be moved or left out.",
			  "Dates: 2026-12-31 or 31/12/2026 (day first). Nothing is saved before you have seen the result of the check.",
			  "Importing again is safe: records that exist are updated, and an empty cell leaves the saved value as it is.", ""]
	for i, t in enumerate(intro, 1):
		_put(ws, i, 1, t)
	ws["A1"].font = Font(bold=True, size=14)
	r = len(intro) + 1
	for e in entities:
		_put(ws, r, 1, e["label"]).font = Font(bold=True, size=12, color="0E5A4A")
		_put(ws, r + 1, 1, e["help"])
		r += 2
		for i, t in enumerate(("Column", "Required", "Enter", "Notes", "Example"), 1):
			c = _put(ws, r, i, t)
			c.font = Font(bold=True)
			c.fill = PatternFill("solid", fgColor="E3EFE9")
		r += 1
		for c in e["columns"]:
			example = next((x for x in c["ex"] if x != ""), None)
			for i, t in enumerate((c["label"], "Yes" if c["req"] else None, rule(c), c["help"] or None, example), 1):
				_put(ws, r, i, t).alignment = Alignment(vertical="top", horizontal="left", wrap_text=i in (3, 4))
			r += 1
		r += 1
	for letter, w in zip("ABCDE", (24, 11, 38, 80, 26), strict=True):
		ws.column_dimensions[letter].width = w


def template_xlsx(entity_key=None, lists=None):
	"""Excel template of one module, or of all of them in one file. `lists` = {ref: [existing names]} for the drop-downs."""
	from openpyxl import Workbook
	from openpyxl.utils import get_column_letter

	entities = [BY_KEY[entity_key]] if entity_key else ENTITIES
	refs = {c["ref"] for e in entities for c in e["columns"]}
	lists = {k: v[:5000] for k, v in (lists or {}).items() if v and k in refs}
	ranges = {k: f"{LISTS}!${get_column_letter(i)}$2:${get_column_letter(i)}${len(v) + 1}" for i, (k, v) in enumerate(lists.items(), 1)}
	wb = Workbook()
	wb.remove(wb.active)
	if not entity_key:
		_readme(wb.create_sheet(README), entities, True)
	for e in entities:
		_data_sheet(wb.create_sheet(e["label"]), e, ranges)
	if entity_key:
		_data_sheet(wb.create_sheet(EXAMPLE), entities[0], {}, examples=True)
		_readme(wb.create_sheet(README), entities, False)
	if lists:
		ws = wb.create_sheet(LISTS)
		for i, (k, v) in enumerate(lists.items(), 1):
			_put(ws, 1, i, k.replace("_", " ").capitalize())
			ws.column_dimensions[get_column_letter(i)].width = 28
			for r, name in enumerate(v, 2):
				_put(ws, r, i, name)
	return _bytes(wb)


def template_csv(entity_key):
	"""Headings only: an example line in a CSV would be imported."""
	out = io.StringIO()
	csv.writer(out).writerow([c["label"] for c in BY_KEY[entity_key]["columns"]])
	return out.getvalue().encode("utf-8-sig")


def problems_xlsx(sheets):
	"""Lines that were not imported, ready to correct and upload again.
	`sheets` = [{"entity", "headers", "mapping", "rows": [(values, message)]}]"""
	from openpyxl import Workbook
	from openpyxl.styles import Font
	from openpyxl.utils import get_column_letter

	wb = Workbook()
	wb.remove(wb.active)
	for s in sheets:
		e = BY_KEY[s["entity"]]
		secret = {s["mapping"][c["key"]] for c in e["columns"] if c["type"] == "secret" and c["key"] in s["mapping"]}
		ours = {i: label_of(e, k) for k, i in s["mapping"].items()}  # our own headings, so the next upload matches by itself
		ws = wb.create_sheet(e["label"])
		n = len(s["headers"])
		for i in range(n):
			_put(ws, 1, i + 1, ours.get(i, s["headers"][i])).font = Font(bold=True)
		_put(ws, 1, n + 1, "Problem").font = Font(bold=True, color="B8392B")
		ws.column_dimensions[get_column_letter(n + 1)].width = 70
		for r, (vals, msg) in enumerate(s["rows"], 2):
			for i, v in enumerate(vals[:n]):
				if v in (None, "") or i in secret:
					continue
				c = _put(ws, r, i + 1, v)
				if isinstance(v, str):
					c.number_format = "@"
			_put(ws, r, n + 1, msg).font = Font(color="B8392B")
	return _bytes(wb)


def _bytes(wb):
	out = io.BytesIO()
	wb.save(out)
	return out.getvalue()
