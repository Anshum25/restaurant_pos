"""Unit tests for restaurant_pos.menu_core (no Frappe needed).

Run anywhere:  python -m unittest restaurant_pos.tests.test_menu_core
On a bench:    bench --site <site> run-tests --module restaurant_pos.tests.test_menu_core
"""

import unittest
from datetime import time, timedelta

from restaurant_pos import menu_core as mc

MON, TUE, WED, THU, FRI, SAT, SUN = range(7)


def hm(h, m=0):
	return h * 60 + m


class TestDays(unittest.TestCase):
	def test_parse_orders_and_normalises(self):
		self.assertEqual(mc.parse_days("fri, Mon ,TUE"), ("Mon", "Tue", "Fri"))
		self.assertEqual(mc.parse_days(["Sunday", "sat"]), ("Sat", "Sun"))
		self.assertEqual(mc.parse_days(""), ())
		self.assertEqual(mc.parse_days(None), ())
		self.assertEqual(mc.parse_days("Mon,,Mon"), ("Mon",))

	def test_parse_rejects_non_days(self):
		for bad in ("Monkey", "Mo", "Funday", "1"):
			with self.assertRaises(ValueError, msg=bad):
				mc.parse_days(bad)

	def test_days_text(self):
		self.assertEqual(mc.days_text(["Wed", "mon"]), "Mon,Wed")
		self.assertEqual(mc.days_text(None), "")


class TestMinutes(unittest.TestCase):
	def test_forms(self):
		self.assertEqual(mc.minutes("06:30"), 390)
		self.assertEqual(mc.minutes("06:30:59"), 390)
		self.assertEqual(mc.minutes(timedelta(hours=22, minutes=15)), hm(22, 15))  # how MariaDB Time comes back
		self.assertEqual(mc.minutes(time(1, 5)), 65)
		self.assertIsNone(mc.minutes(None))
		self.assertIsNone(mc.minutes(""))
		self.assertEqual(mc.minutes("24:00"), 24 * 60)

	def test_bad(self):
		for bad in ("25:00", "10", "10:60", "24:30"):
			with self.assertRaises(ValueError, msg=bad):
				mc.minutes(bad)


class TestSchedule(unittest.TestCase):
	def test_no_limit(self):
		self.assertTrue(mc.in_schedule("", None, None, SUN, hm(3)))

	def test_days_only(self):
		self.assertTrue(mc.in_schedule("Fri,Sat", None, None, FRI, hm(12)))
		self.assertFalse(mc.in_schedule("Fri,Sat", None, None, THU, hm(12)))

	def test_daytime_window(self):
		self.assertTrue(mc.in_schedule("", "06:00", "11:30", MON, hm(6)))  # start is inclusive
		self.assertTrue(mc.in_schedule("", "06:00", "11:30", MON, hm(11, 29)))
		self.assertFalse(mc.in_schedule("", "06:00", "11:30", MON, hm(11, 30)))  # end is exclusive
		self.assertFalse(mc.in_schedule("", "06:00", "11:30", MON, hm(5, 59)))

	def test_window_and_days(self):
		self.assertTrue(mc.in_schedule("Fri", "06:00", "11:30", FRI, hm(9)))
		self.assertFalse(mc.in_schedule("Fri", "06:00", "11:30", SAT, hm(9)))

	def test_overnight_belongs_to_start_day(self):
		# Thursday late night 22:00-02:00
		self.assertTrue(mc.in_schedule("Thu", "22:00", "02:00", THU, hm(23)))
		self.assertTrue(mc.in_schedule("Thu", "22:00", "02:00", FRI, hm(1, 30)))  # still Thursday's night
		self.assertFalse(mc.in_schedule("Thu", "22:00", "02:00", THU, hm(1, 30)))  # Wednesday's night: not on
		self.assertFalse(mc.in_schedule("Thu", "22:00", "02:00", FRI, hm(2)))
		self.assertFalse(mc.in_schedule("Thu", "22:00", "02:00", THU, hm(12)))

	def test_overnight_sunday_to_monday_wraps_week(self):
		self.assertTrue(mc.in_schedule("Sun", "22:00", "02:00", MON, hm(1)))

	def test_open_ended(self):
		self.assertTrue(mc.in_schedule("", "18:00", None, MON, hm(23, 59)))
		self.assertFalse(mc.in_schedule("", "18:00", None, MON, hm(17)))
		self.assertTrue(mc.in_schedule("", None, "11:00", MON, hm(0)))
		self.assertFalse(mc.in_schedule("", None, "11:00", MON, hm(11)))

	def test_same_start_and_end_is_all_day(self):
		self.assertTrue(mc.in_schedule("Mon", "08:00", "08:00", MON, hm(3)))
		self.assertFalse(mc.in_schedule("Mon", "08:00", "08:00", TUE, hm(3)))

	def test_text(self):
		self.assertEqual(mc.schedule_text("Mon,Fri", "06:00", "11:30"), "Mon,Fri 06:00-11:30")
		self.assertEqual(mc.schedule_text("", None, None), "")
		self.assertEqual(mc.schedule_text("", "18:00", None), "18:00-24:00")


class TestChannelPrice(unittest.TestCase):
	rows = [
		{"channel": "Delivery", "rate": 0, "markup_percent": 10, "unavailable": 0},
		{"channel": "QR", "rate": 0, "markup_percent": 0, "unavailable": 1},
		{"channel": "Takeaway", "rate": 30, "markup_percent": 0, "unavailable": 0},
		{"channel": "Online", "rate": 33, "markup_percent": 15, "unavailable": 0},
	]

	def test_no_row_keeps_price(self):
		self.assertEqual(mc.channel_price(25, self.rows, "Dine-in"), (25.0, True))
		self.assertEqual(mc.channel_price(25, [], "Delivery"), (25.0, True))

	def test_markup(self):
		self.assertEqual(mc.channel_price(25, self.rows, "Delivery"), (27.5, True))
		self.assertEqual(mc.channel_price(19.99, self.rows, "Delivery"), (21.99, True))

	def test_rounding_is_half_up_on_the_decimal_value(self):
		# 40.5 x 1.15 is 46.574999... as a float: Python's round() would say 46.57, the till 46.58
		self.assertEqual(mc.round_money(40.5 * 1.15), 46.58)
		self.assertEqual(mc.round_money(1.005), 1.01)
		self.assertEqual(mc.round_money(2.675), 2.68)
		self.assertEqual(mc.round_money(0), 0.0)
		self.assertEqual(mc.channel_price(40.5, [{"channel": "Delivery", "markup_percent": 15}], "Delivery"), (46.58, True))

	def test_unavailable(self):
		self.assertEqual(mc.channel_price(25, self.rows, "QR")[1], False)

	def test_fixed_price_only_for_the_dish_not_portions(self):
		self.assertEqual(mc.channel_price(25, self.rows, "Takeaway"), (30.0, True))
		self.assertEqual(mc.channel_price(40, self.rows, "Takeaway", is_portion=True), (40.0, True))
		# fixed + markup: the dish gets the fixed price, a portion gets the markup
		self.assertEqual(mc.channel_price(25, self.rows, "Online"), (33.0, True))
		self.assertEqual(mc.channel_price(40, self.rows, "Online", is_portion=True), (46.0, True))

	def test_rows_as_objects(self):
		class R:
			channel, rate, markup_percent, unavailable = "Delivery", 0, 20, 0

		self.assertEqual(mc.channel_price(10, [R()], "Delivery"), (12.0, True))

	def test_check_rows(self):
		self.assertEqual(mc.check_channel_rows(self.rows), [])
		errs = mc.check_channel_rows([{"channel": "Delivery"}, {"channel": "Delivery"}, {"channel": "Pigeon"},
									  {"channel": "QR", "rate": -1}, {"channel": "Online", "markup_percent": -100}])
		self.assertEqual(len(errs), 4)


class TestYield(unittest.TestCase):
	def test_gross_and_net(self):
		self.assertAlmostEqual(mc.gross_qty(0.25, 80), 0.3125)
		self.assertAlmostEqual(mc.net_qty(0.3125, 80), 0.25)
		self.assertEqual(mc.gross_qty(0.25, None), 0.25)
		self.assertEqual(mc.gross_qty(0.25, 0), 0.25)  # 0 = not set = no loss
		self.assertEqual(mc.gross_qty(0.25, 100), 0.25)

	def test_bad_yield(self):
		for bad in (-5, 101, 150):
			with self.assertRaises(ValueError, msg=bad):
				mc.check_yield(bad)


class TestPlates(unittest.TestCase):
	def test_limit_is_the_scarcest_material(self):
		rows = [("RM-Rice", 0.2), ("RM-Lamb", 0.3)]
		self.assertAlmostEqual(mc.plates_possible(rows, {"RM-Rice": 10, "RM-Lamb": 1.5}), 5.0)

	def test_missing_or_negative_stock_is_zero(self):
		self.assertEqual(mc.plates_possible([("A", 1)], {}), 0.0)
		self.assertEqual(mc.plates_possible([("A", 1)], {"A": -3}), 0.0)

	def test_no_recipe(self):
		self.assertIsNone(mc.plates_possible([], {"A": 1}))
		self.assertIsNone(mc.plates_possible([("A", 0)], {"A": 1}))


class TestCombo(unittest.TestCase):
	def test_merges_component_recipes(self):
		recipes = {"BURGER": [("BUN", 1), ("PATTY", 0.15)], "FRIES": [("POTATO", 0.2), ("OIL", 0.01)],
				   "DOUBLE": [("BUN", 1), ("PATTY", 0.3)]}
		got = mc.combo_recipe([("BURGER", 1), ("FRIES", 2), ("DOUBLE", 1)], recipes)
		self.assertEqual(got, [("BUN", 2.0), ("OIL", 0.02), ("PATTY", 0.45), ("POTATO", 0.4)])

	def test_stock_item_component_used_as_is(self):
		got = mc.combo_recipe([("WATER", 1), ("SALAD", 1)], {}, stock_items={"WATER"})
		self.assertEqual(got, [("WATER", 1.0)])

	def test_zero_qty_ignored(self):
		self.assertEqual(mc.combo_recipe([("A", 0)], {"A": [("X", 1)]}), [])


class TestCategoryTree(unittest.TestCase):
	parents = {"Food": None, "Mains": "Food", "Grills": "Mains", "Drinks": None, "Hot": "Drinks"}

	def test_ancestors(self):
		self.assertEqual(mc.ancestors(self.parents, "Grills"), ["Mains", "Food"])
		self.assertEqual(mc.ancestors(self.parents, "Food"), [])

	def test_would_cycle(self):
		self.assertTrue(mc.would_cycle(self.parents, "Food", "Grills"))
		self.assertTrue(mc.would_cycle(self.parents, "Food", "Food"))
		self.assertFalse(mc.would_cycle(self.parents, "Hot", "Mains"))
		self.assertFalse(mc.would_cycle(self.parents, "Food", None))

	def test_descendants(self):
		self.assertEqual(mc.descendants(self.parents, "Food"), {"Food", "Mains", "Grills"})
		self.assertEqual(mc.descendants(self.parents, "Hot"), {"Hot"})

	def test_existing_loop_does_not_hang(self):
		looped = {"A": "B", "B": "A"}
		self.assertEqual(mc.ancestors(looped, "A"), ["B"])
		self.assertEqual(mc.descendants(looped, "A"), {"A", "B"})


if __name__ == "__main__":
	unittest.main()
