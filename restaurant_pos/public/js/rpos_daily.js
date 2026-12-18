// Restaurant POS portal: daily operations. Live orders, deliveries, item on/off, order register, cash book,
// due payments, day end, stock count and purchase suggestions. Mixed into the RPOS class (see page/rpos/rpos.js).
// Server side: restaurant_pos/operations.py and restaurant_pos/stock_ops.py.
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
const O = "operations.";
const S = "stock_ops.";
const STATUS = { Open: "warn", "On Hold": "", Billed: "info", Paid: "ok", Cancelled: "bad" };

// styles of these screens only; logical properties so Arabic (RTL) mirrors correctly
function style_once() {
	if (document.getElementById("rp-daily-css")) return;
	const st = document.createElement("style");
	st.id = "rp-daily-css";
	st.textContent = `
		.rp-live { display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); gap: 14px; align-items: start; }
		.rp-lcard { display: flex; flex-direction: column; border-radius: var(--radius-md); background: var(--surface); border: 1px solid var(--border-strong); border-block-start: 4px solid var(--st-new-dot); overflow: hidden; }
		.rp-lcard.Preparing { border-block-start-color: var(--st-cook-dot); } .rp-lcard.Ready { border-block-start-color: var(--st-ready-dot); }
		.rp-lcard.Served { border-block-start-color: var(--st-served-dot); } .rp-lcard.late { border-block-start-color: var(--st-late-dot); background: var(--st-late-bg); }
		.rp-lcard header, .rp-lcard footer { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 10px 14px; }
		.rp-lcard header b { font-size: 16px; } .rp-lcard header small { display: block; color: var(--text-3); }
		.rp-lcard ul { list-style: none; margin: 0; padding: 4px 14px 10px; max-block-size: 190px; overflow: auto; }
		.rp-lcard li { display: flex; gap: 8px; padding: 3px 0; } .rp-lcard li b { min-inline-size: 30px; } .rp-lcard li.done { color: var(--text-3); text-decoration: line-through; }
		.rp-lcard footer { border-block-start: 1px solid var(--border); flex-wrap: wrap; } .rp-lcard footer .acts { display: flex; gap: 6px; }
		.rp-filters { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 10px; margin-block-end: 14px; } .rp-filters .rp-field { margin: 0; }
		.rp-filters select.rp-input { min-inline-size: 140px; inline-size: auto; }
		.rp-cashrow { display: grid; grid-template-columns: 1.3fr 110px 1.4fr 1.2fr 1fr 36px; gap: 8px; margin-block-end: 8px; align-items: center; }
		.rp-pager { display: flex; align-items: center; justify-content: flex-end; gap: 10px; padding: 10px 14px; }
		.rp-chk { display: flex; align-items: center; gap: 12px; padding: 12px 16px; border-block-end: 1px solid var(--rule-faint); }
		.rp-chk .grow { flex: 1; } .rp-chk .dot { inline-size: 10px; block-size: 10px; border-radius: 50%; background: var(--st-ready-dot); }
		.rp-chk .dot.warn { background: var(--st-cook-dot); } .rp-chk .dot.block { background: var(--st-late-dot); }
		.rp-cols2 { display: grid; grid-template-columns: minmax(0, 3fr) minmax(0, 2fr); gap: 16px; align-items: start; }
		.rp-cal { display: grid; grid-template-columns: repeat(auto-fill, minmax(34px, 1fr)); gap: 6px; }
		.rp-cal span { text-align: center; padding: 6px 0; border-radius: var(--radius-xs); background: var(--surface-cream); color: var(--text-3); font-size: 12px; font-weight: 600; }
		.rp-cal .Posted { background: var(--st-ready-bg); color: var(--st-ready-fg); } .rp-cal .Pending { background: var(--st-cook-bg); color: var(--st-cook-fg); }
		.rp-cal .miss { background: var(--st-late-bg); color: var(--st-late-fg); } .rp-cal .now { outline: 2px solid var(--action); }
		.rp-switch { display: grid; grid-template-columns: 210px minmax(0, 1fr); gap: 16px; align-items: start; }
		.rp-switch aside button { display: block; inline-size: 100%; text-align: start; padding: 10px 14px; border: 0; background: transparent; border-radius: var(--radius-sm); color: var(--text-2); }
		.rp-switch aside button.on { background: var(--surface-red-soft); color: var(--text-red); font-weight: 600; }
		.rp-leak { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 16px; margin-block: 16px; }
		@media (max-width: 900px) { .rp-cols2, .rp-switch { grid-template-columns: 1fr; } .rp-cashrow { grid-template-columns: 1fr 1fr; }
			.rp-switch aside { display: flex; overflow-x: auto; } .rp-switch aside button { inline-size: auto; white-space: nowrap; }
			.k-rows th:nth-child(2), .k-rows td:nth-child(2) { display: none; } .k-rows td, .k-rows th { padding-inline: 8px; } .k-rows input { inline-size: 84px; } }
	`;
	document.head.appendChild(st);
}
const card = (title, body, acts = "") => `<div class="rp-card"><div class="rp-card-h"><h3>${title}</h3>${acts ? `<div class="acts">${acts}</div>` : ""}</div>${body}</div>`;
const empty = (ic, text) => `<div class="rp-empty">${icon(ic)}${text}</div>`;
const opts = (list, cur) => list.map(([v, l]) => `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(l)}</option>`).join("");
const table = (heads, rows) => `<div style="overflow-x:auto"><table class="rp-tbl"><thead><tr>${heads.map((h) => (Array.isArray(h) ? `<th class="r">${h[0]}</th>` : `<th>${h}</th>`)).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table></div>`;

window.RPOSDaily = {
	// one shell for these screens: title, buttons, a padded scrolling body
	daily_shell(screen, title, acts = "") {
		style_once();
		this.order = null;
		this.cart = [];
		this.dirty = false;
		const $c = this.shell(screen, title, this.outlet_sub(), acts);
		$c.html(`<div class="rp-scroll rp-pad rp-daily" style="flex:1"><div class="rp-empty">${__("Loading...")}</div></div>`);
		return $c.find(".rp-daily");
	},
	on_daily_event(d) {
		const load = { live: () => this.load_live(), deliveries: () => this.load_deliveries() }[this.screen];
		if (load && ["kot", "order", "tables", "delivery", "online_order"].includes(d.event)) {
			clearTimeout(this._dly);
			this._dly = setTimeout(load, 400);
		}
		return ["cash", "delivery"].includes(d.event);
	},
	// run a save once: a key held on the button must not post the money twice
	async once(e, fn) {
		const $b = $(e.currentTarget);
		if ($b.prop("disabled")) return;
		$b.prop("disabled", true);
		try {
			await fn();
		} finally {
			$b.prop("disabled", false);
		}
	},
	mins_since(v) {
		return Math.max(0, Math.floor((this.now() - this.srv_ms(v)) / 60000));
	},

	// "12 min", "3 h", "5 days"
	age(mins) {
		return mins < 120 ? `${mins} ${__("min")}` : mins < 2880 ? `${Math.floor(mins / 60)} ${__("h")}` : __("{0} days", [Math.floor(mins / 1440)]);
	},

	// ================================================================== tools hub
	// the tools page: every operation as a tile, grouped like a POS back office, with the pages used last on the side
	go_hub() {
		const $b = this.daily_shell("hub", __("All tools"));
		const T = (s, ic, t, d, p, k) => ({ s, ic, t, d, p, k });
		const groups = [
			[__("Orders & billing"), [
				T("pos", "bag", __("New order"), __("Billing screen for takeaway"), "order"),
				T("live", "flame", __("Live orders"), __("What is open and how far it is"), "order"),
				T("orders", "list", __("All orders"), __("Search and export every order"), "pay"),
				T("online", "truck", __("Online orders"), __("Accept or reject aggregator orders"), "order"),
				T("kitchen", "monitor", __("KOT"), __("Kitchen tickets and their status"), "kitchen"),
				T("floor", "layout", __("Floors & tables"), __("Seat, move and merge"), "order"),
				T("reservations", "clock", __("Reservations"), __("Bookings and arrivals"), "order"),
				T("deliveries", "truck", __("Deliveries"), __("Riders and drop-offs"), "order"),
				T("bills", "receipt", __("Bills"), __("Reprint, modify and refund"), "pay"),
			]],
			[__("Payments & finance"), [
				T("dues", "user", __("Due payment settlement"), __("Collect bills on account"), "pay"),
				T("cashbook", "package", __("Expenses & withdrawals"), __("Cash book, top-ups, payouts"), "pay"),
				T("dayend", "lock", __("Day end"), __("Check, close and review days"), "manage"),
				T("masters", "card", __("Payment methods"), __("Cash, Mada, cards, wallets"), "manage", "payments"),
				T("masters", "check", __("Card payments"), __("Terminal batch, payment links"), "manage", "cardpay"),
				T("reports", "chart", __("Profit & loss"), __("Sales, costs and margin"), "admin", "pnl"),
			]],
			[__("Menu & inventory"), [
				T("menu", "book", __("Menu"), __("Dishes, recipes and prices"), "manage"),
				T("itemswitch", "slash", __("Item on / off"), __("Pause dishes for a few hours"), "kitchen"),
				T("invhome", "package", __("Inventory dashboard"), __("Closing, low stock, what to buy"), "manage"),
				T("stockcount", "layers", __("Available stock"), __("Count, compare, approve"), "manage"),
				T("reorder", "refresh", __("Smart purchase orders"), __("Suggestions from real usage"), "manage"),
				T("purchasing", "bag", __("Purchases"), __("Orders and receiving"), "manage"),
				T("requests", "clipboard", __("Requests"), __("Material requests"), "manage"),
				T("purchasing", "truck", __("Suppliers"), __("Who you buy from"), "manage", "suppliers"),
				T("masters", "send", __("Quotations"), __("Ask suppliers, compare, order"), "manage", "quotes"),
				T("masters", "receipt", __("Supplier invoices"), __("Match invoice, order and delivery"), "manage", "supinvoices"),
				T("reports", "percent", __("Recipe costing"), __("Cost and margin of each dish"), "admin", "recipe_cost"),
			]],
			[__("Customers & marketing"), [
				T("customers", "user", __("Customers & loyalty"), __("Profiles, history, points"), "manage"),
				T("coupons", "gift", __("Coupons & vouchers"), __("Codes guests give at payment"), "manage"),
				T("campaigns", "send", __("Campaigns"), __("Birthday, anniversary, win-back offers"), "manage"),
				T("feedback", "star", __("Feedback & complaints"), __("Ratings and complaints to resolve"), "manage"),
			]],
			[__("Staff & equipment"), [
				T("tasks", "check", __("Checklists"), __("Opening and closing checklists"), "any", "checklists"),
				T("tasks", "clock", __("Time clock"), __("Clock in and out"), "any", "clock"),
				T("masters", "clock", __("Roster"), __("Who works when"), "manage", "roster"),
				T("masters", "user", __("Attendance"), __("Hours worked, late and absent"), "manage", "attendance"),
				T("masters", "package", __("Equipment"), __("Assets and their maintenance"), "manage", "equipment"),
			]],
			[__("Reports & management"), [
				T("home", "home", __("Dashboard"), __("Sales, items, leakage, today"), "manage"),
				T("reportlist", "chart", __("All reports"), __("Sales, stock, tax and audit"), "manage"),
				T("masters", "users", __("Users & staff"), __("Admin, Manager, Staff"), "manage", "users"),
				T("settings", "sliders", __("Settings"), __("Outlet, printing, taxes"), "admin", "outlet"),
			]],
		];
		const all = groups.flatMap(([, l]) => l);
		const tile = (x) => `<button data-a="nav" data-s="${x.s}" ${x.k ? `data-k="${x.k}"` : ""}><span class="ic">${icon(x.ic)}</span><span><b>${x.t}</b><small>${x.d}</small></span></button>`;
		const recent = this.nav_pref("rpos_navrecent", []).map((id) => all.find((x) => (x.k ? `${x.s}:${x.k}` : x.s) === id)).filter((x) => x && this.nav_ok(x)).slice(0, 6);
		$b.html(`<div class="rp-hubwrap"><div class="rp-hub">${groups.map(([g, list]) => {
			const vis = list.filter((x) => this.nav_ok(x));
			return vis.length ? `<section><h3>${g}</h3><div class="rp-hubrow">${vis.map(tile).join("")}</div></section>` : "";
		}).join("")}</div>
		<aside class="rp-hubrecent"><h3>${icon("clock")} ${__("Recently used")}</h3>
			${recent.length ? recent.map((x) => `<button class="rp-list-row" data-a="nav" data-s="${x.s}" ${x.k ? `data-k="${x.k}"` : ""}>${icon(x.ic)}<span class="grow"><b>${x.t}</b></span>${icon("chevron")}</button>`).join("")
				: `<p class="rp-muted">${__("Pages you open show up here.")}</p>`}</aside></div>`);
	},

	// ================================================================== reports catalogue
	// Every report as a card. Each category is its own sidebar entry ("reportlist:<group>", "fav" for the starred ones,
	// "erp" for ERPNext's standard reports, none for all of them): the page has no category list of its own.
	async go_reportlist(cat) {
		this._rl = this._rl || { cat: "", q: "" };
		if (cat !== undefined) {
			// a sidebar entry: that category, a fresh search
			this._rl.cat = cat || "";
			this._rl.q = "";
		}
		const $b = this.daily_shell("reportlist", __("Reports"));
		let res = await this.call("reports.report_list", { all_erp: this._rp_all_erp || 0 }, false);
		if (this.screen !== "reportlist") return;
		let list = (res && res.reports) || [];
		const fav = () => this.nav_pref("rpos_rfav", []);
		const erp = (r) => r.source === "erpnext" || String(r.group).startsWith("erp_");
		let groups = [];
		const regroup = () => {
			groups = [];
			list.forEach((r) => groups.some((g) => g.key === r.group) || groups.push({ key: r.group, title: r.group_title }));
		};
		regroup();
		const c = this._rl.cat;
		const title = c === "fav" ? __("Favourite reports") : c === "erp" ? __("ERPNext reports") : (groups.find((g) => g.key === c) || {}).title || __("All reports");
		this.$root.find(".rp-head h1").text(title);
		this.render_side();
		const card = (r, f) => `<div class="rp-rlcard" data-open="${esc(r.key)}" tabindex="0" role="button">
			<div class="h"><b>${esc(r.title)}</b>${r.is_new ? `<span class="rp-ntag">${__("New")}</span>` : ""}
				<button class="star ${f.includes(r.key) ? "on" : ""}" data-star="${esc(r.key)}" title="${__("Favourite")}" aria-pressed="${f.includes(r.key)}">${icon("star")}</button></div>
			<p>${esc(r.desc || r.hint || "")}</p><small>${esc(r.group_title)}${erp(r) ? " · ERPNext" : ""}</small></div>`;
		const draw = () => {
			const f = fav();
			const q = this._rl.q.toLowerCase().trim();
			let html;
			if (q) {
				// a search looks through every report, whatever category is open
				const rows = list.filter((r) => `${r.title} ${r.desc || ""} ${r.group_title}`.toLowerCase().includes(q));
				html = rows.length ? `<div class="rp-rlgrid">${rows.map((r) => card(r, f)).join("")}</div>` : empty("search", __("No report matches"));
			} else if (c === "fav") {
				const rows = f.map((k) => list.find((r) => r.key === k)).filter(Boolean);
				html = rows.length ? `<div class="rp-rlgrid">${rows.map((r) => card(r, f)).join("")}</div>` : empty("star", __("Star a report to keep it here"));
			} else {
				const shown = groups.filter((g) => (c === "erp" ? list.some((r) => r.group === g.key && erp(r)) : !c || g.key === c));
				html = shown.map((g) => `${shown.length > 1 ? `<h3 class="rp-rlsec">${esc(g.title)}</h3>` : ""}<div class="rp-rlgrid">${list.filter((r) => r.group === g.key).map((r) => card(r, f)).join("")}</div>`).join("")
					|| empty("chart", __("No report matches"));
			}
			$b.find(".rp-rlbody").html(html);
		};
		// ERPNext's own reports are checked a few at a time on the server: say how far it got, and let the user see all of them
		const scan_html = (s) => (!s || !s.total || (c && c !== "erp") ? ""
			: s.pending ? `<span class="rp-spin"></span>${__("Checking standard reports... {0} of {1}", [s.total - s.pending, s.total])}`
			: s.all ? `${__("Showing all {0} standard reports.", [s.total])} <button class="rp-btn sm ghost" data-allerp="0">${__("Only those with data")}</button>`
			: `${__("{0} of {1} standard reports have data here.", [s.shown, s.total])} <button class="rp-btn sm ghost" data-allerp="1">${__("Show all")}</button> <button class="rp-btn sm ghost" data-rescan>${__("Check again")}</button>`);
		const scan = scan_html(res && res.scan);
		$b.html(`<div class="rp-rlist"><section>
			<div class="rp-toolbar"><label class="rp-searchbox">${icon("search")}<input class="rp-input rl-q" type="search" placeholder="${__("Search reports")}" value="${esc(this._rl.q)}"></label>
				<span class="grow"></span><span class="rp-muted rp-rlscan">${scan}</span></div>
			<div class="rp-rlbody"></div></section></div>`);
		draw();
		// while the scan runs, ask again and redraw only the cards and the progress line (not the page, the search box keeps focus)
		const poll = () => {
			clearTimeout(this._rl_scan_t);
			const s = res && res.scan;
			if (!s || !s.pending || (c && c !== "erp")) return;
			this._rl_scan_t = setTimeout(async () => {
				if (this.screen !== "reportlist" || this._rl.cat !== c) return;
				const r = await this.call("reports.report_list", { all_erp: this._rp_all_erp || 0 }, false).catch(() => null);
				if (!r || this.screen !== "reportlist" || this._rl.cat !== c || !$b.closest("body").length) return;
				res = r;
				list = r.reports || [];
				regroup();
				$b.find(".rp-rlscan").html(scan_html(r.scan));
				draw();
				poll();
			}, 1500);
		};
		poll();
		$b.on("input", ".rl-q", (e) => ((this._rl.q = e.target.value), draw()));
		$b.on("click", "[data-allerp]", (e) => {
			this._rp_all_erp = Number(e.currentTarget.dataset.allerp);
			this.go_reportlist();
		});
		$b.on("click", "[data-rescan]", async () => {
			await this.call("erpnext_reports.rescan", {}, false);
			this.go_reportlist();
		});
		$b.on("click", "[data-star]", (e) => {
			e.stopPropagation();
			const k = e.currentTarget.dataset.star;
			const f = fav();
			this.nav_save("rpos_rfav", f.includes(k) ? f.filter((x) => x !== k) : [k, ...f]);
			draw();
		});
		$b.on("click keydown", "[data-open]", (e) => {
			if (e.type === "keydown" && (e.key !== "Enter" || e.target !== e.currentTarget)) return;
			if ($(e.target).closest("[data-star]").length) return;
			this.a_nav({ s: "reports", k: e.currentTarget.dataset.open, from: this._rl.cat });
		});
	},

	// ================================================================== live orders
	async go_live() {
		this.live_type = this.live_type || "";
		const $b = this.daily_shell("live", __("Live orders"));
		$b.html(`<div class="rp-toolbar"><span class="lv-seg"></span><span class="grow"></span><span class="rp-muted lv-n"></span></div><div class="rp-live"></div>`);
		$b.on("click", "[data-lt]", (e) => {
			this.live_type = e.currentTarget.dataset.lt;
			this.draw_live();
		});
		$b.on("click", "[data-open]", (e) => this.load_order(e.currentTarget.dataset.open));
		$b.on("click", "[data-mv]", async (e) => {
			const d = e.currentTarget.dataset;
			await this.call(O + "move_order", { order: d.mv, status: d.st });
			this.load_live();
		});
		this._tint = setInterval(() => this.screen === "live" && this.load_live(), 30000);
		await this.load_live();
	},
	async load_live() {
		const r = await this.call(O + "live_orders", {}, false);
		if (this.screen !== "live") return;
		this.live = r;
		this.draw_live();
	},
	draw_live() {
		const all = this.live.rows;
		const n = (t) => all.filter((r) => !t || r.order_type === t).length;
		const rows = all.filter((r) => !this.live_type || r.order_type === this.live_type);
		const $b = this.$root.find(".rp-daily");
		$b.find(".lv-seg").html(this.seg_html([["", `${__("All")} (${n("")})`], ["Dine-in", `${__("Dine-in")} (${n("Dine-in")})`], ["Takeaway", `${__("Takeaway")} (${n("Takeaway")})`], ["Delivery", `${__("Delivery")} (${n("Delivery")})`]], this.live_type, "data-lt"));
		$b.find(".lv-n").text(__("{0} ready to serve", [all.filter((r) => r.stage === "Ready").length]));
		$b.find(".rp-live").html(rows.map((r) => {
			const mins = this.mins_since(r.creation);
			const late = mins >= this.live.delay && ["Queued", "Preparing"].includes(r.stage);
			const tone = { Ready: "ok", Preparing: "warn", Queued: "info", Served: "" }[r.stage] || "";
			const paid = r.status === "Paid" || r.external_paid;
			return `<article class="rp-lcard ${r.stage} ${late ? "late" : ""}"><header><div><b>${esc(r.table_name || r.channel_name || __(r.order_type))}</b>
				<small>${esc(r.channel_display_id ? `#${r.channel_display_id}` : r.name)}${r.waiter_name ? ` · ${esc(r.waiter_name)}` : ""}</small></div>
				<div style="text-align:end"><span class="rp-badge ${tone}">${__(r.stage)}</span><small>${this.age(mins)}</small></div></header>
				<ul>${r.items.map((i) => `<li class="${i.kot_status === "Served" ? "done" : ""}"><b>${format_number(i.qty, null, 0)}x</b><span>${esc(i.item_name)}${i.variant ? ` (${esc(i.variant)})` : ""}</span></li>`).join("")}</ul>
				<footer><span><b>${this.fmt(r.net_total)}</b> <span class="rp-badge ${paid ? "ok" : "warn"}">${paid ? __("Paid") : r.status === "On Hold" ? __("On hold") : __("Unpaid")}</span></span>
				<span class="acts">${r.status !== "Paid" ? `<button class="rp-btn sm" data-open="${esc(r.name)}">${__("Open")}</button>` : ""}
				${this.can("kitchen") && ["Queued", "Preparing"].includes(r.stage) ? `<button class="rp-btn sm primary" data-mv="${esc(r.name)}" data-st="Ready">${__("Food ready")}</button>` : ""}
				${r.stage === "Ready" && r.order_type !== "Delivery" ? `<button class="rp-btn sm green" data-mv="${esc(r.name)}" data-st="Served">${r.order_type === "Dine-in" ? __("Served") : __("Handed over")}</button>` : ""}
				${r.stage === "Ready" && r.order_type === "Delivery" ? `<button class="rp-btn sm green" data-a="nav" data-s="deliveries">${__("Send out")}</button>` : ""}</span></footer></article>`;
		}).join("") || `<div style="grid-column:1/-1">${empty("check", __("No live orders right now."))}</div>`);
	},

	// ================================================================== deliveries
	async go_deliveries() {
		const $b = this.daily_shell("deliveries", __("Deliveries"));
		$b.on("click", "[data-as]", (e) => this.assign_rider_modal(e.currentTarget.dataset.as));
		$b.on("click", "[data-job]", async (e) => {
			const { job, st } = e.currentTarget.dataset;
			if (st === "Delivered" && this.dlv.proof !== "None") return this.dlv_proof(job); // rpos_dlv.js: code or photo
			let note = null;
			if (st === "Failed") note = await this.ask_reason(__("Why did the delivery fail?"), [__("Customer not reachable"), __("Wrong address"), __("Customer refused"), __("Rider could not continue")]);
			if (st === "Failed" && !note) return;
			if (st === "Delivered") note = await this.text_prompt(__("Who received it? (optional)"), __("Name at the door"), true);
			if (st === "Delivered" && note == null) return;
			await this.call(O + "move_delivery", { job, status: st, note });
			this.load_deliveries();
		});
		$b.on("click", "[data-open]", (e) => this.load_order(e.currentTarget.dataset.open));
		$b.on("click", "[data-link]", (e) => this.dlv_share(e.currentTarget.dataset.link));
		$b.on("click", "[data-handin]", (e) => this.once(e, async () => {
			const h = await this.call("delivery.hand_in_cash", { rider: e.currentTarget.dataset.handin });
			this.toast(__("{0} handed in for {1} deliveries", [this.fmt(h.total), h.count]));
			this.load_deliveries();
		}));
		this._tint = setInterval(() => this.screen === "deliveries" && this.load_deliveries(), 45000);
		await this.load_deliveries();
	},
	async load_deliveries() {
		const r = await this.call(O + "deliveries", {}, false);
		if (this.screen !== "deliveries") return;
		this.dlv = r;
		const riders = Object.fromEntries(r.riders.map((x) => [x.name, x]));
		const pay = this.can("pay");
		const tone = { Assigned: "info", "Out for Delivery": "warn", Delivered: "ok", Failed: "bad" };
		const count = (f) => r.rows.filter(f).length;
		const link = (x) => `<button class="rp-btn sm" style="vertical-align:middle" data-link="${esc(x.name)}" title="${__("Rider link")}">${icon("link")}</button> `;
		const owing = r.riders.filter((x) => x.cash_to_hand_in > 0);
		const late = (x) => ["Assigned", "Out for Delivery"].includes(x.job_status) && x.promised_at && this.srv_ms(x.promised_at) < this.now();
		this.$root.find(".rp-daily").html(`<div class="rp-kpis">
			${[[__("Waiting for a rider"), count((x) => !x.job)], [__("Assigned"), count((x) => x.job_status === "Assigned")], [__("On the road"), count((x) => x.job_status === "Out for Delivery")], [__("Delivered"), count((x) => x.job_status === "Delivered")]].map(([l, v]) => `<div class="rp-kpi"><small>${l}</small><b>${v}</b></div>`).join("")}</div>
			${card(__("Delivery orders"), r.rows.length ? table([__("Order"), __("Customer"), __("Kitchen"), __("Rider"), __("Status"), [__("To collect")], ""], r.rows.map((x) => {
				const rd = riders[x.rider] || {};
				const at = x.completed_on || x.dispatched_on || x.assigned_on;
				const acts = !pay ? "" : x.job_status === "Assigned" ? `${link(x)}<button class="rp-btn sm" data-as="${esc(x.name)}">${__("Change")}</button> <button class="rp-btn sm primary" data-job="${esc(x.job)}" data-st="Out for Delivery">${__("Send out")}</button>`
					: x.job_status === "Out for Delivery" ? `${link(x)}<button class="rp-btn sm" data-job="${esc(x.job)}" data-st="Failed">${__("Failed")}</button> <button class="rp-btn sm green" data-job="${esc(x.job)}" data-st="Delivered">${__("Delivered")}</button>`
					: x.job_status === "Delivered" ? "" : `<button class="rp-btn sm primary" data-as="${esc(x.name)}">${x.job ? __("Try again") : __("Assign rider")}</button>`;
				return `<tr><td><b>${esc(x.channel_name ? `${x.channel_name} #${x.channel_display_id || ""}` : x.name)}</b><div class="rp-muted">${this.age(this.mins_since(x.creation))}</div></td>
					<td>${esc(x.customer || "")}<div class="rp-muted">${esc([x.mobile_no, (x.delivery_address || "").replace(/\n/g, ", "), x.zone_name].filter(Boolean).join(" · "))}</div></td>
					<td><span class="rp-badge ${x.stage === "Ready" ? "ok" : x.stage === "Preparing" ? "warn" : ""}">${__(x.stage)}</span></td>
					<td>${esc(rd.rider_name || "-")}<div class="rp-muted">${esc(rd.phone || "")}</div></td>
					<td>${x.job_status ? `<span class="rp-badge ${tone[x.job_status]}">${__(x.job_status)}</span><div class="rp-muted">${esc(this.d_time(at))} ${esc(x.received_by || x.fail_reason || "")}</div>${late(x) ? `<span class="rp-badge bad">${__("Late, due {0}", [this.d_time(x.promised_at)])}</span>` : ""}` : `<span class="rp-badge">${__("No rider")}</span>`}</td>
					<td class="r">${x.external_paid || x.status === "Paid" ? `<span class="rp-badge ok">${__("Paid")}</span>` : this.fmt(x.to_collect)}</td>
					<td class="r">${x.status !== "Paid" ? `<button class="rp-btn sm" data-open="${esc(x.name)}">${__("Open")}</button> ` : ""}${acts}</td></tr>`;
			})) : empty("truck", __("No delivery orders in the last day.")), this.can("manage") ? `<button class="rp-btn sm" data-a="riders">${icon("users")} ${__("Riders")}</button>` : "")}
			${owing.length ? `<div style="height:16px"></div>${card(__("Cash with riders"), table([__("Rider"), [__("To hand in")], ""], owing.map((x) => `<tr><td><b>${esc(x.rider_name)}</b></td><td class="r">${this.fmt(x.cash_to_hand_in)}</td>
				<td class="r">${pay ? `<button class="rp-btn sm primary" data-handin="${esc(x.name)}">${__("Cash handed in")}</button>` : ""}</td></tr>`)))}` : ""}`);
	},
	assign_rider_modal(order) {
		const list = this.dlv.riders.filter((r) => !r.disabled && r.on_shift !== 0);
		const m = this.modal({ title: __("Choose a rider"), body: list.map((r) => `<button class="rp-list-row" data-r="${esc(r.name)}">${icon("user")}<span class="grow"><b>${esc(r.rider_name)}</b> <small>${esc([r.partner, r.phone, r.vehicle_no].filter(Boolean).join(" · "))}</small></span>
			<span class="rp-badge ${r.active ? "warn" : "ok"}">${r.active ? __("{0} active", [r.active]) : __("Free")}</span></button>`).join("") || empty("users", __("No rider on shift. A manager can add riders, or put them on shift, under Riders.")) });
		m.$.on("click", "[data-r]", async (e) => {
			await this.call(O + "assign_rider", { order, rider: e.currentTarget.dataset.r });
			m.close(true);
			this.toast(__("Rider assigned"));
			this.load_deliveries();
		});
	},
	async a_riders() {
		const r = await this.call(O + "deliveries", {}, false);
		const m = this.modal({ title: __("Riders"), wide: true, body: `${r.riders.map((x) => `<button class="rp-list-row" data-r="${esc(x.name)}">${icon("user")}<span class="grow"><b>${esc(x.rider_name)}</b> <small>${esc([x.partner, x.phone, x.vehicle_no].filter(Boolean).join(" · "))}</small></span>
				<span class="rp-badge ${x.disabled ? "" : x.on_shift === 0 ? "warn" : "ok"}">${x.disabled ? __("Off") : x.on_shift === 0 ? __("Off shift") : __("Active")}</span></button>`).join("") || empty("users", __("No riders yet"))}`,
			footer: `<button class="rp-btn primary" data-r="">${icon("plus")} ${__("Add rider")}</button>` });
		m.$.on("click", "[data-r]", (e) => {
			const x = r.riders.find((y) => y.name === e.currentTarget.dataset.r) || {};
			m.close(true);
			const f = this.modal({ title: x.name ? __("Edit rider") : __("Add rider"), body: `<div class="rp-field"><label>${__("Name")}</label><input class="f-n" value="${esc(x.rider_name || "")}"></div>
				<div class="rp-grid2"><div class="rp-field"><label>${__("Mobile")}</label><input class="f-p" inputmode="tel" value="${esc(x.phone || "")}"></div><div class="rp-field"><label>${__("Vehicle number")}</label><input class="f-v" value="${esc(x.vehicle_no || "")}"></div></div>
				<div class="rp-grid2"><div class="rp-field"><label>${__("Type")}</label><select class="f-t">${opts([["In-house", __("In-house")], ["Delivery partner", __("Delivery partner")]], x.rider_type || "In-house")}</select></div>
				<div class="rp-field"><label>${__("Partner company")}</label><input class="f-pt" value="${esc(x.partner || "")}"></div></div>
				<label class="rp-check"><input type="checkbox" class="f-sh" ${x.on_shift === 0 ? "" : "checked"}> ${__("On shift")}</label>
				<label class="rp-check"><input type="checkbox" class="f-on" ${x.disabled ? "" : "checked"}> ${__("Active")}</label>`, footer: `<button class="rp-btn primary" data-ok>${__("Save")}</button>` });
			f.$.on("click", "[data-ok]", async () => {
				await this.call(O + "save_rider", { name: x.name, rider_name: f.$.find(".f-n").val(), phone: f.$.find(".f-p").val(), vehicle_no: f.$.find(".f-v").val(), disabled: f.$.find(".f-on").is(":checked") ? 0 : 1,
					rider_type: f.$.find(".f-t").val(), partner: f.$.find(".f-pt").val(), on_shift: f.$.find(".f-sh").is(":checked") ? 1 : 0 });
				f.close(true);
				if (this.screen === "deliveries") this.load_deliveries();
				this.a_riders();
			});
		});
	},

	// ================================================================== item on / off
	async go_itemswitch() {
		const $b = this.daily_shell("itemswitch", __("Item on / off"));
		this.sw = { scope: "All", cat: "", q: "", pick: new Set() };
		$b.on("click", "[data-sc]", (e) => {
			this.sw.scope = e.currentTarget.dataset.sc;
			this.sw.pick.clear();
			this.draw_switch();
		});
		$b.on("click", "[data-cat]", (e) => {
			this.sw.cat = e.currentTarget.dataset.cat;
			this.draw_switch();
		});
		$b.on("input", ".sw-q", (e) => {
			this.sw.q = e.target.value;
			this.draw_switch_rows();
		});
		$b.on("change", "[data-pick]", (e) => {
			this.sw.pick[e.target.checked ? "add" : "delete"](e.target.dataset.pick);
			this.draw_switch_acts();
		});
		$b.on("change", ".sw-all", (e) => {
			this.switch_rows().forEach((i) => this.sw.pick[e.target.checked ? "add" : "delete"](i.name));
			this.draw_switch_rows();
		});
		$b.on("click", "[data-off]", (e) => this.switch_off_modal(e.currentTarget.dataset.off ? [e.currentTarget.dataset.off] : [...this.sw.pick]));
		$b.on("click", "[data-on]", async (e) => {
			await this.call(S + "switch_on", { items: e.currentTarget.dataset.on ? [e.currentTarget.dataset.on] : [...this.sw.pick], scope: this.sw.scope });
			this.load_switch();
		});
		await this.load_switch();
	},
	async load_switch() {
		const r = await this.call(S + "item_switches", {}, false);
		if (this.screen !== "itemswitch") return;
		Object.assign(this.sw, r);
		this.sw.pick.clear();
		this.draw_switch();
	},
	switch_state(i) {
		const row = i.off[this.sw.scope];
		if (this.sw.scope === "All") return { off: !i.available, row };
		return { off: !!row || !i.available, row, all: !i.available };
	},
	switch_rows() {
		const q = this.sw.q.toLowerCase();
		return this.sw.items.filter((i) => (!this.sw.cat || i.category === this.sw.cat) && (!q || `${i.item_name} ${i.item_name_ar || ""}`.toLowerCase().includes(q)));
	},
	draw_switch() {
		const s = this.sw;
		const scopes = [["All", __("Everywhere")], ["Dine-in", __("Dine-in")], ["Takeaway", __("Takeaway")], ["Delivery", __("Delivery")], ["Online", __("Delivery apps")]];
		this.$root.find(".rp-daily").html(`<div class="rp-toolbar">${this.seg_html(scopes, s.scope, "data-sc")}<span class="grow"></span><span class="sw-acts"></span></div>
			<div class="rp-switch"><aside class="rp-card" style="padding:8px">${["", ...s.categories].map((c) => `<button class="${s.cat === c ? "on" : ""}" data-cat="${esc(c)}">${esc(c || __("All categories"))}</button>`).join("")}</aside>
			<div class="rp-card"><div class="rp-card-h"><label class="rp-check" style="margin:0"><input type="checkbox" class="sw-all"> ${__("Select all")}</label>
				<div class="rp-searchbox" style="width:260px">${icon("search")}<input class="rp-input sw-q" placeholder="${__("Find a dish")}" value="${esc(s.q)}"></div></div><div class="sw-rows"></div></div></div>`);
		this.draw_switch_rows();
	},
	draw_switch_rows() {
		this.$root.find(".sw-rows").html(this.switch_rows().map((i) => {
			const st = this.switch_state(i);
			const when = st.all ? __("Off everywhere") : st.row && st.row.off_until ? __("Back {0}", [this.d_dt(st.row.off_until)]) : __("Until switched on");
			return `<div class="rp-list-row"><input type="checkbox" data-pick="${esc(i.name)}" ${this.sw.pick.has(i.name) ? "checked" : ""}><span class="grow"><b>${esc(i.item_name)}</b> <small>${esc(i.category || "")}</small></span>
				${st.off ? `<small>${esc(when)}${st.row && st.row.reason ? ` · ${esc(st.row.reason)}` : ""}</small>` : ""}<span class="rp-badge ${st.off ? "bad" : "ok"}">${st.off ? __("Off") : __("On")}</span>
				${st.all ? "" : st.off ? `<button class="rp-btn sm green" data-on="${esc(i.name)}">${__("Switch on")}</button>` : `<button class="rp-btn sm" data-off="${esc(i.name)}">${__("Switch off")}</button>`}</div>`;
		}).join("") || empty("book", __("No dishes found.")));
		this.draw_switch_acts();
	},
	draw_switch_acts() {
		const n = this.sw.pick.size;
		this.$root.find(".sw-acts").html(n ? `<span class="rp-muted">${__("{0} selected", [n])}</span> <button class="rp-btn sm" data-off="">${__("Switch off")}</button> <button class="rp-btn sm green" data-on="">${__("Switch on")}</button>` : "");
	},
	switch_off_modal(items) {
		const choices = [["2h", __("2 hours")], ["4h", __("4 hours")], ["8h", __("8 hours")], ["24h", __("24 hours")], ["tomorrow", __("Until tomorrow morning")], ["custom", __("Pick a time")], ["manual", __("Until I switch it on")]];
		let pick = "2h";
		const m = this.modal({ title: __("Switch off {0} item(s)", [items.length]), body: `<div class="rp-opts">${choices.map(([v, l]) => `<button class="rp-opt ${v === pick ? "on" : ""}" data-d="${v}">${l}</button>`).join("")}</div>
			<div class="rp-field sw-c" style="display:none"><label>${__("Back on at")}</label><input type="datetime-local" class="f-u"></div>
			<div class="rp-field"><label>${__("Reason (optional)")}</label><input class="f-r" placeholder="${__("Out of stock, equipment down...")}"></div>`, footer: `<button class="rp-btn primary" data-ok>${__("Switch off")}</button>` });
		m.$.on("click", "[data-d]", (e) => {
			pick = e.currentTarget.dataset.d;
			m.$.find("[data-d]").each((i, el) => { el.classList.toggle("on", el.dataset.d === pick); });
			m.$.find(".sw-c").toggle(pick === "custom");
		});
		m.$.on("click", "[data-ok]", async () => {
			let until = null;
			if (pick === "custom") {
				const v = m.$.find(".f-u").val();
				if (!v) return this.toast(__("Pick a time"));
				// typed on the restaurant's clock, stored on the server's
				until = moment.utc(v).add(this.srv_off() - this.out_off(), "minutes").format("YYYY-MM-DD HH:mm:ss");
			}
			await this.call(S + "switch_off", { items, scope: this.sw.scope, duration: pick, until, reason: m.$.find(".f-r").val() });
			m.close(true);
			this.load_switch();
		});
	},

	// ================================================================== order register
	async go_orders() {
		const $b = this.daily_shell("orders", __("Order register"));
		this.reg = this.reg || { from_date: frappe.datetime.add_days(this.srv_today(), -14), to_date: this.srv_today(), order_type: "", status: "", txt: "" };
		this.reg.start = 0;
		$b.html(`<div class="rp-filters"><div class="rp-field"><label>${__("From")}</label>${this.date_in("g-f", this.reg.from_date)}</div><div class="rp-field"><label>${__("To")}</label>${this.date_in("g-t", this.reg.to_date)}</div>
			<div class="rp-field"><label>${__("Type")}</label><select class="rp-input g-y">${opts([["", __("All types")], ["Dine-in", __("Dine-in")], ["Takeaway", __("Takeaway")], ["Delivery", __("Delivery")]], this.reg.order_type)}</select></div>
			<div class="rp-field"><label>${__("Status")}</label><select class="rp-input g-s">${opts([["", __("Any status")], ...Object.keys(STATUS).map((s) => [s, __(s)])], this.reg.status)}</select></div>
			<div class="rp-field"><label>${__("Search")}</label><input class="rp-input g-q" value="${esc(this.reg.txt)}" placeholder="${__("Order, bill, table, customer")}"></div>
			<button class="rp-btn primary" data-go>${icon("search")} ${__("Show")}</button>
			${this.can("manage") ? `<button class="rp-btn" data-a="orders_export">${icon("download")} ${__("Export")}</button>` : ""}</div><div class="g-out"></div>`);
		const go = () => {
			Object.assign(this.reg, { from_date: $b.find(".g-f").val(), to_date: $b.find(".g-t").val(), order_type: $b.find(".g-y").val(), status: $b.find(".g-s").val(), txt: $b.find(".g-q").val(), start: 0 });
			this.load_register();
		};
		$b.on("click", "[data-go]", go);
		$b.on("keydown", ".g-q", (e) => e.key === "Enter" && go());
		$b.on("click", "[data-pg]", (e) => {
			this.reg.start = Number(e.currentTarget.dataset.pg);
			this.load_register();
		});
		$b.on("click", "[data-o]", (e) => this.register_row(this._reg_rows.find((r) => r.name === e.currentTarget.dataset.o)));
		await this.load_register();
	},
	async load_register() {
		const r = await this.call(O + "order_register", this.reg, false);
		if (this.screen !== "orders") return;
		this._reg_rows = r.rows;
		const max = Math.max(1, ...r.trend.map((x) => x.v));
		const every = Math.ceil(r.trend.length / 8);
		const X = (i) => (r.trend.length > 1 ? (i / (r.trend.length - 1)) * 1000 : 500);
		const Y = (v) => 140 - (v / max) * 120;
		const pts = r.trend.map((x, i) => [X(i), Y(x.v)]);
		if (pts.length === 1) pts.splice(0, 1, [0, pts[0][1]], [1000, pts[0][1]]); // one day: a level line
		// smooth line whose curve never dips below a day's real value
		const path = pts.map(([x, y], i) => (i ? `C${(pts[i - 1][0] + x) / 2},${pts[i - 1][1]} ${(pts[i - 1][0] + x) / 2},${y} ${x},${y}` : `M${x},${y}`)).join(" ");
		const last = Math.min(r.total, r.start + r.rows.length);
		this.$root.find(".g-out").html(`${card(`${__("Sales per day")} · ${this.fmt(r.sales)}`, `<div class="rp-card-b"><svg class="rp-area" viewBox="0 0 1000 142" preserveAspectRatio="none" role="img" aria-label="${__("Sales per day")}"><path class="ar1" d="${path} L${pts[pts.length - 1][0]},140 L${pts[0][0]},140 Z"/><path class="ln" d="${path}"/>
				${r.trend.map((x, i) => `<rect x="${X(i) - 500 / r.trend.length}" y="0" width="${1000 / r.trend.length}" height="142" fill="transparent"><title>${esc(this.d(x.d))}: ${esc(this.fmt(x.v))}</title></rect>`).join("")}</svg>
				<div class="rp-arealab">${r.trend.map((x, i) => [x, i]).filter(([, i]) => !((r.trend.length - 1 - i) % every)).map(([x, i]) => `<span style="inset-inline-start:${X(i) / 10}%;--x:${X(i) / 10}%">${esc(this.d(x.d).slice(0, 6))}</span>`).join("")}</div></div>`)}
			<div style="height:16px"></div>${card(__("{0} orders", [format_number(r.total, null, 0)]), r.rows.length ? table([__("Order"), __("Type"), __("Dishes"), [__("Amount")], [__("Discount")], [__("VAT")], [__("Total")], __("Payment"), __("Status"), __("Time")], r.rows.map((x) => `<tr class="click" data-o="${esc(x.name)}"><td><b>${esc(x.name)}</b><div class="rp-muted">${esc(x.bills.join(", "))}</div></td>
				<td>${esc(__(x.order_type))}<div class="rp-muted">${esc(x.table_name || x.channel_name || "")}</div></td><td dir="auto" style="max-width:300px">${esc(x.items.slice(0, 110))}${x.items.length > 110 ? "..." : ""}</td>
				<td class="r">${this.fmt(x.amount)}</td><td class="r">${x.discount ? this.fmt(x.discount) : "-"}</td><td class="r">${this.fmt(x.tax)}</td><td class="r"><b>${this.fmt(x.payable)}</b>${x.refunded ? `<div class="rp-muted">-${this.fmt(x.refunded)}</div>` : ""}</td>
				<td>${esc(x.payment || "-")}</td><td><span class="rp-badge ${STATUS[x.status]}">${__(x.status)}</span></td><td>${esc(this.d(x.creation))}<div class="rp-muted">${esc(this.d_time(x.creation))}</div></td></tr>`))
				+ `<div class="rp-pager"><span class="rp-muted">${__("{0} to {1} of {2}", [r.start + 1, last, r.total])}</span><button class="rp-btn sm" data-pg="${Math.max(0, r.start - r.page)}" ${r.start ? "" : "disabled"}>${__("Back")}</button>
				<button class="rp-btn sm" data-pg="${r.start + r.page}" ${last < r.total ? "" : "disabled"}>${__("Next")}</button></div>` : empty("list", __("No orders match these filters.")))}`);
	},
	register_row(x) {
		const open = ["Open", "On Hold", "Billed"].includes(x.status);
		const m = this.modal({ title: x.name, body: `${[[__("Type"), `${__(x.order_type)} ${x.table_name || ""}`], [__("Customer"), x.customer], [__("Waiter"), x.waiter_name], [__("Guests"), x.guests], [__("Dishes"), x.items], [__("Payment"), x.payment], [__("Total"), this.fmt(x.payable)]].filter(([, v]) => v)
				.map(([l, v]) => `<div class="rp-kvrow"><span>${l}</span><b style="text-align:end">${esc(v)}</b></div>`).join("")}`,
			footer: `${x.bills.map((b) => `<button class="rp-btn" data-b="${esc(b)}">${icon("receipt")} ${esc(b)}</button>`).join("")}${open ? `<button class="rp-btn primary" data-open>${__("Open order")}</button>` : ""}` });
		m.$.on("click", "[data-b]", async (e) => this.receipt_preview(await this.call("get_bill", { bill: e.currentTarget.dataset.b })));
		m.$.on("click", "[data-open]", () => {
			m.close(true);
			this.load_order(x.name);
		});
	},
	async a_orders_export() {
		const r = await this.call(O + "order_register", Object.assign({}, this.reg, { start: 0, export: 1 }));
		this.csv_download(`orders_${r.from_date}_${r.to_date}.csv`, [["Order", "Bills", "Date", "Type", "Table", "Channel", "Customer", "Waiter", "Dishes", "Amount", "Discount", "VAT", "Rounding", "Total", "Refunded", "Payment", "Status"],
			...r.rows.map((x) => [x.name, x.bills.join(" "), x.creation, x.order_type, x.table_name, x.channel_name, x.customer, x.waiter_name, x.items, x.amount, x.discount, x.tax, x.rounding, x.payable, x.refunded, x.payment, x.status]
				// a cell starting with = + - @ would run as a formula in Excel
				.map((v) => (typeof v === "string" && /^[=+\-@]/.test(v) ? `'${v}` : v)))]);
		if (r.capped) this.toast(__("Only the newest {0} orders were exported. Choose a shorter period for the rest.", [r.rows.length]));
	},

	// ================================================================== cash book
	async go_cashbook() {
		const $b = this.daily_shell("cashbook", __("Cash book"));
		this.cb = this.cb || { from_date: this.srv_today(), to_date: this.srv_today(), entry_type: "" };
		$b.on("click", "[data-new]", (e) => this.cash_form(e.currentTarget.dataset.new));
		$b.on("change", ".c-f, .c-t, .c-y", () => {
			Object.assign(this.cb, { from_date: $b.find(".c-f").val(), to_date: $b.find(".c-t").val(), entry_type: $b.find(".c-y").val() });
			this.load_cashbook();
		});
		$b.on("click", "[data-mv]", (e) => this.cash_move_form(e.currentTarget.dataset.mv, () => this.load_cashbook())); // rpos_fin.js
		$b.on("click", "[data-again]", async (e) => {
			await this.call("finance.retry_movement", { name: e.currentTarget.dataset.again });
			this.load_cashbook();
		});
		$b.on("click", "[data-cx]", async (e) => {
			const reason = await this.ask_reason(__("Cancel this entry?"), [__("Wrong amount"), __("Entered twice"), __("Wrong reason picked")]);
			if (!reason) return;
			await this.call(O + "cancel_cash_entry", { name: e.currentTarget.dataset.cx, reason });
			this.load_cashbook();
		});
		await this.load_cashbook();
	},
	async load_cashbook() {
		const r = await this.call(O + "cash_book", this.cb, false);
		if (this.screen !== "cashbook") return;
		this.cbd = r;
		this.boot.shift = r.shift;
		const t = r.totals;
		const sign = (k) => (["Top-up", "Due Collection"].includes(k) ? "+" : "-");
		this.$root.find(".rp-daily").html(`<div class="rp-toolbar"><button class="rp-btn primary" data-new="Expense">${icon("minus")} ${__("Expense")}</button><button class="rp-btn" data-new="Withdrawal">${icon("upload")} ${__("Withdrawal")}</button>
				<button class="rp-btn" data-new="Top-up">${icon("plus")} ${__("Cash top-up")}</button>
				<button class="rp-btn" data-mv="Expense">${icon("receipt")} ${__("Expense with VAT")}</button><button class="rp-btn" data-mv="Bank Deposit">${icon("home")} ${__("Bank deposit")}</button><span class="grow"></span>${this.is_admin() ? `<button class="rp-btn ghost" data-a="cash_reasons">${icon("sliders")} ${__("Reasons")}</button>` : ""}<span class="rp-badge ${r.shift ? "ok" : "warn"}">${r.shift ? __("Shift open") : __("No shift open")}</span></div>
			<div class="rp-kpis">${[["Expense", __("Expenses")], ["Withdrawal", __("Withdrawals")], ["Top-up", __("Top-ups")], ["Due Collection", __("Dues collected")]].map(([k, l]) => `<div class="rp-kpi"><small>${l}</small><b>${this.fmt(t[k])}</b></div>`).join("")}</div>
			<div class="rp-filters"><div class="rp-field"><label>${__("From")}</label>${this.date_in("c-f", this.cb.from_date)}</div><div class="rp-field"><label>${__("To")}</label>${this.date_in("c-t", this.cb.to_date)}</div>
				<div class="rp-field"><label>${__("Show")}</label><select class="rp-input c-y">${opts([["", __("Everything")], ["Expense", __("Expenses")], ["Withdrawal", __("Withdrawals")], ["Top-up", __("Top-ups")], ["Due Collection", __("Dues collected")]], this.cb.entry_type)}</select></div></div>
			${card(__("Entries"), r.rows.length ? table([__("Time"), __("Type"), __("Reason"), __("From / to"), __("Staff"), __("Accounts"), [__("Amount")], ""], r.rows.map((x) => `<tr ${x.status === "Cancelled" ? 'style="opacity:.55"' : ""}><td>${esc(this.d(x.creation))}<div class="rp-muted">${esc(this.d_time(x.creation))}</div></td>
				<td>${__(x.entry_type)}</td><td><b>${esc(x.reason || "")}</b><div class="rp-muted">${esc([x.explanation, x.employee_name, x.cancel_reason].filter(Boolean).join(" · "))}</div></td><td>${esc(x.mode_of_payment)}</td>
				<td>${esc(x.entered_by_name || "")}${x.approved_by_name ? `<div class="rp-muted">${__("Approved by {0}", [esc(x.approved_by_name)])}</div>` : ""}</td><td class="rp-muted">${esc(x.journal_entry || x.payment_entry || __("Not posted"))}</td>
				<td class="r"><b>${sign(x.entry_type)}${this.fmt(x.amount)}</b></td><td class="r">${x.failed && this.can("manage") ? `<button class="rp-btn sm" data-again="${esc(x.name)}">${__("Post again")}</button> ` : ""}${x.status === "Cancelled" ? `<span class="rp-badge bad">${__("Cancelled")}</span>` : x.can_cancel && this.can("manage") ? `<button class="rp-btn sm" data-cx="${esc(x.name)}">${__("Cancel")}</button>` : ""}</td></tr>`)) : empty("package", __("No cash movements in this period.")))}`);
	},
	cash_form(kind) {
		const r = this.cbd;
		const reasons = r.reasons.filter((x) => x.entry_type === kind);
		const line = () => `<div class="rp-cashrow"><select class="x-r">${opts([["", __("Reason")], ...reasons.map((x) => [x.name, x.reason])])}</select><input class="x-a" type="number" min="0" step="0.01" inputmode="decimal" placeholder="${__("Amount")}">
			<input class="x-e" placeholder="${__("What was it for?")}"><select class="x-s">${opts([["", __("Staff (optional)")], ...r.staff.map((x) => [x.name, `${x.staff_name} (${__(x.role_type)})`])])}</select>
			<select class="x-m">${opts(r.modes.map((x) => [x, x]))}</select><button class="rp-btn ghost icon" data-del title="${__("Remove")}">${icon("x")}</button></div>`;
		const title = { Expense: __("Record expenses"), Withdrawal: __("Take cash out"), "Top-up": __("Add cash to the drawer") }[kind];
		const m = this.modal({ title, xwide: true, body: `<p class="rp-muted">${kind === "Withdrawal" ? __("Withdrawals need a manager's approval.") : __("These amounts change what the drawer should hold at shift close.")}</p><div class="x-l">${line()}</div>
			<button class="rp-btn ghost" data-more>${icon("plus")} ${__("Another line")}</button>`, footer: `<b class="x-t" style="margin-inline-end:auto"></b><button class="rp-btn primary" data-ok>${__("Save")}</button>` });
		const total = () => m.$.find(".x-t").text(this.fmt(m.$.find(".x-a").toArray().reduce((a, el) => a + (Number(el.value) || 0), 0)));
		total();
		m.$.on("input", ".x-a", total);
		m.$.on("click", "[data-more]", () => m.$.find(".x-l").append(line()));
		m.$.on("click", "[data-del]", (e) => {
			$(e.currentTarget).closest(".rp-cashrow").remove();
			total();
		});
		m.$.on("click", "[data-ok]", (e) => this.once(e, async () => {
			const rows = m.$.find(".rp-cashrow").toArray().map((el) => ({ reason: $(el).find(".x-r").val(), amount: $(el).find(".x-a").val(), explanation: $(el).find(".x-e").val(), employee: $(el).find(".x-s").val(), mode_of_payment: $(el).find(".x-m").val() }));
			let pin = "";
			if (kind === "Withdrawal") {
				try {
					pin = await this.manager_pin(__("cash withdrawal"));
				} catch (e) {
					return;
				}
			}
			let names = await this.call(O + "add_cash_entries", { entry_type: kind, rows, manager_pin: pin });
			if (names.needs_approval) { // a cashier's expense above the limit in Settings
				try {
					pin = await this.manager_pin(__("expense above {0}", [this.fmt(names.limit)]));
				} catch (err) {
					return;
				}
				names = await this.call(O + "add_cash_entries", { entry_type: kind, rows, manager_pin: pin });
			}
			m.close(true);
			this.toast(__("{0} entries saved", [names.length]));
			this.load_cashbook();
		}));
	},
	async a_cash_reasons() {
		const [r, accounts] = await Promise.all([this.call(O + "cash_book", this.cb, false), this.call(O + "reason_accounts", {}, false)]);
		const kinds = [["Expense", __("Expense")], ["Withdrawal", __("Withdrawal")], ["Top-up", __("Cash top-up")]];
		const m = this.modal({ title: __("Cash book reasons"), wide: true, body: `<p class="rp-muted">${__("Link a reason to a ledger account and each entry is also posted to your accounts. Ask your accountant which account to use.")}</p>
			${r.reasons.map((x) => `<button class="rp-list-row" data-r="${esc(x.name)}"><span class="grow"><b>${esc(x.reason)}</b> <small>${esc(x.account || __("No account: cash book only"))}</small></span><span class="rp-badge">${__(x.entry_type)}</span></button>`).join("")}`,
			footer: `<button class="rp-btn primary" data-r="">${icon("plus")} ${__("Add reason")}</button>` });
		m.$.on("click", "[data-r]", (e) => {
			const x = r.reasons.find((y) => y.name === e.currentTarget.dataset.r) || {};
			m.close(true);
			const f = this.modal({ title: x.name ? x.reason : __("Add reason"), body: `<div class="rp-field"><label>${__("Reason")}</label><input class="f-n" value="${esc(x.reason || "")}" ${x.name ? "disabled" : ""}></div>
				<div class="rp-field"><label>${__("Used for")}</label><select class="f-k">${opts(kinds, x.entry_type)}</select></div><div class="rp-field"><label>${__("Ledger account (optional)")}</label><select class="f-a">${opts([["", __("None")], ...accounts.map((a) => [a, a])], x.account || "")}</select></div>
				${x.name ? `<label class="rp-check"><input type="checkbox" class="f-d"> ${__("Hide this reason")}</label>` : ""}`, footer: `<button class="rp-btn primary" data-ok>${__("Save")}</button>` });
			f.$.on("click", "[data-ok]", async () => {
				await this.call(O + "save_cash_reason", { reason: f.$.find(".f-n").val(), entry_type: f.$.find(".f-k").val(), account: f.$.find(".f-a").val(), disabled: f.$.find(".f-d").is(":checked") ? 1 : 0 });
				f.close(true);
				if (this.screen === "cashbook") this.load_cashbook();
				this.a_cash_reasons();
			});
		});
	},

	// ================================================================== due payments
	async go_dues() {
		const $b = this.daily_shell("dues", __("Due payments"));
		const r = await this.call(O + "due_payments", {}, false);
		if (this.screen !== "dues") return;
		$b.html(`<div class="rp-kpis"><div class="rp-kpi"><small>${__("Still to collect")}</small><b>${this.fmt(r.total)}</b></div><div class="rp-kpi"><small>${__("Bills")}</small><b>${r.rows.length}</b></div>
			<div class="rp-kpi"><small>${__("Older than 30 days")}</small><b>${r.rows.filter((x) => x.days > 30).length}</b></div></div>
			${card(__("Bills on account"), r.rows.length ? table([__("Bill"), __("Customer"), __("Age"), [__("Bill total")], [__("Due")], ""], r.rows.map((x) => `<tr><td><b>${esc(x.name)}</b><div class="rp-muted">${esc(this.d(x.posting_date))}</div></td><td>${esc(x.customer_name)}<div class="rp-muted">${esc(x.mobile_no || "")}</div></td>
				<td><span class="rp-badge ${x.days > 30 ? "bad" : x.days > 7 ? "warn" : ""}">${__("{0} days", [x.days])}</span></td><td class="r">${this.fmt(x.payable_amount)}</td><td class="r"><b>${this.fmt(x.due)}</b></td><td class="r"><button class="rp-btn sm primary" data-c="${esc(x.name)}">${__("Collect")}</button></td></tr>`)) : empty("check", __("Nothing is due. Every bill on account is settled.")))}`);
		$b.on("click", "[data-c]", (e) => {
			const x = r.rows.find((y) => y.name === e.currentTarget.dataset.c);
			const m = this.modal({ title: __("Collect from {0}", [x.customer_name]), body: `<div class="rp-grid2"><div class="rp-field"><label>${__("Amount")}</label><input class="f-a" type="number" step="0.01" min="0" max="${x.due}" value="${x.due}"></div>
				<div class="rp-field"><label>${__("Paid by")}</label><select class="f-m">${opts(r.modes.map((y) => [y, y]))}</select></div></div><div class="rp-field"><label>${__("Reference (optional)")}</label><input class="f-r" placeholder="${__("Approval code or transfer number")}"></div>`,
				footer: `<button class="rp-btn primary" data-ok>${__("Collect")}</button>` });
			m.$.on("click", "[data-ok]", (ev) => this.once(ev, async () => {
				const res = await this.call(O + "collect_due", { bill: x.name, amount: m.$.find(".f-a").val(), mode_of_payment: m.$.find(".f-m").val(), reference: m.$.find(".f-r").val() });
				m.close(true);
				this.toast(res.left > 0 ? __("Collected. {0} still due", [this.fmt(res.left)]) : __("Collected in full"));
				this.go_dues();
			}));
		});
	},

	// ================================================================== day end
	async go_dayend(day) {
		const $b = this.daily_shell("dayend", __("Day end"));
		this.de_day = day || this.srv_today();
		const [r, hist] = await Promise.all([this.call(O + "day_end", { day: this.de_day }, false), this.call(O + "day_end_history", {}, false)]);
		if (this.screen !== "dayend") return;
		this.boot.shift = r.shift; // it may have been opened on another till
		const f = r.closed || r.figures;
		const block = r.checks.filter((c) => !c.ok && c.level === "block");
		const kv = (l, v) => `<div class="rp-kvrow"><span>${l}</span><b>${v}</b></div>`;
		$b.html(`<div class="rp-filters"><div class="rp-field"><label>${__("Business day")}</label>${this.date_in("d-d", this.de_day)}</div>
				${r.closed ? `<span class="rp-badge ok">${__("Closed by {0} at {1}", [esc(r.closed.closed_by_name || ""), esc(this.d_dt(r.closed.closed_on))])}</span>${r.closed.changed ? `<span class="rp-badge bad">${__("Figures changed after closing")}</span>` : ""}` : `<span class="rp-badge warn">${__("Not closed yet")}</span>`}</div>
			<div class="rp-cols2"><div style="display:grid;gap:16px">
				${r.closed ? card(__("Open points when the day was closed"), r.closed.exceptions.length ? `${r.closed.exceptions.map((c) => `<div class="rp-chk"><span class="dot ${c.level}"></span><span class="grow">${esc(c.label)}</span><b>${c.count}</b></div>`).join("")}${r.closed.override_reason ? `<div class="rp-chk"><span class="grow rp-muted">${__("Reason")}: ${esc(r.closed.override_reason)}</span></div>` : ""}` : empty("check", __("Closed with nothing open.")))
					: card(__("Checklist"), r.checks.map((c) => `<div class="rp-chk"><span class="dot ${c.ok ? "" : c.level}"></span><span class="grow">${esc(c.label)}</span>${c.ok ? `<span class="rp-badge ok">${__("Done")}</span>` : `<b>${c.count}</b><button class="rp-btn sm" data-fix="${c.go}">${__("Look")}</button>`}</div>`).join(""))}
				${card(__("Earlier days"), hist.length ? table([__("Day"), [__("Bills")], [__("Sales")], [__("Cash difference")], __("Closed by"), __("Open points")], hist.map((h) => `<tr class="click" data-day="${esc(h.business_date)}"><td><b>${esc(this.d(h.business_date))}</b></td><td class="r">${h.bill_count}</td><td class="r">${this.fmt(h.total_sales)}</td><td class="r">${this.fmt(h.cash_variance)}</td><td>${esc(h.closed_by_name || "")}</td>
					<td>${h.override_reason ? `<span class="rp-badge bad">${__("Override")}</span>` : h.exception_count ? `<span class="rp-badge warn">${h.exception_count}</span>` : `<span class="rp-badge ok">${__("None")}</span>`}</td></tr>`)) : empty("clock", __("No day has been closed yet.")))}</div>
			<div>${card(__("Figures"), `<div class="rp-card-b">${[kv(__("Bills"), f.bill_count), kv(__("Net sales"), this.fmt(f.net_sales)), kv(__("VAT"), this.fmt(f.tax_amount)), kv(__("Total sales"), this.fmt(f.total_sales)), kv(__("Discounts"), this.fmt(f.discounts)), kv(__("Refunds"), this.fmt(f.refunds)), kv(__("Expenses"), this.fmt(f.expenses)), kv(__("Withdrawals"), this.fmt(f.withdrawals)), kv(__("Top-ups"), this.fmt(f.top_ups)), kv(__("Dues collected"), this.fmt(f.due_collected)), kv(__("Cash difference"), this.fmt(f.cash_variance))].join("")}
				<h4 style="margin:14px 0 4px">${__("Payments")}</h4>${r.payments.map((p) => kv(esc(p.mode), this.fmt(p.amount))).join("") || `<p class="rp-muted">${__("No payments")}</p>`}
				${r.closed ? (this.is_admin() ? `<button class="rp-btn block" data-reopen style="margin-top:14px">${__("Reopen this day")}</button>` : "") : `<div class="rp-field" style="margin-top:14px"><label>${__("Notes (optional)")}</label><input class="rp-input d-n"></div>
				${block.length ? `<div class="rp-field"><label>${__("Why close with {0} open points?", [block.length])}</label><input class="rp-input d-o"></div>` : ""}<button class="rp-btn primary big block" data-close>${icon("lock")} ${__("Close the day")}</button>`}</div>`)}</div></div>`);
		$b.on("change", ".d-d", (e) => this.go_dayend(e.target.value));
		$b.on("click", "[data-day]", (e) => this.go_dayend(e.currentTarget.dataset.day));
		$b.on("click", "[data-fix]", (e) => {
			const go = e.currentTarget.dataset.fix;
			if (go === "shift") return this.a_shift();
			if (go === "stockuse") return this.go_masters("stockuse");
			if (go === "shifts") return this.a_nav({ s: "reports", k: "shifts" });
			if (go === "dayend") return this.go_dayend(frappe.datetime.add_days(this.de_day, -1));
			if (go.startsWith("m:")) {
				const key = go.slice(2);
				if (this.masters_nav().some(([, items]) => items.some((x) => x[0] === key))) return this.go_masters(key);
				return this.toast(__("An admin looks after this in Masters"));
			}
			if (go === "orders") this.reg = { from_date: frappe.datetime.add_days(this.de_day, -30), to_date: this.de_day, order_type: "", status: "Open", txt: "" };
			this.a_nav({ s: go });
		});
		$b.on("click", "[data-close]", (e) => this.once(e, async () => {
			const why = ($b.find(".d-o").val() || "").trim();
			if (block.length && why.length < 5) return this.toast(__("Write why the day is closed with open points"));
			if (!(await this.confirm(__("Close {0}? The figures are saved as they are now.", [this.d(this.de_day)])))) return;
			await this.call(O + "close_day", { day: this.de_day, notes: $b.find(".d-n").val(), override_reason: why });
			this.toast(__("Day closed"));
			this.go_dayend(this.de_day);
		}));
		$b.on("click", "[data-reopen]", async () => {
			const reason = await this.ask_reason(__("Reopen this day?"), [__("Closed too early"), __("Late bill to add"), __("Wrong count entered")]);
			if (!reason) return;
			await this.call(O + "reopen_day", { day: this.de_day, reason });
			this.go_dayend(this.de_day);
		});
	},

	// ================================================================== stock count
	async go_stockcount() {
		const $b = this.daily_shell("stockcount", __("Stock count"));
		const r = await this.call(S + "count_sheet", {}, false);
		if (this.screen !== "stockcount") return;
		const n = Number(r.last.slice(8));
		const today = Number(r.today.slice(8));
		const month = r.first.slice(0, 8);
		const vals = {};
		const done = Object.keys(r.days).length;
		const q3 = (v) => format_number(v, null, 3).replace(/\.?0+$/, "") || "0";
		$b.html(`${card(__("This month: {0} of {1} days counted", [done, today]), `<div class="rp-card-b"><div class="rp-cal">${Array.from({ length: n }, (_, i) => i + 1).map((d) => {
			const st = r.days[month + String(d).padStart(2, "0")];
			return `<span class="${st ? st.split(" ")[0] : d < today ? "miss" : ""} ${d === today ? "now" : ""}" title="${esc(st ? __(st) : d < today ? __("Not counted") : "")}">${d}</span>`;
		}).join("")}</div></div>`)}<div style="height:16px"></div>
			${card(__("Count sheet"), `<div class="k-rows"></div><div class="rp-pager"><span class="rp-muted k-sum" style="margin-inline-end:auto"></span><input class="rp-input k-n" style="max-width:280px" placeholder="${__("Notes (optional)")}"><button class="rp-btn primary" data-save>${this.is_admin() ? __("Post count") : __("Send for approval")}</button></div>`,
				`<div class="rp-searchbox" style="width:240px">${icon("search")}<input class="rp-input k-q" placeholder="${__("Find a material")}"></div>`)}<div style="height:16px"></div>
			${card(__("Recent counts"), r.recent.length ? table([__("Count"), __("Date"), __("Counted by"), __("Status"), [__("Value difference")]], r.recent.map((x) => `<tr class="click" data-sc="${esc(x.name)}"><td><b>${esc(x.name)}</b></td><td>${esc(this.d(x.count_date))}</td><td>${esc(x.counted_by_name || "")}</td><td><span class="rp-badge ${{ Posted: "ok", Rejected: "bad" }[x.status] || "warn"}">${__(x.status)}</span></td><td class="r">${this.fmt(x.total_value_difference)}</td></tr>`)) : empty("layers", __("No counts yet.")), `<button class="rp-btn sm" data-a="full_counts">${icon("clipboard")} ${__("Full stock counts")}</button>`)}`);
		const draw = (q = "") => $b.find(".k-rows").html(table([__("Material"), __("Category"), [__("In the system")], [__("Counted")], [__("Difference")]], r.materials.filter((m) => `${m.item_name} ${m.category || ""}`.toLowerCase().includes(q.toLowerCase())).map((m) => `<tr><td><b>${esc(m.item_name)}</b></td><td class="rp-muted">${esc(m.category || "")}</td><td class="r">${q3(m.on_hand)} ${esc(m.uom || "")}</td>
			<td class="r"><input type="number" min="0" step="any" inputmode="decimal" data-k="${esc(m.item)}" value="${esc(vals[m.item] ?? "")}"></td><td class="r" data-df="${esc(m.item)}">${diff(m)}</td></tr>`)));
		const diff = (m) => {
			if ((vals[m.item] ?? "") === "") return "-";
			const d = Number(vals[m.item]) - m.on_hand;
			return `<span class="rp-badge ${Math.abs(d) < 1e-6 ? "ok" : "bad"}">${d > 0 ? "+" : ""}${q3(d)}</span>`;
		};
		const sum = () => $b.find(".k-sum").text(__("{0} of {1} materials counted", [Object.values(vals).filter((v) => v !== "").length, r.materials.length]));
		draw();
		sum();
		$b.on("input", ".k-q", (e) => draw(e.target.value));
		$b.on("input", "[data-k]", (e) => {
			const m = r.materials.find((x) => x.item === e.target.dataset.k);
			vals[m.item] = e.target.value;
			$b.find(`[data-df="${CSS.escape(m.item)}"]`).html(diff(m));
			sum();
		});
		$b.on("click", "[data-save]", (e) => this.once(e, async () => {
			const items = Object.entries(vals).filter(([, v]) => v !== "").map(([item, counted_qty]) => ({ item, counted_qty }));
			if (!items.length) return this.toast(__("Enter at least one counted quantity"));
			const res = await this.call(S + "submit_count", { items, notes: $b.find(".k-n").val() });
			this.toast(res.status === "Posted" ? __("Count posted") : __("Count sent for approval"));
			this.go_stockcount();
		}));
		$b.on("click", "[data-sc]", (e) => this.count_detail(e.currentTarget.dataset.sc));
	},
	async count_detail(name) {
		const d = await this.call(S + "get_count", { name });
		const wait = d.status === "Pending Approval" && this.is_admin();
		const m = this.modal({ title: `${d.name} · ${__(d.status)}`, wide: true, body: table([__("Material"), [__("System")], [__("Counted")], [__("Difference")], [__("Value")]], d.items.map((i) => `<tr><td>${esc(i.item_name)}</td><td class="r">${format_number(i.system_qty, null, 2)}</td><td class="r">${format_number(i.counted_qty, null, 2)}</td><td class="r">${format_number(i.difference, null, 2)} ${esc(i.uom || "")}</td><td class="r">${this.fmt(i.value_difference)}</td></tr>`))
			+ (d.stock_reconciliation ? `<p class="rp-muted">${__("Posted as {0}", [esc(d.stock_reconciliation)])}</p>` : "") + (d.notes ? `<p>${esc(d.notes)}</p>` : ""),
			footer: wait ? `<button class="rp-btn danger" data-ap="0">${__("Reject")}</button><button class="rp-btn primary" data-ap="1">${__("Approve and post")}</button>` : "" });
		m.$.on("click", "[data-ap]", async (e) => {
			await this.call(S + "decide_count", { name, approve: e.currentTarget.dataset.ap });
			m.close(true);
			this.go_stockcount();
		});
	},

	// ================================================================== what to order
	async go_reorder(cover) {
		const $b = this.daily_shell("reorder", __("What to order"));
		this.cover = cover || this.cover || 7;
		const r = await this.call(S + "purchase_suggestions", { cover_days: this.cover }, false);
		if (this.screen !== "reorder") return;
		const num = (v) => format_number(v, null, 2);
		$b.html(`<div class="rp-toolbar"><span class="rp-muted">${__("Enough stock for")}</span>${this.seg_html([["3", __("3 days")], ["7", __("7 days")], ["14", __("14 days")], ["30", __("30 days")]], String(this.cover), "data-cv")}
			<span class="rp-muted">${__("Based on usage over the last 4 weeks, par levels and orders already on the way.")}</span></div>
			${r.suppliers.map((g, i) => card(`${esc(g.supplier_name)} · ${this.fmt(g.amount)}`, table([__("Material"), [__("On hand")], [__("Used per day")], [__("Days left")], [__("On the way")], [__("Order")], [__("Cost")]], g.items.map((x) => `<tr><td><b>${esc(x.item_name)}</b></td><td class="r">${num(x.on_hand)} ${esc(x.uom || "")}</td><td class="r">${num(x.daily)}</td>
				<td class="r">${x.days_left == null ? "-" : `<span class="rp-badge ${x.days_left < 2 ? "bad" : x.days_left < 5 ? "warn" : "ok"}">${num(x.days_left)}</span>`}</td><td class="r">${num(x.on_order)}</td><td class="r"><b>${num(x.qty)}</b></td><td class="r">${this.fmt(x.amount)}</td></tr>`)),
				`<button class="rp-btn sm primary" data-g="${i}">${this.is_admin() ? __("Make purchase order") : __("Make request")}</button>`)).join('<div style="height:16px"></div>') || empty("check", __("Stock covers this period. Nothing to order."))}`);
		$b.on("click", "[data-cv]", (e) => this.go_reorder(Number(e.currentTarget.dataset.cv)));
		$b.on("click", "[data-g]", (e) => {
			const rows = r.suppliers[e.currentTarget.dataset.g].items.map((x) => ({ ...x }));
			if (this.is_admin()) this.purchase_form(rows);
			else this.request_form(rows);
		});
	},

	// ================================================================== dashboard: leakage, cash out, dishes
	async load_controls() {
		style_once();
		const days = this.ctl_days || 1;
		const r = await this.call(O + "controls", { from_date: frappe.datetime.add_days(this.srv_today(), 1 - days), to_date: this.srv_today() }, false).catch(() => null);
		const $w = this.$root.find(".rp-controls");
		if (!r || !$w.length) return;
		const rows = (list) => list.map(([l, v]) => `<div class="rp-kvrow"><span>${__(l)}</span><b class="${v.count ? "rp-bad" : ""}">${v.count}${v.amount ? ` · ${this.fmt0(v.amount)}` : ""}</b></div>`).join("");
		const dishes = (list) => list.map((x) => `<div class="rp-kvrow"><span>${esc(x.name)} <small class="rp-muted">${format_number(x.qty, null, 0)} ${__("sold")}</small></span><b>${this.fmt0(x.amount)}</b></div>`).join("") || `<p class="rp-muted" style="margin:0">${__("Not enough sales yet")}</p>`;
		const c = r.cash;
		$w.html(`<div class="rp-toolbar" style="margin:16px 0 0"><h3 style="margin:0">${__("Leakage and control")}</h3><span class="grow"></span>${this.seg_html([["1", __("Today")], ["7", __("7 days")], ["30", __("30 days")]], String(days), "data-cd")}</div><div class="rp-leak">
			${card(__("Kitchen changes"), `<div class="rp-card-b">${rows(r.kitchen)}</div>`)}${card(__("Bill changes"), `<div class="rp-card-b">${rows(r.bills)}</div>`)}
			${card(__("Cash movements"), `<div class="rp-card-b">${[[__("Expenses"), c.Expense], [__("Withdrawals"), c.Withdrawal], [__("Top-ups"), c["Top-up"]], [__("Dues collected"), c["Due Collection"]]].map(([l, v]) => `<div class="rp-kvrow"><span>${l}</span><b>${this.fmt0(v)}</b></div>`).join("")}</div>`)}
			${card(__("Best sellers"), `<div class="rp-card-b">${dishes(r.top)}</div>`)}${card(__("Slowest sellers"), `<div class="rp-card-b">${dishes(r.low)}</div>`)}</div>`);
		$w.off("click").on("click", "[data-cd]", (e) => {
			this.ctl_days = Number(e.currentTarget.dataset.cd);
			this.load_controls();
		});
	},
};
})();
