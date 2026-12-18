// Restaurant POS portal: Guided flow. The whole restaurant as one pipeline of 12 stages, from head office to reports.
// Every step opens the real screen; a bar on that screen then leads to the next step or back to the pipeline.
// Mixed into the RPOS class (see page/rpos/rpos.js). Server: pipeline.py (how far each step is).
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;

function style_once() {
	if (document.getElementById("rp-flow-css")) return;
	const st = document.createElement("style");
	st.id = "rp-flow-css";
	st.textContent = `
		.fl-top { display: flex; align-items: center; gap: 20px; flex-wrap: wrap; padding: 16px 18px; margin-block-end: 16px; }
		.fl-top .grow { flex: 1 1 280px; } .fl-top h3 { margin: 0 0 4px; font-size: 16px; } .fl-top p { margin: 0; color: var(--text-2); }
		.fl-bar { block-size: 8px; max-inline-size: 420px; margin-block-start: 10px; border-radius: var(--radius-full); background: var(--track); overflow: hidden; }
		.fl-bar i { display: block; block-size: 100%; background: var(--success); }
		.fl-grid { display: grid; grid-template-columns: 300px minmax(0, 1fr); gap: 16px; align-items: start; }
		.fl-list { padding: 8px; }
		.fl-ph { padding: 12px 10px 4px; font-size: 12px; font-weight: 600; color: var(--text-3); }
		.fl-st { display: flex; align-items: center; gap: 12px; inline-size: 100%; padding: 8px 10px; border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--text); text-align: start; }
		.fl-st:hover { background: var(--state-hover); } .fl-st.on { background: var(--surface-red-soft); }
		.fl-st:focus-visible { outline: none; box-shadow: var(--ring); }
		.fl-st .t { flex: 1; min-inline-size: 0; font-weight: 500; } .fl-st.on .t { font-weight: 600; color: var(--text-red); }
		.fl-no { display: grid; place-items: center; flex: 0 0 28px; block-size: 28px; border-radius: 50%; border: 1.5px solid var(--border-cream); background: var(--surface); color: var(--text-2); font-size: 13px; font-weight: 600; font-variant-numeric: tabular-nums; }
		.fl-no .rp-ic { inline-size: 14px; block-size: 14px; }
		.fl-no.done { background: var(--st-ready-bg); border-color: var(--st-ready-dot); color: var(--st-ready-fg); }
		.fl-no.todo, .fl-no.attention { background: var(--st-cook-bg); border-color: var(--st-cook-dot); color: var(--st-cook-fg); }
		.fl-hd { display: flex; align-items: flex-start; gap: 14px; padding: 18px; border-block-end: 1px solid var(--border); }
		.fl-hd h2 { margin: 0 0 4px; font-size: 20px; } .fl-hd p { margin: 0; color: var(--text-2); max-inline-size: 68ch; }
		.fl-hd .ic { display: grid; place-items: center; flex: 0 0 44px; block-size: 44px; border-radius: var(--radius-md); background: var(--surface-cream); color: var(--icon-strong); }
		.fl-row { display: flex; align-items: center; gap: 14px; inline-size: 100%; padding: 13px 18px; border: 0; border-block-end: 1px solid var(--rule-faint); background: transparent; color: var(--text); text-align: start; }
		.fl-row:hover { background: var(--state-hover); } .fl-row:focus-visible { outline: none; box-shadow: inset 0 0 0 2px var(--action); }
		.fl-row .x { flex: 1; min-inline-size: 0; } .fl-row b { display: block; font-size: 14.5px; } .fl-row small { color: var(--text-3); font-size: 13px; }
		.fl-row > .rp-ic { flex: none; inline-size: 18px; block-size: 18px; color: var(--text-3); }
		[dir="rtl"] .fl-flip { transform: scaleX(-1); }
		.fl-ft { display: flex; justify-content: space-between; gap: 10px; padding: 14px 18px; }
		.rp-flowbar:empty { display: none; }
		.rp-flowbar { display: flex; align-items: center; gap: 10px; flex: 0 0 auto; padding: 6px 14px; border-block-end: 1px solid var(--border-strong); background: var(--st-new-bg); color: var(--st-new-fg); font-size: 13px; }
		.rp-flowbar .w { flex: 1; min-inline-size: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
		.rp-flowbar .rp-btn .rp-ic { inline-size: 15px; block-size: 15px; }
		@media (max-width: 1000px) {
			.fl-grid { grid-template-columns: minmax(0, 1fr); } .fl-ph { display: none; }
			.fl-list { display: flex; gap: 6px; overflow-x: auto; } .fl-st { inline-size: auto; flex: none; white-space: nowrap; }
		}
		.rp-phone .rp-flowbar .fl-prev, .rp-phone .rp-flowbar .lb { display: none; }
		.rp-phone .fl-row { padding-inline: 12px; gap: 10px; }
	`;
	document.head.appendChild(st);
}

// The pipeline. stage: [key, icon, title, what it is for, steps], step: [key, title, what it is for, where it opens]
// where: {s: screen} {m: Masters key} {set: Settings section title} {r: report key} {p: Purchasing tab} {shift: 1}
// A step's key is its row in pipeline.get_pipeline, which says how far it is (no row = a plain link).
const PHASES = () => [
	[__("Set up once"), [
		["office", "home", __("Head office"), __("Who you are and the rules everyone works by: company details, outlets, policies and opening balances."), [
			["identity", __("Company details"), __("Name, address, VAT and CR numbers on every receipt"), { set: __("Outlet") }],
			["branches", __("Outlets"), __("Every restaurant you run"), { m: "branches" }],
			["hierarchy", __("Brands, regions & zones"), __("Only if you run several outlets"), { m: "hierarchy" }],
			["rules", __("POS rules"), __("Shifts, discounts and manager approvals"), { set: __("POS rules") }],
			["approvals", __("Purchase approvals & budgets"), __("Who may approve how much"), { m: "proccontrols" }],
			["opening", __("Opening balances"), __("What you had and owed on day one"), { m: "opening" }],
		]],
		["outlet", "layout", __("Outlet setup"), __("The place and the people: where guests sit, where food is cooked, who works and how guests pay."), [
			["floors", __("Floors & tables"), __("Floor plans and seats"), { m: "floors" }],
			["stations", __("Kitchen stations"), __("Where dishes are cooked"), { m: "stations" }],
			["payments", __("Payment methods"), __("Cash, Mada, cards"), { m: "payments" }],
			["users", __("Staff and permissions"), __("A login and a role for each person"), { m: "users" }],
			["printers", __("Printers & display"), __("Kitchen, bar and receipt printers"), { m: "printers" }],
			["roster", __("Roster"), __("Weekly shifts per staff"), { m: "roster" }],
			["checklists", __("Checklists"), __("Opening, closing, cleaning, hygiene tasks"), { m: "cktemplates" }],
		]],
		["menu", "book", __("Menu and pricing"), __("What you sell and what it costs you. With recipes, every sale takes its ingredients out of stock."), [
			["categories", __("Categories"), __("Groups on the order screen"), { m: "categories" }],
			["dishes", __("Dishes, variants & combos"), __("Names, photos, prices per channel"), { m: "dishes" }],
			["modifiers", __("Modifiers"), __("Rice choice, spice, sides"), { m: "modifiers" }],
			["materials", __("Raw materials"), __("Stock items and par levels"), { m: "materials" }],
			["recipes", __("Recipes"), __("Open a dish to add its ingredients"), { m: "dishes" }],
			["taxes", __("VAT on sales"), __("Run Saudi setup to add the 15% VAT"), { set: __("Saudi restaurant setup") }],
			["omenu", __("Outlet menu & prices"), __("A different price or dish in one outlet"), { m: "omenu" }],
		]],
	]],
	[__("Every order"), [
		["orders", "bag", __("Order acquisition"), __("Where orders come from: tables, counter, QR code, kiosk, website and delivery apps. They all reach the same kitchen."), [
			["open_orders", __("Floors & tables"), __("Seat guests and take dine-in orders"), { s: "floor" }],
			["pos", __("Point of sale"), __("Takeaway and delivery orders"), { s: "pos" }],
			["online", __("Online orders to accept"), __("From the delivery apps and the website"), { s: "live" }],
			["reservations", __("Reservations"), __("Bookings and arrivals"), { s: "reservations" }],
			["qr", __("Table QR codes"), __("QR menu and ordering from the table"), { m: "qr" }],
			["apps", __("Connect delivery apps"), __("HungerStation, Jahez, Keeta"), { set: __("Online orders") }],
		]],
		["process", "check", __("POS processing"), __("Check the order, give only the discounts you allow and send it to the kitchen. Prices and VAT are worked out for you."), [
			["hold", __("Orders on hold"), __("Finish or cancel them"), { s: "live" }],
			["itemswitch", __("Item on / off"), __("Pause dishes for a few hours"), { s: "itemswitch" }],
			["reasons", __("Discount reasons"), __("Picked on discounts"), { m: "reasons" }],
			["coupons", __("Coupons & vouchers"), __("Codes guests give at payment"), { m: "coupons" }],
		]],
		["kitchen", "flame", __("Kitchen execution"), __("Tickets go to the right station by themselves. Watch what is late."), [
			["kitchen", __("Kitchen display"), __("Tickets being cooked"), { s: "kitchen" }],
			["kroutes", __("Ticket printing"), __("Which station prints where"), { m: "printers" }],
			["tickets", __("Kitchen ticket times"), __("How long dishes really take"), { r: "tickets" }],
		]],
		["fulfil", "truck", __("Fulfilment"), __("Serve the table, hand over the takeaway bag or send the rider."), [
			["ready", __("Ready to serve"), __("Cooked and waiting to be taken out"), { s: "live" }],
			["deliveries", __("Deliveries"), __("Riders and drop-offs"), { s: "deliveries" }],
			["zones", __("Delivery zones"), __("Areas, charges, minimum order, promise"), { m: "dzones" }],
		]],
	]],
	[__("Money and stock"), [
		["settle", "receipt", __("Financial settlement"), __("Open the shift, collect the money, then close the day. The invoice is made when the bill is paid."), [
			["shift", __("Cashier shift"), __("Open in the morning, count and close at night"), { shift: 1 }],
			["to_pay", __("Bills to collect"), __("Printed but not paid yet"), { s: "floor" }],
			["bills", __("Bills"), __("Reprint and refund"), { s: "bills" }],
			["cashbook", __("Cash book"), __("Expenses, withdrawals, top-ups"), { s: "cashbook" }],
			["dues", __("Due payments"), __("Collect bills on account"), { s: "dues" }],
			["cardpay", __("Card payments"), __("Terminal batch, payment links"), { m: "cardpay" }],
			["dayend", __("Day end"), __("Check, close and review days"), { s: "dayend" }],
		]],
		["stock", "package", __("Inventory and procurement"), __("Sales take ingredients out by recipe. Count, record waste, order what is short and receive it."), [
			["stockuse", __("Ingredient stock"), __("Sales whose ingredients were not taken out"), { m: "stockuse" }],
			["wastage", __("Wastage"), __("Spoiled or expired stock"), { m: "wastage" }],
			["stockcount", __("Stock count"), __("Count, compare, approve"), { s: "stockcount" }],
			["reorder", __("What to order"), __("Suggestions from real usage"), { s: "reorder" }],
			["requests", __("Requests"), __("Material requests to approve"), { s: "requests" }],
			["purchasing", __("Purchase orders"), __("Orders and receiving"), { p: "orders" }],
			["suppliers", __("Suppliers"), __("Who you buy from"), { m: "suppliers" }],
		]],
		["accounts", "layers", __("Accounting"), __("Sales and purchases post by themselves. Your part is to match what came in and went out, then close the month."), [
			["supinvoices", __("Supplier invoices"), __("Match invoice, order and delivery"), { m: "supinvoices" }],
			["bank", __("Bank reconciliation"), __("Statement, matching, unmatched"), { m: "bank" }],
			["platforms", __("Platform statements"), __("Check the delivery apps' commission"), { m: "platforms" }],
			["monthend", __("Month-end"), __("GOSI, end of service, VAT, Zakat, payouts"), { m: "monthend" }],
			["vat_return", __("VAT return (ZATCA form)"), __("The figures to declare"), { r: "vat_return", admin: 1 }],
		]],
	]],
	[__("Grow"), [
		["retain", "star", __("Customer retention"), __("Know your guests, answer complaints and bring them back."), [
			["customers", __("Customers & loyalty"), __("Profiles, history, points"), { m: "customers" }],
			["feedback", __("Feedback & complaints"), __("Ratings and complaints to resolve"), { m: "feedback" }],
			["campaigns", __("Campaigns"), __("Birthday, anniversary, win-back offers"), { m: "campaigns" }],
			["cohorts", __("Guest retention"), __("How many guests come back"), { r: "cohorts" }],
		]],
		["insight", "chart", __("Business intelligence"), __("Read the numbers, then go back to the stage that needs work."), [
			["dashboard", __("Command center"), __("Today at a glance"), { s: "dashboard" }],
			["r_sales", __("Sales summary"), __("By day, hour, order type and payment"), { r: "sales" }],
			["r_pnl", __("Profit & loss"), __("What is left after every cost"), { r: "pnl", admin: 1 }],
			["r_menu", __("Menu engineering"), __("Which dishes earn and which do not"), { r: "menu_eng", admin: 1 }],
			["r_staff", __("Staff performance"), __("Sales per person"), { r: "staff" }],
			["r_day", __("Day-end close & head-office summary"), __("Closed days and their open points"), { r: "day_close" }],
		]],
	]],
];

window.RPOSFlow = {
	// the stages with only the steps this user may open: [{key, icon, title, desc, phase, no, steps: [{key, title, desc, go}]}]
	flow_stages() {
		const masters = new Set(this.masters_nav().flatMap(([, items]) => items).map((x) => x[0]));
		const screens = new Map(window.RP_SCREENS().map((x) => [x[0], x[3]]));
		const may = (g) => (g.m ? masters.has(g.m) : g.set || g.admin ? this.is_admin() : g.s ? this.can(screens.get(g.s) || "manage") : true);
		let no = 0;
		return PHASES().flatMap(([phase, stages]) => stages.map(([key, ic, title, desc, steps]) => ({
			key, icon: ic, title, desc, phase, no: ++no,
			steps: steps.filter((s) => may(s[3])).map(([k, t, d, go]) => ({ key: k, title: t, desc: d, go })),
		}))).filter((s) => s.steps.length);
	},
	// done / todo / attention / "" for a stage, from its steps
	flow_stage_state(stage) {
		const rows = stage.steps.map((s) => this._fl[s.key]).filter(Boolean);
		if (rows.some((r) => r.state === "todo")) return "todo";
		if (rows.some((r) => r.state === "attention")) return "attention";
		return rows.some((r) => r.req || r.work) ? "done" : "";
	},
	async go_pipeline() {
		style_once();
		this._flow = null;
		this.order = null;
		this.cart = [];
		this.dirty = false;
		const $c = this.shell("pipeline", __("Guided flow"), this.outlet_sub());
		$c.html(`<div class="rp-scroll rp-pad rp-flow" style="flex:1"><div class="rp-empty">${__("Loading...")}</div></div>`);
		$c.on("click", "[data-fs]", (e) => {
			this._fl_stage = e.currentTarget.dataset.fs;
			this.draw_pipeline();
		});
		$c.on("click", "[data-fo]", (e) => {
			const [stage, step] = e.currentTarget.dataset.fo.split("/");
			this.flow_open(stage, step);
		});
		this._tint = setInterval(() => this.screen === "pipeline" && this.load_pipeline(), 60000);
		await this.load_pipeline();
	},
	async load_pipeline() {
		const r = await this.call("pipeline.get_pipeline", {}, false);
		if (this.screen !== "pipeline") return;
		this._fl = r.steps;
		this.draw_pipeline();
	},
	flow_badge(r) {
		if (!r) return "";
		const b = (tone, text) => `<span class="rp-badge ${tone}">${text}</span>`;
		if (r.shift) return r.state === "done" ? b("ok", __("Shift open")) : b("warn", __("No shift"));
		if (r.of !== undefined) return b(r.state === "done" ? "ok" : "", __("{0} of {1}", [r.n, r.of]));
		if (r.state === "attention") return r.late ? b("bad", __("{0} late", [r.n])) : b("warn", __("{0} waiting", [r.n]));
		if (r.state === "live") return r.n ? b("info", __("{0} now", [r.n])) : "";
		if (r.state === "todo") return b("warn", __("To do"));
		if (r.state === "optional") return b("", __("Optional"));
		return b("ok", r.work ? __("All clear") : r.n ? `${icon("check")} ${r.n}` : __("Done"));
	},
	draw_pipeline() {
		const stages = this.flow_stages();
		const row = (s) => this._fl[s.key] || {};
		const all = stages.flatMap((st) => st.steps.map((s) => ({ st, s, r: row(s) })));
		const need = all.filter((x) => x.r.req);
		const done = need.filter((x) => x.r.state === "done").length;
		const ready = done === need.length;
		// what to do now: the first missing setup step, else the shift, else work that is waiting
		const next = need.find((x) => x.r.state === "todo") || all.find((x) => x.r.state === "todo") || all.find((x) => x.r.state === "attention");
		const cur = stages.find((s) => s.key === this._fl_stage) || (next ? next.st : stages[0]);
		this._fl_stage = cur.key;
		const at = stages.indexOf(cur);
		const $f = this.$root.find(".rp-flow");
		const x = $f.find(".fl-list").scrollLeft() || 0;
		const open = (st, s) => `data-fo="${st.key}/${s.key}"`;
		const side = (st, dir) => (st ? `<button class="rp-btn" data-fs="${st.key}">${dir < 0 ? icon("back", "fl-flip") : ""} ${esc(st.title)} ${dir > 0 ? icon("chevron", "fl-flip") : ""}</button>` : "<span></span>");
		let phase = "";
		$f.html(`<div class="rp-card fl-top"><div class="grow"><h3>${ready ? __("Your restaurant is set up") : __("Setup: {0} of {1} done", [done, need.length])}</h3>
				<p>${next ? `${__("Next")}: <b>${esc(next.s.title)}</b> · ${esc(next.s.desc)}` : __("Nothing is waiting. Pick any stage to open its screens.")}</p>
				${ready ? "" : `<div class="fl-bar" role="progressbar" aria-valuemin="0" aria-valuemax="${need.length}" aria-valuenow="${done}"><i style="inline-size:${(done / need.length) * 100}%"></i></div>`}</div>
				${next ? `<button class="rp-btn primary big" ${open(next.st, next.s)}>${ready ? __("Do this now") : __("Continue setup")} ${icon("chevron", "fl-flip")}</button>` : ""}</div>
			<div class="fl-grid"><nav class="rp-card fl-list" aria-label="${__("Stages")}">${stages.map((st) => {
				const state = this.flow_stage_state(st);
				const n = st.steps.filter((s) => ["todo", "attention"].includes(row(s).state)).length;
				const head = st.phase === phase ? "" : `<div class="fl-ph">${esc(st.phase)}</div>`;
				phase = st.phase;
				return `${head}<button class="fl-st ${st === cur ? "on" : ""}" data-fs="${st.key}" ${st === cur ? 'aria-current="step"' : ""}><span class="fl-no ${state}">${state === "done" ? icon("check") : st.no}</span>
					<span class="t">${esc(st.title)}</span>${n ? `<span class="rp-badge warn">${n}</span>` : ""}</button>`;
			}).join("")}</nav>
			<section class="rp-card"><div class="fl-hd"><span class="ic">${icon(cur.icon)}</span><div><h2>${cur.no}. ${esc(cur.title)}</h2><p>${esc(cur.desc)}</p></div></div>
				${cur.steps.map((s) => `<button class="fl-row" ${open(cur, s)}><span class="x"><b>${esc(s.title)}</b><small>${esc(s.desc)}</small></span>${this.flow_badge(this._fl[s.key])}${icon("chevron", "fl-flip")}</button>`).join("")}
				<div class="fl-ft">${side(stages[at - 1], -1)}${side(stages[at + 1], 1)}</div></section></div>`);
		$f.find(".fl-list").scrollLeft(x);
	},

	// ================================================================== opening a step, and the bar that leads on from it
	async flow_open(stage_key, step_key) {
		const stage = this.flow_stages().find((s) => s.key === stage_key);
		const step = stage && stage.steps.find((s) => s.key === step_key);
		if (!step) return;
		const go = step.go;
		if (this.screen === "order" && this.dirty && (this.cart.length || this.order.name)) await this.save(false);
		this._fl_stage = stage_key;
		if (go.shift) {
			// a dialog, not a screen: it opens over the pipeline
			if (this.screen !== "pipeline") await this.go_pipeline();
			return this.a_shift();
		}
		this._flow = { stage: stage_key, step: step_key };
		if (go.m) return this.go_masters(go.m);
		if (go.p) return this.go_purchasing(go.p);
		if (go.r) {
			this._rp = this._rp || { key: null, period: "7", from: null, to: null };
			this._rp.key = go.r;
			return this.go_reports();
		}
		if (go.set) {
			await this.go_settings();
			this.$root.find(".rp-setwrap .rp-msub-i").filter((i, el) => $(el).find("b").text().trim() === go.set).first().trigger("click");
			return;
		}
		return this.a_nav({ s: go.s, flow: 1 });
	},
	// shell() calls this on every screen; the bar stays empty unless the screen was opened from the pipeline
	render_flow_bar() {
		const $b = this.$root.find(".rp-flowbar");
		if (!$b.length || !this._flow) return;
		const list = this.flow_stages().flatMap((st) => st.steps.map((s) => ({ st, s })));
		const i = list.findIndex((x) => x.st.key === this._flow.stage && x.s.key === this._flow.step);
		if (i < 0) return;
		const { st, s } = list[i];
		const to = (x) => `data-a="flow_step" data-f="${x.st.key}" data-k="${x.s.key}" title="${esc(x.s.title)}"`;
		const prev = list[i - 1];
		const next = list[i + 1];
		$b.html(`<button class="rp-btn sm" data-a="flow_back" title="${__("Guided flow")}">${icon("back", "fl-flip")} <span class="lb">${__("Guided flow")}</span></button>
			<span class="w">${st.no}. ${esc(st.title)} · <b>${esc(s.title)}</b></span>
			${prev ? `<button class="rp-btn sm fl-prev" ${to(prev)}>${__("Previous")}</button>` : ""}
			${next ? `<button class="rp-btn sm" ${to(next)}><span>${__("Next")}<span class="lb">: ${esc(next.s.title)}</span></span> ${icon("chevron", "fl-flip")}</button>` : ""}`);
	},
	a_flow_step(d) {
		this.flow_open(d.f, d.k);
	},
	a_flow_back() {
		this.a_nav({ s: "pipeline" });
	},
	// the user went somewhere else on the same screen (another master, another report): the bar no longer describes it
	flow_end() {
		this._flow = null;
		this.$root.find(".rp-flowbar").empty();
	},
};
})();
