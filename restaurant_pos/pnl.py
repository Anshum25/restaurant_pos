"""Profit & loss statement for the whole restaurant: one outlet or every outlet together.

Revenue    paid RPOS Bills, net of VAT: food & beverage sales, discounts, service charge, packaging, rounding.
           Tips belong to the staff, so they are shown as a memo, not as revenue.
Cost of    by choice (filter "Cost of sales"):
sales        recipe    recipe (BOM) cost of the dishes sold + waste (dishes voided after the kitchen got them and
                       Wastage stock entries),
             stock     stock that left the outlet warehouses (stock issues, counts, sales that update stock),
             purchases purchases received (RPOS Purchase, net of VAT).
Operating  labor (RPOS Staff wage or latest Salary Slip + GOSI + expat levy, per day), the delivery platforms'
expenses   commission / promo / per-order fees (Settings > Delivery platforms), and every other expense posted in
           ERPNext accounting (GL Entry on Expense accounts) for the outlets' cost centers.

When the statement is limited to one channel (dine-in, takeaway, delivery), costs that cannot be traced to a channel
(labor, stock, purchases, accounting expenses, stock write-offs) are shared out by the channel's share of net sales.

All amounts are in the company currency; outlets in another currency are left out (as in the outlet league table).
"""

import calendar
from collections import defaultdict
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import add_days, add_years, cint, flt, getdate

from restaurant_pos import insights as ins
from restaurant_pos import saudi_time as st
from restaurant_pos.saudi_time import fmt_date

ALL = "__all__"
CHANNELS = ("Dine-in", "Takeaway", "Delivery")
# Expense accounts the statement already counts from POS / stock data, or that are not operating costs
SKIP_ACCOUNT_TYPES = (
	"Cost of Goods Sold",
	"Stock Adjustment",
	"Expenses Included In Valuation",
	"Expenses Included In Asset Valuation",
	"Stock Received But Not Billed",
	"Round Off",
)
MAX_ACCOUNT_LINES = 12
REV = (("gross_sales", 1), ("discounts", 1), ("service", 1), ("packaging", 1), ("roundoff", 1))
COS = (("food", 1), ("waste", 1))
PLATFORM = (("commission", 1), ("promo", 1), ("fees", 1))


# --------------------------------------------------------------------------- filters
def _outlets(o):
	"""Enabled outlets in the same currency as the current one."""
	cur = ins._currency(o)
	return [
		x for x in frappe.get_all("RPOS Outlet", filters={"disabled": 0}, fields=["name", "outlet_name", "company"], order_by="outlet_name")
		if frappe.get_cached_value("Company", x.company, "default_currency") == cur
	]


def filters(o):
	"""Filters shown above the report (reports.report_list). The first option of each is not always the default."""
	outlets = _outlets(o)
	outlet_opts = [[x.name, x.outlet_name] for x in outlets]
	if o.name not in {x.name for x in outlets}:
		outlet_opts.append([o.name, o.outlet_name])
	if len(outlet_opts) > 1:
		outlet_opts.insert(0, [ALL, _("All outlets")])
	return [
		{"key": "outlet", "label": _("Outlet"), "default": ALL if len(outlet_opts) > 1 else o.name, "options": outlet_opts},
		{"key": "channel", "label": _("Channel"), "default": "",
		 "options": [["", _("All channels")], *[[c, _(c)] for c in CHANNELS]]},
		{"key": "group_by", "label": _("Columns"), "default": "auto",
		 "options": [["auto", _("Automatic")], ["day", _("By day")], ["week", _("By week")], ["month", _("By month")], ["none", _("Total only")]]},
		{"key": "cost_basis", "label": _("Cost of sales"), "default": "recipe",
		 "options": [["recipe", _("Recipe cost + waste")], ["stock", _("Stock used")], ["purchases", _("Purchases received")]]},
		{"key": "compare", "label": _("Compare with"), "default": "previous",
		 "options": [["previous", _("Previous period")], ["year", _("Same period last year")], ["none", _("No comparison")]]},
		{"key": "expenses", "label": _("Other expenses"), "default": "1",
		 "options": [["1", _("From accounting")], ["0", _("Leave out")]]},
	]


def defaults(o):
	return {x["key"]: x["default"] for x in filters(o)}


# --------------------------------------------------------------------------- periods
def _month_abbr(m):
	return _(calendar.month_abbr[m])


def _buckets(f, t, group):
	"""Columns of the statement. Returns (group used, ordered bucket starts, {date: bucket}, table labels, chart labels, note)."""
	days = list(st.daterange(f, t))
	n, note = len(days), ""
	if group == "auto":
		group = "day" if n <= 14 else "week" if n <= 92 else "month"
	if group == "day" and n > 62:
		group, note = "week", _("A column per day is too wide for {0} days, so the statement shows weeks.").format(n)
	key_of, keys = {}, []
	for d in days:
		if group == "day":
			k = d
		elif group == "week":  # Saudi week: Sunday to Saturday
			k = max(f, d - timedelta(days=st.weekday_sun0(d)))
		elif group == "month":
			k = max(f, d.replace(day=1))
		else:
			k = f
		key_of[d] = k
		if not keys or keys[-1] != k:
			keys.append(k)

	def label(k):
		if group == "month":
			return f"{_month_abbr(k.month)} {k.year}"
		day = f"{k.day} {_month_abbr(k.month)}"
		return _("Wk {0}").format(day) if group == "week" else day

	chart = [k.strftime("%Y-%m") if group == "month" else str(k) for k in keys]
	return group, keys, key_of, [label(k) for k in keys], chart, note


def _compare_range(f, t, mode):
	if mode == "previous":
		days = (t - f).days + 1
		return add_days(f, -days), add_days(f, -1)
	if mode == "year":
		return getdate(add_years(f, -1)), getdate(add_years(t, -1))
	return None


# --------------------------------------------------------------------------- data
def _charge_kind(description):
	"""Which revenue line a bill tax row belongs to. None = VAT / other tax (not revenue)."""
	d = (description or "").strip().lower()
	if any(d.startswith(x) for x in {"service charge", _("Service Charge").lower()}):
		return "service"
	if any(d.startswith(x) for x in {"packaging charge", _("Packaging Charge").lower()}):
		return "packaging"
	if d in {"tip", _("Tip").lower()}:
		return "tip"
	return None


def _cc_tree(cost_center):
	"""A cost center and every cost center below it."""
	lft, rgt = frappe.db.get_value("Cost Center", cost_center, ["lft", "rgt"]) or (None, None)
	if lft is None:
		return {cost_center}
	return set(frappe.get_all("Cost Center", filters={"lft": [">=", lft], "rgt": ["<=", rgt]}, pluck="name"))


class _Book:
	"""Every amount of the statement as (line, outlet, date) -> amount. outlet None = shared by all outlets."""

	def __init__(self, outlets, f, t, fv):
		self.v = defaultdict(float)
		self.outlets, self.f, self.t, self.fv = outlets, getdate(f), getdate(t), fv
		self.names = tuple(x.name for x in outlets)
		self.channel = fv["channel"]
		self.p = {"outlets": self.names, "from": self.f, "to": self.t, "ch": self.channel}
		self.och = "and b.order_type=%(ch)s" if self.channel else ""
		self.bills = 0
		self.tips = self.vat = 0.0
		self.missing = 0
		self.notes = []
		self.accounts = {}
		self.channels = defaultdict(lambda: {"bills": 0, "net": 0.0, "food": 0.0, "platform": 0.0})
		self.share = {}
		self.all_share = 1.0
		self.has_wages = False

	def add(self, line, outlet, d, amount):
		if flt(amount):
			self.v[(line, outlet, getdate(d))] += flt(amount)

	def alloc(self, outlet):
		"""Share of an outlet's untraceable costs that belongs to the chosen channel (1 for all channels)."""
		if not self.channel:
			return 1.0
		return self.share.get(outlet, 0.0) if outlet else self.all_share

	def total(self, line):
		return sum(v for (ln, _o, _d), v in self.v.items() if ln == line)

	# ----------------------------------------------------------------------- revenue
	def revenue(self):
		bill_where = "b.outlet in %(outlets)s and b.status='Paid' and b.posting_date between %(from)s and %(to)s"
		total_net, chan_net = defaultdict(float), defaultdict(float)
		# Real bills store the discount net of VAT (ERPNext "Additional Discount on Net Total"); demo bills store it
		# in menu prices, so it is scaled down by the bill's net / gross ratio.
		for r in ins._sql(f"""select b.posting_date d, b.outlet, b.order_type ch, count(*) bills,
			coalesce(sum({ins.BILL_NET}), 0) net,
			coalesce(sum(case when b.is_demo=1 then b.discount_amount * {ins.BILL_NET} / nullif(b.grand_total, 0)
				else b.discount_amount end), 0) disc,
			coalesce(sum(b.rounding_adjustment), 0) roundoff, coalesce(sum(b.tip_amount), 0) tips
			from `tabRPOS Bill` b where {bill_where} group by b.posting_date, b.outlet, b.order_type""", self.p):
			c = self.channels[r.ch or _("Other")]
			c["bills"] += cint(r.bills)
			c["net"] += flt(r.net)
			total_net[r.outlet] += flt(r.net)
			if self.channel and r.ch != self.channel:
				continue
			chan_net[r.outlet] += flt(r.net)
			self.add("gross_sales", r.outlet, r.d, flt(r.net) + flt(r.disc))
			self.add("discounts", r.outlet, r.d, -flt(r.disc))
			self.add("roundoff", r.outlet, r.d, r.roundoff)
			self.bills += cint(r.bills)
			self.tips += flt(r.tips)
		if self.channel:
			self.share = {x: chan_net[x] / total_net[x] for x in total_net if total_net[x]}
			whole = sum(total_net.values())
			self.all_share = sum(chan_net.values()) / whole if whole else 0.0
		for r in ins._sql(f"""select b.posting_date d, b.outlet, tx.description, coalesce(sum(tx.tax_amount), 0) amount
			from `tabRPOS Bill` b join `tabRPOS Bill Tax` tx on tx.parent=b.name and tx.parenttype='RPOS Bill'
			where {bill_where} {self.och} group by b.posting_date, b.outlet, tx.description""", self.p):
			kind = _charge_kind(r.description)
			if kind in ("service", "packaging"):
				self.add(kind, r.outlet, r.d, r.amount)
			elif kind is None:
				self.vat += flt(r.amount)

	# ----------------------------------------------------------------------- cost of sales
	def recipe_cost(self):
		"""Recipe cost of the dishes sold, per channel (always, for the channel table) and as cost of sales (recipe basis)."""
		lines = ins._sql(f"""select b.posting_date d, b.outlet, b.order_type ch, i.item_code, sum(i.qty) qty {ins.BILL_ITEMS}
			where b.outlet in %(outlets)s and b.status='Paid' and b.posting_date between %(from)s and %(to)s
			group by b.posting_date, b.outlet, b.order_type, i.item_code""", self.p)
		costs = ins._unit_costs(r.item_code for r in lines)
		self.missing = len({r.item_code for r in lines if r.item_code} - set(costs))
		for r in lines:
			c = flt(r.qty) * costs.get(r.item_code, 0)
			self.channels[r.ch or _("Other")]["food"] += c
			if self.fv["cost_basis"] == "recipe" and (not self.channel or r.ch == self.channel):
				self.add("food", r.outlet, r.d, c)

	def _warehouses(self):
		"""{warehouse: outlet} for the selected outlets; a warehouse used by several outlets is shared (None)."""
		owner = {}
		for x in self.outlets:
			if x.warehouse:
				owner[x.warehouse] = x.name if x.warehouse not in owner else None
		return owner

	def waste(self):
		och = "and o.order_type=%(ch)s" if self.channel else ""
		base = """from `tabRPOS Order` o join `tabRPOS Order Item` oi on oi.parent=o.name and oi.parenttype='RPOS Order'
			where o.outlet in %(outlets)s and o.posting_date between %(from)s and %(to)s and ifnull(oi.kot, '') != ''"""
		dishes = ins._sql(f"""select o.posting_date d, o.outlet, oi.item_code, sum(oi.void_qty) qty {base} and oi.void_qty > 0 {och}
			group by o.posting_date, o.outlet, oi.item_code""", self.p)
		dishes += ins._sql(f"""select o.posting_date d, o.outlet, oi.item_code, sum(oi.qty) qty {base} and o.status='Cancelled' and oi.qty > 0 {och}
			group by o.posting_date, o.outlet, oi.item_code""", self.p)
		costs = ins._unit_costs(r.item_code for r in dishes)
		for r in dishes:
			self.add("waste", r.outlet, r.d, flt(r.qty) * costs.get(r.item_code, 0))
		wh = self._warehouses()
		if wh:
			for r in ins._sql(f"""select se.posting_date d, sed.s_warehouse wh, coalesce(sum(sed.amount), 0) amount
				from `tabStock Entry` se join `tabStock Entry Detail` sed on sed.parent=se.name
				where se.docstatus=1 and se.stock_entry_type=%(wtype)s and sed.s_warehouse in %(whs)s
				and se.posting_date between %(from)s and %(to)s and {ins.NOT_VOID_WASTE}
				group by se.posting_date, sed.s_warehouse""",
							  dict(self.p, wtype=ins.WASTE_ENTRY_TYPE, whs=tuple(wh))):
				outlet = wh.get(r.wh)
				self.add("waste", outlet, r.d, flt(r.amount) * self.alloc(outlet))

	def stock_used(self):
		wh = self._warehouses()
		if not wh:
			self.notes.append(_("No warehouse is set on the outlet, so no stock usage could be read."))
			return
		for r in ins._sql("""select sle.posting_date d, sle.warehouse wh, -sum(sle.stock_value_difference) value
			from `tabStock Ledger Entry` sle
			where sle.warehouse in %(whs)s and sle.is_cancelled=0 and sle.actual_qty < 0
			  and sle.posting_date between %(from)s and %(to)s
			  and sle.voucher_type in ('Stock Entry', 'Stock Reconciliation', 'Sales Invoice', 'Delivery Note', 'POS Invoice')
			  and not exists (select 1 from `tabStock Entry` se where sle.voucher_type='Stock Entry' and se.name=sle.voucher_no
				and se.purpose in ('Material Transfer', 'Material Transfer for Manufacture', 'Send to Subcontractor'))
			group by sle.posting_date, sle.warehouse""", dict(self.p, whs=tuple(wh))):
			outlet = wh.get(r.wh)
			self.add("food", outlet, r.d, flt(r.value) * self.alloc(outlet))

	def purchases(self):
		for r in ins._sql(f"""select rcv.d, rcv.outlet, coalesce(sum(rcv.net), 0) amount from {ins.RECEIVED}
			where rcv.outlet in %(outlets)s and rcv.d between %(from)s and %(to)s
			group by rcv.d, rcv.outlet""", self.p):
			self.add("food", r.outlet, r.d, flt(r.amount) * self.alloc(r.outlet))

	# ----------------------------------------------------------------------- operating expenses
	def labor(self):
		"""Monthly cost of each outlet's staff spread over the days; staff without an outlet are shared."""
		days = list(st.daterange(self.f, self.t))
		groups = [(x.name, ins._workforce(frappe._dict(name=x.name), outlet_only=True)[0]) for x in self.outlets]
		groups.append((None, ins._workforce(frappe._dict(name=None))[0]))  # name None + outlet_only=False = staff with no outlet
		for outlet, people in groups:
			monthly = sum(x["total"] for x in people)
			if monthly:
				self.has_wages = True
				# one outlet alone carries the shared staff too (as in the prime cost report)
				owner = outlet or (self.outlets[0].name if len(self.outlets) == 1 else None)
				for d in days:
					self.add("labor", owner, d, monthly / 30 * self.alloc(owner))

	def platforms(self):
		"""Platform costs: the commission and fees actually booked from platform statements (Journal Entries of
		ksa.posting.settle_platform, on the Delivery Platform Commission account) when there are any for the outlet in
		the period, otherwise the estimate from the agreed terms. accounting() leaves that account out, so it is
		never counted twice."""
		if self.channel not in ("", "Delivery"):
			return
		from restaurant_pos.channels.settlement import booked_commission

		for x in self.outlets:
			terms = {r.customer: r for r in x.get("delivery_platforms") or [] if r.customer}
			ccs = _cc_tree(x.cost_center) if x.cost_center else None
			acc, booked = booked_commission(x.company, self.f, self.t, ccs)
			actual = sum(booked.values())
			if actual:
				for d, amount in booked.items():
					self.add("commission", x.name, d, amount)
				self.channels["Delivery"]["platform"] += actual
				self.notes.append(_("{0}: delivery platform commission and fees are the amounts booked from platform statements "
									"({1}); promo is still estimated from the terms.").format(x.outlet_name, acc))
			if not terms:
				continue
			for r in ins._sql(f"""select b.posting_date d, b.customer, count(*) n, coalesce(sum({ins.BILL_NET}), 0) net
				from `tabRPOS Bill` b where b.outlet=%(o)s and b.status='Paid' and b.order_type='Delivery'
				and b.posting_date between %(from)s and %(to)s and b.customer in %(c)s group by b.posting_date, b.customer""",
							  dict(self.p, o=x.name, c=tuple(terms))):
				tm = terms[r.customer]
				parts = {"promo": flt(r.net) * flt(tm.promo_percent) / 100}
				if not actual:
					parts.update({"commission": flt(r.net) * flt(tm.commission_percent) / 100, "fees": cint(r.n) * flt(tm.cost_per_order)})
				for line, amount in parts.items():
					self.add(line, x.name, r.d, amount)
				self.channels["Delivery"]["platform"] += sum(parts.values())

	def accounting(self):
		"""Other operating expenses posted in ERPNext (rent, utilities, maintenance, marketing, ...)."""
		skip_accounts = set()
		if self.has_wages and frappe.db.table_exists("Salary Component Account"):
			# labor already comes from staff wages: leave out the salary accounts so payroll is not counted twice
			skip_accounts = set(frappe.db.sql_list("select distinct account from `tabSalary Component Account` where ifnull(account, '') != ''"))
		from restaurant_pos.ksa import coa

		for company in {x.company for x in self.outlets}:
			acc = coa.account(company, "commission", False)
			if acc:
				skip_accounts.add(acc)  # platform commission is the delivery platform line (platforms()), not an expense here
		every = frappe.get_all("RPOS Outlet", filters={"disabled": 0}, fields=["name", "outlet_name", "company", "cost_center"])
		cc_of = {x.name: x.cost_center for x in every}
		by_company = defaultdict(list)
		for x in self.outlets:
			by_company[x.company].append(x)
		for company, sel in by_company.items():
			chosen = {x.name for x in sel}
			others = [y for y in every if y.company == company and y.name not in chosen]
			owner = {}  # cost center -> outlet (None = several outlets)
			for x in sel:
				for cc in _cc_tree(x.cost_center) if x.cost_center else ():
					owner[cc] = x.name if cc not in owner else None
			cond = ""
			if others:
				# not the whole company: only the cost centers that belong to the chosen outlets alone
				taken = {cc for y in others if cc_of.get(y.name) for cc in _cc_tree(cc_of[y.name])}
				skipped = [x.outlet_name for x in sel if not x.cost_center or x.cost_center in taken]
				if skipped:
					self.notes.append(_("Accounting expenses are left out for {0}: give each outlet its own Cost Center so its expenses "
										"can be told apart from the other outlets'.").format(", ".join(skipped)))
				owner = {cc: o for cc, o in owner.items() if cc not in taken and o}
				if not owner:
					continue
				cond = "and gle.cost_center in %(cc)s"
			single = sel[0].name if len(sel) == 1 and len(self.outlets) == 1 else None
			for r in ins._sql(f"""select gle.posting_date d, gle.account, gle.cost_center, max(acc.account_name) account_name,
				sum(gle.debit - gle.credit) amount
				from `tabGL Entry` gle join `tabAccount` acc on acc.name=gle.account
				where gle.company=%(company)s and gle.is_cancelled=0 and gle.posting_date between %(from)s and %(to)s
				  and acc.root_type='Expense' and ifnull(acc.account_type, '') not in %(skip_types)s
				  and gle.voucher_type != 'Period Closing Voucher' and gle.account not in %(skip_acc)s {cond}
				group by gle.posting_date, gle.account, gle.cost_center""",
							  dict(self.p, company=company, skip_types=SKIP_ACCOUNT_TYPES, skip_acc=tuple(skip_accounts) or ("",),
								   cc=tuple(owner) or ("",))):
				outlet = owner.get(r.cost_center) or single
				self.accounts[r.account] = r.account_name or r.account
				self.add(f"acct:{r.account}", outlet, r.d, flt(r.amount) * self.alloc(outlet))
		if skip_accounts:
			self.notes.append(_("Salary accounts in accounting are left out because labor comes from the staff wages."))

	def run(self):
		self.revenue()
		self.recipe_cost()
		basis = self.fv["cost_basis"]
		if basis == "recipe":
			self.waste()
		elif basis == "stock":
			self.stock_used()
		else:
			self.purchases()
		self.labor()
		self.platforms()
		if self.fv["expenses"] == "1":
			self.accounting()
		return self


def _compute(outlets, f, t, fv):
	return _Book(outlets, f, t, fv).run()


# --------------------------------------------------------------------------- statement
def _merge_accounts(cur, prev):
	"""Keep the largest expense accounts (this period first, then the comparison) as their own lines and fold the
	rest into one line "acct:". Returns the account lines in display order."""
	books = [b for b in (cur, prev) if b]
	totals = [defaultdict(float), defaultdict(float)]
	for book, tt in zip(books, totals, strict=False):
		for (line, _o, _d), v in book.v.items():
			if line.startswith("acct:"):
				tt[line] += v
	ranked = sorted(set(totals[0]) | set(totals[1]), key=lambda k: (-abs(totals[0][k]), -abs(totals[1][k])))
	fold = set(ranked[MAX_ACCOUNT_LINES:])
	for book in books:
		for key in [k for k in book.v if k[0] in fold]:
			book.v[("acct:", key[1], key[2])] += book.v.pop(key)
	return ranked[:MAX_ACCOUNT_LINES] + (["acct:"] if fold else [])


def _r_pnl(o, f, t, fv=None):
	fv = {**defaults(o), **(fv or {})}
	f, t = getdate(f), getdate(t)
	outlets = [frappe.get_cached_doc("RPOS Outlet", x.name) for x in _outlets(o)] if fv["outlet"] == ALL else [frappe.get_cached_doc("RPOS Outlet", fv["outlet"])]
	basis = fv["cost_basis"]
	cur = _compute(outlets, f, t, fv)
	prange = _compare_range(f, t, fv["compare"])
	prev = _compute(outlets, prange[0], prange[1], fv) if prange else None
	group, keys, key_of, labels, chart_labels, bucket_note = _buckets(f, t, fv["group_by"])
	show_buckets = group != "none" and len(keys) > 1
	acct_lines = _merge_accounts(cur, prev)
	names = {x.name: x.outlet_name for x in outlets}
	for b in filter(None, (cur, prev)):
		cur.accounts.update(b.accounts)

	# line -> bucket -> amount, line -> total, outlet -> line -> amount
	by_bucket = defaultdict(lambda: defaultdict(float))
	by_outlet = defaultdict(lambda: defaultdict(float))
	tot = defaultdict(float)
	for (line, outlet, d), v in cur.v.items():
		by_bucket[line][key_of.get(d, keys[0])] += v
		by_outlet[outlet][line] += v
		tot[line] += v
	ptot = defaultdict(float)
	if prev:
		for (line, _o, _d), v in prev.v.items():
			ptot[line] += v

	opex = (("labor", 1), *PLATFORM, *((a, 1) for a in acct_lines))
	gross = (*REV, *((k, -1) for k, _s in COS))
	net = (*gross, *((k, -1) for k, _s in opex))

	def amount(lines, source):
		return sum(s * source[k] for k, s in lines)

	rev_total = amount(REV, tot)

	rows, row_cls = [], []
	n_cols = (len(keys) if show_buckets else 0) + 1 + 1 + (2 if prev else 0)

	def head(label):
		rows.append([label, *([None] * n_cols)])
		row_cls.append("pl-h")

	def line(label, lines, cls="pl-l", optional=False, cost=False):
		total = amount(lines, tot)
		pv = amount(lines, ptot) if prev else None
		if optional and not flt(total, 2) and not flt(pv, 2):
			return
		vals = [amount(lines, {k: by_bucket[k][b] for k, _s in lines}) for b in keys] if show_buckets else []
		change = (total - pv) / abs(pv) * 100 if prev and pv else None
		rows.append([label, *vals, total, ins._pct(total, rev_total), *([pv, change] if prev else [])])
		row_cls.append(cls + (" inv" if cost else ""))

	food_label = {
		"recipe": _("Food cost of dishes sold (recipes)"),
		"stock": _("Stock used"),
		"purchases": _("Purchases received"),
	}[basis]
	head(_("Revenue"))
	line(_("Food & beverage sales"), (("gross_sales", 1),))
	line(_("Less discounts"), (("discounts", 1),), optional=True)  # stored negative: a fall is already bad news
	line(_("Net food & beverage sales"), (("gross_sales", 1), ("discounts", 1)), cls="pl-s")
	line(_("Service charge"), (("service", 1),), optional=True)
	line(_("Packaging charges"), (("packaging", 1),), optional=True)
	line(_("Rounding"), (("roundoff", 1),), optional=True)
	line(_("Net revenue"), REV, cls="pl-t")
	head(_("Cost of sales"))
	line(food_label, (("food", 1),), cost=True)
	if basis == "recipe":
		line(_("Waste & write-offs"), (("waste", 1),), optional=True, cost=True)
	line(_("Total cost of sales"), COS, cls="pl-s", cost=True)
	line(_("Gross profit"), gross, cls="pl-t")
	head(_("Operating expenses"))
	line(_("Labor (wages, GOSI, levy)"), (("labor", 1),), cost=True)
	line(_("Delivery platform commission"), (("commission", 1),), optional=True, cost=True)
	line(_("Delivery promo co-funding"), (("promo", 1),), optional=True, cost=True)
	line(_("Delivery packaging & per-order fees"), (("fees", 1),), optional=True, cost=True)
	for a in acct_lines:
		line(cur.accounts.get(a[5:], a[5:]) if a != "acct:" else _("Other accounting expenses"), ((a, 1),), optional=True, cost=True)
	line(_("Total operating expenses"), opex, cls="pl-s", cost=True)
	line(_("Net profit"), net, cls="pl-t pl-net")

	compare_label = {"previous": _("Previous period"), "year": _("Last year")}.get(fv["compare"])
	columns = [_("Line"), *(labels if show_buckets else []), _("Total"), _("% of revenue"), *([compare_label, _("Change")] if prev else [])]
	types = ["text", *(["currency"] * len(keys) if show_buckets else []), "currency", "pct", *(["currency", "spct"] if prev else [])]

	# ----------------------------------------------------------------------- KPIs
	gp, np_, ox, cs = amount(gross, tot), amount(net, tot), amount(opex, tot), amount(COS, tot)
	labor = tot["labor"]

	def delta(lines):
		if not prev:
			return None
		pv = amount(lines, ptot)
		return (amount(lines, tot) - pv) / abs(pv) * 100 if pv else None

	delta_label = {"previous": _("vs previous period"), "year": _("vs last year")}.get(fv["compare"])
	kpis = [
		{"label": _("Net revenue"), "value": rev_total, "type": "currency", "delta": delta(REV), "delta_label": delta_label},
		{"label": _("Gross profit"), "value": gp, "type": "currency", "delta": delta(gross), "delta_label": delta_label,
		 "sub": _("{0}% of revenue").format(round(ins._pct(gp, rev_total) or 0, 1))},
		{"label": _("Operating expenses"), "value": ox, "type": "currency", "sub": _("{0}% of revenue").format(round(ins._pct(ox, rev_total) or 0, 1))},
		{"label": _("Net profit"), "value": np_, "type": "currency", "delta": delta(net), "delta_label": delta_label,
		 "sub": _("{0}% net margin").format(round(ins._pct(np_, rev_total) or 0, 1)), "tone": "down" if np_ < 0 else "up"},
		{"label": _("Cost of sales %"), "value": ins._pct(cs, rev_total), "type": "pct"},
		{"label": _("Prime cost %"), "value": ins._pct(cs + labor, rev_total), "type": "pct", "sub": _("cost of sales + labor")},
	]

	# ----------------------------------------------------------------------- charts
	other_opex = tuple(x for x in opex if x[0] != "labor")
	columns_charts, lines_charts = [], []
	if show_buckets:
		def bucket_amount(lines, b):
			return sum(s * by_bucket[k][b] for k, s in lines)

		columns_charts.append({
			"title": _("Where revenue goes"), "sub": _("Net revenue split into costs and profit"), "type": "currency",
			"names": [_("Cost of sales"), _("Labor"), _("Other expenses"), _("Net profit")],
			"colors": ["#7d4f27", "#2f4a86", "#c8962e", "#0e5a4a"],
			"rows": [{"label": chart_labels[i], "values": [bucket_amount(COS, b), by_bucket["labor"][b], bucket_amount(other_opex, b),
															 max(0.0, bucket_amount(net, b))]} for i, b in enumerate(keys)],
		})
		lines_charts.append({
			"title": _("Margins"), "sub": _("Share of net revenue"), "labels": chart_labels, "type": "pct",
			"series": [
				{"name": _("Net margin %"), "values": [ins._pct(bucket_amount(net, b), bucket_amount(REV, b)) for b in keys], "color": "#0e5a4a", "width": 2.6},
				{"name": _("Gross margin %"), "values": [ins._pct(bucket_amount(gross, b), bucket_amount(REV, b)) for b in keys], "color": "#7d4f27"},
				{"name": _("Prime cost %"), "values": [ins._pct(bucket_amount(COS, b) + by_bucket["labor"][b], bucket_amount(REV, b)) for b in keys],
				 "color": "#a3241c"},
			],
		})
	cost_rows = [
		(_("Cost of sales"), cs), (_("Labor"), labor), (_("Delivery platforms"), amount(PLATFORM, tot)),
		(_("Other expenses"), sum(tot[a] for a in acct_lines)),
	]
	bar_charts = [{
		"title": _("Costs as % of net revenue"), "type": "pct", "horizontal": 1,
		"rows": [{"label": k, "value": ins._pct(v, rev_total), "tone": "warn"} for k, v in cost_rows if flt(v)]
		+ [{"label": _("Net profit"), "value": ins._pct(np_, rev_total), "tone": "bad" if np_ < 0 else ""}],
	}] if rev_total else []

	# ----------------------------------------------------------------------- tables
	tables = [{
		"title": _("Profit & loss statement"),
		"sub": _("{0} to {1}").format(fmt_date(f), fmt_date(t)),
		"columns": columns, "types": types, "rows": rows, "row_cls": row_cls, "cls": "rp-pl", "neg_red": 1,
	}]
	if not fv["channel"] and cur.channels:
		chans = sorted(cur.channels.items(), key=lambda x: -x[1]["net"])
		whole = sum(c["net"] for _k, c in chans)
		tables.append({
			"title": _("By channel"), "sub": _("Recipe food cost and platform terms, before shared costs"),
			"columns": [_("Channel"), _("Bills"), _("Net sales"), _("Share"), _("Recipe food cost"), _("Food cost %"), _("Platform costs"),
						_("Contribution"), _("Contribution %")],
			"types": ["text", "int", "currency", "pct", "currency", "pct", "currency", "currency", "pct"],
			"rows": [[_(k), c["bills"], c["net"], ins._pct(c["net"], whole), c["food"], ins._pct(c["food"], c["net"]), c["platform"],
					  c["net"] - c["food"] - c["platform"], ins._pct(c["net"] - c["food"] - c["platform"], c["net"])] for k, c in chans],
		})
	if len(outlets) > 1:
		orows = []
		for outlet in [*(x.name for x in outlets), None]:
			src = by_outlet.get(outlet)
			if not src:
				continue
			r_rev, r_cs, r_lab, r_net = amount(REV, src), amount(COS, src), src["labor"], amount(net, src)
			orows.append([names.get(outlet) or _("Shared (no outlet)"), r_rev, r_cs, r_rev - r_cs, ins._pct(r_rev - r_cs, r_rev), r_lab,
						  amount(other_opex, src), r_net, ins._pct(r_net, r_rev)])
		tables.append({
			"title": _("By outlet"), "sub": _("Shared costs (staff or expenses not tied to one outlet) are on their own row"),
			"columns": [_("Outlet"), _("Net revenue"), _("Cost of sales"), _("Gross profit"), _("Gross margin"), _("Labor"), _("Other expenses"),
						_("Net profit"), _("Net margin")],
			"types": ["text", "currency", "currency", "currency", "pct", "currency", "currency", "currency", "spct"],
			"rows": orows, "neg_red": 1,
		})
	tables.append({
		"title": _("Memo"), "sub": _("Collected on bills but not revenue or cost"),
		"columns": [_("Item"), _("Amount")], "types": ["text", "text"],
		"rows": [
			[_("Paid bills"), str(cur.bills)],
			[_("Average bill (net revenue)"), ins._money(o, rev_total / cur.bills) if cur.bills else "-"],
			[_("VAT collected on bills (payable to ZATCA)"), ins._money(o, cur.vat)],
			[_("Tips collected (paid to staff)"), ins._money(o, cur.tips)],
		],
	})

	# ----------------------------------------------------------------------- insights
	insights = []
	cs_pct, lab_pct = ins._pct(cs, rev_total), ins._pct(labor, rev_total)
	if rev_total:
		if np_ < 0:
			insights.append(_("The period ran at a loss of {0}: costs are {1}% of net revenue.").format(
				ins._money(o, -np_), round(ins._pct(cs + ox, rev_total) or 0)))
		if cs_pct and cs_pct > 38:
			insights.append(_("Cost of sales is {0}% of net revenue, above the usual 28-35% for restaurants: check portions, waste and supplier prices.")
							.format(round(cs_pct, 1)))
		if lab_pct and lab_pct > 35:
			insights.append(_("Labor is {0}% of net revenue, above the usual 25-35%: compare the roster with the busy hours (Sales per labor hour).")
							.format(round(lab_pct, 1)))
		if (cs_pct or 0) + (lab_pct or 0) > 65:
			insights.append(_("Prime cost (cost of sales + labor) is {0}%; above 65% leaves little for rent and other costs.")
							.format(round((cs_pct or 0) + (lab_pct or 0), 1)))
	prev_rev = amount(REV, ptot) if prev else 0
	if rev_total and prev_rev:
		# the cost whose share of revenue grew the most (amounts alone grow with sales)
		cost_keys = [("food", food_label), ("waste", _("Waste & write-offs")), ("labor", _("Labor")),
					 ("commission", _("Delivery platform commission"))] + [(a, cur.accounts.get(a[5:], _("Other accounting expenses"))) for a in acct_lines]
		share = {k: (tot[k] / rev_total - ptot[k] / prev_rev) * 100 for k, _l in cost_keys}
		key, label = max(cost_keys, key=lambda x: share[x[0]])
		if share[key] >= 1:
			insights.append(_("{0} went from {1}% to {2}% of net revenue ({3}).").format(
				label, round(ptot[key] / prev_rev * 100, 1), round(tot[key] / rev_total * 100, 1), delta_label))
	if show_buckets and rev_total:
		profits = [(labels[i], sum(s * by_bucket[k][b] for k, s in net)) for i, b in enumerate(keys)]
		best, worst = max(profits, key=lambda x: x[1]), min(profits, key=lambda x: x[1])
		if best[0] != worst[0]:
			insights.append(_("Best column: {0} ({1} profit). Weakest: {2} ({3}).").format(
				best[0], ins._money(o, best[1]), worst[0], ins._money(o, worst[1])))

	# ----------------------------------------------------------------------- notes
	notes = [
		_("Revenue is paid bills net of VAT; tips go to staff and are not revenue."),
		{
			"recipe": _("Cost of sales = recipe (BOM) cost of the dishes sold, plus dishes voided after the kitchen got them and Wastage stock entries."),
			"stock": _("Cost of sales = value of stock that left the outlet warehouses (stock issues, counts, sales that update stock), not transfers."),
			"purchases": _("Cost of sales = purchases received in the period (net of VAT); it does not adjust for stock still on the shelf."),
		}[basis],
		_("Labor = each staff member's monthly wage (or latest Salary Slip) + GOSI + expat levy, per day. Staff without an outlet count "
		  "in full when one outlet is shown, and once on All outlets."),
		_("Other expenses = Expense accounts in ERPNext accounting for the outlet's cost center, without cost of goods, stock and round-off accounts.")
		if fv["expenses"] == "1" else _("Other expenses from accounting are left out (filter)."),
	]
	if fv["channel"]:
		notes.append(_("Costs that cannot be traced to {0} (labor, stock, purchases, accounting expenses) are shared out by its share of net sales.")
					 .format(_(fv["channel"])))
	if basis == "recipe":
		notes.append(ins._no_cost_note(cur.missing))
	notes += [bucket_note, *dict.fromkeys(cur.notes)]

	outlet_label = _("All outlets") if fv["outlet"] == ALL else names.get(fv["outlet"], o.outlet_name)
	margin = ins._pct(np_, rev_total)
	return {
		"outlet": outlet_label,
		"layout": "tables-first",
		"finding": _("Net profit of {0} on {1} net revenue ({2}% margin).").format(ins._money(o, np_), ins._money(o, rev_total), round(margin, 1))
		if rev_total else _("No paid bills in this period."),
		"kpis": kpis,
		"insights": insights[:4],
		"columns": columns_charts,
		"lines": lines_charts,
		"charts": bar_charts,
		"tables": tables,
		"note": ins._join(*notes),
	}
