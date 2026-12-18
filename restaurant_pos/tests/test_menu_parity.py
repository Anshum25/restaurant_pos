"""The till's copy of the menu rules (public/js/rpos_menu_rules.js) must answer exactly like menu_core.py, or the POS
would show a dish the server refuses (or hide one it sells). Runs the same grid of cases through both.

Needs Node on the PATH (skipped otherwise):  python -m unittest restaurant_pos.tests.test_menu_parity
"""

import itertools
import json
import os
import shutil
import subprocess
import unittest

from restaurant_pos import menu_core as mc

JS = os.path.join(os.path.dirname(os.path.dirname(__file__)), "public", "js", "rpos_menu_rules.js")
NODE = shutil.which("node")

DAYS = ["", "Thu", "Fri,Sat", "Sun", "mon,Wednesday", "Monkey"]
WINDOWS = [(None, None), ("06:00", "11:30"), ("22:00", "02:00"), ("18:00", None), (None, "11:00"),
		   ("08:00", "08:00"), ("25:00", "10:00"), ("00:00", "24:00")]
MINUTES = [0, 59, 90, 120, 360, 690, 719, 1080, 1319, 1320, 1439]

ROWS = [
	{"channel": "Delivery", "rate": 0, "markup_percent": 10, "unavailable": 0},
	{"channel": "QR", "rate": 0, "markup_percent": 0, "unavailable": 1},
	{"channel": "Takeaway", "rate": 30, "markup_percent": 0, "unavailable": 0},
	{"channel": "Online", "rate": 33.333, "markup_percent": 15, "unavailable": 0},
	{"channel": "Dine-in", "rate": 0, "markup_percent": -12.5, "unavailable": 0},
]
BASES = [0, 1, 19.99, 25, 33.335, 40.5, 99.995, 123.45]


def py_on_sale(days, f, t, wd, m):
	"""menu_rules._on_sale: a schedule that cannot be read never hides a dish."""
	try:
		return mc.in_schedule(days, f, t, wd, m)
	except ValueError:
		return True


@unittest.skipUnless(NODE, "node is not installed")
class TestMenuParity(unittest.TestCase):
	def run_js(self, script, payload):
		code = f"const R = require({json.dumps(JS)}); const cases = JSON.parse(require('fs').readFileSync(0, 'utf8')); {script}"
		out = subprocess.run([NODE, "-e", code], input=json.dumps(payload), capture_output=True, text=True, timeout=60, check=True)
		return json.loads(out.stdout)

	def test_schedule(self):
		cases = [[d, f, t, wd, m] for d, (f, t), wd, m in itertools.product(DAYS, WINDOWS, range(7), MINUTES)]
		js = self.run_js("console.log(JSON.stringify(cases.map((c) => R.in_schedule(...c))))", cases)
		self.assertEqual(len(js), len(cases))
		diffs = [(c, py_on_sale(*c), j) for c, j in zip(cases, js, strict=True) if py_on_sale(*c) != j]
		self.assertEqual(diffs, [], f"{len(diffs)} of {len(cases)} schedule cases differ, e.g. {diffs[:3]}")

	def test_channel_price(self):
		cases = [[b, ROWS, ch, por] for b, ch, por in itertools.product(BASES, [*mc.CHANNELS, "Nowhere"], [False, True])]
		js = self.run_js("console.log(JSON.stringify(cases.map((c) => R.channel_price(...c))))", cases)
		for c, j in zip(cases, js, strict=True):
			price, ok = mc.channel_price(*c)
			self.assertEqual(ok, j[1], c)
			self.assertAlmostEqual(price, j[0], places=2, msg=c)

	def test_category_tree(self):
		parents = {"Food": None, "Mains": "Food", "Grills": "Mains", "Drinks": None, "Hot": "Drinks", "A": "B", "B": "A"}
		names = list(parents)
		js = self.run_js("console.log(JSON.stringify(cases.names.map((n) => [R.ancestors(cases.p, n), [...R.descendants(cases.p, n)].sort()])))",
						 {"p": parents, "names": names})
		for n, (anc, desc) in zip(names, js, strict=True):
			self.assertEqual(mc.ancestors(parents, n), anc, n)
			self.assertEqual(sorted(mc.descendants(parents, n)), desc, n)


if __name__ == "__main__":
	unittest.main()
