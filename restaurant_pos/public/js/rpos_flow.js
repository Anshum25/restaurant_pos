// Restaurant POS portal: Workflow. The restaurant as a few short, ERPNext-style cycles instead of a long pipeline:
//   Setup (once, like ERPNext's onboarding)  Company details > VAT > Floors & tables > Kitchen stations > Menu > Payment methods > Staff
//   Selling (every day)                      Open shift > Take order > Kitchen ticket > Bill & payment > Close the day
//   Buying & stock                           Material request > Purchase order > Receive goods > Supplier invoice > Stock count
//   Reports                                  Sales summary, Day-end close, Profit & loss
// Every step opens the real screen; a bar on that screen leads to the next step of the same cycle, or back here.
// Everything else (coupons, delivery zones, recipes, loyalty, bank ...) stays in the menu and in quick search (Ctrl K).
// Mixed into the RPOS class (see page/rpos/rpos.js). Server: pipeline.py (how far each step is).
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;

function style_once() {
	if (document.getElementById("rp-flow-css")) return;
	const st = document.createElement("style");
	st.id = "rp-flow-css";
	st.textContent = `
		.rp-flow { display: flex; flex-direction: column; gap: 16px; }
		.fl-card > header { display: flex; align-items: flex-start; gap: 14px; padding: 16px 18px; border-block-end: 1px solid var(--border); }
		.fl-card > header .grow { flex: 1 1 auto; min-inline-size: 0; }
		.fl-card > header h3 { margin: 0 0 4px; font-size: 16px; } .fl-card > header p { margin: 0; color: var(--text-2); max-inline-size: 70ch; }
		.fl-card > header .ic { display: grid; place-items: center; flex: 0 0 40px; block-size: 40px; border-radius: var(--radius-md); background: var(--surface-cream); color: var(--icon-strong); }
		.fl-card.closed > header { border-block-end: 0; }
		.fl-bar { block-size: 8px; max-inline-size: 420px; margin-block-start: 10px; border-radius: var(--radius-full); background: var(--track); overflow: hidden; }
		.fl-bar i { display: block; block-size: 100%; background: var(--success); }
		.fl-no { display: grid; place-items: center; flex: 0 0 28px; block-size: 28px; border-radius: 50%; border: 1.5px solid var(--border-cream); background: var(--surface); color: var(--text-2); font-size: 13px; font-weight: 600; font-variant-numeric: tabular-nums; }
		.fl-no .rp-ic { inline-size: 14px; block-size: 14px; }
		.fl-no.done { background: var(--st-ready-bg); border-color: var(--st-ready-dot); color: var(--st-ready-fg); }
		.fl-no.todo, .fl-no.attention { background: var(--st-cook-bg); border-color: var(--st-cook-dot); color: var(--st-cook-fg); }
		/* setup: a checklist, like ERPNext's onboarding */
		.fl-row { display: flex; align-items: center; gap: 14px; inline-size: 100%; padding: 12px 18px; border: 0; border-block-end: 1px solid var(--rule-faint); background: transparent; color: var(--text); text-align: start; }
		.fl-row:last-child { border-block-end: 0; }
		.fl-row:hover { background: var(--state-hover); } .fl-row:focus-visible { outline: none; box-shadow: inset 0 0 0 2px var(--action); }
		.fl-row .x { flex: 1; min-inline-size: 0; } .fl-row b { display: block; font-size: 14.5px; } .fl-row small { color: var(--text-3); font-size: 13px; }
		.fl-row.done b { color: var(--text-2); font-weight: 500; }
		.fl-row > .rp-ic { flex: none; inline-size: 18px; block-size: 18px; color: var(--text-3); }
		/* a cycle: one document leads to the next */
		.fl-chain { display: flex; align-items: stretch; gap: 6px; padding: 16px 18px; overflow-x: auto; }
		.fl-box { display: flex; flex-direction: column; align-items: flex-start; gap: 6px; flex: 1 1 0; min-inline-size: 150px; padding: 12px; border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface); color: var(--text); text-align: start; }
		.fl-box:hover { background: var(--state-hover); } .fl-box:focus-visible { outline: none; box-shadow: var(--ring); }
		.fl-box.attention, .fl-box.todo { border-color: var(--st-cook-dot); }
		.fl-box b { font-size: 14.5px; } .fl-box small { color: var(--text-3); font-size: 12.5px; line-height: 1.35; }
		.fl-box .rp-badge { margin-block-start: auto; }
		.fl-arr { align-self: center; flex: none; color: var(--text-3); } .fl-arr .rp-ic { inline-size: 18px; block-size: 18px; }
		.fl-links { display: flex; flex-wrap: wrap; gap: 8px; padding: 14px 18px; }
		.fl-more { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; padding: 4px 2px; color: var(--text-2); font-size: 13px; }
		.fl-more span { flex: 1 1 280px; }
		[dir="rtl"] .fl-flip { transform: scaleX(-1); }
		.rp-flowbar:empty { display: none; }
		.rp-flowbar { display: flex; align-items: center; gap: 10px; flex: 0 0 auto; padding: 6px 14px; border-block-end: 1px solid var(--border-strong); background: var(--st-new-bg); color: var(--st-new-fg); font-size: 13px; }
		.rp-flowbar .w { flex: 1; min-inline-size: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
		.rp-flowbar .rp-btn .rp-ic { inline-size: 15px; block-size: 15px; }
		@media (max-width: 900px) {
			.fl-chain { flex-direction: column; } .fl-box { min-inline-size: 0; flex: none; }
			.fl-arr { transform: rotate(90deg); }
		}
		.rp-phone .rp-flowbar .fl-prev, .rp-phone .rp-flowbar .lb { display: none; }
		.rp-phone .fl-row { padding-inline: 12px; gap: 10px; }
	`;
	document.head.appendChild(st);
}

// The flow. stage: [key, icon, title, what it is for, steps], step: [key, title, what it is for, where it opens]
// where: {s: screen, edit: 1 = the floor editor} {m: Masters key} {set: Settings section title} {r: report key} {p: Purchasing tab} {shift: 1}
// A step's key is its row in pipeline.get_pipeline, which says how far it is (no row = a plain link).
const STAGES = () => [
	["setup", "sliders", __("Setup"), __("Do this once. When every step is ticked, the restaurant is ready to take orders."), [
		["identity", __("Company details"), __("Name, address, VAT and CR numbers on every receipt"), { set: __("Outlet") }],
		["taxes", __("VAT on sales"), __("Run Saudi setup to add the 15% VAT"), { set: __("Saudi restaurant setup") }],
		["floors", __("Floors & tables"), __("Floor plans and seats"), { s: "floor", edit: 1 }],
		["stations", __("Kitchen stations"), __("Where dishes are cooked"), { m: "stations" }],
		["menu", __("Menu"), __("Categories and dishes, with their prices"), { s: "menu" }],
		["payments", __("Payment methods"), __("Cash, Mada, cards"), { m: "payments" }],
		["users", __("Staff and permissions"), __("A login and a role for each person"), { m: "users" }],
	]],
	["sell", "bag", __("Selling"), __("Every day, in this order. Stock, VAT and the sales invoice are posted for you when the bill is paid."), [
		["shift", __("Open shift"), __("Count the cash in the drawer"), { shift: 1 }],
		["open_orders", __("Take order"), __("Dine-in on the floor, takeaway at the counter"), { s: "floor" }],
		["kitchen", __("Kitchen ticket"), __("Goes to the right station by itself"), { s: "kitchen" }],
		["to_pay", __("Bill & payment"), __("Print the bill and collect the money"), { s: "floor" }],
		["dayend", __("Close the day"), __("Close the shift, check and close the day"), { s: "dayend" }],
	]],
	["buy", "package", __("Buying & stock"), __("When something runs short: ask for it, order it, receive it, match the invoice, then count."), [
		["requests", __("Material request"), __("Ask for what the kitchen needs"), { s: "requests" }],
		["purchasing", __("Purchase order"), __("Order it from a supplier"), { p: "orders" }],
		["receive", __("Receive goods"), __("Open the order and receive what came"), { p: "orders" }],
		["supinvoices", __("Supplier invoice"), __("Match invoice, order and delivery"), { m: "supinvoices" }],
		["stockcount", __("Stock count"), __("Count, compare, approve"), { s: "stockcount" }],
	]],
	["reports", "chart", __("Reports"), __("How the day and the month went."), [
		["r_sales", __("Sales summary"), __("By day, hour, order type and payment"), { r: "sales" }],
		["r_day", __("Day-end close"), __("Closed days and their open points"), { r: "day_close" }],
		["r_pnl", __("Profit & loss"), __("What is left after every cost"), { r: "pnl", admin: 1 }],
	]],
];

// sidebar screens inside the chains of the Masters groups (master_groups in rpos_ops.js): "@key" -> [title, what it is for, where]
const LINKS = () => ({
	"@dishes": [__("Dishes"), __("Items, prices, photos"), { s: "menu" }],
	"@floors": [__("Floors & tables"), __("Floor plans and seats"), { s: "floor", edit: 1 }],
	"@suppliers": [__("Suppliers"), __("Who you buy from"), { p: "suppliers" }],
	"@requests": [__("Material request"), __("Ask for what the kitchen needs"), { s: "requests" }],
	"@orders": [__("Purchase order"), __("Order it from a supplier"), { p: "orders" }],
	"@materials": [__("Raw materials"), __("Stock items and par levels"), { p: "stock" }],
	"@stockcount": [__("Stock count"), __("Count, compare, approve"), { s: "stockcount" }],
	"@dayend": [__("Day end"), __("Check, close and review days"), { s: "dayend" }],
});

window.RPOSFlow = {
	// the Masters groups as stages, so the same bar leads from one master to the next and through the sidebar screens
	// between them, e.g. Kitchen stations > Categories > Modifiers > Dishes
	master_stages() {
		const items = this.master_items();
		const links = LINKS();
		return this.master_groups().map(([key, ic, title, desc, chain]) => ({
			key: "m_" + key, icon: ic, title, desc, masters: 1,
			steps: chain.map((k) => {
				const x = items.find((i) => i[0] === k);
				if (x) return { key: k, title: x[2], desc: x[3], go: { m: k } };
				return links[k] ? { key: k, title: links[k][0], desc: links[k][1], go: links[k][2] } : null; // null: not for this user
			}).filter(Boolean),
		}));
	},
	flow_find(key) {
		return [...this.flow_stages(), ...this.master_stages()].find((s) => s.key === key);
	},
	// a master was opened from its menu: the bar now describes its group
	flow_master(key) {
		const st = this.master_stages().find((s) => s.steps.some((x) => x.key === key));
		this.flow_end();
		if (!st) return;
		this._flow = { stage: st.key, step: key };
		if (this.screen === "masters") this.render_flow_bar();
	},
	// the stages with only the steps this user may open: [{key, icon, title, desc, steps: [{key, title, desc, go}]}]
	flow_stages() {
		const masters = new Set(this.masters_nav().flatMap(([, items]) => items).map((x) => x[0]));
		const screens = new Map(window.RP_SCREENS().map((x) => [x[0], x[3]]));
		const may = (g) => (g.m ? masters.has(g.m) : g.set || g.admin ? this.is_admin() : g.s ? this.can(screens.get(g.s) || "manage") : true);
		return STAGES().map(([key, ic, title, desc, steps]) => ({
			key, icon: ic, title, desc,
			steps: steps.filter((s) => may(s[3])).map(([k, t, d, go]) => ({ key: k, title: t, desc: d, go })),
		})).filter((s) => s.steps.length);
	},
	async go_pipeline() {
		style_once();
		this._flow = null;
		this.order = null;
		this.cart = [];
		this.dirty = false;
		const $c = this.shell("pipeline", __("Workflow"), this.outlet_sub());
		$c.html(`<div class="rp-scroll rp-pad rp-flow" style="flex:1"><div class="rp-empty">${__("Loading...")}</div></div>`);
		$c.on("click", "[data-fo]", (e) => {
			const [stage, step] = e.currentTarget.dataset.fo.split("/");
			this.flow_open(stage, step);
		});
		$c.on("click", "[data-fsetup]", () => {
			this._fl_setup = !this._fl_setup;
			this.draw_pipeline();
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
		if (r.state === "attention") return r.late ? b("bad", __("{0} late", [r.n])) : b("warn", __("{0} waiting", [r.n]));
		if (r.state === "live") return r.n ? b("info", __("{0} now", [r.n])) : "";
		if (r.state === "todo") return b("warn", __("To do"));
		return b("ok", r.work ? __("All clear") : r.n ? `${icon("check")} ${r.n}` : __("Done"));
	},
	draw_pipeline() {
		const stages = this.flow_stages();
		const row = (s) => this._fl[s.key] || {};
		const open = (st, s) => `data-fo="${st.key}/${s.key}"`;
		const setup = stages.find((st) => st.key === "setup");
		const need = setup ? setup.steps.filter((s) => row(s).req) : [];
		const done = need.filter((s) => row(s).state === "done").length;
		const ready = done === need.length;
		// what to do now: the first missing setup step, else the shift, else work that is waiting
		const all = stages.flatMap((st) => st.steps.map((s) => ({ st, s, r: row(s) })));
		const next = all.find((x) => x.r.state === "todo") || all.find((x) => x.r.state === "attention");
		const head = (st, extra = "") => `<header><span class="ic">${icon(st.icon)}</span><div class="grow"><h3>${esc(st.title)}</h3><p>${esc(st.desc)}</p>${extra}</div>`;

		// Setup: a checklist while it is not finished; one line once it is (it can still be opened)
		const show = !ready || this._fl_setup;
		const setup_html = !setup ? "" : `<section class="rp-card fl-card ${show ? "" : "closed"}">
			${head(setup, ready ? "" : `<div class="fl-bar" role="progressbar" aria-valuemin="0" aria-valuemax="${need.length}" aria-valuenow="${done}"><i style="inline-size:${need.length ? (done / need.length) * 100 : 100}%"></i></div>`)}
				${ready ? `<span class="rp-badge ok">${icon("check")} ${__("Setup complete")}</span><button class="rp-btn sm" data-fsetup aria-expanded="${show}">${show ? __("Hide") : __("Show steps")}</button>`
					: `<span class="rp-badge warn">${__("Setup: {0} of {1} done", [done, need.length])}</span>`}</header>
			${show ? setup.steps.map((s, i) => {
				const state = row(s).state || "";
				return `<button class="fl-row ${state}" ${open(setup, s)}><span class="fl-no ${state}">${state === "done" ? icon("check") : i + 1}</span>
					<span class="x"><b>${esc(s.title)}</b><small>${esc(s.desc)}</small></span>${this.flow_badge(this._fl[s.key])}${icon("chevron", "fl-flip")}</button>`;
			}).join("") : ""}</section>`;

		// Cycles: the documents of one cycle side by side, each leading to the next
		const cycle = (st) => `<section class="rp-card fl-card">${head(st)}</header>
			<div class="fl-chain">${st.steps.map((s, i) => {
				const state = row(s).state || "";
				return `${i ? `<span class="fl-arr" aria-hidden="true">${icon("chevron", "fl-flip")}</span>` : ""}<button class="fl-box ${state}" ${open(st, s)}>
					<span class="fl-no ${state === "done" && !row(s).work ? "done" : state}">${i + 1}</span><b>${esc(s.title)}</b><small>${esc(s.desc)}</small>${this.flow_badge(this._fl[s.key])}</button>`;
			}).join("")}</div></section>`;
		const links = (st) => `<section class="rp-card fl-card">${head(st)}</header>
			<div class="fl-links">${st.steps.map((s) => `<button class="rp-btn" ${open(st, s)} title="${esc(s.desc)}">${icon(st.icon)} ${esc(s.title)}</button>`).join("")}</div></section>`;

		const now = next ? `<section class="rp-card fl-card"><header><span class="ic">${icon("flow")}</span><div class="grow"><h3>${__("Next")}: ${esc(next.s.title)}</h3><p>${esc(next.st.title)} · ${esc(next.s.desc)}</p></div>
			<button class="rp-btn primary big" ${open(next.st, next.s)}>${__("Do this now")} ${icon("chevron", "fl-flip")}</button></header></section>` : "";
		this.$root.find(".rp-flow").html(`${now}${setup_html}
			${stages.filter((st) => st.key !== "setup").map((st) => (st.key === "reports" ? links(st) : cycle(st))).join("")}
			<div class="fl-more"><span>${__("Looking for something else? Every screen can be found by its name.")}</span>
				<button class="rp-btn sm" data-a="quick_search">${icon("search")} ${__("Quick search")}</button></div>`);
	},

	// ================================================================== opening a step, and the bar that leads on from it
	async flow_open(stage_key, step_key) {
		const stage = this.flow_find(stage_key);
		const step = stage && stage.steps.find((s) => s.key === step_key);
		if (!step) return;
		const go = step.go;
		if (this.screen === "order" && this.dirty && (this.cart.length || this.order.name)) await this.save(false);
		if (go.shift) {
			// a dialog, not a screen: it opens over the workflow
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
		if (go.edit) {
			await this.go_tables();
			return this.a_edit_layout();
		}
		return this.a_nav({ s: go.s, flow: 1 });
	},
	// shell() calls this on every screen; the bar stays empty unless the screen was opened from the workflow.
	// Previous / Next stay inside the same cycle, as in ERPNext (an order leads to its bill, not to a report).
	render_flow_bar() {
		const $b = this.$root.find(".rp-flowbar");
		if (!$b.length || !this._flow) return;
		style_once(); // Masters draws the bar without the Workflow screen having been opened
		const st = this.flow_find(this._flow.stage);
		const i = st ? st.steps.findIndex((x) => x.key === this._flow.step) : -1;
		if (i < 0) return;
		const s = st.steps[i];
		const to = (x) => `data-a="flow_step" data-f="${st.key}" data-k="${x.key}" title="${esc(x.title)}"`;
		const prev = st.steps[i - 1];
		const next = st.steps[i + 1];
		const home = st.masters ? __("Masters") : __("Workflow");
		$b.html(`${st.masters && this.screen === "masters" ? "" : `<button class="rp-btn sm" data-a="flow_back" title="${home}">${icon("back", "fl-flip")} <span class="lb">${home}</span></button>`}
			<span class="w">${esc(st.title)} · ${i + 1}/${st.steps.length} · <b>${esc(s.title)}</b></span>
			${prev ? `<button class="rp-btn sm fl-prev" ${to(prev)}>${__("Previous")}</button>` : ""}
			${next ? `<button class="rp-btn sm" ${to(next)}><span>${__("Next")}<span class="lb">: ${esc(next.title)}</span></span> ${icon("chevron", "fl-flip")}</button>` : ""}`);
	},
	a_flow_step(d) {
		this.flow_open(d.f, d.k);
	},
	a_flow_back() {
		const st = this._flow && this.flow_find(this._flow.stage);
		this.a_nav({ s: st && st.masters ? "masters" : "pipeline" });
	},
	// the user went somewhere else on the same screen (another master, another report): the bar no longer describes it
	flow_end() {
		this._flow = null;
		this.$root.find(".rp-flowbar").empty();
	},
};
})();
