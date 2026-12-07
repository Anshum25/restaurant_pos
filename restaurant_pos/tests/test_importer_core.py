"""Import templates, file reading and value cleaning. No bench needed:

    python -m unittest restaurant_pos.tests.test_importer_core
"""

import io
import unittest
from datetime import date, datetime, time

from openpyxl import Workbook, load_workbook

from restaurant_pos.importer import core
from restaurant_pos.importer.schema import BY_KEY, ENTITIES


def col(entity, key):
	return next(c for c in BY_KEY[entity]["columns"] if c["key"] == key)


def records(entity, headers, *rows):
	s = core.to_sheet(BY_KEY[entity], [headers, *rows])
	return core.build_records(BY_KEY[entity], s["rows"], s["mapping"])


def saved(wb):
	out = io.BytesIO()
	wb.save(out)
	return out.getvalue()


BILL = ["Bill Number", "Date", "Dish", "Quantity", "Unit Price", "Payment Method"]


class TestSchema(unittest.TestCase):
	def test_every_heading_means_one_column(self):
		for e in ENTITIES:
			seen = {}
			for c in e["columns"]:
				for name in {core.norm_header(x) for x in (c["label"], *c["alias"])}:
					self.assertNotIn(name, seen, f"{e['key']}: {name} is used by {seen.get(name)} and {c['key']}")
					seen[name] = c["key"]

	def test_definitions(self):
		for e in ENTITIES:
			keys = [c["key"] for c in e["columns"]]
			self.assertEqual(len(keys), len(set(keys)))
			self.assertNotEqual(bool(e.get("group")), bool(e.get("unique")), e["key"])
			for k in [*e.get("group", ()), *(k for u in e.get("unique", []) for k in u)]:
				self.assertIn(k, keys)
			self.assertLessEqual(len(e["label"]), 31)  # Excel sheet name limit

	def test_screen_order_is_import_order(self):
		"""The screen lists modules by section and tells the user to work from top to bottom."""
		sections = list(dict.fromkeys(e["section"] for e in ENTITIES))
		shown = [e["key"] for s in sections for e in ENTITIES if e["section"] == s]
		for first, later in (("modifiers", "dishes"), ("dishes", "portions"), ("dishes", "recipes"), ("materials", "recipes"), ("materials", "opening_stock"),
							 ("floors", "staff"), ("tables", "reservations"), ("staff", "past_bills"), ("materials", "past_purchases")):
			self.assertLess(shown.index(first), shown.index(later), f"{first} before {later}")

	def test_examples_import_without_problems(self):
		for e in ENTITIES:
			n = max(len(c["ex"]) for c in e["columns"])
			rows = [[(c["ex"][i] if i < len(c["ex"]) else "") for c in e["columns"]] for i in range(n)]
			ok, bad = records(e["key"], [c["label"] for c in e["columns"]], *rows)
			self.assertEqual(bad, [], e["key"])
			self.assertTrue(ok)


class TestTemplates(unittest.TestCase):
	def test_each_template_reads_back(self):
		for e in ENTITIES:
			for name, content in (("a.xlsx", core.template_xlsx(e["key"], {"stations": ["Grill"]})), ("a.csv", core.template_csv(e["key"]))):
				sheets = core.read_file(name, content)
				s = core.to_sheet(e, sheets[0][1])
				self.assertEqual(s["mapping"], {c["key"]: i for i, c in enumerate(e["columns"])}, e["key"] + name)
				self.assertEqual(core.find_sheets(sheets, e["key"]), [])  # an empty template holds no data, the example is not data

	def test_whole_workbook(self):
		wb = load_workbook(io.BytesIO(core.template_xlsx(None, {"categories": ["Mains"]})))
		self.assertEqual(wb.sheetnames, [core.README, *(e["label"] for e in ENTITIES), core.LISTS])
		wb["Tables"]["A2"], wb["Tables"]["B2"] = "T1", "Hall"
		wb["Menu categories"]["A2"] = "Mains"
		found = core.find_sheets(core.read_file("a.xlsx", saved(wb)))
		self.assertEqual([s["entity"] for s in found], ["categories", "tables"])  # in import order
		self.assertEqual(found[1]["rows"][0][0], 2)

	def test_names_never_become_formulas(self):
		wb = load_workbook(io.BytesIO(core.template_xlsx("dishes", {"categories": ["=HYPERLINK(1)"]})))
		self.assertEqual(wb[core.LISTS]["A2"].data_type, "s")

	def test_problem_file_can_be_uploaded_again_and_hides_passwords(self):
		s = {"entity": "staff", "headers": ["Employee", "Dept", "Password"], "mapping": {"staff_name": 0, "password": 2},
			 "rows": [(["Omar", "x", "secret1"], "Access is empty")]}
		rows = core.read_file("p.xlsx", core.problems_xlsx([s]))[0][1]
		self.assertEqual(rows[0], ["Full Name", "Dept", "First Password", "Problem"])
		self.assertEqual(rows[1], ["Omar", "x", None, "Access is empty"])


class TestFiles(unittest.TestCase):
	def test_headings_of_other_systems_below_a_title(self):
		content = "Menu export;;;\n\nSKU;Item Name;Group;Selling Price\n007;Kabsa;Mains;48,50\n".encode("utf-8-sig")
		s = core.find_sheets(core.read_file("old.csv", content), "dishes")[0]
		self.assertEqual(s["mapping"], {"item_code": 0, "dish_name": 1, "category": 2, "price": 3})
		ok, bad = core.build_records(BY_KEY["dishes"], s["rows"], s["mapping"])
		self.assertEqual(bad, [])
		self.assertEqual(ok[0]["head"], {"item_code": "007", "dish_name": "Kabsa", "category": "Mains", "price": 48.5})
		self.assertEqual(ok[0]["rows"], [4])  # line number as seen in the file

	def test_code_is_preferred_over_name_for_references(self):
		self.assertEqual(core.match_columns(BY_KEY["past_bills"], ["Item Name", "Item Code"])["dish"], 1)

	def test_arabic_windows_csv(self):
		content = "Category Name,Arabic Name\nMains,الأطباق\n".encode("cp1256")
		s = core.find_sheets(core.read_file("a.csv", content), "categories")[0]
		self.assertEqual(s["rows"][0][1], ["Mains", "الأطباق"])

	def test_excel_percent_cells(self):
		wb = Workbook()
		wb.active.append(["Platform", "Commission %"])
		wb.active.append(["Jahez", 0.2])
		wb.active["B2"].number_format = "0%"
		s = core.find_sheets(core.read_file("a.xlsx", saved(wb)), "platforms")[0]
		ok, _bad = core.build_records(BY_KEY["platforms"], s["rows"], s["mapping"])
		self.assertEqual(ok[0]["head"]["commission"], 20)

	def test_unusable_files(self):
		for name, content in (("a.xls", b"\xd0\xcf\x11\xe0xx"), ("a.pdf", b"%PDF"), ("a.xlsx", b"PK\x03\x04broken")):
			with self.assertRaises(core.FileError):
				core.read_file(name, content)


class TestValues(unittest.TestCase):
	def test_numbers(self):
		for raw, n in ((12, 12), ("1,234.50", 1234.5), ("1.234,50", 1234.5), ("1,234", 1234), ("12,5", 12.5), ("0,250", 0.25), ("SAR 48", 48),
					   ("48 ر.س", 48), ("٤٨٫٥", 48.5), ("-3", -3), (".5", 0.5)):
			self.assertEqual(core.to_number(raw), n, raw)
		for raw in ("abc", "12x", "1-2", "", "(5)"):
			with self.assertRaises(core.ValueProblem):
				core.to_number(raw)

	def test_dates_are_day_first(self):
		for raw in ("2026-10-05", "05/10/2026", "5-10-2026", "05.10.2026", "2026-10-05 13:00", "05/10/2026 1:00 PM", "5 Oct 2026",
					datetime(2026, 10, 5, 9), date(2026, 10, 5), 46300):
			self.assertEqual(core.to_date(raw), date(2026, 10, 5), raw)
		for raw in ("10/25/2026", "1448-01-05", "soon", 5):
			with self.assertRaises(core.ValueProblem):
				core.to_date(raw)

	def test_times(self):
		for raw in ("20:30", "8:30 PM", "8:30pm", "8:30 م", "2026-10-05 20:30:00", time(20, 30), datetime(2026, 10, 5, 20, 30), 0.8541666667):
			self.assertEqual(core.to_time(raw), "20:30:00", raw)

	def test_choices(self):
		self.assertEqual(core.to_value(col("staff", "role_type"), "chef"), "Kitchen")
		self.assertEqual(core.to_value(col("past_bills", "order_type"), "DINE IN"), "Dine-in")
		self.assertEqual(core.to_value(col("dishes", "modifier_groups"), "Spice level; Extras;"), ["Spice level", "Extras"])
		self.assertEqual(core.to_value(col("dishes", "hidden"), "نعم"), 1)
		with self.assertRaises(core.ValueProblem):
			core.to_value(col("staff", "role_type"), "Pilot")

	def test_phones_and_units(self):
		self.assertEqual(core.to_value(col("customers", "mobile"), 966501234567.0), "966501234567")
		self.assertEqual(len({core.phone_key(x) for x in ("0501234567", "+966 50 123 4567", "00966501234567", 501234567)}), 1)
		self.assertEqual(core.unit_factor("g", "Kg"), 0.001)
		self.assertEqual(core.unit_factor("KGS", "Kg"), 1)
		self.assertEqual(core.unit_factor("Box", "box"), 1)
		self.assertIsNone(core.unit_factor("ml", "Kg"))


class TestRecords(unittest.TestCase):
	def test_bill_lines_are_one_record(self):
		ok, bad = records("past_bills", BILL, ["1", "2026-10-01", "Kabsa", 1, 48, "Mada"], ["1", "", "Tea", 2, 8, ""])
		self.assertEqual(bad, [])
		self.assertEqual((len(ok), len(ok[0]["lines"]), ok[0]["head"]["payment"]), (1, 2, "Mada"))

	def test_one_bad_line_keeps_the_whole_bill_out(self):
		ok, bad = records("past_bills", BILL, ["1", "2026-10-01", "Kabsa", 1, 48, "Mada"], ["1", "2026-10-02", "Tea", "two", 8, "Mada"],
						  ["2", "2026-10-02", "Tea", 2, 8, "Cash"])
		self.assertEqual([r["rows"] for r in ok], [[4]])
		self.assertEqual(bad[0][0], [2, 3])
		self.assertIn("Quantity", bad[0][1])
		self.assertIn("Date is different", bad[0][1])

	def test_repeated_records(self):
		ok, bad = records("customers", ["Customer Name", "Mobile"], ["Sara", "0501234567"], ["Sara A", "+966501234567"], ["Sara", "0559999999"])
		self.assertEqual([r["rows"] for r in ok], [[2], [4]])
		self.assertEqual(bad, [([3], "same Mobile as line 2")])

	def test_required_cells_and_columns(self):
		ok, bad = records("dishes", ["Dish Name", "Category", "Price"], ["Kabsa", "", 5], ["Tea", "Drinks", 0])
		self.assertEqual(len(ok), 1)
		self.assertEqual(bad, [([2], "Category is empty")])
		self.assertEqual(core.missing_columns(BY_KEY["dishes"], {"dish_name": 0}), ["Category", "Price"])


if __name__ == "__main__":
	unittest.main()
